"""Authelia reads the elevation client's secret only when elevation is on."""

from pathlib import Path

import yaml
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

PLAYBOOK = Path(__file__).resolve().parents[1] / "playbooks/site/04b-authelia.yml"


def test_core_client_is_read_with_the_apps_login_only_when_elevation_is_on():
    tasks = yaml.safe_load(PLAYBOOK.read_text(encoding="utf-8"))[0]["pre_tasks"]
    fetch = next(t for t in tasks if t["name"] == "Read Authelia's secrets from OpenBao")
    [domain] = fetch["vars"]["openbao_secrets_domains"]
    assert domain["name"] == "apps"

    for enabled, paths in ((True, ["apps/authelia", "core/client"]), (False, ["apps/authelia"])):
        templar = Templar(
            loader=DataLoader(), variables={"authelia_bao_elevation_enabled": enabled}
        )
        assert templar.template(trust_as_template(domain["paths"])) == paths
