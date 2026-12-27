"""One-leaf app-agent readers each get their own AppRole and read only their own leaf."""

import json
from pathlib import Path
import re

import yaml
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from _agent_app_logins import _trust, agent_tier_values

ROOT = Path(__file__).resolve().parents[1]
DEFAULTS = ROOT / "roles/openbao/defaults/main"
TEMPLATES = ROOT / "roles/openbao/templates"
WEBHOOK_APP = agent_tier_values()["openbao_zammad_task_webhook_app"]
LEAVES = {
    "app-agent-youtrack-clerk-write": ("int", "youtrack/youtrack-clerk/rw"),
    "app-agent-youtrack-eval-write": ("int", "youtrack/youtrack-eval/rw"),
    f"app-agent-{WEBHOOK_APP}": ("secret", f"apps/{WEBHOOK_APP}"),
}


def _values():
    values = {}
    for path in sorted(DEFAULTS.glob("*.yml")):
        values.update(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    values.update(agent_tier_values())
    return values


def _render(name, values):
    templar = Templar(loader=DataLoader())
    templar.available_variables = _trust(values)
    return json.loads(json.dumps(templar.template(_trust(values[name]))))


def _grants(rendered):
    return {
        (path, tuple(re.findall(r'"([^"]+)"', capabilities)))
        for path, capabilities in re.findall(
            r'path "([^"]+)"\s*\{\s*capabilities\s*=\s*\[([^]]+)\]\s*\}', rendered
        )
    }


def test_each_exact_leaf_reader_has_its_own_approle_and_policy():
    values = _values()
    approles = {role["name"]: role for role in _render("openbao_app_agent_tier_reader_approles", values)}
    policies = {entry["name"]: entry for entry in _render("openbao_app_agent_tier_reader_policies", values)}
    for name in LEAVES:
        assert approles[name]["policy"] == name
        assert policies[name]["template"] == "app-agent-exact-leaf-reader-policy.hcl.j2"


def test_each_exact_leaf_policy_reads_only_its_own_leaf():
    values = _values()
    policies = {entry["name"]: entry for entry in _render("openbao_app_agent_tier_reader_policies", values)}
    for name, (mount, leaf) in LEAVES.items():
        source = (TEMPLATES / policies[name]["template"]).read_text(encoding="utf-8").replace(
            "{{ ansible_managed | comment }}", "")
        rendered = Templar(loader=DataLoader(), variables=_trust(
            {**values, "item": policies[name]})).template(_trust(source))
        assert _grants(rendered) == {
            (f"{mount}/data/{leaf}", ("read",)),
            (f"{mount}/metadata/{leaf}", ("read",)),
        }
        assert rendered.count('path "') == 2


def test_agent_tier_policies_keep_their_agent_tier_leaf():
    values = _values()
    policies = {entry["name"]: entry for entry in _render("openbao_app_agent_tier_reader_policies", values)}
    for reader in values["openbao_app_agent_tier_readers"]:
        entry = policies["app-agent-" + reader["tier"]]
        assert entry["template"] == "app-agent-tier-reader-policy.hcl.j2"
        assert (entry["mount"], entry["path"]) == (values["openbao_agent_tier_mount"], reader["tier"])


def test_rotation_delivers_every_exact_leaf_reader():
    names = _render("openbao_secrets_domain_approle_names", _values())
    for name in LEAVES:
        assert names.count(name) == 1
