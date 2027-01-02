"""Every path read with the `apps` AppRole is readable by the `apps` policy.

The repo-owned domain catalog assigns each path to the `apps` AppRole.
The policy must grant each declared path. Its per-app grants come from
openbao_apps_read_apps (roles/openbao/defaults/main/05c-...), rendered here
from the real expression with the real seeding maps; infrastructure/unifi is
granted directly by apps-policy.hcl.j2.
"""

from __future__ import annotations

from pathlib import Path
import re

import jinja2
import pytest
import yaml
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from _agent_app_logins import AGENT_APP_LOGINS, agent_tier_values
from _apps_domain_entries import entry_path

ROOT = Path(__file__).resolve().parents[1]
DEFAULTS = ROOT / "roles" / "openbao" / "defaults" / "main"
HIERARCHY_DEFAULTS = DEFAULTS / "01a-kv-hierarchy.yml"
NAMES_FILE = DEFAULTS / "05c-terrakube-and-remaining-domain-names.yml"
GENERATED_FILE = DEFAULTS / "01c-app-secrets-generated.yml"
WEBHOOK_APP = yaml.safe_load(GENERATED_FILE.read_text(encoding="utf-8"))["openbao_zammad_task_webhook_app"]
GENERATED_PATHS_FILE = DEFAULTS / "01d-app-secret-paths.yml"
PROMOTED_FILE = DEFAULTS / "01b-app-secrets.yml"
CRIBL_EDGE_FILE = DEFAULTS / "05h-cribl-edge-readers.yml"
DOMAINS_FILE = ROOT / "playbooks" / "group_vars" / "all" / "openbao_secrets.yml"
POLICY_TEMPLATE = ROOT / "roles" / "openbao" / "templates" / "apps-policy.hcl.j2"
HERMES_NAMES_FILE = DEFAULTS / "05c-ai-agent-names.yml"
HERMES_POLICY_TEMPLATE = ROOT / "roles" / "openbao" / "templates" / "hermes-policy.hcl.j2"
POLICY_TEMPLATE_DIR = ROOT / "roles" / "openbao" / "templates"
MEDIA_POLICY_TEMPLATE = ROOT / "roles" / "openbao" / "templates" / "media-policy.hcl.j2"
PATH_BLOCK = re.compile(
    r'(?m)^path "([^"]+)"\s*\{\s*capabilities\s*=\s*\[([^]]*)\]'
)
WRITE_CAPABILITIES = {"create", "update", "patch", "delete", "sudo"}
EVAL_LEAVES = ("hatchet/eval",)
def _yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _read_apps(names: dict) -> set[str]:
    cribl_edge = _yaml(CRIBL_EDGE_FILE)
    templar = Templar(loader=DataLoader())
    templar.available_variables = {
        "openbao_generated_app_secrets": _yaml(GENERATED_FILE)["openbao_generated_app_secrets"],
        "openbao_generated_app_secret_paths": _yaml(GENERATED_PATHS_FILE)["openbao_generated_app_secret_paths"],
        "openbao_promoted_app_secrets": _yaml(PROMOTED_FILE)["openbao_promoted_app_secrets"],
        "openbao_router_key_catalog": names.get("openbao_router_key_catalog", {}),
        "openbao_apps_read_published_apps": names.get("openbao_apps_read_published_apps", []),
        "openbao_cribl_edge_mac_a_app": cribl_edge["openbao_cribl_edge_mac_a_app"],
        "openbao_cribl_edge_mac_b_app": cribl_edge["openbao_cribl_edge_mac_b_app"],
        "openbao_zammad_task_webhook_app": WEBHOOK_APP,
    }
    templar.available_variables["openbao_apps_read_excluded_generated_apps"] = (
        [
            templar.template(trust_as_template(app))
            for app in cribl_edge["openbao_apps_read_excluded_generated_apps"]
        ]
    )
    return set(templar.template(trust_as_template(names["openbao_apps_read_apps"])))


def _apps_domain_paths() -> list[str]:
    for domain in _yaml(DOMAINS_FILE)["openbao_secrets_domains"]:
        if domain["name"] == "apps":
            return [entry_path(p) for p in domain["paths"]]
    raise AssertionError("no `apps` domain in openbao_secrets_domains")


def _domain(name: str) -> dict:
    for domain in _yaml(DOMAINS_FILE)["openbao_secrets_domains"]:
        if domain["name"] == name:
            return domain
    raise AssertionError(f"no `{name}` domain in openbao_secrets_domains")


def _media_domain_paths() -> list[str]:
    return [
        item["path"] if isinstance(item, dict) else item
        for item in _domain("media")["paths"]
    ]


