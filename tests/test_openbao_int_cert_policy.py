"""The int-cert mount and reader policies stay isolated to exact CA leaves."""

from openbao_reconcile_bounds_helpers import (
    TEMPLATES,
    _capabilities,
    _render,
    _render_value,
    _stanzas,
    rendered_defaults,
)

def test_int_cert_mount_is_isolated_from_shared_kv_mounts(rendered_defaults):
    values, _approles, _policies = rendered_defaults
    mount = values["openbao_int_cert_mount"]
    isolated_mounts = _render_value(values, values["openbao_kv_isolated_mounts"])
    shared_mounts = _render_value(values, values["openbao_kv_mounts"])

    assert mount in isolated_mounts
    assert mount not in {item["path"] for item in shared_mounts}


def test_empty_reader_list_renders_no_int_cert_policy_text(rendered_defaults):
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

    broad_templates = (
        "global-read-all-policy-block.j2",
        "ai-admin-policy.hcl.j2",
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
