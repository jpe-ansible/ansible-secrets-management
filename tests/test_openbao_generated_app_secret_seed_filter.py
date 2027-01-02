"""Keep generated app-secret seed filtering safe and names-only."""

from pathlib import Path
import re
import unittest

import yaml
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

ROOT = Path(__file__).resolve().parents[1]
DEFAULTS = ROOT / "roles/openbao/defaults/main/01b-app-secret-generation.yml"
INIT_TASKS = ROOT / "roles/openbao/tasks/init/03-kv-mounts-and-seed-secrets.yml"
PREPARE_TASKS = ROOT / "roles/openbao/tasks/prepare_generated_app_secret_seed.yml"
PROMOTE_TASKS = ROOT / "roles/openbao/tasks/promote_app_secret.yml"
FIND_TASK = "Find the leaves that hold every declared field in its format"
ACCUMULATOR = "openbao_seeded_app_secret_values"
ACCUMULATOR_TASK = "Accumulate final generated app-secret values for later callers"


def _mark_templates(value):
    if isinstance(value, str):
        return trust_as_template(value)
    if isinstance(value, dict):
        return {key: _mark_templates(nested) for key, nested in value.items()}
    if isinstance(value, list):
        return [_mark_templates(nested) for nested in value]
    return value


def _render(value, variables):
    templar = Templar(loader=DataLoader())
    templar.available_variables = _mark_templates(variables)
    template = value
    if "{{" not in value and "{%" not in value:
        template = "{{ " + value + " }}"
    return templar.template(trust_as_template(template))


def _flatten_tasks(tasks):
    for task in tasks:
        yield task
        for key in ("block", "rescue", "always"):
            yield from _flatten_tasks(task.get(key, []))


def _task_by_name(path, name):
    for task in _flatten_tasks(yaml.safe_load(path.read_text(encoding="utf-8"))):
        if task.get("name") == name:
            return task
    raise AssertionError(f"task {name!r} not found in {path}")


def _prepare_task(name):
    return _task_by_name(PREPARE_TASKS, name)


def _set_fact(task_name, variables):
    task = _prepare_task(task_name)
    facts = task["ansible.builtin.set_fact"]
    variables.update({key: _render(value, variables) for key, value in facts.items()})
    return task


def _app_map(**fields):
    return {name: value for name, value in fields.items()}


def _seed_selection(apps, *, named=None, stored_by_app=None, rotate_fields=None, required_apps=None):
    """Return the facts after the selection. An app without stored values stands for a failed read."""
    variables = {
        "openbao_seeded_generated_app_secrets": apps,
        "openbao_seed_only_apps": named or [],
        "openbao_seed_rotate_list": rotate_fields or [],
        "openbao_seed_required_apps": ["required"] if required_apps is None else required_apps,
        "openbao_seed_complete_apps": [],
        "openbao_app_secret_valid_patterns": {"fixed": "^[0-9]{4}$"},
        "openbao_app_secret_router_key_suffix": "_llm_router_key",
        "openbao_app_secret_router_key_fields": ["a_router"],
    }
    _set_fact("Find apps with fields requested for rotation", variables)
    _set_fact("Select generated app-secret leaves by name", variables)
    read_task = _prepare_task(FIND_TASK)
    for item in _render(read_task["loop"], variables):
        stored = (stored_by_app or {}).get(item["key"])
        variables["item"] = item
        variables["_openbao_seed_found"] = {"data": {"data": stored}} if stored is not None else []
        _set_fact(FIND_TASK, variables)
    _set_fact("Select generated app-secret leaves to seed", variables)
    return variables


def _loop_names(variables):
    return [item["key"] for item in variables["openbao_seed_apps_to_seed"]]


