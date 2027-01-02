import json
import tempfile
import unittest
from pathlib import Path

from promotion.data import Catalog
from promotion.joint import process
from promotion.model import Model
from promotion.web import Workspace


class TurnReview(unittest.TestCase):
    def start(self, strategy, budget):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.w = Workspace(Catalog(), Model(), self.root)
        v = self.w.create_chat({})
        self.args = dict(session=v["id"], anchor=v["records"][-1]["id"],
                         strategy=strategy, budget=budget)
        self.path = self.root / "joint" / (v["id"] + ".json")
        self.act(0, "conditions", dict(quantity=400, held_sku="B", hold=32))

    def act(self, rev, kind, value=None):
        event = dict(kind=kind)
        if value is not None:
            event["value"] = value
        return process(self.w, dict(self.args, revision=rev, event=event))

    def test_last_turn_keeps_exactly_sufficient_stock(self):
        for strategy, initial in (("dynamic", 7), ("round-robin", 9)):
            for count in (131, 132, 133):
                with self.subTest(strategy=strategy, count=count):
                    self.start(strategy, initial)
                    v = self.act(1, "message", f"B复点{count}件")
                    self.assertEqual(v["turns"], initial)
                    self.assertEqual(v["stock_limits"]["B"]["free"], count - 32)
                    if count < 132:
                        self.assertTrue(v["closed"])
                        self.assertFalse(v["records"][-1]["data"]["approved"])
                    else:
                        self.assertEqual(v["records"][-1]["kind"], "review_deferred")
                        self.assertEqual(v["selected"]["units"]["B"], 100)
                        v = self.act(2, "finish")
                    self.assertEqual(v, process(self.w, self.args))

    def test_stale_approval_and_archive(self):
        for strategy, initial in [("dynamic", 7), ("round-robin", 9)]:
            self.start(strategy, initial)
            a = self.act(1, "message", "华东仓盘点，商品 B 只剩 40 件。")
            self.assertTrue(a["closed"])
            self.assertFalse(a["records"][-1]["data"]["approved"])
            self.assertIsNone(a["selected"])
            self.assertEqual(a["turns"], initial)
            self.assertEqual(a["records"][-2]["data"]["excess"], {"B": 92})
            old = self.path.read_bytes()
            for rev in (1, 2):
                with self.assertRaises(ValueError):
                    self.act(rev, "finish")
            self.assertEqual(old, self.path.read_bytes())
            self.assertEqual(a, process(Workspace(Catalog(), Model(), self.root), self.args))
            a["records"][-2]["data"]["remaining"] += 1
            self.path.write_text(json.dumps(a), encoding="utf8")
            with self.assertRaises(ValueError):
                process(self.w, self.args)

    def test_choose_boundaries(self):
        for strategy, cost in [("dynamic", 11), ("round-robin", 15)]:
            for goal in ("profit", "balance", "saving"):
                for budget in (cost-1, cost):
                    self.start(strategy, budget)
                    self.act(1, "message", "B库存已降为40件。")
                    if budget == cost-1:
                        old = self.path.read_bytes()
                        with self.assertRaisesRegex(ValueError, "重新选择需要"):
                            self.act(2, "choose", goal)
                        self.assertEqual(old, self.path.read_bytes())
                        with self.assertRaises(ValueError):
                            self.act(2, "finish")
                        self.assertFalse(self.act(2, "stop")["records"][-1]["data"]["approved"])
                    else:
                        self.act(2, "choose", goal)
                        end = self.act(3, "finish")
                        self.assertEqual(end["turns"], cost)
                        self.assertLessEqual(end["selected"]["units"].get("B", 0), 8)

    def test_return_to_region_and_recount(self):
        for st in ("dynamic", "round-robin"):
            self.start(st, 90)
            self.act(1, "message", "华东仓盘点，B 库存 40 件。")
            self.act(2, "choose", "profit")
            self.assertNotIn("stock_limits", self.act(3, "conditions", dict(region="华南")))
            east = self.act(4, "conditions", dict(region="华东"))
            self.assertEqual(east["selected"]["units"]["B"], 8)
            clear = self.act(5, "message", "B 重新盘点后可售 210 件。")
            self.assertNotIn("stock_limits", clear)
            self.assertIsNone(clear["selected"])
            self.act(6, "choose", "profit")
            end = self.act(7, "finish")
            self.assertEqual(end["selected"]["units"]["B"], 100)
            self.assertEqual(process(self.w, self.args), end)

    def test_still_valid_saving_plan_needs_fresh_comparison(self):
        for st in ("dynamic", "round-robin"):
            self.start(st, 50)
            old = self.act(1, "choose", "saving")
            new = self.act(2, "message", "华东仓盘点，B 库存 40 件。")
            self.assertEqual(old["selected"], new["selected"])
            self.assertIn("80.00 元", new["records"][-1]["data"]["text"])
            self.assertIn("40.00 元", new["records"][-1]["data"]["text"])
            end = self.act(3, "finish")
            self.assertEqual(end["records"][-1]["data"]["comparison"], dict(saved=8000, lost=4000))
            self.assertEqual(process(self.w, self.args), end)

    def test_unselected_stale_alternative_cannot_be_approved(self):
        self.start("dynamic", 12)
        self.act(1, "choose", "saving")
        self.act(2, "choose", "saving")
        new = self.act(3, "message", "商品 B 只剩 40 件，商品 A 的单件利润为 21 元。")
        self.assertEqual(new["records"][-1]["kind"], "review_deferred")
        self.assertEqual(new["options"]["profit"]["units"]["B"], 8)
        self.assertEqual(new["turns"], 11)
        with self.assertRaises(ValueError):
            self.act(4, "choose", "profit")
        self.assertNotIn("B", self.act(4, "finish")["selected"]["units"])
