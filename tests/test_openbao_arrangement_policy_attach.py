"""AppRoles carry their arrangement policy only when their identity has a grant.

These render the real `openbao_approle_cli_parameters` default with an arrangement
document supplied, the way the converge loads it from OpenBao KV.
"""

import os
import unittest
from unittest import mock

from test_openbao_hatchet_killtest_policy_reach import REQUIRED_ENV, render, role_defaults

ENV = {"OPENBAO_MANAGEMENT_CIDRS": "192.0.2.0/24", "OPENBAO_WORKSTATION_CIDRS": "198.51.100.0/24"}


def _policies(name, arrangement):
    with mock.patch.dict(os.environ, {**REQUIRED_ENV, **ENV}):
        rendered = render(
            {**role_defaults(), "openbao_arrangement": arrangement},
            "{{ openbao_approle_cli_parameters['%s'].token_policies }}" % name,
        )
    return rendered.split(",")


class ArrangementPolicyAttach(unittest.TestCase):
    def test_a_granted_identity_carries_its_own_policy_and_its_arrangement_policy(self):
        arrangement = {
            "identities": {"media": {"class": "automation", "login": "approle"}},
            "grants": [{"identity": "media"}],
        }
        policies = _policies("media", arrangement)
        self.assertIn("media", policies)
        self.assertIn("arrangement-media", policies)
        self.assertEqual(len(policies), len(set(policies)))

    def test_an_unlisted_identity_carries_no_arrangement_policy(self):
        arrangement = {"identities": {"media": {"class": "automation", "login": "approle"}}}
        policies = _policies("monitoring", arrangement)
        self.assertFalse([p for p in policies if p.startswith("arrangement-")])

    def test_a_granted_seed_writer_carries_only_its_own_policy(self):
        arrangement = {
            "identities": {"authelia-signing-writer": {"class": "automation", "login": "approle"}},
            "grants": [{"identity": "authelia-signing-writer"}],
        }
        policies = _policies("authelia-signing-writer", arrangement)
        self.assertEqual(policies, ["authelia-signing-writer"])

    def test_no_arrangement_document_attaches_nothing(self):
        policies = _policies("media", {})
        self.assertEqual(policies, ["media"])


if __name__ == "__main__":
    unittest.main()
