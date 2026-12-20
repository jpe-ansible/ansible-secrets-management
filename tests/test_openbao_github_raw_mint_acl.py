"""Owner-neutral raw token grants are constrained by real OpenBao ACLs."""

import base64
import json
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
import yaml
from jinja2 import Environment, FileSystemLoader

from _ports import loopback_port

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "roles" / "openbao" / "templates"
DEFAULTS = yaml.safe_load(
    (ROOT / "roles" / "openbao" / "defaults" / "main" / "03-github-engine.yml")
    .read_text(encoding="utf-8")
)
READ = DEFAULTS["openbao_github_read_permissions"]
REPO_CREATE = DEFAULTS["openbao_github_repo_create_permissions"]
WRITE = {"contents": "write", "pull_requests": "write"}
TELEMETRY = {
    "actions": "read",
    "checks": "read",
    "metadata": "read",
    "pull_requests": "read",
    "statuses": "read",
}
POLICIES = {
    "github-read": "github-read-policy.hcl.j2",
    "github-mint": "github-mint-policy.hcl.j2",
    "github-write": "github-write-policy.hcl.j2",
    "github-repo-create": "github-repo-create-policy.hcl.j2",
    "github-org-admin": "github-org-admin-policy.hcl.j2",
    "github-admin": "github-admin-policy.hcl.j2",
    "github-exporter": "github-exporter-policy.hcl.j2",
    "openhands-write-repo-12345": "openhands-repo-policy.hcl.j2",
}
EXPORTER_SETS = [
    {"mount": "github-admin", "name": "exporter-dryvist", "tier": "exporter"},
]
LEGACY_SETS = [
    {"mount": "github", "name": "read-legacy-a-all", "tier": "read"},
    {"mount": "github", "name": "read-legacy-b-all", "tier": "read"},
    {"mount": "github-admin", "name": "repo-create-legacy", "tier": "repo-create"},
    {"mount": "github-admin", "name": "full-automation-legacy", "tier": "admin"},
    {"mount": "github-admin", "name": "dryvist-org-admin", "tier": "org-admin"},
]


def _render_policies(personal_installation_id=""):
    environment = Environment(loader=FileSystemLoader(TEMPLATES))
    environment.filters["comment"] = lambda value: "# " + str(value)
    values = {
        "ansible_managed": "managed",
        "openbao_github_mount": "github-admin",
        "openbao_github_everyday_mount": "github",
        "openbao_github_personal_mount": "github-personal",
        "openbao_github_personal_installation_id": personal_installation_id,
        "openbao_kv_mount": "secret",
        "openbao_github_permission_sets": LEGACY_SETS,
        "openbao_github_read_permissions": READ,
        "openbao_github_personal_read_permissions": DEFAULTS[
            "openbao_github_personal_read_permissions"
        ],
        "openbao_github_repo_create_permissions": REPO_CREATE,
        "openbao_github_org_admin_permissions": DEFAULTS[
            "openbao_github_org_admin_permissions"
        ],
        "openbao_github_telemetry_permissions": DEFAULTS[
            "openbao_github_telemetry_permissions"
        ],
        "openbao_github_openhands_write_permissions": DEFAULTS[
            "openbao_github_write_permission_profiles"
        ]["openhands-write"],
        "item": {"org": "ExampleOrg", "repo": "fixture-repo"},
    }
    return {
        policy: environment.get_template(template).render(
            **{
                **values,
                "openbao_github_permission_sets": (
                    EXPORTER_SETS if policy == "github-exporter" else LEGACY_SETS
                ),
            }
        )
        for policy, template in POLICIES.items()
    }


def _stanzas(policy):
    return {
        path: body
        for path, body in re.findall(r'(?ms)^path "([^"]+)" \{\n(.*?)^\}', policy)
    }


def _raw(policy, path):
    return _stanzas(policy)[path]


def _hcl_map(values):
    fields = ", ".join(f'"{key}" = "{value}"' for key, value in sorted(values.items()))
    return f'"permissions" = [{{ {fields} }}]'


