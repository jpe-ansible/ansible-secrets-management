"""Agent-tier reader and reconcile grants stay on their declared leaves."""

from pathlib import Path
import re

import jinja2
import yaml

from _agent_app_logins import AGENT_APP_LOGINS, agent_tier_values

ROOT = Path(__file__).resolve().parents[1]
DEFAULTS = ROOT / "roles/openbao/defaults/main"
TEMPLATES = ROOT / "roles/openbao/templates"
# The readers 05k listed by hand before it derived them from agent_callers_app_logins.
HAND_LISTED_READERS = ROOT / "tests/fixtures/agent_tier_readers_hand_list.yml"


def _defaults():
    values = {}
    for path in sorted(DEFAULTS.glob("*.yml")):
        values.update(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    values.update(agent_tier_values())
    return values


def _render(expression, values):
    templar = jinja2.Environment(undefined=jinja2.StrictUndefined)
    templar.filters["combine"] = lambda left, right: {**left, **right}
    return templar.from_string(expression).render(**values)


def _grants(rendered):
    return {
        (path, tuple(re.findall(r'"([^"]+)"', capabilities)))
        for path, capabilities in re.findall(
            r'path "([^"]+)"\s*\{\s*capabilities\s*=\s*\[([^]]+)\]\s*\}',
            rendered,
        )
    }


def test_generated_credentials_are_declared_only_on_agent_tier_leaves():
    values = _defaults()
    generated = _render(values["openbao_app_agent_tier_generated_app_secrets"], values)
    generated = yaml.safe_load(generated)
    base = values["openbao_generated_app_secrets"]
    for reader in values["openbao_app_agent_tier_readers"]:
        if reader.get("generated_fields"):
            assert generated[f"agent-tier-{reader['tier']}"] == reader["generated_fields"]
        if reader.get("login_fields"):
            assert generated[f"agent-tier-login-{reader['tier']}"] == reader["login_fields"]
        for field in reader.get("generated_fields", []) + reader.get("login_fields", []):
            assert sum(field in fields for fields in generated.values()) == 1
            assert field not in base.get("vikunja", [])
            assert field not in base.get("zammad", [])


def test_agent_tier_mount_is_provisioned_outside_shared_wildcard_mounts():
    values = _defaults()
    assert values["openbao_agent_tier_mount"] not in {
        mount["path"] for mount in values["openbao_kv_zone_mounts"]
    }
    assert "{{ openbao_agent_tier_mount }}" in values["openbao_kv_isolated_mounts"]
    task = (ROOT / "roles/openbao/tasks/init/03-kv-mounts-and-seed-secrets.yml").read_text(
        encoding="utf-8"
    )
    assert "Enable the isolated KV v2 mounts (add-if-missing)" in task
    assert 'loop: "{{ openbao_kv_isolated_mounts }}"' in task


def test_reader_policy_grants_only_its_exact_data_and_metadata_leaf():
    values = _defaults()
    assert values["openbao_app_agent_tier_login_paths"] == [
        reader["login_path"]
        for reader in values["openbao_app_agent_tier_readers"]
        if reader.get("login_path")
    ]
    source = (TEMPLATES / "app-agent-tier-reader-policy.hcl.j2").read_text(
        encoding="utf-8"
    )
    environment = jinja2.Environment()
    environment.filters["comment"] = str
    for reader in values["openbao_app_agent_tier_readers"]:
        rendered = environment.from_string(source).render(
            ansible_managed="", openbao_agent_tier_mount="agent-tier", item=reader
        )
        assert _grants(rendered) == {
            (f"agent-tier/data/{reader['tier']}", ("read",)),
            (f"agent-tier/metadata/{reader['tier']}", ("read",)),
        }
        if reader.get("login_path"):
            assert reader["login_path"] not in rendered
            assert not any(reader["login_path"] in path for path, _caps in _grants(rendered))
        assert not any("list" in capabilities for _path, capabilities in _grants(rendered))
        for other in values["openbao_app_agent_tier_readers"]:
            if other["tier"] != reader["tier"]:
                assert f"/{other['tier']}\"" not in rendered


def test_each_reader_derives_from_its_app_login_row_in_row_order():
    readers = _defaults()["openbao_app_agent_tier_readers"]
    assert [reader["tier"] for reader in readers] == [row["tier"] for row in AGENT_APP_LOGINS]
    for row, reader in zip(AGENT_APP_LOGINS, readers):
        assert reader["cidr_class"] == "machine_or_workstation"
        assert reader.get("login_path") == (row["login_path"] or None)
        assert reader.get("login_fields") == (
            [row["secret_field"]] if row["credential"] == "password" else None
        )
        assert reader.get("generated_fields") == (
            [row["secret_field"]] if row["credential"] == "generated" else None
        )
    assert {
        reader["tier"]: reader["trust_class"]
        for reader in readers
        if reader["trust_class"] != "trusted-agent-read"
    } == {"vikunja-read": "untrusted-sandbox"}


def test_hand_listed_readers_render_unchanged_and_only_caller_logins_are_added():
    hand_listed = yaml.safe_load(HAND_LISTED_READERS.read_text(encoding="utf-8"))
    readers = {reader["tier"]: reader for reader in _defaults()["openbao_app_agent_tier_readers"]}
    for reader in hand_listed:
        # Same keys in the same order and the same values, so every grant renders byte-identical.
        assert list(readers[reader["tier"]].items()) == list(reader.items())
    added = set(readers) - {reader["tier"] for reader in hand_listed}
    assert added == {row["tier"] for row in AGENT_APP_LOGINS if row["caller"]}


def test_reconcile_grant_has_no_list_or_other_agent_tier_path():
    values = _defaults()
    source = (TEMPLATES / "openbao-reconcile-policy.hcl.j2").read_text(
        encoding="utf-8"
    )
    loop = re.search(
        r"{% for reader in openbao_app_agent_tier_readers %}.*?{% endfor %}",
        source,
        re.DOTALL,
    )
    assert loop
    rendered = jinja2.Environment().from_string(loop.group(0)).render(
        openbao_agent_tier_mount="agent-tier",
        openbao_app_agent_tier_readers=values["openbao_app_agent_tier_readers"],
    )
    expected = set()
    for reader in values["openbao_app_agent_tier_readers"]:
        expected.add(
            (f"agent-tier/data/{reader['tier']}", ("create", "read", "update"))
        )
        expected.add((f"agent-tier/metadata/{reader['tier']}", ("read",)))
        if reader.get("login_path"):
            expected.add(
                (f"agent-tier/data/{reader['login_path']}", ("create", "read", "update"))
            )
            expected.add((f"agent-tier/metadata/{reader['login_path']}", ("read",)))
    assert _grants(rendered) == expected
    assert "list" not in rendered
    assert "*" not in rendered
    assert "+" not in rendered
    assert source.count("openbao_agent_tier_mount") == 4
