import unittest
from copy import deepcopy
from unittest.mock import patch

from promotion.claims import CLAIM_POLICY
from promotion.data import Catalog
from promotion.joint import Meeting, ReplyTape
from promotion.linked_check import parent
from promotion.model import Model


class FinanceVote:
    mode = "local-llm"
    name = "finance-test"

    def request(self, payload):
        return dict(choices=[dict(message=dict(content="财务"))],
                    usage=dict(prompt_tokens=100, completion_tokens=2))


class ConfirmedQuestions(unittest.TestCase):
    def step(self, s, kind, value=None, model=None):
        event = dict(kind=kind)
        if value is not None:
            event["value"] = value
        s.step(event, ReplyTape(model or Model()))
        return s.trace.records[-1]["data"]

    def disputed(self, strategy, policy=CLAIM_POLICY):
        settings = dict(parent(strategy), review_policy=policy, dispute_version=3,
                        confirmed_only=5, capacity_version=1, allocation_check=1,
                        coordination_version=1, comparison_version=1)
        s = Meeting(Catalog(), settings)
        self.step(s, "conditions", dict(quantity=400, slots=3, extra=1000, coupon=2000,
                                        budget=900000, held_sku="B", hold=32, floor=1500))
        self.assertEqual(s.selected["units"]["B"], 100)
        self.step(s, "message", "B库存待核实")
        self.assertIsNone(s.selected)
        self.assertEqual(set(s.unresolved()), {"B"})
        return s

    def replay(self, s):
        restored = Meeting(s.cat, s.parent)
        for record in s.history:
            restored.step(record["event"], ReplyTape(None, record))
        self.assertEqual(restored.dump(), s.dump())

    def test_reselected_plan_and_backup_use_confirmed_stock(self):
        for strategy in ("dynamic", "round-robin"):
            with self.subTest(strategy=strategy):
                s = self.disputed(strategy)
                before = deepcopy((s.options, s.req, s.unresolved(), s.turns))
                for question, metric in (("这次活动总利润是多少？", "总利润"),
                                         ("本次发券要花多少钱？", "券费")):
                    result = self.step(s, "message", question, FinanceVote())
                    self.assertIn("尚未选定组合", result["text"])
                    self.assertIn(metric, result["text"])
                    self.assertFalse(s.history[-1]["calls"])
                    self.assertIsNone(s.selected)
                    self.assertEqual((s.options, s.req, s.unresolved(), s.turns), before)
                with self.assertRaises(ValueError):
                    self.step(s, "finish")
                self.step(s, "choose", "profit")
                chosen = deepcopy(s.selected)
                self.assertEqual(chosen["units"], {"A": 290, "C": 110})
                for question, answer in (("这次活动总利润是多少？", "10160.00"),
                                         ("本次发券要花多少钱？", "8000.00"),
                                         ("分散供货比利润优先少赚多少？", "870.00"),
                                         ("如果C断供，利润会降多少？", "2360.00")):
                    result = self.step(s, "message", question, FinanceVote())
                    self.assertIn(answer, result["text"])
                    self.assertEqual(len(s.history[-1]["calls"]), 1)
                    self.assertEqual(s.selected, chosen)
                trials = [r["data"]["trials"] for r in s.trace.records if r["kind"] == "outage_trials"]
                self.assertEqual(trials[-1][0]["backup"]["units"], {"A": 300, "D": 100})
                result = self.step(s, "message", "如果B断供，利润会降多少？", FinanceVote())
                self.assertEqual(result["value"]["unassigned"], "B")
                self.assertFalse(s.history[-1]["calls"])
                final = self.step(s, "finish")
                self.assertTrue(final["approved"])
                self.assertEqual(final["plan"], chosen)
                self.assertEqual(final["pending"], ["B", "E"])
                self.replay(s)

    def test_previews_and_stale_candidates_are_blocked(self):
        s = self.disputed("dynamic")
        self.step(s, "choose", "profit")
        for source in ("preview", "stock", "selected", "balance"):
            candidate = deepcopy(s)
            if source == "preview":
                candidate.parent.pop("confirmed_only")
            elif source == "stock":
                candidate.rows["B"]["free"] = 1
            else:
                plan = candidate.selected if source == "selected" else candidate.options[source]
                plan["units"]["B"] = 1
            self.assertFalse(candidate.question_stock_ready(CLAIM_POLICY), source)

    def test_archive_and_new_question_in_same_session(self):
        question = "这次活动总利润是多少？"
        with patch("promotion.joint.CLAIM_POLICY", 58):
            s = self.disputed("dynamic", policy=58)
            self.step(s, "choose", "profit")
            self.step(s, "message", question, FinanceVote())
            self.assertFalse(s.history[-1]["calls"])
        self.replay(s)
        answer = self.step(s, "message", question, FinanceVote())
        self.assertEqual(s.history[-1]["review_policy"], CLAIM_POLICY)
        self.assertIn("10160.00", answer["text"])
        self.replay(s)
