"""Rendered reconcile KV grants match their named consumers."""

from openbao_reconcile_bounds_helpers import (
    _allowed_parameters, _attached_stanzas, _capabilities, _effective_policy_union, _render,
    _stanzas, rendered_defaults, FLOW_LOCK, RECONCILE
)

def test_reconcile_does_not_grant_per_app_mount_configuration(rendered_defaults):
    values, _approles, _policies = rendered_defaults
    per_app_mounts = [
        {"mount": "github-public"},
        {"mount": "github-private"},
    ]
    context = dict(values, openbao_github_app_mounts=per_app_mounts)
    reconcile = _render(RECONCILE, context)
    paths = {path for path, _body in _stanzas(reconcile)}

    assert f"{values['openbao_github_mount']}/permissionset/*" in paths
    assert "github-agents/permissionset/agents-write" in paths
    for mount in per_app_mounts:
        assert f"{mount['mount']}/permissionset/*" in paths
    assert not any(path.startswith("sys/mounts/github-") for path in paths)

def test_reconcile_kv_grants_match_named_consumers_and_keep_flow_lock_separate(
    rendered_defaults,
):
    values, _approles, _policies = rendered_defaults
    context = dict(
        values,
        openbao_kv_mount="secret",
        openbao_config_mount="config",
        openbao_promoted_app_secrets={"promoted": {"TOKEN": "TOKEN"}},
        openbao_promoted_external_secrets={"external": {"TOKEN": "TOKEN"}},
        openbao_promoted_config_values={"review": {"base_url": "LLM_ROUTER_BASE_URL"}},
        openbao_seeded_generated_app_secrets={
            "generated": ["generated_key"],
            "clickhouse": ["APP_PASSWORD"],
        },
        openbao_generated_app_secret_paths={"clickhouse": "ai/clickhouse"},
        openbao_roster_agent_generated_app_secrets={"agent-one": ["agent_key"]},
        openbao_caller_gateway_generated_app_secrets={"caller-gw": ["caller_key"]},
        openbao_rotation_exempt=["secret:apps/n8n"],
        openbao_kv_tuned_mounts=[{"path": "config", "max_versions": 30}],
    )
    reconcile = _render(RECONCILE, context)
    reconcile_stanzas = dict(_stanzas(reconcile))
    expected_data = {
        "secret/data/apps/promoted": ["create", "read", "update"],
        "secrets-external/data/external": ["create", "read", "update"],
        "config/data/review": ["create", "read", "update"],
        f"{values['openbao_arrangement_kv_mount']}/data/"
        f"{values['openbao_arrangement_kv_path']}": ["read"],
        "secret/data/apps/generated": ["create", "read", "update"],
        "secret/data/ai/clickhouse": ["create", "read", "update"],
        "secret/data/apps/agent-one": ["create", "read", "update"],
        "secret/data/apps/caller-gw": ["create", "read", "update"],
        "secret/data/apps/semaphore": ["read"],
        "secret/data/apps/grafana": ["read"],
        "secret/data/platform/splunk/main": ["read"],
        "config/data/platform/ansible/env": ["read"],
        "secret/data/platform/ansible/env": ["read"],
        "secret/data/platform/terrakube/main": ["read"],
    }
    actual_data_paths = {
        path for path in reconcile_stanzas
        if "/data/" in path and path.startswith(("secret/", "secrets-external/", "config/"))
    }
    assert actual_data_paths == set(expected_data)
    for path, capabilities in expected_data.items():
        assert _capabilities(reconcile_stanzas[path]) == capabilities, path

    expected_metadata = {
        "secret/metadata/apps/n8n",
        "secret/metadata/apps/agent-one",
        "secret/metadata/apps/caller-gw",
    }
    actual_metadata_paths = {
        path for path in reconcile_stanzas
        if "/metadata/" in path and path.startswith(("secret/", "secrets-external/", "config/"))
    }
    assert actual_metadata_paths == expected_metadata | {
        "secrets-external/metadata/github-org/disclosure-denylist"
    }
    for path in expected_metadata:
        body = reconcile_stanzas[path]
        assert _capabilities(body) == ["read", "patch"], path
        assert _allowed_parameters(body) == {"custom_metadata": []}, path

    retention = reconcile_stanzas["config/config"]
    assert _capabilities(retention) == ["read", "update"]
    assert _allowed_parameters(retention) == {"max_versions": [30]}
    assert {
        path for path in reconcile_stanzas
        if path.endswith("/config") and path.startswith(("secret/", "secrets-external/", "config/"))
    } == {"config/config"}

    kv_paths = [
        path for path in reconcile_stanzas
        if path.startswith(("secret/data/", "secret/metadata/", "secrets-external/data/", "config/data/"))
    ]
    assert all("*" not in path and "+" not in path for path in kv_paths)
    assert not {
        "secret/data/apps/unlisted",
        "secret/data/ai/unlisted",
        "secret/data/ai/mcp/splunk",
        "secret/data/ai/mcp/cribl",
        "secret/metadata/apps/unlisted",
        "secret/metadata/ai/mcp/splunk",
        "secret/metadata/ai/mcp/cribl",
        "config/data/unlisted",
    } & reconcile_stanzas.keys()
    assert "secret/data/infra/rustfs" not in reconcile_stanzas

    flow_lock_stanzas = dict(_stanzas(_render(FLOW_LOCK, context)))
    flow_lock_grants = {
        path: _capabilities(body) for path, body in flow_lock_stanzas.items()
    }
    assert flow_lock_grants == {
        "secret/data/locks/global": ["create", "update", "read"],
        "secret/metadata/locks/global": ["delete"],
        "secret/data/infra/*": ["read"],
        "secret/metadata/infra/*": ["read", "list"],
        "config/data/iac/deployment": ["create", "update", "read"],
        "config/metadata/iac/deployment": ["read"],
    }

    # The default generated-seed map includes semaphore; adding the dispatch
    # helper's read path must retain those named seed capabilities.
    default_context = dict(values)
    default_context["openbao_seeded_generated_app_secrets"] = default_context[
        "openbao_generated_app_secrets"
    ]
    default_reconcile_stanzas = dict(_stanzas(_render(RECONCILE, default_context)))
    assert _capabilities(default_reconcile_stanzas["secret/data/apps/semaphore"]) == [
        "create", "read", "update"
    ]
    assert _capabilities(
        default_reconcile_stanzas["secret/data/platform/splunk/main"]
    ) == ["read"]

