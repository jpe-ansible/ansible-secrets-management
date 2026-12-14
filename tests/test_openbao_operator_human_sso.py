"""Contract tests for the OpenBao UI's human OIDC role and policy."""

import json
import re
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined
import yaml


ROOT = Path(__file__).resolve().parents[1]
OPENBAO = ROOT / "roles/openbao"
DEFAULTS = OPENBAO / "defaults/main/05j-openbao-ui-operator-oidc.yml"
POLICY_DEFAULTS = OPENBAO / "defaults/main/07c-base-policies.yml"
AUTHELIA_DEFAULTS = ROOT / "roles/authelia/defaults/main/01-oidc-clients.yml"
AUTHELIA_GROUP_DEFAULTS = ROOT / "roles/authelia/defaults/main/02-notifier-and-rest.yml"
AUTHELIA_URL_DEFAULTS = ROOT / "roles/authelia/defaults/main/03-openbao-ui-public-url.yml"
SECRET_DEFAULTS = OPENBAO / "defaults/main/01c-app-secrets-generated.yml"
AUTH_TASKS = OPENBAO / "tasks/init/09g-openbao-ui-operator-oidc.yml"
AUTH_PARENT = OPENBAO / "tasks/init/09-auth-methods-and-terrakube-jwt.yml"
ROLE_TEMPLATE = "openbao-ui-operator-oidc-role.json.j2"
POLICY_TEMPLATE = "operator-human-policy.hcl.j2"

PATH_BLOCK = re.compile(
    r'path "([^"]+)"\s*\{\s*capabilities\s*=\s*\[([^]]+)\]\s*\}',
    re.MULTILINE,
)


def _agent_tier_mount() -> str:
    defaults = yaml.safe_load(
        (OPENBAO / "defaults/main/05k-agent-tier-secret-paths.yml").read_text(
            encoding="utf-8"
        )
    )
    return defaults["openbao_agent_tier_mount"]


def _render_role(group: str) -> dict:
    environment = Environment(
        loader=FileSystemLoader([str(OPENBAO / "templates"), str(OPENBAO)]),
        undefined=StrictUndefined,
    )
    environment.filters["to_json"] = lambda value: json.dumps(value)
    rendered = environment.get_template(ROLE_TEMPLATE).render(
        openbao_operator_oidc_ui_redirect_uri=(
            "https://openbao.example.test/ui/vault/auth/oidc/oidc/callback"
        ),
        openbao_operator_oidc_cli_redirect_uri="http://localhost:8250/oidc/callback",
        openbao_authelia_operator_group=group,
        openbao_operator_human_policy_name="operator-human",
        openbao_operator_oidc_token_ttl="1h",
        openbao_operator_oidc_token_max_ttl="8h",
    )
    return json.loads(rendered)


def _environment() -> Environment:
    environment = Environment(
        loader=FileSystemLoader([str(OPENBAO / "templates"), str(OPENBAO)]),
        undefined=StrictUndefined,
    )
    environment.filters["comment"] = lambda value: "# " + str(value)
    return environment


