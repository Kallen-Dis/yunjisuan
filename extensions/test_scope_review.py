"""Regression cases for limited budgets, archived decisions and web evidence."""

import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from promotion.audit import replay_chat
from promotion.claims import parse_message
from promotion.data import Catalog
from promotion.engine import SESSION_STRATEGIES, Session
from promotion.model import Model
from promotion.scenarios import message, update
from promotion.web import Workspace


class ScopeTests(unittest.TestCase):
    def test_six_turns_preserve_the_user_update(self):
        cat = Catalog()
        for strategy in SESSION_STRATEGIES:
            with self.subTest(strategy=strategy):
                chat = Session(cat, cat.defaults, Model(), strategy, max_turns=6)
                chat.start()
                draft = chat.current_ids()
                note = message("以下信息待确认，A有500件，活动限量400件")
                self.assertEqual(chat.preview_message(note)["turns"], 0)
                chat.apply_event(note)
                self.assertEqual(chat.current_ids(), draft)
                self.assertEqual(chat.turn, 3)
                self.assertEqual(len(chat.trace.records[-1]["data"]["clauses"]), 2)
                chat.apply_event(update(coupon=3500))
                self.assertEqual(chat.finish()["sku"], "B")
                replay_chat(chat.trace.records, cat, finished=True)
                row = next(r for r in chat.trace.records if "claim_policy" in r["data"])
                for bad in (True, 1, 3, "2"):
                    row["data"]["claim_policy"] = bad
                    with self.assertRaises(ValueError):
                        replay_chat(chat.trace.records, cat, finished=True)

    def test_scope_changes_do_not_drop_confirmed_clauses(self):
        cat = Catalog()
        for text, expected in (
            ("北京：A有300件，B有210件。华东：C有110件", ["C"]),
            ("未核实：\nA库存300件\nB可售210件\n\nC有110件", ["C"]),
            ("A有300件，以下数据待确认，B有210件。C有110件", ["A", "C"]),
            ("A有300件，建议限量：200件，利润：21元。", ["A"] * 3),
            ("B在华东仓库存210件，限量210件", ["B", "B"]),
            ("A有300件，仍需确认。B有210件", ["B"]),
            ("华南仓：\n以下均已确认：A有300件\n华东仓：B有210件", ["B"]),
        ):
            parsed, _ = parse_message(text, cat, "华东")
            self.assertEqual([r["sku"] for r in parsed], expected, text)


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        t = TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.w = Workspace(Catalog(), Model(), self.root)

    def run_case(self, *events, strategy="dynamic", scenario="standard"):
        view = self.w.create_chat({"scenario": scenario, "strategy": strategy})
        for event in (*events, {"action": "finish"}):
            view = self.w.apply(view["id"], event)
        return view

    def ask(self, view, text, sku="B"):
        reply = self.w.ask(
            view["id"], {"sku": sku, "text": text, "last": view["final_id"]}
        )
        self.assertTrue(set(reply["refs"]) <= {r["id"] for r in view["records"]})
        self.assertEqual(len(reply["refs"]), len(set(reply["refs"])))
        return reply

    def test_selection_change_uses_the_same_product_and_relevant_event(self):
        for strategy in SESSION_STRATEGIES:
            v = self.run_case(
                {"action": "coupon", "coupon": "35"},
                {"action": "stock-demo"},
                strategy=strategy,
            )
            a = self.ask(v, "请问为什么改选了Ｂ？")
            self.assertIn("A单件利润由21元变为6元", a["text"])
            self.assertIn("比利润底线少9元", a["text"])
            self.assertIn("库存沿用", a["text"])
            self.assertIn("定价重新核算", a["text"])
            for record in v["records"]:
                if record["kind"] == "event" and record["data"]["type"] == "update":
                    self.assertIn(record["id"], a["refs"])
            self.assertEqual(self.ask(v, "为什么选A？")["role"], "clarify")

    def test_reuse_and_limit_approval_are_distinct(self):
        v = self.run_case(
            {"action": "coupon", "coupon": "35"},
            {"action": "coupon", "coupon": "20"},
            strategy="reuse",
        )
        a = self.ask(v, "选品理由是什么？", "A")
        self.assertIn("定价复用历史结果", a["text"])
        self.assertIn("B单件利润由21元变为36元", a["text"])
        self.assertIn("优先级更高", a["text"])
        v = self.run_case(
            {
                "action": "conditions",
                "coupon": "35",
                "region": "华南",
                "min_margin": "15",
                "quantity": 200,
            }
        )
        a = self.ask(v, "选品理由是什么？")
        self.assertIn("调整后无法发布", a["text"])
        self.assertIn("库存重新核算", a["text"])
        self.assertIn("尚需批准", a["text"])

    def test_limit_is_not_automatically_adopted(self):
        msg = "A建议限量200件。B建议限量210件。B建议限量200件。"
        v = self.run_case(
            {"action": "coupon", "coupon": "35"}, {"action": "message", "text": msg}
        )
        a = self.ask(v, "库存够吗？")
        self.assertIn("与正式限量200件不同", a["text"])
        self.assertIn("与已选商品和正式限量一致", a["text"])
        self.assertIn("定价不达标", self.ask(v, "库存够吗？", "A")["text"])
        self.assertIn("商品原价129元", self.ask(v, "商品原价多少钱？")["text"])

    def test_stock_scope_and_explicit_totals(self):
        v = self.run_case()
        for q in (
            "镇江仓库有货吗？",
            "请问温州还有多少库存？",
            "如果在嘉兴能发几单？",
            "现货翻倍后有几件？",
            "卖完能赚多少钱？",
            "锁定库存能释放多少？",
        ):
            a = self.ask(v, q)
            self.assertEqual((a["role"], a["refs"]), ("clarify", []), q)
        for q in (
            "仓库里还有多少库存？",
            "手里的库存够吗？",
            "这批货的可售量是多少？",
            "订单翻倍现货够吗？",
        ):
            self.assertEqual(self.ask(v, q)["role"], "stock", q)

    def test_rescreening_changes_threshold_not_unit_margin(self):
        v = self.run_case(
            {
                "action": "conditions",
                "coupon": "20",
                "region": "华东",
                "quantity": 200,
                "min_margin": "25",
            },
            strategy="reuse",
        )
        a = self.ask(v, "选品理由是什么？")
        self.assertIn("按新底线重筛", a["text"])
        self.assertIn("A单件利润仍为21元", a["text"])
        self.assertIn("比利润底线少4元", a["text"])
        self.assertEqual(v["output"]["sku"], "B")

    def test_zero_stock_and_missing_stock_are_not_interchangeable(self):
        v = self.run_case(scenario="ex50")
        zero = next(c["sku"] for c in v["output"]["candidates"] if c["available"] == 0)
        self.assertIn("可售0件", self.ask(v, "现货够吗？", zero)["text"])
        missing = self.ask(v, "现货够吗？", "E")
        self.assertIn("缺少", missing["text"])
        self.assertNotIn("可售0件", missing["text"])

    def test_same_length_edits_cannot_bypass_a_warm_review(self):
        v = self.run_case(scenario="numbered")
        query = ("现货够吗？", "P00002")
        original = self.ask(v, *query)
        archive = self.root / (v["id"] + ".json")
        catalog = self.root / "catalogs/numbered/catalog.json"
        for path in (archive, catalog):
            raw = path.read_bytes()
            stamp = path.stat()
            tampered = raw.replace(b'"on_hand": 250', b'"on_hand": 251', 1)
            self.assertNotEqual(raw, tampered)
            path.write_bytes(tampered)
            os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            with self.assertRaisesRegex(ValueError, "商品快照"):
                self.ask(v, *query)
            path.write_bytes(raw)
            self.assertEqual(self.ask(v, *query), original)
        self.assertEqual(json.loads(archive.read_bytes())["id"], v["id"])


class BudgetRecordTests(unittest.TestCase):
    def test_mutated_prompt_or_score_cannot_pass_archive_replay(self):
        from shutil import copytree

        from .budget import ROOT, verify_case

        with TemporaryDirectory() as t:
            base = Path(t) / "final"
            copytree(ROOT / "final", base)
            folder = base / "dynamic"
            stats = verify_case(base, "dynamic", "final")
            self.assertEqual(stats["complete_model_calls"], 5)
            for filename, old, new in (
                ("input.json", '"budget": 6', '"budget": 7'),
                ("metrics.json", '"success": true', '"success": 1'),
                ("calls.jsonl", "P00001", "P00005"),
                ("calls.jsonl", "请逐字复制", "请汇总"),
            ):
                path = folder / filename
                raw = path.read_text(encoding="utf8")
                self.assertIn(old, raw)
                path.write_text(raw.replace(old, new, 1), encoding="utf8")
                with self.assertRaises(ValueError):
                    verify_case(base, "dynamic", "final")
                path.write_text(raw, encoding="utf8")
