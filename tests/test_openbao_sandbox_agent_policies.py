"""Sandbox and Dify agent policies render their declared leaves and token sets."""

from pathlib import Path
import re
import unittest

from jinja2 import Environment, FileSystemLoader
from jinja2.nativetypes import NativeEnvironment
import yaml

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "roles" / "openbao" / "templates"
IDENTITY_DEFAULTS = ROOT / "roles" / "openbao" / "defaults" / "main" / "05l-dify-agent-identities.yml"
IDENTITIES = yaml.safe_load(IDENTITY_DEFAULTS.read_text(encoding="utf-8"))
AGENT_DEFAULTS_PATH = ROOT / "roles" / "openbao" / "defaults" / "main" / "03b-github-app-mounts.yml"
AGENT_DEFAULTS = yaml.safe_load(AGENT_DEFAULTS_PATH.read_text(encoding="utf-8"))
SANDBOX_IDENTITIES_PATH = ROOT / "roles" / "openbao" / "defaults" / "main" / "05j-sandbox-agent-identities.yml"
SANDBOX_IDENTITIES = yaml.safe_load(SANDBOX_IDENTITIES_PATH.read_text(encoding="utf-8"))
SET_CHECKS = ROOT / "roles" / "openbao" / "tasks" / "init" / "05b-github-app-set-checks.yml"
DIFY_AGENT_POLICY_NAMES = [
    value
    for name, value in IDENTITIES.items()
    if name.startswith("openbao_dify_agent_")
    and name.endswith("_policy_name")
    and value not in {
        "agent-pr-keeper",
        "agent-github-clerk",
        "agent-merge-steward",
        "agent-zammad-triage",
    }
]
POLICIES = (
    "sandbox-agent-read-policy.hcl.j2",
    "sandbox-agent-write-policy.hcl.j2",
)
PUBLIC_TOKEN_POLICIES = {
    **{
        f"sandbox-{tool}-{tier}-policy.hcl.j2": f"public-{tier}"
        for tool in ("agent", "opencode", "cursor", "zcode")
        for tier in ("read", "write")
    },
    "open-llm-policy.hcl.j2": "public-write",
}


def _owner_key(owner):
    return f"OPENBAO_GITHUB_AGENTS_{owner.upper().replace('-', '_')}_INSTALLATION_ID"


def _owner_values(platform_env):
    environment = NativeEnvironment()
    environment.filters["combine"] = lambda first, second: {**first, **second}
    environment.filters["items2dict"] = lambda items, key_name, value_name: {
        item[key_name]: item[value_name] for item in items
    }
    values = {**AGENT_DEFAULTS, **IDENTITIES, "openbao_platform_env": platform_env}
    for name in (
        "openbao_github_agents_owner_installation_ids",
        "openbao_github_agents_installation_id",
        "openbao_github_agents_owner_permission_sets",
        "openbao_github_agents_claude_session_permission_sets",
        "openbao_github_agents_permission_sets",
        "openbao_github_agents_set_permissions",
    ):
        values[name] = environment.from_string(AGENT_DEFAULTS[name]).render(**values)
    return values


def _render(policy, owner_permission_sets=(), installation_id=""):
    environment = Environment(loader=FileSystemLoader(TEMPLATES))
    environment.filters["comment"] = lambda value: "# " + str(value)
    return environment.get_template(policy).render(
        ansible_managed="managed",
        openbao_kv_mount="secret",
        openbao_github_agents_mount="github-agents",
        openbao_github_agents_installation_id=installation_id,
        openbao_github_agents_owner_permission_sets=owner_permission_sets,
        openbao_github_agents_raw_mint_permissions=AGENT_DEFAULTS[
            "openbao_github_agents_raw_mint_permissions"
        ],
        **SANDBOX_IDENTITIES,
        **IDENTITIES,
    )


