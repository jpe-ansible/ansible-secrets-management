"""openbao_terrakube_base_policies (roles/openbao/defaults/main/07c-base-policies.yml)
generates each Terrakube workspace policy entry from
openbao_terrakube_workspaces instead of nine hand-written rows that referenced
it by list position. This proves the derivation reproduces, exactly, what the
nine hardcoded rows it replaced produced: same names, same order, same
template, and the FULL matching workspace object as `workspace` (not just its
name) -- terrakube-workspace-policy.hcl.j2 reads item.workspace.kv_read /
.api_update / .api_read / .github_mint, all of which live only on the whole
object.

Renders the REAL derivation expression from the real defaults file against the
REAL openbao_terrakube_workspaces list, never a reimplementation of either.
"""

import json
from pathlib import Path
import unittest

import yaml
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from openbao_reconcile_bounds_helpers import (
    TEMPLATES,
    _capabilities,
    _render,
    _render_value,
    _stanzas,
    rendered_defaults,
)
from test_openbao_rbac_policy_render import render as render_policy_pairs

ROOT = Path(__file__).resolve().parents[1]
OPENBAO_DEFAULTS_DIR = ROOT / "roles" / "openbao" / "defaults" / "main"
WORKSPACES_FILE = OPENBAO_DEFAULTS_DIR / "05c-terrakube-and-remaining-domain-names.yml"
BASE_POLICIES_FILE = OPENBAO_DEFAULTS_DIR / "07c-base-policies.yml"


def _workspaces():
    data = yaml.safe_load(WORKSPACES_FILE.read_text(encoding="utf-8"))
    return data["openbao_terrakube_workspaces"]


def _derivation_expr():
    data = yaml.safe_load(BASE_POLICIES_FILE.read_text(encoding="utf-8"))
    return data["openbao_terrakube_base_policies"]


def _render_derived_entries(workspaces):
    templar = Templar(loader=DataLoader())
    templar.available_variables = {"openbao_terrakube_workspaces": workspaces}
    # lookup/template resolution is unused by this expression, but set for
    # parity with how the real task file's Templar is constructed.
    templar._loader.set_basedir(str(ROOT / "roles" / "openbao"))
    return templar.template(trust_as_template(_derivation_expr()))


class TerrakubeBasePoliciesDerivation(unittest.TestCase):
    def test_derived_entry_count_matches_workspace_count(self):
        entries = _render_derived_entries(_workspaces())
        self.assertEqual(len(entries), len(_workspaces()))

    def test_derived_names_are_terrakube_prefixed_workspace_names_in_order(self):
        # Ground truth is openbao_terrakube_workspaces itself, never a second,
        # hand-typed copy of its names here -- a copy is exactly the
        # position-coupling this derivation replaced, and re-embeds real
        # workspace names in a test file (disclosure-denylist hit).
        workspaces = _workspaces()
        entries = _render_derived_entries(workspaces)
        names = [e["name"] for e in entries]
        expected = ["terrakube-" + w["name"] for w in workspaces]
        self.assertEqual(names, expected)

    def test_every_entry_uses_the_terrakube_workspace_template(self):
        entries = _render_derived_entries(_workspaces())
        for entry in entries:
            self.assertEqual(entry["template"], "terrakube-workspace-policy.hcl.j2")

    def test_each_entrys_workspace_is_the_full_matching_workspace_object(self):
        workspaces = _workspaces()
        entries = _render_derived_entries(workspaces)
        for entry, workspace in zip(entries, workspaces):
            self.assertEqual(entry["name"], "terrakube-" + workspace["name"])
            self.assertEqual(entry["workspace"], workspace)


def test_network_workspace_reads_the_unifi_terrakube_leaf(rendered_defaults):
    # The workspace's own UniFi controller credential on its exact leaf, while
    # the shared infrastructure/unifi read stays until a later cutover.
    values, _, policies = rendered_defaults
    workspace_name = _render_value(values, values["openbao_terrakube_network_workspace"])
    entry = next(policy for policy in policies
                 if policy["template"] == "terrakube-workspace-policy.hcl.j2"
                 and policy["workspace"]["name"] == workspace_name)
    assert "infrastructure/unifi" in entry["workspace"]["kv_read"]
    assert "unifi/main/terrakube" in entry["workspace"]["kv_read"]
    stanzas = {
        path: _capabilities(body)
        for path, body in _stanzas(render_policy_pairs([entry])[0]["value"])
    }
    assert stanzas["secret/data/unifi/main/terrakube"] == ["read"]


def test_exactly_scoped_workspaces_are_not_in_config_write_workspaces(rendered_defaults):
    values, _, _ = rendered_defaults
    config_write_workspaces = _render_value(
        values, values["openbao_config_write_terrakube_workspaces"]
    )
    assert not {"slack-apps", "tf-agents", "tf-hermes"} & set(config_write_workspaces)


def test_tf_cloudflare_is_not_in_config_write_workspaces(rendered_defaults):
    values, _, _ = rendered_defaults
    assert "tf-cloudflare" not in _render_value(
        values, values["openbao_config_write_terrakube_workspaces"]
    )


