"""OpenHands org-scoped GitHub write sets and OIDC role stay narrowly bound."""

import json
import re
from pathlib import Path

import yaml
import pytest
from jinja2 import Environment, FileSystemLoader
from jinja2.nativetypes import NativeEnvironment

from openbao_reconcile_bounds_helpers import _render_value as render_value


ROOT = Path(__file__).resolve().parents[1]
DEFAULTS = ROOT / "roles/openbao/defaults/main"
TASKS = ROOT / "roles/openbao/tasks/init/09c-github-oidc.yml"
TEMPLATES = ROOT / "roles/openbao/templates"
OPENHANDS_PERMISSIONS = {
    "actions": "read",
    "checks": "read",
    "contents": "write",
    "metadata": "read",
    "pull_requests": "write",
}


def _defaults(name):
    return yaml.safe_load((DEFAULTS / name).read_text(encoding="utf-8"))


def _render(expression, values):
    environment = NativeEnvironment()
    environment.filters["bool"] = bool
    environment.filters["combine"] = lambda value, other: {**value, **other}
    environment.filters["regex_replace"] = lambda value, pattern, replacement: re.sub(
        pattern, replacement, value
    )
    return environment.from_string(expression).render(**values)


def _write_sets(orgs, app_id="12345"):
    defaults = _defaults("03-github-engine.yml")
    route = {
        "prefix": "openhands-write",
        "mount": "github-openhands",
        "app_id": app_id,
        "orgs": orgs,
        "workflows": [],
        "permissions": OPENHANDS_PERMISSIONS,
        "token_ttl": "5m",
        "token_max_ttl": "10m",
    }
    values = {
        **defaults,
        "openbao_github_write_routes": [route],
    }
    return _render(
        defaults["openbao_github_write_permission_sets"], values
    )


def _oidc_defaults(orgs, workflows, app_id="12345"):
    defaults = _defaults("05f-pr-reconcile.yml")
    route = {
        "prefix": "openhands-write",
        "mount": "github-openhands",
        "app_id": app_id,
        "orgs": orgs,
        "workflows": workflows,
        "permissions": OPENHANDS_PERMISSIONS,
        "token_ttl": "5m",
        "token_max_ttl": "10m",
    }
    values = {
        **defaults,
        "openbao_github_openhands_write_orgs": orgs,
        "openbao_github_openhands_write_workflows": workflows,
        "openbao_github_openhands_app_id": app_id,
        "openbao_github_write_routes": [route],
        "openbao_github_openhands_write_permission_sets": _write_sets(orgs, app_id),
        "openbao_github_write_permission_sets": _write_sets(orgs, app_id),
        "openbao_github_write_workflow_ref_suffix": "@*",
        "openbao_github_openhands_write_set_prefix": "openhands-write",
    }
    values["openbao_github_write_oidc_roles"] = _render(
        defaults["openbao_github_write_oidc_roles"], values
    )
    for name in (
        "openbao_github_openhands_write_token_ttl",
        "openbao_github_openhands_write_token_max_ttl",
        "openbao_github_openhands_write_oidc_roles",
    ):
        values[name] = _render(defaults[name], values)
    return values


def _policy_defaults(orgs, app_id="12345"):
    defaults = _defaults("07c-base-policies.yml")
    route = {
        "prefix": "openhands-write",
        "mount": "github-openhands",
        "app_id": app_id,
        "orgs": orgs,
        "workflows": [],
        "permissions": OPENHANDS_PERMISSIONS,
        "token_ttl": "5m",
        "token_max_ttl": "10m",
    }
    expression = defaults["openbao_github_write_policies"]
    return _render(
        expression,
        {
            **defaults,
            "openbao_github_write_routes": [route],
            "openbao_github_write_permission_sets": _write_sets(orgs, app_id),
        },
    )


def _find_task(name):
    tasks = yaml.safe_load(TASKS.read_text(encoding="utf-8"))
    return next(task for task in tasks if task.get("name") == name)