def _assert_installation_id_denied(stanza):
    assert re.search(
        r'denied_parameters\s*=\s*\{\s*"installation_id"\s*=\s*\[\s*\]\s*\}',
        stanza,
    )
    assert '"installation_id"' not in stanza.split("denied_parameters", 1)[0]


def _call(base, token, method, path, body=None):
    request = urllib.request.Request(
        f"{base}/v1/{path}",
        data=None if body is None else json.dumps(body).encode(),
        method=method,
        headers={"X-Vault-Token": token},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


@pytest.fixture(scope="module")
def raw_server():
    binary = shutil.which("bao")
    assert binary, "the bao binary must be on PATH: this test runs a real OpenBao dev server"
    port = loopback_port()
    base = f"http://127.0.0.1:{port}"
    server = subprocess.Popen(
        [binary, "server", "-dev", "-dev-root-token-id=root", "-dev-no-store-token", f"-dev-listen-address=127.0.0.1:{port}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(60):
            try:
                if _call(base, "root", "GET", "sys/health")[0] == 200:
                    break
            except OSError:
                pass
            time.sleep(0.5)
        else:
            pytest.fail("the bao dev server did not become healthy")

        for mount in ("github", "github-admin"):
            status, body = _call(
                base,
                "root",
                "POST",
                f"sys/mounts/{mount}",
                {"type": "kv", "options": {"version": "1"}},
            )
            assert status == 204, body

        yield base
    finally:
        server.terminate()
        server.wait(timeout=30)


@pytest.fixture(scope="module")
def minter(raw_server):
    base = raw_server
    policies = _render_policies()
    tokens = {}
    for name, policy in policies.items():
        status, body = _call(
            base, "root", "PUT", f"sys/policies/acl/{name}", {"policy": policy},
        )
        assert status == 204, (name, body)
        status, body = _call(
            base, "root", "POST", "auth/token/create", {"policies": [name]},
        )
        assert status == 200, (name, body)
        tokens[name] = json.loads(body)["auth"]["client_token"]

    status, body = _call(
        base, "root", "POST", "auth/token/create",
        {"policies": ["github-org-admin", "github-repo-create"]},
    )
    assert status == 200, body
    tokens["github-org-admin+github-repo-create"] = json.loads(body)["auth"]["client_token"]
    return lambda policy, method, path, body=None: _call(base, tokens[policy], method, path, body)


def test_repository_jwt_login_mint_and_self_revoke(raw_server, tmp_path):
    from test_openbao_github_openhands_write import _defaults, _repo_values, render_value, TASKS

    base = raw_server
    values = _repo_values(_defaults("05f-openhands-repositories.yml")["openbao_github_openhands_repo_allowlist"])
    role = render_value(values, "{{ openbao_github_openhands_repo_roles }}")[0]
    write = yaml.safe_load((TASKS.parent / "reconcile-openhands-repo-oidc.yml").read_text())[1]
    values.update(write["vars"], openbao_github_openhands_repo_role=role)
    payload = json.loads(render_value(values, write["ansible.builtin.command"]["stdin"]))
    environment = Environment(loader=FileSystemLoader(TEMPLATES))
    environment.filters["comment"] = lambda value: "# " + str(value)
    policy = environment.get_template(role["template"]).render(
        ansible_managed="local fixture", item=role, openbao_github_everyday_mount="github",
    )
    assert set(_stanzas(policy)) == {"github/token", "auth/token/revoke-self"}
    assert _stanzas(policy)["auth/token/revoke-self"].strip() == 'capabilities = ["update"]'

    # OpenSSL supplies ephemeral local signing keys; no GitHub identity or token is used.
    key = tmp_path / "jwt-test.pem"
    subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048", "-out", str(key)],
                   check=True, capture_output=True)
    public = subprocess.run(["openssl", "pkey", "-in", str(key), "-pubout"],
                            check=True, capture_output=True).stdout.decode()
    assert _call(base, "root", "POST", "sys/auth/repo-jwt", {"type": "jwt"})[0] == 204
    status, body = _call(base, "root", "POST", "auth/repo-jwt/config", {
        "jwt_validation_pubkeys": [public], "bound_issuer": "local-fixture", "jwt_supported_algs": ["RS256"],
    })
    assert status == 204, body

    def login(changes=None):
        now = int(time.time())
        claims = {
            **payload["bound_claims"], "job_workflow_ref": payload["bound_claims"]["job_workflow_ref"][0],
            "iss": "local-fixture", "aud": payload["bound_audiences"][0], "iat": now, "exp": now + 60,
            **(changes or {}),
        }
        segments = [base64.urlsafe_b64encode(json.dumps(part).encode()).rstrip(b"=")
                    for part in ({"alg": "RS256", "typ": "JWT"}, claims)]
        message = b".".join(segments)
        signature = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(key)],
                                   input=message, check=True, capture_output=True).stdout
        signed = (message + b"." + base64.urlsafe_b64encode(signature).rstrip(b"=")).decode()
        return _call(base, "", "POST", "auth/repo-jwt/login", {"role": role["name"], "jwt": signed})

    mint = {"org_name": role["org"], "repositories": role["repo"],
            "permissions": DEFAULTS["openbao_github_write_permission_profiles"]["openhands-write"]}
    # Prove why both changes are necessary using role-generated tokens.
    for token_type, self_revoke, expected in (("batch", True, 400), ("service", False, 403), ("service", True, 204)):
        installed = policy if self_revoke else policy.split('# The role omits the default policy')[0]
        assert _call(base, "root", "PUT", f"sys/policies/acl/{role['name']}", {"policy": installed})[0] == 204
        assert _call(base, "root", "POST", f"auth/repo-jwt/role/{role['name']}",
                     {**payload, "token_type": token_type})[0] == 204
        status, body = login()
        assert status == 200, body
        auth = json.loads(body)["auth"]
        assert auth["token_policies"] == [role["name"]]
        assert auth["token_type"] == token_type
        assert 0 < auth["lease_duration"] <= 900
        token = auth["client_token"]
        assert _call(base, token, "POST", "github/token", mint)[0] == 204
        for change in ({"repositories": "merge-flow-fixture"}, {"org_name": "OtherOrg"},
                       {"permissions": {**mint["permissions"], "actions": "write"}}):
            assert _call(base, token, "POST", "github/token", {**mint, **change})[0] == 403
        for path in ("auth/token/revoke", "auth/token/revoke-accessor", "auth/token/renew-self", "auth/token/lookup-self"):
            assert _call(base, token, "POST", path, {})[0] == 403
        status, body = _call(base, token, "POST", "auth/token/revoke-self", {})
        assert status == expected, (token_type, self_revoke, status, body)
        assert _call(base, token, "POST", "github/token", mint)[0] == (403 if expected == 204 else 204)
        print(f"JWT {token_type} self_revoke={self_revoke}: login=200 mint=204 revoke={status} reuse={'403' if expected == 204 else '204'}")

    for change in (
        {"job_workflow_ref": "JacobPEvans/.github-ai/.github/workflows/openhands-pr-fix.yml@refs/heads/main"},
        {"job_workflow_ref": "JacobPEvans/.github-ai/.github/workflows/openhands-pr-fix-scoped.yml@refs/heads/other"},
        {"repository": "JacobPEvans-ai/merge-flow-fixture"}, {"repository_id": "1458573687"},
        {"repository_owner": "OtherOrg"}, {"aud": "https://github.com/OtherOrg"},
    ):
        status, body = login(change)
        assert status == 400, (change, status, body)
    print("JWT denied=400: old workflow, other ref, repository, repository ID, owner, audience")

    status, body = login({"job_workflow_ref": payload["bound_claims"]["job_workflow_ref"][1]})
    assert status == 200, body
    token = json.loads(body)["auth"]["client_token"]
    assert _call(base, token, "POST", "github/token", mint)[0] == 204
    assert _call(base, token, "POST", "auth/token/revoke-self", {})[0] == 204
    assert _call(base, token, "POST", "github/token", mint)[0] == 403
    print("JWT approved v4 ref: login=200 mint=204 revoke=204 reuse=403")