def _unreadable(paths: list[str], read_apps: set[str], template_text: str) -> list[str]:
    missing = []
    for path in paths:
        if path.startswith("apps/") and path.split("/", 1)[1] in read_apps:
            continue
        if f"data/{path}\"" in template_text:
            continue
        missing.append(path)
    return missing


def test_ingress_credential_mount_preserves_existing_root_reader():
    domains = _yaml(DOMAINS_FILE)["openbao_secrets_domains"]
    hierarchy = _yaml(HIERARCHY_DEFAULTS)
    ingress_mount = hierarchy["openbao_ingress_critical_mount"]

    readers = [
        domain
        for domain in domains
        if any(
            isinstance(path, dict) and path.get("mount") == ingress_mount
            for path in domain["paths"]
        )
    ]
    assert len(readers) == 1
    assert sum(
        isinstance(path, dict) and path.get("mount") == ingress_mount
        for path in readers[0]["paths"]
    ) == 1


def _render_apps_policy(
    read_apps: set[str],
    ext_slack_leaves: tuple[str, ...] = (),
    config_leaves: tuple[str, ...] = (),
) -> str:
    environment = jinja2.Environment()
    environment.filters["comment"] = str
    return environment.from_string(POLICY_TEMPLATE.read_text(encoding="utf-8")).render(
        ansible_managed="",
        openbao_kv_mount="secret",
        openbao_config_mount=_yaml(HIERARCHY_DEFAULTS)["openbao_config_mount"],
        openbao_apps_read_apps=sorted(read_apps),
        openbao_apps_ext_slack_leaves=list(ext_slack_leaves),
        openbao_apps_config_leaves=list(config_leaves),
    )


def _render_hermes_policy(
    ext_slack_leaves: tuple[str, ...],
    int_leaves: tuple[str, ...] = (),
    config_leaves: tuple[str, ...] = (),
) -> str:
    names = _yaml(HERMES_NAMES_FILE)
    environment = jinja2.Environment()
    environment.filters["comment"] = str
    return environment.from_string(
        HERMES_POLICY_TEMPLATE.read_text(encoding="utf-8")
    ).render(
        ansible_managed="",
        openbao_kv_mount="secret",
        openbao_config_mount=_yaml(HIERARCHY_DEFAULTS)["openbao_config_mount"],
        openbao_hermes_router_key_apps=names["openbao_hermes_router_key_apps"],
        openbao_zammad_task_webhook_app=WEBHOOK_APP,
        openbao_hermes_ext_slack_leaves=list(ext_slack_leaves),
        openbao_hermes_int_leaves=list(int_leaves),
        openbao_hermes_config_leaves=list(config_leaves),
    )


def _policy_grants(policy: str) -> set[tuple[str, tuple[str, ...]]]:
    return {
        (path, tuple(re.findall(r'"([^"]+)"', capabilities)))
        for path, capabilities in PATH_BLOCK.findall(policy)
    }


def _render_media_policy(external_paths: tuple[str, ...] = ()) -> str:
    environment = jinja2.Environment()
    environment.filters["comment"] = str
    return environment.from_string(MEDIA_POLICY_TEMPLATE.read_text(encoding="utf-8")).render(
        ansible_managed="",
        openbao_kv_mount="secret",
        openbao_media_external_paths=list(external_paths),
    )


def test_every_apps_domain_path_is_granted_to_the_apps_reader():
    read_apps = _read_apps(_yaml(NAMES_FILE))
    missing = _unreadable(_apps_domain_paths(), read_apps, POLICY_TEMPLATE.read_text(encoding="utf-8"))
    assert not missing, (
        f"the `apps` domain reads {missing}, which the `apps` policy does not grant; "
        "the domain fetch fails on the 403. Add the bucket to a seeding map or to "
        "openbao_apps_read_published_apps."
    )


@pytest.mark.parametrize(
    ("app", "leaf"),
    [
        ("hermes-youtrack-clerk", "llm-router/youtrack-clerk/rw"),
        ("hermes-youtrack-clerk-eval-medium", "llm-router/youtrack-clerk-eval-medium/rw"),
    ],
)
def test_hermes_youtrack_clerk_reads_only_its_exact_int_leaf(app, leaf):
    app_paths = [
        path
        for path in _domain("apps")["paths"]
        if isinstance(path, dict) and path.get("path") == leaf
    ]

    assert app_paths == [{"mount": "int", "path": leaf, "optional": True}]
    assert _yaml(GENERATED_PATHS_FILE)["openbao_generated_app_secret_paths"][app] == leaf
    assert app not in _read_apps(_yaml(NAMES_FILE))

    grants = _policy_grants(_render_apps_policy(_read_apps(_yaml(NAMES_FILE))))
    assert {
        (f"int/data/{leaf}", ("read",)),
        (f"int/metadata/{leaf}", ("read",)),
    } <= grants
    assert not any(
        path in {
            f"secret/data/apps/{app}",
            f"secret/metadata/apps/{app}",
        }
        for path, _ in grants
    )


