import json
import tempfile
import unittest
from pathlib import Path

from promotion.claims import parse_message
from promotion.data import Catalog
from promotion.joint import process
from promotion.model import Model
from promotion.web import Workspace


class LinkedInventory(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cat = Catalog()
        self.w = Workspace(self.cat, Model(), self.root)
        view = self.w.create_chat({})
        self.key = view["id"]
        self.path = self.root / "joint" / (self.key + ".json")
        self.p = dict(session=self.key, anchor=view["records"][-1]["id"],
                      strategy="dynamic", budget=120)
        self.initial = self.act(0, "conditions", dict(quantity=400, held_sku="B", hold=32))
        self.assertEqual(self.initial["selected"]["units"]["B"], 100)

    def act(self, rev, kind, data=None):
        event = dict(kind=kind)
        if data is not None:
            event["value"] = data
        return process(self.w, dict(**self.p, revision=rev, event=event))

    def report(self, text="华东仓盘点发现商品 B 只剩下 40 件。"):
        v = self.w.apply(self.key, dict(action="message", text=text))
        return v["records"][-1]["id"]

    def test_read_only_and_stale_choice(self):
        old = self.path.read_bytes()
        anchor = self.report()
        a = process(self.w, self.p)
        self.assertIsNone(a["selected"])
        self.assertEqual(a["stock_limits"]["B"]["free"], 8)
        self.assertEqual(a, process(self.w, self.p))
        self.assertEqual(a, process(Workspace(self.cat, Model(), self.root), self.p))
        for kind, data in [("finish", None), ("choose", "profit")]:
            with self.assertRaises(ValueError):
                self.act(1, kind, data)
        self.assertEqual(old, self.path.read_bytes())
        self.p["anchor"] = anchor
        selected = self.act(1, "choose", "profit")
        self.assertEqual(selected["selected"]["units"]["B"], 8)
        self.assertEqual(process(self.w, self.p), selected)
        closed = self.act(2, "finish")
        self.assertTrue(closed["closed"])
        self.report("华东仓重新盘点，商品 B 只有 20 件。")
        self.assertEqual(closed, process(self.w, self.p))

    def test_recheck_source_before_overwriting(self):
        self.p["anchor"] = self.report()
        result = self.act(1, "choose", "profit")
        result["history"][1]["incoming"][0]["reports"][0]["count"] += 1
        self.path.write_text(json.dumps(result), encoding="utf8")
        old = self.path.read_bytes()
        with self.assertRaises(ValueError):
            self.act(2, "finish")
        self.assertEqual(old, self.path.read_bytes())

    def test_nested_updates(self):
        self.p["anchor"] = self.report()
        self.act(1, "choose", "profit")
        self.p["anchor"] = self.report("华东仓重新盘点，商品 B 只剩 35 件。")
        current = process(self.w, self.p)
        self.assertEqual(current["stock_limits"]["B"]["free"], 3)
        self.assertIsNone(current["selected"])
        self.act(2, "choose", "profit")
        self.assertEqual(self.act(3, "finish")["selected"]["units"]["B"], 3)

    def test_withdrawal_scope(self):
        for text, counts in [
            ("商品 B 只剩 40 件。别用这个数字。", []),
            ("商品 B 只剩 40 件，别用这个数字，实际是 80 件。", [80]),
            ("商品 B 可售库存现为 40 件。", [40]),
            ("仓库刚刚盘点，商品 B 还剩 40 件。", [40]),
            ("B 库存已降到 40 件，请忽略这个数字。", []),
            ("B 库存现有 40 件吗？", []),
            ("华东仓盘点，B 库存 40 件，A 库存 90 件，C 库存 10 件。", [40, 90, 10]),
            ("华南仓盘点，B 库存 40 件，A 库存 90 件。", []),
            ("华南仓盘点发现商品 B 只剩下 40 件。", []),
            ("商品 B 只剩 40 件，商品 A 的单件利润为 21 元，别用这个数字。", [40]),
        ]:
            reports = []
            parse_message(text, self.cat, "华东", quantity=200, reports=reports)
            self.assertEqual([r["count"] for r in reports], counts, text)
