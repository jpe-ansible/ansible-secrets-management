"""The uicheck OIDC role binds both repository owners and reconciles idempotently."""

import json

import yaml

from test_openbao_select import ROLE, condition, render, task


DEFAULTS = yaml.safe_load(
    (ROLE / "defaults/main/05f-uicheck.yml").read_text(encoding="utf-8")
)
RECONCILE_TASK = task(
    "Reconcile the uicheck OIDC role", ROLE / "tasks/init/09c-github-oidc.yml"
)
AUDIENCE = "https://github.com/dryvist"
WORKFLOW = ".github/workflows/_ui-live.yml@refs/heads/main"
OLD_REF = f"dryvist/ai-workflows-testing/{WORKFLOW}"
NEW_REF = f"JacobPEvans-ai/ai-workflows-testing/{WORKFLOW}"


def _variables():
    values = {**DEFAULTS, "openbao_github_oidc_audience": AUDIENCE}
    values["_uicheck_role_claims"] = render(
        RECONCILE_TASK["vars"]["_uicheck_role_claims"], values
    )
    values["_uicheck_role_audiences"] = render(
        RECONCILE_TASK["vars"]["_uicheck_role_audiences"], values
    )
    return values


def _payload():
    rendered = render(RECONCILE_TASK["ansible.builtin.command"]["stdin"], _variables())
    return json.loads(rendered) if isinstance(rendered, str) else rendered


def _accepts(bound_claims, presented):
    return all(presented[name] in expected for name, expected in bound_claims.items())


def _reconcile_needed(live):
    drift = next(c for c in RECONCILE_TASK["when"] if "_uicheck_role_live" in c)
    return condition(drift, {
        **_variables(),
        "openbao_github_oidc_uicheck_role_current": {"rc": 0},
        "_uicheck_role_live": live,
        "_uicheck_token_ttl_s": 600,
        "_uicheck_token_max_ttl_s": 900,
    })


def test_uicheck_accepts_the_workflow_under_either_owner():
    bound_claims = _payload()["bound_claims"]
    for ref, owner in ((OLD_REF, "dryvist"), (NEW_REF, "JacobPEvans-ai")):
        assert _accepts(bound_claims, {"job_workflow_ref": ref, "repository_owner": owner})


def test_uicheck_refuses_an_unlisted_owner_calling_an_allowed_workflow():
    bound_claims = _payload()["bound_claims"]
    assert not _accepts(bound_claims, {"job_workflow_ref": NEW_REF, "repository_owner": "someone-else"})


def test_uicheck_refuses_an_unlisted_workflow_from_an_allowed_owner():
    bound_claims = _payload()["bound_claims"]
    assert not _accepts(bound_claims, {
        "job_workflow_ref": f"someone-else/ai-workflows-testing/{WORKFLOW}",
        "repository_owner": "JacobPEvans-ai",
    })


def test_uicheck_audiences_keep_the_base_audience_first():
    assert _payload()["bound_audiences"] == [AUDIENCE, "https://github.com/JacobPEvans-ai"]


def test_uicheck_reconcile_is_idempotent_for_list_claims():
    payload = _payload()
    live = {
        "bound_audiences": payload["bound_audiences"],
        "bound_claims": payload["bound_claims"],
        "bound_claims_type": "string",
        "user_claim": "job_workflow_ref",
        "token_policies": [payload["token_policies"]],
        "token_ttl": 600,
        "token_max_ttl": 900,
    }
    assert not _reconcile_needed(live)
    assert _reconcile_needed({**live, "bound_claims": {
        "job_workflow_ref": OLD_REF, "repository_owner": "dryvist",
    }})
