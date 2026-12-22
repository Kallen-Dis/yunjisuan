"""Check proposed changes against the approved quantity, including replay."""
from copy import deepcopy
import unittest

from promotion.audit import AuditError, audit
from promotion.claims import parse_message
from promotion.data import Catalog
from promotion.engine import Session
from promotion.model import Model


class LimitChangeTests(unittest.TestCase):
    def setUp(self):
        self.cat = Catalog()

    def test_region_and_proposal(self):
        for warehouse in ("华东仓", "华东仓库", "华东仓 "):
            text = warehouse + "商品 B 可售 210 件，建议把活动限量从 200 件提高到 230 件。"
            claims, held = parse_message(text, self.cat, "华东", quantity=200)
            self.assertFalse(held)
            self.assertEqual([(c["sku"], c["metric"], c["claimed"]) for c in claims],
                             [("B", "stock", 210), ("B", "quantity", 230)])
            foreign, pending = parse_message(text, self.cat, "华南", quantity=200)
            self.assertFalse(foreign)
            self.assertTrue(pending)

    def test_scope_and_direction(self):
        for tail in ("从 180 件提高到 230 件", "从 200 件降低到 220 件", "减少 200 件",
                     "增加 30 件？", "增加 30 件，尚未核实", "增加 0 件"):
            with self.subTest(tail=tail):
                claims, pending = parse_message("建议将商品 B 的限量" + tail, self.cat, "华东", quantity=200)
                self.assertFalse(claims)
                self.assertTrue(pending)
        for tail, n in (("增加 30 件", 230), ("增加到 230 件", 230), ("调到 210 件", 210),
                        ("从 200 件降到 180 件", 180), ("减少 30 件", 170)):
            c, held = parse_message("建议把商品 B 的限量" + tail, self.cat, "华东", quantity=200)
            self.assertEqual((c, held), ([dict(sku="B", metric="quantity", claimed=n)], []))

    def test_update_replay_and_provenance(self):
        for strategy in ("dynamic", "round-robin", "reuse"):
            s = Session(self.cat, self.cat.defaults, Model(), strategy, 24)
            s.start()
            event = dict(type="message", message="建议把商品 B 的活动限量增加 10 件。")
            for quantity in (200, 201, 200):
                if s.constraints.quantity != quantity:
                    s.apply_event(dict(type="update", changes=dict(quantity=quantity)))
                idx = len(s.trace.records)
                start = s.turn
                estimate = s.preview_message(event)
                self.assertEqual(len(s.trace.records), idx)
                s.apply_event(event)
                self.assertEqual(s.turn - start, estimate["turns"])
                record = s.trace.records[idx]
                self.assertEqual(record["refs"][0], s.fields["quantity"])
                self.assertEqual(record["data"]["claims"][0]["claimed"], quantity + 10)
            self.assertEqual(s.finish()["quantity"], 200)
            audit(s.trace.records, self.cat)
            changed = deepcopy(s.trace.records)
            revised = changed[idx]
            revised["refs"][0] = revised["data"]["quantity_basis"] = "r0004"
            with self.assertRaises(AuditError):
                audit(changed, self.cat)

    def test_mixed_checks(self):
        msg = "建议将商品 B 的活动限量从 200 件提高到 230 件，商品 A 的单件利润为 21 元。"
        for coupon, first in ((2000, "pricing"), (3500, "inventory")):
            c = self.cat.defaults.update(dict(coupon=coupon), self.cat.regions)
            s = Session(self.cat, c, Model(), "dynamic", 4)
            s.start()
            event = dict(type="message", message=msg)
            plan = s.preview_message(event)
            self.assertEqual(plan["steps"][0]["role"], first)
            s.apply_event(event)
            self.assertEqual(s.finish()["status"], "blocked")
            self.assertEqual([r for r in s.trace.records if r["kind"] == "dispatch"][-1]["data"]["role"], first)
