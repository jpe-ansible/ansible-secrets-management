"""The development server enforces KV config and metadata bounds."""

from openbao_reconcile_bounds_helpers import (
    _render, _templar, _trust, render_defaults, rendered_defaults, RECONCILE, TEMPLATES
)
from _ports import loopback_port
import contextlib
import json
import os
import pytest
import shutil
import subprocess
import time
import urllib.error
import urllib.request

def _request(base, token, method, path, body=None):
    headers = {"X-Vault-Token": token}
    if body is not None:
        headers["Content-Type"] = (
            "application/merge-patch+json" if method == "PATCH" else "application/json"
        )
    request = urllib.request.Request(
        f"{base}/v1/{path}",
        data=None if body is None else json.dumps(body).encode(),
        method=method,
        headers=headers,
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()

@contextlib.contextmanager
def _dev_server(binary):
    port = loopback_port()
    base = f"http://127.0.0.1:{port}"
    server = subprocess.Popen(
        [
            binary,
            "server",
            "-dev",
            "-dev-root-token-id=root",
            "-dev-no-store-token",
            f"-dev-listen-address=127.0.0.1:{port}",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(60):
            try:
                if _request(base, "root", "GET", "sys/health")[0] == 200:
                    break
            except OSError:
                pass
            time.sleep(0.5)
        else:
            pytest.fail("the bao dev server did not become healthy")
        yield base
    finally:
        server.terminate()
        server.wait(timeout=30)


@pytest.mark.parametrize(
    "rendered_defaults", [{"agents": {"docs-updater": {}}}], indirect=True,
)
def test_dev_server_enforces_config_and_metadata_parameter_bounds(
    rendered_defaults,
):
    binary = shutil.which("bao")
    assert binary, "the bao binary must be on PATH for the local dev-server ACL check"
    values, _approles, _policies = rendered_defaults
    mount = values["openbao_config_mount"]
    declared_max_versions = str(values["openbao_config_mount_max_versions"])
    with _dev_server(binary) as base:
        status, body = _request(
            base,
            "root",
            "POST",
            f"sys/mounts/{mount}",
            {"type": "kv", "options": {"version": "2"}},
        )
        assert status == 204, body

        policy = _render(RECONCILE, values)
        policy_name = values["openbao_reconcile_policy_name"]
        status, body = _request(
            base,
            "root",
            "PUT",
            f"sys/policies/acl/{policy_name}",
            {"policy": policy},
        )
        assert status == 204, body
        status, body = _request(
            base,
            "root",
            "POST",
            "auth/token/create",
            {"policies": [policy_name]},
        )
        assert status == 200, body
        token = json.loads(body)["auth"]["client_token"]

        status, body = _request(
            base, "root", "POST", "sys/auth/approle", {"type": "approle"},
        )
        assert status == 204, body
        role_path = "auth/approle/role/docs-updater"
        status, body = _request(
            base, "root", "POST", role_path,
            {"token_policies": ["docs-updater", "other"]},
        )
        assert status == 204, body
        # Both the root and field write rules retain their required parameters.
        assert _request(base, token, "GET", role_path)[0] == 403
        assert _request(base, token, "GET", f"{role_path}/policies")[0] == 403
        read = subprocess.run(
            [binary, "read", "-format=json", f"{role_path}/policies",
             "token_policies=docs-updater"],
            env={**os.environ, "BAO_ADDR": base, "BAO_TOKEN": token},
            capture_output=True, text=True, check=False,
        )
        assert read.returncode == 0, read.stderr
        assert json.loads(read.stdout)["data"]["token_policies"] == ["docs-updater", "other"]
        for forbidden in ("other", "docs-updater,other"):
            assert _request(
                base, token, "POST", f"{role_path}/policies",
                {"token_policies": forbidden},
            )[0] == 403
        assert _request(
            base, token, "POST", f"{role_path}/policies",
            {"token_policies": "docs-updater"},
        )[0] == 204

        managed = {
            name: {
                key: value for key, value in sent.items()
                if value and not key.startswith("declared_")
            }
            for name, sent in values["openbao_approle_cli_parameters"].items()
            if f'path "auth/approle/role/{name}" {{\n  capabilities = ["create"' in policy
        }
        assert any("," in sent["token_policies"] for sent in managed.values())
        for name, sent in managed.items():
            for path, data in (
                (name, sent),
                (f"{name}/policies", {"token_policies": sent["token_policies"]}),
            ):
                status, body = _request(base, token, "POST", f"auth/approle/role/{path}", data)
                assert status == 204, (path, body)

        path = f"{mount}/config"
        assert _request(base, token, "POST", path, {"max_versions": "1"})[0] == 403
        assert (
            _request(
                base,
                token,
                "POST",
                path,
                {"max_versions": declared_max_versions},
            )[0]
            == 204
        )

        rotation_exempt = _templar(_trust(values)).template(
            _trust(values["openbao_rotation_exempt"])
        )
        metadata_mount, metadata_key = rotation_exempt[0].split(":", 1)
        metadata_path = f"{metadata_mount}/metadata/{metadata_key}"
        status, body = _request(
            base,
            "root",
            "POST",
            f"{metadata_mount}/data/{metadata_key}",
            {"data": {"fixture": "value"}},
        )
        assert status in (200, 204), body

        for forbidden in (
            {"max_versions": 3},
            {"delete_version_after": "24h"},
        ):
            status, body = _request(
                base, token, "PATCH", metadata_path, forbidden
            )
            assert status == 403, (forbidden, status, body)

        status, body = _request(
            base,
            token,
            "PATCH",
            metadata_path,
            {"custom_metadata": {"fixture": "allowed"}},
        )
        assert status in (200, 204), body


def test_dev_server_pins_a_repository_write_role_and_its_policy(monkeypatch):
    binary = shutil.which("bao")
    assert binary, "the bao binary must be on PATH for the local dev-server ACL check"
    monkeypatch.setenv("OPENBAO_GITHUB_OPENHANDS_APP_ID", "12345")
    monkeypatch.setenv("OPENBAO_GITHUB_OPENHANDS_WRITE_ORGS", "ExampleOrg/fixture")
    monkeypatch.setenv(
        "OPENBAO_GITHUB_OPENHANDS_WRITE_WORKFLOWS",
        "example-org/shared/.github/workflows/write.yml",
    )
    values, _approles, policies = render_defaults(monkeypatch, {"agents": {}})
    name = "openhands-write-exampleorg-fixture"
    role = next(
        item for item in _templar(_trust(values)).template(
            _trust("{{ openbao_github_write_oidc_roles }}"))
        if item["name"] == name
    )
    declared = next(item for item in policies if item["name"] == name)
    text = _render(TEMPLATES / declared["template"], dict(values, item=declared)).strip() + "\n"
    path = f"auth/{values['openbao_github_oidc_auth_path']}/role/{name}"
    payload = {
        "role_type": "jwt", "user_claim": "job_workflow_ref",
        "bound_audiences": [
            f"https://github.com/{owner}" for owner in role["bound_claims"]["repository_owner"]],
        "bound_claims": role["bound_claims"], "bound_claims_type": "glob",
        "token_policies": name, "token_no_default_policy": True, "token_type": "batch",
        "token_ttl": values["openbao_github_openhands_write_token_ttl"],
        "token_max_ttl": values["openbao_github_openhands_write_token_max_ttl"],
    }
    with _dev_server(binary) as base:
        reconcile = values["openbao_reconcile_policy_name"]
        for method, target, body in (
            ("POST", f"sys/auth/{values['openbao_github_oidc_auth_path']}", {"type": "jwt"}),
            ("PUT", f"sys/policies/acl/{reconcile}", {"policy": _render(RECONCILE, values)}),
        ):
            status, answer = _request(base, "root", method, target, body)
            assert status == 204, answer
        status, answer = _request(
            base, "root", "POST", "auth/token/create", {"policies": [reconcile]})
        assert status == 200, answer
        token = json.loads(answer)["auth"]["client_token"]

        acl = f"sys/policies/acl/{name}"
        assert _request(base, token, "PUT", acl, {"policy": text + "# more\n"})[0] == 403
        assert _request(base, token, "PUT", acl, {"policy": text})[0] == 204
        claims = role["bound_claims"]
        for changed in (
            {"bound_claims": {**claims, "repository": "ExampleOrg/other"}},
            {"bound_claims": {key: claims[key] for key in claims if key != "repository"}},
            {"bound_claims": {**claims, "job_workflow_ref": ["*"]}},
            {"token_ttl": "8760h"}, {"token_type": "service"}, {"user_claim": "sub"},
            {"bound_audiences": ["https://github.com/other"]}, {"token_period": "24h"},
        ):
            assert _request(base, token, "POST", path, {**payload, **changed})[0] == 403, changed
        status, answer = _request(base, token, "POST", path, payload)
        assert status in (200, 204), answer
