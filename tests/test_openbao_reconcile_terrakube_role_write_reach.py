"""Prove OpenBao enforces the reconcile grant's exact Terrakube role pins."""

import copy
import json
import os
from pathlib import Path
from unittest import mock

import pytest
from test_openbao_hatchet_killtest_policy_reach import (
    REQUIRED_ENV,
    _call,
    _dev_server,
    render,
    role_defaults,
)

ROLE = Path(__file__).resolve().parents[1] / "roles/openbao"
POLICY_TEMPLATE = ROLE / "templates" / "openbao-reconcile-policy.hcl.j2"
ROLE_TEMPLATE = ROLE / "templates" / "terrakube-workspace-jwt-role.json.j2"


@pytest.fixture(scope="module")
def reconcile_role_write():
    with mock.patch.dict(os.environ, REQUIRED_ENV):
        variables = role_defaults()
        policies = render(variables, "{{ openbao_policies }}")
        policy = next(
            item for item in policies
            if item["template"] == "openbao-reconcile-policy.hcl.j2"
        )
        policy_text = render(
            {**variables, "item": policy},
            POLICY_TEMPLATE.read_text(encoding="utf-8"),
        )
        workspaces = render(variables, "{{ openbao_terrakube_workspaces }}")
        workspace = next(item for item in workspaces if item["name"] == "tf-smarthome")
        other_workspace = next(item for item in workspaces if item["name"] == "tofu-proxmox")
        role_body, other_body = (
            json.loads(
                render(
                    {**variables, "terrakube_workspace": item},
                    ROLE_TEMPLATE.read_text(encoding="utf-8"),
                )
            )
            for item in (workspace, other_workspace)
        )
        auth_path = variables["openbao_terrakube_jwt_auth_path"]

    server, base = _dev_server()
    try:
        status, body = _call(
            base,
            "root",
            "PUT",
            f"sys/policies/acl/{policy['name']}",
            {"policy": policy_text},
        )
        assert status == 204, (policy["name"], body)

        status, body = _call(base, "root", "POST", f"sys/auth/{auth_path}", {"type": "jwt"})
        assert status in (200, 204), (auth_path, body)

        status, body = _call(
            base,
            "root",
            "POST",
            "auth/token/create",
            {"policies": [policy["name"]], "no_default_policy": True},
        )
        assert status == 200, (policy["name"], body)

        yield {
            "base": base,
            "token": body["auth"]["client_token"],
            "role_body": role_body,
            "role_path": f"auth/{auth_path}/role/terrakube-{workspace['name']}",
            "other_role_path": (
                f"auth/{auth_path}/role/terrakube-{other_workspace['name']}"
            ),
            "other_subject": other_body["bound_claims"]["sub"],
        }
    finally:
        server.terminate()
        server.wait(timeout=30)


def test_reconcile_token_can_write_the_exact_tf_smarthome_role(reconcile_role_write):
    status, body = _call(
        reconcile_role_write["base"],
        reconcile_role_write["token"],
        "PUT",
        reconcile_role_write["role_path"],
        reconcile_role_write["role_body"],
    )
    assert 200 <= status < 300, ("the exact task body should be accepted", status, body)


def test_reconcile_token_cannot_change_the_bound_workspace_subject(reconcile_role_write):
    changed_body = copy.deepcopy(reconcile_role_write["role_body"])
    changed_body["bound_claims"]["sub"] = reconcile_role_write["other_subject"]
    status, body = _call(
        reconcile_role_write["base"],
        reconcile_role_write["token"],
        "PUT",
        reconcile_role_write["role_path"],
        changed_body,
    )
    assert status == 403, ("a different workspace subject must be refused", status, body)


def test_reconcile_token_cannot_add_groups_claim(reconcile_role_write):
    changed_body = copy.deepcopy(reconcile_role_write["role_body"])
    changed_body["groups_claim"] = "groups"
    status, body = _call(
        reconcile_role_write["base"],
        reconcile_role_write["token"],
        "PUT",
        reconcile_role_write["role_path"],
        changed_body,
    )
    assert status == 403, ("groups_claim must be refused", status, body)


def test_reconcile_token_cannot_write_another_workspace_role(reconcile_role_write):
    status, body = _call(
        reconcile_role_write["base"],
        reconcile_role_write["token"],
        "PUT",
        reconcile_role_write["other_role_path"],
        reconcile_role_write["role_body"],
    )
    assert status == 403, ("another workspace role path must be refused", status, body)
