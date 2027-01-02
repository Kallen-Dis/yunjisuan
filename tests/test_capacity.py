import tempfile
import unittest
from pathlib import Path

from promotion.data import Catalog, same_value, read_json
from promotion.model import Model
from promotion.joint import Meeting, ReplyTape, make_parent, process
from promotion.joint_check import ROOT
from promotion.web import Workspace


class CapacityTests(unittest.TestCase):
    def start(self, strategy="dynamic"):
        view = read_json(ROOT / "dynamic-parent.json")
        p = make_parent(view, view["records"][-1]["id"], strategy, 120)
        p["review_policy"] = 14
        m = Meeting(Catalog(), p)
        self.step(m, "conditions", dict(quantity=400, held_sku="B", hold=32))
        return m

    def step(self, m, kind, value=None):
        e = dict(kind=kind)
        if value is not None:
            e["value"] = value
        m.step(e, ReplyTape(Model()))

    def replay(self, m):
        copy = Meeting(m.cat, m.parent)
        for h in m.history:
            copy.step(h["event"], ReplyTape(None, h))
        self.assertTrue(same_value(copy.dump(), m.dump()))

    def test_reallocation(self):
        for strategy in ("dynamic", "round-robin"):
            for goal in ("profit", "saving", "balance"):
                m = self.start(strategy)
                self.step(m, "message", "华东仓刚盘点完，商品 B 只剩 40 件。")
                self.assertIsNone(m.selected)
                self.assertEqual(m.caps["B"]["free"], 8)
                self.assertEqual(m.options["profit"]["units"], dict(A=282,B=8,C=110))
                self.step(m, "choose", goal)
                self.step(m, "finish")
                self.assertLessEqual(m.selected["units"].get("B",0),8)
                self.replay(m)

    def test_recount(self):
        m = self.start()
        for text in ("B只剩40件", "B只剩80件", "B复点为210件，尚未核实", "华南仓B复点为210件"):
            self.step(m, "message", text)
            self.assertEqual(m.caps["B"]["free"],8)
        self.step(m, "conditions", dict(region="华南",hold=0))
        self.assertFalse(m.caps)
        self.step(m, "conditions", dict(region="华东",hold=32))
        self.assertEqual(m.caps["B"]["free"],8)
        self.step(m, "message", "商品 B 重新盘点后可售 210 件。")
        self.assertFalse(m.caps)
        self.assertEqual(m.options["profit"]["units"]["B"],100)
        self.replay(m)

    def test_recount_below_catalog_with_reserve(self):
        for strategy in ("dynamic", "round-robin"):
            m = self.start(strategy)
            for msg, free in (("B只剩100件", 68), ("B复点到205件", 173),
                              ("B复点到32件", 0), ("B复点到80件", 48)):
                self.step(m, "message", msg)
                self.assertEqual(m.caps["B"]["free"], free)
                for plan in m.options.values():
                    self.assertLessEqual(plan["units"].get("B", 0), free)
            self.step(m, "choose", "profit")
            self.step(m, "finish")
            self.assertEqual(m.selected["units"]["B"], 48)
            self.replay(m)

    def test_infeasible(self):
        m = self.start()
        for k in "ABCD":
            self.step(m, "message", f"商品 {k} 只剩 0 件。")
        self.assertFalse(m.options or m.selected)
        self.replay(m)
        with self.assertRaises(ValueError):
            self.step(m, "finish")

    def test_unverified(self):
        for text in ("B只剩40件吗？", "华南仓刚盘点完，商品 B 只剩 40 件。", "商品 B 只剩 40 件，尚未核实。"):
            m = self.start()
            self.step(m, "message", text)
            self.assertFalse(m.caps)
            self.assertEqual(m.selected["units"]["B"],100)
            self.replay(m)

    def test_parent_and_archives(self):
        with tempfile.TemporaryDirectory() as t:
            w = Workspace(Catalog(), Model(), t)
            v = w.create_chat({})
            v = w.apply(v["id"], dict(action="message",text="商品 B 只剩 40 件。"))
            p = dict(session=v["id"], anchor=v["records"][-1]["id"], strategy="dynamic", budget=80)
            j = process(w,dict(**p, revision=0,event=dict(kind="conditions",value=dict(quantity=400,hold=32,held_sku="B"))))
            self.assertEqual(j["selected"]["units"]["B"],8)
            self.assertTrue(same_value(j,process(w,p)))
            v = w.apply(v["id"], dict(action="message",text="商品 B 只剩 0 件。"))
            with self.assertRaises(ValueError):
                process(w,dict(**p,revision=1,event=dict(kind="finish")))
            self.assertEqual(process(w,p)["revision"],1)

    def test_lower_limit(self):
        with tempfile.TemporaryDirectory() as t:
            w = Workspace(Catalog(), Model(), t)
            v = w.create_chat({})
            for e in (dict(action="coupon",coupon="35"),
                      dict(action="message",text="商品 B 只剩 100 件。"),
                      dict(action="conditions",coupon="35",min_margin="15",quantity=100,region="华东"),
                      dict(action="finish")):
                v = w.apply(v["id"],e)
            self.assertEqual(v["stock_limits"]["B"]["count"],100)
            saved = Workspace(Catalog(), Model(), t)
            self.assertEqual(saved.views[v["id"]]["stock_limits"], v["stock_limits"])
            if hasattr(saved, "ask") and hasattr(saved, "scenarios"):
                reply = saved.ask(v["id"],dict(sku="B",text="可售库存",last=v["final_id"]))
                self.assertIn("刚好够用",reply["text"])
                self.assertNotIn("追加",reply["text"])
                self.assertIn(v["stock_limits"]["B"]["event"],reply["refs"])
