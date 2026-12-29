"""Reproduce the report's independent tasks and linked decisions without a model server."""
from pathlib import Path
import unittest

from promotion.data import Catalog, read_json
from promotion.joint import Meeting, ReplyTape
from promotion.model import Model
from promotion.web import Workspace, read_archive


EVIDENCE = Path(__file__).resolve().parents[1] / "evidence"


class ReportCases(unittest.TestCase):
    def test_three_independent_products(self):
        directory = EVIDENCE / "scheduling" / "independent"
        results = {}
        for role, key, tokens in (("inventory", "e6baa0d75d3e", 92), ("pricing", "419cb759e091", 95),
                                  ("planner", "90f0ca075a03", 150)):
            view = read_archive(directory / (key + ".json"), Catalog())
            self.assertEqual(view["role"], role)
            self.assertEqual(view["metrics"]["model_calls"], 1)
            self.assertEqual(view["metrics"]["total_tokens"], tokens)
            self.assertTrue(view["assessment"]["model_verified"])
            results[role] = view["output"]
        b = results["inventory"]["rows"]["B"]
        self.assertEqual((b["available"], b["warehouse"]), (150, "SC"))
        d = results["pricing"]["rows"]["D"]
        self.assertEqual((d["margin"], d["eligible"]), (1499, False))
        plan = results["planner"]
        self.assertEqual(plan["status"], "blocked")
        self.assertEqual(plan["alternative"], dict(sku="B", quantity=210, requires_approval=True))
        self.assertIn("E", plan["pending_skus"])

    def test_subsidy_and_stock_evidence(self):
        folder = EVIDENCE / "linked" / "confirmation"
        w = Workspace(Catalog(), Model(), folder / "sessions")
        self.assertFalse(w.archive_errors)
        for strategy, turns, outputs in (("dynamic", 10, 316), ("round-robin", 12, 307)):
            case = read_json(folder / (strategy + ".json"))
            key = case["session"]
            view = w.view(key)
            self.assertTrue(view["assessment"]["model_verified"])
            self.assertEqual(view["strategy"], strategy)
            self.assertEqual(view["output"]["sku"], "B")
            self.assertEqual(view["output"]["quantity"], 200)
            self.assertEqual(view["stock_limits"]["B"]["count"], 205)
            met = view["metrics"]
            self.assertEqual((met["model_calls"], met["input_tokens"], met["output_tokens"]), (5, 581, outputs))
            saved = read_json(folder / "sessions" / "joint" / (key + ".json"))
            m = Meeting(w.catalog, saved["parent"])
            rejected = case["declined"]
            self.assertEqual(rejected["revision"], 2)
            self.assertEqual(rejected["event"], dict(kind="choose", value="profit"))
            for i, step in enumerate(saved["history"]):
                if i == rejected["revision"]:
                    self.assertIsNone(m.selected)
                    self.assertEqual(m.caps["B"]["free"], 173)
                    with self.assertRaises(ValueError) as failure:
                        m.step(rejected["event"], ReplyTape(Model()))
                    self.assertEqual(str(failure.exception), rejected["reason"])
                m.step(step["event"], ReplyTape(None, step))
            self.assertEqual(m.dump(), saved)
            self.assertEqual(m.turns, turns)
            self.assertEqual(m.selected["units"], {"A": 145, "C": 110, "D": 145})
            self.assertEqual(m.selected["spend"], 800000)
            calls = [c for h in m.history for c in h["calls"]]
            self.assertEqual([(c["reply"], c["inputs"], c["outputs"]) for c in calls],
                             [("省钱", 137, 2), ("205", 107, 4)])
            answer = w.ask(key, case["question"])
            self.assertEqual(answer, case["answer"])
            self.assertIn("追加5件", answer["text"])
            self.assertIn(view["stock_limits"]["B"]["event"], answer["refs"])
