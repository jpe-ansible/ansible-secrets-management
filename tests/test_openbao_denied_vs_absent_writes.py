"""A DENIED read must never reach a privileged write.

Both the 403 case and the 404 case are asserted for every site. Absence is
tolerated by design, so a test of the 404 path alone would pass even when a
denial is read as absence.

These render the REAL expressions out of the task files, never a
reimplementation: retyping a template performs its own escaping and can pass
while the real expression fails.
"""

import json
from pathlib import Path
import unittest

import yaml
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

ROOT = Path(__file__).resolve().parents[1]

# The real marker, read out of the role defaults rather than retyped.
BAO_ABSENT = yaml.safe_load(
    (ROOT / "roles/openbao/defaults/main/01b-app-secrets.yml").read_text()
)["openbao_absent_stderr_marker"]

# What the bao CLI emits.
CLI_ABSENT = f"{BAO_ABSENT} at secret/apps/nope\n"
CLI_DENIED = "Code: 403. Errors:\n\n* 1 error occurred:\n\t* permission denied\n"


def _tasks(path):
    return yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))


def _find(rel, name):
    def walk(items):
        for t in items or []:
            if t.get("name") == name:
                return t
            for key in ("block", "rescue", "always"):
                if key in t:
                    hit = walk(t[key])
                    if hit:
                        return hit
        return None

    hit = walk(_tasks(rel))
    if hit is None:
        raise AssertionError(f"task {name!r} not found in {rel}")
    return hit


def _render(expr, variables, wrap=True):
    templar = Templar(loader=DataLoader())
    templar.available_variables = variables
    text = "{{ " + expr + " }}" if wrap else expr
    return templar.template(trust_as_template(text))


def _all(conds, variables):
    """Render a `failed_when` / `when` list. Ansible ANDs the elements.

    A bare YAML boolean is passed through rather than templated. That keeps the
    negative control honest: with the pre-fix `failed_when: false` this returns
    False, so the DENIED assertions fail (the real detection) while the absent
    and success assertions still pass -- absence was always tolerated correctly,
    and it is only the denial that was conflated with it. Templating the boolean
    instead would raise, turning every case red and hiding which one changed.
    """
    if not isinstance(conds, list):
        conds = [conds]
    return all(
        c if isinstance(c, bool) else bool(_render(c, variables)) for c in conds
    )


def _cli(rc, stderr, stdout="{}"):
    return {"rc": rc, "stderr": stderr, "stdout": stdout}


class SeedContext7Key(unittest.TestCase):
    REL = ROOT / "roles/openbao/tasks/seed_context7_key.yml"

    def test_read_distinguishes_absence_from_denial_and_connection_failure(self):
        task = _find(self.REL, "Read the current external Context7 fields")
        for result, fails in [
            (_cli(0, ""), False),
            (_cli(2, CLI_ABSENT), False),
            (_cli(2, CLI_DENIED), True),
            (_cli(1, "connection refused"), True),
        ]:
            with self.subTest(result=result):
                self.assertEqual(
                    _all(task["failed_when"], {
                        "openbao_context7_current": result,
                        "openbao_absent_stderr_marker": BAO_ABSENT,
                    }), fails,
                )

    def test_only_missing_or_empty_keys_are_seeded(self):
        task = _find(self.REL, "Copy only the missing Context7 field from its existing bundle")
        for data, seeds in [({}, True), ({"CONTEXT7_API_KEY": ""}, True),
                            ({"CONTEXT7_API_KEY": " "}, True),
                            ({"CONTEXT7_API_KEY": "existing"}, False)]:
            with self.subTest(data=data):
                self.assertEqual(_all(task["when"], {"openbao_context7_data": data}), seeds)

    def test_write_preserves_siblings_uses_cas_and_excludes_the_router_key(self):
        task = _find(self.REL, "Create the missing Context7 field with a merge-preserving CAS write")
        variables = {
            "openbao_context7_data": {"sibling": "preserved"},
            "openbao_context7_version": 4,
            "openbao_context7_source": {"stdout": json.dumps({"data": {"data": {
                "CONTEXT7_API_KEY": "context7-only",
                "LLM_ROUTER_MASTER_KEY": "must-not-copy",
            }}})},
        }
        variables["openbao_context7_merged"] = _render(
            task["vars"]["openbao_context7_merged"], variables, wrap=False,
        )
        uri = task["ansible.builtin.uri"]
        self.assertTrue(uri["url"].endswith("/v1/secrets-external/data/ai/saas/context7"))
        self.assertEqual(uri["method"], "POST")
        self.assertEqual(int(_render(uri["body"]["options"]["cas"], variables, wrap=False)), 4)
        self.assertEqual(variables["openbao_context7_merged"],
                         {"sibling": "preserved", "CONTEXT7_API_KEY": "context7-only"})


