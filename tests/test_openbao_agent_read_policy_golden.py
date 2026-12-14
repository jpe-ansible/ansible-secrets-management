"""The shared read-policy template renders the checked-in policy goldens."""

import pytest
import yaml
from ansible.errors import AnsibleError

from openbao_reconcile_bounds_helpers import (
    DEFAULTS,
    ROOT,
    TEMPLATES,
    _render,
    _stanzas,
)
from _agent_app_logins import agent_tier_values
from test_openbao_hermes_agent_roster import PEPPER_MOUNT_INPUTS

GOLDEN = ROOT / "tests" / "fixtures" / "agent-read-policies"
AGENTS = ("pepper", "donna", "jarvis")


@pytest.fixture
def agent_policy_defaults(monkeypatch):
    for name in PEPPER_MOUNT_INPUTS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENBAO_TERRAKUBE_NETWORK_WORKSPACE", "fixture-network")
    monkeypatch.setenv("OPENBAO_TERRAKUBE_AWS_WORKSPACE", "fixture-aws")

    values = {}
    for path in sorted(DEFAULTS.glob("*.yml")):
        values.update(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    values.update(agent_tier_values())
    values.update(
        ansible_managed="test fixture",
        openbao_platform_env={
            "OPENBAO_PEPPER_SECRET_ID_CIDR": "pepper-fixture-cidr",
            "OPENBAO_JARVIS_SECRET_ID_CIDR": "jarvis-fixture-cidr",
        },
        llm_router_key_catalog_facts={"openbao_router_key_catalog": {}},
    )
    return values


@pytest.mark.parametrize("agent", AGENTS)
def test_agent_read_policy_matches_golden(agent, agent_policy_defaults):
    policy = agent_policy_defaults["openbao_agent_read_policies"][agent]
    rendered = _render(
        TEMPLATES / "agent-read-policy.hcl.j2",
        dict(agent_policy_defaults, _agent_read_policy=policy),
    )

    assert rendered.encode("utf-8") == (GOLDEN / f"{agent}.hcl").read_bytes()


def test_agent_read_policy_requires_a_matching_slack_app(agent_policy_defaults):
    agent = "pepper"
    policy = agent_policy_defaults["openbao_agent_read_policies"][agent]
    values = dict(agent_policy_defaults)
    values["openbao_oauthapp_slack_apps"] = [
        app
        for app in values["openbao_oauthapp_slack_apps"]
        if app["name"] != agent
    ]

    with pytest.raises(
        AnsibleError,
        match="agent-read-policy: no matching OAuthapp Slack app is declared",
    ):
        _render(
            TEMPLATES / "agent-read-policy.hcl.j2",
            dict(values, _agent_read_policy=policy),
        )


@pytest.mark.parametrize(
    ("zone_leaf", "match"),
    [
        (
            {"mount": "undeclared", "service": "nautobot", "access": "ro"},
            "must be a declared non-admin zone mount",
        ),
        (
            {"mount": "admin", "service": "nautobot", "access": "ro"},
            "must be a declared non-admin zone mount",
        ),
        (
            {"mount": "int", "service": "nautobot", "instance": "ro"},
            "path must be <service>/<instance>/<access>",
        ),
        (
            {"mount": "int", "service": "nautobot", "instance": "*", "access": "ro"},
            "path must be <service>/<instance>/<access>",
        ),
        (
            {"mount": "int", "service": "nautobot", "instance": "+", "access": "ro"},
            "path must be <service>/<instance>/<access>",
        ),
        (
            {"mount": "int", "service": "nautobot", "access": "write"},
            "path must be <service>/<instance>/<access>",
        ),
        (
            {"mount": "int", "service": "nautobot", "instance": "", "access": "ro"},
            "path must be <service>/<instance>/<access>",
        ),
        (
            {"mount": "int", "service": "/nautobot", "access": "ro"},
            "path must be <service>/<instance>/<access>",
        ),
        (
            {"mount": "int"},
            "path must be <service>/<instance>/<access>",
        ),
        (
            {"service": "nautobot", "access": "ro"},
            "must be a declared non-admin zone mount",
        ),
        pytest.param(
            {"mount": "int", "path": "nautobot/main/ro"},
            "zone_read_paths no longer accepts path",
            id="legacy-path",
        ),
        pytest.param(
            {"mount": "int", "service": "Bambu", "access": "rw"},
            "service and instance matching",
            id="bad-service",
        ),
    ],
)
def test_agent_read_policy_rejects_invalid_zone_read_paths(
    agent_policy_defaults, zone_leaf, match
):
    agent = "jarvis"
    policy = agent_policy_defaults["openbao_agent_read_policies"][agent]
    values = dict(agent_policy_defaults)
    values["openbao_hermes_agent_roster"] = dict(values["openbao_hermes_agent_roster"])
    values["openbao_hermes_agent_roster"][agent] = dict(
        values["openbao_hermes_agent_roster"][agent],
        zone_read_paths=[zone_leaf],
    )

    with pytest.raises(AnsibleError, match=match):
        _render(
            TEMPLATES / "agent-read-policy.hcl.j2",
            dict(values, _agent_read_policy=policy),
        )


def test_agent_read_policy_renders_no_zone_leaves_when_roster_paths_null(
    agent_policy_defaults,
):
    agent = "jarvis"
    policy = agent_policy_defaults["openbao_agent_read_policies"][agent]
    values = dict(agent_policy_defaults)
    values["openbao_hermes_agent_roster"] = dict(values["openbao_hermes_agent_roster"])
    values["openbao_hermes_agent_roster"][agent] = dict(
        values["openbao_hermes_agent_roster"][agent],
        zone_read_paths=None,
    )

    rendered = _render(
        TEMPLATES / "agent-read-policy.hcl.j2",
        dict(values, _agent_read_policy=policy),
    )

    assert not [path for path, _body in _stanzas(rendered) if path.startswith("int/")]
