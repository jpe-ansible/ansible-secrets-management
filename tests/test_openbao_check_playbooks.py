"""Run the OpenBao verification playbooks against local fixtures."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
VERIFY = ROOT / "tests/template_render/verify"


@pytest.mark.parametrize(
    "playbook",
    [
        "openbao_authelia_elevation.yml",
        "openbao_bao_elevate_client_policy.yml",
        "openbao_ci_resolver_unscheduled.yml",
        "openbao_github_policies.yml",
        "openbao_herdr_hail_policy.yml",
        "openbao_hermes_policy.yml",
        "openbao_listener_xff.yml",
        "openbao_roster_agent_policies.yml",
        "openbao_roster_rotation.yml",
        "openbao_router_key_consumer_policies.yml",
        "openbao_router_snapshot_policy.yml",
        "openbao_rsyslog_imfile_dedup.yml",
    ],
)
def test_openbao_check_playbook(playbook, tmp_path):
    result = subprocess.run(
        [
            "ansible-playbook",
            "-i",
            "localhost,",
            "-c",
            "local",
            "-e",
            f"render_tmp={tmp_path}",
            str(VERIFY / playbook),
        ],
        cwd=ROOT,
        env={**os.environ, "ANSIBLE_ROLES_PATH": str(ROOT / "roles")},
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    # A play that matches no host also ends with 0; the recap then names none.
    assert "localhost" in result.stdout.partition("PLAY RECAP")[2], result.stdout