def test_rendered_raw_grants_are_owner_neutral_and_parameter_pinned():
    policies = _render_policies()
    assert DEFAULTS["openbao_github_telemetry_permissions"] == TELEMETRY
    for name in ("github-read", "github-mint"):
        stanza = _raw(policies[name], "github/token")
        _assert_installation_id_denied(stanza)
        assert _hcl_map(READ) in stanza
        assert '"org_name" = []' in stanza
        assert '"repositories" = []' in stanza

    repo_create = _raw(policies["github-repo-create"], "github-admin/token")
    _assert_installation_id_denied(repo_create)
    assert _hcl_map(REPO_CREATE) in repo_create
    assert '"org_name" = []' in repo_create
    assert '"repositories" = []' in repo_create

    full_automation = _raw(policies["github-admin"], "github-admin/token")
    _assert_installation_id_denied(full_automation)
    assert 'required_parameters = ["org_name"]' in full_automation
    assert '"org_name" = []' in full_automation
    assert '"repositories" = []' in full_automation
    assert '"permissions"' not in full_automation

    org_admin = _raw(policies["github-org-admin"], "github-admin/token")
    _assert_installation_id_denied(org_admin)
    assert 'required_parameters = ["org_name", "permissions"]' in org_admin
    assert _hcl_map(DEFAULTS["openbao_github_org_admin_permissions"]) in org_admin
    assert '"repositories" = []' not in org_admin

    # The write grant keeps installation_id until the legacy helper is removed.
    write = _raw(policies["github-write"], "github/token")
    assert 'required_parameters = ["repositories"]' in write
    assert '"installation_id" = []' in write
    assert '"org_name" = []' in write
    assert 'denied_parameters' not in write

    for policy, raw_path in (
        ("github-read", "github/token"),
        ("github-mint", "github/token"),
        ("github-write", "github/token"),
        ("github-repo-create", "github-admin/token"),
        ("github-admin", "github-admin/token"),
    ):
        stanza = _raw(policies[policy], raw_path)
        assert not any(item["name"] in stanza for item in LEGACY_SETS)

    exporter_paths = _stanzas(policies["github-exporter"])
    exporter = _raw(policies["github-exporter"], "github/token")
    assert "github-admin/token" not in exporter_paths
    assert re.search(
        r'capabilities\s*=\s*\["create",\s*"update"\]', exporter
    )
    assert 'required_parameters = ["org_name", "permissions"]' in exporter
    assert re.search(
        rf'allowed_parameters\s*=\s*\{{\s*"org_name"\s*=\s*\[\s*\]\s*'
        rf'{re.escape(_hcl_map(TELEMETRY))}\s*\}}',
        exporter,
    )
    assert re.search(
        r'denied_parameters\s*=\s*\{\s*"installation_id"\s*=\s*\[\s*\]\s*'
        r'"repositories"\s*=\s*\[\s*\]\s*\}',
        exporter,
    )


