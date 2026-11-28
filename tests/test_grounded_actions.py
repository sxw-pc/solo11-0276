import unittest
from policyspread.grounded_actions_audit import audit


class GroundedActionsTests(unittest.TestCase):
    def test_actual_grounding_and_false_fixed_point(self):
        witness = audit()
        self.assertEqual(witness["production"]["grounding"], [["water"],["check"],["rotate"]])
        self.assertEqual(witness["reserve"]["grounding"][-2:], [["link"],["relay"]])
        self.assertEqual(witness["classical"]["rejected"]["unsupported"], ["link","relay"])
        self.assertEqual(witness["changed_ack"]["decision"], "domain_not_effective")

    def test_same_proposal_requires_a_real_external_support(self):
        from policyspread.grounded_support_audit import support_transition

        checked = support_transition()
        self.assertFalse(checked["balance_present"])
        self.assertEqual(checked["before"]["receipt"]["unsupported"], ["link", "relay"])
        self.assertEqual(checked["after"]["waves"][-2:], [["link"], ["relay"]])
