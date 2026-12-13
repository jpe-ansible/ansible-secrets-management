"""The int-cert mount and reader policies stay isolated to exact CA leaves."""

import pytest

from openbao_reconcile_bounds_helpers import (
    TEMPLATES,
    _capabilities,
    _render,
    _render_value,
    _stanzas,
    render_defaults,
)


@pytest.fixture(scope="module")
def rendered_defaults():
    """One render of the role defaults shared by every test in this module."""
    with pytest.MonkeyPatch.context() as monkeypatch:
        yield render_defaults(monkeypatch, {"agents": {}})

def test_int_cert_mount_is_isolated_from_shared_kv_mounts(rendered_defaults):
    values, _approles, _policies = rendered_defaults
    mount = values["openbao_int_cert_mount"]
    isolated_mounts = _render_value(values, values["openbao_kv_isolated_mounts"])
    shared_mounts = _render_value(values, values["openbao_kv_mounts"])

    assert mount in isolated_mounts
    assert mount not in {item["path"] for item in shared_mounts}


def test_empty_readers_add_no_int_cert_reader_policy(rendered_defaults):
    values, _approles, _policies = rendered_defaults
    assert values["openbao_int_cert_readers"] == []

    reader_policies = _render_value(
        values,
        values["openbao_int_cert_reader_policies"],
        openbao_int_cert_readers=[],
    )
    base_policies = _render_value(
        values,
        values["openbao_base_policies"],
        openbao_int_cert_readers=[],
    )
    assert reader_policies == []
    assert all(
        policy["template"] != "int-cert-reader-policy.hcl.j2"
        for policy in base_policies
    )
    policy_template_sources = {
        template.relative_to(TEMPLATES).as_posix(): template.read_text(encoding="utf-8")
        for template in TEMPLATES.rglob("*.j2")
    }
    mount_referencing_templates = {
        name
        for name, source in policy_template_sources.items()
        if "openbao_int_cert_mount" in source or "int-cert/" in source
    }
    assert mount_referencing_templates == {
        "ai-admin-guard-policy.hcl.j2",
        "ai-admin-policy.hcl.j2",
        "int-cert-reader-policy.hcl.j2",
    }

    broad_templates = (
        "global-read-all-policy-block.j2",
        "openbao-reconcile-policy.hcl.j2",
        "secret-age-audit-policy.hcl.j2",
    )
    rendered_policies = [
        _render(TEMPLATES / template, values)
        for template in broad_templates
    ]
    assert all("int-cert/" not in policy for policy in rendered_policies)


def test_reader_policy_grants_exactly_the_declared_data_and_metadata_leaf(rendered_defaults):
    values, _approles, _policies = rendered_defaults
    leaf = values["openbao_int_cert_proxmox_cluster_ca_path"]
    reader = {"name": "proxmox-cluster-ca-read", "path": leaf}
    policies = _render_value(
        values,
        values["openbao_base_policies"],
        openbao_int_cert_readers=[reader],
    )
    policy = next(item for item in policies if item["name"] == reader["name"])
    rendered = _render(TEMPLATES / policy["template"], dict(values, item=policy))

    assert {
        path: _capabilities(body)
        for path, body in _stanzas(rendered)
    } == {
        f"int-cert/data/{leaf}": ["read"],
        f"int-cert/metadata/{leaf}": ["read"],
    }
    assert "*" not in rendered
    assert "+" not in rendered


def test_admin_policy_grants_only_the_declared_int_cert_writer_leaf(rendered_defaults):
    values, _approles, _policies = rendered_defaults
    mount = values["openbao_int_cert_mount"]
    leaf = values["openbao_int_cert_proxmox_cluster_ca_path"]
    rendered = _render(TEMPLATES / "ai-admin-policy.hcl.j2", values)

    assert {
        path: _capabilities(body)
        for path, body in _stanzas(rendered)
        if path.startswith(f"{mount}/")
    } == {
        f"{mount}/data/{leaf}": ["create", "read", "update", "patch"],
        f"{mount}/metadata/{leaf}": ["read"],
    }


def test_admin_guard_denies_int_cert_mount_configuration_only(rendered_defaults):
    values, _approles, _policies = rendered_defaults
    mount = values["openbao_int_cert_mount"]
    rendered = _render(TEMPLATES / "ai-admin-guard-policy.hcl.j2", values)
    stanzas = dict(_stanzas(rendered))

    assert _capabilities(stanzas[f"sys/mounts/{mount}"]) == ["deny"]
    assert _capabilities(stanzas[f"sys/mounts/{mount}/*"]) == ["deny"]
    assert not any(path.startswith(f"{mount}/") for path in stanzas)