def test_write_sets_are_exact_org_scoped_and_omitted_without_inputs():
    assert _write_sets([]) == []
    assert _write_sets(["ExampleOrg"], app_id="") == []

    sets = _write_sets(["ExampleOrg", "example-org"])
    assert [item["name"] for item in sets] == [
        "openhands-write-exampleorg",
        "openhands-write-example-org",
    ]
    assert [item["org_name"] for item in sets] == ["ExampleOrg", "example-org"]
    assert all(item["tier"] == "openhands-write" for item in sets)
    assert all(
        item["permissions"]
        == {
            "actions": "read",
            "checks": "read",
            "contents": "write",
            "metadata": "read",
            "pull_requests": "write",
        }
        for item in sets
    )
    assert all("installation_id" not in item for item in sets)

    engine = _defaults("03-github-engine.yml")
    mounts = _render(
        engine["openbao_github_permission_sets"],
        {
            "openbao_github_admin_permission_sets": [],
            "openbao_github_read_permission_sets": [],
            "openbao_github_personal_permission_sets": [],
            "openbao_github_openhands_permission_sets": [],
            "openbao_github_write_permission_sets_with_mounts": [
                {**item, "mount": "github-openhands"} for item in sets
            ],
            "openbao_github_openhands_mount": "github-openhands",
            "openbao_github_pepper_permission_sets": [],
            "openbao_github_everyday_mount": "github",
            "openbao_github_personal_mount": "github-personal",
            "openbao_github_pepper_mount": "github-pepper",
        },
    )
    assert [item["mount"] for item in mounts] == ["github-openhands"] * 2

    engine_values = {
        **engine,
        "openbao_github_openhands_installation_id": "303",
        "openbao_github_openhands_app_id": "12345",
        "openbao_github_openhands_pilot_repos": ["fixture-repo"],
    }
    pilot_sets = _render(
        engine["openbao_github_openhands_permission_sets"], engine_values
    )
    assert len(pilot_sets) == 1
    assert pilot_sets[0]["name"] == "openhands-pilot"
    assert pilot_sets[0]["repositories"] == ["fixture-repo"]


def test_openhands_write_policy_is_only_declared_for_configured_sets():
    engine = _defaults("03-github-engine.yml")
    unscheduled = _render(
        engine["openbao_unscheduled_empty_policy_names"],
        {
            "openbao_github_ci_resolver_repos": [],
            "openbao_github_ci_resolver_policy_name": "github-ci-resolver",
        },
    )
    assert unscheduled == ["github-ci-resolver"]
    assert _policy_defaults([]) == []

    policies = _policy_defaults(["ExampleOrg", "example-org"])
    assert [item["name"] for item in policies] == [
        "openhands-write-exampleorg",
        "openhands-write-example-org",
    ]
    assert [item["org"] for item in policies] == ["ExampleOrg", "example-org"]
    assert [item["set"]["name"] for item in policies] == [item["name"] for item in policies]

    environment = Environment(loader=FileSystemLoader(TEMPLATES))
    environment.filters["comment"] = lambda value: "# " + str(value)
    template = environment.get_template(policies[0]["template"])
    expected_paths = [
        "github-openhands/token/openhands-write-exampleorg",
        "github-openhands/token/openhands-write-example-org",
    ]
    for index, policy in enumerate(policies):
        rendered = template.render(
            ansible_managed="managed",
            item=policy,
        )
        paths = re.findall(
            r'(?m)^path "([^"]+)" \{\n  capabilities = \[([^\]]+)\]\n\}',
            rendered,
        )
        assert paths == [(expected_paths[index], '"create", "read", "update"')]
        assert all(path != expected_paths[1 - index] for path, _ in paths)