class AgentPolicies(unittest.TestCase):
    def test_empty_owner_installation_id_skips_sets_and_reports_the_env_key(self):
        values = _owner_values({
            _owner_key("dryvist"): "configured",
            _owner_key("jpe-nix"): "",
        })
        generated_names = [
            item["name"]
            for item in values["openbao_github_agents_owner_permission_sets"]
        ]
        self.assertCountEqual(generated_names, [
            "public-read-dryvist",
            "public-write-dryvist",
        ])
        mount_sets = values["openbao_github_agents_permission_sets"]
        self.assertCountEqual(
            [item["name"] for item in mount_sets if item["name"].startswith("public-")],
            ["public-read", "public-write", "public-read-dryvist", "public-write-dryvist"],
        )
        self.assertNotIn("public-read-jpe-nix", values["openbao_github_agents_set_permissions"])

        tasks = yaml.safe_load(SET_CHECKS.read_text(encoding="utf-8"))
        debug = next(task for task in tasks if task["name"].startswith(
            "Report GitHub agents owners without installation IDs"
        ))
        self.assertIn("absent or empty", debug["ansible.builtin.debug"]["msg"])
        self.assertIn("item.value | string | trim | length == 0", debug["when"])

    def test_policy_render_lists_exactly_the_generated_owner_names(self):
        values = _owner_values({
            _owner_key("JacobPEvans-ai"): "configured",
            _owner_key("jpe-nix"): "configured",
            _owner_key("jpe-cribl"): "",
        })
        owner_sets = values["openbao_github_agents_owner_permission_sets"]
        owner_names = [item["name"] for item in owner_sets]
        self.assertCountEqual(owner_names, [
            "public-read-jacobpevans-ai",
            "public-write-jacobpevans-ai",
            "public-read-jpe-nix",
            "public-write-jpe-nix",
        ])
        for permission_set in owner_sets:
            owner = permission_set["public_repos_of"]
            self.assertEqual(
                permission_set["installation_id"],
                values["openbao_github_agents_owner_installation_ids"][owner],
            )
            self.assertEqual(
                values["openbao_github_agents_set_permissions"][permission_set["name"]],
                permission_set["permissions"],
            )

        tasks = yaml.safe_load(SET_CHECKS.read_text(encoding="utf-8"))
        sandbox_check = next(
            task
            for task in tasks
            if task["name"].startswith("Assert the sandbox sets are public-only")
        )
        for permission_set in values["openbao_github_agents_permission_sets"]:
            if not permission_set["name"].startswith("public-"):
                continue
            for assertion in sandbox_check["ansible.builtin.assert"]["that"]:
                with self.subTest(
                    permission_set=permission_set["name"], assertion=assertion
                ):
                    result = NativeEnvironment().from_string(
                        "{{ " + assertion + " }}"
                    ).render(**values, item=permission_set)
                    self.assertTrue(result)

        for policy, set_prefix in PUBLIC_TOKEN_POLICIES.items():
            with self.subTest(policy=policy):
                rendered = _render(
                    policy,
                    owner_permission_sets=owner_sets,
                    installation_id=values["openbao_github_agents_installation_id"],
                )
                token_paths = [
                    path
                    for path in re.findall(r'path "([^"]+)"', rendered)
                    if path.startswith("github-agents/token/public-")
                ]
                expected = [
                    f"github-agents/token/{name}"
                    for name in owner_names
                    if name.startswith(f"{set_prefix}-")
                ]
                if policy != "open-llm-policy.hcl.j2":
                    expected.insert(0, f"github-agents/token/{set_prefix}")
                self.assertCountEqual(token_paths, expected)
                grants = re.findall(
                    r'path "([^"]+)" \{\s*capabilities = \[([^\]]+)\]\s*\}',
                    rendered,
                )
                self.assertCountEqual(
                    [grant for grant in grants if grant[0] in token_paths],
                    [(path, '"create", "update"') for path in expected],
                )

    def test_policies_do_not_read_external_secrets_or_wildcard_secret_paths(self):
        for policy in POLICIES:
            with self.subTest(policy=policy):
                rendered = _render(policy)
                self.assertNotIn("secrets-external", rendered)
                self.assertIsNone(
                    re.search(r'path "secret/(?:data|metadata)/[^"*+]*[*+][^"]*"', rendered)
                )

    def test_read_policy_reads_both_sandbox_leaves_and_the_read_token_set(self):
        rendered = _render(POLICIES[0])
        self.assertCountEqual(
            re.findall(
                r'path "([^"]+)" \{\s*capabilities = \[([^\]]+)\]\s*\}', rendered
            ),
            [
                ("secret/data/apps/sandbox-agent", '"read"'),
                ("secret/data/apps/sandbox-agent-router", '"read"'),
                ("github-agents/token/public-read", '"create", "update"'),
            ],
        )
        self.assertNotIn('path "github-agents/token/public-write"', rendered)

    def test_write_policy_reads_both_sandbox_leaves_and_mints_write_tokens(self):
        rendered = _render(POLICIES[1])
        self.assertCountEqual(
            re.findall(r'path "([^"]+)"', rendered),
            [
                "secret/data/apps/sandbox-agent",
                "secret/data/apps/sandbox-agent-router",
                "github-agents/token/public-write",
            ],
        )
        self.assertCountEqual(
            re.findall(
                r'path "([^"]+)" \{\s*capabilities = \[([^\]]+)\]\s*\}',
                rendered,
            ),
            [
                ("secret/data/apps/sandbox-agent", '"read"'),
                ("secret/data/apps/sandbox-agent-router", '"read"'),
                ("github-agents/token/public-write", '"create", "update"'),
            ],
        )
        self.assertNotIn("secrets-external", rendered)
        self.assertIsNone(
            re.search(r'path "secret/(?:data|metadata)/[^"*+]*[*+][^"]*"', rendered)
        )
        self.assertNotIn('path "secret/metadata', rendered)
        self.assertNotIn('path "github-agents/token/public-read"', rendered)

    def test_per_tool_policies_have_only_their_exact_grants(self):
        credentials = {
            "zcode": ["secrets-external/data/ai/saas/zai", "ext-ai/data/zai/main/rw",
                      "config/data/zai/main"],
            "opencode": ["secret/data/apps/sandbox-agent-router"],
            "cursor": ["secrets-external/data/ai/saas/cursor", "ext-ai/data/cursor/main/rw"],
        }
        for tool, own in credentials.items():
            for tier in ("read", "write"):
                with self.subTest(tool=tool, tier=tier):
                    rendered = _render(f"sandbox-{tool}-{tier}-policy.hcl.j2")
                    paths = re.findall(r'path "([^"]+)"', rendered)
                    grants = re.findall(
                        r'path "([^"]+)" \{\s*capabilities = \[([^\]]+)\]\s*\}', rendered
                    )
                    self.assertEqual(paths, [*own, f"github-agents/token/public-{tier}"])
                    self.assertEqual(grants, [
                        *((c, '"read"') for c in own),
                        (f"github-agents/token/public-{tier}", '"create", "update"'),
                    ])
                    for other_tool, other in credentials.items():
                        if other_tool != tool:
                            self.assertFalse(set(other) & set(paths))
                    self.assertEqual([p for p in paths if p.startswith("secret/data/apps/")],
                                     own if tool == "opencode" else [])
                    self.assertFalse(any("llm-router" in p or p.startswith("sys/")
                                         or "/metadata/" in p or "*" in p for p in paths))
                    self.assertNotIn('"list"', rendered)
                    # The only external ai/saas leaf a tool policy may read is
                    # its own credential; no sibling provider leaf is reachable.
                    self.assertEqual([p for p in paths if "/ai/saas/" in p],
                                     [c for c in own if "/ai/saas/" in c])

    def test_fleet_agent_policies_mint_only_their_named_set(self):
        for name in DIFY_AGENT_POLICY_NAMES:
            with self.subTest(name=name):
                rendered = _render(f"{name}-policy.hcl.j2")
                path = f"github-agents/token/{name}"
                paths = re.findall(r'path "([^"]+)"', rendered)
                grants = re.findall(
                    r'path "([^"]+)" \{\s*capabilities = \[([^]]+)\]\s*\}',
                    rendered,
                )
                self.assertEqual(paths, [path])
                self.assertEqual(grants, [(path, '"create", "update"')])
                self.assertFalse(any(
                    p.startswith(("secret/data/", "secret/metadata/", "sys/"))
                    or "*" in p or (p.startswith("github-agents/token/") and p != path)
                    for p in paths
                ))

    def test_zammad_triage_policy_reads_only_its_runtime_leaf(self):
        rendered = _render("agent-zammad-triage-policy.hcl.j2")
        leaf = "secret/data/ai/dify/agent-runtime/zammad-triage"
        grants = re.findall(r'path "([^"]+)" \{\s*capabilities = \[([^]]+)\]\s*\}', rendered)
        self.assertEqual(re.findall(r'path "([^"]+)"', rendered), [leaf])
        self.assertEqual(grants, [(leaf, '"read"')])


if __name__ == "__main__":
    unittest.main()
