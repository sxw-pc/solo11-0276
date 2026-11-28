import json
import unittest

from policyspread.preface_witness import acceptance_tape
from policyspread.receipt_desk import complete, individual_bound
from policyspread.receipt_frontier import (MAX_UIDS, frontier, journal_version,
                                           summarize, verify)
from policyspread.receipt_probe import load


def fixture_parts():
    fixture, commands = load()
    return fixture["journal"], fixture["production"], fixture["duty"], commands


def low_reel(journal, drop_last_rule=False):
    low = {"gate": True, "bridge": True, "a": False, "b": True, "c": True, "d": False}
    reel = {**journal, "receipts": [{"uid": uid, "installed": installed}
                                    for uid, installed in low.items()]}
    if drop_last_rule:
        reel = {**reel, "bundles": journal["bundles"][:-1]}
    return reel


class FrontierSignTests(unittest.TestCase):
    def test_production_signs_effective_after_two_reads(self):
        journal, production, _, commands = fixture_parts()
        receipt = frontier(journal, production, commands)
        self.assertEqual(receipt["kind"], "frontier_receipt")
        self.assertEqual(receipt["decision"], "domain_effective")
        self.assertEqual(receipt["read"], ["gate", "bridge"])
        self.assertEqual(receipt["evidence"], {"gate": True, "bridge": True})
        self.assertEqual(receipt["missing_seen"], [])
        self.assertEqual(receipt["missing_options"], [[]])
        self.assertEqual(receipt["bundles"], journal["bundles"])
        self.assertEqual(receipt["nodes"],
                         [[node["uid"], node["weight"]] for node in journal["nodes"]])
        proof = receipt["proof"]
        self.assertEqual(proof["continuations"], 2)
        self.assertEqual(proof["decisions"], {"domain_effective": 2})
        self.assertEqual(proof["weight_range"], [12, 12])
        self.assertEqual(proof["court_checked"], "all")
        self.assertEqual(proof["court"], {"decision": "domain_effective", "missing": []})
        report = verify(receipt, journal, production, commands)
        self.assertTrue(report["verified"], report["reasons"])
        self.assertEqual(report["decision"], "domain_effective")

    def test_duty_signs_excepted_with_zero_reads(self):
        journal, _, duty, commands = fixture_parts()
        receipt = frontier(journal, duty, commands)
        self.assertEqual(receipt["kind"], "frontier_receipt")
        self.assertEqual(receipt["decision"], "domain_excepted")
        self.assertEqual(receipt["read"], [])
        self.assertEqual(receipt["evidence"], {})
        self.assertEqual(receipt["missing_seen"], [])
        self.assertNotIn("missing", receipt)  # the early sign-off names no specific gap
        options = receipt["missing_options"]
        self.assertEqual(options, [["a"], ["b"], ["gate", "a"], ["gate", "b"]])
        for option in options:  # the conditional gap survives: at least one of a/b
            self.assertTrue("a" in option or "b" in option)
        proof = receipt["proof"]
        self.assertEqual(proof["continuations"], 8)
        self.assertEqual(proof["decisions"], {"domain_excepted": 8})
        self.assertEqual(proof["weight_range"], [6, 12])
        self.assertTrue(proof["lease_active"])
        self.assertEqual(proof["court_checked"], "all")
        report = verify(receipt, journal, duty, commands)
        self.assertTrue(report["verified"], report["reasons"])
        self.assertEqual(report["decision"], "domain_excepted")

    def test_earliest_prefix_is_shortest(self):
        journal, production, _, commands = fixture_parts()
        receipt = frontier(journal, production, commands, limit=6)
        self.assertEqual(receipt["read"], ["gate", "bridge"])

    def test_lease_window_governs_exemption(self):
        journal, _, duty, commands = fixture_parts()
        late = {**journal, "at": 36}  # outside the [25, 35) maintenance lease
        receipt = frontier(late, duty, commands)
        self.assertEqual(receipt["decision"], "domain_partial")
        self.assertEqual(receipt["read"], [])
        self.assertTrue(verify(receipt, late, duty, commands)["verified"])
        self.assertEqual(complete(late, duty, commands)["decision"], "domain_partial")