def test_openhands_pilot_policy_stays_scoped_to_pilot_set():
    environment = Environment(loader=FileSystemLoader(TEMPLATES))
    environment.filters["comment"] = lambda value: "# " + str(value)
    pilot_policy = environment.get_template("openhands-policy.hcl.j2").render(
        ansible_managed="managed",
        openbao_kv_mount="secret",
        openbao_github_permission_sets=[
            {
                "name": "openhands-pilot",
                "mount": "github-openhands",
                "tier": "openhands",
            },
            {
                "name": "openhands-write-exampleorg",
                "mount": "github-openhands",
                "tier": "openhands-write",
            },
            {
                "name": "openhands-write-example-org",
                "mount": "github-openhands",
                "tier": "openhands-write",
            },
        ],
    )
    assert 'path "github-openhands/token/openhands-pilot"' in pilot_policy
    assert 'path "github-openhands/token/openhands-write-exampleorg"' not in pilot_policy
    assert 'path "github-openhands/token/openhands-write-example-org"' not in pilot_policy
    assert re.findall(
        r'(?m)^path "([^"]+)" \{\n  capabilities = \[([^\]]+)\]\n\}',
        pilot_policy,
    ) == [
        (
            "github-openhands/token/openhands-pilot",
            '"create", "read", "update"',
        ),
        ("secret/data/apps/openhands", '"read"'),
        ("secret/metadata/apps/openhands", '"read"'),
        ("secret/data/apps/openhands-vikunja", '"read"'),
        ("secret/metadata/apps/openhands-vikunja", '"read"'),
    ]


def test_openhands_write_oidc_roles_are_declared_only_with_all_inputs():
    workflow = "example-org/example-repo/.github/workflows/write.yml"
    unset_orgs = _oidc_defaults([], [workflow])
    assert unset_orgs["openbao_github_openhands_write_oidc_roles"] == []
    assert _oidc_defaults(["ExampleOrg"], [])["openbao_github_openhands_write_oidc_roles"] == []
    assert _oidc_defaults(
        ["ExampleOrg"], [workflow], app_id=""
    )["openbao_github_openhands_write_oidc_roles"] == []

    values = _oidc_defaults(["ExampleOrg", "example-org"], [workflow])
    roles = values["openbao_github_openhands_write_oidc_roles"]
    assert [(role["name"], role["org"], role["set"]["name"]) for role in roles] == [
        ("openhands-write-exampleorg", "ExampleOrg", "openhands-write-exampleorg"),
        ("openhands-write-example-org", "example-org", "openhands-write-example-org"),
    ]
    assert values["openbao_github_openhands_write_workflow_ref_suffix"] == "@*"
    assert unset_orgs["openbao_github_openhands_write_token_ttl"] == "60m"
    assert unset_orgs["openbao_github_openhands_write_token_max_ttl"] == "60m"


def test_empty_org_list_declares_no_roles_policies_sets_or_write_policy_name():
    workflow = "example-org/example-repo/.github/workflows/write.yml"
    assert _write_sets([]) == []
    assert _oidc_defaults([], [workflow])["openbao_github_openhands_write_oidc_roles"] == []
    assert _policy_defaults([]) == []

    engine = _defaults("03-github-engine.yml")
    unscheduled = _render(
        engine["openbao_unscheduled_empty_policy_names"],
        {
            "openbao_github_ci_resolver_repos": [],
            "openbao_github_ci_resolver_policy_name": "github-ci-resolver",
        },
    )
    assert unscheduled == ["github-ci-resolver"]
    assert not any("openhands" in name for name in unscheduled)


