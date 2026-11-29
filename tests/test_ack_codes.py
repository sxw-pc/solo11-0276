import json
import tempfile
import unittest
from pathlib import Path

from policyspread.ack_codes import (
    auto_config,
    by_saturation,
    handle,
    minimum_labels,
    mount,
)
from policyspread.ack_codes_audit import audit
from policyspread.store import connect, one, replay, run, rows

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures" / "ack-codes.json"
FIRST_DAY = dict(zip("abcdefgh", (1, 1, 1, 2, 2, 2, 3, 2), strict=True))
FIRST_NIGHT = dict(zip("abcdefgh", (1, 1, 1, 3, 2, 2, 1, 2), strict=True))


def build_ledger(path=":memory:"):
    case = json.loads(FIXTURE.read_text(encoding="utf-8"))
    db = connect(path)
    for event in json.loads((ROOT / "fixtures" / "policy_normal.json").read_text(encoding="utf-8")):
        run(db, "policy", event)
    for station in case["stations"]:
        uid = "uid-" + station
        assert run(db, "delivery", {"event_id": "node-" + station, "op": "node", "id": station,
                                    "uid": uid, "domain": "A", "required": True,
                                    "status": "online"})["decision"] == "node_registered"
        assert run(db, "delivery", {"event_id": "send-" + station, "op": "deliver",
                                    "id": "send-" + station, "node": station, "policy": "p1",
                                    "generation": 1})["decision"] == "delivery_sent"
        assert run(db, "delivery", {"event_id": "ack-" + station, "op": "ack",
                                    "id": "ack-" + station, "delivery": "send-" + station,
                                    "node_uid": uid, "digest": "dg1", "generation": 1,
                                    "at": 30, "result": "installed"})["decision"] == "node_acked"
    return db, case


