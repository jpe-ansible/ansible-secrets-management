"""The API gateway may mint only the configured OpenHands pilot token set."""

import pytest
import yaml

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from openbao_reconcile_bounds_helpers import (
    DEFAULTS,
    ROOT,
    TEMPLATES,
    _capabilities,
    _render,
    _render_value,
    _stanzas,
)
from _agent_app_logins import agent_tier_values


APPROLE_NAME = "agentgateway-openhands-mint"
POLICY_NAME = "agentgateway-openhands-mint"
ADDRESS_KEY = "OPENBAO_AGENTGATEWAY_OPENHANDS_MINT_SECRET_ID_CIDR"
REPOSITORIES_VARIABLE = "openbao_github_openhands_pilot_repos"
SHARED_REPOSITORY_KEY = "OPENBAO_GITHUB_OPENHANDS_PILOT_REPOS"
SHARED_INSTALLATION_KEY = "OPENBAO_GITHUB_OPENHANDS_DRYVIST_INSTALLATION_ID"
APP_ID_KEY = "OPENBAO_GITHUB_OPENHANDS_APP_ID"
APP_PRIVATE_KEY_KEY = "OPENBAO_GITHUB_OPENHANDS_APP_PRIVATE_KEY"
APPROLE_TASKS = ROOT / "roles/openbao/tasks/init/10-approles.yml"
APP_SET_CHECKS = ROOT / "roles/openbao/tasks/init/05b-github-app-set-checks.yml"


PILOT_PERMISSIONS = {
    "actions": "read",
    "checks": "read",
    "contents": "write",
    "metadata": "read",
    "pull_requests": "write",
}