def test_each_openhands_write_oidc_role_is_bound_to_one_org_and_compares_all_fields():
    workflows = [
        "example-org/example-repo/.github/workflows/write.yml",
        "example-org/example-repo/.github/workflows/build.yml",
    ]
    values = _oidc_defaults(["ExampleOrg", "example-org"], workflows)
    roles = values["openbao_github_openhands_write_oidc_roles"]
    task = _find_task("Reconcile each GitHub write OIDC role")
    payload = task["ansible.builtin.command"]["stdin"]
    claims = task["vars"]["_github_write_role_claims"]
    route = {
        "prefix": "openhands-write",
        "mount": "github-openhands",
        "app_id": "12345",
        "orgs": ["ExampleOrg", "example-org"],
        "workflows": workflows,
        "permissions": OPENHANDS_PERMISSIONS,
        "token_ttl": "5m",
        "token_max_ttl": "10m",
    }

    assert "job_workflow_ref" in claims
    assert "openbao_github_write_workflow_ref_suffix" in claims[
        "job_workflow_ref"
    ]
    assert "repository_owner" in claims
    assert claims["repository_owner"].split() == (
        "{{ ([item.org] + (_github_write_route.extra_repository_owners | default([], true)))"
        " | unique | sort(case_sensitive=true) | list }}"
    ).split()
    for role in roles:
        rendered_claims = _render(
            "{{ claims }}",
            {
                "claims": {
                    "job_workflow_ref": _render(
                        claims["job_workflow_ref"],
                        {
                            "_github_write_route": route,
                            "openbao_github_write_workflow_ref_suffix": "@*",
                        },
                    ),
                    "repository_owner": _render(
                        claims["repository_owner"],
                        {"item": role, "_github_write_route": route},
                    ),
                }
            },
        )
        assert rendered_claims == {
            "job_workflow_ref": [f"{workflow}@*" for workflow in workflows],
            "repository_owner": [role["org"]],
        }
    assert "'role_type': 'jwt'" in payload
    assert "'user_claim': 'job_workflow_ref'" in payload
    assert "'bound_claims_type': 'glob'" in payload
    assert "'token_policies': item.name," in payload
    assert "'token_no_default_policy': true" in payload
    assert "'token_type': 'batch'" in payload
    assert "'bound_audiences': _github_write_role_audiences," in payload
    audiences = task["vars"]["_github_write_role_audiences"]
    for role in roles:
        assert _render(
            audiences,
            {"item": role, "_github_write_route": dict(route, extra_repository_owners=["JacobPEvans"])},
        ) == sorted({f"https://github.com/{role['org']}", "https://github.com/JacobPEvans"})
    assert "_github_write_route.token_ttl" in payload
    assert "_github_write_route.token_max_ttl" in payload

    drift_guard = task["when"][-1]
    for field in (
        ".role_type",
        ".bound_audiences",
        ".bound_claims",
        ".bound_claims_type",
        ".user_claim",
        ".token_policies",
        ".token_no_default_policy",
        ".token_type",
        ".token_ttl",
        ".token_max_ttl",
    ):
        assert field in drift_guard

    read = _find_task("Read each GitHub write OIDC role")
    assert "openbao_github_oidc_role_targets" in read["vars"]
    assert "openbao_github_oidc_role_targets" in " ".join(read["when"])
    assert "openbao_select | default({}) | length == 0" in " ".join(task["when"])
    assert task["loop"] == read["loop"] == "{{ openbao_github_write_oidc_roles }}"
    assert task["loop_control"]["label"] == read["loop_control"]["label"] == "{{ item.name }}"
    assert task["loop_control"]["index_var"] == "openbao_github_write_role_index"
    live_role = task["vars"]["_github_write_role_live"]
    assert "openbao_github_oidc_write_roles_current.results[" in live_role
    assert "openbao_github_write_role_index" in live_role
    assert "openbao_github_oidc_write_roles_current.results[" in drift_guard
    assert "openbao_github_write_role_index" in drift_guard


def test_route_ref_suffixes_replace_the_shared_suffix_for_each_workflow():
    claims = _find_task("Reconcile each GitHub write OIDC role")["vars"][
        "_github_write_role_claims"
    ]
    workflows = [
        "example-org/example-repo/.github/workflows/gate.yml",
        "example-org/example-repo/.github/workflows/check.yml",
    ]
    route = {
        "workflows": workflows,
        "workflow_ref_suffixes": ["@refs/heads/main", "@refs/tags/v*"],
    }
    assert _render(
        claims["job_workflow_ref"],
        {"_github_write_route": route, "openbao_github_write_workflow_ref_suffix": "@*"},
    ) == [
        f"{workflow}{suffix}"
        for workflow in workflows
        for suffix in ("@refs/heads/main", "@refs/tags/v*")
    ]