class AckCodeTests(unittest.TestCase):
    def test_mounted_labels_are_real_and_authorization_specific(self):
        proof = audit()
        self.assertEqual(proof["signed"]["day"]["decoded"]["ad"]["02"], "ack-d")
        self.assertEqual(proof["signed"]["night"]["decoded"]["ad"]["03"], "ack-d")
        self.assertEqual(proof["local"]["day"]["mount"]["label"], 4)
        self.assertEqual(proof["cross"]["cabinet"], "dh")
        self.assertEqual(proof["revoked"]["decoded"], {})

    def test_auto_config_uses_fewest_kinds_and_reads_every_real_cabinet(self):
        db, case = build_ledger()
        self.addCleanup(db.close)
        for mode, signed in (("day", FIRST_DAY), ("night", FIRST_NIGHT)):
            contract = case["contracts"][mode]
            planned = minimum_labels(case, contract)
            self.assertEqual(planned, signed)
            verdict = auto_config(db, case, contract)
            self.assertEqual(verdict["decision"], "codebook_mounted")
            self.assertEqual(verdict["printed"], signed)
            self.assertEqual(len(set(verdict["printed"].values())), 3)
            for cabinet, members in contract.items():
                self.assertEqual(
                    verdict["decoded"][cabinet],
                    {bytes([signed[station]]).hex(): "ack-" + station for station in members},
                )
            self.assertEqual(
                verdict["decoded"]["ad"],
                {"day": {"01": "ack-a", "02": "ack-d"},
                 "night": {"01": "ack-a", "03": "ack-d"}}[mode],
            )

    def test_night_tiebreak_picks_lexicographically_smallest_legal_sequence(self):
        case = json.loads(FIXTURE.read_text(encoding="utf-8"))
        # Both legal night tables use three kinds and d=03; c differs (1 vs 3).
        self.assertEqual(minimum_labels(case, case["contracts"]["night"]), FIRST_NIGHT)

    def test_cross_shift_reading_cabinet_rejects_colliding_tables(self):
        db, case = build_ledger()
        self.addCleanup(db.close)
        # The day table, mounted on night cabinets, collides on cabinet dh.
        self.assertEqual(
            mount(db, case, case["contracts"]["night"], FIRST_DAY),
            {"decision": "label_collision", "cabinet": "dh", "byte": "02"},
        )
        # Re-planning for each shift stays inside its own authorization.
        self.assertEqual(auto_config(db, case, case["contracts"]["day"])["printed"], FIRST_DAY)
        self.assertEqual(auto_config(db, case, case["contracts"]["night"])["printed"], FIRST_NIGHT)

    def test_revoked_installation_evidence_can_no_longer_be_decoded(self):
        db, case = build_ledger()
        self.addCleanup(db.close)
        self.assertEqual(auto_config(db, case, case["contracts"]["day"])["decision"], "codebook_mounted")
        self.assertEqual(
            run(db, "policy", {"event_id": "revoke", "op": "revoke", "id": "revoke",
                               "policy": "p1"})["decision"],
            "policy_revoked",
        )
        self.assertEqual(
            auto_config(db, case, case["contracts"]["day"]),
            {"decision": "receipt_sources_missing", "decoded": {}},
        )
        self.assertEqual(
            mount(db, case, case["contracts"]["day"], FIRST_DAY),
            {"decision": "receipt_sources_missing", "decoded": {}},
        )

    def test_conventional_saturation_still_escalates_to_overflow_byte_four(self):
        case = json.loads(FIXTURE.read_text(encoding="utf-8"))
        day = by_saturation(case, case["contracts"]["day"])
        night = by_saturation(case, case["contracts"]["night"])
        self.assertEqual(day["a"], 4)
        self.assertEqual(night["b"], 4)
        db, _ = build_ledger()
        self.addCleanup(db.close)
        self.assertEqual(
            mount(db, case, case["contracts"]["day"], day),
            {"decision": "label_not_supported", "station": "a", "label": 4},
        )
        self.assertEqual(
            mount(db, case, case["contracts"]["night"], night),
            {"decision": "label_not_supported", "station": "b", "label": 4},
        )

    def test_ledger_cold_lookup_keeps_signed_work_order_identity(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = str(Path(tmp.name) / "codebook.sqlite")
        db, case = build_ledger(path)
        order = {
            "event_id": "codebook-day",
            "fixture": str(FIXTURE),
            "shift": "day",
        }
        first = run(db, "ackcode", order)
        self.assertEqual(first["decision"], "codebook_mounted")
        self.assertEqual(first["printed"], FIRST_DAY)
        # Same event id and content: the recorded verdict comes back verbatim.
        again = run(db, "ackcode", dict(order))
        self.assertEqual(again, first)
        stored = one(db, "SELECT * FROM events WHERE event_id=?", ("codebook-day",))
        self.assertEqual(stored["command"], "ackcode")
        self.assertEqual(json.loads(stored["result"]), first)
        # Cold replay on a fresh database reproduces the signed order exactly.
        report = replay(path)
        self.assertTrue(report["verified"], report["divergences"])
        db.close()

        cold = connect(path)
        self.addCleanup(cold.close)
        self.assertEqual(run(cold, "ackcode", dict(order)), first)

    def test_ledger_inline_case_and_mount_entry_points(self):
        db, case = build_ledger()
        self.addCleanup(db.close)
        inline = {
            "event_id": "codebook-night-inline",
            "case": case,
            "shift": "night",
        }
        verdict = run(db, "ackcode", inline)
        self.assertEqual(verdict["printed"], FIRST_NIGHT)
        # Explicit mount work order keeps the original mount decisions intact.
        manual = {
            "event_id": "codebook-night-manual",
            "case": case,
            "shift": "night",
            "assignment": FIRST_DAY,
        }
        self.assertEqual(
            run(db, "ackcode", manual),
            {"decision": "label_collision", "cabinet": "dh", "byte": "02"},
        )

    def test_handle_accepts_new_legal_case_without_baked_in_assignment(self):
        db, case = build_ledger()
        self.addCleanup(db.close)
        # A fresh, previously unseen authorization sheet: same eight receipts,
        # same hardware whitelists, but a brand-new cabinet layout.  Nothing in
        # the order carries the computed assignment.
        fresh = {
            "policy": "p1",
            "stations": case["stations"],
            "contracts": {"window": {
                "ab": ["a", "b"], "bc": ["b", "c"], "cd": ["c", "d"],
                "de": ["d", "e"], "ef": ["e", "f"], "fg": ["f", "g"], "gh": ["g", "h"],
            }},
        }
        verdict = handle(db, {"event_id": "fresh", "case": fresh, "shift": "window"})
        self.assertEqual(verdict["decision"], "codebook_mounted")
        expected = minimum_labels(fresh, fresh["contracts"]["window"])
        self.assertEqual(verdict["printed"], expected)
        self.assertEqual(
            verdict["decoded"]["ab"],
            {bytes([expected["a"]]).hex(): "ack-a", bytes([expected["b"]]).hex(): "ack-b"},
        )


if __name__ == "__main__":
    unittest.main()