def _policy_values() -> dict:
    """The role's real defaults, with the zone mount paths rendered like Ansible."""
    values = {}
    for path in sorted((OPENBAO / "defaults/main").glob("*.yml")):
        values.update(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    environment = _environment()
    values["openbao_kv_zone_mounts"] = [
        dict(mount, path=environment.from_string(str(mount["path"])).render(**values))
        for mount in values["openbao_kv_zone_mounts"]
    ]
    # Restricted mounts join openbao_kv_mounts only from the run environment,
    # which is unset here, so the zone list is the whole list.
    values["openbao_kv_mounts"] = values["openbao_kv_zone_mounts"]
    return values


def _render_policy(**overrides) -> str:
    environment = _environment()
    return environment.get_template(POLICY_TEMPLATE).render(
        ansible_managed="managed", **dict(_policy_values(), **overrides)
    )


def _grants(policy: str) -> list[tuple[str, set[str]]]:
    return [
        (path, set(re.findall(r'"([^"]+)"', capabilities)))
        for path, capabilities in PATH_BLOCK.findall(policy)
    ]


def test_operator_role_binds_only_the_configured_group_and_policy():
    role = _render_role("operator-group-from-env")

    assert role["role_type"] == "oidc"
    assert role["allowed_redirect_uris"] == [
        "https://openbao.example.test/ui/vault/auth/oidc/oidc/callback",
        "http://localhost:8250/oidc/callback",
    ]
    assert role["user_claim"] == "preferred_username"
    assert role["groups_claim"] == "groups"
    assert role["bound_claims"] == {"groups": ["operator-group-from-env"]}
    assert role["token_policies"] == ["operator-human"]
    assert role["token_no_default_policy"] is True
    assert role["token_ttl"] == "1h"
    assert role["token_max_ttl"] == "8h"


MANAGE_DATA = {"create", "read", "update", "patch", "delete", "list"}
MANAGE_METADATA = {"read", "list", "delete"}
WRITE_CAPABILITIES = {"create", "update", "patch", "delete"}
ZONE_STANZAS = (
    ("data/*", MANAGE_DATA),
    ("metadata/*", MANAGE_METADATA),
    ("metadata", {"list"}),
    ("delete/*", {"update"}),
    ("undelete/*", {"update"}),
)


def _managed_zone_mounts(values: dict) -> list[str]:
    return [
        mount["path"] for mount in values["openbao_kv_zone_mounts"]
        if mount["path"].startswith("ext-")
        or mount["path"] == "admin"
        or mount["path"] == values["openbao_config_mount"]
    ]


def test_policy_manages_every_credential_zone_mount_with_exact_grants():
    values = _policy_values()
    grants = _grants(_render_policy())

    assert set(_managed_zone_mounts(values)) == {
        "config", "ext-notify", "ext-slack", "ext-saas", "ext-media",
        "ext-smarthome", "ext-ai", "ext-critical", "ext-dns", "admin",
    }
    for mount in _managed_zone_mounts(values):
        for segment, capabilities in ZONE_STANZAS:
            assert (f"{mount}/{segment}", capabilities) in grants


def test_policy_write_reach_stays_in_the_zones_and_the_two_seed_leaves():
    values = _policy_values()
    grants = _grants(_render_policy())
    agent_tier_mount = _agent_tier_mount()
    managed = set(_managed_zone_mounts(values))
    read_mounts = {
        mount["path"] for mount in values["openbao_kv_zone_mounts"]
        if mount.get("global_read", True)
    } | {agent_tier_mount}
    read_paths = {
        f"{mount}/{kind}/*" for mount in read_mounts for kind in ("data", "metadata")
    }
    system_metadata_paths = {
        "sys/mounts",
        "sys/auth",
        "sys/policies/acl",
        "sys/policies/acl/*",
        "sys/internal/ui/mounts",
        "sys/internal/ui/mounts/*",
    }
    zone_paths = {
        f"{mount}/{segment}" for mount in managed for segment, _ in ZONE_STANZAS
    }
    seed_write_paths = {
        "secrets-external/data/ai/saas/opencode",
        "secrets-external/data/ai/saas/zai",
    }
    # Self-token and UI bootstrap grants from OpenBao's default policy; the role
    # sets token_no_default_policy, so the UI cannot load after login without them.
    self_grants = {
        "auth/token/lookup-self": {"read"},
        "auth/token/renew-self": {"update"},
        "auth/token/revoke-self": {"update"},
        "sys/capabilities-self": {"update"},
        "sys/internal/ui/resultant-acl": {"read"},
    }

    assert {path: capabilities for path, capabilities in grants if path in self_grants} == self_grants
    grants = [(path, capabilities) for path, capabilities in grants if path not in self_grants]
    assert {path for path, _ in grants} == (
        read_paths | system_metadata_paths | zone_paths | seed_write_paths
    )
    data_read_paths = {f"{mount}/data/*" for mount in read_mounts}
    assert {path for path, capabilities in grants if capabilities == {"read"}} == data_read_paths
    assert {
        path for path, capabilities in grants if capabilities == {"read", "list"}
    } == (read_paths - data_read_paths) | system_metadata_paths
    assert {
        path for path, capabilities in grants if capabilities & WRITE_CAPABILITIES
    } == {
        f"{mount}/{segment}" for mount in managed for segment, capabilities in ZONE_STANZAS
        if capabilities & WRITE_CAPABILITIES
    } | seed_write_paths
    assert not any("sudo" in capabilities for _, capabilities in grants)
    assert not any("destroy" in path for path, _ in grants)
    # The internal, secret and state zone mounts stay read-only, as does sys/.
    for mount in (values["openbao_kv_mount"], "int", "state"):
        assert not any(
            path.startswith(f"{mount}/") and capabilities & WRITE_CAPABILITIES
            for path, capabilities in grants
        ), mount
    assert not any(
        path.startswith(("sys/", "auth/")) and capabilities & WRITE_CAPABILITIES
        for path, capabilities in grants
    )


def test_a_future_ext_zone_is_managed_without_policy_changes():
    values = _policy_values()
    grants = _grants(_render_policy(
        openbao_kv_zone_mounts=values["openbao_kv_zone_mounts"] + [{"path": "ext-future"}],
    ))

    for segment, capabilities in ZONE_STANZAS:
        assert (f"ext-future/{segment}", capabilities) in grants


def test_policy_is_registered_and_secret_uses_the_generated_authelia_path():
    defaults = yaml.safe_load(DEFAULTS.read_text(encoding="utf-8"))
    policy_defaults = yaml.safe_load(POLICY_DEFAULTS.read_text(encoding="utf-8"))
    authelia_defaults = yaml.safe_load(AUTHELIA_DEFAULTS.read_text(encoding="utf-8"))
    authelia_group_defaults = yaml.safe_load(AUTHELIA_GROUP_DEFAULTS.read_text(encoding="utf-8"))
    authelia_url_defaults = yaml.safe_load(AUTHELIA_URL_DEFAULTS.read_text(encoding="utf-8"))
    secret_defaults = yaml.safe_load(SECRET_DEFAULTS.read_text(encoding="utf-8"))
    auth_tasks = yaml.safe_load(AUTH_TASKS.read_text(encoding="utf-8"))
    parent = yaml.safe_load(AUTH_PARENT.read_text(encoding="utf-8"))

    assert defaults["openbao_operator_oidc_auth_path"] == "oidc"
    assert defaults["openbao_operator_oidc_role_name"] == "operator"
    assert defaults["openbao_operator_human_policy_name"] == "operator-human"
    assert defaults["openbao_operator_oidc_client_id"] == authelia_defaults[
        "authelia_oidc_openbao_ui_client_id"
    ]
    assert defaults["openbao_authelia_operator_group"] == authelia_group_defaults[
        "authelia_operator_group"
    ]
    assert authelia_url_defaults["authelia_openbao_ui_public_url"] == (
        "{{ lookup('env', 'BAO_ADDR') | default('', true) | regex_replace('/+$', '') }}"
    )
    assert "OPENBAO_AUTHELIA_OPERATOR_GROUP" in defaults["openbao_authelia_operator_group"]
    assert "authelia_oidc_openbao_ui_client_secret" in secret_defaults[
        "openbao_generated_app_secrets"
    ]["authelia"]
    assert {
        "name": "{{ openbao_operator_human_policy_name }}",
        "template": "operator-human-policy.hcl.j2",
    } in policy_defaults["openbao_base_policies_static"]

    assert any(
        task.get("name") == "Refuse a conflicting auth method at the operator OIDC path"
        for task in auth_tasks
    )
    assert any(
        task.get("name") == "Configure the OpenBao UI OIDC operator login"
        and task["ansible.builtin.import_tasks"] == "09g-openbao-ui-operator-oidc.yml"
        for task in parent
    )
    secret_read = next(
        task
        for task in auth_tasks
        if task.get("name") == "Read the Authelia OpenBao UI client secret from OpenBao"
    )
    assert secret_read["no_log"] is True
    assert "authelia_oidc_openbao_ui_client_secret_path" in secret_read[
        "ansible.builtin.command"
    ]["cmd"]