def test_preexisting_oidc_tasks_are_gated_before_register_dependencies():
    tasks = yaml.safe_load(TASKS.read_text(encoding="utf-8"))
    first_openhands_task = next(
        index
        for index, task in enumerate(tasks)
        if task.get("name") == "Read each GitHub write OIDC role"
    )
    full_run_guard = "openbao_select | default({}) | length == 0"
    selected_role_policy_names = {
        "ci-ai-review": "openbao_ci_ai_review_policy_name",
        "ci-evals": "openbao_ci_evals_policy_name",
        "pr-reconcile-sweep": "openbao_github_pr_reconcile_policy_name",
        "pr-reconcile": "openbao_github_pr_reconcile_caller_policy_name",
    }
    selection_guards = {
        f"{action} the {role} OIDC role": (
            f"{full_run_guard} or {policy_name}\n"
            "   in ((openbao_selected_objects | default({})).get('github_oidc_roles', [])\n"
            "       | map(attribute='name') | list)"
        )
        for role, policy_name in selected_role_policy_names.items()
        for action in ("Read", "Reconcile")
    }

    for task in tasks[:first_openhands_task]:
        name = task["name"]
        if name == "Assert legacy OpenHands roles exclude the repository-scoped workflow":
            assert "when" not in task  # Also guards scoped role-only selections.
            continue
        assert task["when"][0] == selection_guards.get(name, full_run_guard), name

    enable = _find_task("Enable the GitHub Actions OIDC auth method")
    assert enable["when"][0] == full_run_guard


@pytest.mark.parametrize("workflow", [
    "JacobPEvans/.github-ai/.github/workflows/openhands-pr-fix-scoped.yml",
    "jacobpevans/.github-ai/.github/workflows/openhands-pr-fix-scoped.yml",
    "JacobPEvans/.GitHub-AI/.github/workflows/openhands-pr-fix-scoped.yml",
    "jacobpevans/.GITHUB-AI/.github/workflows/openhands-pr-fix-scoped.yml",
    "JacobPEvans/.github-ai/.github/workflows/*.yml",
    "*/*/.github/workflows/openhands-pr-fix.yml",
    "JacobPEvans/.github-ai/.github/workflows/openhands-pr-fix.yml@refs/tags/v4",
])
def test_legacy_openhands_oidc_rejects_scoped_and_wildcard_workflows_before_writes(workflow):
    tasks = yaml.safe_load(TASKS.read_text())
    guard = tasks[0]
    assert guard["name"] == "Assert legacy OpenHands roles exclude the repository-scoped workflow"
    assert "when" not in guard
    conditions = guard["ansible.builtin.assert"]["that"]
    values = {"openbao_legacy_openhands_route": {"workflows": [workflow]}}
    assert not all(render_value(values, "{{ " + condition + " }}") for condition in conditions)
    values["openbao_legacy_openhands_route"]["workflows"] = [
        "JacobPEvans/.github-ai/.github/workflows/openhands-pr-fix.yml",
        "example-org/shared/.github/workflows/other.yaml",
    ]
    assert all(render_value(values, "{{ " + condition + " }}") for condition in conditions)
    mount_tasks = yaml.safe_load((TASKS.parent / "05b-github-app-mount.yml").read_text())
    mount_guard = next(task for task in mount_tasks if task.get("name", "").startswith("Assert GitHub write route inputs"))
    assert any(conditions[3].split("| reject", 1)[1] in expression for expression in mount_guard["ansible.builtin.assert"]["that"])


