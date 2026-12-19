"""Arrangement identities with grants join the declared policy set under a name prefix."""

import json
from pathlib import Path

import yaml

from openbao_reconcile_bounds_helpers import (  # noqa: F401
    RECONCILE,
    _named_task,
    _render,
    _render_value,
    _writable_policy_names,
    rendered_defaults,
)
from test_openbao_rbac_policy_render import render

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).parent / "fixtures" / "secrets_arrangement.json"
COMPOSITION = ROOT / "roles/openbao/defaults/main/07c-policy-composition.yml"
APPROLE_DEFAULTS = ROOT / "roles/openbao/defaults/main/08b-cidr-and-unlock.yml"
RBAC_WRITES = ROOT / "roles/openbao/tasks/init/08b-rbac-policy-writes.yml"


def _declared_policies(values, arrangement):
    raw = yaml.safe_load(COMPOSITION.read_text(encoding="utf-8"))["openbao_policies"]
    return _render_value(values, raw, openbao_arrangement=arrangement)


def test_empty_arrangement_adds_no_policies(rendered_defaults):
    _, _, policies = rendered_defaults
    assert not [p for p in policies if p["name"].startswith("arrangement-")]


def test_each_arrangement_identity_with_a_grant_is_declared_and_renders(rendered_defaults):
    values, _, _ = rendered_defaults
    arrangement = json.loads(FIXTURE.read_text(encoding="utf-8"))

    declared = [
        p for p in _declared_policies(values, arrangement)
        if p["name"].startswith("arrangement-")
    ]
    grant_identities = {
        grant["identity"]
        for key in ("grants", "raw_grants")
        for grant in arrangement.get(key, [])
    }
    assert sorted(p["name"] for p in declared) == sorted(
        f"arrangement-{name}" for name in grant_identities
    )

    rendered = {pair["key"]: pair["value"] for pair in render(declared)}
    assert 'path "admin/*"' in rendered["arrangement-example-everyday"]
    assert 'path "admin/*"' not in rendered["arrangement-example-operator"]


def test_arrangement_policy_requires_a_grant_or_raw_grant(rendered_defaults):
    values, _, _ = rendered_defaults
    arrangement = json.loads(FIXTURE.read_text(encoding="utf-8"))
    arrangement["identities"]["example-no-grants"] = {"class": "service", "login": "jwt"}
    arrangement["identities"]["example-raw-only"] = {"class": "service", "login": "jwt"}
    arrangement["raw_grants"].append(
        dict(arrangement["raw_grants"][0], identity="example-raw-only")
    )

    policies = [
        p for p in _declared_policies(values, arrangement)
        if p["name"].startswith("arrangement-")
    ]
    names = {p["name"] for p in policies}

    assert "example-no-grants" not in {
        grant["identity"] for grant in arrangement["grants"]
    }
    assert "example-no-grants" not in {
        grant["identity"] for grant in arrangement["raw_grants"]
    }
    assert "example-raw-only" not in {
        grant["identity"] for grant in arrangement["grants"]
    }
    assert [
        grant["identity"] for grant in arrangement["raw_grants"]
        if grant["identity"] == "example-raw-only"
    ] == ["example-raw-only"]
    assert "arrangement-example-no-grants" not in names
    assert "arrangement-example-raw-only" in names


def test_grantless_policy_names_include_only_identities_without_grants(rendered_defaults):
    values, _, _ = rendered_defaults
    arrangement = json.loads(FIXTURE.read_text(encoding="utf-8"))
    arrangement["identities"]["example-no-grants"] = {"class": "service", "login": "jwt"}
    arrangement["identities"]["example-raw-only"] = {"class": "service", "login": "jwt"}
    arrangement["raw_grants"].append(
        dict(arrangement["raw_grants"][0], identity="example-raw-only")
    )

    policy_names = _render_value(
        values,
        "{{ openbao_arrangement_grantless_policy_names }}",
        openbao_arrangement=arrangement,
    )

    assert "arrangement-example-no-grants" in policy_names
    assert "arrangement-example-everyday" not in policy_names
    assert "arrangement-example-raw-only" not in policy_names


def test_approle_token_policies_attach_arrangement_policy_only_for_grants(rendered_defaults):
    values, _, _ = rendered_defaults
    identities = ("example-no-grants", "example-granted")
    arrangement = {
        "identities": {
            identity: {"class": "service", "login": "approle"}
            for identity in identities
        },
        "grants": [{"identity": "example-granted"}],
        "raw_grants": [],
    }
    approles = [
        {
            "name": identity,
            "policy": identity,
            "secret_id_bound_cidrs": "",
        }
        for identity in identities
    ]
    expression = yaml.safe_load(APPROLE_DEFAULTS.read_text(encoding="utf-8"))[
        "openbao_approle_cli_parameters"
    ]

    parameters = _render_value(
        values,
        expression,
        openbao_arrangement=arrangement,
        openbao_approles=approles,
        openbao_approle_cidr_class_map={identity: "fixture" for identity in identities},
        openbao_seed_writer_approles=[],
    )

    assert parameters["example-no-grants"]["token_policies"] == "example-no-grants"
    assert parameters["example-granted"]["token_policies"].split(",") == [
        "example-granted",
        "arrangement-example-granted",
    ]


def test_reconcile_render_grants_every_loaded_arrangement_policy(rendered_defaults):
    values, _, _ = rendered_defaults
    arrangement = json.loads(FIXTURE.read_text(encoding="utf-8"))
    policies = _declared_policies(values, arrangement)

    writable = _writable_policy_names(
        _render(RECONCILE, dict(values, openbao_policies=policies))
    )
    grant_identities = {
        grant["identity"]
        for key in ("grants", "raw_grants")
        for grant in arrangement.get(key, [])
    }
    expected = {f"arrangement-{name}" for name in grant_identities}
    assert expected <= writable
    assert len(expected) > 0


def test_live_grantless_arrangement_policy_is_retired_only_outside_reconcile_mode(rendered_defaults):
    values, _, _ = rendered_defaults
    report = _named_task(RBAC_WRITES, "Report retired RBAC policies that would be deleted in check mode")
    delete = _named_task(RBAC_WRITES, "Delete retired RBAC policies that still exist")
    arrangement = {
        "identities": {
            name: {"class": "service", "login": "approle"}
            for name in ("example-no-grants", "example-granted", "example-not-live")
        },
        "grants": [{"identity": "example-granted"}],
        "raw_grants": [],
    }
    live = ["arrangement-example-no-grants", "arrangement-example-granted", "unrelated"]

    def retired(expression, reconcile):
        return _render_value(
            values,
            expression,
            openbao_arrangement=arrangement,
            openbao_existing_policy_names=live,
            openbao_retired_policies=[],
            openbao_reconcile_mode=reconcile,
        )

    for expression in (report["vars"]["_retired"], delete["loop"]):
        assert retired(expression, False) == ["arrangement-example-no-grants"]
        assert retired(expression, True) == []
