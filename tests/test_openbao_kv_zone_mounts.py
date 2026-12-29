"""Zone KV mounts, their broad-grant flags, and restricted mounts from the run environment."""

import json
import re

import yaml

from openbao_reconcile_bounds_helpers import (
    TEMPLATES,
    _capabilities,
    _render,
    _render_value,
    _named_task,
    _stanzas,
    rendered_defaults,  # noqa: F401 - pytest fixture
)
from test_openbao_select import ROLE, condition


HIERARCHY_DEFAULTS = ROLE / "defaults/main/01a-kv-hierarchy.yml"
MOUNT_TASKS = ROLE / "tasks/init/03b-kv-mounts.yml"
TIER_DEFAULTS = ROLE / "defaults/main/05k-agent-tier-secret-paths.yml"
RESTRICTED = "example-restricted"
INGRESS = "ext-critical-ingress"
FULL = ["create", "read", "update", "delete", "list", "patch"]
INGRESS_NAMESPACE_TASKS = ROLE / "tasks/init/03c-ingress-namespace.yml"


def _mounts(values):
    return _render_value(values, values["openbao_kv_mounts"])


def _set_restricted(monkeypatch, path=RESTRICTED):
    # The environment asks for broad grants; the role must force both flags off.
    monkeypatch.setenv(
        "OPENBAO_KV_RESTRICTED_MOUNTS",
        json.dumps([{"path": path, "global_read": True, "age_audit": True}]),
    )


def test_zone_mounts_declare_the_grammar_zones_and_their_flags():
    zone = yaml.safe_load(HIERARCHY_DEFAULTS.read_text(encoding="utf-8"))[
        "openbao_kv_zone_mounts"
    ]
    flags = {
        entry["path"]: {
            key: value for key, value in entry.items()
            if key in ("global_read", "age_audit")
        }
        for entry in zone
    }
    assert flags == {
        "{{ openbao_kv_mount }}": {},
        "secrets-external": {},
        "{{ openbao_config_mount }}": {"age_audit": False},
        "ext-notify": {},
        "ext-slack": {"global_read": False},
        "int": {},
        "int-media": {"global_read": False},
        "ext-saas": {},
        "ext-media": {"global_read": False},
        "ext-smarthome": {"global_read": False},
        "ext-ai": {"global_read": False},
        "ext-critical": {"global_read": False},
        "ext-dns": {"global_read": False},
        "admin": {"global_read": False, "age_audit": False},
        "state": {"age_audit": False},
    }


def test_restricted_mounts_come_from_the_environment_with_both_flags_forced_off(
    rendered_defaults, monkeypatch,  # noqa: F811 - pytest fixture
):
    values, _, _ = rendered_defaults
    monkeypatch.delenv("OPENBAO_KV_RESTRICTED_MOUNTS", raising=False)
    without = _mounts(values)
    _set_restricted(monkeypatch)
    with_restricted = _mounts(values)

    assert RESTRICTED not in [mount["path"] for mount in without]
    assert with_restricted[:-1] == without
    assert with_restricted[-1] == {
        "path": RESTRICTED, "global_read": False, "age_audit": False,
    }


def test_existing_isolated_root_mount_is_declared(
    rendered_defaults,  # noqa: F811 - pytest fixture
):
    values, _, _ = rendered_defaults
    assert values["openbao_ingress_critical_mount"] == INGRESS
    isolated_mounts = _render_value(
        values, values["openbao_kv_isolated_mounts"]
    )
    assert INGRESS in isolated_mounts
    assert INGRESS not in [mount["path"] for mount in _mounts(values)]

    declaration = _named_task(
        MOUNT_TASKS,
        "Assert the existing isolated root mount remains declared",
    )
    expression = declaration["ansible.builtin.assert"]["that"][0]
    variables = {
        "openbao_ingress_critical_mount": INGRESS,
        "openbao_kv_isolated_mounts": isolated_mounts,
    }
    assert condition(expression, variables)
    assert not condition(expression, {
        "openbao_ingress_critical_mount": INGRESS,
        "openbao_kv_isolated_mounts": [],
    })


