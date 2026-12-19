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


def _allowlist():
    with mock.patch.dict(os.environ, REQUIRED_ENV):
        return render(role_defaults(), "{{ openbao_reconcile_terrakube_role_names }}")


ALLOWLIST = _allowlist()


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
        other_workspace = next(item for item in workspaces if item["name"] not in ALLOWLIST)

        def role_body(workspace):
            return json.loads(
                render(
                    {**variables, "terrakube_workspace": workspace},
                    ROLE_TEMPLATE.read_text(encoding="utf-8"),
                )
            )

        auth_path = variables["openbao_terrakube_jwt_auth_path"]
        roles = {
            item["name"]: {
                "path": f"auth/{auth_path}/role/terrakube-{item['name']}",
                "body": role_body(item),
            }
            for item in workspaces
            if item["name"] in ALLOWLIST
        }
        other_body = role_body(other_workspace)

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

        first = roles[ALLOWLIST[0]]
        yield {
            "base": base,
            "token": body["auth"]["client_token"],
            "roles": roles,
            "role_body": first["body"],
            "role_path": first["path"],
            "other_role_path": (
                f"auth/{auth_path}/role/terrakube-{other_workspace['name']}"
            ),
            "other_subject": other_body["bound_claims"]["sub"],
        }
    finally:
        server.terminate()
        server.wait(timeout=30)


def _write(reconcile_role_write, path, body):
    return _call(
        reconcile_role_write["base"],
        reconcile_role_write["token"],
        "PUT",
        path,
        body,
    )


@pytest.mark.parametrize("name", ALLOWLIST)
def test_reconcile_token_can_write_each_exact_allowlisted_role(reconcile_role_write, name):
    role = reconcile_role_write["roles"][name]
    status, body = _write(reconcile_role_write, role["path"], role["body"])
    assert 200 <= status < 300, ("the exact task body should be accepted", name, status, body)


def test_reconcile_token_cannot_change_the_bound_workspace_subject(reconcile_role_write):
    changed_body = copy.deepcopy(reconcile_role_write["role_body"])
    changed_body["bound_claims"]["sub"] = reconcile_role_write["other_subject"]
    status, body = _write(reconcile_role_write, reconcile_role_write["role_path"], changed_body)
    assert status == 403, ("a different workspace subject must be refused", status, body)


def test_reconcile_token_cannot_add_groups_claim(reconcile_role_write):
    changed_body = copy.deepcopy(reconcile_role_write["role_body"])
    changed_body["groups_claim"] = "groups"
    status, body = _write(reconcile_role_write, reconcile_role_write["role_path"], changed_body)
    assert status == 403, ("groups_claim must be refused", status, body)


@pytest.mark.parametrize(
    ("key", "widen"),
    [
        ("policies", lambda body: body["policies"] + ["admin"]),
        ("policies", lambda body: ["root"]),
        ("token_policies", lambda body: body["policies"] + ["admin"]),
        ("bound_audiences", lambda body: body["bound_audiences"] + ["another-audience"]),
        ("bound_claims", lambda body: {**body["bound_claims"], "email": "owner@example.com"}),
    ],
    ids=["policies-append", "policies-replace", "token-policies-append", "audiences-append",
         "claims-extra-key"],
)
def test_reconcile_token_cannot_widen_a_pinned_value(reconcile_role_write, key, widen):
    changed_body = copy.deepcopy(reconcile_role_write["role_body"])
    changed_body[key] = widen(changed_body)
    status, body = _write(reconcile_role_write, reconcile_role_write["role_path"], changed_body)
    assert status == 403, (f"a widened {key} must be refused", status, body)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("token_period", "1h"),
        ("token_max_ttl", "768h"),
        ("token_explicit_max_ttl", "768h"),
        ("token_num_uses", 0),
        ("token_bound_cidrs", ["0.0.0.0/0"]),
        ("token_no_default_policy", True),
        ("token_type", "service"),
        ("bound_subject", "organization:example:workspace:other"),
        ("allowed_redirect_uris", ["https://example.com/callback"]),
    ],
)
def test_reconcile_token_cannot_add_an_unlisted_key(reconcile_role_write, key, value):
    changed_body = copy.deepcopy(reconcile_role_write["role_body"])
    changed_body[key] = value
    status, body = _write(reconcile_role_write, reconcile_role_write["role_path"], changed_body)
    assert status == 403, (f"{key} is in neither list and must be refused", status, body)


def test_reconcile_token_cannot_write_another_workspace_role(reconcile_role_write):
    status, body = _write(
        reconcile_role_write,
        reconcile_role_write["other_role_path"],
        reconcile_role_write["role_body"],
    )
    assert status == 403, ("another workspace role path must be refused", status, body)
