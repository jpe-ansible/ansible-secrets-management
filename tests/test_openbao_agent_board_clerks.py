"""Each Hermes agent with a Vikunja login gets its clerk's keys and reads its own gateway key."""

import os
from unittest import mock

import pytest
from test_openbao_hatchet_killtest_policy_reach import REQUIRED_ENV, render, role_defaults

ROWS = [
    {"app": "vikunja", "agent": "hermes", "caller": False, "consumer_class": "hermes"},
    {"app": "vikunja", "agent": "donna", "caller": True, "consumer_class": "hermes"},
    {"app": "vikunja", "agent": "example-guest", "caller": True, "consumer_class": "hermes"},
    {"app": "vikunja", "agent": "duet", "caller": True, "consumer_class": "interactive"},
    {"app": "zammad", "agent": "jarvis", "caller": True, "consumer_class": "hermes"},
    {"app": "vikunja", "agent": "read", "caller": False},
]
REGISTRY = {name: {"trust_tier": "trusted"} for name in ("hermes", "donna", "jarvis", "duet")}


def _render(expression, **overrides):
    ports = {"OPENBAO_MANAGEMENT_CIDRS": "192.0.2.0/24", "OPENBAO_WORKSTATION_CIDRS": "198.51.100.0/24"}
    with mock.patch.dict(os.environ, {**REQUIRED_ENV, **ports}):
        return render(
            {**role_defaults(), "agent_callers_app_logins": ROWS, "agent_callers_registry": REGISTRY,
             "llm_router_key_catalog_facts": {"openbao_router_key_catalog": {"catalog-app": ["catalog_key"]}},
             **overrides},
            expression,
        )


@pytest.mark.parametrize(("variable", "override"), [
    ("openbao_agent_board_clerk_keys", {"agent_callers_app_logins": ROWS + [{**ROWS[2], "agent": "example_guest"}]}),
    ("openbao_agent_board_clerk_approle_policies", {"openbao_hermes_agent_roster": {
        "first": {"approle_name": "ai-donna", "env_prefix": "donna"},
        "second": {"approle_name": "example-guest", "env_prefix": "donna"}}}),
])
def test_two_agents_under_one_name_fail_loudly(variable, override):
    with pytest.raises(Exception, match="one (clerk name|caller)"):
        _render("{{ %s }}" % variable, **override)


def test_every_agent_clerk_gets_two_keys_beside_the_catalog():
    assert _render("{{ openbao_router_key_catalog }}") == {
        "catalog-app": ["catalog_key"],
        **{f"hermes-vikunja-clerk-{name}": [f"hermes_vikunja_clerk_{field}_llm_router_key",
                                            f"hermes_vikunja_clerk_{field}_api_server_key"]
           for name, field in (("hermes", "hermes"), ("donna", "donna"), ("example-guest", "example_guest"))},
    }


@pytest.mark.parametrize(("approle", "policies"), [
    ("ai-donna", "ai-donna,caller-gateway-key-donna"),
    ("hermes", "caller-gateway-key-hermes,hermes"),
    ("media", "media"),
])
def test_only_an_agent_with_a_board_login_reads_its_gateway_key(approle, policies):
    assert _render("{{ openbao_approle_cli_parameters['%s'].token_policies }}" % approle) == policies