def test_hermes_policy_renders_only_its_exact_ext_slack_bot_token_leaf():
    names = _yaml(HERMES_NAMES_FILE)
    leaves = names["openbao_hermes_ext_slack_leaves"]
    assert leaves == ["youtrack-clerk/main/rw"]

    internal_leaves = names["openbao_hermes_int_leaves"]
    rendered = _render_hermes_policy(tuple(leaves), tuple(internal_leaves))
    expected = {
        "ext-slack/data/youtrack-clerk/main/rw",
        "ext-slack/metadata/youtrack-clerk/main/rw",
    }
    ext_slack_grants = [
        (path, tuple(re.findall(r'"([^"]+)"', capabilities)))
        for path, capabilities in PATH_BLOCK.findall(rendered)
        if path.startswith("ext-slack/")
    ]
    ext_slack_paths = {path for path, _ in ext_slack_grants}
    assert ext_slack_paths == expected
    assert all("*" not in path and "+" not in path for path in ext_slack_paths)
    assert ext_slack_grants == sorted((path, ("read",)) for path in expected)
    assert {
        ("int/data/youtrack/youtrack-clerk/rw", ("read",)),
        ("int/metadata/youtrack/youtrack-clerk/rw", ("read",)),
        ("int/data/youtrack/youtrack-eval/rw", ("read",)),
        ("int/metadata/youtrack/youtrack-eval/rw", ("read",)),
    } <= _policy_grants(rendered)


def test_hermes_policy_renders_only_its_exact_config_leaves():
    names = _yaml(HERMES_NAMES_FILE)
    leaves = names["openbao_hermes_config_leaves"]
    assert leaves == ["slack/youtrack-clerk", "youtrack/main"]

    rendered = _render_hermes_policy(
        tuple(names["openbao_hermes_ext_slack_leaves"]),
        tuple(names["openbao_hermes_int_leaves"]),
        tuple(leaves),
    )
    expected = [
        ("config/data/slack/youtrack-clerk", ("read",)),
        ("config/data/youtrack/main", ("read",)),
        ("config/metadata/slack/youtrack-clerk", ("read",)),
        ("config/metadata/youtrack/main", ("read",)),
    ]
    config_grants = sorted(
        (path, tuple(re.findall(r'"([^"]+)"', capabilities)))
        for path, capabilities in PATH_BLOCK.findall(rendered)
        if path.startswith("config/")
    )
    assert config_grants == sorted(expected)

    other_policy_sources = [
        path.read_text(encoding="utf-8")
        for path in POLICY_TEMPLATE_DIR.glob("*policy.hcl.j2")
        if path != HERMES_POLICY_TEMPLATE
    ]
    assert all("openbao_hermes_config_leaves" not in source for source in other_policy_sources)
    assert all(
        f'path "{path}"' not in source
        for source in other_policy_sources
        for path, _capabilities in expected
    )


def test_cribl_stream_reads_only_its_exact_splunk_hec_agent_evals_int_leaf():
    leaf = "splunk/hec-agent-evals/rw"
    apps_int_paths = [
        path
        for path in _domain("apps")["paths"]
        if isinstance(path, dict)
        and path.get("mount") == "int"
        and path.get("path", "").startswith("splunk/")
    ]
    assert apps_int_paths == [{"mount": "int", "path": leaf, "optional": True}]

    rendered = _render_apps_policy(_read_apps(_yaml(NAMES_FILE)))
    data_path = f"int/data/{leaf}"
    metadata_path = f"int/metadata/{leaf}"
    grants = [
        (path, tuple(re.findall(r'"([^"]+)"', capabilities)))
        for path, capabilities in PATH_BLOCK.findall(rendered)
    ]
    splunk_grants = [
        (path, caps)
        for path, caps in grants
        if path.startswith(("int/data/splunk", "int/metadata/splunk"))
    ]
    assert splunk_grants == [
        (data_path, ("read",)),
        (metadata_path, ("read",)),
    ]


