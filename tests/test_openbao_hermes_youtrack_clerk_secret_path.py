"""The Hermes YouTrack clerk seeds and reads one exact int-zone KV leaf."""

import re
import subprocess
from pathlib import Path

from openbao_reconcile_bounds_helpers import (
    RECONCILE,
    _capabilities,
    _render,
    _stanzas,
    rendered_defaults,
)

ROOT = Path(__file__).resolve().parents[1]
PLAYBOOK = ROOT / "tests/template_render/verify/openbao_hermes_youtrack_clerk_secret_path.yml"
POLICY_PATH = re.compile(r'(?m)^path "([^"]+)"')
LEAF = "llm-router/youtrack-clerk/rw"


def test_hermes_youtrack_clerk_secret_path_and_policies(tmp_path):
    result = subprocess.run(
        [
            "ansible-playbook",
            "-i",
            "localhost,",
            "-c",
            "local",
            "-e",
            f"render_tmp={tmp_path}",
            str(PLAYBOOK),
        ],
        cwd=ROOT,
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0, result.stdout + result.stderr

    apps_policy = (tmp_path / "apps-policy.hcl").read_text(encoding="utf-8")
    apps_paths = set(POLICY_PATH.findall(apps_policy))

    assert {f"int/data/{LEAF}", f"int/metadata/{LEAF}"} <= apps_paths
    assert "secret/data/apps/hermes-youtrack-clerk" not in apps_paths
    assert "secret/metadata/apps/hermes-youtrack-clerk" not in apps_paths


def test_hermes_youtrack_clerk_reconcile_grant_uses_the_int_mount(rendered_defaults):
    values, _approles, _policies = rendered_defaults
    context = dict(
        values,
        openbao_seeded_generated_app_secrets={
            "hermes-youtrack-clerk": [
                "hermes_youtrack_clerk_llm_router_key",
                "hermes_youtrack_clerk_api_server_key",
            ],
        },
        openbao_generated_app_secret_paths={"hermes-youtrack-clerk": LEAF},
        openbao_generated_app_secret_mounts={"hermes-youtrack-clerk": "int"},
    )

    policy = _render(RECONCILE, context)
    stanzas = dict(_stanzas(policy))

    assert _capabilities(stanzas[f"int/data/{LEAF}"]) == ["create", "read", "update"]
    assert "secret/data/apps/hermes-youtrack-clerk" not in stanzas