def test_openhands_repository_post_json_is_allowed_by_real_acl(minter):
    body = {
        "org_name": "ExampleOrg",
        "repositories": "fixture-repo",
        "permissions": DEFAULTS["openbao_github_write_permission_profiles"]["openhands-write"],
    }
    # The fixture mounts KV v1, not a GitHub plugin: this exercises the real
    # OpenBao POST ACL without issuing any GitHub installation token.
    assert minter("openhands-write-repo-12345", "POST", "github/token", body)[0] == 204


@pytest.mark.parametrize("change", [
    {"repositories": "second-repo"},
    {"repositories": "fixture-repo,second-repo"},
    {"repositories": "second-repo,fixture-repo"},
    {"repositories": ["fixture-repo"]},
    {"repositories": ["fixture-repo", "second-repo"]},
    {"repositories": ""},
    {"repositories": None},
    {"org_name": "OtherOrg"},
    {"org_name": "ExampleOrg,OtherOrg"},
    {"org_name": ["ExampleOrg"]},
    {"installation_id": 12345},
    {"repository_ids": [12345]},
    {"permissions": {}},
    {"permissions": {"contents": "write"}},
    {"permissions": {**DEFAULTS["openbao_github_write_permission_profiles"]["openhands-write"], "actions": "write"}},
    {"permissions": {**DEFAULTS["openbao_github_write_permission_profiles"]["openhands-write"], "statuses": "write"}},
    {"permissions": "contents=write"},
    {"unexpected": "value"},
])
def test_openhands_repository_post_rejects_alternate_selectors_and_permissions(minter, change):
    body = {
        "org_name": "ExampleOrg",
        "repositories": "fixture-repo",
        "permissions": DEFAULTS["openbao_github_write_permission_profiles"]["openhands-write"],
        **change,
    }
    assert minter("openhands-write-repo-12345", "POST", "github/token", body)[0] == 403


