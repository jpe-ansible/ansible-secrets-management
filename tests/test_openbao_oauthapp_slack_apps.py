"""Every Slack app's tokens come from OAuthapp with the one-hour refresh standard."""

from pathlib import Path
import re

import yaml

from _agent_app_logins import agent_tier_values
from openbao_reconcile_bounds_helpers import (
    DEFAULTS as POLICY_DEFAULTS,
    TEMPLATES as POLICY_TEMPLATES,
    _render,
)


ROOT = Path(__file__).resolve().parents[1]
DEFAULTS = ROOT / "roles/openbao/defaults/main/04-oauth-engine.yml"
TASKS = ROOT / "roles/openbao/tasks/init/06-oauth-engine.yml"
TEMPLATES = ROOT / "roles/openbao/templates"

# Policy sources that still grant a stored Slack runtime token in KV. Each
# entry leaves this set when its consumers read OAuthapp and its KV leaf is
# deleted. Nothing may be added.
TRANSITIONAL_KV_TOKEN_GRANTS = {
    "05k-agent-read-policies.yml",
    "apps-policy.hcl.j2",
    "herdr-hail-policy.hcl.j2",
    "slack-approvals-policy.hcl.j2",
    "slack-ops-policy.hcl.j2",
}
KV_TOKEN_GRANT = re.compile(
    r'path\s*:?\s*"secrets-external/(?:data|metadata)/'
    r'(?:slack/[a-z0-9-]+/(?:rw|ro)|platform/(?:slack-ops|slack-approvals|herdr-hail))"'
)
CONSUMERS = {
    "slack-ops-policy.hcl.j2": "homelab-ops",
    "slack-approvals-policy.hcl.j2": "openbao-approvals",
    "ai-donna-policy.hcl.j2": "donna",
    "pepper-policy.hcl.j2": "pepper",
    "agent-read-policy.hcl.j2": "jarvis",
    "herdr-hail-policy.hcl.j2": "herdr-hail",
    "agent-workstation-policy.hcl.j2": "claude-reader",
}


def _defaults():
    return yaml.safe_load(DEFAULTS.read_text(encoding="utf-8"))


def _policy_defaults():
    values = {}
    for path in sorted(POLICY_DEFAULTS.glob("*.yml")):
        values.update(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    values.update(agent_tier_values())
    values.update(
        ansible_managed="test fixture",
        openbao_platform_env={"OPENBAO_PEPPER_SECRET_ID_CIDR": "pepper-fixture-cidr"},
        llm_router_key_catalog_facts={"openbao_router_key_catalog": {}},
    )
    return values


def test_one_hour_refresh_is_the_standard():
    assert _defaults()["openbao_oauthapp_slack_max_expiry_seconds"] == 3600


def test_servers_use_slack_v2_oauth_endpoints():
    oauth = _defaults()
    assert oauth["openbao_oauthapp_slack_provider"] == "custom"
    assert oauth["openbao_oauthapp_slack_provider_options"] == {
        "auth_code_url": "https://slack.com/oauth/v2/authorize",
        "token_url": "https://slack.com/api/oauth.v2.access",
    }
    assert oauth["openbao_oauthapp_slack_client_credentials_mount"] == "secrets-external"
    assert oauth["openbao_oauthapp_slack_client_credentials_prefix"] == "slack/"


def test_every_declared_app_names_valid_token_kinds_once():
    oauth = _defaults()
    kinds = set(oauth["openbao_oauthapp_slack_token_kinds"])
    names = [app["name"] for app in oauth["openbao_oauthapp_slack_apps"]]
    assert len(names) == len(set(names))
    for app in oauth["openbao_oauthapp_slack_apps"]:
        assert re.fullmatch(r"[a-z0-9-]+", app["name"])
        assert app["tokens"], app["name"]
        assert set(app["tokens"]) <= kinds, app["name"]
        assert len(app["tokens"]) == len(set(app["tokens"])), app["name"]


def test_converge_checks_each_credential_against_the_standard():
    tasks = yaml.safe_load(TASKS.read_text(encoding="utf-8"))
    by_name = {task["name"]: task for task in tasks}
    assertion = by_name["Assert each seeded Slack credential refreshes on the standard expiry"]
    assert "openbao_oauthapp_slack_max_expiry_seconds" in assertion["ansible.builtin.assert"]["that"][0]
    configure = by_name["Configure each absent Slack app OAuthapp server once"]
    assert configure["no_log"] is True
    assert "openbao_oauthapp_slack_provider_options" in configure["ansible.builtin.command"]["stdin"]


def test_each_consumer_policy_reads_its_app_credentials_from_oauthapp():
    oauth = _defaults()
    declared = {app["name"]: app for app in oauth["openbao_oauthapp_slack_apps"]}
    policy_defaults = _policy_defaults()
    for template, app in CONSUMERS.items():
        assert app in declared
        context = dict(policy_defaults)
        if template == "agent-read-policy.hcl.j2":
            context["item"] = {"name": app}
        rendered = _render(POLICY_TEMPLATES / template, context)
        for kind in declared[app]["tokens"]:
            credential_path = f'{oauth["openbao_oauthapp_mount"]}/creds/slack-{app}-{kind}'
            assert f'path "{credential_path}"' in rendered, template


def test_no_new_policy_grants_a_stored_slack_token():
    sources = [*TEMPLATES.glob("*.hcl.j2"), *POLICY_DEFAULTS.glob("*.yml")]
    granting = {
        path.name
        for path in sources
        if KV_TOKEN_GRANT.search(path.read_text(encoding="utf-8"))
    }
    assert granting <= TRANSITIONAL_KV_TOKEN_GRANTS, sorted(granting - TRANSITIONAL_KV_TOKEN_GRANTS)
