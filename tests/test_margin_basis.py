"""A matching amount alone does not establish the campaign's unit margin."""
import unittest
from unittest.mock import patch

from promotion.audit import audit
from promotion.claims import CLAIM_POLICY, parse_message
from promotion.data import Catalog, same_value
from promotion.engine import Session
from promotion.joint import Meeting, ReplyTape
from promotion.linked_check import parent
from promotion.model import Model


class MarginBasisTests(unittest.TestCase):
    def setUp(self):
        self.cat = Catalog()

    def parse(self, text, coupon=2000):
        return parse_message(text, self.cat, "华东", coupon=coupon, quantity=200)

    def test_only_the_affected_margin_is_held(self):
        for term in ("没减优惠券", "还没扣这次活动的券", "没把优惠券扣掉", "还没扣这次的20元优惠券",
                     "券另算", "优惠券还没减", "佣金没算", "运费另计", "按100元卖的", "每件卖100元"):
            with self.subTest(term=term):
                facts, notes = self.parse(f"B利润36元，{term}，A利润21元，C库存110件")
                self.assertEqual([(f["sku"], f["claimed"]) for f in facts], [("A", 2100), ("C", 110)])
                self.assertEqual(len(notes), 1)
                self.assertIn("商品 B 的利润计算条件", notes[0]["reason"])

    def test_same_terms_and_zero_coupon(self):
        for term in ("已扣除20元优惠券", "已计入手续费", "按129元卖的", "每件卖129元", "佣金没变"):
            with self.subTest(term=term):
                facts, notes = self.parse(f"B利润36元，{term}")
                self.assertEqual([f["claimed"] for f in facts], [3600])
                self.assertFalse(notes)
        self.assertFalse(self.parse("B利润36元，已扣除35元优惠券")[0])
        self.assertTrue(self.parse("B利润56元，没扣优惠券", 0)[0])
        self.assertFalse(self.parse("B利润56元，佣金没算", 0)[0])
        facts, _ = self.parse("B利润56元，券另算，A利润21元，券另算", lambda sku: 0 if sku == "B" else 2000)
        self.assertEqual([f["sku"] for f in facts], ["B"])

    def test_coupon_context_and_correction(self):
        for text in ("已扣20元券，更正为35元", "券按30元扣", "券减了35元", "优惠券的面值是35元",
                     "券不是20元", "已减去20.011元券", "没减平台的佣金"):
            with self.subTest(text=text):
                claims, notes = self.parse(f"B利润36元，{text}")
                self.assertFalse(claims)
                self.assertTrue(notes)
        claims, notes = self.parse("商品B已扣掉20元优惠券，商品B单件利润36元")
        self.assertEqual([c["claimed"] for c in claims], [3600])
        self.assertFalse(notes)
        self.assertFalse(self.parse("B已扣20元券，更正为35元，B利润36元")[0])

    def test_single_replay(self):
        for strategy in ("dynamic", "reuse", "round-robin"):
            s = Session(self.cat, self.cat.defaults, Model(), strategy, 25)
            s.start()
            for text in ("B利润36元，没减优惠券", "B利润36元，已扣除20元优惠券"):
                s.apply_event(dict(type="message", message=text))
            s.finish()
            states = [r["data"]["status"] for r in s.trace.records if r["kind"] == "resolution"]
            self.assertEqual(states, ["pending", "verified"])
            audit(s.trace.records, self.cat)

    def test_single_replay_keeps_the_recorded_version(self):
        def old_parser(*args, **kwargs):
            kwargs.setdefault("policy", 58)
            return parse_message(*args, **kwargs)

        s = Session(self.cat, self.cat.defaults, Model(), "dynamic", 25)
        s.start()
        event = dict(type="message", message="B利润36元，佣金没算")
        with patch("promotion.engine.parse_message", old_parser):
            s.apply_event(event)
        s.apply_event(event)
        s.finish()
        states = [r["data"]["status"] for r in s.trace.records if r["kind"] == "resolution"]
        self.assertEqual(states, ["verified", "pending"])
        audit(s.trace.records, self.cat)

    def test_new_group_message_does_not_reinterpret_previous_review(self):
        for strategy in ("dynamic", "round-robin"):
            original = dict(parent(strategy), review_policy=58, comparison_version=1,
                            trace_version=1, coordination_version=1)
            m = Meeting(self.cat, original)
            m.step(dict(kind="conditions", value=dict(quantity=400, extra=1000, coupon=2000)), ReplyTape(Model()))
            plan = m.selected
            for version, expected in ((58, "两者一致"), (CLAIM_POLICY, "暂不采纳")):
                start = len(m.trace.records)
                with patch("promotion.joint.CLAIM_POLICY", version):
                    m.step(dict(kind="message", value="B利润26元，佣金没算"), ReplyTape(Model()))
                self.assertTrue(any(expected in r["data"].get("text", "") for r in m.trace.records[start:]))
                self.assertEqual(m.selected, plan)
            saved = m.dump()
            replay = Meeting(self.cat, saved["parent"])
            for step in saved["history"]:
                replay.step(step["event"], ReplyTape(None, step))
            self.assertTrue(same_value(replay.dump(), saved))
