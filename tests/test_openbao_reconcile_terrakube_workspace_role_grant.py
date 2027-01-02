"""The reconcile identity may write only allowlisted Terrakube JWT roles."""

import json
import re
from pathlib import Path

import yaml

from openbao_reconcile_bounds_helpers import (
    RECONCILE,
    _allowed_parameters,
    _capabilities,
    _render,
    _stanzas,
    _typed,
    rendered_defaults,
)
from test_openbao_select import condition

ROOT = Path(__file__).resolve().parents[1]
INIT = ROOT / "roles/openbao/tasks/init.yml"
AUTH_TASKS = ROOT / "roles/openbao/tasks/init/09-auth-methods-and-terrakube-jwt.yml"
ROLE_TASKS = ROOT / "roles/openbao/tasks/init/09h-terrakube-workspace-roles.yml"
WORKSPACE_ROLE_TEMPLATE = ROOT / "roles/openbao/templates/terrakube-workspace-jwt-role.json.j2"


def _denied_keys(body):
    match = re.search(r"denied_parameters\s*=\s*\{([^}]*)\}", body)
    return set(re.findall(r'"([^"]+)"', match.group(1))) if match else set()


# Each allowlisted workspace and the complete policy list its role carries.
EXPECTED_ROLE_POLICIES = {
    "aws-github-events": ["terrakube-aws-github-events"],
    "slack-apps": ["terrakube-slack-apps"],
    "tf-agents": ["terrakube-tf-agents"],
    "tf-cloudflare": ["terrakube-tf-cloudflare", "terrakube-tf-cloudflare-ingress"],
    "tf-hermes": ["terrakube-tf-hermes"],
    "tf-homelab-apps-biz-docker": [
        "arrangement-tf-homelab-apps-biz-docker",
        "terrakube-tf-homelab-apps-biz-docker",
    ],
    "tf-homelab-apps-biz-nexus": ["terrakube-tf-homelab-apps-biz-nexus"],
    "tf-homelab-apps-biz-nexus-repositories": ["terrakube-tf-homelab-apps-biz-nexus-repositories"],
    "tf-proxmox-ai": ["terrakube-tf-proxmox-ai"],
    "tf-proxmox-firewall": ["terrakube-tf-proxmox-firewall"],
    "tf-proxmox-infrastructure": ["terrakube-tf-proxmox-infrastructure"],
    "tf-proxmox-llm": ["terrakube-tf-proxmox-llm"],
    "tf-proxmox-logging": ["terrakube-tf-proxmox-logging"],
    "tf-proxmox-media": ["terrakube-tf-proxmox-media"],
    "tf-smarthome": ["terrakube-tf-smarthome"],
}


def test_only_allowlisted_workspaces_have_an_exact_pinned_role_grant(rendered_defaults):
    values, _approles, _policies = rendered_defaults
    assert values["openbao_reconcile_terrakube_role_names"] == sorted(EXPECTED_ROLE_POLICIES)

    rendered = _render(RECONCILE, values)
    prefix = f"auth/{values['openbao_terrakube_jwt_auth_path']}/role/"
    workspace_write_stanzas = {
        path: body
        for path, body in _stanzas(rendered)
        if path.startswith(prefix)
        and any(capability in _capabilities(body) for capability in ("create", "update"))
    }
    assert set(workspace_write_stanzas) == {
        f"{prefix}terrakube-{name}" for name in EXPECTED_ROLE_POLICIES
    }

    for name, expected_policies in EXPECTED_ROLE_POLICIES.items():
        body = workspace_write_stanzas[f"{prefix}terrakube-{name}"]
        assert _capabilities(body) == ["create", "read", "update"]
        allowed = _allowed_parameters(body)
        workspace = next(
            ws for ws in values["openbao_terrakube_workspaces"] if ws["name"] == name
        )
        rendered_role = json.loads(
            _render(WORKSPACE_ROLE_TEMPLATE, {**values, "terrakube_workspace": workspace})
        )
        assert "*" not in allowed
        assert set(rendered_role) <= set(allowed)
        for key, value in rendered_role.items():
            assert allowed[key] == [_typed(key, value)], (name, key)
        assert set(allowed) == {
            "role_type",
            "bound_audiences",
            "bound_claims",
            "bound_claims_type",
            "user_claim",
            "policies",
            "token_policies",
            "token_ttl",
        }
        assert allowed["role_type"] == ["jwt"]
        assert allowed["bound_audiences"] == [[values["openbao_terrakube_jwt_audience"]]]
        assert allowed["bound_claims"] == [
            {
                "sub": (
                    f"organization:{values['openbao_terrakube_organization']}:"
                    f"workspace:{name}"
                )
            }
        ]
        assert allowed["bound_claims_type"] == ["string"]
        assert allowed["user_claim"] == ["sub"]
        assert allowed["policies"] == [expected_policies]
        assert allowed["token_policies"] == [expected_policies]
        assert allowed["token_ttl"] == [_typed("token_ttl", values["openbao_terrakube_jwt_token_ttl"])]
        assert _denied_keys(body) == {"groups_claim", "claim_mappings"}