def test_apps_policy_renders_only_the_youtrack_ext_slack_bot_token_leaf():
    names = _yaml(NAMES_FILE)
    leaves = names["openbao_apps_ext_slack_leaves"]
    assert leaves == ["youtrack/main/rw"]

    read_apps = _read_apps(names)
    assert "youtrack" in read_apps
    assert "apps/youtrack" in _apps_domain_paths()
    rendered = _render_apps_policy(read_apps, tuple(leaves))
    expected = {
        "ext-slack/data/youtrack/main/rw",
        "ext-slack/metadata/youtrack/main/rw",
    }
    ext_slack_grants = [
        (path, tuple(re.findall(r'"([^"]+)"', capabilities)))
        for path, capabilities in PATH_BLOCK.findall(rendered)
        if path.startswith("ext-slack/")
    ]
    ext_slack_paths = {path for path, _ in ext_slack_grants}
    assert ext_slack_paths == expected
    assert all("*" not in path and "+" not in path for path in ext_slack_paths)
    assert ext_slack_grants == sorted((path, ("read",)) for path in expected)


def test_apps_policy_renders_only_its_exact_config_leaves():
    names = _yaml(NAMES_FILE)
    leaves = names["openbao_apps_config_leaves"]
    assert leaves == ["slack/youtrack", "apps/github-events"]

    rendered = _render_apps_policy(_read_apps(names), config_leaves=tuple(leaves))
    expected = [
        (f"config/{kind}/{leaf}", ("read",)) for kind in ("data", "metadata") for leaf in leaves
    ]
    config_grants = sorted(
        (path, tuple(re.findall(r'"([^"]+)"', capabilities)))
        for path, capabilities in PATH_BLOCK.findall(rendered)
        if path.startswith("config/")
    )
    assert config_grants == sorted(expected)

    other_policy_sources = [
        path.read_text(encoding="utf-8")
        for path in POLICY_TEMPLATE_DIR.glob("*policy.hcl.j2")
        if path != POLICY_TEMPLATE
    ]
    assert all("openbao_apps_config_leaves" not in source for source in other_policy_sources)
    assert all(
        f'path "{path}"' not in source
        for source in other_policy_sources
        for path, _capabilities in expected
    )


@pytest.mark.parametrize("app,fields", [
    ("langflow", ["langflow_llm_router_key"]),
    ("grafana-llm", ["grafana_llm_router_key"]),
    ("crawl4ai", ["crawl4ai_api_token", "vpn_exit_proxy_password"]),
    ("searxng", ["searxng_secret_key"]),
    ("next-ai-drawio", ["next_ai_drawio_llm_router_key"]),
    ("agent-quota", ["agent_quota_reader_token", "agent_quota_write_token"]),
    ("metrics-reader", ["metrics_reader_token"]),
])
def test_generated_apps_have_exact_read_only_grants(app, fields):
    names = _yaml(NAMES_FILE)
    assert _yaml(GENERATED_FILE)["openbao_generated_app_secrets"][app] == fields
    assert app not in names["openbao_apps_read_published_apps"]
    assert app not in _yaml(GENERATED_PATHS_FILE)["openbao_generated_app_secret_paths"]

    grants = _policy_grants(_render_apps_policy(_read_apps(names)))
    app_grants = {
        (path, capabilities)
        for path, capabilities in grants
        if path.endswith(f"/apps/{app}")
    }
    assert app_grants == {
        (f"secret/data/apps/{app}", ("read",)),
        (f"secret/metadata/apps/{app}", ("read", "list")),
    }
    assert not any(
        path.startswith(("secret/data/apps/", "secret/metadata/apps/"))
        and ("*" in path or "+" in path)
        for path, _ in grants
    )


def test_grafana_service_bucket_stays_outside_the_apps_reader():
    assert "grafana" not in _yaml(GENERATED_FILE)["openbao_generated_app_secrets"]
    assert "grafana" not in _read_apps(_yaml(NAMES_FILE))
    grants = _policy_grants(_render_apps_policy(_read_apps(_yaml(NAMES_FILE))))
    for kind in ("data", "metadata"):
        assert not any(
            path in {f"secret/{kind}/apps/grafana", f"secret/{kind}/apps/*"}
            for path, _ in grants
        )


def test_retired_dify_eval_leaf_is_not_granted_to_the_apps_reader():
    read_apps = _read_apps(_yaml(NAMES_FILE))
    assert "dify/eval" not in read_apps
    grants = _policy_grants(_render_apps_policy(read_apps))
    assert not any(path.endswith("/apps/dify/eval") for path, _ in grants)


