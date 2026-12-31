"""Contracts for private, data-driven KV value rotation."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import yaml
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template


ROOT = Path(__file__).resolve().parents[1]
POLICY = ROOT / "roles/openbao/templates/approle-secret-id-rotate-policy.hcl.j2"
DEVELOP_BASELINE = "c6fa6dc649bc317298324c9b5b14822685ad56bf"
DEVELOP_TEMPLATE_SHA256 = "dba687fba4dacce8a86667b86a8ccc3ebfa4c3b144910a14e30fd19dea3ae020"
AGE_TEMPLATE = ROOT / "roles/openbao/templates/openbao-secret-age.sh.j2"
VALIDATION_PLAY = ROOT / "tests/openbao_kv_rotation/verify_target_validation.yml"
ROTATION_TASKS = ROOT / "playbooks/tasks/openbao_rotate_kv_target.yml"
PUSH_TASKS = ROOT / "playbooks/tasks/openbao_rotate_kv_push.yml"
VERIFY_TASKS = ROOT / "playbooks/tasks/openbao_rotate_kv_verify.yml"
PUSH_LOOP = next(
    task["loop"]
    for play in yaml.safe_load((ROOT / "playbooks/openbao-rotate-approles.yml").read_text(encoding="utf-8"))
    for task in play.get("tasks", [])
    if task["name"] == "Push each distinct KV consumer configuration once"
)


_SEMAPHORE_PUSH = {"kind": "semaphore", "project_id": 1, "template_id": 2}
_TERRAKUBE_PUSH = {"kind": "terrakube", "organization_id": "org", "workspace_id": "ws"}


def _policy_context(targets: list[dict], *, scheduled: bool = False) -> dict:
    return {
        "ansible_managed": "Ansible managed",
        "item": {"scheduled_only": scheduled},
        "openbao_secrets_domain_approle_names": ["svc-a"],
        "openbao_approle_secret_id_rotate_scheduled_approle_name": "rotator-scheduled",
        "openbao_host_secret_zero_approle_names": ["seed-a"],
        "openbao_roster_router_key_reader_name": "router-reader",
        "openbao_roster_gateway_key_reader_name": "gateway-reader",
        "openbao_kv_mount": "example",
        "openbao_rotate_doppler_token_kv_path": "system/doppler-token",
        "openbao_kv_rotation_targets": targets,
        "openbao_kv_rotation_semaphore_token": {},
        "openbao_kv_rotation_terrakube_token": {},
    }


def _render_source(source: str, context: dict) -> str:
    templar = Templar(loader=DataLoader())
    templar.available_variables = context
    return templar.template(trust_as_template(source))


def _develop_policy_source() -> str:
    result = subprocess.run(
        [
            "git",
            "show",
            f"{DEVELOP_BASELINE}:roles/openbao/templates/approle-secret-id-rotate-policy.hcl.j2",
        ],
        cwd=ROOT,
        capture_output=True,
        check=False,
        text=True,
    )
    if result.returncode == 0:
        assert hashlib.sha256(result.stdout.encode()).hexdigest() == DEVELOP_TEMPLATE_SHA256
        return result.stdout

    # Shallow CI checkouts may not include origin/develop. The new table block
    # is appended at EOF, so use the unchanged template prefix as that baseline.
    source = POLICY.read_text(encoding="utf-8")
    marker = "\n{% set _kv_rotation_write_paths = [] -%}"
    assert marker in source
    baseline = source.split(marker, maxsplit=1)[0] + "\n"
    assert hashlib.sha256(baseline.encode()).hexdigest() == DEVELOP_TEMPLATE_SHA256
    return baseline


def _row(name: str, path: str) -> dict:
    return {
        "name": name,
        "mount": "example",
        "path": path,
        "field": "api_key",
        "secret_in_url": True,
        "generate": {"kind": "random", "length": 40},
        "push": {"kind": "none", "consumer_reads_openbao": True},
        "probe": {
            "url": "https://svc-a.example.invalid/check?token=__VALUE__",
            "method": "GET",
            "headers": {},
            "expect_status": 200,
        },
        "invalidate": {
            "kind": "http",
            "url": "https://svc-a.example.invalid/revoke?token=__OLD__&replacement=__NEW__",
            "method": "POST",
            "headers": {},
            "expect_status": 204,
        },
        "old_dead_status": [401, 403],
    }


def test_empty_kv_table_keeps_develop_policy_render_byte_identical():
    develop_policy = _develop_policy_source()
    for scheduled in (False, True):
        context = _policy_context([], scheduled=scheduled)
        rendered = _render_source(POLICY.read_text(encoding="utf-8"), context)
        baseline = _render_source(develop_policy, context)
        assert rendered == baseline


def test_two_kv_rows_add_only_exact_data_metadata_admin_and_push_token_paths():
    first = _row("svc-a", "apps/svc-a")
    first["push"] = {"kind": "semaphore", "project_id": 1, "template_id": 2}
    second = _row("svc-b", "apps/svc-b")
    second["generate"] = {
        "kind": "vendor_roll",
        "url": "https://svc-b.example.invalid/rotate",
        "method": "POST",
        "headers": {"Authorization": "Bearer __ADMIN_CREDENTIAL__"},
        "value_from": "data.api_key",
        "admin_credential": {
            "mount": "example",
            "path": "system/vendor-admin",
            "field": "token",
        },
    }
    second["push"] = {
        "kind": "terrakube",
        "organization_id": "example",
        "workspace_id": "svc-a",
    }
    context = _policy_context([first, second])
    context["openbao_kv_rotation_semaphore_token"] = {
        "mount": "example",
        "path": "system/semaphore-token",
        "field": "token",
    }
    context["openbao_kv_rotation_terrakube_token"] = {
        "mount": "example",
        "path": "system/terrakube-token",
        "field": "token",
    }

    policy_source = POLICY.read_text(encoding="utf-8")
    rendered = _render_source(policy_source, context)
    expected = {
        "example/data/apps/svc-a": '["read", "create", "update"]',
        "example/metadata/apps/svc-a": '["read"]',
        "example/data/apps/svc-b": '["read", "create", "update"]',
        "example/metadata/apps/svc-b": '["read"]',
        "example/data/system/vendor-admin": '["read"]',
        "example/data/system/semaphore-token": '["read"]',
        "example/data/system/terrakube-token": '["read"]',
    }
    for path, capabilities in expected.items():
        assert f'path "{path}" {{\n  capabilities = {capabilities}\n}}' in rendered

    paths = re.findall(r'(?m)^path "([^"]+)"', rendered)
    baseline_paths = re.findall(
        r'(?m)^path "([^"]+)"', _render_source(_develop_policy_source(), context)
    )
    assert len(paths) == len(set(paths))
    assert set(paths) == set(baseline_paths) | set(expected)
    assert 'path "example/data/*"' not in rendered
    assert 'path "example/metadata/*"' not in rendered


def test_policy_omits_token_stanzas_for_incomplete_mappings():
    semaphore = _row("svc-a", "apps/svc-a")
    semaphore["push"] = {"kind": "semaphore", "project_id": 1, "template_id": 2}
    terrakube = _row("svc-b", "apps/svc-b")
    terrakube["push"] = {
        "kind": "terrakube",
        "organization_id": "example",
        "workspace_id": "svc-a",
    }
    context = _policy_context([semaphore, terrakube])
    context["openbao_kv_rotation_semaphore_token"] = {
        "mount": "example",
        "path": "system/semaphore-token",
    }
    context["openbao_kv_rotation_terrakube_token"] = {
        "mount": "example",
        "path": "system/terrakube-token",
        "field": "",
    }

    rendered = _render_source(POLICY.read_text(encoding="utf-8"), context)
    assert 'path "example/data/system/semaphore-token"' not in rendered
    assert 'path "example/data/system/terrakube-token"' not in rendered


def _run_validation(
    rows: list[dict],
    *,
    semaphore_token: dict | None = None,
    terrakube_token: dict | None = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    for key in (
        "OPENBAO_KV_ROTATION_TARGETS",
        "OPENBAO_KV_ROTATION_SEMAPHORE_TOKEN",
        "OPENBAO_KV_ROTATION_TERRAKUBE_TOKEN",
    ):
        env.pop(key, None)
    env["OPENBAO_KV_ROTATION_TARGETS"] = json.dumps(rows)
    if semaphore_token is not None:
        env["OPENBAO_KV_ROTATION_SEMAPHORE_TOKEN"] = json.dumps(semaphore_token)
    if terrakube_token is not None:
        env["OPENBAO_KV_ROTATION_TERRAKUBE_TOKEN"] = json.dumps(terrakube_token)
    return subprocess.run(
        ["ansible-playbook", "-i", "localhost,", "-c", "local", str(VALIDATION_PLAY)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        check=False,
        text=True,
    )


def test_target_schema_assertions_accept_valid_row_and_reject_bad_rows(subtests):
    valid = _row("svc-a", "apps/svc-a")
    with subtests.test(case="valid target"):
        assert _run_validation([valid]).returncode == 0, "valid target"

    with subtests.test(case="two pushes"):
        assert _run_validation([dict(valid, push=[_SEMAPHORE_PUSH, _TERRAKUBE_PUSH])]).returncode == 0

    with subtests.test(case="invalidation through a job"):
        assert _run_validation([dict(valid, invalidate=_SEMAPHORE_PUSH)]).returncode == 0

    missing_field = dict(valid)
    missing_field.pop("field")
    _assert_invalid_targets(subtests, {
        "missing field": missing_field,
        "unknown generator": dict(valid, generate={"kind": "other"}),
        "empty push list": dict(valid, push=[]),
        "push list with none": dict(valid, push=[{"kind": "none"}, _SEMAPHORE_PUSH]),
        "invalidation without a job": dict(valid, invalidate={"kind": "semaphore", "project_id": 1}),
        "unsafe prefix": dict(valid, generate={"kind": "random", "prefix": "a b"}),
        "skipped old probe": dict(valid, push={"kind": "none"}, invalidate={"kind": "none"}, old_dead_status=[]),
    })
    with subtests.test(case="duplicate name"):
        result = _run_validation([valid, _row("svc-a", "apps/svc-b")])
        output = result.stdout + result.stderr
        assert result.returncode != 0, f"duplicate name: {output}"
        assert "KV rotation target names must be unique" in output, f"duplicate name: {output}"


def _assert_invalid_targets(subtests, cases):
    # The schema task loops over all rows. A failed play alone cannot prove which rows failed.
    rows = [dict(row, name=f"svc-{index}") for index, row in enumerate(cases.values())]
    result = _run_validation(rows)
    output = result.stdout + result.stderr
    for case, row in zip(cases, rows):
        with subtests.test(case=case):
            assert result.returncode != 0, f"{case}: {output}"
            assert f"KV rotation target {row['name']} is invalid." in output, f"{case}: {output}"


def test_basic_auth_validation_accepts_valid_username_and_rejects_bad_cases(subtests):
    valid = _row("svc-a", "apps/svc-a")
    probe = valid["probe"]
    probe.update(url="https://svc-a.example.invalid/check", basic_auth_username="mirror")
    with subtests.test(username="mirror"):
        assert _run_validation([valid]).returncode == 0, "valid basic auth username mirror"

    changes = {
        "empty username": {"basic_auth_username": ""},
        "colon in username": {"basic_auth_username": "mirror:admin"},
        "space in username": {"basic_auth_username": "mirror user"},
        "token in URL": {"url": probe["url"] + "?token=__VALUE__"},
        "lowercase header": {"headers": {"authorization": "Bearer example"}},
        "mixed-case header": {"headers": {"aUtHoRiZaTiOn": "Bearer example"}},
    }
    _assert_invalid_targets(subtests, {case: dict(valid, probe={**probe, **change}) for case, change in changes.items()})


def test_rotation_group_accepts_safe_names_and_rejects_unsafe_names(subtests):
    valid = {**_row("svc-a", "apps/svc-a"), "group": "media"}
    with subtests.test(group="media"):
        assert _run_validation([valid]).returncode == 0, "valid rotation group media"
    _assert_invalid_targets(subtests, {f"group={group!r}": dict(valid, group=group) for group in ("Media", "a/b", "")})
    with subtests.test(case="a single invalid target"):
        _assert_target_rejected({**valid, "group": "Media"})


def _assert_target_rejected(row: dict, **token_refs: dict) -> str:
    result = _run_validation([row], **token_refs)
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert row["name"] in output, output
    return output


def test_target_paths_and_fields_allow_only_safe_segments(subtests):
    valid = _row("svc-a", "apps/svc-a")
    invalid_segments = (
        "",
        "/leading",
        "trailing/",
        "apps//svc-a",
        "apps/../svc-a",
        "apps/*",
        "apps/+",
        "apps/svc a",
    )
    invalid_fields = ("", "api/key", "api key", "api*key", "api+key")
    _assert_invalid_targets(subtests, {
        f"{key}={value!r}": {**valid, key: value}
        for key, values in (("mount", invalid_segments), ("path", invalid_segments), ("field", invalid_fields))
        for value in values
    })


def test_nonempty_push_token_references_must_be_complete_and_safe():
    valid = _row("svc-a", "apps/svc-a")
    semaphore_row = {
        **valid,
        "push": {"kind": "semaphore", "project_id": 1, "template_id": 2},
    }
    terrakube_row = {
        **valid,
        "push": {
            "kind": "terrakube",
            "organization_id": "example",
            "workspace_id": "svc-a",
        },
    }
    invalid_refs = (
        {"mount": "example"},
        {"mount": "example", "path": "system/token"},
        {"mount": "example", "path": "system/../token", "field": "token"},
        {"mount": "example", "path": "system/token", "field": "token/name"},
    )
    for token in invalid_refs:
        _assert_target_rejected(semaphore_row, semaphore_token=token)
        _assert_target_rejected(terrakube_row, terrakube_token=token)


def test_http_invalidation_without_push_requires_consumer_read_contract():
    row = _row("svc-a", "apps/svc-a")
    row["push"] = {"kind": "none"}
    _assert_target_rejected(row)

    row["push"]["consumer_reads_openbao"] = True
    assert _run_validation([row]).returncode == 0


def test_invalidate_none_allows_old_dead_statuses_when_push_retires_value():
    for push in (
        {"kind": "semaphore", "project_id": 1, "template_id": 2},
        {"kind": "terrakube", "organization_id": "org-a", "workspace_id": "workspace-a"},
    ):
        row = {
            **_row("svc-a", "apps/svc-a"),
            "push": push,
            "invalidate": {"kind": "none"},
            "old_dead_status": [401],
        }
        assert _run_validation([row]).returncode == 0

    row = {
        **_row("svc-a", "apps/svc-a"),
        "push": {"kind": "none"},
        "invalidate": {"kind": "none"},
        "old_dead_status": [401],
    }
    _assert_target_rejected(row)


def test_semaphore_ids_must_be_positive_integer_values(subtests):
    row = _row("svc-a", "apps/svc-a")
    push = {"kind": "semaphore", "project_id": 12, "template_id": 34}
    invalid = (
        ("project_id", "not-an-id"),
        ("template_id", "0"),
        ("project_id", 0),
        ("template_id", 1.5),
    )
    _assert_invalid_targets(subtests, {
        f"{key}={value!r}": dict(row, push={**push, key: value}) for key, value in invalid
    })

    for value in (7, "007"):
        with subtests.test(project_id=value):
            valid = dict(row, push=dict(push, project_id=value))
            assert _run_validation([valid]).returncode == 0, f"valid project_id={value!r}"


def test_vendor_roll_requires_admin_credential_placeholder_during_validation():
    row = _row("svc-a", "apps/svc-a")
    row["generate"] = {
        "kind": "vendor_roll",
        "url": "https://api.example.invalid/rotate",
        "method": "POST",
        "headers": {},
        "value_from": "data.api_key",
        "admin_credential": {"mount": "example", "path": "system/admin", "field": "token"},
    }
    _assert_target_rejected(row)

    tasks = yaml.safe_load(ROTATION_TASKS.read_text(encoding="utf-8"))
    runtime_check = _find_task(tasks, "Require a vendor admin credential placeholder")
    assert "__ADMIN_CREDENTIAL__" in runtime_check["ansible.builtin.assert"]["that"][0]


def test_secret_placeholders_in_urls_require_explicit_opt_in():
    row = _row("svc-a", "apps/svc-a")
    row["secret_in_url"] = False
    _assert_target_rejected(row)

    row["probe"]["url"] = "https://api.example.invalid/check"
    row["invalidate"]["url"] = "https://api.example.invalid/revoke"
    assert _run_validation([row]).returncode == 0


def _find_task(tasks: list[dict], name: str) -> dict:
    for task in tasks:
        if task.get("name") == name:
            return task
        for section in ("block", "rescue", "always"):
            nested = task.get(section)
            if isinstance(nested, list):
                try:
                    return _find_task(nested, name)
                except LookupError:
                    pass
    raise LookupError(name)


def _find_rotation_task(name: str) -> dict:
    for task_path in (ROTATION_TASKS, PUSH_TASKS, VERIFY_TASKS):
        try:
            return _find_task(yaml.safe_load(task_path.read_text(encoding="utf-8")), name)
        except LookupError:
            pass
    raise LookupError(name)


def _render_expression(expression: str, context: dict) -> object:
    templar = Templar(loader=DataLoader())
    templar.available_variables = context
    return templar.template(trust_as_template(expression))


def test_probe_basic_auth_uri_arguments_are_omitted_or_use_rotation_values():
    cases = (
        ("Probe the replacement value", "new-secret"),
        ("Probe that the previous value is dead", "old-secret"),
    )
    arguments = ("url_username", "url_password", "force_basic_auth")
    unauthenticated_targets = (
        {"probe": {"url": "https://svc-a.example.invalid/check"}},
        {"probe": {"url": "https://svc-a.example.invalid/check", "basic_auth_username": ""}},
    )

    for task_name, expected_password in cases:
        uri = _find_rotation_task(task_name)["ansible.builtin.uri"]
        assert all(argument in uri for argument in arguments)

        for target in unauthenticated_targets:
            context = {
                "rotate_kv_target": target,
                "rotate_kv_new_value": "new-secret",
                "rotate_kv_old_value": "old-secret",
                "omit": "OMIT",
            }
            for argument in arguments:
                assert _render_expression(uri[argument], context) == "OMIT"

        authenticated_context = {
            "rotate_kv_target": {
                "probe": {
                    "url": "https://svc-a.example.invalid/check",
                    "basic_auth_username": "mirror",
                }
            },
            "rotate_kv_new_value": "new-secret",
            "rotate_kv_old_value": "old-secret",
            "omit": "OMIT",
        }
        assert _render_expression(uri["url_username"], authenticated_context) == "mirror"
        assert _render_expression(uri["url_password"], authenticated_context) == expected_password
        assert (
            str(_render_expression(uri["force_basic_auth"], authenticated_context)).lower()
            == "true"
        )


def _run_basic_auth_probe_tasks(
    task_names: tuple[str, ...], probe_url: str
) -> subprocess.CompletedProcess[str]:
    tasks = yaml.safe_load(VERIFY_TASKS.read_text(encoding="utf-8"))
    playbook = [
        {
            "hosts": "localhost",
            "connection": "local",
            "gather_facts": False,
            "vars": {
                "rotate_kv_target": {
                    "name": "basic-auth",
                    "probe": {
                        "url": probe_url,
                        "method": "GET",
                        "headers": {},
                        "basic_auth_username": "mirror",
                        "expect_status": 200,
                    },
                    "old_dead_status": [401],
                },
                "rotate_kv_new_value": "new-secret",
                "rotate_kv_old_value": "old-secret",
            },
            "tasks": [_find_task(tasks, name) for name in task_names],
        }
    ]
    with tempfile.TemporaryDirectory(dir=VALIDATION_PLAY.parent) as temporary_directory:
        playbook_path = Path(temporary_directory) / "probe.yml"
        playbook_path.write_text(yaml.safe_dump(playbook, sort_keys=False), encoding="utf-8")
        return subprocess.run(
            ["ansible-playbook", "-i", "localhost,", "-c", "local", str(playbook_path)],
            cwd=ROOT,
            capture_output=True,
            check=False,
            text=True,
        )


def test_basic_auth_probes_pass_new_value_and_prove_old_value_dead():
    class BasicAuthHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            accepted_headers = {
                "Basic " + base64.b64encode(f"mirror:{value}".encode()).decode("ascii")
                for value in self.server.accepted_passwords
            }
            if self.headers.get("Authorization") in accepted_headers:
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            self.send_response(401)
            self.send_header("Content-Length", "0")
            self.send_header("WWW-Authenticate", 'Basic realm="rotation-probe"')
            self.end_headers()

        def log_message(self, format, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), BasicAuthHandler)
    server.accepted_passwords = {"new-secret"}
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    probe_url = f"http://127.0.0.1:{server.server_port}/check"
    try:
        successful_probes = _run_basic_auth_probe_tasks(
            (
                "Prepare the new-value probe request",
                "Probe the replacement value",
                "Prepare the old-value probe request",
                "Probe that the previous value is dead",
            ),
            probe_url,
        )
        output = successful_probes.stdout + successful_probes.stderr
        assert successful_probes.returncode == 0, output
        assert "Probe the replacement value" in output
        assert "Probe that the previous value is dead" in output

        server.accepted_passwords.add("old-secret")
        old_value_still_works = _run_basic_auth_probe_tasks(
            ("Prepare the old-value probe request", "Probe that the previous value is dead"),
            probe_url,
        )
        output = old_value_still_works.stdout + old_value_still_works.stderr
        assert old_value_still_works.returncode != 0, output
        assert "Probe that the previous value is dead" in output
    finally:
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=5)


def test_body_builders_allow_missing_optional_bodies_and_uri_omits_them():
    cases = (
        (
            "Prepare the vendor roll request",
            "rotate_kv_vendor_body",
            "Request a vendor-rolled replacement",
        ),
        (
            "Prepare the new-value probe request",
            "rotate_kv_new_probe_body",
            "Probe the replacement value",
        ),
        (
            "Prepare the invalidation request body",
            "rotate_kv_invalidate_body",
            "Invalidate the previous value",
        ),
        (
            "Prepare the old-value probe request",
            "rotate_kv_old_probe_body",
            "Probe that the previous value is dead",
        ),
    )
    context = {
        "rotate_kv_target": {
            "generate": {
                "kind": "vendor_roll",
                "url": "https://api.example.invalid/roll",
                "headers": {},
            },
            "probe": {"url": "https://api.example.invalid/probe", "headers": {}},
            "invalidate": {
                "kind": "http",
                "url": "https://api.example.invalid/revoke",
                "headers": {},
            },
        },
        "rotate_kv_admin_credential": "admin-token",
        "rotate_kv_new_value": "new-token",
        "rotate_kv_old_value": "old-token",
        "omit": "OMIT",
    }
    for prep_name, result_key, request_name in cases:
        prep = _find_rotation_task(prep_name)
        built = _render_expression(prep["ansible.builtin.set_fact"][result_key], context)
        built_body = yaml.safe_load(built) if isinstance(built, str) else built
        assert built_body == {}
        request = _find_rotation_task(request_name)
        omitted = _render_expression(request["ansible.builtin.uri"]["body"], context)
        assert omitted == "OMIT"


def test_random_value_carries_the_declared_prefix():
    task = _find_rotation_task("Generate a random KV replacement")
    target = {"generate": {"kind": "random", "length": 20, "prefix": "sk-"}}
    value = _render_expression(
        task["ansible.builtin.set_fact"]["rotate_kv_new_value"], {"rotate_kv_target": target}
    )
    assert re.fullmatch(r"sk-[A-Za-z0-9]{20}", value)


def test_secret_values_are_url_encoded_at_each_url_substitution():
    context = {
        "rotate_kv_target": {
            "generate": {
                "url": "https://api.example.invalid/roll?token=__ADMIN_CREDENTIAL__"
            },
            "probe": {"url": "https://api.example.invalid/check?token=__VALUE__"},
            "invalidate": {
                "url": "https://api.example.invalid/revoke?old=__OLD__&new=__NEW__"
            },
        },
        "rotate_kv_admin_credential": "a+b&c",
        "rotate_kv_new_value": "a+b&c",
        "rotate_kv_old_value": "a+b&c",
    }
    cases = (
        ("Prepare the vendor roll request", "rotate_kv_vendor_url"),
        ("Probe the replacement value", "url"),
        ("Invalidate the previous value", "url"),
        ("Probe that the previous value is dead", "url"),
    )
    for task_name, key in cases:
        task = _find_rotation_task(task_name)
        expression = (
            task["ansible.builtin.set_fact"][key]
            if "ansible.builtin.set_fact" in task
            else task["ansible.builtin.uri"][key]
        )
        rendered = _render_expression(expression, context)
        assert "a%2Bb%26c" in rendered, rendered
        assert "a+b&c" not in rendered, rendered


def test_push_poll_retries_are_timeout_divided_by_the_shared_delay():
    tasks = yaml.safe_load(PUSH_TASKS.read_text(encoding="utf-8"))
    assert tasks[0]["vars"]["rotate_kv_push_poll_delay_sec"] == 5
    context = {
        "rotate_kv_push_poll_delay_sec": 5,
        "openbao_kv_rotation_push_timeout_sec": 1500,
    }
    for task_name in (
        "Wait for the Semaphore task to finish",
        "Wait for the Terrakube job to finish",
    ):
        task = _find_task(tasks, task_name)
        retries = _render_expression(task["retries"], context)
        delay = _render_expression(task["delay"], context)
        assert int(retries) == 300
        assert int(delay) == 5


def _run_batched_push_and_verify_tasks(
    template_ids: tuple[int | list[int], ...], task_status: str, invalidate: dict | None = None
) -> tuple[subprocess.CompletedProcess[str], list[tuple[str, str, bytes]]]:
    class RotationHandler(BaseHTTPRequestHandler):
        def _reply(self, status: int, body: dict | None = None):
            payload = json.dumps(body or {}).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            self.server.requests.append(("GET", self.path, b""))
            if self.path == "/v1/secret/data/token":
                self._reply(200, {"data": {"data": {"token": "test-api-token"}}})
            elif self.path.startswith("/api/project/1/tasks/"):
                self._reply(200, {"status": self.server.task_status})
            elif self.path.startswith("/probe?"):
                query = self.path.split("?", maxsplit=1)[1]
                status = 401 if "token=old-" in query else 200
                self._reply(status)
            else:
                self._reply(404)

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            self.server.requests.append(("POST", self.path, body))
            if self.path == "/api/project/1/tasks":
                self._reply(201, {"id": len(self.server.requests)})
            elif self.path.startswith("/invalidate") or self.path == "/page":
                self._reply(204)
            else:
                self._reply(404)

        def log_message(self, format, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), RotationHandler)
    server.requests = []
    server.task_status = task_status
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"
    targets = []
    written_targets = []
    for index, template_id in enumerate(template_ids):
        name = f"svc-{index + 1}"
        row = _row(name, f"apps/{name}")
        row["push"] = [
            {"kind": "semaphore", "project_id": 1, "template_id": push_id}
            for push_id in (template_id if isinstance(template_id, list) else [template_id])
        ]
        row["probe"]["url"] = f"{base_url}/probe?token=__VALUE__"
        row["invalidate"]["url"] = f"{base_url}/invalidate?old=__OLD__&new=__NEW__"
        row["invalidate"] = invalidate or row["invalidate"]
        targets.append(row)
        written_targets.append(
            {
                "name": name,
                "pushes": row["push"],
                "old_value": f"old-{name}",
                "new_value": f"new-{name}",
            }
        )

    playbook = [
        {
            "hosts": "localhost",
            "connection": "local",
            "gather_facts": False,
            "vars": {
                "rotate_bao_addr": base_url,
                "rotate_login": {"json": {"auth": {"client_token": "openbao-token"}}},
                "openbao_kv_rotation_semaphore_token": {
                    "mount": "secret",
                    "path": "token",
                    "field": "token",
                },
                "openbao_kv_rotation_push_timeout_sec": 10,
                "openbao_kv_rotation_ntfy_url": f"{base_url}/page",
                "rotate_kv_written_targets": written_targets,
                "rotate_succeeded_kv_pushes": [],
                "rotate_failed_kv_targets": [],
                "openbao_kv_rotation_targets": targets,
                "ansible_check_mode": False,
            },
            "tasks": [
                {
                    "name": "Push each distinct test configuration",
                    "ansible.builtin.include_tasks": str(PUSH_TASKS),
                    "loop": PUSH_LOOP,
                    "loop_control": {"loop_var": "rotate_kv_push_config"},
                    "no_log": True,
                },
                {
                    "name": "Verify each test row",
                    "ansible.builtin.include_tasks": str(VERIFY_TASKS),
                    "loop": "{{ rotate_kv_written_targets }}",
                    "loop_control": {"loop_var": "rotate_kv_written_target"},
                    "vars": {
                        "rotate_kv_target": (
                            "{{ openbao_kv_rotation_targets"
                            " | selectattr('name', 'equalto', rotate_kv_written_target.name) | first }}"
                        ),
                        "rotate_kv_old_value": "{{ rotate_kv_written_target.old_value }}",
                        "rotate_kv_new_value": "{{ rotate_kv_written_target.new_value }}",
                    },
                    "no_log": True,
                },
                {"name": "Show failed test rows", "ansible.builtin.debug": {"var": "rotate_failed_kv_targets"}},
            ],
        }
    ]
    env = os.environ.copy()
    env["SEMAPHORE_URL"] = base_url
    try:
        with tempfile.TemporaryDirectory(dir=VALIDATION_PLAY.parent) as temporary_directory:
            playbook_path = Path(temporary_directory) / "batched-rotation.yml"
            playbook_path.write_text(yaml.safe_dump(playbook, sort_keys=False), encoding="utf-8")
            result = subprocess.run(
                ["ansible-playbook", "-i", "localhost,", "-c", "local", str(playbook_path)],
                cwd=ROOT,
                env=env,
                capture_output=True,
                check=False,
                text=True,
            )
        return result, server.requests
    finally:
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=5)


def test_batched_semaphore_push_starts_once_before_each_row_is_verified():
    result, requests = _run_batched_push_and_verify_tasks((2, 2), "success")
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    starts = [request for request in requests if request[:2] == ("POST", "/api/project/1/tasks")]
    assert len(starts) == 1, requests
    probe_requests = [request for request in requests if request[1].startswith("/probe?")]
    assert len(probe_requests) == 4, requests
    assert sum("token=new-" in request[1] for request in probe_requests) == 2, requests
    assert sum("token=old-" in request[1] for request in probe_requests) == 2, requests
    assert requests.index(starts[0]) < requests.index(probe_requests[0]), requests


def test_batched_semaphore_push_splits_different_template_ids():
    result, requests = _run_batched_push_and_verify_tasks((2, 3), "success")
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    starts = [request for request in requests if request[:2] == ("POST", "/api/project/1/tasks")]
    assert len(starts) == 2, requests
    assert {json.loads(body)["template_id"] for _method, _path, body in starts} == {2, 3}


def test_row_with_two_pushes_is_verified_after_both():
    result, requests = _run_batched_push_and_verify_tasks(([2, 3], 2), "success")
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    starts = [request for request in requests if request[:2] == ("POST", "/api/project/1/tasks")]
    assert [json.loads(body)["template_id"] for _method, _path, body in starts] == [2, 3]
    probe_requests = [request for request in requests if request[1].startswith("/probe?")]
    assert len(probe_requests) == 4, requests
    assert requests.index(starts[1]) < requests.index(probe_requests[0]), requests


def _started_templates(requests):
    return [json.loads(body)["template_id"] for method, path, body in requests if path == "/api/project/1/tasks"]


def test_first_pushes_of_all_rows_run_before_a_shared_later_push():
    result, requests = _run_batched_push_and_verify_tasks((9, [2, 9], [3, 9]), "success")
    assert result.returncode == 0, result.stdout + result.stderr
    assert _started_templates(requests) == [2, 3, 9]


def test_failed_push_stops_the_later_pushes_of_its_row():
    result, requests = _run_batched_push_and_verify_tasks(([2, 3],), "error")
    assert result.returncode == 0, result.stdout + result.stderr
    assert _started_templates(requests) == [2]


def test_semaphore_invalidation_runs_between_the_two_probes():
    invalidate = {"kind": "semaphore", "project_id": 1, "template_id": 5}
    result, requests = _run_batched_push_and_verify_tasks((2,), "success", invalidate)
    assert result.returncode == 0, result.stdout + result.stderr
    steps = [
        path if path.startswith("/probe") else json.loads(body)["template_id"]
        for method, path, body in requests
        if path.startswith("/probe") or method == "POST"
    ]
    assert steps == [2, "/probe?token=new-svc-1", 5, "/probe?token=old-svc-1"]


def test_failed_shared_push_records_every_row_and_skips_invalidation_and_probes():
    result, requests = _run_batched_push_and_verify_tasks((2, 2), "error")
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "svc-1" in output and "svc-2" in output, output
    assert not any(request[1].startswith("/invalidate") for request in requests), requests
    assert not any(request[1].startswith("/probe?") for request in requests), requests
    pages = [request for request in requests if request[:2] == ("POST", "/page")]
    assert len(pages) == 1, requests
    assert b"svc-1" in pages[0][2] and b"svc-2" in pages[0][2], pages


def test_due_selection_jinja_handles_age_forcing_and_all():
    tasks = yaml.safe_load(ROTATION_TASKS.read_text(encoding="utf-8"))
    due_task = next(
        task for task in tasks[0]["block"]
        if task.get("name") == "Decide whether the KV target is due"
    )
    expression = due_task["ansible.builtin.set_fact"]["rotate_kv_target_is_due"]

    for age_seconds, selected, expected in (
        (2_592_000, [], True),
        (2_591_999, ["svc-a"], True),
        (0, ["all"], True),
        (2_591_999, [], False),
    ):
        templar = Templar(loader=DataLoader())
        templar.available_variables = {
            "rotate_kv_targets_normalized": selected,
            "rotate_kv_target": {"name": "svc-a"},
            "rotate_kv_groups_normalized": [],
            "rotate_kv_target_age_seconds": age_seconds,
            "openbao_rotation_target_days": 30,
        }
        result = templar.template(trust_as_template(expression))
        assert str(result).lower() == str(expected).lower()

    grouped_cases = (
        ({"name": "svc-a", "group": "media"}, [], [], 2_592_000, False),
        ({"name": "svc-a", "group": "media"}, [], ["media"], 2_592_000, True),
        ({"name": "svc-a"}, [], ["media"], 2_592_000, False),
        ({"name": "svc-a", "group": "media"}, ["svc-a"], ["media"], 0, True),
    )
    for target, selected, groups, age_seconds, expected in grouped_cases:
        context = {
            "rotate_kv_targets_normalized": selected,
            "rotate_kv_target": target,
            "rotate_kv_groups_normalized": groups,
            "rotate_kv_target_age_seconds": age_seconds,
            "openbao_rotation_target_days": 30,
        }
        result = _render_expression(expression, context)
        assert str(result).lower() == str(expected).lower()


def _render_secret_age(dashboard_url: str, slack_member_id: str = "") -> str:
    templar = Templar(loader=DataLoader())
    templar.available_variables = {
        "ansible_managed": "Ansible managed",
        "openbao_secret_age_schedule": "*-*-* 06:05:00 UTC",
        "openbao_secret_age_target_days": 30,
        "openbao_secret_age_warn_days": 40,
        "openbao_secret_age_max_days": 47,
        "openbao_api_port": 8200,
        "openbao_secret_age_report_path": "/var/log/openbao/secret-age.json",
        "openbao_secret_age_ntfy_url": "https://ntfy.example.invalid/secrets-security",
        "openbao_secret_age_healthcheck_url": "",
        "openbao_secret_age_dashboard_url": dashboard_url,
        "openbao_secret_age_slack_member_id": slack_member_id,
        "openbao_kv_mounts": [{"path": "example", "age_audit": True}],
        "openbao_absent_stderr_marker": "example marker",
        "openbao_approles": [],
        "openbao_group": "openbao",
        "openbao_audit_log_dir": "/var/log/openbao",
    }
    return templar.template(trust_as_template(AGE_TEMPLATE.read_text(encoding="utf-8")))


def test_secret_age_warn_threshold_and_optional_dashboard_render():
    without_dashboard = _render_secret_age("")
    assert "WARN_DAYS=40" in without_dashboard
    assert "Due soon, rotation should have run" in without_dashboard
    assert "https://dashboard.example.invalid" not in without_dashboard

    with_dashboard = _render_secret_age("https://dashboard.example.invalid/secret-age")
    assert "https://dashboard.example.invalid/secret-age" in with_dashboard

    with_mention = _render_secret_age("", "svc-a")
    assert 'SLACK_MEMBER_ID="svc-a"' in with_mention
    assert 'body="<@${SLACK_MEMBER_ID}> ${body}"' in with_mention


POLICY_ASSERTIONS = ROOT / "roles/openbao/tasks/init/08-policy-declaration-assertions.yml"
RBAC_TASKS = ROOT / "roles/openbao/tasks/init/08-rbac-policies.yml"


def _policy_render_guard_passes(targets: object) -> bool:
    guard = _find_task(
        yaml.safe_load(POLICY_ASSERTIONS.read_text(encoding="utf-8")),
        "Assert every KV rotation target renders only exact policy paths",
    )
    context = {name: trust_as_template(value) for name, value in guard["vars"].items()}
    context["openbao_kv_rotation_targets"] = targets
    return all(
        _render_expression("{{ " + condition + " }}", context)
        for condition in guard["ansible.builtin.assert"]["that"]
    )


def test_role_refuses_unsafe_kv_target_paths_before_any_policy_render():
    vendor = _row("svc-b-key", "svc-b/main")
    vendor["generate"] = {
        "kind": "vendor_roll",
        "admin_credential": {"mount": "example", "path": "svc-b/admin", "field": "key"},
    }
    assert _policy_render_guard_passes([])
    assert _policy_render_guard_passes([_row("svc-a-key", "svc-a/main"), vendor])

    for mount, path in (("example", "*"), ("example", ".."), ("example", "svc-a/../x"),
                        ("example", "svc-a/*"), ("*", "svc-a/main"), ("example", "+/main"),
                        ("example", "")):
        bad = {**_row("svc-a-key", "svc-a/main"), "mount": mount, "path": path}
        assert not _policy_render_guard_passes([bad]), (mount, path)

    for admin in ({"mount": "example", "path": "*"}, {"mount": "..", "path": "svc-b/admin"}, {}):
        bad = {**vendor, "generate": {**vendor["generate"], "admin_credential": admin}}
        assert not _policy_render_guard_passes([bad]), admin

    assert not _policy_render_guard_passes("not-a-list")
    assert not _policy_render_guard_passes({"mount": "example"})

    # The guard file is imported first, ahead of every render and write task.
    first = yaml.safe_load(RBAC_TASKS.read_text(encoding="utf-8"))[0]
    assert first["ansible.builtin.import_tasks"] == "init/08-policy-declaration-assertions.yml"


def test_kv_target_age_parses_nanosecond_updated_time():
    tasks = yaml.safe_load(ROTATION_TASKS.read_text(encoding="utf-8"))
    block = tasks[0]["block"]
    task = next(t for t in block if t.get("name") == "Compute KV target age")
    expression = task["ansible.builtin.set_fact"]["rotate_kv_target_age_seconds"]
    context = {
        "rotate_kv_target": {"mount": "secret", "path": "app/main"},
        # OpenBao KV metadata carries nanoseconds; strptime %f takes at most six digits.
        "rotate_kv_metadata_updated_time_by_path": {"secret/app/main": "2000-01-01T00:00:00.085750621Z"},
    }
    age = int(_render_source(expression, context))
    assert age > 0
