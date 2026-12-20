"""The gateway key reader reads agent-evals' key from its declared zone leaf."""

from __future__ import annotations

from pathlib import Path

import jinja2
import yaml

ROOT = Path(__file__).resolve().parents[1]
DEFAULTS = ROOT / "roles" / "openbao" / "defaults" / "main"
TEMPLATES = ROOT / "roles" / "openbao" / "templates"


def test_gateway_key_reader_reads_the_declared_agent_evals_leaf() -> None:
    paths = yaml.safe_load((DEFAULTS / "01d-app-secret-paths.yml").read_text(encoding="utf-8"))
    mount = paths["openbao_generated_app_secret_zone_mounts"]["agent-evals"]
    leaf = paths["openbao_generated_app_secret_paths"]["agent-evals"]

    environment = jinja2.Environment(
        loader=jinja2.FileSystemLoader(TEMPLATES), undefined=jinja2.StrictUndefined
    )
    environment.filters["comment"] = lambda text: f"# {text}"
    rendered = environment.get_template("agentgateway-agent-keys-policy.hcl.j2").render(
        ansible_managed="managed",
        openbao_kv_mount="secret",
        openbao_roster_agent_valid_names=[],
        openbao_agent_caller_ids=[],
    )

    assert f'path "{mount}/data/{leaf}" {{\n  capabilities = ["read"]\n}}' in rendered
    assert f'path "{mount}/metadata/{leaf}" {{\n  capabilities = ["read", "list"]\n}}' in rendered