@pytest.mark.parametrize("leaf", EVAL_LEAVES)
def test_eval_leaf_adds_only_its_exact_read_grant_for_the_apps_reader(leaf):
    names = _yaml(NAMES_FILE)
    published = names["openbao_apps_read_published_apps"]
    assert published.count(leaf) == 1

    without_leaf = dict(names)
    without_leaf["openbao_apps_read_published_apps"] = [
        app for app in published if app != leaf
    ]
    previous_apps = _read_apps(without_leaf)
    read_apps = _read_apps(names)
    assert read_apps - previous_apps == {leaf}

    previous_grants = _policy_grants(_render_apps_policy(previous_apps))
    grants = _policy_grants(_render_apps_policy(read_apps))
    added_grants = grants - previous_grants
    assert added_grants == {
        (f"secret/data/apps/{leaf}", ("read",)),
        (f"secret/metadata/apps/{leaf}", ("read", "list")),
    }
    assert not any(
        WRITE_CAPABILITIES.intersection(capabilities)
        for _, capabilities in added_grants
    )


def test_homelab_check_adds_only_its_exact_read_grants_for_the_apps_reader():
    names = _yaml(NAMES_FILE)
    policy_name = names["openbao_homelab_check_splunk_search_read_policy_name"]
    assert "homelab-check" not in names["openbao_apps_read_published_apps"]

    policy_path = ROOT / "roles/openbao/templates/homelab-check-splunk-search-read-policy.hcl.j2"
    environment = jinja2.Environment()
    environment.filters["comment"] = str
    rendered = environment.from_string(
        policy_path.read_text(encoding="utf-8")
    ).render(ansible_managed="", openbao_kv_mount="secret")
    assert _policy_grants(rendered) == {
        ("secret/data/apps/homelab-check", ("read",)),
        ("secret/metadata/apps/homelab-check", ("read", "list")),
    }

    policy_entries = _yaml(DEFAULTS / "07c-base-policies.yml")[
        "openbao_base_policies_static"
    ]
    assert {
        "name": "{{ openbao_homelab_check_splunk_search_read_policy_name }}",
        "template": "homelab-check-splunk-search-read-policy.hcl.j2",
    } in policy_entries

    base_approles = _yaml(DEFAULTS / "07b-base-approles.yml")["openbao_base_approles_core"]
    apps = next(
        role
        for role in base_approles
        if role["name"] == "{{ openbao_apps_approle_name }}"
    )
    assert (
        "{{ openbao_homelab_check_splunk_search_read_policy_name }}"
        in apps["token_policies"]
    )

    workstation_approles = _yaml(DEFAULTS / "07f-workstation-approles.yml")["openbao_workstation_approles"]
    apps_workstation = next(
        role for role in workstation_approles
        if role["name"] == "{{ openbao_apps_approle_name }}-workstation"
    )
    assert policy_name not in apps_workstation.get("token_policies", [apps_workstation.get("policy")])

    elevated = _yaml(DEFAULTS / "07f-elevated-approles.yml")
    operator_workstation = next(
        role for role in elevated["openbao_base_approles_elevated"]
        if role["name"] == "operator-workstation"
    )
    assert policy_name not in operator_workstation.get("token_policies", [])


def test_hatchet_apps_reader_has_exact_read_only_leaf_grants():
    policy = _render_apps_policy(_read_apps(_yaml(NAMES_FILE)))
    grants = _policy_grants(policy)

    assert {
        ("secret/data/apps/hatchet/worker-token", ("read",)),
        ("secret/metadata/apps/hatchet/worker-token", ("read", "list")),
        ("secret/data/apps/hatchet/eval", ("read",)),
        ("secret/metadata/apps/hatchet/eval", ("read", "list")),
    } <= grants
    assert not any(
        path.endswith("apps/hatchet/*") for path, _ in grants
    )
    assert not any(
        WRITE_CAPABILITIES.intersection(capabilities)
        for path, capabilities in grants
        if path.startswith(("secret/data/apps/hatchet", "secret/metadata/apps/hatchet"))
    )


def test_agent_tier_fields_stay_off_their_app_leaf():
    generated = _yaml(GENERATED_FILE)["openbao_generated_app_secrets"] | {"vikunja": _vikunja_fields({})}
    promoted = _yaml(PROMOTED_FILE)["openbao_promoted_app_secrets"]
    readers = agent_tier_values()["openbao_app_agent_tier_readers"]
    app_by_tier = {row["tier"]: row["app"] for row in AGENT_APP_LOGINS}

    for reader in readers:
        app = app_by_tier[reader["tier"]]
        fields = reader.get("login_fields", []) + reader.get("generated_fields", [])
        assert not set(fields).intersection(generated.get(app, [])), reader["tier"]
        assert not set(fields).intersection(promoted.get(app, {})), reader["tier"]
    assert promoted["vikunja"]
    assert not set(generated["vikunja"]).intersection(promoted["vikunja"])
    assert len(generated["zammad"]) == len(set(generated["zammad"]))
    assert "vikunja" in _read_apps(_yaml(NAMES_FILE))


