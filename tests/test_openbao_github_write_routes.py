"""Generic org-scoped GitHub App write routes stay isolated and least-privileged."""

import json
import re
from pathlib import Path

import pytest
import yaml

from openbao_reconcile_bounds_helpers import (
    TEMPLATES,
    _render as render_template,
    _render_value as render_value,
    rendered_defaults,  # noqa: F401 - pytest fixture
)


ROOT = Path(__file__).resolve().parents[1]
DEFAULTS = ROOT / "roles/openbao/defaults/main"
OIDC_TASKS = ROOT / "roles/openbao/tasks/init/09c-github-oidc.yml"
APP_SET_CHECKS_TASKS = ROOT / "roles/openbao/tasks/init/05b-github-app-set-checks.yml"

OPENHANDS_PERMISSIONS = {
    "actions": "read",
    "checks": "read",
    "contents": "write",
    "metadata": "read",
    "pull_requests": "write",
}
CLAUDE_PERMISSIONS = {
    "checks": "write",
    "contents": "read",
    "metadata": "read",
    "pull_requests": "write",
}
OPENHANDS_WORKFLOWS_PERMISSIONS = {
    "contents": "write",
    "metadata": "read",
    "workflows": "write",
}

ROUTE_ENV = (
    "OPENBAO_GITHUB_APP_ID",
    "OPENBAO_GITHUB_PEPPER_APP_ID",
    "OPENBAO_GITHUB_RUNNER_APP_ID",
    "OPENBAO_GITHUB_ENTERPRISE_APP_ID",
    "OPENBAO_GITHUB_ENTERPRISE_READ_APP_ID",
    "OPENBAO_GITHUB_GATE_REVIEW_APP_ID",
    "OPENBAO_GITHUB_GATE_REVIEW_APP_PRIVATE_KEY",
    "OPENBAO_GITHUB_GATE_REVIEW_ORGS",
    "OPENBAO_GITHUB_GATE_REVIEW_WORKFLOWS",
    "OPENBAO_GITHUB_AGENTS_APP_ID",
    "OPENBAO_GITHUB_HERMES_APP_ID",
    "OPENBAO_GITHUB_WORK_APP_ID",
    "OPENBAO_GITHUB_PERSONAL_APP_ID",
    "OPENBAO_GITHUB_OPENHANDS_APP_ID",
    "OPENBAO_GITHUB_OPENHANDS_APP_PRIVATE_KEY",
    "OPENBAO_GITHUB_OPENHANDS_WRITE_ORGS",
    "OPENBAO_GITHUB_OPENHANDS_WRITE_WORKFLOWS",
    "OPENBAO_GITHUB_CLAUDE_APP_ID",
    "OPENBAO_GITHUB_CLAUDE_APP_PRIVATE_KEY",
    "OPENBAO_GITHUB_CLAUDE_WRITE_ORGS",
    "OPENBAO_GITHUB_CLAUDE_WRITE_WORKFLOWS",
    "OPENBAO_GITHUB_EVERYDAY_APP_ID",
    "OPENBAO_GITHUB_GATE_CHECKS_ORGS",
    "OPENBAO_GITHUB_GATE_CHECKS_WORKFLOWS",
    "OPENBAO_GITHUB_OPENHANDS_WORKFLOWS_ORGS",
    "OPENBAO_GITHUB_OPENHANDS_WORKFLOWS_WORKFLOWS",
    "OPENBAO_GITHUB_PR_RECONCILE_REPOSITORY",
    "OPENBAO_GITHUB_PR_RECONCILE_OWNERS",
    "OPENBAO_GITHUB_PR_RECONCILE_CALLER_OWNERS",
)


@pytest.fixture
def write_route_defaults(request, monkeypatch):
    for name in ROUTE_ENV:
        monkeypatch.delenv(name, raising=False)
    # Resolve the shared repository fixture after clearing the route inputs so
    # its pre-rendered policy catalog cannot inherit the invoking shell's env.
    return request.getfixturevalue("rendered_defaults")


def _set_inputs(monkeypatch, **values):
    for name in ROUTE_ENV:
        monkeypatch.delenv(name, raising=False)
    for name, value in values.items():
        monkeypatch.setenv(name, value)


def _expression_values(values, **overrides):
    defaults = values[0] if isinstance(values, tuple) else values
    return dict(defaults, **overrides)


def _rendered(values, expression, **overrides):
    return render_value(_expression_values(values, **overrides), expression)


def _route_policy_paths(policy_text):
    return re.findall(
        r'(?m)^path "([^"]+)" \{\n  capabilities = \[([^\]]+)\]\n\}',
        policy_text,
    )