@pytest.mark.parametrize("workflow", [
    "*", "JacobPEvans/.github-ai/.github/workflows/openhands-pr-fix.yml@refs/tags/v4",
    "JacobPEvans/.github-ai/.github/workflows/openhands-pr-fix-scoped.yml@refs/heads/topic",
])
def test_repo_workflow_and_permission_overrides_cannot_widen_literal_boundaries(workflow):
    values = _repo_values({"12345": "ExampleOrg/fixture-repo"})
    values.update(
        openbao_github_openhands_repo_workflow_refs=[workflow],
        openbao_github_openhands_write_permissions={**OPENHANDS_PERMISSIONS, "statuses": "write"},
    )
    role = render_value(values, "{{ openbao_github_openhands_repo_roles }}")[0]
    write = yaml.safe_load((TASKS.parent / "reconcile-openhands-repo-oidc.yml").read_text())[1]
    values.update(write["vars"], openbao_github_openhands_repo_role=role)
    payload = json.loads(render_value(values, write["ansible.builtin.command"]["stdin"]))
    assert payload["bound_claims"]["job_workflow_ref"] == [
        "JacobPEvans/.github-ai/.github/workflows/openhands-pr-fix-scoped.yml@refs/heads/main",
        "JacobPEvans/.github-ai/.github/workflows/openhands-pr-fix-scoped.yml@refs/tags/v4",
    ]
    environment = Environment(loader=FileSystemLoader(TEMPLATES))
    environment.filters["comment"] = lambda value: "# " + str(value)
    policy = environment.get_template(role["template"]).render(
        **{**values, "item": role, "ansible_managed": "managed", "openbao_github_everyday_mount": "github"}
    )
    permissions = re.search(r'"permissions" = \[\{ (.*?) \}\]', policy).group(1)
    actual = dict(re.findall(r'"([a-z_]+)" = "(read|write)"', permissions))
    assert actual == OPENHANDS_PERMISSIONS
    assert actual == _defaults("03-github-engine.yml")["openbao_github_write_permission_profiles"]["openhands-write"]


def _repo_values(allowlist):
    return {
        **_defaults("03-github-engine.yml"),
        **_defaults("05f-pr-reconcile.yml"),
        **_defaults("05f-openhands-repositories.yml"),
        "openbao_github_openhands_repo_allowlist": allowlist,
    }


@pytest.mark.parametrize("allowlist", [
    None, [], "12345", {12345: "ExampleOrg/fixture-repo"},
    {"0": "ExampleOrg/fixture-repo"}, {"001": "ExampleOrg/fixture-repo"},
    {"12345": "ExampleOrg/*"}, {"12345": "ExampleOrg/repo,other"},
    {"12345": "ExampleOrg"}, {"12345": "ExampleOrg/.."},
    {"12345": ["ExampleOrg/fixture-repo"]},
    {"12345": "ExampleOrg/repo", "67890": "exampleorg/REPO"},
    {"12345": "ExampleOrg/repo", "67890": "OtherOrg/*"},
])
def test_invalid_repo_allowlist_declares_no_role_or_policy(allowlist):
    values = _repo_values(allowlist)
    assert render_value(values, "{{ openbao_github_openhands_repo_allowlist_valid }}") is False
    assert render_value(values, "{{ openbao_github_openhands_repo_roles }}") == []


def test_shipped_repo_allowlist_declares_only_the_approved_fixture():
    allowlist = _defaults("05f-openhands-repositories.yml")["openbao_github_openhands_repo_allowlist"]
    assert allowlist == {"1453413294": "JacobPEvans-ai/pr-automation-fixture"}
    assert "1458573687" not in allowlist
    assert "JacobPEvans-ai/merge-flow-fixture" not in allowlist.values()
    assert render_value(_repo_values(allowlist), "{{ openbao_github_openhands_repo_roles }}") == [{
        "name": "openhands-write-repo-1453413294", "repository_id": "1453413294",
        "repository": "JacobPEvans-ai/pr-automation-fixture", "org": "JacobPEvans-ai",
        "repo": "pr-automation-fixture", "template": "openhands-repo-policy.hcl.j2",
    }]


