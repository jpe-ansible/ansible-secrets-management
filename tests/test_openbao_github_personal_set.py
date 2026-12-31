"""The admin App's set for the personal account uses the admin App's own installation."""

from pathlib import Path

import pytest
import yaml
from jinja2.nativetypes import NativeEnvironment

ROLE = Path(__file__).resolve().parents[1] / "roles/openbao"


def test_personal_set_and_its_precondition_use_the_admin_installation():
    # Ansible loads the files of defaults/main by name, and a later file wins.
    variables = {
        "openbao_platform_env": {
            "OPENBAO_GITHUB_ADMIN_PERSONAL_INSTALLATION_ID": "101",
            "OPENBAO_GITHUB_PERSONAL_INSTALLATION_ID": "202",
        }
    }
    for name in ("03-github-engine.yml", "03b-github-app-mounts.yml"):
        variables |= yaml.safe_load((ROLE / "defaults/main" / name).read_text(encoding="utf-8"))
    permission_set = next(
        item for item in variables["openbao_github_base_permission_sets"] if item["name"] == "personal-full-automation"
    )
    variable = permission_set["installation_id"].strip("{} ")

    assert NativeEnvironment().from_string(variables[variable]).render(**variables) == 101
    tasks = yaml.safe_load((ROLE / "tasks/init/05-github-engine.yml").read_text(encoding="utf-8"))
    check = next(task for task in tasks if task["name"] == "Require both GitHub App installation IDs")
    assert f"{variable} | int > 0" in check["ansible.builtin.assert"]["that"]


@pytest.mark.parametrize(
    ("permission_set", "accepted"),
    [
        ({"installation_id": 101}, True),
        ({"installation_id": ""}, False),
        ({"org_name": "example"}, True),
        ({"org_name": "example", "installation_id": 101}, False),
    ],
)
def test_every_reconciled_set_needs_one_usable_selector(permission_set, accepted):
    tasks = yaml.safe_load((ROLE / "tasks/init/05-github-permission-sets.yml").read_text(encoding="utf-8"))
    check = next(task for task in tasks if task["name"] == "Require a selector for each GitHub permission set")
    render = NativeEnvironment().compile_expression
    results = [render(condition)(item=permission_set) for condition in check["ansible.builtin.assert"]["that"]]

    assert all(results) is accepted