def test_broad_grants_skip_flagged_and_restricted_mounts(
    rendered_defaults, monkeypatch,  # noqa: F811 - pytest fixture
):
    values, _, _ = rendered_defaults
    _set_restricted(monkeypatch)
    paths = [mount["path"] for mount in _mounts(values)]

    for template in ("ai-global-read-policy.hcl.j2", "operator-human-policy.hcl.j2"):
        read_all = {
            path: _capabilities(body)
            for path, body in _stanzas(_render(TEMPLATES / template, values))
        }
        # Only an exactly-read data grant marks a read-all mount: operator-human
        # also manages the flagged zones, with broader capabilities on data/*.
        read_mounts = {
            path for path in paths if read_all.get(f"{path}/data/*") == ["read"]
        }
        assert read_mounts == set(paths) - {
            "ext-slack", "int-media", "ext-media", "ext-smarthome", "ext-ai",
            "ext-critical", "ext-dns", "admin", RESTRICTED,
        }, template
        assert not any(
            path.startswith(f"{RESTRICTED}/") for path in read_all
        ), template

    age_policy = dict(_stanzas(_render(TEMPLATES / "secret-age-audit-policy.hcl.j2", values)))
    age_mounts = {path for path in paths if f"{path}/metadata/*" in age_policy}
    assert age_mounts == set(paths) - {"config", "admin", "state", RESTRICTED}
    assert "ext-media" in age_mounts
    assert "ext-smarthome" in age_mounts

    script = (TEMPLATES / "openbao-secret-age.sh.j2").read_text(encoding="utf-8")
    expression = re.search(r'^KV_MOUNTS="(.*)"$', script, re.MULTILINE).group(1)
    assert set(_render_value(values, expression).split()) == age_mounts


def test_ai_admin_reaches_every_mount_including_restricted_ones(
    rendered_defaults, monkeypatch,  # noqa: F811 - pytest fixture
):
    values, _, _ = rendered_defaults
    _set_restricted(monkeypatch)
    stanzas = dict(_stanzas(_render(TEMPLATES / "ai-admin-policy.hcl.j2", values)))
    for path in [mount["path"] for mount in _mounts(values)]:
        assert _capabilities(stanzas[f"{path}/*"]) == FULL, path
    assert f"{RESTRICTED}/*" in stanzas and "admin/*" in stanzas


def test_mount_assert_refuses_a_restricted_path_that_is_not_one_lowercase_segment():
    tasks = yaml.safe_load(MOUNT_TASKS.read_text(encoding="utf-8"))
    checks = next(
        item for item in tasks
        if item.get("name") == "Assert the declared KV mounts are distinct and outside the control plane"
    )["ansible.builtin.assert"]["that"]
    shape = next(check for check in checks if "reject('match'" in check)

    def accepts(*paths):
        return condition(shape, {"openbao_kv_mounts": [{"path": path} for path in paths]})

    assert accepts("int", "ext-saas", RESTRICTED)
    for bad in ("Restricted", "restricted/zone", "-restricted", "restricted zone", ""):
        assert not accepts("int", bad), bad

    distinct = next(check for check in checks if "unique" in check)
    # A restricted mount that repeats a zone mount's path is refused too.
    assert condition(distinct, {"openbao_kv_mounts": [{"path": "int"}, {"path": RESTRICTED}]})
    assert not condition(distinct, {"openbao_kv_mounts": [{"path": "int"}, {"path": "int"}]})

    # So is a restricted mount named like an isolated store.
    isolated = next(
        check for check in checks
        if check.startswith("openbao_kv_isolated_mounts | select('in', openbao_kv_mounts")
    )
    tier_mount = yaml.safe_load(TIER_DEFAULTS.read_text(encoding="utf-8"))["openbao_agent_tier_mount"]

    def keeps_isolated_out(*paths):
        return condition(isolated, {
            "openbao_kv_isolated_mounts": [tier_mount, INGRESS],
            "openbao_kv_mounts": [{"path": path} for path in paths],
        })

    assert keeps_isolated_out("int", RESTRICTED)
    assert not keeps_isolated_out(INGRESS)
    assert not keeps_isolated_out("int", tier_mount)


