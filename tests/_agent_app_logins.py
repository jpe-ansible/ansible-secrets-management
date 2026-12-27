"""dryvist.homelab.agent_callers' app login rows, and the agent-tier values derived from them.

The role derives openbao_app_agent_tier_readers (and its leaf lists) from the
agent_callers_app_logins rows the agent_callers meta dependency publishes. Tests that
load the role defaults without running that role take the rows from
fixtures/agent_app_logins.yml and the rendered lists from here, so no test
restates the derivation.
"""

import copy
import functools
import json
from pathlib import Path

import yaml
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/agent_app_logins.yml"
TIER_DEFAULTS = ROOT / "roles/openbao/defaults/main/05k-agent-tier-secret-paths.yml"
DERIVED_NAMES = (
    "openbao_app_agent_exact_leaf_readers",
    "openbao_app_agent_tier_readers",
    "openbao_app_agent_tier_paths",
    "openbao_app_agent_tier_login_paths",
    "openbao_app_agent_reader_identities",
)


def _trust(value):
    if isinstance(value, str):
        return trust_as_template(value)
    if isinstance(value, list):
        return [_trust(item) for item in value]
    if isinstance(value, dict):
        return {name: _trust(item) for name, item in value.items()}
    return value


def render_tier_values(agent_callers_app_logins):
    """The 05k defaults, with each derived name rendered from the given rows."""
    values = yaml.safe_load(TIER_DEFAULTS.read_text(encoding="utf-8"))
    for file, key in (
        ("01a-kv-hierarchy.yml", "openbao_kv_mount"),
        ("01c-app-secrets-generated.yml", "openbao_zammad_task_webhook_app"),
    ):
        values[key] = yaml.safe_load(TIER_DEFAULTS.with_name(file).read_text(encoding="utf-8"))[key]
    values["agent_callers_app_logins"] = agent_callers_app_logins
    templar = Templar(loader=DataLoader())
    templar.available_variables = _trust(values)
    for name in DERIVED_NAMES:
        values[name] = json.loads(json.dumps(templar.template(_trust(values[name]))))
    return values


@functools.cache
def _fixture_values():
    rows = yaml.safe_load(FIXTURE.read_text(encoding="utf-8"))["agent_callers_app_logins"]
    return render_tier_values(rows)


def agent_tier_values():
    """agent_callers_app_logins from the fixture plus the 05k defaults rendered from it."""
    return copy.deepcopy(_fixture_values())


def with_agent_tier_values(values):
    """values (loaded role defaults) with the fixture rows and rendered agent-tier lists."""
    return {**values, **agent_tier_values()}


AGENT_APP_LOGINS = agent_tier_values()["agent_callers_app_logins"]
