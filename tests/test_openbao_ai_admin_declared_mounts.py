"""The ai-admin policy covers declared GitHub mounts before configuration."""

import pytest

from openbao_reconcile_bounds_helpers import (
    ROOT,
    TEMPLATES,
    _capabilities,
    _named_task,
    _render,
    _render_value,
    _stanzas,
    rendered_defaults,  # noqa: F401 - pytest fixture
)

PREFLIGHT = ROOT / "roles/openbao/tasks/init/01-preflight-and-cluster-probe.yml"


GITHUB_APP_ENVIRONMENT = (
    "OPENBAO_GITHUB_APP_ID",
    "OPENBAO_GITHUB_APP_PRIVATE_KEY",
    "OPENBAO_GITHUB_EVERYDAY_APP_ID",
    "OPENBAO_GITHUB_EVERYDAY_APP_PRIVATE_KEY",
    "OPENBAO_GITHUB_AGENTS_APP_ID",
    "OPENBAO_GITHUB_AGENTS_APP_PRIVATE_KEY",
    "OPENBAO_GITHUB_HERMES_APP_ID",
    "OPENBAO_GITHUB_HERMES_APP_PRIVATE_KEY",
    "OPENBAO_GITHUB_WORK_APP_ID",
    "OPENBAO_GITHUB_WORK_PRIVATE_KEY",
    "OPENBAO_GITHUB_PERSONAL_APP_ID",
    "OPENBAO_GITHUB_PERSONAL_APP_PRIVATE_KEY",
    "OPENBAO_GITHUB_OPENHANDS_APP_ID",
    "OPENBAO_GITHUB_OPENHANDS_APP_PRIVATE_KEY",
    "OPENBAO_GITHUB_CLAUDE_APP_ID",
    "OPENBAO_GITHUB_CLAUDE_APP_PRIVATE_KEY",
    "OPENBAO_GITHUB_PEPPER_APP_ID",
    "OPENBAO_GITHUB_PEPPER_APP_PRIVATE_KEY",
    "OPENBAO_GITHUB_ENTERPRISE_READ_APP_ID",
    "OPENBAO_GITHUB_ENTERPRISE_READ_PRIVATE_KEY",
    "OPENBAO_GITHUB_ENTERPRISE_APP_ID",
    "OPENBAO_GITHUB_ENTERPRISE_PRIVATE_KEY",
    "OPENBAO_GITHUB_RUNNER_APP_ID",
    "OPENBAO_GITHUB_RUNNER_APP_PRIVATE_KEY",
)

DECLARED_MOUNT_VARIABLES = (
    "openbao_github_mount",
    "openbao_github_everyday_mount",
    "openbao_github_agents_mount",
    "openbao_github_hermes_mount",
    "openbao_github_work_mount",
    "openbao_github_personal_mount",
    "openbao_github_openhands_mount",
    "openbao_github_claude_mount",
    "openbao_github_pepper_mount",
    "openbao_github_enterprise_read_mount",
    "openbao_github_enterprise_mount",
    "openbao_github_runner_mount",
)


@pytest.fixture
def unconfigured_github_defaults(request, monkeypatch):
    for name in GITHUB_APP_ENVIRONMENT:
        monkeypatch.delenv(name, raising=False)
    values, _approles, _policies = request.getfixturevalue("rendered_defaults")
    return dict(values, openbao_platform_env={})


def test_ai_admin_covers_every_declared_mount_without_app_credentials(
    unconfigured_github_defaults,
):
    values = unconfigured_github_defaults
    app_mounts = _render_value(values, "{{ openbao_github_app_mounts }}")
    declared_mounts = _render_value(
        values, "{{ openbao_github_app_mount_names_declared }}"
    )
    expected_mounts = sorted(
        {values[name] for name in DECLARED_MOUNT_VARIABLES}
    )

    assert all(not mount["app_id"] for mount in app_mounts)
    assert values["openbao_github_openhands_mount"] not in {
        mount["mount"] for mount in app_mounts
    }
    assert sorted(set(declared_mounts)) == expected_mounts
    assert values["openbao_github_openhands_mount"] in declared_mounts

    policy = _render(TEMPLATES / "ai-admin-policy.hcl.j2", values)
    stanzas = list(_stanzas(policy))
    for mount in expected_mounts:
        matching = [body for path, body in stanzas if path == f"{mount}/*"]
        assert len(matching) == 1, mount
        assert _capabilities(matching[0]) == [
            "create", "read", "update", "delete", "list",
        ]


def test_non_github_mount_names_never_reach_the_admin_policy(
    unconfigured_github_defaults,
):
    values = dict(
        unconfigured_github_defaults,
        openbao_github_hermes_mount="sys",
        openbao_github_pepper_mount="",
    )
    declared = _render_value(values, "{{ openbao_github_app_mount_names_declared }}")
    rejected = _render_value(values, "{{ openbao_github_app_mount_names_rejected }}")

    assert "sys" not in declared
    assert "" not in declared
    assert sorted(rejected) == ["", "sys"]
    assert all(name.startswith("github") for name in declared)

    policy = _render(TEMPLATES / "ai-admin-policy.hcl.j2", values)
    paths = [path for path, _body in _stanzas(policy)]
    assert "sys/*" not in paths
    assert "/*" not in paths

    guard = _named_task(PREFLIGHT, "Refuse GitHub mount names outside the GitHub mount shape")
    assert guard["ansible.builtin.assert"]["that"] == [
        "openbao_github_app_mount_names_rejected | length == 0"
    ]
    assert "always" in guard["tags"]