def _policy_lines(policy_text):
    return [
        line
        for line in policy_text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


def _write_route_values(values, **overrides):
    defaults, _approles, _policies = values
    return {
        "routes": _rendered(defaults, "{{ openbao_github_write_routes }}", **overrides),
        "sets": _rendered(
            defaults, "{{ openbao_github_write_permission_sets }}", **overrides
        ),
        "policies": _rendered(defaults, "{{ openbao_github_write_policies }}", **overrides),
        "roles": _rendered(defaults, "{{ openbao_github_write_oidc_roles }}", **overrides),
        "mounts": _rendered(defaults, "{{ openbao_github_app_mounts }}", **overrides),
        "permission_sets": _rendered(
            defaults, "{{ openbao_github_permission_sets }}", **overrides
        ),
    }


def _render_route_policy(defaults, policy):
    return render_template(
        TEMPLATES / policy["template"],
        dict(defaults, item=policy, ansible_managed="test fixture"),
    )


def test_openhands_only_keeps_literal_existing_outputs_and_selection_candidates(
    write_route_defaults, monkeypatch,
):
    workflow = "example-org/example-repo/.github/workflows/write.yml"
    _set_inputs(
        monkeypatch,
        OPENBAO_GITHUB_EVERYDAY_APP_ID="12345",
        OPENBAO_GITHUB_OPENHANDS_WRITE_ORGS="ExampleOrg",
        OPENBAO_GITHUB_OPENHANDS_WRITE_WORKFLOWS=workflow,
    )
    defaults, _approles, _policies = write_route_defaults
    output = _write_route_values(write_route_defaults)

    openhands_route = output["routes"][0]
    assert openhands_route == {
        "prefix": "openhands-write",
        "mount": "github",
        "app_id": "12345",
        "orgs": ["ExampleOrg"],
        "workflows": [workflow],
        "permissions": OPENHANDS_PERMISSIONS,
        "token_ttl": "60m",
        "token_max_ttl": "60m",
        "extra_repository_owners": ["JacobPEvans"],
    }
    assert [route["prefix"] for route in output["routes"]] == [
        "openhands-write",
        "openhands-workflows",
        "claude-write",
        "gate-checks",
        "gate-review",
    ]

    expected_set = {
        "name": "openhands-write-exampleorg",
        "tier": "openhands-write",
        "org_name": "ExampleOrg",
        "permissions": OPENHANDS_PERMISSIONS,
    }
    assert output["sets"] == [expected_set]
    assert set(output["sets"][0]) == {"name", "tier", "org_name", "permissions"}

    assert [policy["name"] for policy in output["policies"]] == [
        "openhands-write-exampleorg"
    ]
    policy_text = _render_route_policy(defaults, output["policies"][0])
    assert _policy_lines(policy_text) == [
        'path "github/token/openhands-write-exampleorg" {',
        '  capabilities = ["create", "read", "update"]',
        "}",
    ]
    assert _route_policy_paths(policy_text) == [
        (
            "github/token/openhands-write-exampleorg",
            '"create", "read", "update"',
        )
    ]

    expected_role = {
        "name": "openhands-write-exampleorg",
        "org": "ExampleOrg",
        "set": expected_set,
    }
    assert output["roles"] == [expected_role]
    assert set(output["roles"][0]) == {"name", "org", "set"}
    profile = yaml.safe_load((DEFAULTS / "00-selection.yml").read_text())[
        "openbao_select_profiles"
    ]["github_oidc_roles"]
    agent_flow_roles = _rendered(defaults, "{{ openbao_github_agent_flow_roles }}")
    assert agent_flow_roles
    assert _rendered(defaults, profile["candidates"]) == [
        expected_role, {"name": "ci-evals"}, *agent_flow_roles,
    ]
    assert [
        item["name"]
        for item in output["permission_sets"]
        if item["tier"] == "openhands-write"
    ] == ["openhands-write-exampleorg"]


def _repo_route_checks(defaults, output, route):
    """Evaluate the mount's own route assertion against one route."""
    tasks = yaml.safe_load((OIDC_TASKS.parent / "05b-github-app-mount.yml").read_text())
    task = next(
        item for item in tasks
        if item.get("name", "").startswith("Assert GitHub write route inputs")
    )
    context = {
        "openbao_github_write_route": route,
        "_approved_write_permission_profiles": task["vars"]["_approved_write_permission_profiles"],
        "_write_route_sets": [
            item for item in output["sets"] if item["tier"] == route["prefix"]
        ],
    }
    return [
        _rendered(defaults, "{{ " + check.strip() + " }}", **context)
        for check in task["ansible.builtin.assert"]["that"]
    ]


def test_repository_entry_limits_the_set_and_role_to_that_repository(
    write_route_defaults, monkeypatch,
):
    workflow = "example-org/shared/.github/workflows/write.yml"
    _set_inputs(
        monkeypatch,
        OPENBAO_GITHUB_EVERYDAY_APP_ID="12345",
        OPENBAO_GITHUB_OPENHANDS_WRITE_ORGS="ExampleOrg/Fixture.Repo,OtherOrg",
        OPENBAO_GITHUB_OPENHANDS_WRITE_WORKFLOWS=workflow,
    )
    defaults, _approles, _policies = write_route_defaults
    output = _write_route_values(write_route_defaults)
    name = "openhands-write-exampleorg-fixture.repo"

    assert output["sets"][0] == {
        "name": name,
        "tier": "openhands-write",
        "org_name": "ExampleOrg",
        "repositories": ["Fixture.Repo"],
        "permissions": OPENHANDS_PERMISSIONS,
    }
    assert "repositories" not in output["sets"][1]
    assert _route_policy_paths(_render_route_policy(defaults, output["policies"][0])) == [
        (f"github/token/{name}", '"create", "read", "update"')
    ]
    assert all(_repo_route_checks(defaults, output, output["routes"][0]))

    task = next(
        item for item in yaml.safe_load(OIDC_TASKS.read_text())
        if item.get("name") == "Reconcile each GitHub write OIDC role"
    )
    claims = [
        _rendered(
            defaults, task["vars"]["_github_write_role_claims"], item=role,
            _github_write_role_base_claims={"repository_owner": [role["org"]]},
        )
        for role in output["roles"]
    ]
    assert claims == [
        {"repository_owner": ["ExampleOrg"], "repository": "ExampleOrg/Fixture.Repo"},
        {"repository_owner": ["OtherOrg"]},
    ]


@pytest.mark.parametrize("entry", [
    "ExampleOrg/*", "ExampleOrg/..", "ExampleOrg/", "ExampleOrg/one/two", "*/repo",
    "Example/Org,Example-Org",
])
def test_mount_rejects_an_inexact_repository_entry(write_route_defaults, monkeypatch, entry):
    _set_inputs(
        monkeypatch,
        OPENBAO_GITHUB_EVERYDAY_APP_ID="12345",
        OPENBAO_GITHUB_OPENHANDS_WRITE_ORGS=entry,
        OPENBAO_GITHUB_OPENHANDS_WRITE_WORKFLOWS="example-org/shared/.github/workflows/write.yml",
    )
    defaults, _approles, _policies = write_route_defaults
    output = _write_route_values(write_route_defaults)
    assert not all(_repo_route_checks(defaults, output, output["routes"][0]))


def test_claude_route_creates_one_org_bound_set_policy_and_role_per_org(
    write_route_defaults, monkeypatch,
):
    workflow = "example-org/example-repo/.github/workflows/review.yml"
    _set_inputs(
        monkeypatch,
        OPENBAO_GITHUB_CLAUDE_APP_ID="12345",
        OPENBAO_GITHUB_CLAUDE_WRITE_ORGS="ExampleOrg,example-org",
        OPENBAO_GITHUB_CLAUDE_WRITE_WORKFLOWS=workflow,
    )
    defaults, _approles, _policies = write_route_defaults
    output = _write_route_values(write_route_defaults)

    claude_route = next(
        route for route in output["routes"] if route["prefix"] == "claude-write"
    )
    assert claude_route == {
        "prefix": "claude-write",
        "mount": "github-claude",
        "app_id": "12345",
        "orgs": ["ExampleOrg", "example-org"],
        "workflows": [workflow],
        "permissions": CLAUDE_PERMISSIONS,
        "token_ttl": "15m",
        "token_max_ttl": "15m",
    }
    claude_sets = [
        item for item in output["sets"] if item["tier"] == "claude-write"
    ]
    expected_sets = [
        {
            "name": "claude-write-exampleorg",
            "tier": "claude-write",
            "org_name": "ExampleOrg",
            "permissions": CLAUDE_PERMISSIONS,
        },
        {
            "name": "claude-write-example-org",
            "tier": "claude-write",
            "org_name": "example-org",
            "permissions": CLAUDE_PERMISSIONS,
        },
    ]
    assert claude_sets == expected_sets

    claude_policies = [
        item for item in output["policies"] if item["name"].startswith("claude-write-")
    ]
    assert [item["name"] for item in claude_policies] == [
        "claude-write-exampleorg",
        "claude-write-example-org",
    ]
    for policy in claude_policies:
        rendered = _render_route_policy(defaults, policy)
        assert _policy_lines(rendered) == [
            f'path "github-claude/token/{policy["name"]}" {{',
            '  capabilities = ["create", "read", "update"]',
            "}",
        ]
        assert _route_policy_paths(rendered) == [
            (
                f"github-claude/token/{policy['name']}",
                '"create", "read", "update"',
            )
        ]

    claude_roles = [
        item for item in output["roles"] if item["name"].startswith("claude-write-")
    ]
    assert [(item["name"], item["org"]) for item in claude_roles] == [
        ("claude-write-exampleorg", "ExampleOrg"),
        ("claude-write-example-org", "example-org"),
    ]
    assert [item["set"] for item in claude_roles] == expected_sets
    assert all(set(item) == {"name", "org", "set"} for item in claude_roles)
    assert [
        item["mount"]
        for item in output["mounts"]
        if item["mount"] == "github-claude"
    ] == ["github-claude"]
    claude_mount = next(
        item for item in output["mounts"] if item["mount"] == "github-claude"
    )
    assert claude_mount["permission_sets"] == expected_sets

    profile = yaml.safe_load((DEFAULTS / "00-selection.yml").read_text())[
        "openbao_select_profiles"
    ]["github_oidc_roles"]
    candidates = _rendered(defaults, profile["candidates"])
    agent_flow_roles = _rendered(defaults, "{{ openbao_github_agent_flow_roles }}")
    assert agent_flow_roles
    assert [item["name"] for item in candidates] == [
        "claude-write-exampleorg",
        "claude-write-example-org",
        "ci-evals",
        *[role["name"] for role in agent_flow_roles],
    ]


def test_gate_checks_route_binds_main_and_release_tags_on_the_everyday_mount(
    write_route_defaults, monkeypatch,
):
    workflows = [
        "example-org/example-repo/.github/workflows/gate.yml",
        "example-org/example-repo/.github/workflows/check.yml",
    ]
    _set_inputs(
        monkeypatch,
        OPENBAO_GITHUB_EVERYDAY_APP_ID="12345",
        OPENBAO_GITHUB_GATE_CHECKS_ORGS="ExampleOrg,example-org",
        OPENBAO_GITHUB_GATE_CHECKS_WORKFLOWS=",".join(workflows),
    )
    defaults, _approles, _policies = write_route_defaults
    output = _write_route_values(write_route_defaults)

    route = next(item for item in output["routes"] if item["prefix"] == "gate-checks")
    assert route == {
        "prefix": "gate-checks",
        "mount": "github",
        "app_id": "12345",
        "orgs": ["ExampleOrg", "example-org"],
        "workflows": workflows,
        "workflow_ref_suffixes": ["@refs/heads/main", "@refs/tags/v*"],
        "permissions": {"checks": "write", "metadata": "read"},
        "token_ttl": "15m",
        "token_max_ttl": "15m",
    }
    gate_sets = [item for item in output["sets"] if item["tier"] == "gate-checks"]
    assert [item["name"] for item in gate_sets] == [
        "gate-checks-exampleorg",
        "gate-checks-example-org",
    ]
    everyday = next(item for item in output["mounts"] if item["mount"] == "github")
    assert everyday["permission_sets"] == (
        _rendered(defaults, "{{ openbao_github_read_permission_sets }}") + gate_sets
    )
    for policy in (
        item for item in output["policies"] if item["name"].startswith("gate-checks-")
    ):
        assert _route_policy_paths(_render_route_policy(defaults, policy)) == [
            (f"github/token/{policy['name']}", '"create", "read", "update"')
        ]
    claims = next(
        task
        for task in yaml.safe_load(OIDC_TASKS.read_text(encoding="utf-8"))
        if task.get("name") == "Reconcile each GitHub write OIDC role"
    )["vars"]["_github_write_role_base_claims"]
    assert _rendered(
        defaults, claims["job_workflow_ref"], _github_write_route=route
    ) == [
        f"{workflow}{suffix}"
        for workflow in workflows
        for suffix in ("@refs/heads/main", "@refs/tags/v*")
    ]
    for template_name in ("ai-orchestrator-policy.hcl.j2", "openhands-policy.hcl.j2"):
        rendered = render_template(
            TEMPLATES / template_name,
            dict(
                defaults,
                openbao_kv_mount="secret",
                openbao_github_permission_sets=output["permission_sets"],
                ansible_managed="test fixture",
            ),
        )
        assert "gate-checks-" not in rendered


GATE_REVIEW_INPUTS = {
    "OPENBAO_GITHUB_GATE_REVIEW_APP_ID": "98765",
    "OPENBAO_GITHUB_GATE_REVIEW_APP_PRIVATE_KEY": "fixture-only",
    "OPENBAO_GITHUB_GATE_REVIEW_ORGS": "ExampleOrg",
    "OPENBAO_GITHUB_GATE_REVIEW_WORKFLOWS": (
        "example-org/shared-workflows/.github/workflows/gate.yml"
    ),
}


@pytest.mark.parametrize("missing", [None, *GATE_REVIEW_INPUTS])
def test_gate_review_missing_inputs_declare_no_objects(
    write_route_defaults, monkeypatch, missing,
):
    inputs = dict(GATE_REVIEW_INPUTS) if missing else {}
    if missing:
        inputs[missing] = ""
    _set_inputs(monkeypatch, **inputs)
    defaults, _approles, _policies = write_route_defaults
    output = _write_route_values(write_route_defaults)
    for collection in ("sets", "policies", "roles", "permission_sets"):
        assert not any(
            item["name"].startswith("gate-review-") for item in output[collection]
        )
    assert not any(item["mount"] == "github-gate-review" for item in output["mounts"])
    assert "github-gate-review" not in _rendered(
        defaults, "{{ openbao_github_app_mount_names_declared }}"
    )


@pytest.mark.parametrize("existing_app_env", [
    "OPENBAO_GITHUB_APP_ID", "OPENBAO_GITHUB_PEPPER_APP_ID",
    "OPENBAO_GITHUB_RUNNER_APP_ID", "OPENBAO_GITHUB_ENTERPRISE_APP_ID",
    "OPENBAO_GITHUB_ENTERPRISE_READ_APP_ID",
    "OPENBAO_GITHUB_EVERYDAY_APP_ID", "OPENBAO_GITHUB_CLAUDE_APP_ID",
    "OPENBAO_GITHUB_OPENHANDS_APP_ID", "OPENBAO_GITHUB_PERSONAL_APP_ID",
    "OPENBAO_GITHUB_AGENTS_APP_ID", "OPENBAO_GITHUB_HERMES_APP_ID",
    "OPENBAO_GITHUB_WORK_APP_ID",
])
def test_gate_review_cannot_reuse_any_configured_app(
    write_route_defaults, monkeypatch, existing_app_env,
):
    _set_inputs(monkeypatch, **GATE_REVIEW_INPUTS, **{existing_app_env: "098765"})
    output = _write_route_values(write_route_defaults)
    assert not any(item["tier"] == "gate-review" for item in output["sets"])
    assert not any(item["mount"] == "github-gate-review" for item in output["mounts"])
    assert not any(item["name"].startswith("gate-review-") for item in output["roles"])
    assert not any(item["name"].startswith("gate-review-") for item in output["policies"])


@pytest.mark.parametrize("workflow", [
    "*/*/.github/workflows/gate.yml",
    "example-org/shared-workflows/.github/workflows/*.yml",
    "example-org/shared-workflows/.github/workflows/gate.yml@refs/heads/topic",
    "example-org/shared-workflows/.github/workflows/gate.yml@refs/pull/1/merge",
])
def test_gate_review_rejects_untrusted_workflow_paths(
    write_route_defaults, monkeypatch, workflow,
):
    _set_inputs(monkeypatch, **{
        **GATE_REVIEW_INPUTS, "OPENBAO_GITHUB_GATE_REVIEW_WORKFLOWS": workflow,
    })
    output = _write_route_values(write_route_defaults)
    assert not any(item["tier"] == "gate-review" for item in output["sets"])
    assert not any(item["mount"] == "github-gate-review" for item in output["mounts"])


def test_gate_review_declares_only_named_check_review_grants_and_trusted_oidc(
    write_route_defaults, monkeypatch,
):
    _set_inputs(monkeypatch, **GATE_REVIEW_INPUTS)
    defaults, _approles, _policies = write_route_defaults
    output = _write_route_values(write_route_defaults)
    route = next(item for item in output["routes"] if item["prefix"] == "gate-review")
    permissions = {
        "checks": "write", "metadata": "read", "pull_requests": "write", "statuses": "write",
    }
    assert route["permissions"] == permissions
    assert route["token_ttl"] == route["token_max_ttl"] == "15m"
    gate_set = {
        "name": "gate-review-exampleorg", "tier": "gate-review",
        "org_name": "ExampleOrg", "permissions": permissions,
    }
    assert [item for item in output["sets"] if item["tier"] == "gate-review"] == [gate_set]
    mount = next(item for item in output["mounts"] if item["mount"] == "github-gate-review")
    assert mount["app_id"] == "98765"
    assert mount["permission_sets"] == [gate_set]
    assert not mount.get("derive_read", False)
    policy = next(item for item in output["policies"] if item["name"] == gate_set["name"])
    assert _route_policy_paths(_render_route_policy(defaults, policy)) == [
        ("github-gate-review/token/gate-review-exampleorg", '"create", "read", "update"')
    ]
    role = next(item for item in output["roles"] if item["name"] == gate_set["name"])
    task = next(
        item for item in yaml.safe_load(OIDC_TASKS.read_text())
        if item.get("name") == "Reconcile each GitHub write OIDC role"
    )
    context = {"item": role, "_github_write_route": route}
    claims = {
        key: _rendered(defaults, expression, **context)
        for key, expression in task["vars"]["_github_write_role_base_claims"].items()
    }
    assert claims == {
        "repository_owner": ["ExampleOrg"],
        "job_workflow_ref": [
            GATE_REVIEW_INPUTS["OPENBAO_GITHUB_GATE_REVIEW_WORKFLOWS"] + suffix
            for suffix in ("@refs/heads/main", "@refs/tags/v*")
        ],
    }
    context["_github_write_role_claims"] = claims
    context["_github_write_role_audiences"] = _rendered(
        defaults, task["vars"]["_github_write_role_audiences"], **context
    )
    payload = json.loads(_rendered(defaults, task["ansible.builtin.command"]["stdin"], **context))
    assert payload["bound_audiences"] == ["https://github.com/ExampleOrg"]
    assert payload["bound_claims"] == claims
    assert payload["token_policies"] == "gate-review-exampleorg"
    assert payload["token_no_default_policy"] is True
    assert payload["token_type"] == "batch"
    assert payload["token_ttl"] == payload["token_max_ttl"] == "15m"
    profiles = yaml.safe_load((DEFAULTS / "00-selection.yml").read_text())[
        "openbao_select_profiles"
    ]
    assert {"name": "github-gate-review"} in _rendered(
        defaults, profiles["github_app_mounts"]["candidates"]
    )
    assert role in _rendered(defaults, profiles["github_oidc_roles"]["candidates"])
    for filename in ("05-github-permission-sets.yml", "05b-github-app-mount.yml"):
        tasks = yaml.safe_load((OIDC_TASKS.parent / filename).read_text())
        assertion = next(
            item for item in tasks
            if "_approved_write_permission_profiles" in item.get("vars", {})
        )
        approved = assertion["vars"]["_approved_write_permission_profiles"]["gate-review"]
        assert approved == permissions
        expression = assertion["ansible.builtin.assert"]["that"][1]
        route_variable = "item" if filename == "05-github-permission-sets.yml" else "openbao_github_write_route"
        for permission in ("contents", "actions", "administration"):
            context = {
                **assertion["vars"],
                route_variable: {**route, "permissions": {**permissions, permission: "write"}},
            }
            assert _rendered(defaults, "{{ " + expression + " }}", **context) is False
    for template_name in ("ai-orchestrator-policy.hcl.j2", "openhands-policy.hcl.j2"):
        rendered = render_template(TEMPLATES / template_name, dict(
            defaults, openbao_kv_mount="secret", ansible_managed="test fixture",
            openbao_github_permission_sets=output["permission_sets"],
        ))
        assert "gate-review" not in rendered


def test_openhands_workflows_route_uses_the_shared_ref_suffix_fallback(
    write_route_defaults, monkeypatch,
):
    workflows = [
        "example-org/example-repo/.github/workflows/publish.yml",
        "example-org/another-repo/.github/workflows/release.yml",
    ]
    orgs = ["ExampleOrg", "SecondOrg"]
    _set_inputs(
        monkeypatch,
        OPENBAO_GITHUB_EVERYDAY_APP_ID="12345",
        OPENBAO_GITHUB_OPENHANDS_WORKFLOWS_ORGS=",".join(orgs),
        OPENBAO_GITHUB_OPENHANDS_WORKFLOWS_WORKFLOWS=",".join(workflows),
    )
    defaults, _approles, _policies = write_route_defaults
    output = _write_route_values(write_route_defaults)

    route = next(
        item for item in output["routes"] if item["prefix"] == "openhands-workflows"
    )
    # Like openhands-write, the route carries no workflow_ref_suffixes key, so
    # the write OIDC role falls back to the shared ref suffix.
    assert "workflow_ref_suffixes" not in route
    assert route == {
        "prefix": "openhands-workflows",
        "mount": "github",
        "app_id": "12345",
        "orgs": orgs,
        "workflows": workflows,
        "permissions": OPENHANDS_WORKFLOWS_PERMISSIONS,
        "token_ttl": "5m",
        "token_max_ttl": "10m",
    }
    workflow_sets = [
        item for item in output["sets"] if item["tier"] == "openhands-workflows"
    ]
    assert [item["name"] for item in workflow_sets] == [
        "openhands-workflows-exampleorg",
        "openhands-workflows-secondorg",
    ]
    assert [item["org_name"] for item in workflow_sets] == orgs
    assert all(item["permissions"] == OPENHANDS_WORKFLOWS_PERMISSIONS for item in workflow_sets)
    workflow_roles = [
        item for item in output["roles"] if item["set"]["tier"] == "openhands-workflows"
    ]
    assert [item["name"] for item in workflow_roles] == [
        "openhands-workflows-exampleorg",
        "openhands-workflows-secondorg",
    ]
    assert [item["org"] for item in workflow_roles] == orgs
    claims = next(
        task
        for task in yaml.safe_load(OIDC_TASKS.read_text(encoding="utf-8"))
        if task.get("name") == "Reconcile each GitHub write OIDC role"
    )["vars"]["_github_write_role_base_claims"]
    assert _rendered(
        defaults, claims["job_workflow_ref"], _github_write_route=route
    ) == [f"{workflow}@*" for workflow in workflows]
    assert [
        _rendered(defaults, claims["repository_owner"], item=role)
        for role in workflow_roles
    ] == [[org] for org in orgs]


def test_everyday_mount_contains_every_openhands_write_route_set(
    write_route_defaults, monkeypatch,
):
    _set_inputs(
        monkeypatch,
        OPENBAO_GITHUB_OPENHANDS_APP_ID="12345",
        OPENBAO_GITHUB_EVERYDAY_APP_ID="54321",
        OPENBAO_GITHUB_OPENHANDS_PILOT_REPOS="pilot-repo",
        OPENBAO_GITHUB_OPENHANDS_WRITE_ORGS="FirstOrg",
        OPENBAO_GITHUB_OPENHANDS_WRITE_WORKFLOWS=(
            "example-org/example-repo/.github/workflows/write.yml"
        ),
        OPENBAO_GITHUB_OPENHANDS_WORKFLOWS_ORGS="SecondOrg",
        OPENBAO_GITHUB_OPENHANDS_WORKFLOWS_WORKFLOWS=(
            "example-org/example-repo/.github/workflows/publish.yml"
        ),
        OPENBAO_GITHUB_GATE_CHECKS_ORGS="ThirdOrg",
        OPENBAO_GITHUB_GATE_CHECKS_WORKFLOWS=(
            "example-org/example-repo/.github/workflows/gate.yml"
        ),
    )
    defaults, _approles, _policies = write_route_defaults
    overrides = {"openbao_github_openhands_installation_id": "67890"}
    output = _write_route_values(write_route_defaults, **overrides)

    openhands_mount = next(
        item for item in output["mounts"] if item["mount"] == "github-openhands"
    )
    everyday_mount = next(
        item for item in output["mounts"] if item["mount"] == "github"
    )
    read_sets = _rendered(
        defaults, "{{ openbao_github_read_permission_sets }}", **overrides
    )
    pilot_sets = _rendered(
        defaults, "{{ openbao_github_openhands_permission_sets }}", **overrides
    )
    route_sets = [
        permission_set
        for route in output["routes"]
        if route["mount"] == "github"
        for permission_set in output["sets"]
        if permission_set["tier"] == route["prefix"]
    ]
    assert [item["tier"] for item in route_sets] == [
        "openhands-write",
        "openhands-workflows",
        "gate-checks",
    ]
    assert openhands_mount["permission_sets"] == pilot_sets
    def _names(sets):
        return sorted(item["name"] for item in sets)

    assert _names(everyday_mount["permission_sets"]) == _names(read_sets + route_sets)

    tasks = yaml.safe_load(APP_SET_CHECKS_TASKS.read_text(encoding="utf-8"))
    route_assertion = next(
        task
        for task in tasks
        if task["name"].startswith(
            "Assert each write route mount contains exactly its declared sets"
        )
    )
    mount_expression = route_assertion["ansible.builtin.assert"]["that"][0]
    context = {
        **overrides,
        "gm": everyday_mount,
        "openbao_github_write_routes": output["routes"],
        "openbao_github_write_permission_sets": output["sets"],
    }
    base_sets = _rendered(
        defaults, route_assertion["vars"]["_write_route_base_sets"], **context
    )
    mount_route_sets = _rendered(
        defaults, route_assertion["vars"]["_write_route_mount_sets"], **context
    )
    assertion_context = {
        **context,
        "_write_route_base_sets": base_sets,
        "_write_route_mount_sets": mount_route_sets,
    }
    rendered_assertion = _rendered(
        defaults, "{{ " + mount_expression.strip() + " }}", **assertion_context
    )
    assert base_sets == read_sets
    assert mount_route_sets == route_sets
    assert rendered_assertion is True

    unique_expression = route_assertion["ansible.builtin.assert"]["that"][1]
    reordered_context = {
        **assertion_context,
        "gm": {
            **everyday_mount,
            "permission_sets": list(reversed(everyday_mount["permission_sets"])),
        },
    }
    for expression in (mount_expression, unique_expression):
        assert _rendered(
            defaults, "{{ " + expression.strip() + " }}", **reordered_context
        ) is True
    duplicate_context = {
        **assertion_context,
        "gm": {
            **everyday_mount,
            "permission_sets": everyday_mount["permission_sets"]
            + everyday_mount["permission_sets"][-1:],
        },
    }
    assert _rendered(
        defaults, "{{ " + unique_expression.strip() + " }}", **duplicate_context
    ) is False

    missing_route_mount = {
        **everyday_mount,
        "permission_sets": [
            permission_set
            for permission_set in everyday_mount["permission_sets"]
            if permission_set["tier"] != "openhands-workflows"
        ],
    }
    missing_route_context = {
        **assertion_context,
        "gm": missing_route_mount,
    }
    assert _rendered(
        defaults,
        "{{ " + mount_expression.strip() + " }}",
        **missing_route_context,
    ) is False


@pytest.mark.parametrize(
    (
        "app_id",
        "orgs",
        "workflows",
        "expected_sets",
        "expected_policies",
        "expected_roles",
        "expected_mount",
    ),
    [
        (
            "",
            "ExampleOrg",
            "example-org/example-repo/.github/workflows/review.yml",
            0,
            0,
            0,
            False,
        ),
        (
            "12345",
            "",
            "example-org/example-repo/.github/workflows/review.yml",
            0,
            0,
            0,
            False,
        ),
        ("12345", "ExampleOrg", "", 1, 1, 0, True),
    ],
)
def test_claude_route_is_omitted_or_limited_by_its_configured_inputs(
    write_route_defaults,
    monkeypatch,
    app_id,
    orgs,
    workflows,
    expected_sets,
    expected_policies,
    expected_roles,
    expected_mount,
):
    env = {
        "OPENBAO_GITHUB_CLAUDE_APP_ID": app_id,
        "OPENBAO_GITHUB_CLAUDE_WRITE_ORGS": orgs,
        "OPENBAO_GITHUB_CLAUDE_WRITE_WORKFLOWS": workflows,
    }
    _set_inputs(monkeypatch, **env)
    output = _write_route_values(write_route_defaults)
    assert len(
        [item for item in output["sets"] if item["tier"] == "claude-write"]
    ) == expected_sets
    assert len(
        [
            item
            for item in output["policies"]
            if item["name"].startswith("claude-write-")
        ]
    ) == expected_policies
    assert len(
        [item for item in output["roles"] if item["name"].startswith("claude-write-")]
    ) == expected_roles
    assert (
        any(item["mount"] == "github-claude" for item in output["mounts"])
        is expected_mount
    )


def test_claude_orgs_deduplicate_case_insensitively(write_route_defaults, monkeypatch):
    _set_inputs(
        monkeypatch,
        OPENBAO_GITHUB_CLAUDE_APP_ID="12345",
        **{
            "OPENBAO_GITHUB_CLAUDE_WRITE_ORGS": (
                "ExampleOrg,exampleorg,example-org,EXAMPLE-ORG"
            ),
            "OPENBAO_GITHUB_CLAUDE_WRITE_WORKFLOWS": (
                "example-org/example-repo/.github/workflows/review.yml"
            ),
        },
    )
    output = _write_route_values(write_route_defaults)
    claude_sets = [
        item for item in output["sets"] if item["tier"] == "claude-write"
    ]
    assert [item["org_name"] for item in claude_sets] == [
        "ExampleOrg",
        "example-org",
    ]


def test_claude_write_tier_never_enters_tier_selected_policies(
    write_route_defaults, monkeypatch,
):
    _set_inputs(
        monkeypatch,
        OPENBAO_GITHUB_CLAUDE_APP_ID="12345",
        OPENBAO_GITHUB_CLAUDE_WRITE_ORGS="ExampleOrg",
        **{
            "OPENBAO_GITHUB_CLAUDE_WRITE_WORKFLOWS": (
                "example-org/example-repo/.github/workflows/review.yml"
            )
        },
    )
    defaults, _approles, _policies = write_route_defaults
    output = _write_route_values(write_route_defaults)
    assert any(item["tier"] == "claude-write" for item in output["permission_sets"])
    assert _rendered(defaults, "{{ openbao_ai_orchestrator_github_tiers }}") == [
        "read"
    ]

    for template_name, context in (
        (
            "ai-orchestrator-policy.hcl.j2",
            dict(defaults, openbao_github_permission_sets=output["permission_sets"]),
        ),
        (
            "openhands-policy.hcl.j2",
            dict(
                defaults,
                openbao_kv_mount="secret",
                openbao_github_permission_sets=output["permission_sets"],
            ),
        ),
    ):
        rendered = render_template(
            TEMPLATES / template_name,
            dict(context, ansible_managed="test fixture"),
        )
        assert "claude-write-" not in rendered

    tier_templates = []
    for path in TEMPLATES.glob("*policy.hcl.j2"):
        source = path.read_text(encoding="utf-8")
        if "selectattr('tier'" in source:
            tier_templates.append(source)
    assert tier_templates
    assert all(
        "selectattr('tier', 'equalto', 'claude-write')" not in source
        for source in tier_templates
    )
    assert all(
        not re.search(
            r"selectattr\('tier',\s*'equalto',\s*[^']*[A-Za-z_][A-Za-z0-9_.]*\s*\)",
            source,
        )
        for source in tier_templates
    )


def test_generic_oidc_role_task_inputs_preserve_openhands_payload_and_add_claude_ttl(
    write_route_defaults, monkeypatch,
):
    _set_inputs(
        monkeypatch,
        OPENBAO_GITHUB_EVERYDAY_APP_ID="12345",
        OPENBAO_GITHUB_OPENHANDS_WRITE_ORGS="ExampleOrg",
        **{
            "OPENBAO_GITHUB_OPENHANDS_WRITE_WORKFLOWS": (
                "example-org/example-repo/.github/workflows/write.yml"
            ),
        },
        OPENBAO_GITHUB_CLAUDE_APP_ID="12345",
        OPENBAO_GITHUB_CLAUDE_WRITE_ORGS="example-org",
        **{
            "OPENBAO_GITHUB_CLAUDE_WRITE_WORKFLOWS": (
                "example-org/example-repo/.github/workflows/review.yml"
            ),
        },
    )
    defaults, _approles, _policies = write_route_defaults
    output = _write_route_values(write_route_defaults)
    tasks = yaml.safe_load(OIDC_TASKS.read_text(encoding="utf-8"))
    reconcile = next(
        task
        for task in tasks
        if "Reconcile each GitHub write OIDC role" in task.get("name", "")
    )
    assert reconcile["loop"] == "{{ openbao_github_write_oidc_roles }}"
    assert reconcile["loop_control"]["label"] == "{{ item.name }}"
    assert reconcile["loop_control"]["index_var"] == "openbao_github_write_role_index"
    assert "openbao_github_oidc_write_roles_current.results[" in str(reconcile["vars"])

    payload_expression = reconcile["ansible.builtin.command"]["stdin"]
    for role, expected_claims, expected_ttl, expected_max_ttl in (
        (
            next(
                item
                for item in output["roles"]
                if item["name"] == "openhands-write-exampleorg"
            ),
            {
                "job_workflow_ref": [
                    "example-org/example-repo/.github/workflows/write.yml@*"
                ],
                "repository_owner": ["ExampleOrg"],
            },
            "60m",
            "60m",
        ),
        (
            next(
                item
                for item in output["roles"]
                if item["name"] == "claude-write-example-org"
            ),
            {
                "job_workflow_ref": [
                    "example-org/example-repo/.github/workflows/review.yml@*"
                ],
                "repository_owner": ["example-org"],
            },
            "15m",
            "15m",
        ),
    ):
        route = next(
            item for item in output["routes"] if item["prefix"] == role["set"]["tier"]
        )
        expected_audiences = sorted(
            {f"https://github.com/{owner}"
             for owner in [role["org"], *route.get("extra_repository_owners", [])]}
        )
        route_context = dict(
            defaults,
            item=role,
            _github_write_route=route,
            _github_write_role_claims=expected_claims,
        )
        audiences_expression = reconcile["vars"]["_github_write_role_audiences"].strip()
        assert json.loads(
            render_value(route_context, audiences_expression[:-2] + " | to_json }}")
        ) == expected_audiences
        route_context["_github_write_role_audiences"] = expected_audiences
        rendered_payload = render_value(route_context, payload_expression)
        payload = json.loads(rendered_payload)
        assert payload == {
            "role_type": "jwt",
            "bound_audiences": expected_audiences,
            "bound_claims": expected_claims,
            "bound_claims_type": "glob",
            "user_claim": "job_workflow_ref",
            "token_policies": role["name"],
            "token_no_default_policy": True,
            "token_type": "batch",
            "token_ttl": expected_ttl,
            "token_max_ttl": expected_max_ttl,
        }
