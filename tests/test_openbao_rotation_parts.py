"""The parts of a divided AppRole rotation cover every name exactly once."""

import json
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
STEPS = ("Refuse a part that does not exist", "Resolve the domains to rotate this run")
# Steps that rotate something else, with the name that each one rotates.
ONCE = {
    "Rotate the scheduled identity's own secret_id (scheduled mode)": "rotate_domain_name",
    "Read and write each due KV target before consumer pushes": "rotate_kv_target.name",
}
NAMES = ["a", "b", "c", "d", "app-agent-webhook", "e"]


def resolve(tmp_path, part, parts):
    """Run these steps of the playbook alone and return the process and the chosen names."""
    plays = yaml.safe_load((ROOT / "playbooks/openbao-rotate-approles.yml").read_text())
    tasks = [task for play in plays for task in play.get("tasks", []) if task["name"] in (*STEPS, *ONCE)]
    assert len(tasks) == len(STEPS) + len(ONCE)
    # Note the name instead of rotating it.
    for task in tasks:
        if task["name"] in ONCE:
            del task["ansible.builtin.include_tasks"]
            names = f"{{{{ rotate_domain_names + [{ONCE[task['name']]}] }}}}"
            task["ansible.builtin.set_fact"] = {"rotate_domain_names": names}
    chosen = tmp_path / "chosen.json"
    copy = {"content": "{{ rotate_domain_names | to_json }}", "dest": str(chosen), "mode": "0600"}
    tasks.append({"ansible.builtin.copy": copy})
    play = {
        "hosts": "localhost",
        "gather_facts": False,
        "vars": {
            "bootstrap_seed_only": False,
            "openbao_approle_secret_id_rotate_scheduled_approle_name": "scheduled",
            "openbao_kv_rotation_targets": [{"name": "kv"}],
            "openbao_rotate_domains": "",
            "openbao_secrets_domain_approle_names": NAMES,
            "openbao_zammad_task_webhook_app": "webhook",
            "rotate_scheduled_mode": True,
        },
        "tasks": tasks,
    }
    playbook = tmp_path / "play.yml"
    playbook.write_text(yaml.safe_dump([play], sort_keys=False))
    # Semaphore passes extra variables as text.
    command = ["ansible-playbook", "-i", "localhost,", "-c", "local"]
    command += ["-e", f"openbao_rotate_part={part}", "-e", f"openbao_rotate_parts={parts}", str(playbook)]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, check=False, text=True)
    return result, json.loads(chosen.read_text()) if chosen.exists() else []


@pytest.mark.parametrize("parts", [3, 6])
def test_the_parts_cover_every_name_once(tmp_path, parts):
    chosen = []
    for part in range(1, parts + 1):
        result, names = resolve(tmp_path, part, parts)
        assert result.returncode == 0, result.stdout + result.stderr
        chosen += names
    assert sorted(chosen) == ["a", "b", "c", "d", "e", "kv", "scheduled"]


@pytest.mark.parametrize(("part", "parts"), [(0, 3), (4, 3), (1.5, 3), (1, 2.5)])
def test_a_part_that_does_not_exist_stops_the_run(tmp_path, part, parts):
    result, names = resolve(tmp_path, part, parts)
    assert result.returncode != 0
    assert "must be a number from 1 to openbao_rotate_parts" in result.stdout
    assert names == []