def _vikunja_fields(roster: dict) -> list[str]:
    templar = Templar(loader=DataLoader())
    names = _yaml(DEFAULTS / "05k-roster-agents.yml")["openbao_guest_agent_names"]
    templar.available_variables = {
        "openbao_tofu_agents": roster,
        "openbao_guest_agent_names": trust_as_template(names),
    }
    fields = _yaml(GENERATED_FILE)["openbao_generated_app_secrets"]["vikunja"]
    return templar.template(trust_as_template(fields))


def test_vikunja_generated_login_fields_cover_the_openhands_bot_user():
    generated = _vikunja_fields({"hermes-demo-agent": {"name": "demo-agent"}, "logical": {}})
    assert generated == [
        "donna_login_password",
        "demo_agent_login_password",
        "hermes_login_password",
        "ai_jobs_login_password",
        "openhands_login_password",
        "svc_mcp_clerk_password",
    ]
    assert "vikunja" in _read_apps(_yaml(NAMES_FILE))


@pytest.mark.parametrize(
    "tier", [row["tier"] for row in AGENT_APP_LOGINS if row["credential"] == "minted"]
)
def test_app_minted_tier_reader_generates_no_field(tier: str):
    readers = agent_tier_values()["openbao_app_agent_tier_readers"]
    reader = next(reader for reader in readers if reader["tier"] == tier)

    assert "generated_fields" not in reader
    assert "login_path" not in reader
    assert "login_fields" not in reader


def test_idrac_console_user_paths_are_not_prefetched_and_have_exact_reads():
    paths = _domain("apps")["paths"]
    console_paths = {
        entry_path(item): item
        for item in paths
        if entry_path(item).startswith("apps/idrac-kvm-")
    }
    assert console_paths == {}

    promoted_apps = _yaml(PROMOTED_FILE)["openbao_promoted_app_secrets"]
    assert not {"idrac-kvm-r410", "idrac-kvm-r710"} & set(promoted_apps)

    policy = _render_apps_policy(_read_apps(_yaml(NAMES_FILE)))
    for app in ("idrac-kvm-r410", "idrac-kvm-r710"):
        assert f'path "secret/data/apps/{app}" {{\n  capabilities = ["read"]\n}}' in policy
        assert f'path "secret/metadata/apps/{app}" {{\n  capabilities = ["read", "list"]\n}}' in policy
    assert 'path "secret/data/apps/idrac-kvm-*"' not in policy


def test_media_domain_prefetches_sortarr_and_autobrr_paths():
    media_paths = _media_domain_paths()

    assert "apps/media/sortarr" in media_paths
    assert "apps/media/autobrr" in media_paths
    assert "apps/media/autobrr-private" in media_paths
    assert "apps/media/autobrr-priority" in media_paths


def test_every_media_domain_path_has_a_media_reader_grant():
    media_paths = _media_domain_paths()
    policy = _render_media_policy()
    read_grant = 'path "secret/data/apps/media/*" {\n  capabilities = ["read"]\n}'

    assert media_paths
    assert all(path.startswith("apps/media/") for path in media_paths)
    assert read_grant in policy



def test_media_policies_have_only_the_requested_exact_new_grants():
    internal = {
        "sonarr/main/rw", "radarr/main/rw", "prowlarr/main/rw", "seerr/main/rw",
        "qbittorrent/main/admin", "sortarr/main/admin", "autobrr/main/admin",
        "autobrr/priority/ro",
    }
    external = {
        "plex/main/rw",
    }
    expected = {
        (f"{mount}/{kind}/{path}", ("read",))
        for mount, paths in (("secret", internal), ("secrets-external", external))
        for path in paths for kind in ("data", "metadata")
    }
    cutover = {
        ("secret/data/apps/media/*", ("read",)),
        ("secret/metadata/apps/media/*", ("read", "list")),
    }
    assert _policy_grants(_render_media_policy()) == expected | cutover
    listed = ("example-vpn/primary/rw", "example-vpn/backup/rw", "example-indexer/main/rw")
    assert _policy_grants(_render_media_policy(listed)) == expected | cutover | {
        (f"secrets-external/{kind}/{path}", ("read",))
        for path in listed for kind in ("data", "metadata")
    }

    environment = jinja2.Environment()
    environment.filters["comment"] = str
    rotate = environment.from_string(
        (MEDIA_POLICY_TEMPLATE.parent / "media-rotate-policy.hcl.j2").read_text(encoding="utf-8")
    ).render(ansible_managed="", openbao_kv_mount="secret")
    rotated = internal - {"autobrr/priority/ro"}
    assert _policy_grants(rotate) == {
        (f"secret/{kind}/{path}", capabilities)
        for path in rotated
        for kind, capabilities in (("data", ("read", "update")), ("metadata", ("read", "patch")))
    }
    assert rotate.count('allowed_parameters = { "custom_metadata" = [] }') == len(rotated)