def test_every_allowlisted_role_name_is_a_declared_workspace(rendered_defaults):
    values, _approles, _policies = rendered_defaults
    declared = {ws["name"] for ws in values["openbao_terrakube_workspaces"]}
    assert set(values["openbao_reconcile_terrakube_role_names"]) <= declared


def test_bounded_reconcile_imports_only_the_allowlisted_role_tasks():
    init_tasks = yaml.safe_load(INIT.read_text(encoding="utf-8"))
    bounded = next(
        task for task in init_tasks
        if task.get("name") == "Reconcile allowlisted Terrakube workspace JWT roles"
    )
    assert bounded["ansible.builtin.import_tasks"] == "init/09h-terrakube-workspace-roles.yml"
    assert "openbao_reconcile_terrakube_role_names" in bounded["vars"][
        "openbao_terrakube_role_workspaces"
    ]
    conditions = bounded["when"]
    assert any("openbao_reconcile_mode" in condition for condition in conditions)
    assert any("openbao_ai_admin_window_mode" in condition for condition in conditions)
    assert any("openbao_bounded_rbac_mode" in condition for condition in conditions)

    # The unfiltered import lives in 09-auth, which bounded mode never runs.
    unbounded = next(
        task for task in init_tasks
        if task.get("ansible.builtin.import_tasks") == "init/09-auth-methods-and-terrakube-jwt.yml"
    )
    assert "not (openbao_bounded_rbac_mode | default(false) | bool)" in unbounded["when"]

    auth_tasks = yaml.safe_load(AUTH_TASKS.read_text(encoding="utf-8"))
    bootstrap_import = next(
        task for task in auth_tasks
        if task.get("name") == "Reconcile all declared Terrakube workspace JWT roles"
    )
    assert bootstrap_import["ansible.builtin.import_tasks"] == "09h-terrakube-workspace-roles.yml"
    assert bootstrap_import["vars"]["openbao_terrakube_role_workspaces"] == (
        "{{ openbao_terrakube_workspaces }}"
    )

    role_tasks = yaml.safe_load(ROLE_TASKS.read_text(encoding="utf-8"))
    assert role_tasks[0]["loop"] == "{{ openbao_terrakube_role_workspaces }}"
    assert "openbao_terrakube_role_workspaces | zip(" in role_tasks[1]["loop"]


def test_workspace_role_drift_compares_the_whole_bound_claims_map(rendered_defaults):
    values, _approles, _policies = rendered_defaults
    workspace = next(
        ws for ws in values["openbao_terrakube_workspaces"] if ws["name"] == "tf-smarthome"
    )
    declared = json.loads(
        _render(WORKSPACE_ROLE_TEMPLATE, {**values, "terrakube_workspace": workspace})
    )
    reconcile = next(
        task
        for task in yaml.safe_load(ROLE_TASKS.read_text(encoding="utf-8"))
        if task.get("name") == "Reconcile Terrakube workspace JWT roles"
    )
    drift = next(
        condition_text
        for condition_text in reconcile["when"]
        if "bound_claims" in str(condition_text)
    )

    def reconcile_needed(live_claims):
        # OpenBao returns both policy keys and stores token_ttl as seconds,
        # not as the declared duration string.
        live = {
            **declared,
            "token_policies": declared["policies"],
            "token_ttl": int(declared["token_ttl"].removesuffix("m")) * 60,
            "bound_claims": live_claims,
        }
        return condition(drift, {
            **values,
            "item": [workspace, {"rc": 0, "stdout": json.dumps({"data": live})}],
            "_terrakube_workspace_role": declared,
        })

    # An equal live map is no drift; an extra live key is, even when sub matches.
    assert not reconcile_needed(dict(declared["bound_claims"]))
    assert reconcile_needed({**declared["bound_claims"], "groups_claim": "groups"})
