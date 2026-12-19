from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from promotion.__main__ import business_summary
from promotion.audit import audit, AuditError
from promotion.claims import parse_message
from promotion.data import Catalog
from promotion.discussion_check import CASES, probe
from promotion.engine import Session, SESSION_STRATEGIES
from promotion.model import Model
from promotion.score import read
from promotion.web import Workspace


ROOT = Path(__file__).resolve().parents[1] / "evidence/scheduling/discussion"


class DiscussionTests(unittest.TestCase):
    def test_all_paired_cases(self):
        for strategy in SESSION_STRATEGIES:
            for key in CASES:
                with self.subTest(strategy=strategy, key=key):
                    session, result = probe(key, strategy, Model())
                    self.assertTrue(result["passed"], result)
                    audit(session.trace.records)

    def test_all_product_pairs_in_both_regions(self):
        # Hand-calculated from SIM-001. The two products never share a claim.
        available = {"华东": [300, 210, 110, 250, None], "华南": [120, 150, 110, 130, None]}
        for area, counts in available.items():
            for first, first_count in zip("ABCDE", counts):
                for second, second_count in zip("ABCDE", counts):
                    if first == second:
                        continue
                    for amount in (110, 111, 150, 151):
                        catalog = Catalog()
                        c = catalog.defaults.update({"region": area}, catalog.regions)
                        session = Session(catalog, c, Model(), "reuse", 9)
                        session.start()
                        session.apply_event(dict(type="message",
                            message=f"{area} 商品{first}库存为{first_count or 999}件，商品{second}建议限量{amount}件"))
                        final = session.finish()
                        a, b = [r["data"] for r in session.trace.records if r["kind"] == "resolution"]
                        self.assertEqual((a["sku"], a["verified"]), (first, first_count))
                        expected = "pending" if second_count is None else (
                            "verified" if amount <= second_count else "rejected")
                        self.assertEqual((b["sku"], b["verified"], b["status"]),
                                         (second, second_count, expected))
                        self.assertEqual(final["sku"], "A" if area == "华东" else None)

    def test_paired_evidence(self):
        before, after = (read(ROOT / name / "checks.jsonl") for name in ("before", "after"))
        self.assertEqual(len(before), len(after))
        self.assertEqual(len(after), len(CASES) * 3)
        for old, new in zip(before, after):
            for key in ("case", "strategy", "message", "expected", "needs_review", "final"):
                self.assertEqual(old[key], new[key])
            if new["strategy"] == "reuse":
                rows = read(ROOT / "after" / new["trace"])
                audit(rows)
                self.assertEqual(rows[-1]["data"]["sku"], new["final"][0])

    def test_budget_exhaustion_records_unchecked_claim(self):
        catalog = Catalog()
        s = Session(catalog, catalog.defaults, Model(), "reuse", 4)
        s.start()
        s.apply_event(dict(type="message", message=CASES["D05"][0]))
        out = s.finish()
        self.assertEqual(out["reason"], "turn_budget_exhausted")
        self.assertEqual([r["metric"] for r in out["unverified_claims"]], ["margin"])
        self.assertIsNone(out["sku"])
        rows = deepcopy(s.trace.records)
        del rows[-1]["data"]["unverified_claims"]
        with self.assertRaises(AuditError):
            audit(rows)

    def test_ambiguous_and_negated_messages(self):
        catalog = Catalog()
        for text in ("不能卖200件", "A 有300件？", "A 没有300件", "A 单件利润15.001元",
                     "华南 B 有150件", "C 限量0件", "X 可售500件"):
            self.assertEqual(parse_message(text, catalog, "华东")[0], [], text)
        claims, unclear = parse_message("华南 B 有150件，活动可以卖100件", catalog, "华南")
        self.assertEqual([r["claimed"] for r in claims], [150, 100])
        self.assertFalse(unclear)

    def test_source_and_clarification_must_match(self):
        s, _ = probe("D03", "reuse", Model())
        for kind, field, value in (("event", "text", "A 有500件"),
                                   ("resolution", "clauses", [])):
            rows = deepcopy(s.trace.records)
            target = next(r for r in rows if r["kind"] == kind and field in r["data"])
            target["data"][field] = value
            with self.assertRaises(AuditError):
                audit(rows)

    def test_model_call_attached_to_right_role(self):
        record, = read(ROOT / "model/checks.jsonl")
        rows = read(ROOT / "model" / record["trace"])
        audit(rows)
        checks = [business_summary(r["data"]["output"]) for r in rows
                  if r["kind"] == "artifact" and "resolutions" in r["data"]["output"]]
        self.assertIn("110 件", checks[0])
        self.assertIn("拒绝该主张", checks[0])
        self.assertIn("36.00 元", checks[1])
        call = next(r for r in rows if r["kind"] == "model_call")
        call["data"]["role"] = "活动策划"
        with self.assertRaisesRegex(AuditError, "角色"):
            audit(rows)

    def test_web_two_conditions_share_one_version(self):
        with TemporaryDirectory() as d:
            w = Workspace(Catalog(), Model(), d)
            key = w.create_chat({"strategy": "reuse"})["id"]
            edits = dict(action="conditions", region="华南", coupon="35", min_margin="15", quantity=200)
            with self.assertRaises(ValueError):
                w.apply(key, dict(edits, quantity=0))
            self.assertEqual(w.sessions[key].version, 1)
            self.assertEqual(w.apply(key, edits)["output"]["status"], "blocked")
            w.apply(key, dict(edits, region="华东", coupon="20"))
            view = w.apply(key, {"action": "finish"})
            self.assertEqual(view["output"]["constraint_version"], 3)
            self.assertEqual(view["output"]["sku"], "A")
            self.assertEqual(view["metrics"]["turns"], 7)
            self.assertEqual(sum(r["kind"] == "reuse" for r in view["records"]), 2)
            audit(view["records"])