def test_media_external_paths_accept_only_exact_four_segment_entries():
    pattern = re.compile(_yaml(NAMES_FILE)["openbao_media_external_path_pattern"])
    for good in ("example-vpn/primary/rw", "example-indexer/main/ro", "x/main/admin"):
        assert pattern.match(good)
    for bad in ("*", "example/*", "example/main", "example/main/rw/extra", "Example/main/rw",
                "example/main/write", "../main/rw"):
        assert not pattern.match(bad)


def test_openproject_secret_is_promoted_and_prefetched():
    assert "apps/openproject" in _apps_domain_paths()
    assert _yaml(PROMOTED_FILE)["openbao_promoted_app_secrets"]["openproject"] == {
        "openproject_secret_key_base": "OPENPROJECT_SECRET_KEY_BASE"
    }


def test_vikunja_task_webhook_secret_is_its_own_generated_apps_leaf():
    generated = _yaml(GENERATED_FILE)["openbao_generated_app_secrets"]
    assert generated["vikunja-task-webhook"] == ["vikunja_task_webhook_secret"]
    assert not any(
        "vikunja_task_webhook_secret" in fields for app, fields in generated.items() if app != "vikunja-task-webhook"
    )
    assert "apps/vikunja-task-webhook" in _apps_domain_paths()
    assert "vikunja-task-webhook" in _read_apps(_yaml(NAMES_FILE))

    policy = _render_apps_policy(_read_apps(_yaml(NAMES_FILE)))
    for kind in ("data", "metadata"):
        assert f'path "secret/{kind}/apps/vikunja-task-webhook"' in policy


def test_zammad_task_webhook_secret_is_read_by_hermes_but_not_by_the_apps_reader():
    leaf = WEBHOOK_APP
    assert _yaml(GENERATED_FILE)["openbao_generated_app_secrets"][leaf] == ["zammad_task_webhook_secret"]
    assert f"apps/{leaf}" not in _apps_domain_paths()
    read_apps = _read_apps(_yaml(NAMES_FILE))
    assert leaf not in read_apps
    assert leaf not in _render_apps_policy(read_apps)
    assert {grant for grant in _policy_grants(_render_hermes_policy(())) if leaf in grant[0]} == {
        (f"secret/data/apps/{leaf}", ("read",)),
        (f"secret/metadata/apps/{leaf}", ("read",)),
    }


def test_openhands_fields_are_prefetched_by_the_apps_domain():
    generated = _yaml(GENERATED_FILE)["openbao_generated_app_secrets"]["openhands"]
    assert generated == [
        "openhands_llm_router_key",
        "openhands_backend_api_key",
        "openhands_secret_key",
        "openhands_webhook_secret",
    ]
    assert "apps/openhands" in _apps_domain_paths()
    assert "openhands" in _read_apps(_yaml(NAMES_FILE))

    policy = _render_apps_policy(_read_apps(_yaml(NAMES_FILE)))
    for kind in ("data", "metadata"):
        assert f'path "secret/{kind}/apps/openhands"' in policy
    assert 'path "secret/data/apps/*"' not in policy


def test_benchmark_and_promoted_sandbox_agent_paths_render_in_apps_policy():
    policy = _render_apps_policy(_read_apps(_yaml(NAMES_FILE)))

    for app in ("benchmark", "sandbox-agent"):
        assert f'path "secret/data/apps/{app}"' in policy
        assert f'path "secret/metadata/apps/{app}"' in policy


def test_a_published_only_bucket_is_missing_without_the_published_list():
    names = dict(_yaml(NAMES_FILE))
    names["openbao_apps_read_published_apps"] = []
    read_apps = _read_apps(names)
    missing = _unreadable(_apps_domain_paths(), read_apps, POLICY_TEMPLATE.read_text(encoding="utf-8"))
    assert "apps/pve-exporter" in missing


