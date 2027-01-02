"""Terrakube config reads and writes are limited to exact KV v2 leaves.

A Terrakube root that plans from the deployment leaf reads its data.
The ansible converge identities read only the leaf's metadata, which carries the
version.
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
PROXMOX_DATA_LEAF = "config/data/iac/proxmox"
PROXMOX_METADATA_LEAF = "config/metadata/iac/proxmox"
GUEST_UNIT_GROUPS = {
    "logging": ["observability"],
    "media": ["automation", "media", "productivity", "smarthome", "workstation"],
    "infrastructure": ["cicd", "database", "networking", "proxmox", "security", "storage"],
    "llm": ["agents", "hermes", "llm"],
}


def _config_stanzas(rendered_policy: str) -> dict[str, list[str]]:
    return {
        path: _capabilities(body)
        for path, body in _stanzas(rendered_policy)
        if path.startswith("config/")
    }


OBJECT_STORAGE_LEAF = "secret/data/platform/object-storage"
# Policies outside the Terrakube workspace set that also cover the leaf.
PINNED_NON_WORKSPACE_GRANTS = {
    "ai-admin": [("secret/*", ["create", "read", "update", "delete", "list", "patch"])],
    "ai-global-read": [("secret/data/*", ["read"])],
    "ansible-converge": [(OBJECT_STORAGE_LEAF, ["read"])],
    "openbao-node-converge": [(OBJECT_STORAGE_LEAF, ["read"])],
    "operator-human": [("secret/data/*", ["read"])],
    "read-platform": [("secret/data/platform/*", ["read"])],
    "window-youtrack": [(OBJECT_STORAGE_LEAF, ["read"])],
}
# Every policy whose paths cover the object-store credential, with the exact
# covering stanzas. A new holder or a widened capability must be added here on
# purpose, so an unreviewed grant fails this test.
OBJECT_STORAGE_GRANTS = {
    name: [(OBJECT_STORAGE_LEAF, ["read"])]
    for name in (
        # The network workspace, named by the fixture environment.
        "terrakube-fixture-network",
        "terrakube-tofu-proxmox",
        "terrakube-tf-proxmox-logging",
        "terrakube-tf-proxmox-media",
        "terrakube-tf-proxmox-ai",
        "terrakube-tf-proxmox-infrastructure",
        "terrakube-tf-proxmox-llm",
        "terrakube-tf-proxmox-firewall",
        "terrakube-tf-homelab-apps-biz-docker",
        "terrakube-tf-homelab-apps-biz-nexus",
        "terrakube-tf-smarthome",
        "terrakube-tf-hermes",
        "terrakube-iac-platform-semaphore",
    )
}
OBJECT_STORAGE_GRANTS |= PINNED_NON_WORKSPACE_GRANTS


def _renders(rendered_defaults, template: str | None = None) -> dict[str, str]:
    values, _, policies = rendered_defaults
    return {
        policy["name"]: _render(TEMPLATES / policy["template"], dict(values, item=policy))
        for policy in policies
        if template is None or policy.get("template") == template
    }


def _workspace_renders(rendered_defaults) -> dict[str, str]:
    return _renders(rendered_defaults, "terrakube-workspace-policy.hcl.j2")


def _covers(pattern: str, path: str) -> bool:
    """Whether an OpenBao policy path (with + and a trailing * glob) covers path."""
    regex = "".join(
        "[^/]+" if part == "+" else ".*" if part == "*" else re.escape(part)
        for part in re.split(r"(\+|\*)", pattern)
    )
    return re.fullmatch(regex, path) is not None


def test_only_the_declared_policies_cover_the_object_store_credential(rendered_defaults):
    grants = {
        name: [
            (path, _capabilities(body))
            for path, body in _stanzas(rendered)
            if _covers(path, OBJECT_STORAGE_LEAF)
        ]
        for name, rendered in _renders(rendered_defaults).items()
    }
    assert {name: found for name, found in grants.items() if found} == OBJECT_STORAGE_GRANTS


def test_policy_path_matching_covers_globs():
    assert _covers("secret/data/platform/*", OBJECT_STORAGE_LEAF)
    assert _covers("secret/data/+/object-storage", OBJECT_STORAGE_LEAF)
    assert not _covers("secret/data/apps/*", OBJECT_STORAGE_LEAF)
    assert not _covers("secret/data/platform/object-storage/*", OBJECT_STORAGE_LEAF)


def test_semaphore_workspace_reads_exactly_its_token_catalog_and_the_object_store(rendered_defaults):
    rendered = _workspace_renders(rendered_defaults)["terrakube-iac-platform-semaphore"]
    secret_stanzas = {
        path: _capabilities(body)
        for path, body in _stanzas(rendered)
        if path.startswith("secret/")
    }
    assert secret_stanzas == {
        "secret/data/apps/semaphore": ["read"],
        "secret/data/apps/semaphore-catalog": ["read"],
        OBJECT_STORAGE_LEAF: ["read"],
    }
    work_loop_stanzas = {path: _capabilities(body) for path, body in _stanzas(rendered) if "semaphore/work-loop" in path}
    assert work_loop_stanzas == {
        "config/data/semaphore/work-loop": ["create", "read", "update"],
        "config/metadata/semaphore/work-loop": ["read", "update"],
        "int/data/semaphore/work-loop/ro": ["read"],
    }


def test_the_app_deployment_roots_read_exactly_their_declared_leaves(rendered_defaults):
    renders = _workspace_renders(rendered_defaults)
    provider_reads = {
        "secret/data/infrastructure/proxmox": ["read"],
        OBJECT_STORAGE_LEAF: ["read"],
    }
    for name, expected in {
        "biz-docker": provider_reads | {DATA_LEAF: ["read"]},
        "biz-nexus": provider_reads,
        "biz-nexus-repositories": {"secret/data/apps/nexus": ["read"]},
    }.items():
        grants = {
            path: _capabilities(body)
            for path, body in _stanzas(renders[f"terrakube-tf-homelab-apps-{name}"])
            if not path.startswith("auth/token/")
        }
        assert grants == expected, name


def test_tofu_proxmox_has_exact_deployment_and_inventory_config_grants(rendered_defaults):
    rendered = _workspace_renders(rendered_defaults)["terrakube-tofu-proxmox"]
    config_stanzas = [
        path for path, _ in _stanzas(rendered) if path.startswith("config/")
    ]

    assert _config_stanzas(rendered) == {
        DATA_LEAF: ["read"],
        METADATA_LEAF: ["read"],
        PROXMOX_DATA_LEAF: ["create", "read", "update"],
        PROXMOX_METADATA_LEAF: ["read", "update"],
    } | {f"{PROXMOX_DATA_LEAF}/{group}": ["read"] for group in sum(GUEST_UNIT_GROUPS.values(), [])}
    # The update carries no setting: every parameter is refused on that leaf only.
    refusing = [path for path, body in _stanzas(rendered) if 'denied_parameters = { "*" = [] }' in body]
    assert refusing == [PROXMOX_METADATA_LEAF]
    assert len(config_stanzas) == 4 + 15
    assert all("*" not in path and "+" not in path for path in config_stanzas)


def test_tf_hermes_writes_only_its_own_part_of_the_inventory(rendered_defaults):
    rendered = _workspace_renders(rendered_defaults)["terrakube-tf-hermes"]
    grants = {
        path: _capabilities(body)
        for path, body in _stanzas(rendered)
        if not path.startswith("auth/token/")
    }
    assert grants == {
        "secret/data/infrastructure/proxmox": ["read"],
        OBJECT_STORAGE_LEAF: ["read"],
        DATA_LEAF: ["read"],
        f"{PROXMOX_DATA_LEAF}/hermes": ["create", "read", "update"],
        f"{PROXMOX_METADATA_LEAF}/hermes": ["read", "update"],
    }


def test_a_guest_state_writes_only_the_inventory_parts_of_its_groups(rendered_defaults):
    renders = _workspace_renders(rendered_defaults)
    for name, groups in (GUEST_UNIT_GROUPS | {"ai": [], "firewall": []}).items():
        expected = {DATA_LEAF: ["read"]}
        for group in groups:
            expected[f"{PROXMOX_DATA_LEAF}/{group}"] = ["create", "read", "update"]
            expected[f"{PROXMOX_METADATA_LEAF}/{group}"] = ["read", "update"]
        rendered = renders[f"terrakube-tf-proxmox-{name}"]
        assert _config_stanzas(rendered) == expected, name
        refusing = {path for path, body in _stanzas(rendered) if 'denied_parameters = { "*" = [] }' in body}
        assert refusing == {f"{PROXMOX_METADATA_LEAF}/{group}" for group in groups}, name


def test_only_the_declared_workspace_policies_name_the_deployment_leaf(rendered_defaults):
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
    assert naming_it == {
        # The network workspace, named by the fixture environment.
        "terrakube-fixture-network",
        "terrakube-tf-hermes",
        "terrakube-tf-homelab-apps-biz-docker",
        "terrakube-tf-proxmox-ai",
        "terrakube-tf-proxmox-firewall",
        "terrakube-tf-proxmox-infrastructure",
        "terrakube-tf-proxmox-llm",
        "terrakube-tf-proxmox-logging",
        "terrakube-tf-proxmox-media",
        "terrakube-tofu-proxmox",
    }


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
