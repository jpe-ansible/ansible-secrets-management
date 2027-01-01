"""The Hatchet work loop mints its GitHub tokens and reads its Slack app, from its worker hosts only."""

import re

import pytest
from test_openbao_hatchet_eval_status_policy import ROOT, _defaults, _render
from test_openbao_open_llm_bind import passes

NAME = "hatchet-work-loop"
TEMPLATE = ROOT / "roles/openbao/templates/hatchet-work-loop-policy.hcl.j2"
BIND_TASK = "Assert the hatchet-work-loop bind, when supplied, lists single addresses as /32"


def test_policy_mints_its_github_tokens_and_reads_the_tokens_of_its_own_slack_app():
    github = _defaults("03-github-engine.yml")
    slack = _defaults("04-oauth-engine.yml")
    set_name = github["openbao_github_work_loop_read_set_name"]
    (read_set,) = _render(
        github["openbao_github_work_loop_read_permission_sets"],
        {"openbao_github_work_loop_read_set_name": set_name, "openbao_github_openhands_app_id": "fixture"},
    )
    policy = _render(
        TEMPLATE.read_text(encoding="utf-8"),
        {
            "ansible_managed": "test fixture",
            "openbao_github_work_loop_read_set_name": set_name,
            "openbao_github_permission_sets": [
                {"name": name, "mount": "github-openhands"} for name in (set_name, "other-set")
            ],
            "openbao_github_merge_mount": "github-merge",
            "openbao_github_work_loop_merge_repos": ["org-one/repo-a", "org-two/repo-b"],
            "openbao_github_work_loop_merge_permissions": github["openbao_github_work_loop_merge_permissions"],
            "openbao_oauthapp_mount": slack["openbao_oauthapp_mount"],
            "openbao_oauthapp_slack_apps": slack["openbao_oauthapp_slack_apps"],
        },
    )

    assert '"org_name" = ["org-one", "org-two"]' in policy
    assert '"permissions" = [{ "contents" = "write", "pull_requests" = "write" }]' in policy
    assert '"repositories" = [["repo-a"], ["repo-b"]]' in policy
    assert read_set["permissions"] == {"metadata": "read"}
    assert (read_set["org_name"], read_set["repositories"]) == ("jpe-ansible", ["ansible-collection-platform"])
    assert "installation_id" not in read_set
    assert re.findall(r'(?m)^path "([^"]+)"', policy) == [
        f"github-openhands/token/{set_name}",
        "github-merge/token",
        "oauthapp/creds/slack-work-loop-bot",
        "oauthapp/creds/slack-work-loop-app",
    ]
    assert "openbao_github_work_loop_read_permission_sets" not in github["openbao_github_admin_permission_sets"]


def test_identity_is_a_rotated_host_login_with_a_short_token():
    roles = _defaults("07b-base-approles.yml")["openbao_base_approles_core"]
    role = next(item for item in roles if item["name"] == "{{ openbao_hatchet_work_loop_approle_name }}")
    ttls = _defaults("08a-admin-and-ttls.yml")

    assert role["secret_id_bound_cidrs"] == "{{ openbao_hatchet_work_loop_secret_id_cidr }}"
    assert role["token_ttl"] == "15m"
    assert ttls["openbao_approle_secret_id_ttl_overrides_base"][NAME] == (
        "{{ openbao_host_held_secret_id_ttl }}"
    )
    assert ttls["openbao_approle_secret_id_num_uses_overrides"][NAME] == 0
    names = _defaults("05c-terrakube-and-remaining-domain-names.yml")
    assert "openbao_hatchet_work_loop_approle_name" in names["openbao_secrets_domain_approle_names"]
    assert role["name"] not in names["openbao_host_secret_zero_approle_names"]


@pytest.mark.parametrize(
    ("cidr", "valid"),
    [
        ("192.0.2.30/32", True),
        ("192.0.2.30/32,192.0.2.31/32", True),
        ("192.0.2.0/24", False),
        ("192.0.2.30/32,0.0.0.0/0", False),
    ],
)
def test_bind_lists_single_hosts(cidr, valid):
    assert passes(cidr, BIND_TASK, "openbao_hatchet_work_loop_secret_id_cidr") is valid
