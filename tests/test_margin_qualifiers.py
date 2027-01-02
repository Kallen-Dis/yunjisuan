"""Unit margins must use the quoted coupon and the correct side of the discount."""
import unittest

from promotion.claims import CLAIM_POLICY, parse_message
from promotion.data import Catalog, same_value
from promotion.engine import Session
from promotion.joint import Meeting, ReplyTape
from promotion.linked_check import parent
from promotion.model import Model


class MarginQualifierTests(unittest.TestCase):
    def setUp(self):
        self.catalog = Catalog()

    def parse(self, text, **kwargs):
        kwargs.setdefault("coupon", 2000)
        facts, notes = parse_message(text, self.catalog, "华东", quantity=200, **kwargs)
        return [(f["sku"], f["claimed"]) for f in facts], notes

    def test_face_value_before_and_after_margin(self):
        for term in ("券按35算", "优惠券按35元算", "券额按三十五元计算", "按券35算", "券按20.01元扣"):
            for text in (f"{term}，B利润36元", f"B利润36元，{term}"):
                with self.subTest(text=text):
                    facts, notes = self.parse(text)
                    self.assertFalse(facts)
                    self.assertEqual(len(notes), 1)
                    self.assertIn("商品 B", notes[0]["reason"])
        self.assertEqual(self.parse("B利润36元，券按20算"), ([("B", 3600)], []))
        self.assertEqual(self.parse("券按零元算，B利润56元", coupon=0), ([("B", 5600)], []))
        self.assertEqual(self.parse("券按35算，B利润36元", policy=63), ([("B", 3600)], []))

    def test_selling_price_and_payment_are_distinct(self):
        for label, correct in (("券后售价", 109), ("券后卖", 109), ("到手", 109), ("成交价", 109),
                               ("卖了", 129), ("售价", 129)):
            with self.subTest(label=label):
                self.assertEqual(self.parse(f"B利润36元，{label}{correct}元"), ([("B", 3600)], []))
                facts, notes = self.parse(f"B利润36元，{label}{correct - 1}.99元")
                self.assertFalse(facts)
                self.assertEqual(len(notes), 1)
        self.assertEqual(self.parse("B利润36元，券后卖出100件")[0], [("B", 3600)])

    def test_shared_and_local_assumptions(self):
        for clause in ("以上都没扣券", "均未扣除费用", "两款都没扣券", "所有商品未减优惠券"):
            with self.subTest(clause=clause):
                facts, notes = self.parse(f"A利润21元，B利润36元，{clause}，C利润37元，D库存250件")
                self.assertEqual(facts, [("C", 3700), ("D", 250)])
                self.assertIn("商品 A、B", notes[0]["reason"])
        self.assertEqual(self.parse("A利润21元，B利润36元，B券按35算")[0], [("A", 2100)])
        self.assertEqual(self.parse("A利润21元，B利润26元，以上均按券20算",
                                    coupon=lambda sku: 2000 if sku == "A" else 3000)[0], [("A", 2100)])

    def test_recheck_after_coupon_change(self):
        for strategy in ("dynamic", "round-robin", "reuse"):
            s = Session(self.catalog, self.catalog.defaults, Model(), strategy, 25)
            s.start()
            message = dict(type="message", message="券按35算，B利润36元")
            s.apply_event(message)
            self.assertEqual(s.turn, 3)
            self.assertEqual(s.candidate()["sku"], "A")
            s.apply_event(dict(type="update", changes=dict(coupon=3500)))
            s.apply_event(message)
            s.apply_event(dict(type="message", message="B单件利润21元，券后售价94元"))
            plan = s.finish()
            self.assertEqual((plan["sku"], plan["coupon"], plan["margin"]), ("B", 3500, 2100))
            statuses = [row["data"]["status"] for row in s.trace.records if row["kind"] == "resolution"]
            self.assertEqual(statuses, ["pending", "rejected", "verified"])

    def test_group_extra_discount_and_replay(self):
        current = dict(parent("dynamic"), review_policy=CLAIM_POLICY, comparison_version=1,
                       trace_version=1, coordination_version=1)
        m = Meeting(self.catalog, current)
        m.step(dict(kind="conditions", value=dict(quantity=400, coupon=2000, extra=1000)), ReplyTape(Model()))
        selected = m.selected
        for term, verdict in (("券按20算", "暂不采纳"), ("券后售价109元", "暂不采纳"),
                              ("券按30算", "两者一致"), ("券后售价99元", "两者一致")):
            start = len(m.trace.records)
            m.step(dict(kind="message", value=f"B利润26元，{term}"), ReplyTape(Model()))
            self.assertTrue(any(verdict in r["data"].get("text", "") for r in m.trace.records[start:]), term)
            self.assertEqual(m.selected, selected)
        saved = m.dump()
        replay = Meeting(self.catalog, saved["parent"])
        for step in saved["history"]:
            replay.step(step["event"], ReplyTape(None, step))
        self.assertTrue(same_value(replay.dump(), saved))