def test_reconcile_splunk_read_uses_the_declared_mount_and_setdefault(
    rendered_defaults,
):
    values, _approles, _policies = rendered_defaults
    mount = "fixture-kv"
    context = dict(
        values,
        openbao_kv_mount=mount,
        openbao_config_mount=mount,
        openbao_promoted_config_values={
            "platform/splunk/main": {"endpoint": "SPLUNK_ENDPOINT"}
        },
    )
    stanzas = dict(_stanzas(_render(RECONCILE, context)))
    splunk_path = f"{mount}/data/platform/splunk/main"

    assert _capabilities(stanzas[splunk_path]) == ["create", "read", "update"]
    assert "secret/data/platform/splunk/main" not in stanzas

def test_workstation_reconcile_identity_reads_its_declared_leaves(rendered_defaults):
    values, approles, policies = rendered_defaults
    attached_stanzas = _attached_stanzas(
        values, approles, policies, values["openbao_reconcile_approle_name"]
    )
    env_path = values["openbao_platform_env_path"]

    for path in (
        f"{values['openbao_config_mount']}/data/{env_path}",
        f"{values['openbao_kv_mount']}/data/{env_path}",
        f"{values['openbao_kv_mount']}/data/platform/terrakube/main",
    ):
        assert _effective_policy_union(attached_stanzas, path) == {"read"}, path

