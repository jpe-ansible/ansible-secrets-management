"""A disabled rotator loses its timer and files; an enabled one is never looked at."""

from pathlib import Path

import yaml
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

TASKS = {
    task["name"]: task
    for task in yaml.safe_load((Path(__file__).parents[1] / "roles/openbao/tasks/rotate.yml").read_text())
}


def loop_of(name, **variables):
    return Templar(loader=DataLoader(), variables=variables).template(trust_as_template(TASKS[name]["loop"]))


def test_only_disabled_rotators_are_cleaned_up():
    rotators = {"kept": {"enabled": True}, "retired": {"enabled": False}, "never-deployed": {"enabled": False}}
    looked_at = loop_of("Look for timers of disabled rotators", openbao_rotators=rotators)
    assert [row["key"] for row in looked_at] == ["retired", "never-deployed"]

    found = {"results": [{"item": row, "stat": {"exists": row["key"] == "retired"}} for row in looked_at]}
    stopped = loop_of("Stop the timers of disabled rotators", openbao_disabled_rotator_timers=found)
    assert [row["item"]["key"] for row in stopped] == ["retired"]

    removed = loop_of(
        "Remove the files of disabled rotators",
        openbao_disabled_rotator_timers=found,
        openbao_config_dir="/etc/openbao",
    )
    assert [prefix + row["item"]["key"] + suffix for row, prefix, suffix in removed] == [
        "/etc/systemd/system/openbao-rotate-retired.service",
        "/usr/local/bin/openbao-rotate-retired.sh",
        "/etc/openbao/openbao-rotate-retired.env",
        "/etc/systemd/system/openbao-rotate-retired.timer",
    ]