@pytest.fixture
def gateway_defaults(monkeypatch):
    for name in (
        ADDRESS_KEY,
        APP_ID_KEY,
        APP_PRIVATE_KEY_KEY,
        SHARED_REPOSITORY_KEY,
        "OPENBAO_GITHUB_OPENHANDS_WRITE_ORGS",
        "OPENBAO_GITHUB_OPENHANDS_WRITE_WORKFLOWS",
        "OPENBAO_GITHUB_OPENHANDS_WORKFLOWS_ORGS",
        "OPENBAO_GITHUB_OPENHANDS_WORKFLOWS_WORKFLOWS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENBAO_TERRAKUBE_NETWORK_WORKSPACE", "fixture-network")
    monkeypatch.setenv("OPENBAO_TERRAKUBE_AWS_WORKSPACE", "fixture-aws")

    values = {}
    for path in sorted(DEFAULTS.glob("*.yml")):
        values.update(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    values.update(agent_tier_values())
    values.update(
        ansible_managed="test fixture",
        openbao_management_cidrs="192.0.2.0/24",
        openbao_platform_env={},
        llm_router_key_catalog_facts={"openbao_router_key_catalog": {}},
    )
    return values


def _configure_openhands_pilot(values, monkeypatch, *, repos=None):
    monkeypatch.setenv(APP_ID_KEY, "fixture-app-id")
    monkeypatch.setenv(APP_PRIVATE_KEY_KEY, "fixture-private-key")
    if repos is not None:
        values[REPOSITORIES_VARIABLE] = list(repos)


def _gateway_identity(values, address):
    values["openbao_platform_env"][ADDRESS_KEY] = address
    roles = _render_value(values, "{{ openbao_approles }}")
    policies = _render_value(values, "{{ openbao_policies }}")
    values["openbao_approles"] = roles
    values["openbao_policies"] = policies
    return roles, policies


def _named(items, name):
    return [item for item in items if item["name"] == name]


def _assert_task(path, starts_with):
    for task in yaml.safe_load(path.read_text(encoding="utf-8")):
        if task.get("name", "").startswith(starts_with):
            return task
    raise AssertionError(f"assert task starting {starts_with!r} not found in {path}")


def test_agentgateway_openhands_mint_identity_is_absent_without_address(gateway_defaults):
    roles, policies = _gateway_identity(gateway_defaults, "")
    rotated = _render_value(
        gateway_defaults, "{{ openbao_secrets_domain_approle_names }}"
    )

    assert _named(roles, APPROLE_NAME) == []
    assert _named(policies, POLICY_NAME) == []
    assert APPROLE_NAME not in rotated


def test_agentgateway_openhands_mint_address_key_is_a_platform_bind_input(
    gateway_defaults,
):
    keys = _render_value(gateway_defaults, "{{ openbao_platform_bind_keys }}")
    assert ADDRESS_KEY in keys


def test_agentgateway_openhands_mint_identity_is_bound_and_rotated_with_address(
    gateway_defaults,
):
    roles, _policies = _gateway_identity(gateway_defaults, "192.0.2.30/32")
    role, = _named(roles, APPROLE_NAME)
    gateway_defaults["openbao_approles"] = roles

    role_class = _render_value(
        gateway_defaults, "{{ openbao_approle_cidr_class_map }}"
    )[APPROLE_NAME]
    parameters = _render_value(
        gateway_defaults, "{{ openbao_approle_cli_parameters }}"
    )[APPROLE_NAME]
    ttls = _render_value(
        gateway_defaults, "{{ openbao_approle_secret_id_ttl_overrides }}"
    )
    openhands = next(item for item in roles if item["name"] == "openhands")
    rotated = _render_value(
        gateway_defaults, "{{ openbao_secrets_domain_approle_names }}"
    )

    assert role["secret_id_bound_cidrs"] == "192.0.2.30/32"
    assert role_class == "machine"
    assert role.get("token_policies", [role.get("policy")]) == [POLICY_NAME]
    assert parameters["token_policies"] == POLICY_NAME
    assert role["secret_id_num_uses"] == 0
    assert parameters["secret_id_num_uses"] == "0"
    assert role["token_ttl"] == openhands["token_ttl"] == "1h"
    assert role["token_max_ttl"] == openhands["token_max_ttl"] == "1h"
    assert ttls[APPROLE_NAME] == _render_value(
        gateway_defaults, "{{ openbao_rotated_domain_secret_id_ttl }}"
    )
    assert rotated.count(APPROLE_NAME) == 1


def test_agentgateway_openhands_mint_policy_has_only_the_pilot_token_grant(
    gateway_defaults, monkeypatch
):
    _configure_openhands_pilot(
        gateway_defaults, monkeypatch, repos=["example-org/fixture-repo"]
    )
    roles, policies = _gateway_identity(gateway_defaults, "192.0.2.30/32")
    gateway_defaults["openbao_approles"] = roles
    gateway_defaults["openbao_policies"] = policies
    gateway_defaults["openbao_github_permission_sets"] = _render_value(
        gateway_defaults, "{{ openbao_github_permission_sets }}"
    )
    policy, = _named(policies, POLICY_NAME)

    rendered = _render(TEMPLATES / policy["template"], gateway_defaults)
    stanzas = list(_stanzas(rendered))
    assert [path for path, _body in stanzas] == [
        "github-openhands/token/openhands-pilot-example-org-fixture-repo"
    ]
    assert _capabilities(stanzas[0][1]) == ["create", "read", "update"]
    assert "data/" not in rendered
    assert "metadata/" not in rendered
    assert "*" not in rendered


def test_agentgateway_openhands_mint_policy_without_pilot_is_empty_and_unscheduled(
    gateway_defaults,
):
    _roles, policies = _gateway_identity(gateway_defaults, "192.0.2.30/32")
    gateway_defaults["openbao_policies"] = policies
    policy, = _named(policies, POLICY_NAME)

    rendered = _render(TEMPLATES / policy["template"], gateway_defaults)
    assert list(_stanzas(rendered)) == []

    # An empty policy document stays out of the scheduled policy writer, so it
    # cannot replace a live policy with no grants.
    unscheduled = _render_value(
        gateway_defaults, "{{ openbao_unscheduled_empty_policy_names }}"
    )
    assert POLICY_NAME in unscheduled


def test_openhands_pilot_sets_need_an_app_id_and_are_one_per_approved_entry(
    gateway_defaults, monkeypatch
):
    # Without an App ID there is no mount to hold a set, so none is declared.
    assert _render_value(
        gateway_defaults, "{{ openbao_github_openhands_permission_sets }}"
    ) == []

    _configure_openhands_pilot(
        gateway_defaults,
        monkeypatch,
        repos=["example-org/fixture-one", "example-org/fixture-two"],
    )
    sets = _render_value(
        gateway_defaults, "{{ openbao_github_openhands_permission_sets }}"
    )

    assert [item["name"] for item in sets] == [
        "openhands-pilot-example-org-fixture-one",
        "openhands-pilot-example-org-fixture-two",
    ]
    for item, repository in zip(
        sets, ["example-org/fixture-one", "example-org/fixture-two"]
    ):
        owner, name = repository.split("/", 1)
        assert item["tier"] == "openhands"
        assert item["org_name"] == owner
        assert item["repositories"] == [name]
        assert "installation_id" not in item
        assert item["permissions"] == PILOT_PERMISSIONS


def test_two_openhands_pilot_repositories_grant_two_exact_policy_paths(
    gateway_defaults, monkeypatch
):
    _configure_openhands_pilot(
        gateway_defaults,
        monkeypatch,
        repos=["example-org/fixture-one", "example-org/fixture-two"],
    )
    values = dict(
        gateway_defaults,
        openbao_github_permission_sets=_render_value(
            gateway_defaults, "{{ openbao_github_permission_sets }}"
        ),
    )
    expected = [
        "github-openhands/token/openhands-pilot-example-org-fixture-one",
        "github-openhands/token/openhands-pilot-example-org-fixture-two",
    ]

    for template in (
        TEMPLATES / "openhands-policy.hcl.j2",
        TEMPLATES / "agentgateway-openhands-mint-policy.hcl.j2",
    ):
        rendered = _render(template, values)
        assert [path for path, _body in _stanzas(rendered) if "/token/" in path] == expected
        assert "*" not in rendered


def _assertion_holds(task, values, **overrides):
    context = dict(values, **task.get("vars", {}), **overrides)
    return all(
        _render_value(context, "{{ " + predicate + " }}")
        for predicate in task["ansible.builtin.assert"]["that"]
    )


@pytest.mark.parametrize(("repos", "holds"), [
    (["example-org/fixture-one", "example-org/fixture-two"], True),
    (["fixture-one"], False),
    (["bad_owner/fixture-one"], False),
    (["example-org/.."], False),
    (["Example-Org/Fixture-One", "example-org/fixture-one"], False),
])
def test_the_pilot_list_takes_only_distinct_owner_and_repository_entries(
    gateway_defaults, monkeypatch, repos, holds
):
    _configure_openhands_pilot(gateway_defaults, monkeypatch, repos=repos)
    task = _assert_task(APP_SET_CHECKS, "Assert the OpenHands pilot repository list")
    sets = _render_value(gateway_defaults, "{{ openbao_github_openhands_permission_sets }}")
    mount = {"mount": "github-openhands", "permission_sets": sets}

    assert _assertion_holds(task, gateway_defaults, gm=mount) is holds
    # A set that no approved entry asks for is refused as well.
    extra = dict(mount, permission_sets=[*sets, dict(sets[0], name="openhands-pilot-extra")])
    assert not _assertion_holds(task, gateway_defaults, gm=extra)


@pytest.mark.parametrize(("change", "holds"), [
    ({}, True),
    ({"repositories": []}, False),
    ({"repositories": ["fixture-repo", "fixture-two"]}, False),
    ({"installation_id": "303"}, False),
    ({"name": "openhands-pilot-example-org-other"}, False),
    ({"name": "openhands-pilot-other-org-fixture-repo", "org_name": "other-org"}, False),
    ({"permissions": {**PILOT_PERMISSIONS, "workflows": "write"}}, False),
    ({"permissions": {**PILOT_PERMISSIONS, "actions": "write"}}, False),
])
def test_a_pilot_set_must_match_its_entry_and_the_exact_permission_map(
    gateway_defaults, monkeypatch, change, holds
):
    _configure_openhands_pilot(
        gateway_defaults, monkeypatch, repos=["example-org/fixture-repo"]
    )
    task = _assert_task(
        APP_SET_CHECKS, "Assert each OpenHands pilot set is scoped to one repository"
    )
    sets = _render_value(gateway_defaults, "{{ openbao_github_openhands_permission_sets }}")
    item = {**sets[0], **change}
    # The check holds its own copy of the map, so a wider default does not pass.
    values = dict(gateway_defaults, openbao_github_openhands_permissions=item["permissions"])

    assert _assertion_holds(task, values, item=item) is holds


@pytest.mark.parametrize(("installation", "repository", "declared"), [
    ("303", ".fixture-shared", True),
    ("", ".fixture-shared", False),
    ("303", "", False),
    ("303", "fixture-one,fixture-two", False),
])
def test_the_shared_set_stays_one_repository_of_its_installation(
    gateway_defaults, monkeypatch, installation, repository, declared
):
    _configure_openhands_pilot(gateway_defaults, monkeypatch, repos=["example-org/fixture-one"])
    monkeypatch.setenv(SHARED_REPOSITORY_KEY, repository)
    gateway_defaults["openbao_platform_env"][SHARED_INSTALLATION_KEY] = installation
    sets = _render_value(gateway_defaults, "{{ openbao_github_openhands_permission_sets }}")
    shared = _named(sets, "openhands-pilot")

    assert shared == ([{
        "name": "openhands-pilot", "tier": "openhands", "installation_id": installation,
        "repositories": [repository], "permissions": PILOT_PERMISSIONS,
    }] if declared else [])
    assert len(sets) == 1 + len(shared)
    assert _assertion_holds(
        _assert_task(APP_SET_CHECKS, "Assert the OpenHands pilot repository list"),
        gateway_defaults, gm={"mount": "github-openhands", "permission_sets": sets},
    )
    each = _assert_task(APP_SET_CHECKS, "Assert each OpenHands pilot set is scoped to one repository")
    assert all(_assertion_holds(each, gateway_defaults, item=item) for item in sets)
    for change in ({"installation_id": "404"}, {"repositories": []}, {"repositories": ["one", "two"]},
                   {"permissions": {**PILOT_PERMISSIONS, "workflows": "write"}}, {"org_name": "example-org"}):
        assert not any(_assertion_holds(each, gateway_defaults, item={**item, **change}) for item in shared)


def test_the_approved_repositories_pass_both_checks(gateway_defaults, monkeypatch):
    _configure_openhands_pilot(gateway_defaults, monkeypatch)
    sets = _render_value(gateway_defaults, "{{ openbao_github_openhands_permission_sets }}")
    each = _assert_task(APP_SET_CHECKS, "Assert each OpenHands pilot set is scoped to one repository")

    assert _assertion_holds(
        _assert_task(APP_SET_CHECKS, "Assert the OpenHands pilot repository list"),
        gateway_defaults, gm={"mount": "github-openhands", "permission_sets": sets},
    )
    assert len(sets) == 4
    assert all(_assertion_holds(each, gateway_defaults, item=item) for item in sets)


def test_agentgateway_openhands_mint_address_assertion_rejects_a_wider_range():
    task = next(
        task
        for task in yaml.safe_load(APPROLE_TASKS.read_text(encoding="utf-8"))
        if "ansible.builtin.assert" in task
        and any(
            "openbao_agentgateway_openhands_mint_secret_id_cidr" in predicate
            for predicate in task["ansible.builtin.assert"]["that"]
        )
    )
    (predicate,) = task["ansible.builtin.assert"]["that"]

    templar = Templar(loader=DataLoader())
    templar.available_variables = {
        "openbao_agentgateway_openhands_mint_secret_id_cidr": "192.0.2.0/24"
    }
    result = templar.template(trust_as_template("{{ " + predicate + " }}"))
    assert result is False
