import tempfile
import unittest
from pathlib import Path

from promotion.claims import CLAIM_POLICY, parse_message
from promotion.data import Catalog, read_json, same_value
from promotion.joint import Meeting, ReplyTape
from promotion.model import Model
from promotion.web import Workspace


class WordingTest(unittest.TestCase):
    def setUp(self):
        self.cat = Catalog()

    def check_rows(self, text, rows, held=0):
        facts, unclear = parse_message(text, self.cat, "华东")
        self.assertEqual([(x["sku"], x["metric"], x["claimed"]) for x in facts], rows, text)
        self.assertEqual(len(unclear), held, text)

    def test_units(self):
        for label in ("还剩", "只剩", "库存只有", "仅剩下", "实际可售只有"):
            for value in ("100", "一百", "１００"):
                self.check_rows(f"仓库反馈，A{label}{value}件，活动先放200件。",
                                [("A", "stock", 100), ("A", "quantity", 200)])

    def test_controls(self):
        for text in ("A不只剩100件", "A只剩100件吗？", "A只有100元", "A只剩100件左右",
                     "A只剩100件吧", "Z只剩100件", "华南仓A只剩100件", "A只剩一百二件"):
            self.assertFalse(parse_message(text, self.cat, "华东")[0], text)
        self.check_rows("A有300件，利润21元，以上说法已证实。",
                        [("A", "stock", 300), ("A", "margin", 2100)])

    def test_mixed_warehouse(self):
        self.check_rows("华南仓B只剩100件，活动先放200件。华东仓A只剩三百件。",
                        [("A", "stock", 300)], 2)

    def test_unverified(self):
        for tag in ("以上说法未经证实", "以上信息未经证实", "两项均未核实", "上述数字都只是猜测"):
            self.check_rows("A有300件，利润21元，" + tag + "。", [], 2)
        self.check_rows("听同事说，B只剩一百件，活动先放二百件。", [], 2)

    def test_group_boundary(self):
        for sep in ("。", "\n", "，"):
            self.check_rows(f"B有210件{sep}A有300件，利润21元，这两项都是猜测。",
                            [("B", "stock", 210)], 2)
        self.check_rows("A有300件，利润21元。以上说法未经证实，B库存210件。",
                        [("B", "stock", 210)], 2)

    def test_partial(self):
        for sep in ("，", "。"):
            for note in ("后者还未核实", "利润尚未确认"):
                self.check_rows("A有300件，利润21元" + sep + note + "。", [("A", "stock", 300)], 1)
            self.check_rows("A有300件，B有210件" + sep + "前者未经证实。", [("B", "stock", 210)], 1)

    def test_one_turn(self):
        with tempfile.TemporaryDirectory() as name:
            w = Workspace(self.cat, Model(), Path(name))
            for label in ("信息", "说法", "数字"):
                p = w.create_chat(dict(max_turns=4))
                a = w.apply(p["id"], dict(action="message", text=f"A有300件，利润21元，以上{label}未经证实。"))
                self.assertEqual(a["metrics"]["turns"], 3)
                f = w.apply(p["id"], dict(action="finish"))
                self.assertEqual(f["output"]["status"], "ready")
            self.assertFalse(Workspace(self.cat, Model(), Path(name)).archive_errors)

    def test_ambiguous_count(self):
        text = "A只剩一百二件，B有210件"
        self.check_rows(text, [("B", "stock", 210)], 1)
        self.assertIn("数字", parse_message(text, self.cat, "华东")[1][0]["reason"])
        self.check_rows("B有210件。A有300件，利润21元。未经证实。", [("B", "stock", 210)], 2)

    def test_double_reference(self):
        self.check_rows("A有300件，利润21元。前者已核实，后者还未核实。", [("A", "stock", 300)], 1)
        self.check_rows("A有300件，利润21元。后者已核实，前者还未核实。", [("A", "margin", 2100)], 1)
        self.check_rows("A有300件，利润21元。前者未核实，后者未经证实。", [], 2)
        self.check_rows("华南仓A有300件，利润21元。前者未核实，后者已核实。", [], 2)

    def test_generic_caption(self):
        for title in ("库存", "库存情况如下", "库存清单"):
            self.check_rows(title + "：A只剩100件，B仅剩210件",
                            [("A", "stock", 100), ("B", "stock", 210)])
            self.check_rows("华南仓：\\n" + title + "：A只剩100件，B仅剩210件", [], 2)
            self.check_rows("华南仓：\\n" + title + "：\\nA只剩100件，B仅剩210件", [], 2)

    def test_stock_dependency(self):
        for decision in ("先放211件", "活动可以卖211件", "限量211件"):
            self.check_rows("B有209件，" + decision + "，库存待核实。A有300件。",
                            [("A", "stock", 300)], 2)
        self.check_rows("B有209件，利润21元，库存待核实。A有300件。",
                        [("B", "margin", 2100), ("A", "stock", 300)], 1)

    def test_old_parse(self):
        text = "A有300件，利润21元，以上说法未经证实。"
        self.assertEqual(len(parse_message(text, self.cat, "华东", policy=6)[0]), 2)
        self.check_rows(text, [], 2)

    def test_continue_archive(self):
        path = Path(__file__).resolve().parents[1] / "evidence/recheck/variants/1-dynamic.json"
        old = read_json(path)
        m = Meeting(self.cat, old["parent"])
        for t in old["history"][:2]:
            m.step(t["event"], ReplyTape(None, t))
        before = m.turns
        m.step(dict(kind="message", value="A有300件，利润21元，以上说法未经证实。"), ReplyTape(Model()))
        new = m.dump()
        self.assertEqual(m.turns, before)
        self.assertEqual(new["history"][-1]["review_policy"], CLAIM_POLICY)
        self.assertEqual(new["history"][:2], old["history"][:2])
        repeat = Meeting(self.cat, new["parent"])
        for t in new["history"]:
            repeat.step(t["event"], ReplyTape(None, t))
        self.assertTrue(same_value(repeat.dump(), new))