def test_existing_root_mount_is_declared_and_excluded_from_broad_policies(
    rendered_defaults, monkeypatch,  # noqa: F811 - pytest fixture
):
    values, _, _ = rendered_defaults
    _set_restricted(monkeypatch)
    assert values["openbao_ingress_critical_mount"] == INGRESS
    assert values["openbao_ingress_namespace"] == (
        "{{ openbao_platform_env.OPENBAO_INGRESS_NAMESPACE | default('') }}"
    )
    assert _render_value(values, values["openbao_ingress_namespace"], openbao_platform_env={}) == ""
    assert _render_value(
        values,
        values["openbao_ingress_namespace"],
        openbao_platform_env={"OPENBAO_INGRESS_NAMESPACE": "fixture-ingress"},
    ) == "fixture-ingress"

    assert INGRESS in _render_value(values, values["openbao_kv_isolated_mounts"])

    # Only the guard and scoped ingress policies refer to the isolated mount.
    for template in sorted(TEMPLATES.glob("*.hcl.j2")):
        if (
            template.name in {
                "ai-admin-guard-policy.hcl.j2",
                "llm-edge-policy.hcl.j2",
                "terrakube-tf-cloudflare-ingress-policy.hcl.j2",
            }
            or template.name.startswith("ingress-ns-")
        ):
            # These templates own the permitted grants on the isolated mount.
            continue
        source = template.read_text(encoding="utf-8")
        assert "openbao_ingress_critical_mount" not in source, template.name
        assert INGRESS not in source, template.name

    # The broad root policies, rendered, do not reach it through a derived list.
    for template in (
        "ai-admin-policy.hcl.j2",
        "ai-global-read-policy.hcl.j2",
        "apps-policy.hcl.j2",
        "operator-human-policy.hcl.j2",
        "openbao-reconcile-policy.hcl.j2",
        "secret-age-audit-policy.hcl.j2",
    ):
        assert INGRESS not in _render(TEMPLATES / template, values), template

    guard = dict(_stanzas(_render(TEMPLATES / "ai-admin-guard-policy.hcl.j2", values)))
    for path in (
        f"sys/mounts/{INGRESS}",
        f"sys/mounts/{INGRESS}/*",
        f"{INGRESS}/*",
    ):
        assert _capabilities(guard[path]) == ["deny"]

    # Agent read-all tiers cannot list the full mount table (only the ACL-filtered UI listing).
    agent_read = dict(_stanzas(_render(TEMPLATES / "ai-global-read-policy.hcl.j2", values)))
    assert "sys/mounts" not in agent_read
    assert "sys/internal/ui/mounts" in agent_read
    human_read = dict(_stanzas(_render(TEMPLATES / "operator-human-policy.hcl.j2", values)))
    assert "sys/mounts" in human_read


