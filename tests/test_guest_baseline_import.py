from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_guest_baseline_follows_inventory_loader_for_exact_groups():
    site_plays = yaml.safe_load((ROOT / "playbooks/site.yml").read_text(encoding="utf-8"))

    assert site_plays[0]["ansible.builtin.import_playbook"] == "../inventory/load_tofu.yml"
    baseline = site_plays[1]
    assert baseline["ansible.builtin.import_playbook"] == "jacobpevans.platform.baseline"
    assert sum(play.get("ansible.builtin.import_playbook") == "jacobpevans.platform.baseline" for play in site_plays) == 1
    assert baseline["vars"]["baseline_hosts"].split(":") == ["openbao_group", "authelia_group"]
    assert baseline["vars"]["baseline_monitoring_only"] is True
