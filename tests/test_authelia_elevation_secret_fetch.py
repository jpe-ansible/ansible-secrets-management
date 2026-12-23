"""Authelia reads the elevation client's secret only when elevation is on, and keeps it out of the log."""

from pathlib import Path

import yaml
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

PLAYBOOK = Path(__file__).resolve().parents[1] / "playbooks/site/04b-authelia.yml"


def _pre_tasks():
    return yaml.safe_load(PLAYBOOK.read_text(encoding="utf-8"))[0]["pre_tasks"]


def test_core_client_is_read_with_the_apps_login_only_when_elevation_is_on():
    tasks = _pre_tasks()
    fetch = next(t for t in tasks if t["name"] == "Read Authelia's secrets from OpenBao")
    [domain] = fetch["vars"]["openbao_secrets_domains"]
    assert domain["name"] == "apps"

    for enabled, paths in ((True, ["apps/authelia", "core/client"]), (False, ["apps/authelia"])):
        templar = Templar(
            loader=DataLoader(), variables={"authelia_bao_elevation_enabled": enabled}
        )
        assert templar.template(trust_as_template(domain["paths"])) == paths


def test_the_fetched_secrets_reach_the_role_without_a_log_line():
    give = next(t for t in _pre_tasks() if t["name"] == "Give the authelia role its secrets")
    assert "openbao_secrets_by_domain['apps']" in give["ansible.builtin.set_fact"]["bao_apps_secrets"]
    assert give["no_log"] is True
