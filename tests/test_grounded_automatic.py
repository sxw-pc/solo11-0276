"""Acceptance tests for the automatic interlocked-issue entry `grounded_actions.issue`."""
import json
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from policyspread.grounded_actions import activate, classical, derive, issue, triggered
from policyspread.grounded_actions_audit import FIXTURES, PRODUCTION, RESERVE, install_evidence
from policyspread.store import connect, one

ROOT = Path(__file__).resolve().parents[1]


def load_case():
    return json.loads((FIXTURES / "grounded-actions.json").read_text())


def commits_table(db):
    return one(db, "SELECT name FROM sqlite_master WHERE name='maintenance_commits'")


def receipts_count(db):
    return one(db, "SELECT COUNT(*) c FROM effective_receipts")["c"]


class AutomaticIssueAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        self.case = load_case()
        self.prod = self.case["authorizations"]["production"]
        self.reserve = self.case["authorizations"]["reserve"]

    def tearDown(self):
        self.db.close()

    def test_acceptance_1_both_original_contracts_commit_actions_and_waves(self):
        self.assertEqual(install_evidence(self.db, "installed"),
                         {"decision": "domain_effective", "missing": []})
        straight = activate(self.db, self.case, self.prod, PRODUCTION, "p")
        self.assertEqual(straight, {"decision": "actions_committed", "actions": PRODUCTION,
                                    "grounding": [["water"], ["check"], ["rotate"]]})
        self.assertNotIn("balance", straight["actions"])
        self.assertNotIn("relay", straight["actions"])
        backup = activate(self.db, self.case, self.reserve, RESERVE, "r")
        self.assertEqual(backup, {"decision": "actions_committed", "actions": RESERVE,
                                  "grounding": [["park"], ["seal"], ["balance"], ["link"], ["relay"]]})
        self.assertEqual(json.loads(one(self.db, "SELECT body FROM maintenance_commits WHERE id='p'")["body"]),
                         straight)
        self.assertEqual(json.loads(one(self.db, "SELECT body FROM maintenance_commits WHERE id='r'")["body"]),
                         backup)
        # The reserve sign's maximal legal model is exactly its committed group,
        # so the automatic entry issues the same five waves on its own.
        self.assertEqual(classical(self.case, self.reserve), tuple(RESERVE))
        self.assertEqual(issue(self.db, self.case, self.reserve, "auto-r"), backup)

    def test_acceptance_2_maximal_boolean_model_retreats_with_zero_writes(self):
        install_evidence(self.db, "installed")
        model = classical(self.case, self.prod)
        self.assertEqual(model, ("check", "link", "relay", "rotate", "water"))
        self.assertNotIn("park", model)  # work-order keep_off is never enabled
        # The model is a self-consistent fixed point of every rule...
        self.assertEqual(triggered(self.case["rules"], set(model) | {"installed"}), set(model))
        # ...but only water/check/rotate are reachable from the installed root.
        grounded, waves = derive(self.case["rules"], set(model), {"installed"})
        self.assertEqual(grounded, {"check", "rotate", "water"})
        self.assertEqual(waves, [["water"], ["check"], ["rotate"]])
        refused = issue(self.db, self.case, self.prod, "auto-p")
        self.assertEqual(refused, {"decision": "unfounded_actions",
                                   "unsupported": ["link", "relay"], "actions": []})
        self.assertIsNone(commits_table(self.db))  # no partial commit, table never created
        self.assertEqual(receipts_count(self.db), 1)  # no extra effective receipt written

    def test_acceptance_3_single_support_rule_change_commits_same_model(self):
        install_evidence(self.db, "installed")
        changed = deepcopy(self.case)
        rule = next(row for row in changed["rules"]
                    if row["action"] == "link" and row["needs"] == ["balance"])
        rule["needs"] = ["rotate"]  # only this one support rule is rerouted
        model = classical(changed, self.prod)
        self.assertEqual(model, ("check", "link", "relay", "rotate", "water"))
        committed = issue(self.db, changed, self.prod, "auto-p")
        self.assertEqual(committed, {"decision": "actions_committed",
                                     "actions": ["check", "link", "relay", "rotate", "water"],
                                     "grounding": [["water"], ["check"], ["rotate"],
                                                   ["link"], ["relay"]]})
        self.assertEqual(json.loads(one(self.db, "SELECT body FROM maintenance_commits "
                                          "WHERE id='auto-p'")["body"]), committed)

    def test_acceptance_4_changed_install_ack_blocks_old_actions(self):
        self.assertEqual(install_evidence(self.db, "rejected"),
                         {"decision": "domain_partial", "missing": ["n2"]})
        refused = issue(self.db, self.case, self.prod, "auto-p")
        self.assertEqual(refused, {"decision": "domain_not_effective", "actions": []})
        self.assertIsNone(commits_table(self.db))
        self.assertEqual(receipts_count(self.db), 1)
        # The same retreat hits the manually filled production group too.
        self.assertEqual(activate(self.db, self.case, self.prod, PRODUCTION, "p"),
                         {"decision": "domain_not_effective", "actions": []})