def test_tofu_proxmox_is_not_granted_broad_config_write(rendered_defaults):
    values, _, policies = rendered_defaults
    workspace = next(
        policy["workspace"] for policy in policies
        if policy["name"] == "terrakube-tofu-proxmox"
    )
    config_write_workspaces = _render_value(
        values, values["openbao_config_write_terrakube_workspaces"]
    )

    assert workspace["name"] not in config_write_workspaces
    role = json.loads(
        _render(
            TEMPLATES / "terrakube-workspace-jwt-role.json.j2",
            dict(values, terrakube_workspace=workspace),
        )
    )
    assert role["policies"] == sorted(
        ["terrakube-tofu-proxmox", *workspace.get("additional_policies", [])]
    )


def test_tf_cloudflare_jwt_role_has_exactly_its_two_policies(rendered_defaults):
    values, _, policies = rendered_defaults
    workspace = next(p["workspace"] for p in policies
                     if p["name"] == "terrakube-tf-cloudflare")
    role = json.loads(_render(
        TEMPLATES / "terrakube-workspace-jwt-role.json.j2",
        dict(values, terrakube_workspace=workspace),
    ))
    assert role["policies"] == [
        "terrakube-tf-cloudflare", "terrakube-tf-cloudflare-ingress"
    ]


def test_slack_apps_policy_has_only_read_grants_and_token_self_access(rendered_defaults):
    values, _, policies = rendered_defaults
    policy = next(policy for policy in policies if policy["name"] == "terrakube-slack-apps")
    rendered_policy = _render(TEMPLATES / policy["template"], dict(values, item=policy))
    stanzas = {
        path: _capabilities(body)
        for path, body in _stanzas(rendered_policy)
    }
    assert stanzas == {
        "auth/token/lookup-self": ["read"],
        "auth/token/renew-self": ["update"],
        "auth/token/revoke-self": ["update"],
        "config/data/slack/apps": ["read"],
        "secrets-external/data/slack/workspace/config": ["read"],
    }


def test_tf_cloudflare_workspace_attaches_exact_ingress_policy(rendered_defaults):
    values, _, policies = rendered_defaults
    workspace = next(
        policy["workspace"] for policy in policies
        if policy["name"] == "terrakube-tf-cloudflare"
    )
    assert workspace["additional_policies"] == ["terrakube-tf-cloudflare-ingress"]

    ingress_policy = next(
        policy for policy in policies
        if policy["name"] == "terrakube-tf-cloudflare-ingress"
    )
    rendered_policy = _render(
        TEMPLATES / ingress_policy["template"], dict(values, item=ingress_policy)
    )
    stanzas = {
        path: _capabilities(body)
        for path, body in _stanzas(rendered_policy)
    }
    assert stanzas == {
        "ext-critical-ingress/data/cloudflare/public-ingress/rw": ["read"],
        "ext-critical-ingress/data/cloudflare/tunnel-connector/*": [
            "create", "update"
        ],
    }


def test_homelab_apps_workspace_gets_provider_reads_and_arrangement_secret_grant(
    rendered_defaults,
):
    values, _, policies = rendered_defaults
    workspace_name = "tf-homelab-apps-biz-docker"
    arrangement_policy_name = values["openbao_arrangement_policy_prefix"] + workspace_name
    workspace_policy = next(
        policy for policy in policies
        if policy["name"] == "terrakube-" + workspace_name
    )
    workspace = workspace_policy["workspace"]

    assert workspace["kv_read"] == ["infrastructure/proxmox", "platform/object-storage"]
    assert workspace["additional_policies"] == [arrangement_policy_name]
    assert workspace_name not in _render_value(
        values, values["openbao_config_write_terrakube_workspaces"]
    )

    role = json.loads(
        _render(
            TEMPLATES / "terrakube-workspace-jwt-role.json.j2",
            dict(values, terrakube_workspace=workspace),
        )
    )
    assert role["bound_audiences"] == [values["openbao_terrakube_jwt_audience"]]
    assert role["bound_claims"] == {
        "sub": "organization:dryvist:workspace:" + workspace_name,
    }
    assert role["token_ttl"] == values["openbao_terrakube_jwt_token_ttl"]
    assert role["policies"] == sorted(
        ["terrakube-" + workspace_name, arrangement_policy_name]
    )

    rendered_base_policy = _render(
        TEMPLATES / workspace_policy["template"],
        dict(values, item=workspace_policy),
    )
    assert {
        path: _capabilities(body)
        for path, body in _stanzas(rendered_base_policy)
    } == {
        "auth/token/lookup-self": ["read"],
        "auth/token/renew-self": ["update"],
        "auth/token/revoke-self": ["update"],
        "config/data/iac/deployment": ["read"],
        "secret/data/infrastructure/proxmox": ["read"],
        "secret/data/platform/object-storage": ["read"],
    }

    arrangement = {
        "zones": [{"name": "int"}],
        "identities": {workspace_name: {"class": "automation"}},
        "grants": [
            {
                "identity": workspace_name,
                "path": "int/twenty/main/rw",
                "capabilities": ["create", "update"],
            }
        ],
        "raw_grants": [],
    }
    arrangement_policies = _render_value(
        values, "{{ openbao_arrangement_policies }}", openbao_arrangement=arrangement
    )
    arrangement_policy = next(
        policy for policy in arrangement_policies
        if policy["name"] == arrangement_policy_name
    )
    assert arrangement_policy["identity"] == workspace_name
    rendered_arrangement_policy = _render(
        TEMPLATES / arrangement_policy["template"],
        dict(values, item=arrangement_policy),
    )
    assert {
        path: _capabilities(body)
        for path, body in _stanzas(rendered_arrangement_policy)
    } == {
        "int/data/twenty/main/rw": ["create", "update"],
    }


if __name__ == "__main__":
    unittest.main()
