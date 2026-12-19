"""The desired-state document (config/iac/deployment) is read on exact leaves only.

The OpenTofu roots that plan from it read the data leaf. The ansible converge
identities read only the leaf's metadata, which carries the version.
"""

from pathlib import Path
import re

from openbao_reconcile_bounds_helpers import (
    TEMPLATES,
    _capabilities,
    _render,
    _render_value,
    _stanzas,
    rendered_defaults,
)

DEPLOYMENT_ROOTS = ("tofu-proxmox", "tf-smarthome")
PATH_BLOCK = re.compile(r'path "([^"]+)"\s*\{\s*capabilities\s*=\s*\[([^]]+)\]\s*\}', re.MULTILINE)


def _config_stanzas(rendered_policy: str) -> dict[str, list[str]]:
    return {
        path: _capabilities(body)
        for path, body in _stanzas(rendered_policy)
        if path.startswith("config/")
    }


def test_planning_roots_read_the_deployment_data_leaf_and_nothing_else_in_config(rendered_defaults):
    values, _, policies = rendered_defaults
    network = _render_value(values, values["openbao_terrakube_network_workspace"])
    for name in (*DEPLOYMENT_ROOTS, network):
        policy = next(p for p in policies if p["name"] == "terrakube-" + name)
        rendered = _render(TEMPLATES / policy["template"], dict(values, item=policy))
        assert _config_stanzas(rendered) == {"config/data/iac/deployment": ["read"]}, name


def test_no_other_workspace_reads_the_deployment_document(rendered_defaults):
    values, _, policies = rendered_defaults
    allowed = {"terrakube-" + name for name in DEPLOYMENT_ROOTS}
    allowed.add("terrakube-" + _render_value(values, values["openbao_terrakube_network_workspace"]))
    for policy in policies:
        if not policy["name"].startswith("terrakube-") or "workspace" not in policy:
            continue
        rendered = _render(TEMPLATES / policy["template"], dict(values, item=policy))
        reads = "config/data/iac/deployment" in _config_stanzas(rendered)
        assert reads == (policy["name"] in allowed), policy["name"]


def test_converge_identities_read_exactly_the_deployment_metadata_leaf():
    for template in ("ansible-converge-policy.hcl.j2", "openbao-node-converge-policy.hcl.j2"):
        text = (Path(TEMPLATES) / template).read_text(encoding="utf-8")
        grants = [
            (path, tuple(re.findall(r'"([^"]+)"', capabilities)))
            for path, capabilities in PATH_BLOCK.findall(text)
            if "openbao_deployment_kv_path" in path
        ]
        assert grants == [
            ("{{ openbao_config_mount }}/metadata/{{ openbao_deployment_kv_path }}", ("read",))
        ], template