class SolverContractTests(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        install_evidence(self.db, "installed")

    def tearDown(self):
        self.db.close()

    def test_tie_break_prefers_earliest_action_id_sequence(self):
        case = {"root_receipt": "receipt-installed",
                "rules": [{"action": "x1", "needs": ["installed"], "blocks": ["x2"]},
                          {"action": "x2", "needs": ["installed"], "blocks": ["x1"]},
                          {"action": "y1", "needs": ["installed"], "blocks": ["y2"]},
                          {"action": "y2", "needs": ["installed"], "blocks": ["y1"]}]}
        contract = {"must": [], "keep_off": []}
        self.assertEqual(classical(case, contract), ("x1", "y1"))
        issued = issue(self.db, case, contract, "tie")
        self.assertEqual(issued, {"decision": "actions_committed", "actions": ["x1", "y1"],
                                  "grounding": [["x1", "y1"]]})

    def test_same_action_may_have_multiple_bases(self):
        rules = [{"action": "z", "needs": ["a"], "blocks": []},
                 {"action": "z", "needs": ["b"], "blocks": []}]
        self.assertEqual(triggered(rules, {"a"}), {"z"})
        self.assertEqual(triggered(rules, {"b"}), {"z"})
        self.assertEqual(triggered(rules, set()), set())
        # The fixture itself carries two bases for link; reserve grounds it via balance.
        case = load_case()
        self.assertEqual(sum(1 for row in case["rules"] if row["action"] == "link"), 2)

    def test_envelope_accepts_16_actions_and_40_rules(self):
        case = {"root_receipt": "receipt-installed",
                "rules": [{"action": f"a{i:02d}", "needs": ["installed"], "blocks": []}
                          for i in range(16)]}
        issued = issue(self.db, case, {"must": [], "keep_off": []}, "wide")
        self.assertEqual(issued["decision"], "actions_committed")
        self.assertEqual(len(issued["actions"]), 16)
        many_bases = {"root_receipt": "receipt-installed",
                      "rules": [{"action": "solo", "needs": ["installed"], "blocks": []}
                                for _ in range(40)]}
        self.assertEqual(issue(self.db, many_bases, {"must": [], "keep_off": []}, "many")["decision"],
                         "actions_committed")

    def test_envelope_rejects_beyond_16_actions_or_40_rules_without_writes(self):
        wide = {"rules": [{"action": f"a{i:02d}", "needs": ["installed"], "blocks": []}
                          for i in range(17)]}
        self.assertEqual(issue(self.db, wide, {"must": [], "keep_off": []}, "too-wide"),
                         {"decision": "case_too_large", "actions": []})
        deep = {"rules": [{"action": "solo", "needs": ["installed"], "blocks": []}
                          for _ in range(41)]}
        self.assertEqual(issue(self.db, deep, {"must": [], "keep_off": []}, "too-deep"),
                         {"decision": "case_too_large", "actions": []})
        self.assertIsNone(commits_table(self.db))
        self.assertEqual(receipts_count(self.db), 1)


class CliAndNamedAuditTests(unittest.TestCase):
    def run_module(self, *args):
        return subprocess.run([sys.executable, "-B", "-m", *args],
                              cwd=ROOT, capture_output=True, text=True)

    def test_acceptance_5_cli_demo_and_replay_still_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "demo.sqlite")
            demo = self.run_module("policyspread", "demo", "--db", db)
            self.assertEqual(demo.returncode, 0, demo.stderr)
            replay = self.run_module("policyspread", "replay", "--db", db)
            self.assertEqual(replay.returncode, 0, replay.stderr)
            report = json.loads(replay.stdout)
            self.assertTrue(report["verified"], report["divergences"])
            self.assertEqual(report["decisions"],
                             len(json.loads((ROOT / "fixtures" / "path.json").read_text())))

    def test_acceptance_5_named_audits_still_pass(self):
        actions = self.run_module("policyspread.grounded_actions_audit")
        self.assertEqual(actions.returncode, 0, actions.stderr)
        contracts = json.loads(actions.stdout)
        self.assertEqual(contracts["production"]["decision"], "actions_committed")
        self.assertEqual(contracts["reserve"]["grounding"],
                         [["park"], ["seal"], ["balance"], ["link"], ["relay"]])
        self.assertEqual(contracts["classical"]["rejected"]["decision"], "unfounded_actions")
        self.assertEqual(contracts["changed_ack"]["decision"], "domain_not_effective")

        support = self.run_module("policyspread.grounded_support_audit")
        self.assertEqual(support.returncode, 0, support.stderr)
        transition = json.loads(support.stdout)["support"]
        self.assertEqual(transition["before"]["receipt"]["decision"], "unfounded_actions")
        self.assertEqual(transition["before"]["waves"], [["water"], ["check"], ["rotate"]])
        self.assertEqual(transition["after"]["receipt"]["decision"], "actions_committed")
        self.assertEqual(transition["after"]["waves"],
                         [["water"], ["check"], ["rotate"], ["link"], ["relay"]])


if __name__ == "__main__":
    unittest.main()
