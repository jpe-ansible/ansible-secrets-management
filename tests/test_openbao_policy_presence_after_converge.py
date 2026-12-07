"""A full converge fails when a declared role references a policy missing live."""

import json

import pytest
import yaml

from openbao_reconcile_bounds_helpers import DEFAULTS, ROOT, _render_value

INIT = ROOT / "roles/openbao/tasks/init.yml"
LIST = "List live policies after the converge"
ASSERT = "Assert every policy a declared role references exists"


@pytest.fixture
def defaults(monkeypatch):
    monkeypatch.setenv("OPENBAO_TERRAKUBE_NETWORK_WORKSPACE", "fixture-network")
    monkeypatch.setenv("OPENBAO_TERRAKUBE_AWS_WORKSPACE", "fixture-aws")
    values = {}
    for path in sorted(DEFAULTS.glob("*.yml")):
        values.update(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    values.update(
        ansible_managed="test fixture",
        openbao_platform_env={},
        llm_router_key_catalog_facts={"openbao_router_key_catalog": {}},
    )
    return values


def _tasks():
    return {task.get("name"): task for task in yaml.safe_load(INIT.read_text(encoding="utf-8"))}


def test_presence_check_runs_last_on_full_apply_runs_only():
    tasks = yaml.safe_load(INIT.read_text(encoding="utf-8"))
    assert [task.get("name") for task in tasks[-2:]] == [LIST, ASSERT]
    for name in (LIST, ASSERT):
        when = _tasks()[name]["when"]
        assert "openbao_select | default({}) | length == 0" in when
        assert "not ansible_check_mode" in when


def test_referenced_policies_include_oidc_and_approle_policies(defaults):
    referenced = _render_value(defaults, _tasks()[ASSERT]["vars"]["_referenced"])
    assert "ci-evals" in referenced
    assert "default" not in referenced
    declared = {policy["name"] for policy in _render_value(defaults, "{{ openbao_policies }}")}
    approle_policies = {
        name.strip()
        for parameters in _render_value(defaults, "{{ openbao_approle_cli_parameters }}").values()
        for name in parameters["token_policies"].split(",")
        if name.strip()
    }
    assert approle_policies <= set(referenced)


def test_missing_policies_are_named(defaults):
    task = _tasks()[ASSERT]
    referenced = _render_value(defaults, task["vars"]["_referenced"])
    live = [name for name in referenced if name != "ci-evals"]
    missing = _render_value(
        dict(
            defaults,
            _referenced=referenced,
            openbao_policies_after_converge={"stdout": json.dumps(live)},
        ),
        task["vars"]["_missing"],
    )
    assert missing == ["ci-evals"]
