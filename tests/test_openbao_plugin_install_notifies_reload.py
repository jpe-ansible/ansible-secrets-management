"""Contract: a rewritten plugin binary must trigger a cluster reload.

A plugin binary can change independent of the declared catalog version. Each
"Reload the <X> plugin across the Raft cluster after an upgrade" task's
`when` must include the matching install task's result, alongside the
existing version-bump condition, and each install task must register that
result so the condition can reference it.
"""

from pathlib import Path
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT / "roles" / "openbao" / "tasks" / "main" / "stage_plugins.yml"
ENGINES = {
    "aws": ROOT / "roles" / "openbao" / "tasks" / "init" / "04-aws-engine.yml",
    "github": ROOT / "roles" / "openbao" / "tasks" / "init" / "05-github-engine.yml",
    "oauthapp": ROOT / "roles" / "openbao" / "tasks" / "init" / "06-oauth-engine.yml",
    "splunk": ROOT / "roles" / "openbao" / "tasks" / "init" / "06b-splunk-engine.yml",
}
INSTALL_TASK_NAMES = {
    "aws": "Install the immutable AWS plugin command",
    "github": "Install the immutable GitHub plugin command",
    "oauthapp": "Install the immutable OAuthapp plugin command",
    "splunk": "Install the immutable Splunk plugin command",
}
RELOAD_TASK_NAMES = {
    "aws": "Reload the AWS plugin across the Raft cluster after an upgrade",
    "github": "Reload the GitHub plugin across the Raft cluster after an upgrade",
    "oauthapp": "Reload the OAuthapp plugin across the Raft cluster after an upgrade",
    "splunk": "Reload the Splunk plugin across the Raft cluster after an upgrade",
}


def _task(path, name):
    for t in yaml.safe_load(path.read_text(encoding="utf-8")):
        if t.get("name") == name:
            return t
    raise AssertionError(f"task {name!r} not found in {path}")


def _when_text(task):
    when = task.get("when")
    if isinstance(when, list):
        return "\n".join(str(w) for w in when)
    return str(when)


class PluginInstallNotifiesReload(unittest.TestCase):
    def test_every_install_task_registers_a_fact(self):
        for plugin, task_name in INSTALL_TASK_NAMES.items():
            task = _task(STAGE, task_name)
            register = task.get("register")
            self.assertEqual(
                register,
                f"openbao_{plugin}_plugin_install_task",
                f"{task_name!r} must register openbao_{plugin}_plugin_install_task "
                "so the reload task's condition can reference it",
            )

    def test_every_reload_when_includes_the_install_result(self):
        for plugin, engine_path in ENGINES.items():
            task = _task(engine_path, RELOAD_TASK_NAMES[plugin])
            when_text = _when_text(task)
            expected = f"openbao_{plugin}_plugin_install_task is changed"
            self.assertIn(
                expected,
                when_text,
                f"{RELOAD_TASK_NAMES[plugin]!r} in {engine_path} must reload on "
                f"a same-version binary rewrite too, not only a version bump "
                f"(missing {expected!r} in its when:)",
            )
            # The version-bump path (the pre-existing tune condition) must
            # still be present -- this fix widens the gate, it doesn't
            # replace it.
            self.assertIn(
                f"openbao_{plugin}_plugin_tune is changed",
                when_text,
                f"{RELOAD_TASK_NAMES[plugin]!r} lost its version-bump reload condition",
            )

    def test_plugin_followups_only_require_staged_files_in_real_runs(self):
        stage = {
            task["name"]: task for task in yaml.safe_load(STAGE.read_text(encoding="utf-8"))
        }
        for name in (
            "Assert the extracted AWS plugin matches the signed release",
            "Install the immutable AWS plugin command",
            "Assert the extracted Azure plugin binary and checksum are available",
            "Install the immutable Azure plugin command",
            "Assert the OAuthapp plugin binary is protected",
            "Install the immutable OAuthapp plugin command",
            "Assert the Splunk plugin binary is protected",
            "Install the immutable Splunk plugin command",
        ):
            self.assertIn("not ansible_check_mode", str(stage[name].get("when")), name)

        engines = {
            "aws": (
                "Assert the AWS plugin binary is staged",
                "Register the AWS plugin (pinned to the staged binary's sha256)",
            ),
            "azure": (
                "Assert the Azure plugin binary is staged",
                "Register the Azure plugin pinned to the staged binary sha256",
            ),
            "github": (
                "Assert the GitHub plugin binary is staged",
                "Register the GitHub secrets plugin version",
            ),
            "oauthapp": (
                "Assert the OAuthapp plugin binary is staged",
                "Register the OAuthapp plugin version",
            ),
            "splunk": (
                "Assert the Splunk plugin binary is staged",
                "Register the Splunk plugin version",
            ),
        }
        paths = {**ENGINES, "azure": ROOT / "roles/openbao/tasks/init/04b-azure-engine.yml"}
        for plugin, names in engines.items():
            tasks = {
                task["name"]: task
                for task in yaml.safe_load(paths[plugin].read_text(encoding="utf-8"))
            }
            for name in names:
                self.assertIn("not ansible_check_mode", str(tasks[name].get("when")), name)

        aws_assert = stage["Assert the extracted AWS plugin matches the signed release"][
            "ansible.builtin.assert"
        ]
        self.assertEqual(
            aws_assert["that"],
            [
                "openbao_aws_extracted_plugin.stat.checksum "
                "== openbao_aws_plugin_binary_sha256"
            ],
        )


if __name__ == "__main__":
    unittest.main()
