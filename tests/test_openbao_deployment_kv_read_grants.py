"""The desired-state document (config/iac/deployment) is read on exact leaves only.

A Terrakube root without config-write that plans from it reads the data leaf.
The ansible converge identities read only the leaf's metadata, which carries the
version. Roots that hold config-write already read the whole config mount, so
they get no extra entry.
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

PATH_BLOCK = re.compile(r'path "([^"]+)"\s*\{\s*capabilities\s*=\s*\[([^]]+)\]\s*\}', re.MULTILINE)
DATA_LEAF = "config/data/iac/deployment"
METADATA_LEAF = "config/metadata/iac/deployment"


def _config_stanzas(rendered_policy: str) -> dict[str, list[str]]:
    return {
        path: _capabilities(body)
        for path, body in _stanzas(rendered_policy)
        if path.startswith("config/")
    }


def test_semaphore_workspace_adds_only_the_inventory_object_read(rendered_defaults):
    values, _, policies = rendered_defaults
    workspace_policies = [
        policy
        for policy in policies
        if policy.get("template") == "terrakube-workspace-policy.hcl.j2"
    ]
    target_name = "terrakube-iac-platform-semaphore"
    rendered = {
        policy["name"]: _render(TEMPLATES / policy["template"], dict(values, item=policy))
        for policy in workspace_policies
    }

    baseline = {}
    for policy in workspace_policies:
        baseline_policy = policy
        if policy["name"] == target_name:
            baseline_policy = dict(
                policy,
                workspace=dict(policy["workspace"], kv_read=["apps/semaphore"]),
            )
        baseline[policy["name"]] = _render(
            TEMPLATES / policy["template"], dict(values, item=baseline_policy)
        )

    changed = {name for name in rendered if rendered[name] != baseline[name]}
    assert changed == {target_name}
    target_stanzas = {
        path: _capabilities(body)
        for path, body in _stanzas(rendered[target_name])
    }
    baseline_stanzas = {
        path: _capabilities(body)
        for path, body in _stanzas(baseline[target_name])
    }
    assert target_stanzas == baseline_stanzas | {
        "secret/data/platform/object-storage": ["read"],
    }


def test_the_root_without_config_write_reads_exactly_the_data_leaf(rendered_defaults):
    values, _, policies = rendered_defaults
    policy = next(p for p in policies if p["name"] == "terrakube-tf-homelab-apps-biz-docker")
    rendered = _render(TEMPLATES / policy["template"], dict(values, item=policy))
    assert _config_stanzas(rendered) == {DATA_LEAF: ["read"]}


def test_only_that_workspace_policy_names_the_leaf(rendered_defaults):
    values, _, policies = rendered_defaults
    naming_it = {
        policy["name"]
        for policy in policies
        if policy["name"].startswith("terrakube-")
        and policy.get("template") == "terrakube-workspace-policy.hcl.j2"
        and DATA_LEAF in _config_stanzas(
            _render(TEMPLATES / policy["template"], dict(values, item=policy))
        )
    }
    assert naming_it == {"terrakube-tf-homelab-apps-biz-docker"}


def test_converge_policies_read_exactly_the_rendered_metadata_leaf(rendered_defaults):
    values, _, _ = rendered_defaults
    for template in ("ansible-converge-policy.hcl.j2", "openbao-node-converge-policy.hcl.j2"):
        text = (Path(TEMPLATES) / template).read_text(encoding="utf-8")
        grants = [
            (_render_value(values, path), tuple(re.findall(r'"([^"]+)"', capabilities)))
            for path, capabilities in PATH_BLOCK.findall(text)
            if "openbao_deployment_kv_path" in path
        ]
        assert grants == [(METADATA_LEAF, ("read",))], template