class OrdinaryRouteTests(unittest.TestCase):
    def test_independent_weight_routes_retreat_at_two_reads(self):
        journal, production, duty, _ = fixture_parts()
        for contract in (production, duty):
            result = individual_bound(journal, contract)
            self.assertEqual(result["decision"], "reader_budget_exhausted")
            self.assertEqual(result["read"], ["gate", "bridge"])
            self.assertEqual(result["bounds"], [6, 18])

    def test_one_read_still_has_opposite_continuations(self):
        journal, production, _, commands = fixture_parts()
        summary = summarize(journal, production, {"gate": True})
        self.assertTrue(summary["satisfiable"])
        self.assertTrue(summary["effective_possible"])
        self.assertTrue(summary["ineffective_possible"])
        self.assertFalse(summary["stable"])
        self.assertEqual(summary["decisions"],
                         {"domain_effective": 2, "domain_partial": 2})
        refusal = frontier(journal, production, commands, limit=1)
        self.assertEqual(refusal["kind"], "frontier_refusal")
        self.assertEqual(refusal["decision"], "reader_budget_exhausted")
        self.assertEqual(refusal["read"], ["gate"])
        self.assertTrue(verify(refusal, journal, production, commands)["verified"])


class SignOffChangeTests(unittest.TestCase):
    def test_dropped_group_invalidates_two_read_proof(self):
        journal, production, _, commands = fixture_parts()
        old = frontier(journal, production, commands)
        self.assertEqual(old["decision"], "domain_effective")
        dropped = {**journal, "bundles": journal["bundles"][:-1]}
        refusal = frontier(dropped, production, commands)
        self.assertEqual(refusal["kind"], "frontier_refusal")
        self.assertEqual(refusal["decision"], "reader_budget_exhausted")
        self.assertEqual(refusal["read"], ["gate", "bridge"])
        self.assertNotEqual(journal_version(dropped), old["version"]["journal"])
        report = verify(old, dropped, production, commands)
        self.assertFalse(report["verified"])  # the old success must not be reused
        self.assertIsNone(report["decision"])
        self.assertIn("version_mismatch", report["reasons"])

    def test_low_coverage_continuation_reruns(self):
        journal, production, _, commands = fixture_parts()
        with_all = low_reel(journal)
        without_last = low_reel(journal, drop_last_rule=True)
        self.assertEqual(complete(with_all, production, commands)["decision"],
                         "invalid_manifest")
        self.assertEqual(complete(without_last, production, commands)["decision"],
                         "domain_partial")
        receipt = frontier(without_last, production, commands, limit=6)
        self.assertEqual(receipt["kind"], "frontier_receipt")
        self.assertEqual(receipt["decision"], "domain_partial")
        self.assertEqual(receipt["read"], ["gate", "bridge", "a", "b", "c", "d"])
        self.assertEqual(receipt["proof"]["weight_range"], [10, 10])
        self.assertTrue(verify(receipt, without_last, production, commands)["verified"])
        refusal = frontier(without_last, production, commands)
        self.assertEqual(refusal["decision"], "reader_budget_exhausted")


