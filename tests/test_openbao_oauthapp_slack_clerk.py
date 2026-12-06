"""The Slack Clerk gets one short-lived reader for its OAuthapp credential."""

from pathlib import Path
import json
import subprocess

import pytest
import yaml

from test_openbao_select import condition, render


ROOT = Path(__file__).resolve().parents[1]
DEFAULTS = ROOT / "roles/openbao/defaults/main"
TASKS = ROOT / "roles/openbao/tasks/init/06-oauth-engine.yml"
POLICY_VERIFY = ROOT / "tests/template_render/verify/openbao_oauthapp_slack_clerk_policy.yml"


def _yaml(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_defaults_declare_a_gated_slack_server_and_one_hour_reader():
    oauth = _yaml(DEFAULTS / "04-oauth-engine.yml")
    approles = _yaml(DEFAULTS / "07f-elevated-approles.yml")
    clerk = next(
        item
        for item in approles["openbao_base_approles_elevated"]
        if item.get("name") == "{{ openbao_slack_clerk_approle_name }}"
    )

    assert oauth["openbao_oauthapp_slack_clerk_enabled"] is False
    assert oauth["openbao_oauthapp_slack_clerk_name"] == "slack-clerk"
    assert oauth["openbao_oauthapp_slack_clerk_provider"] == "slack"
    assert oauth["openbao_oauthapp_slack_clerk_client_credentials_path"] == (
        "admin/ext-saas/slack/slack-clerk/management"
    )
    assert oauth["openbao_oauthapp_slack_clerk_client_id_field"] == (
        "SLACK_SLACK_CLERK_MANAGEMENT_CLIENT_ID"
    )
    assert oauth["openbao_oauthapp_slack_clerk_client_secret_field"] == (
        "SLACK_SLACK_CLERK_MANAGEMENT_CLIENT_SECRET"
    )
    assert clerk["policy"] == "{{ openbao_slack_clerk_policy_name }}"
    assert clerk["token_ttl"] == clerk["token_max_ttl"] == (
        "{{ openbao_slack_clerk_token_ttl }}"
    )
    assert oauth["openbao_slack_clerk_token_ttl"] == "1h"
    assert oauth["openbao_slack_clerk_secret_id_ttl"] == "0s"
    assert "slack-clerk: machine_or_workstation" in (
        (DEFAULTS / "08b-cidr-and-unlock.yml").read_text(encoding="utf-8")
    )
    assert "'slack-clerk': 'service-runtime'" in (
        (DEFAULTS / "08d-approle-taxonomy.yml").read_text(encoding="utf-8")
    )


def test_oauthapp_server_reads_credentials_and_writes_only_when_absent():
    tasks = {task["name"]: task for task in _yaml(TASKS)}
    read_credentials = tasks["Read the Slack Clerk OAuthapp client credentials"]
    read_server = tasks["Read the configured Slack Clerk OAuthapp server"]
    write_server = tasks["Configure the Slack Clerk OAuthapp server once"]

    for task in (read_credentials, read_server, write_server):
        assert task["no_log"] is True
        assert "openbao_oauthapp_slack_clerk_enabled | bool" in task["when"]

    assert "bao kv get -format=json" in read_credentials["ansible.builtin.command"]["cmd"]
    assert "bao write {{ openbao_oauthapp_mount }}/servers/" in (
        write_server["ansible.builtin.command"]["cmd"]
    )
    assert "client_secret" in write_server["ansible.builtin.command"]["stdin"]
    assert any(
        "openbao_absent_stderr_marker in" in condition
        for condition in write_server["when"]
    )


def test_slack_clerk_policy_render_is_exact_and_read_only(tmp_path):
    result = subprocess.run(
        [
            "ansible-playbook",
            "-i",
            "localhost,",
            "-c",
            "local",
            "-e",
            f"render_tmp={tmp_path}",
            str(POLICY_VERIFY),
        ],
        cwd=ROOT,
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("enabled,rc,stderr,write,fail", [
    (False, 2, "No value found", False, False),
    (True, 0, "", False, False),
    (True, 2, "No value found", True, False),
    (True, 2, "permission denied", False, True),
    (True, 1, "connection refused", False, True),
])
def test_server_write_and_failure_conditions(enabled, rc, stderr, write, fail):
    tasks = {task["name"]: task for task in _yaml(TASKS)}
    variables = {
        "openbao_bootstrap_token": "fixture",
        "openbao_oauthapp_engine_enabled": True,
        "openbao_oauthapp_slack_clerk_enabled": enabled,
        "openbao_absent_stderr_marker": "No value found",
        "openbao_oauthapp_slack_clerk_server_check": {"rc": rc, "stderr": stderr},
    }
    for name, expected in [
        ("Configure the Slack Clerk OAuthapp server once", write),
        ("Fail when the Slack Clerk OAuthapp server read is denied", fail),
    ]:
        assert all(condition(expr, variables) for expr in tasks[name]["when"]) is expected


@pytest.mark.parametrize("value,valid", [("fixture", True), (None, False), ("", False), ("  ", False), (42, False)])
def test_client_credentials_require_nonempty_strings(value, valid):
    task = next(task for task in _yaml(TASKS)
                if task["name"] == "Assert the Slack Clerk OAuthapp client credentials are present")
    variables = {
        "openbao_oauthapp_slack_clerk_client_id_field": "id",
        "openbao_oauthapp_slack_clerk_client_secret_field": "secret",
        "openbao_oauthapp_slack_clerk_credentials": {
            "stdout": json.dumps({"data": {"data": {"id": value, "secret": value}}}),
        },
    }
    assert all(condition(expr, variables) for expr in task["ansible.builtin.assert"]["that"]) is valid


@pytest.mark.parametrize("options", [{}, None])
def test_existing_server_accepts_empty_provider_options(options):
    task = next(task for task in _yaml(TASKS)
                if task["name"] == "Assert the existing Slack Clerk OAuthapp server matches its declaration")
    variables = {
        "openbao_oauthapp_slack_clerk_provider": "slack",
        "openbao_oauthapp_slack_clerk_provider_options": {},
        "openbao_oauthapp_slack_clerk_client_id_field": "id",
        "openbao_oauthapp_slack_clerk_credentials": {
            "stdout": json.dumps({"data": {"data": {"id": "fixture"}}}),
        },
        "openbao_oauthapp_slack_clerk_server_check": {
            "stdout": json.dumps({"data": {
                "provider": "slack", "client_id": "fixture", "provider_options": options,
            }}),
        },
    }
    assert all(condition(expr, variables) for expr in task["ansible.builtin.assert"]["that"])


def test_reader_role_renders_one_hour_ttls_and_registered_policy():
    variables = _yaml(DEFAULTS / "04-oauth-engine.yml")
    roles = _yaml(DEFAULTS / "07f-elevated-approles.yml")["openbao_base_approles_elevated"]
    clerk = next(role for role in roles if role["name"] == "{{ openbao_slack_clerk_approle_name }}")
    rendered = {key: render(value, variables) for key, value in clerk.items()}
    assert rendered["name"] == rendered["policy"] == "slack-clerk"
    assert rendered["token_ttl"] == rendered["token_max_ttl"] == "1h"
    policies = _yaml(DEFAULTS / "07c-base-policies.yml")["openbao_base_policies_static"]
    assert {"name": "{{ openbao_slack_clerk_policy_name }}", "template": "slack-clerk-policy.hcl.j2"} in policies
