"""The Hermes agent roster drives every per-agent identity fact byte-identically.

tests/fixtures/hermes_agent_roster_golden.json is the develop output for the
roster agents' policies and AppRole definitions, captured with this module's
fixture environment (three platform-env scenarios, one per guest-bind state).
Every aggregate the roster projects — policy rows and rendered policy bodies,
AppRole entries, CLI parameters, TTL overrides, trust classes, guest binds —
must stay equal to it. A new roster entry must yield every roster-derived
identity fact; the 07b splice rows, the 07c policy row, the 01c router-key
leaf and the 04 Slack app row stay per-agent declarations until the base-list
order constraint is lifted (see 05k-hermes-agent-roster.yml).
"""

import json

import pytest
import yaml

from openbao_reconcile_bounds_helpers import (
    DEFAULTS,
    ROOT,
    TEMPLATES,
    _named_task,
    _render,
    _render_value,
    _stanzas,
)

from _agent_app_logins import agent_tier_values

ROSTER_POLICY_TASKS = ROOT / "roles/openbao/tasks/init/08-policy-declaration-assertions.yml"

GOLDEN = json.loads(
    (ROOT / "tests/fixtures/hermes_agent_roster_golden.json").read_text(encoding="utf-8")
)

SCENARIO_CIDRS = {
    "pepper_cidr_platform": {"OPENBAO_PEPPER_SECRET_ID_CIDR": "pepper-fixture-cidr"},
    "both_cidrs_platform": {
        "OPENBAO_PEPPER_SECRET_ID_CIDR": "pepper-fixture-cidr",
        "OPENBAO_HERMES_PRIVATE_AGENT_SECRET_ID_CIDR": "private-fixture-cidr",
        "OPENBAO_JARVIS_SECRET_ID_CIDR": "jarvis-fixture-cidr",
    },
    "no_cidrs": {},
}

# roster key -> (policy-name variable, AppRole-name variable, golden agent key)
ROSTER_IDENTITY_VARS = {
    "hermes-private-agent": (
        "openbao_hermes_private_agent_policy_name",
        "openbao_hermes_private_agent_approle_name",
        "hermes-private-agent",
    ),
    "pepper": ("openbao_pepper_policy_name", "openbao_pepper_approle_name", "pepper"),
    "donna": ("openbao_ai_donna_policy_name", "openbao_ai_donna_approle_name", "ai-donna"),
    "jarvis": ("openbao_jarvis_policy_name", "openbao_jarvis_approle_name", "jarvis"),
}

PEPPER_MOUNT_INPUTS = (
    "OPENBAO_GITHUB_PEPPER_APP_ID",
    "OPENBAO_GITHUB_PEPPER_APP_PRIVATE_KEY",
    "OPENBAO_GITHUB_PEPPER_REPOSITORY",
    "OPENBAO_GITHUB_PEPPER_REPOSITORIES",
    "OPENBAO_GITHUB_OPENHANDS_APP_ID",
    "OPENBAO_GITHUB_OPENHANDS_APP_PRIVATE_KEY",
    "OPENBAO_GITHUB_OPENHANDS_WRITE_ORGS",
    "OPENBAO_GITHUB_OPENHANDS_WRITE_WORKFLOWS",
)


