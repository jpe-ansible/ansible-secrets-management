"""The shared read-policy template renders the checked-in policy goldens."""

import pytest
import yaml
from ansible.errors import AnsibleError

from openbao_reconcile_bounds_helpers import DEFAULTS, ROOT, TEMPLATES, _render
from _agent_app_logins import agent_tier_values


GOLDEN = ROOT / "tests" / "fixtures" / "agent-read-policies"
AGENTS = ("pepper", "donna")
PEPPER_ENV_INPUTS = (
    "OPENBAO_GITHUB_PEPPER_APP_ID",
    "OPENBAO_GITHUB_PEPPER_APP_PRIVATE_KEY",
    "OPENBAO_GITHUB_PEPPER_REPOSITORY",
    "OPENBAO_GITHUB_PEPPER_REPOSITORIES",
    "OPENBAO_GITHUB_OPENHANDS_APP_ID",
    "OPENBAO_GITHUB_OPENHANDS_APP_PRIVATE_KEY",
    "OPENBAO_GITHUB_OPENHANDS_WRITE_ORGS",
    "OPENBAO_GITHUB_OPENHANDS_WRITE_WORKFLOWS",
)


@pytest.fixture
def agent_policy_defaults(monkeypatch):
    for name in PEPPER_ENV_INPUTS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENBAO_TERRAKUBE_NETWORK_WORKSPACE", "fixture-network")
    monkeypatch.setenv("OPENBAO_TERRAKUBE_AWS_WORKSPACE", "fixture-aws")

    values = {}
    for path in sorted(DEFAULTS.glob("*.yml")):
        values.update(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    values.update(agent_tier_values())
    values.update(
        ansible_managed="test fixture",
        openbao_platform_env={"OPENBAO_PEPPER_SECRET_ID_CIDR": "pepper-fixture-cidr"},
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
