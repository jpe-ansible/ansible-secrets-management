"""The Hermes YouTrack clerk seeds and reads one exact int-zone KV leaf."""

import re
import subprocess
from pathlib import Path

import jinja2
import yaml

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


def _secret_path(path, form):
    if form not in {"data", "metadata"}:
        raise AssertionError(f"unexpected KV-v2 form: {form}")
    logical_path = "/".join(
        (path["service"], path["instance"], path["access"])
    )
    return f"{path['zone']}/{form}/{logical_path}"


def test_youtrack_clerk_api_token_leaf_grants_are_exact():
    names_file = ROOT / "roles/openbao/defaults/main/05c-ai-agent-names.yml"
    credential = yaml.safe_load(names_file.read_text(encoding="utf-8"))[
        "openbao_hermes_youtrack_clerk_credential"
    ]
    assert credential == {
        "kind": "API_TOKEN",
        "path": {
            "zone": "int",
            "service": "youtrack",
            "instance": "youtrack-clerk",
            "access": "rw",
        },
    }

    path = credential["path"]
    data_path = _secret_path(path, "data")
    metadata_path = _secret_path(path, "metadata")
    assert data_path == "int/data/youtrack/youtrack-clerk/rw"
    assert not any("*" in value or "+" in value for value in path.values())

    environment = jinja2.Environment()
    environment.filters["dryvist.homelab.secret_path"] = _secret_path

    hermes_policy = (ROOT / "roles/openbao/templates/hermes-policy.hcl.j2").read_text(
        encoding="utf-8"
    )
    hermes_grant_template = hermes_policy.split(
        "# Exact internal YouTrack API-token data leaf for the clerk profile.", 1
    )[1].split("# Exact external Slack bot-token leaves", 1)[0]
    hermes_grant = environment.from_string(hermes_grant_template).render(
        openbao_hermes_youtrack_clerk_credential=credential
    )
    hermes_stanzas = dict(_stanzas(hermes_grant))
    assert set(hermes_stanzas) == {data_path}
    assert _capabilities(hermes_stanzas[data_path]) == ["read"]

    writer_policy = (
        ROOT / "roles/openbao/templates/ansible-converge-policy.hcl.j2"
    ).read_text(encoding="utf-8")
    writer_grant = writer_policy.split(
        "# YouTrack apps converge publishes the API token for the clerk profile.", 1
    )[1].split("# Exact-path exception (Homebox API key)", 1)[0]
    rendered_writer_grant = environment.from_string(writer_grant).render(
        openbao_hermes_youtrack_clerk_credential=credential
    )
    writer_stanzas = dict(_stanzas(rendered_writer_grant))
    assert set(writer_stanzas) == {data_path, metadata_path}
    assert _capabilities(writer_stanzas[data_path]) == ["create", "update", "read"]
    assert _capabilities(writer_stanzas[metadata_path]) == ["read"]
