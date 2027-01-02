"""A stopped voucher must stay out of approvals and replacement allocations."""

import unittest
from copy import deepcopy

from promotion.claims import CLAIM_POLICY
from promotion.data import Catalog
from promotion.joint import Meeting, ReplyTape
from promotion.linked_check import parent
from promotion.model import Model
from promotion.portfolio import Request, backup_limits


class CouponStopTests(unittest.TestCase):
    def setUp(self):
        self.cat = Catalog()

    def meeting(self, text, strategy="dynamic", **changes):
        settings = dict(parent(strategy), review_policy=CLAIM_POLICY, dispute_version=3,
                        confirmed_only=5, allocation_check=1, coordination_version=1,
                        comparison_version=1)
        session = Meeting(self.cat, settings)
        terms = dict(quantity=400, slots=3, preference=text, coupon=2000, extra=1000,
                     budget=900000, held_sku="B", hold=32, floor=1500)
        self.step(session, "conditions", {**terms, **changes})
        return session

    @staticmethod
    def step(session, kind, value=None):
        event = dict(kind=kind)
        if value is not None:
            event["value"] = value
        session.step(event, ReplyTape(Model()))

    def replay(self, session):
        copy = Meeting(self.cat, session.parent)
        for record in session.history:
            copy.step(record["event"], ReplyTape(None, record))
        self.assertEqual(session.dump(), copy.dump())

    def test_manual_selection_and_replacement_match_the_voucher_rule(self):
        for strategy in ("dynamic", "round-robin"):
            s = self.meeting("利润优先，追加券已停发", strategy)
            self.assertIsNone(s.selected)
            before = deepcopy(s.dump())
            with self.assertRaisesRegex(ValueError, "追加券"):
                self.step(s, "choose", "profit")
            self.assertEqual(s.dump(), before)
            self.step(s, "choose", "saving")
            self.assertEqual(s.selected["units"], {"A": 290, "C": 110})
            cases = {r["sku"]: r for r in s.outage_cases(None)}
            self.assertEqual(cases["A"]["capacity_without"], 360)
            for case in cases.values():
                self.assertNotIn("B", case["backup"]["units"])
            self.step(s, "finish")
            self.assertEqual(s.trace.index[s.last]["data"]["plan"]["spend"], 800000)
            self.replay(s)

    def test_voucher_types_and_condition_changes(self):
        for text, coupon, extra in (("追加券已用完", 2000, 0), ("通用券暂停发放", 0, 1000),
                                    ("通用和追加券都已停发", 0, 0), ("优惠券已发完", 0, 0)):
            with self.subTest(text=text):
                s = self.meeting("利润优先，" + text)
                with self.assertRaises(ValueError):
                    self.step(s, "choose", "profit")
                self.step(s, "conditions", dict(coupon=coupon, extra=extra))
                self.step(s, "choose", "profit")
                self.assertIn("B", s.selected["units"])
                self.step(s, "finish")
                self.replay(s)

    def test_bounds_still_apply_to_the_same_allocation(self):
        for term in ("追加券已取消", "追加券已经停用", "没追加券了", "额外券用完了",
                     "暂停发放追加券", "追加券先停了", "利润优先并停发追加券"):
            req = Request.parse(dict(quantity=400, preference=term + "，至少两款，最多三款，预算不能用完"), self.cat)
            self.assertEqual(backup_limits(req), ([2, 3], req.budget - 1, {"extra"}), term)

    def test_not_a_campaign_wide_stop(self):
        for text in ("追加券尚未停发", "追加券没停用", "追加券没有取消", "追加券已恢复",
                     "追加券已停发，但现在已恢复", "追加券停发了吗？", "请问追加券已用完吗",
                     "如果预算不足，暂停发放追加券", "追加券已停发，撤回这条要求",
                     "追加券已停用，现在恢复了追加券", "追加券先停了，后来恢复发放",
                     "追加券已经停发，已撤回这项要求", "追加券已停发，对吗？",
                     "追加券预算已用完", "上次追加券已领完", "部分追加券已停发",
                     "华南仓追加券已停发", "如果追加券已停发，利润能有多少？"):
            self.assertIsNone(backup_limits(Request.parse(dict(preference=text), self.cat)), text)

    def test_restoring_one_voucher_does_not_enable_the_other(self):
        for text, remaining in (("通用券和追加券均已停发，通用券已恢复", "extra"),
                                ("双券用完了，现在恢复了追加券", "base"),
                                ("额外券已停发，通用券恢复发放", "extra")):
            req = Request.parse(dict(preference=text), self.cat)
            self.assertEqual(backup_limits(req)[2], {remaining}, text)

    def test_original_policy_can_still_be_replayed(self):
        text = "利润优先，追加券已停发"
        s = Meeting(self.cat, self.meeting(text).parent)
        old = dict(mode="offline", name="", calls=[], preference_control=41, backup_control=15)
        s.step(dict(kind="conditions", value=dict(quantity=400, preference=text)), ReplyTape(None, old))
        s.step(dict(kind="choose", value="profit"), ReplyTape(None, old))
        self.assertEqual(s.selected["units"]["B"], 100)
        # A fresh confirmation rechecks the old choice under current rules.
        with self.assertRaisesRegex(ValueError, "追加券"):
            self.step(s, "finish")
        s.step(dict(kind="finish"), ReplyTape(None, old))
        self.assertTrue(s.trace.index[s.last]["data"]["approved"])
        self.replay(s)


if __name__ == "__main__":
    unittest.main()
