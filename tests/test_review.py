from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from promotion.audit import audit, AuditError
from promotion.data import Catalog
from promotion.engine import Session
from promotion.claims import parse_message
from promotion.model import Model
from promotion.web import Workspace
from promotion.joint import process


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.cat = Catalog()

    def run_case(self, text, budget=6, strategy="dynamic", coupon=2000):
        s = Session(self.cat, self.cat.defaults.update(dict(coupon=coupon), self.cat.regions),
                    Model(), strategy, budget)
        s.start()
        event = dict(type="message", message=text)
        preview = s.preview_message(event)["steps"]
        s.apply_event(event)
        final = s.finish()
        dispatch = [r["data"] for r in s.trace.records if r["kind"] == "dispatch"][3:]
        self.assertEqual(preview[:budget - 3],
                         [dict(role=d["role"], action=d["action"]) for d in dispatch])
        audit(s.trace.records, self.cat)
        return dispatch, final, s.trace.records

    def test_affected_item_moves_with_coupon(self):
        for strategy in ["dynamic", "reuse"]:
            for coupon, first in [(2000, "pricing"), (3500, "inventory")]:
                a, f, rows = self.run_case("B有500件，A利润1元", 4, strategy, coupon)
                self.assertEqual(a[0]["role"], first)
                self.assertEqual(a[0]["check_priority"]["reason"], "affected")
                self.assertEqual(a[0]["check_priority"]["first"], first)
                self.assertEqual(a[0]["check_priority"][first], [1, 1])
                self.assertEqual(f["status"], "blocked")
                self.assertEqual(len(f["unverified_claims"]), 1)
                self.assertIsNone(f["sku"])
                self.assertEqual([r["data"]["status"] for r in rows if r["kind"] == "resolution"], ["rejected"])

    def test_duplicate_or_reordering_does_not_inflate_priority(self):
        for text in ("B库存500件，B库存501件，B利润1元，C利润2元",
                     "C利润2元，B利润1元，B库存500件，B库存501件"):
            a, f, _ = self.run_case(text)
            self.assertEqual(a[0]["role"], "pricing")
            self.assertEqual(a[0]["check_priority"]["inventory"], [0, 1])
            self.assertEqual(a[0]["check_priority"]["reason"], "coverage")
            self.assertEqual(f["sku"], "A")
        a, _, _ = self.run_case("A利润1元，A库存500件")
        self.assertEqual(a[0]["role"], "inventory")
        self.assertEqual(a[0]["check_priority"]["reason"], "tie")

    def test_default_priority_is_checked_and_old_logs_remain_readable(self):
        text = "商品 A 的库存为 300 件，商品 B 的单件利润为 21 元。"
        _, _, rows = self.run_case(text)
        decision = next(r["data"] for r in rows if "check_priority" in r["data"])
        self.assertEqual(decision["check_priority"]["first"], "inventory")
        decision["check_priority"]["reason"] = "tie"
        with self.assertRaises(AuditError):
            audit(rows, self.cat)
        # An older trace omitted the reason when inventory was first.
        decision.pop("check_priority")
        audit(rows, self.cat)
        fixed, _, _ = self.run_case(text, strategy="round-robin")
        self.assertFalse(any("check_priority" in d for d in fixed))

    def test_both_actions_finish_no_hidden_approval(self):
        for strategy in ("dynamic", "round-robin", "reuse"):
            a, f, rows = self.run_case("B有500件，A利润1元", 6, strategy)
            self.assertEqual(a[0]["role"], "inventory" if strategy == "round-robin" else "pricing")
            self.assertEqual([r["data"]["status"] for r in rows if r["kind"] == "resolution"],
                             ["rejected", "rejected"])
            self.assertEqual((f["sku"], f["quantity"]), ("A", 200))

    def test_changed_reason_fails_replay(self):
        _, _, rows = self.run_case("B有500件，A利润1元")
        for field, value in [("first", "inventory"), ("reference", "r0001"), ("pricing", [8, 9])]:
            copy = deepcopy(rows)
            next(r["data"]["check_priority"] for r in copy if "check_priority" in r["data"])[field] = value
            with self.assertRaises(AuditError):
                audit(copy, self.cat)

    def test_explicit_reports_and_area_scope(self):
        for text in ["仓库刚确认，B还有500件，活动先放400件",
                     "库房刚刚反馈：商品Ｂ还有五百件，活动先放四百件",
                     "华东仓库已核实，B还剩五百件，计划上架４００件"]:
            c, u = parse_message(text, self.cat, "华东")
            self.assertEqual([(x["metric"],x["claimed"]) for x in c],
                             [("stock",500),("quantity",400)], text)
            self.assertFalse(u)
        text = "华东B能卖二百一十件，华南B只能卖一百五十件"
        for area,n in [("华东",210), ("华南",150)]:
            c, u = parse_message(text, self.cat, area)
            self.assertEqual(c,[dict(sku="B",metric="quantity",claimed=n)])
            self.assertEqual(len(u), 1)

    def test_qualified_reports_are_not_assertions(self):
        for text in ["B能卖一百二件", "B还有500件，活动先放400件，情况属实吗？",
                     "仓库没有确认，B还有五百件", "举个例子，B还有五百件，活动先放四百件",
                     "B不能卖四百件", "B还有五百件，这条消息不对", "B还能卖四百件吗？",
                     "华南仓库刚确认，B还有500件，活动先放400件",
                     "仓库刚确认，B还有五百件，活动先放四百件，未核实"]:
            self.assertFalse(parse_message(text, self.cat, "华东")[0],text)
        self.assertFalse(parse_message("仓库刚确认，B还有500件，活动先放400件", self.cat, "华东", policy=5)[0])

    def test_joint_uses_its_own_selected_items(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = Workspace(self.cat, Model(), Path(tmp))
            p = w.create_chat({})
            args = dict(session=p["id"],anchor=p["records"][-1]["id"],budget=60,strategy="dynamic")
            a = process(w,dict(args,revision=0,event=dict(kind="conditions",value=dict(quantity=400))))
            self.assertNotIn("D", a["selected"]["units"])
            b = process(w,dict(args,revision=1,event=dict(kind="message",value="D库存999件，C利润1元")))
            turns = [r["data"]["role"] for r in b["records"][len(a["records"]):] if r["kind"]=="dispatch"]
            self.assertEqual(turns, ["pricing","inventory","planner"])
            self.assertEqual(b["selected"],a["selected"])
            c = process(w,dict(args,revision=2,event=dict(kind="message",value="仓库刚确认，B还有500件，活动先放400件")))
            self.assertEqual(c["selected"],a["selected"])
            self.assertEqual(process(w,dict(session=p["id"])),c)