class PromoteAppSecret(unittest.TestCase):
    """A denied read must not wipe the siblings the merge promises to keep."""

    REL = ROOT / "roles/openbao/tasks/promote_app_secret.yml"
    TASK = "Read the app's currently-stored secret fields"

    def _fails(self, result):
        return _all(
            _find(self.REL, self.TASK)["failed_when"],
            {
                "openbao_promote_current": result,
                "openbao_absent_stderr_marker": BAO_ABSENT,
            },
        )

    def test_a_DENIED_read_fails_the_task(self):
        self.assertTrue(self._fails(_cli(2, CLI_DENIED)))

    def test_a_genuinely_absent_path_does_NOT_fail(self):
        self.assertFalse(self._fails(_cli(2, CLI_ABSENT)))

    def test_a_successful_read_does_NOT_fail(self):
        self.assertFalse(self._fails(_cli(0, "")))


class SplunkAdminPasswordSource(unittest.TestCase):
    """apps/splunk copies the admin password from platform/splunk/main."""

    def test_only_a_successful_read_supplies_the_promoted_value(self):
        defaults = yaml.safe_load(
            (ROOT / "roles/openbao/defaults/main/01b-app-secrets.yml").read_text()
        )
        read = _find(
            "roles/openbao/tasks/init/03-kv-mounts-and-seed-secrets.yml",
            "Read the Splunk admin password from its own leaf",
        )
        source = defaults["openbao_promoted_app_secrets"]["splunk"]["splunk_admin_password"]
        for result, fails, value in [
            (_cli(0, "", "example"), False, "example"),
            (_cli(2, CLI_ABSENT, ""), False, ""),
            (_cli(2, CLI_DENIED, ""), True, ""),
        ]:
            with self.subTest(result=result):
                variables = {read["register"]: result, "openbao_absent_stderr_marker": BAO_ABSENT}
                self.assertEqual(_all(read["failed_when"], variables), fails)
                self.assertEqual(_render(defaults[source], variables, wrap=False), value)


class KvRetentionProbe(unittest.TestCase):
    """A denied config read must not fire a privileged retention write."""

    REL = ROOT / "roles/openbao/tasks/init/03b-kv-mounts.yml"
    FAIL_TASK = 'FAIL -- the retention read was DENIED, so "unset" cannot be concluded'
    WRITE_TASK = "Set KV v2 version retention on the tuned mounts (write-if-changed)"

    def _denied(self, results):
        return _render(
            _find(self.REL, self.FAIL_TASK)["vars"]["_denied"],
            {
                "openbao_kv_config_checks": {"results": results},
                "openbao_absent_stderr_marker": BAO_ABSENT,
            },
            wrap=False,
        )

    def _write_fires(self, check):
        conds = [
            c
            for c in _find(self.REL, self.WRITE_TASK)["when"]
            if "openbao_bootstrap_token" not in str(c)
        ]
        return _all(
            conds,
            {
                "item": [{"path": "secret", "max_versions": 10}, check],
                "openbao_absent_stderr_marker": BAO_ABSENT,
                "openbao_kv_mount_targets": [{"name": "secret"}],
            },
        )

    def test_a_denied_config_read_is_named(self):
        got = self._denied(
            [{"rc": 2, "stderr": CLI_DENIED, "item": {"path": "secret"}}]
        )
        self.assertEqual(list(got), ["secret"])

    def test_an_absent_config_is_NOT_named(self):
        got = self._denied(
            [{"rc": 2, "stderr": CLI_ABSENT, "item": {"path": "secret"}}]
        )
        self.assertEqual(list(got), [])

    def test_the_write_does_NOT_fire_on_a_denied_read(self):
        self.assertFalse(self._write_fires(_cli(2, CLI_DENIED)))

    def test_the_write_STILL_fires_on_a_genuinely_absent_config(self):
        # The guard must not disable the behaviour it protects.
        self.assertTrue(self._write_fires(_cli(2, CLI_ABSENT)))

    def test_the_write_fires_when_retention_differs(self):
        self.assertTrue(
            self._write_fires(_cli(0, "", '{"data": {"max_versions": 3}}'))
        )

    def test_the_write_does_NOT_fire_when_retention_already_matches(self):
        self.assertFalse(
            self._write_fires(_cli(0, "", '{"data": {"max_versions": 10}}'))
        )


if __name__ == "__main__":
    unittest.main()