class RefusalTests(unittest.TestCase):
    def test_contradictory_signoff_never_signs(self):
        journal, production, _, commands = fixture_parts()
        bad = {**journal,
               "bundles": journal["bundles"] + [{"uids": ["a", "b"], "installed": 2}]}
        refusal = frontier(bad, production, commands, limit=6)
        self.assertEqual(refusal["kind"], "frontier_refusal")
        self.assertEqual(refusal["decision"], "invalid_manifest")
        self.assertEqual(refusal["read"], [])
        self.assertNotIn("court", refusal["proof"])
        report = verify(refusal, bad, production, commands)
        self.assertTrue(report["verified"], report["reasons"])

    def test_impossible_count_never_signs(self):
        journal, production, _, commands = fixture_parts()
        bad = {**journal,
               "bundles": journal["bundles"] + [{"uids": ["a", "b"], "installed": 3}]}
        refusal = frontier(bad, production, commands, limit=6)
        self.assertEqual(refusal["decision"], "invalid_manifest")
        self.assertTrue(verify(refusal, bad, production, commands)["verified"])

    def test_reel_contradicting_signoff_never_signs(self):
        journal, production, _, commands = fixture_parts()
        dropped = {**journal, "bundles": journal["bundles"][:-1]}
        pieces = {piece["uid"]: dict(piece) for piece in dropped["receipts"]}
        # a uninstalled forces b and c installed; the doctored reel still says c is not.
        pieces["a"]["installed"] = False
        pieces["b"]["installed"] = True
        pieces["c"]["installed"] = False
        pieces["d"]["installed"] = False
        bad = {**dropped, "receipts": [pieces[uid] for uid in
                                       ("gate", "bridge", "a", "b", "c", "d")]}
        refusal = frontier(bad, production, commands, limit=6)
        self.assertEqual(refusal["kind"], "frontier_refusal")
        self.assertEqual(refusal["decision"], "invalid_manifest")
        self.assertEqual(refusal["read"], ["gate", "bridge", "a", "b", "c"])
        self.assertEqual(set(refusal["evidence"]), set(refusal["read"]))
        self.assertTrue(verify(refusal, bad, production, commands)["verified"])

    def test_over_quota_never_signs(self):
        journal, production, _, commands = fixture_parts()
        for limit in (0, 1):
            refusal = frontier(journal, production, commands, limit=limit)
            self.assertEqual(refusal["kind"], "frontier_refusal")
            self.assertEqual(refusal["decision"], "reader_budget_exhausted")
            self.assertEqual(len(refusal["read"]), limit)
            self.assertTrue(verify(refusal, journal, production, commands)["verified"])

    def test_missing_seen_reports_only_actually_read_gaps(self):
        journal, production, _, commands = fixture_parts()
        pieces = [dict(piece) for piece in journal["receipts"]]
        pieces[0]["installed"] = False  # gate read as not installed
        dim = {**journal, "receipts": pieces}
        receipt = frontier(dim, production, commands)
        self.assertEqual(receipt["decision"], "domain_partial")
        self.assertEqual(receipt["read"], ["gate"])
        self.assertEqual(receipt["missing_seen"], ["gate"])
        self.assertTrue(verify(receipt, dim, production, commands)["verified"])