class GeneratedAppSecretSeedFilterTest(unittest.TestCase):
    def test_an_unreadable_leaf_goes_through_the_seed_contract(self):
        apps = _app_map(a=["a_key"], b=["b_key"], required=["required_key"])
        defaults = yaml.safe_load(DEFAULTS.read_text(encoding="utf-8"))
        selected = _seed_selection(apps, named=defaults["openbao_seed_only_apps"])
        loop = _task_by_name(
            INIT_TASKS,
            "Generate + seed per-app service secrets in OpenBao (generate-if-absent)",
        )["loop"]
        expected = _render(
            "{{ openbao_seeded_generated_app_secrets | dict2items }}", selected
        )
        self.assertEqual(_render(loop, selected), expected)

    def test_named_apps_include_only_the_named_and_required_apps(self):
        apps = _app_map(a=["a_key"], b=["b_key"], required=["required_key"])
        selected = _seed_selection(apps, named=["a"], required_apps=["required"])
        self.assertEqual(_loop_names(selected), ["a", "required"])

    def test_named_apps_also_limit_promotion_and_roster_seeding(self):
        for name, rotates in (
            ("Promote external service secrets into OpenBao (write-if-changed)", False),
            ("Promote per-app service secrets into OpenBao (write-if-changed)", False),
            ("Promote AI review configuration into OpenBao (write-if-changed)", False),
            ("Seed roster agent key leaves in OpenBao (owner-checked, generate-if-absent)", True),
            ("Seed registry caller gateway key leaves in OpenBao (owner-checked, generate-if-absent)", True),
        ):
            task = _task_by_name(INIT_TASKS, name)
            loop_var = task["loop_control"]["loop_var"]
            for named, rotate, expected in (
                ([], [], True), (["a"], [], True), (["b"], [], False),
                (["b"], ["a_key"], rotates),
            ):
                with self.subTest(task=name, named=named, rotate=rotate):
                    self.assertIs(_render(task["when"], {
                        "openbao_seed_only_apps": named,
                        "openbao_seed_rotate_list": rotate,
                        loop_var: {"key": "a", "value": ["a_key"]},
                    }), expected)

    def test_check_mode_names_the_promoted_fields_without_their_values(self):
        read = _task_by_name(PROMOTE_TASKS, "Read the app's currently-stored secret fields")
        self.assertIs(read["check_mode"], False)
        report = _task_by_name(
            PROMOTE_TASKS, "Report the promoted field names a real run would change"
        )
        message = _render(report["ansible.builtin.debug"]["msg"], {
            "openbao_kv_mount": "secret",
            "openbao_promote_app": "a",
            "openbao_promote_current_data": {"same": "v1", "stale": "v2", "gone": "v3"},
            "openbao_promote_desired": {"same": "v1", "stale": "v4", "new": "v5"},
        })
        self.assertEqual(
            message, "secret/apps/a: would write ['new', 'stale'], would remove ['gone']"
        )

    def test_unknown_name_fails_the_assertion_and_appears_in_its_message(self):
        task = _task_by_name(INIT_TASKS, "Reject unknown generated app-secret seed names")
        variables = {
            "openbao_seed_only_apps": ["ghost-app"],
            "openbao_seed_known_apps": ["a"],
        }
        conditions = task["ansible.builtin.assert"]["that"]
        self.assertFalse(_render(conditions[0], variables))
        self.assertIn("ghost-app", _render(task["ansible.builtin.assert"]["fail_msg"], variables))

        names = [task.get("name") for task in _flatten_tasks(
            yaml.safe_load(INIT_TASKS.read_text(encoding="utf-8"))
        )]
        self.assertLess(
            names.index(task["name"]),
            names.index("Enable the declared KV v2 mounts and tune retention"),
        )

    def test_only_incomplete_required_and_rotated_leaves_are_seeded(self):
        apps = _app_map(a=["a_router", "a_two"], absent=["b_one", "b_two"], empty=["c_one"],
                        no_prefix=["a_router"], bad_format=["fixed"], rotated=["rotate_key"], required=["required_key"])
        selected = _seed_selection(
            apps,
            stored_by_app={"a": {"a_router": "sk-1", "a_two": "x"}, "absent": {"b_one": "x"},
                           "empty": {"c_one": ""}, "no_prefix": {"a_router": "x"}, "bad_format": {"fixed": "x"},
                           "rotated": {"rotate_key": "x"}, "required": {"required_key": "x"}},
            rotate_fields=["rotate_key"],
        )
        self.assertEqual(
            _loop_names(selected), ["absent", "empty", "no_prefix", "bad_format", "rotated", "required"])

    def test_named_apps_limit_the_read(self):
        apps = _app_map(a=["a_key"], b=["b_key"], c=["c_key"], required=["required_key"])
        selected = _seed_selection(
            apps, named=["a", "b"], stored_by_app={"a": {"a_key": "x"}, "required": {"required_key": "x"}})
        self.assertEqual(_loop_names(selected), ["b", "required"])

    def test_the_read_prints_no_value_and_the_summary_prints_names(self):
        self.assertTrue(_prepare_task(FIND_TASK)["no_log"])
        summary = _task_by_name(INIT_TASKS, "Summarize generated app-secret seed selection")
        self.assertFalse(summary.get("no_log", False))

    def test_required_apps_match_all_literal_accumulator_consumers(self):
        defaults = yaml.safe_load(DEFAULTS.read_text(encoding="utf-8"))
        required = set(defaults["openbao_seed_required_apps"])
        access = re.compile(
            rf"{ACCUMULATOR}\s*\[\s*['\"](?P<app>[^'\"]+)['\"]\s*\]"
        )
        consumers = []
        for path in (ROOT / "roles/openbao/tasks").rglob("*.yml"):
            parsed = yaml.safe_load(path.read_text(encoding="utf-8")) or []
            for task in _flatten_tasks(parsed):
                if task.get("name") == ACCUMULATOR_TASK:
                    continue
                direct_values = {
                    key: value for key, value in task.items()
                    if key not in {"block", "rescue", "always"}
                }
                for value in _yaml_strings(direct_values):
                    if ACCUMULATOR not in value:
                        continue
                    matches = list(access.finditer(value))
                    self.assertEqual(
                        value.count(ACCUMULATOR), len(matches),
                        f"unclassified accumulator use in {path}: {value}",
                    )
                    consumers.extend(match.group("app") for match in matches)
        self.assertEqual(set(consumers), required)


def _yaml_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for nested in value.values():
            yield from _yaml_strings(nested)
    elif isinstance(value, list):
        for nested in value:
            yield from _yaml_strings(nested)


if __name__ == "__main__":
    unittest.main()