@pytest.mark.parametrize("missing", ["org_name", "repositories", "permissions"])
def test_openhands_repository_post_requires_every_parameter(minter, missing):
    body = {
        "org_name": "ExampleOrg",
        "repositories": "fixture-repo",
        "permissions": DEFAULTS["openbao_github_write_permission_profiles"]["openhands-write"],
    }
    del body[missing]
    assert minter("openhands-write-repo-12345", "POST", "github/token", body)[0] == 403


@pytest.mark.parametrize("method,path", [
    ("GET", "github/token"),
    ("GET", "github/token?org_name=ExampleOrg&repositories=fixture-repo&permissions=contents%3Dwrite"),
    ("POST", "github/token/openhands-write-exampleorg"),
    ("POST", "github-admin/token"),
    ("DELETE", "github/token"),
])
def test_openhands_repository_policy_grants_no_other_operation_or_path(minter, method, path):
    body = {
        "org_name": "ExampleOrg",
        "repositories": "fixture-repo",
        "permissions": DEFAULTS["openbao_github_write_permission_profiles"]["openhands-write"],
    }
    assert minter("openhands-write-repo-12345", method, path, body)[0] == 403


def test_personal_write_raw_grant_is_pinned_only_when_installation_is_configured():
    unset_paths = _stanzas(_render_policies()["github-write"])
    assert "github-personal/token" not in unset_paths

    configured_policy = _render_policies("4242")["github-write"]
    configured_paths = _stanzas(configured_policy)
    personal = _raw(configured_policy, "github-personal/token")
    assert re.search(r'capabilities\s*=\s*\["create",\s*"update"\]', personal)
    assert 'required_parameters = ["installation_id", "repositories"]' in personal
    assert re.search(r'"installation_id"\s*=\s*\["4242"\]', personal)
    # A repo-scoped claim sends repositories and permissions; both must be allowed.
    assert re.search(r'"repositories"\s*=\s*\[\]', personal)
    assert re.search(r'"permissions"\s*=\s*\[\]', personal)
    assert "org_name" not in personal
    assert [path for path in configured_paths if path.startswith("github-personal/")] == [
        "github-personal/token"
    ]


def test_personal_read_grant_pins_the_personal_app_map():
    assert "github-personal/token" not in _stanzas(_render_policies()["github-read"])

    personal = _raw(_render_policies("4242")["github-read"], "github-personal/token")
    read_map = DEFAULTS["openbao_github_personal_read_permissions"]
    write_map = DEFAULTS["openbao_github_personal_write_permissions"]
    assert set(read_map) <= set(write_map) and set(read_map.values()) == {"read"}
    assert 'required_parameters = ["installation_id", "permissions"]' in personal
    assert re.search(r'"installation_id"\s*=\s*\["4242"\]', personal)
    assert _hcl_map(read_map) in personal