class ColdVerifyTests(unittest.TestCase):
    def test_old_domain_rulings_unchanged(self):
        journal, production, duty, commands = fixture_parts()
        self.assertEqual(complete(journal, production, commands)["decision"],
                         "domain_effective")
        all_duty = complete(journal, duty, commands)
        self.assertEqual(all_duty["decision"], "domain_excepted")
        self.assertEqual(all_duty["missing"], ["b"])
        tape = acceptance_tape()
        self.assertEqual(tape["production"]["read"], ["gate", "bridge"])
        self.assertEqual(tape["duty"]["read"], [])

    def test_receipts_verify_deterministically(self):
        journal, production, duty, commands = fixture_parts()
        for contract in (production, duty):
            first = frontier(journal, contract, commands)
            second = frontier(journal, contract, commands)
            self.assertEqual(json.dumps(first, sort_keys=True),
                             json.dumps(second, sort_keys=True))
            for _ in range(2):
                report = verify(first, journal, contract, commands)
                self.assertTrue(report["verified"], report["reasons"])
                self.assertEqual(report["decision"], first["decision"])

    def test_cold_verify_rejects_any_divergence(self):
        journal, production, _, commands = fixture_parts()
        receipt = frontier(journal, production, commands)
        flipped = [dict(piece) for piece in journal["receipts"]]
        flipped[5]["installed"] = not flipped[5]["installed"]
        foreign_reel = {**journal, "receipts": flipped}
        self.assertFalse(verify(receipt, foreign_reel, production, commands)["verified"])
        foreign_signoff = {**journal, "bundles": journal["bundles"][:-1]}
        self.assertFalse(verify(receipt, foreign_signoff, production, commands)["verified"])
        tampered = {**receipt, "evidence": {"gate": True, "bridge": False}}
        self.assertFalse(verify(tampered, journal, production, commands)["verified"])
        tampered = {**receipt, "decision": "domain_partial"}
        self.assertFalse(verify(tampered, journal, production, commands)["verified"])
        tampered = {**receipt, "proof": {**receipt["proof"], "weight_range": [6, 18]}}
        self.assertFalse(verify(tampered, journal, production, commands)["verified"])
        foreign_contract = {**production, "limit": 9}
        self.assertFalse(verify(receipt, journal, foreign_contract, commands)["verified"])
        self.assertFalse(verify(receipt, journal, production, [])["verified"])
        for bad in (foreign_reel, foreign_signoff):
            report = verify(receipt, bad, production, commands)
            self.assertIsNone(report["decision"])


class ScaleTests(unittest.TestCase):
    def big_journal(self):
        nodes = [{"uid": "u%d" % i, "weight": 1} for i in range(MAX_UIDS)]
        bundles = [{"uids": ["u%d" % (6 * group + k) for k in range(6)], "installed": 2}
                   for group in range(8)]
        receipts = [{"uid": "u%d" % i, "installed": i % 6 < 2} for i in range(MAX_UIDS)]
        return {"at": 30, "nodes": nodes, "bundles": bundles, "receipts": receipts}

    def test_forty_eight_uids_with_truncated_proof(self):
        journal = self.big_journal()
        contract = {"required": ["u0"], "lease": True, "limit": 2}
        _, _, _, commands = fixture_parts()
        receipt = frontier(journal, contract, commands)
        self.assertEqual(receipt["kind"], "frontier_receipt")
        self.assertEqual(receipt["decision"], "domain_excepted")
        self.assertEqual(receipt["read"], [])
        proof = receipt["proof"]
        self.assertTrue(proof["truncated"])
        self.assertIsNone(proof["continuations"])
        self.assertIsNone(proof["decisions"])
        self.assertEqual(proof["weight_range"], [16, 16])
        self.assertEqual(proof["court_checked"], "witness")
        self.assertEqual(receipt["missing_options"], [[], ["u0"]])
        report = verify(receipt, journal, contract, commands)
        self.assertTrue(report["verified"], report["reasons"])

    def test_shape_limits(self):
        journal = self.big_journal()
        contract = {"required": ["u0"], "lease": True, "limit": 2}
        too_many = {**journal,
                    "nodes": journal["nodes"] + [{"uid": "u48", "weight": 1}],
                    "receipts": journal["receipts"] + [{"uid": "u48", "installed": False}]}
        with self.assertRaises(ValueError):
            frontier(too_many, contract, [])
        thin = {**journal, "bundles": [{"uids": ["u0"], "installed": 1}]}
        with self.assertRaises(ValueError):
            frontier(thin, contract, [])
        fat = {**journal,
               "bundles": [{"uids": ["u%d" % i for i in range(7)], "installed": 2}]}
        with self.assertRaises(ValueError):
            frontier(fat, contract, [])
        duplicate = {**journal,
                     "receipts": journal["receipts"] + [dict(journal["receipts"][0])]}
        with self.assertRaises(ValueError):
            frontier(duplicate, contract, [])


if __name__ == "__main__":
    unittest.main()
