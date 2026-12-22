"""Claude session identities: one pinned repository, single-use logins, no other grant."""

from openbao_reconcile_bounds_helpers import _render_value, rendered_defaults

OWNER_ID_KEY = "OPENBAO_GITHUB_AGENTS_JACOBPEVANS_INSTALLATION_ID"
SETS = "{{ openbao_github_agents_claude_session_permission_sets }}"


def _values(rendered_defaults, **platform_env):
    values, _approles, _policies = rendered_defaults
    return {**values, "openbao_platform_env": platform_env}


def test_token_set_names_exactly_one_public_repository(rendered_defaults):
    values = _values(rendered_defaults, **{OWNER_ID_KEY: "4242"})
    assert _render_value(values, SETS) == [{
        "name": "claude-session",
        "tier": "claude-session",
        "installation_id": "4242",
        "permissions": {"contents": "write", "metadata": "read", "pull_requests": "write"},
        "repositories": ["python-template"],
        "repositories_within": "public-write-jacobpevans",
    }]


def test_token_set_is_absent_without_one_repository_and_an_installation(rendered_defaults):
    assert _render_value(_values(rendered_defaults), SETS) == []
    for repositories in ([], ["one", "two"]):
        values = _values(rendered_defaults, **{OWNER_ID_KEY: "4242"})
        values["openbao_github_agents_claude_session_repositories"] = repositories
        assert _render_value(values, SETS) == []


def test_approles_are_single_use_and_carry_only_their_arrangement_policy(rendered_defaults):
    values = _values(rendered_defaults)
    sandbox_cidrs = _render_value(values, "{{ openbao_sandbox_agent_cidrs }}")
    assert sandbox_cidrs
    roles = {r["name"]: r for r in _render_value(values, "{{ openbao_claude_session_approles }}")}
    assert {name: (r["token_ttl"], r["token_max_ttl"]) for name, r in roles.items()} == {
        "claude-session-login": ("5m", "5m"),
        "claude-session-github": ("15m", "12h"),
        "claude-session-slice-a": ("15m", "12h"),
        "claude-session-slice-b": ("15m", "12h"),
    }
    for name, role in roles.items():
        assert role["policy"] == f"arrangement-{name}"
        assert role["secret_id_bound_cidrs"] == sandbox_cidrs
        assert (role["secret_id_ttl"], role["secret_id_num_uses"]) == ("15m", 1)
        assert role["manage_secret_id"] is False
