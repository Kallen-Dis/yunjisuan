"""Hard terms apply equally to manual choices and contingency allocations."""

from copy import deepcopy
import unittest

from promotion.claims import CLAIM_POLICY
from promotion.data import Catalog
from promotion.joint import Meeting, ReplyTape
from promotion.linked_check import parent
from promotion.model import Model


class HardPreferenceTests(unittest.TestCase):
    def setUp(self):
        self.cat = Catalog()

    def step(self, s, kind, value=None):
        event = dict(kind=kind)
        if value is not None:
            event["value"] = value
        s.step(event, ReplyTape(Model()))

    def meetings(self, note, **changes):
        for strategy in ("dynamic", "round-robin"):
            settings = dict(parent(strategy), review_policy=CLAIM_POLICY, dispute_version=3,
                            confirmed_only=5, allocation_check=1, coordination_version=1)
            s = Meeting(self.cat, settings)
            terms = dict(quantity=400, slots=3, preference=note, extra=1000, coupon=2000,
                         budget=900000, held_sku="B", hold=32, floor=1500)
            self.step(s, "conditions", {**terms, **changes})
            yield s

    def check_replay(self, s):
        again = Meeting(self.cat, s.parent)
        for record in s.history:
            again.step(record["event"], ReplyTape(None, record))
        self.assertEqual(s.dump(), again.dump())

    def test_strict_equal_shares_and_no_subsidies(self):
        for note in ("三款平分", "严格平均分给三款商品", "利润优先，但三种商品一定要平分",
                     "不发补贴", "一分钱券都不发"):
            for s in self.meetings(note):
                saved = deepcopy(s.dump())
                for target in ("profit", "saving", "balance"):
                    with self.assertRaises(ValueError, msg=note):
                        self.step(s, "choose", target)
                with self.assertRaises(ValueError, msg=note):
                    self.step(s, "finish")
                self.assertEqual(saved, s.dump())
                self.check_replay(s)
        for s in self.meetings("不发补贴", coupon=0, extra=0):
            self.step(s, "choose", "profit")
            self.step(s, "finish")
            self.assertEqual(s.selected["spend"], 0)
            self.check_replay(s)

    def test_check_actual_subsidies_and_reserve(self):
        for note in ("不能有额外补贴", "请不要给额外补贴", "不要动用全部预算"):
            for s in self.meetings(note):
                self.assertEqual(s.options["profit"]["spend"], 900000)
                with self.assertRaises(ValueError):
                    self.step(s, "choose", "profit")
                self.step(s, "choose", "balance")
                self.assertEqual(s.selected["spend"], 800000)
                for case in s.outage_cases(None):
                    if case["backup"]:
                        if "额外" in note:
                            self.assertNotIn("B", case["backup"]["units"])
                        else:
                            self.assertLess(case["backup"]["spend"], s.req.budget)
                self.step(s, "finish")
                self.check_replay(s)
        for s in self.meetings("不能有额外补贴", extra=0):
            self.step(s, "choose", "profit")
            self.assertIn("B", s.selected["units"])
            self.step(s, "conditions", dict(extra=1000))
            self.assertIsNone(s.selected)
            with self.assertRaises(ValueError):
                self.step(s, "finish")
            self.step(s, "conditions", dict(preference="利润最高"))
            self.step(s, "choose", "profit")
            self.step(s, "finish")
            self.check_replay(s)

    def test_wishes_questions_and_withdrawals(self):
        for text in ("希望三款平分", "尽量三款平分", "三款平分，能做到吗？", "假如不发补贴，利润是多少？",
                     "不发补贴，取消这个限制", "不能有额外补贴，但是不强求", "不要给额外补贴。我撤回这条要求",
                     "不要动用全部预算吗？", "不发补贴政策介绍", "优先利润，尽量少补贴"):
            for s in self.meetings(text):
                self.step(s, "choose", "profit")
                self.step(s, "finish")
                self.assertEqual(s.selected["spend"], 900000)
                self.check_replay(s)