@pytest.mark.parametrize("policy", ["github-read", "github-mint"])
def test_read_grants_allow_only_the_fixed_map_with_any_owner(minter, policy):
    for payload in (
        {"org_name": "org-a", "permissions": READ},
        {"org_name": "org-b", "repositories": "repo", "permissions": READ},
    ):
        assert minter(policy, "POST", "github/token", payload)[0] == 204

    denied = (
        {"org_name": "org-c", "permissions": {**READ, "contents": "write"}},
        {"org_name": "org-c"},
        {"org_name": "org-c", "permissions": READ, "installation_id": "4242"},
    )
    for payload in denied:
        assert minter(policy, "POST", "github/token", payload)[0] == 403


def test_write_grant_preserves_legacy_and_owner_neutral_requests(minter):
    assert minter(
        "github-write",
        "POST",
        "github/token",
        {"installation_id": "4242", "repositories": "repo", "permissions": WRITE},
    )[0] == 204
    assert minter(
        "github-write",
        "POST",
        "github/token",
        {"org_name": "org-a", "repositories": "repo"},
    )[0] == 204
    assert minter(
        "github-write",
        "POST",
        "github/token",
        {"org_name": "org-b", "repositories": "repo", "permissions": WRITE},
    )[0] == 204
    assert minter(
        "github-write",
        "POST",
        "github/token",
        {"org_name": "org-a", "repositories": "repo", "extra": "value"},
    )[0] == 403


def test_repo_create_grant_pins_administration_map(minter):
    for payload in (
        {"org_name": "org-a", "permissions": REPO_CREATE},
        {"org_name": "org-b", "repositories": "repo", "permissions": REPO_CREATE},
    ):
        assert minter("github-repo-create", "POST", "github-admin/token", payload)[0] == 204
    denied = (
        {"org_name": "org-a", "permissions": {"administration": "read"}},
        {"org_name": "org-a"},
        {"org_name": "org-a", "permissions": REPO_CREATE, "installation_id": "4242"},
    )
    for payload in denied:
        assert minter("github-repo-create", "POST", "github-admin/token", payload)[0] == 403


def test_org_admin_union_preserves_repo_create_selector_and_denies_installation_id(minter):
    union = "github-org-admin+github-repo-create"
    assert minter(
        union,
        "POST",
        "github-admin/token",
        {"org_name": "org-a", "permissions": REPO_CREATE, "repositories": "new-repo"},
    )[0] == 204
    assert minter(
        union,
        "POST",
        "github-admin/token",
        {
            "org_name": "org-a",
            "permissions": REPO_CREATE,
            "repositories": "new-repo",
            "installation_id": "4242",
        },
    )[0] == 403


def test_full_automation_uses_app_ceiling_and_rejects_permissions(minter):
    for payload in (
        {"org_name": "org-a"},
        {"org_name": "org-b", "repositories": "repo"},
    ):
        assert minter("github-admin", "POST", "github-admin/token", payload)[0] == 204
    assert minter(
        "github-admin",
        "POST",
        "github-admin/token",
        {"org_name": "org-a", "permissions": {"contents": "read"}},
    )[0] == 403
    assert minter(
        "github-admin",
        "POST",
        "github-admin/token",
        {"org_name": "org-a", "installation_id": "4242"},
    )[0] == 403


def test_exporter_approle_holds_only_the_exporter_policy():
    approles = yaml.safe_load(
        (ROOT / "roles" / "openbao" / "defaults" / "main" / "07b-base-approles.yml")
        .read_text(encoding="utf-8")
    )
    exporter = [
        role
        for roles in approles.values()
        if isinstance(roles, list)
        for role in roles
        if isinstance(role, dict)
        and role.get("name") == "{{ openbao_github_exporter_approle_name }}"
    ]
    assert len(exporter) == 1
    assert exporter[0].get("policy") == "{{ openbao_github_exporter_policy_name }}"
    assert "token_policies" not in exporter[0]