def test_repo_allowlist_is_the_single_role_and_policy_catalog_and_empty_override_disables_it():
    assert render_value(_repo_values({}), "{{ openbao_github_openhands_repo_roles }}") == []
    values = _repo_values({"12345": "ExampleOrg/fixture-repo", "67890": "OtherOrg/other"})
    roles = render_value(values, "{{ openbao_github_openhands_repo_roles }}")
    assert [role["name"] for role in roles] == ["openhands-write-repo-12345", "openhands-write-repo-67890"]
    assert roles[0] == {
        "name": "openhands-write-repo-12345", "repository_id": "12345",
        "repository": "ExampleOrg/fixture-repo", "org": "ExampleOrg",
        "repo": "fixture-repo", "template": "openhands-repo-policy.hcl.j2",
    }
    assert "+ openbao_github_openhands_repo_roles" in _defaults("07c-base-policies.yml")["openbao_base_policies"]
    assert "openbao_github_openhands_repo_roles" in _defaults("00-selection.yml")["openbao_select_profiles"]["github_oidc_roles"]["candidates"]
    assert "openbao_github_openhands_repo_roles" in _defaults("07a-derived-rollups-and-ttls.yml")["openbao_ai_admin_window_oidc_role_policies"]
    assert render_value(values, "{{ openbao_github_openhands_write_permissions }}") == OPENHANDS_PERMISSIONS
    for filename in ("07c-approle-undeclared-exceptions.yml", "03-github-engine.yml"):
        assert "openbao_github_openhands_repo_roles" not in (DEFAULTS / filename).read_text()


@pytest.mark.parametrize("shipped, repository_id, org, repo", [
    (False, "12345", "ExampleOrg", "fixture-repo"),
    (True, "1453413294", "JacobPEvans-ai", "pr-automation-fixture"),
])
def test_repo_oidc_payload_binds_repository_id_owner_audience_and_exact_scoped_workflow(
    shipped, repository_id, org, repo,
):
    allowlist = (
        _defaults("05f-openhands-repositories.yml")["openbao_github_openhands_repo_allowlist"]
        if shipped else {repository_id: f"{org}/{repo}"}
    )
    values = _repo_values(allowlist)
    role = render_value(values, "{{ openbao_github_openhands_repo_roles }}")[0]
    tasks = yaml.safe_load((TASKS.parent / "reconcile-openhands-repo-oidc.yml").read_text())
    read, write = tasks
    values.update(write["vars"], openbao_github_openhands_repo_role=role)
    payload = json.loads(render_value(values, write["ansible.builtin.command"]["stdin"]))
    assert payload == {
        "role_type": "jwt", "user_claim": "job_workflow_ref",
        "bound_audiences": [f"https://github.com/{org}"],
        "bound_claims": {
            "repository": f"{org}/{repo}", "repository_id": repository_id,
            "repository_owner": org,
            "job_workflow_ref": [
                "JacobPEvans/.github-ai/.github/workflows/openhands-pr-fix-scoped.yml@refs/heads/main",
                "JacobPEvans/.github-ai/.github/workflows/openhands-pr-fix-scoped.yml@refs/tags/v4",
            ],
        },
        "bound_claims_type": "string", "token_policies": f"openhands-write-repo-{repository_id}",
        "token_no_default_policy": True, "token_type": "batch",
        "token_ttl": "60m", "token_max_ttl": "60m",
    }
    assert read["check_mode"] is False
    assert read["no_log"] is True and write["no_log"] is True
    assert "bao delete" not in json.dumps(tasks)
    include = _find_task("Reconcile repository-scoped OpenHands OIDC roles")
    assert include["loop"] == "{{ openbao_github_openhands_repo_roles }}"
    assert "github_oidc_roles" in include["when"][1]
    assert "openbao_github_openhands_repo_role.name" in include["when"][1]
    for field in payload:
        assert field in write["when"], field

    live = {**payload, "token_policies": [role["name"]], "token_ttl": 3600, "token_max_ttl": 3600}
    values["openbao_github_openhands_repo_role_current"] = {"rc": 0, "stdout": json.dumps({"data": live})}
    assert render_value(values, "{{ " + write["when"] + " }}") is False
    for field, changed in {
        "role_type": "oidc", "user_claim": "repository",
        "bound_claims_type": "glob", "bound_audiences": ["https://github.com/OtherOrg"],
        "bound_claims": {**payload["bound_claims"], "repository_id": "67890"},
        "token_policies": [role["name"], "github-write"], "token_no_default_policy": False,
        "token_type": "service", "token_ttl": 7200, "token_max_ttl": 7200,
    }.items():
        values["openbao_github_openhands_repo_role_current"]["stdout"] = json.dumps({"data": {**live, field: changed}})
        assert render_value(values, "{{ " + write["when"] + " }}") is True, field
