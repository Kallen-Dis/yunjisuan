"""New observations must not overwrite the warehouse snapshot."""
import copy
import unittest

from promotion.audit import audit, AuditError
from promotion.claims import parse_message
from promotion.data import Catalog
from promotion.engine import Session
from promotion.model import Model


class StockReview(unittest.TestCase):
    def start(self, strategy="dynamic", turns=24):
        cat = Catalog()
        s = Session(cat, cat.defaults.update({"coupon": 3500}, cat.regions), Model(), strategy, turns)
        s.start()
        self.assertEqual(s.candidate()["sku"], "B")
        return s

    def send(self, s, text):
        msg = dict(type="message", message=text)
        before = s.turn
        estimate = s.preview_message(msg)
        s.apply_event(msg)
        self.assertEqual(s.turn - before, min(estimate["remaining"], estimate["turns"]))

    def test_recount_blocks_and_relinks(self):
        for strategy in ("dynamic", "round-robin", "reuse"):
            for phrase in ("商品 B 的库存只有 100 件了", "华东仓刚盘点完，商品 B 只剩 100 件",
                           "商品 B 可售库存从 210 件降到 100 件", "商品 B 目前只剩一百件",
                           "华东仓刚盘点完，商品 B 可售 100 件", "B库存已从210件降到了100件"):
                with self.subTest(strategy=strategy, phrase=phrase):
                    s = self.start(strategy)
                    self.send(s, phrase + "，商品 A 的单件利润为 6 元。")
                    out = s.finish()
                    self.assertEqual((out["status"], out["sku"], out["finish_reason"]),
                                     ("blocked", None, "stock_conflict"))
                    reports = out["stock_conflict"]["reports"]
                    self.assertEqual([r["count"] for r in reports], [100])
                    self.assertEqual(out["stock_conflict"]["snapshot"], 210)
                    self.assertIn(reports[0]["event"], s.trace.records[-1]["refs"])
                    checks = [r["data"] for r in s.trace.records if r["kind"] == "resolution"]
                    self.assertEqual({(r.get("metric"),r.get("verified")) for r in checks},
                                     {("stock",210), ("margin",600)})
                    audit(s.trace.records, s.catalog)

    def test_recount_and_region(self):
        for strategy in ("dynamic", "round-robin", "reuse"):
            s = self.start(strategy)
            self.send(s, "商品 B 只剩 100 件。")
            self.assertEqual(s.candidate()["status"], "blocked")
            self.send(s, "华南仓商品 B 复点为 210 件。")
            self.send(s, "商品 B 复点为 210 件，尚未核实。")
            self.send(s, "商品 A 复点为 300 件。")
            self.assertEqual(s.candidate()["status"], "blocked")
            self.send(s, "商品 B 复点为 210 件。")
            self.assertEqual(s.finish()["sku"], "B")
            audit(s.trace.records, s.catalog)

    def test_changes_keep_earlier_warning(self):
        s = self.start()
        self.send(s, "B库存降到了100件。")
        for changes, sku in [({"quantity":100},"B"), ({"quantity":101},None), ({"coupon":2000},"A"),
                             ({"coupon":3500},None), ({"region":"华南"},"B"), ({"region":"华东"},None)]:
            s.apply_event(dict(type="update",changes=changes))
            self.assertEqual(s.candidate()["sku"], sku, changes)
        self.assertEqual(s.finish()["reason"], "stock_conflict")

    def test_below_zero_and_wrong_direction(self):
        for text in ("B只剩-2件", "B只剩 1 2 件", "B库存从100件降至200件", "B库存从200件升到100件",
                     "B不只剩100件", "B只剩100件吗？", "B只剩约100件", "B只剩100件吧",
                     "华南仓刚盘点完，商品 B 只剩 100 件", "B只剩100件，尚未核实", "如果B只剩100件"):
            reports = []
            facts, wait = parse_message(text,Catalog(),"华东",quantity=200,reports=reports)
            self.assertFalse(reports or facts, text)
            self.assertTrue(wait, text)

    def test_hold_boundary(self):
        for n in (0, 1, 199, 200, 201, 210, 211):
            s = self.start()
            self.send(s, f"B只剩{n}件")
            self.assertEqual(s.finish()["status"], "blocked" if n < 200 else "ready")

    def test_proposals(self):
        for tail in ("吧", "试试", "试一下", "好了", ""):
            s = self.start()
            self.send(s, "建议把商品 B 的活动限量从 200 件改成 230 件" + tail + "，商品 A 的单件利润为 6 元。")
            self.assertEqual(s.finish()["quantity"], 200)
            self.assertEqual(sorted((r["data"].get("metric"),r["data"]["status"]) for r in s.trace.records
                                    if r["kind"] == "resolution"), [("margin","verified"),("quantity","rejected")])

    def test_trace_cannot_claim_approval(self):
        s = self.start()
        self.send(s,"B库存只有99件了。")
        s.finish()
        for change in ("count","delete","status","source"):
            rows = copy.deepcopy(s.trace.records)
            event = next(x for x in rows if x["data"].get("stock_reports"))
            if change == "count":
                event["data"]["stock_reports"][0]["count"] = 200
            elif change == "delete":
                del event["data"]["stock_reports"]
            elif change == "source":
                rows[-1]["data"]["stock_conflict"]["reports"][0]["event"] = "r0001"
            else:
                rows[-1]["data"]["status"] = "ready"
            with self.assertRaises(AuditError):
                audit(rows, s.catalog)

    def test_no_budget_for_check(self):
        s = self.start(turns=3)
        self.send(s, "B 只剩 100 件。")
        self.assertEqual(s.finish()["finish_reason"],"turn_budget_exhausted")
