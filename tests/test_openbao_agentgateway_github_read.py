"""The API gateway may mint only the read set for public repositories."""

import pytest

from openbao_reconcile_bounds_helpers import (
    TEMPLATES,
    _attached_stanzas,
    _effective_policy_union,
    _render_value,
)
from test_openbao_agentgateway_openhands_mint import (
    _gateway_identity,
    _named,
    gateway_defaults,  # noqa: F401 - pytest fixture
)

NAME = "agentgateway-github-read"


def test_identity_is_absent_without_the_gateway_address(gateway_defaults):  # noqa: F811
    roles, policies = _gateway_identity(gateway_defaults, "")

    assert _named(roles, NAME) == []
    assert _named(policies, NAME) == []


def test_identity_is_bound_short_lived_and_rotated(gateway_defaults):  # noqa: F811
    roles, _policies = _gateway_identity(gateway_defaults, "192.0.2.30/32")
    role, = _named(roles, NAME)
    ttls = _render_value(gateway_defaults, "{{ openbao_approle_secret_id_ttl_overrides }}")
    rotated = _render_value(gateway_defaults, "{{ openbao_secrets_domain_approle_names }}")

    assert role["policy"] == NAME
    assert role["secret_id_bound_cidrs"] == "192.0.2.30/32"
    assert role["token_ttl"] == role["token_max_ttl"] == "1h"
    assert ttls[NAME] == _render_value(gateway_defaults, "{{ openbao_rotated_domain_secret_id_ttl }}")
    assert rotated.count(NAME) == 1


@pytest.mark.parametrize(("path", "allowed"), [
    ("github-agents/token/public-read", {"read"}),
    ("github-agents/token/public-write", set()),
    ("github-agents/token", set()),
    ("github-agents/permissionset/public-read", set()),
    ("github-openhands/token/openhands-pilot-example-org-fixture-repo", set()),
    ("secret/data/apps/agentgateway", set()),
])
def test_policy_grants_one_path_only(gateway_defaults, path, allowed):  # noqa: F811
    roles, policies = _gateway_identity(gateway_defaults, "192.0.2.30/32")
    stanzas = _attached_stanzas(gateway_defaults, roles, policies, NAME)

    assert [list(policy) for policy in stanzas] == [["github-agents/token/public-read"]]
    assert _effective_policy_union(stanzas, path) == allowed