@pytest.fixture(autouse=True)
def pin_roster_env(monkeypatch):
    for name in (
        "OPENBAO_HERMES_PRIVATE_AGENT_SECRET_ID_CIDR",
        "OPENBAO_PEPPER_SECRET_ID_CIDR",
        "OPENBAO_JARVIS_SECRET_ID_CIDR",
        "OPENBAO_DIFY_AGENT_CIDR",
        "OPENBAO_SANDBOX_AGENT_CIDRS",
        "OPENBAO_AI_RUNNER_SECRET_ID_CIDR",
        "OPENBAO_AI_SANDBOX_SECRET_ID_CIDR",
        "OPENBAO_OPENHANDS_SECRET_ID_CIDR",
        "OPENBAO_AGENTGATEWAY_OPENHANDS_MINT_SECRET_ID_CIDR",
        "OPENBAO_DIFY_SECRET_ID_ISSUER_SECRET_ID_CIDR",
        *PEPPER_MOUNT_INPUTS,
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENBAO_TERRAKUBE_NETWORK_WORKSPACE", "fixture-network")
    monkeypatch.setenv("OPENBAO_TERRAKUBE_AWS_WORKSPACE", "fixture-aws")


def _roster_values(platform_env):
    values = {}
    for path in sorted(DEFAULTS.glob("*.yml")):
        values.update(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    values.update(agent_tier_values())
    values.update(
        ansible_managed="test fixture",
        openbao_platform_env=platform_env,
        llm_router_key_catalog_facts={"openbao_router_key_catalog": {}},
    )
    return values


@pytest.mark.parametrize("scenario", sorted(GOLDEN))
def test_roster_agents_render_the_develop_golden(scenario):
    values = _roster_values(SCENARIO_CIDRS[scenario])
    golden = GOLDEN[scenario]
    policies = _render_value(values, "{{ openbao_policies }}")
    approles = _render_value(values, "{{ openbao_approles }}")
    classes = _render_value(values, "{{ openbao_approle_class_map }}")
    cidr_classes = _render_value(values, "{{ openbao_approle_cidr_class_map }}")
    cli_parameters = _render_value(values, "{{ openbao_approle_cli_parameters }}")
    ttls = _render_value(values, "{{ openbao_approle_secret_id_ttl_overrides }}")

    assert [policy["name"] for policy in policies] == golden["policy_names"]
    assert [role["name"] for role in approles] == golden["approle_names"]
    assert _render_value(values, "{{ openbao_platform_bind_keys }}") == golden["platform_bind_keys"]
    assert _render_value(values, "{{ openbao_approle_secret_id_ttl_overrides }}") == golden["ttl_overrides"]
    assert classes == golden["class_map"]
    assert _render_value(values, "{{ openbao_secrets_domain_approle_names }}") == (
        golden["secrets_domain_approle_names"]
    )
    assert _render_value(values, "{{ openbao_roster_agent_ai_leaf_names }}") == (
        golden["roster_agent_ai_leaf_names"]
    )

    for _roster_key, (policy_var, approle_var, golden_key) in ROSTER_IDENTITY_VARS.items():
        facts = golden["agents"][golden_key]
        policy_name = _render_value(values, "{{ %s }}" % policy_var)
        approle_name = _render_value(values, "{{ %s }}" % approle_var)
        assert policy_name == facts["policy_name"]
        assert approle_name == facts["approle_name"]

        entries = [policy for policy in policies if policy["name"] == policy_name]
        assert entries == facts["policy_entry"]
        assert entries, facts
        assert _render(TEMPLATES / entries[0]["template"], dict(values, item=entries[0])) == (
            facts["policy_body"]
        )

        assert [role for role in approles if role["name"] == approle_name] == facts["approle_entry"]
        assert cli_parameters.get(approle_name) == facts["cli_parameters"]
        assert classes.get(approle_name) == facts["class"]
        assert cidr_classes.get(approle_name) == facts["cidr_class"]
        assert ttls.get(approle_name) == facts["ttl_override"]

        guest_var = {
            "hermes-private-agent": "openbao_hermes_private_agent_approles",
            "pepper": "openbao_pepper_approles",
            "jarvis": "openbao_jarvis_approles",
        }.get(golden_key)
        if guest_var is not None:
            assert _render_value(values, "{{ %s }}" % guest_var) == facts["approles_list"]
        cidr_var = {
            "hermes-private-agent": "openbao_hermes_private_agent_secret_id_cidr",
            "pepper": "openbao_pepper_secret_id_cidr",
            "jarvis": "openbao_jarvis_secret_id_cidr",
        }.get(golden_key)
        if cidr_var is not None:
            assert _render_value(values, "{{ %s }}" % cidr_var) == facts["cidr_value"]


def test_every_roster_entry_declares_a_complete_identity():
    values = _roster_values(SCENARIO_CIDRS["both_cidrs_platform"])
    roster = _render_value(values, "{{ openbao_hermes_agent_roster }}")
    policies = _render_value(values, "{{ openbao_policies }}")
    approles = _render_value(values, "{{ openbao_approles }}")
    classes = _render_value(values, "{{ openbao_approle_class_map }}")
    ttls = _render_value(values, "{{ openbao_approle_secret_id_ttl_overrides }}")
    kv_mount = _render_value(values, "{{ openbao_kv_mount }}")
    guest_defaults = _render_value(values, "{{ openbao_hermes_guest_agent_approle_defaults }}")

    assert set(roster) == set(ROSTER_IDENTITY_VARS)
    for key, (policy_var, approle_var, _golden_key) in ROSTER_IDENTITY_VARS.items():
        entry = roster[key]
        assert (TEMPLATES / entry["policy_template"]).exists()
        assert entry["kv_read_paths"]
        assert _render_value(values, "{{ %s }}" % policy_var) == entry["policy_name"]
        assert _render_value(values, "{{ %s }}" % approle_var) == entry["approle_name"]

        policy = next(policy for policy in policies if policy["name"] == entry["policy_name"])
        stanzas = dict(
            _stanzas(_render(TEMPLATES / policy["template"], dict(values, item=policy)))
        )
        for kv_path in entry["kv_read_paths"]:
            assert kv_mount + "/data/" + kv_path in stanzas, key
        for zone_leaf in entry.get("zone_read_paths", []):
            zone_path = "/".join(
                (zone_leaf["service"], zone_leaf.get("instance", "main"), zone_leaf["access"])
            )
            assert zone_leaf["mount"] + "/data/" + zone_path in stanzas, key
            assert zone_leaf["mount"] + "/metadata/" + zone_path in stanzas, key

        role = next(role for role in approles if role["name"] == entry["approle_name"])
        assert classes[entry["approle_name"]] == entry["trust_class"]
        assert ttls[entry["approle_name"]] == _render_value(values, entry["secret_id_ttl"])
        if "secret_id_num_uses" in entry:
            assert role["secret_id_num_uses"] == entry["secret_id_num_uses"]
        else:
            assert role["secret_id_num_uses"] == guest_defaults["secret_id_num_uses"]
        if "secret_id_cidr_env_key" in entry:
            assert role["secret_id_bound_cidrs"] == _render_value(
                values, "{{ openbao_platform_bind_cidrs[%r] }}" % entry["secret_id_cidr_env_key"]
            )
        else:
            assert "secret_id_bound_cidrs" not in role


def test_a_new_roster_entry_drives_the_derived_identity_facts():
    values = _roster_values({"OPENBAO_JARVIS_SECRET_ID_CIDR": "jarvis-fixture-cidr"})
    values["openbao_hermes_agent_roster"] = dict(values["openbao_hermes_agent_roster"])
    values["openbao_hermes_agent_roster"]["jarvis"] = {
        "policy_name": "jarvis",
        "approle_name": "jarvis",
        "policy_template": "agent-read-policy.hcl.j2",
        "trust_class": "trusted-agent-read",
        "secret_id_ttl": "{{ openbao_rotated_domain_secret_id_ttl }}",
        "secret_id_cidr_env_key": "OPENBAO_JARVIS_SECRET_ID_CIDR",
        "kv_read_paths": ["apps/jarvis"],
    }

    guest_approles = _render_value(values, "{{ openbao_hermes_agent_guest_approles }}")
    guest_defaults = _render_value(values, "{{ openbao_hermes_guest_agent_approle_defaults }}")
    assert guest_approles == [
        dict(guest_defaults, name="jarvis", policy="jarvis", secret_id_bound_cidrs="jarvis-fixture-cidr")
    ]

    cidr_keys = _render_value(values, "{{ openbao_hermes_agent_cidr_env_keys }}")
    assert cidr_keys == [
        "OPENBAO_HERMES_PRIVATE_AGENT_SECRET_ID_CIDR",
        "OPENBAO_PEPPER_SECRET_ID_CIDR",
        "OPENBAO_JARVIS_SECRET_ID_CIDR",
    ]
    bind_keys = _render_value(values, "{{ openbao_platform_bind_keys }}")
    assert bind_keys[len(cidr_keys) - 1] == "OPENBAO_JARVIS_SECRET_ID_CIDR"
    assert bind_keys[len(cidr_keys)] == "OPENBAO_DIFY_AGENT_CIDR"

    ttls = _render_value(values, "{{ openbao_approle_secret_id_ttl_overrides }}")
    assert ttls["jarvis"] == values["openbao_rotated_domain_secret_id_ttl"]
    assert _render_value(values, "{{ openbao_hermes_agent_secret_id_ttl_overrides }}")["jarvis"] == (
        values["openbao_rotated_domain_secret_id_ttl"]
    )
    classes = _render_value(values, "{{ openbao_approle_class_map }}")
    assert classes["jarvis"] == "trusted-agent-read"


def test_roster_policy_renders_exact_secret_path_data_and_metadata_stanzas():
    values = _roster_values(SCENARIO_CIDRS["no_cidrs"])
    agent = "example-agent"
    secret_path = {
        "zone": "ext-saas",
        "service": "notion",
        "instance": "example",
        "access": "ro",
    }
    rendered = _render(
        TEMPLATES / "roster-agent-policy.hcl.j2",
        dict(
            values,
            openbao_ai_agents={agent: {"secret_paths": [secret_path]}},
            item={"agent": agent},
        ),
    )

    stanzas = dict(_stanzas(rendered))
    assert stanzas["ext-saas/data/notion/example/ro"].strip() == 'capabilities = ["read"]'
    assert stanzas["ext-saas/metadata/notion/example/ro"].strip() == (
        'capabilities = ["read", "list"]'
    )


def test_roster_policy_without_secret_paths_keeps_its_existing_grants():
    values = _roster_values(SCENARIO_CIDRS["no_cidrs"])
    agent = "example-agent"
    rendered = _render(
        TEMPLATES / "roster-agent-policy.hcl.j2",
        dict(values, openbao_ai_agents={agent: {}}, item={"agent": agent}),
    )

    assert [path for path, _body in _stanzas(rendered)] == [
        "secret/data/ai/example-agent",
        "secret/metadata/ai/example-agent",
        "secret/data/apps/example-agent",
        "secret/metadata/apps/example-agent",
        "secret/data/apps/example-agent-gw",
        "secret/metadata/apps/example-agent-gw",
    ]


def test_roster_secret_path_guard_accepts_configured_non_admin_leaf():
    values = _roster_values(SCENARIO_CIDRS["no_cidrs"])
    task = _named_task(
        ROSTER_POLICY_TASKS,
        "Assert roster secret paths avoid admin access and use configured zones",
    )
    invalid_paths = _render_value(
        values,
        task["vars"]["_openbao_roster_invalid_secret_paths"],
        openbao_ai_agents={
            "example-agent": {
                "secret_paths": [
                    {
                        "zone": "ext-saas",
                        "service": "notion",
                        "instance": "example",
                        "access": "ro",
                    }
                ]
            }
        },
    )
    context = dict(values, _openbao_roster_invalid_secret_paths=invalid_paths)
    assertion = task["ansible.builtin.assert"]

    assert invalid_paths == []
    assert _render_value(context, "{{ " + assertion["that"][0] + " }}") is True


@pytest.mark.parametrize(
    ("secret_path", "reason"),
    [
        (
            {"zone": "ext-saas", "service": "notion", "instance": "example", "access": "admin"},
            "admin access",
        ),
        (
            {"zone": "unknown-zone", "service": "notion", "instance": "example", "access": "ro"},
            "configured KV zone",
        ),
    ],
    ids=["admin-access", "unknown-zone"],
)
def test_roster_secret_path_guard_rejects_admin_and_unknown_zones(secret_path, reason):
    values = _roster_values(SCENARIO_CIDRS["no_cidrs"])
    task = _named_task(
        ROSTER_POLICY_TASKS,
        "Assert roster secret paths avoid admin access and use configured zones",
    )
    invalid_paths = _render_value(
        values,
        task["vars"]["_openbao_roster_invalid_secret_paths"],
        openbao_ai_agents={"example-agent": {"secret_paths": [secret_path]}},
    )
    context = dict(
        values,
        openbao_ai_agents={"example-agent": {"secret_paths": [secret_path]}},
        _openbao_roster_invalid_secret_paths=invalid_paths,
    )
    assertion = task["ansible.builtin.assert"]
    passes = _render_value(context, "{{ " + assertion["that"][0] + " }}")
    failure = _render_value(context, assertion["fail_msg"])

    assert passes is False
    assert "example-agent" in failure
    assert reason in failure
    assert "notion" in failure
