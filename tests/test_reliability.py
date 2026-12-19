from copy import deepcopy
from itertools import product
from tempfile import TemporaryDirectory
import unittest

from promotion.audit import AuditError, audit
from promotion.data import Catalog
from promotion.engine import Session
from promotion.evaluation import evaluate, load_cases, propagated_claim, replay
from promotion.model import Model
from promotion.scenarios import CASES, COLLISION, DOWN, EAST, SOUTH, UP, update, message
from promotion.trials import run
from promotion.web import Workspace


def new_session():
    catalog = Catalog()
    session = Session(catalog, catalog.defaults, Model(), "reuse", 24)
    session.start()
    return session


def records(session, kind):
    return [r for r in session.trace.records if r["kind"] == kind]


class ReliabilityTests(unittest.TestCase):
    def test_original_business_contracts(self):
        for case in load_cases().values():
            with self.subTest(case=case["id"]):
                s = replay(case, Catalog(), Model(), "reuse", 9)
                self.assertTrue(evaluate(case, s)["passed"])
                audit(s.trace.records)

    def test_reversal_rebinds_proof_to_latest_coupon(self):
        s = run(CASES["R01"], "reuse", Model())
        self.assertEqual(s.turn, 6)
        self.assertEqual(len(records(s, "reuse")), 1)
        self.assertEqual(s.finish()["sku"], "A")
        margin = s.trace.index[s.finish()["judgments"]["margin"]]
        self.assertEqual(margin["refs"], ["product:A", s.fields["coupon"], s.fields["min_margin"]])
        self.assertEqual(records(s, "reuse")[0]["data"]["from"], s.draft_artifacts["pricing"])
        self.assertNotEqual(s.current_ids()["planner"], s.draft_artifacts["planner"])

    def test_changed_floor_prevents_false_hit(self):
        s = run(CASES["R05"], "reuse", Model())
        self.assertEqual(s.finish()["sku"], "B")
        self.assertFalse(records(s, "reuse"))

    def test_budget_does_not_revive_stale_plan(self):
        case = CASES["R10"]
        for strategy, minimum in [("reuse", 6), ("dynamic", 7), ("round-robin", 9)]:
            for n in range(3, 11):
                s = run(case, strategy, Model(), n)
                self.assertLessEqual(s.turn, n)
                if n < minimum:
                    self.assertEqual(s.finish()["reason"], "turn_budget_exhausted")
                    self.assertIsNone(s.finish()["sku"])
                else:
                    self.assertEqual(s.finish()["sku"], "A")
                audit(s.trace.records)

    def test_snapshot_changed_during_session(self):
        s = new_session()
        s.apply_event(UP)
        s.catalog.stock[("A", "华东")]["on_hand"] -= 1
        with self.assertRaisesRegex(ValueError, "快照"):
            s.apply_event(DOWN)
        with self.assertRaisesRegex(ValueError, "快照"):
            s.finish()
        self.assertIsNone(s.final_id)

    def test_mutated_cache_is_not_used(self):
        s = new_session()
        s.apply_event(UP)
        s.trace.index[s.draft_artifacts["pricing"]]["data"]["output"]["rows"]["A"]["margin"] = 0
        with self.assertRaisesRegex(ValueError, "历史产物"):
            s.apply_event(DOWN)
        self.assertFalse(records(s, "reuse"))

    def test_no_shared_cache_between_sessions(self):
        s = run(CASES["R03"], "reuse", Model())
        self.assertEqual(len(records(s, "reuse")), 2)
        other = new_session()
        self.assertEqual(other.turn, 3)
        self.assertFalse(records(other, "reuse"))

    def test_wrong_sku_no_longer_reports_propagation(self):
        case = load_cases()["E03"]
        case["intervention"] = COLLISION
        case["required_evidence"]["correction"] = ["stock:C:华东"]
        for row in case["corrections"]:
            row.update(sku="C", verified=110)
        case["corrections"][1]["claimed"] = 200
        for strategy in ("dynamic", "round-robin", "reuse"):
            s = replay(case, Catalog(), Model(), strategy, 9)
            report = evaluate(case, s)
            self.assertFalse(report["error_propagated"])
            self.assertTrue(report["passed"], report["failures"])
            case_twice = deepcopy(case)
            case_twice["corrections"].append(case_twice["corrections"][0])
            self.assertFalse(evaluate(case_twice, s)["passed"])

    def test_true_propagation_and_negative_controls(self):
        final = {"sku": "A", "quantity": 400}
        row = dict(sku="A", status="rejected", metric="quantity", claimed=400)
        self.assertTrue(propagated_claim(final, [row]))
        for change in ({"sku":"C"}, {"status":"verified"}, {"status":"pending"}, {"claimed":401}):
            self.assertFalse(propagated_claim(final, [dict(row, **change)]))
        s = run(CASES["R09"], "reuse", Model())
        self.assertEqual(s.finish()["margin"], 2100)
        self.assertNotIn("correction", s.finish()["judgments"])

    def test_audit_rejects_damaged_records(self):
        s = run(CASES["R01"], "reuse", Model())
        first = records(s, "artifact")[0]
        def tamper(kind, field, value):
            rows = deepcopy(s.trace.records)
            target = [r for r in rows if r["kind"] == kind][-1]
            target["data"][field] = value
            with self.assertRaises(AuditError, msg=kind):
                audit(rows)
        tamper("final", "quantity", 401)
        tamper("reuse", "from", first["id"])
        tamper("dispatch", "role", "pricing")
        tamper("constraint", "value", 3500)
        tamper("evidence", "snapshot", "SIM-002")
        tamper("judgment", "status", "pending")
        with self.assertRaises(AuditError):
            audit(s.trace.records[:-1])
        margin = s.trace.index[s.finish()["judgments"]["margin"]]
        margin["refs"][1] = records(s, "constraint")[2]["id"]
        with self.assertRaisesRegex(AuditError, "过期"):
            audit(s.trace.records)

    def test_bad_claim_proof_prevents_publication(self):
        s = new_session()
        s.apply_event(COLLISION)
        records(s, "resolution")[0]["data"]["status"] = "verified"
        with self.assertRaisesRegex(AuditError, "纠偏"):
            s.finish()
        self.assertFalse(records(s, "final"))

    def test_web_reversal_and_persisted_trace(self):
        with TemporaryDirectory() as directory:
            w = Workspace(Catalog(), Model(), directory)
            key = w.create_chat({"strategy": "reuse"})["id"]
            for amount in (35, 20):
                w.apply(key, {"action": "coupon", "coupon": str(amount)})
            w.apply(key, {"action": "finish"})
            final = Workspace(Catalog(), Model(), directory).view(key)
            self.assertEqual(final["metrics"]["turns"], 6)
            self.assertEqual(final["output"]["sku"], "A")
            audit(final["records"])

    def test_equivalence_over_event_sequences(self):
        # Exhaustive short sequences including repeated inputs and corrections.
        events = (UP, DOWN, EAST, SOUTH, update(min_margin=2200), update(quantity=211),
                  COLLISION, message("E 有 999 件"))
        for sequence in product(events, repeat=3):
            a, b = new_session(), Session(Catalog(), Catalog().defaults, Model(), "dynamic", 24)
            b.start()
            for event in sequence:
                a.apply_event(event)
                b.apply_event(event)
            def business(session):
                return {k: v for k, v in session.finish().items()
                        if k not in ("artifact_ids", "draft_artifact_ids", "judgments")}
            self.assertEqual(business(a), business(b), sequence)
            self.assertLessEqual(a.turn, b.turn, sequence)