def test_the_ci_resolver_bucket_is_not_granted_to_the_apps_reader():
    assert "ci-resolver" in _yaml(PROMOTED_FILE)["openbao_promoted_app_secrets"]
    assert "ci-resolver" not in _read_apps(_yaml(NAMES_FILE))


def test_postgres_backup_domain_reuses_apps_credentials_and_is_optional():
    domain = _domain("postgres_backup_s3")

    assert domain["credential_domain"] == "apps"
    assert domain["paths"] == [
        {"path": "rustfs/dryvist-homelab-pgbackrest/rw", "optional": True}
    ]


def test_postgres_backup_paths_have_exact_read_grants():
    policy = _render_apps_policy(_read_apps(_yaml(NAMES_FILE)))

    for bucket in ("dryvist-homelab-backups", "dryvist-homelab-pgbackrest"):
        assert (
            f'path "secret/data/rustfs/{bucket}/rw" {{\n'
            '  capabilities = ["read"]\n}'
        ) in policy
    assert 'path "secret/data/rustfs/*"' not in policy


@pytest.mark.parametrize("service", ["homebox", "nautobot"])
def test_backblaze_domain_reuses_apps_credentials_and_is_optional(service):
    domain = _domain(f"{service}_backup_b2")

    assert domain["credential_domain"] == "apps"
    assert domain["paths"] == [
        {
            "mount": "secrets-external",
            "path": f"backblaze/dryvist-{service}-backups/rw",
            "optional": True,
        }
    ]


@pytest.mark.parametrize("service", ["homebox", "nautobot"])
def test_backblaze_path_has_exact_external_grants_and_no_wildcard(service):
    policy = _render_apps_policy(_read_apps(_yaml(NAMES_FILE)))

    for kind in ("data", "metadata"):
        assert (
            f'path "secrets-external/{kind}/backblaze/dryvist-{service}-backups/rw" {{\n'
            '  capabilities = ["read"]\n}'
        ) in policy
    assert 'path "secrets-external/data/backblaze/*"' not in policy
    assert 'path "secrets-external/metadata/backblaze/*"' not in policy


def test_opencode_key_has_one_exact_external_read_grant():
    policy = _render_apps_policy(_read_apps(_yaml(NAMES_FILE)))

    assert (
        'path "secrets-external/data/ai/saas/opencode" {\n'
        '  capabilities = ["read"]\n}'
    ) in policy
    assert 'path "secrets-external/data/ai/saas/*"' not in policy
    assert 'path "secrets-external/data/ai/*"' not in policy


def test_grafana_alerts_domain_reads_one_exact_external_leaf_for_the_apps_reader():
    domain = _domain("grafana-alerts")

    assert domain["credential_domain"] == "apps"
    assert domain["paths"] == [
        {
            "mount": "secrets-external",
            "path": "slack/homelab-ops/rw",
            "optional": True,
        }
    ]


def test_grafana_alerts_path_has_exact_read_only_data_and_metadata_grants():
    policy = _render_apps_policy(_read_apps(_yaml(NAMES_FILE)))
    grants = _policy_grants(policy)

    for kind in ("data", "metadata"):
        assert (
            f'path "secrets-external/{kind}/platform/slack-ops" {{\n'
            '  capabilities = ["read"]\n}'
        ) in policy
        assert (
            f'path "secrets-external/{kind}/slack/homelab-ops/rw" {{\n'
            '  capabilities = ["read"]\n}'
        ) in policy
    assert {
        ("secrets-external/data/platform/slack-ops", ("read",)),
        ("secrets-external/metadata/platform/slack-ops", ("read",)),
        ("secrets-external/data/slack/homelab-ops/rw", ("read",)),
        ("secrets-external/metadata/slack/homelab-ops/rw", ("read",)),
    } <= grants
    assert not any(
        WRITE_CAPABILITIES.intersection(capabilities)
        for path, capabilities in grants
        if "slack-ops" in path or "slack/homelab-ops" in path
    )
    assert 'path "secrets-external/data/platform/*"' not in policy
    assert 'path "secrets-external/metadata/platform/*"' not in policy
    assert 'path "secrets-external/data/slack/*"' not in policy
    assert 'path "secrets-external/metadata/slack/*"' not in policy
    assert 'path "secrets-external/data/*"' not in policy


def test_agentmail_admin_key_is_the_only_admin_mount_grant_and_read_only():
    grants = _policy_grants(_render_apps_policy(_read_apps(_yaml(NAMES_FILE))))

    assert {path: caps for path, caps in grants if path.startswith("admin/")} == {
        "admin/data/ext-ai/agentmail/main/management": ("read",),
    }