def test_reconcile_grants_agent_tier_generated_leaves_only_on_their_mount(rendered_defaults):
    values, _approles, _policies = rendered_defaults
    stanzas = dict(_stanzas(_render(RECONCILE, values)))
    mount = values["openbao_agent_tier_mount"]

    for reader in values["openbao_app_agent_tier_readers"]:
        for leaf in [reader["tier"], *([reader["login_path"]] if "login_path" in reader else [])]:
            assert _capabilities(stanzas[f"{mount}/data/{leaf}"]) == ["create", "read", "update"]
    # The seeded agent-tier entries are keyed agent-tier-<tier> and agent-tier-login-<tier>;
    # none of them is a leaf on the KV mount.
    assert [path for path in stanzas if "agent-tier-" in path] == []

def test_reconcile_generates_the_task_event_password_at_its_leaf(rendered_defaults):
    values, _approles, _policies = rendered_defaults
    app = "vikunja-task-events"
    assert values["openbao_generated_app_secrets"][app] == ["VIKUNJA_TASK_EVENTS_RW_PASSWORD"]
    stanzas = dict(_stanzas(_render(RECONCILE, values)))
    assert _capabilities(stanzas["int/data/vikunja/task-events/rw"]) == ["create", "read", "update"]
    assert f"secret/data/apps/{app}" not in stanzas


def test_reconcile_grants_the_exact_youtrack_clerk_writer_leaf(rendered_defaults):
    values, _approles, _policies = rendered_defaults
    assert values["openbao_reconcile_write_leaves"] == [
        "int:youtrack/youtrack-clerk/rw",
        "int:youtrack/youtrack-eval/rw",
        "int:youtrack/admin-api/rw",
    ]

    stanzas = dict(_stanzas(_render(RECONCILE, values)))
    expected = {
        "int/data/youtrack/youtrack-clerk/rw": ["create", "read", "update"],
        "int/metadata/youtrack/youtrack-clerk/rw": ["read"],
        "int/data/youtrack/youtrack-eval/rw": ["create", "read", "update"],
        "int/metadata/youtrack/youtrack-eval/rw": ["read"],
        "int/data/youtrack/admin-api/rw": ["create", "read", "update"],
        "int/metadata/youtrack/admin-api/rw": ["read"],
    }
    for path, capabilities in expected.items():
        assert _capabilities(stanzas[path]) == capabilities
        assert "*" not in path and "+" not in path
    assert _capabilities(stanzas["int/data/llm-router/youtrack-clerk-eval-medium/rw"]) == _capabilities(
        stanzas["int/data/llm-router/youtrack-clerk/rw"]
    )
    # every youtrack path the reconcile policy grants
    expected_paths = {
        "agent-tier/data/youtrack-write",
        "agent-tier/metadata/youtrack-write",
        "auth/approle/role/app-agent-youtrack-write",
        "auth/approle/role/app-agent-youtrack-write/policies",
        "auth/approle/role/app-agent-youtrack-write/role-id",
        "auth/approle/role/app-agent-youtrack-clerk-write",
        "auth/approle/role/app-agent-youtrack-clerk-write/policies",
        "auth/approle/role/app-agent-youtrack-clerk-write/role-id",
        "auth/approle/role/app-agent-youtrack-eval-write",
        "auth/approle/role/app-agent-youtrack-eval-write/policies",
        "auth/approle/role/app-agent-youtrack-eval-write/role-id",
        "int/data/llm-router/youtrack/ro",
        "int/data/llm-router/youtrack-clerk/rw",
        "int/data/llm-router/youtrack-clerk-eval-medium/rw",
        "int/data/youtrack/youtrack-clerk/rw",
        "int/metadata/youtrack/youtrack-clerk/rw",
        "int/data/youtrack/youtrack-eval/rw",
        "int/metadata/youtrack/youtrack-eval/rw",
        "int/data/youtrack/admin-api/rw",
        "int/metadata/youtrack/admin-api/rw",
        "secret/data/apps/youtrack",
        "sys/policies/acl/app-agent-youtrack-write",
        "sys/policies/acl/app-agent-youtrack-clerk-write",
        "sys/policies/acl/app-agent-youtrack-eval-write",
    }
    assert {
        path for path in stanzas
        if "youtrack" in path
    } == expected_paths