def test_ingress_namespace_policies_render_only_exact_paths(rendered_defaults):
    values, _, _ = rendered_defaults
    expected_paths = {
        "ingress-ns-writer-policy.hcl.j2": {
            f"{INGRESS}/data/{values['openbao_ingress_tunnel_connector_rw_path']}",
            f"{INGRESS}/data/{values['openbao_ingress_public_ingress_rw_path']}",
            f"{INGRESS}/metadata/{values['openbao_ingress_tunnel_connector_rw_path']}",
            f"{INGRESS}/metadata/{values['openbao_ingress_public_ingress_rw_path']}",
        },
        "ingress-ns-connector-reader-policy.hcl.j2": {
            f"{INGRESS}/data/{values['openbao_ingress_tunnel_connector_rw_path']}",
        },
    }
    templates = sorted(TEMPLATES.glob("ingress-ns-*.hcl.j2"))
    assert {template.name for template in templates} == set(expected_paths)

    for template in templates:
        rendered = _render(template, values)
        stanzas = dict(_stanzas(rendered))
        assert set(stanzas) == expected_paths[template.name]
        assert all(path.startswith(f"{INGRESS}/") for path in stanzas)
        assert all("*" not in path and "+" not in path for path in stanzas)

    writer = dict(_stanzas(_render(TEMPLATES / "ingress-ns-writer-policy.hcl.j2", values)))
    assert _capabilities(
        writer[f"{INGRESS}/data/{values['openbao_ingress_tunnel_connector_rw_path']}"]
    ) == ["create", "update", "read"]
    assert _capabilities(
        writer[f"{INGRESS}/data/{values['openbao_ingress_public_ingress_rw_path']}"]
    ) == ["read"]
    for path in (
        f"{INGRESS}/metadata/{values['openbao_ingress_tunnel_connector_rw_path']}",
        f"{INGRESS}/metadata/{values['openbao_ingress_public_ingress_rw_path']}",
    ):
        assert _capabilities(writer[path]) == ["read"]

    reader = dict(_stanzas(_render(TEMPLATES / "ingress-ns-connector-reader-policy.hcl.j2", values)))
    assert _capabilities(
        reader[f"{INGRESS}/data/{values['openbao_ingress_tunnel_connector_rw_path']}"]
    ) == ["read"]


def test_ingress_namespace_provisioning_is_gated_to_configured_provisioning_runs():
    tasks = ROLE / "tasks/init/03-kv-mounts-and-seed-secrets.yml"
    debug = _named_task(tasks, "Report that ingress namespace provisioning is not configured")
    provision = _named_task(tasks, "Provision the public-ingress namespace contents")

    def runs(task, variables):
        conditions = task.get("when", [])
        if not isinstance(conditions, list):
            conditions = [conditions]
        return all(condition(item, variables) for item in conditions)

    assert runs(debug, {"openbao_ingress_namespace": ""})
    assert not runs(debug, {"openbao_ingress_namespace": "fixture-ingress"})

    assert not runs(provision, {
        "openbao_ingress_namespace": "",
        "openbao_reconcile_mode": False,
        "openbao_bounded_rbac_mode": False,
    })
    assert runs(provision, {
        "openbao_ingress_namespace": "fixture-ingress",
        "openbao_reconcile_mode": False,
        "openbao_bounded_rbac_mode": False,
    })
    assert not runs(provision, {
        "openbao_ingress_namespace": "fixture-ingress",
        "openbao_reconcile_mode": True,
        "openbao_bounded_rbac_mode": False,
    })
    assert not runs(provision, {
        "openbao_ingress_namespace": "fixture-ingress",
        "openbao_reconcile_mode": False,
        "openbao_bounded_rbac_mode": True,
    })


def test_ingress_namespace_policies_are_written_when_missing_or_changed(rendered_defaults):
    values, _, _ = rendered_defaults
    write = _named_task(
        INGRESS_NAMESPACE_TASKS,
        "Write public-ingress namespace policies that are absent or changed",
    )
    expression = write["when"]
    template = TEMPLATES / "ingress-ns-writer-policy.hcl.j2"
    expected = _render(template, values)

    def should_write(status, policy_response):
        variables = dict(values)
        item = {"status": status, "item": {"template": str(template.resolve())}}
        if policy_response is not None:
            item["json"] = policy_response
        variables["item"] = item
        return condition(expression, variables)

    assert should_write(404, None)
    assert should_write(200, {"data": {"policy": "stale policy text"}})
    assert not should_write(200, {"data": {"policy": expected}})


def test_a_blank_restricted_mounts_variable_declares_no_restricted_mount(
    rendered_defaults, monkeypatch,  # noqa: F811 - pytest fixture
):
    values, _, _ = rendered_defaults
    monkeypatch.delenv("OPENBAO_KV_RESTRICTED_MOUNTS", raising=False)
    unset = _mounts(values)
    for blank in ("", "   ", "\n"):
        monkeypatch.setenv("OPENBAO_KV_RESTRICTED_MOUNTS", blank)
        assert _mounts(values) == unset, repr(blank)
