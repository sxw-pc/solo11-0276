import unittest
from policyspread.receipt_probe import probe
from policyspread.preface_witness import acceptance_tape


class ReceiptProbeTests(unittest.TestCase):
    def test_exact_policy_court_and_independent_limits(self):
        result = probe()
        self.assertEqual(result["all_production"]["decision"], "domain_effective")
        self.assertEqual(result["all_duty"]["decision"], "domain_excepted")
        self.assertEqual(result["all_duty"]["missing"], ["b"])
        for key in ("ordinary_production", "ordinary_duty"):
            self.assertEqual(result[key]["decision"], "reader_budget_exhausted")
        self.assertEqual(result["certified"]["production"]["read"], ["gate", "bridge"])
        self.assertEqual(result["certified"]["duty"]["read"], [])
        self.assertEqual(result["certified"]["duty"]["decision"], "domain_excepted")
        self.assertEqual(result["same_low_reel"]["without_last_rule"]["decision"], "domain_partial")
        self.assertEqual(result["same_low_reel"]["with_all_rules"]["decision"], "invalid_manifest")

    def test_explicit_weight_and_outcome_frontier(self):
        self.assertEqual(acceptance_tape()["production"]["read"],["gate","bridge"])
