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

    def test_inline_list_controls_joint_and_single_with_separate_holds(self):
        self.w.apply(self.key, dict(action="coupon", coupon="35"))
        self.p["anchor"] = self.report("华东仓B复点确认可售206件。")
        j = self.act(1, "message", "华东仓复点确认商品A可售148件，商品B可售91件。")
        self.assertEqual(j["stock_limits"]["B"]["free"], 59)
        self.assertTrue(all(option["units"].get("B", 0) <= 59 for option in j["options"].values()))
        self.assertEqual(self.w.view(self.key)["output"]["reason"], "stock_conflict")
        j = self.act(j["revision"], "message", "华东仓复点后确认A库存待核实，B可售201件。")
        self.assertIn("A", j["stock_disputes"])
        self.assertEqual(j["stock_limits"]["B"]["free"], 169)
        view = self.w.view(self.key)
        self.assertEqual(view["output"]["sku"], "B")
        self.assertEqual(view["stock_limits"]["B"]["count"], 201)
        saved = self.w.apply(self.key, dict(action="finish", last=view["records"][-1]["id"],
                                             archive_joint_revision=j["revision"]))
        restored = Workspace(self.cat, Model(), self.root)
        self.assertFalse(restored.archive_errors)
        answer = restored.ask(self.key, dict(sku="B", text="可售库存", last=saved["final_id"]))
        self.assertIn("201", answer["text"])
        self.assertIn("追加1件", answer["text"])

    def test_sale_after_recount_from_either_chat(self):
        v = self.act(1, "message", "B复点205件")
        for direct in (True, False):
            if direct:
                v = self.act(v["revision"], "message", "B刚刚又卖出10件")
            else:
                self.p["anchor"] = self.report("华东仓B已冻结10件")
                v = process(self.w, self.p)
            self.assertIn("B", v["stock_disputes"])
            for option in v["options"].values():
                self.assertNotIn("B", option["units"])
            v = self.act(v["revision"], "message", "B复点200件")
            self.assertNotIn("B", v.get("stock_disputes", {}))
            self.assertEqual(v["stock_limits"]["B"]["free"], 168)

    def test_restart_keeps_parent_when_combination_is_unavailable(self):
        self.report("B复点205件")
        original = self.path.read_bytes()
        altered = json.loads(original)
        altered["revision"] += 1
        for value in (None, original[:40], json.dumps(altered).encode()):
            with self.subTest(missing=value is None):
                if value is None:
                    self.path.unlink()
                else:
                    self.path.write_bytes(value)
                fresh = Workspace(self.cat, Model(), self.root)
                self.assertIn("joint/" + self.path.name, fresh.meta()["unavailable_archives"])
                self.assertFalse(fresh.view(self.key).get("hasCombination"))
                self.assertTrue(fresh.view(self.key)["combination_error"])
                self.assertEqual(fresh.view(self.key)["records"], self.w.view(self.key)["records"])
                if value is not None:
                    self.assertEqual(self.path.read_bytes(), value)
        self.path.write_bytes(original)
        fresh = Workspace(self.cat, Model(), self.root)
        self.assertEqual(fresh.archive_errors, {})
        self.assertTrue(fresh.view(self.key)["hasCombination"])
        self.assertFalse(fresh.view(self.key)["editable"])

    def test_joint_storage_interruption(self):
        from unittest.mock import patch
        before = self.path.read_bytes()
        with patch("promotion.joint.os.replace", side_effect=PermissionError), self.assertRaises(PermissionError):
            self.act(1, "message", "B已冻结10件")
        self.assertEqual(self.path.read_bytes(), before)
        cleanup = tempfile.TemporaryDirectory.cleanup

        def interrupted(stage):
            cleanup(stage)
            raise PermissionError("Temporary directory busy")

        with patch.object(tempfile.TemporaryDirectory, "cleanup", interrupted):
            saved = self.act(1, "message", "B已冻结10件")
        self.assertIn("B", saved["stock_disputes"])
        self.assertEqual(saved["revision"], 2)
        self.assertEqual(process(self.w, self.p), saved)
        with self.assertRaises(ValueError):
            self.act(1, "message", "B已冻结10件")
        self.assertEqual(process(self.w, self.p), saved)

    def test_exclude_disputed_sku_until_recount(self):
        v = self.act(1, "message", "B复点100件，B复点130件")
        self.assertIn("B", v["stock_disputes"])
        self.assertIsNone(v["selected"])
        for opt in v["options"].values():
            self.assertNotIn("B", opt["units"])
        v = self.act(2, "conditions", dict(hold=40))
        self.assertEqual(v["selected"]["units"], {"A":290, "C":110})
        v = self.act(3, "message", "华东仓B复点120件")
        self.assertEqual(v["stock_limits"]["B"]["free"], 80)
        self.assertIsNone(v["selected"])
        self.assertEqual(v["options"]["profit"]["units"]["B"], 80)
        with self.assertRaises(ValueError):
            self.act(4, "finish")
        self.act(4, "choose", "profit")
        self.assertEqual(self.act(5, "finish"), process(Workspace(self.cat, Model(), self.root), self.p))

    def test_conflict_does_not_leak_into_recovery_or_other_region(self):
        self.p["anchor"] = self.report("华东仓B复点100件，B复点130件")
        v = process(self.w, self.p)
        self.assertIn("B", v["stock_disputes"])
        v = self.act(1, "conditions", dict(quantity=500, budget=0, slots=1))
        self.assertTrue(v["paths"])
        for path in v["paths"]:
            self.assertNotIn("B", path["plan"]["units"])
        path = v["paths"][0]
        v = self.act(2, "conditions", dict(slots=path["slots"], budget=path["increase"]))
        self.assertTrue(v["options"])
        self.assertNotIn("B", v["selected"]["units"])
        v = self.act(3, "conditions", dict(region="华南", quantity=200))
        self.assertNotIn("stock_disputes", v)
        self.assertIn("B", v["options"]["profit"]["units"])
        v = self.act(4, "conditions", dict(region="华东"))
        self.assertIn("B", v["stock_disputes"])
        self.assertNotIn("B", v["options"]["profit"]["units"])
        self.assertEqual(self.act(5, "finish"), process(Workspace(self.cat, Model(), self.root), self.p))

    def test_partial_recount_sync_and_reopen(self):
        self.p["anchor"] = self.report("B只剩100件")
        self.assertEqual(process(self.w, self.p)["stock_limits"]["B"]["free"], 68)
        self.p["anchor"] = self.report("华东仓复点后，B可售205件。")
        v = process(self.w, self.p)
        self.assertEqual(v["stock_limits"]["B"]["free"], 173)
        choice = self.act(1, "choose", "profit")
        self.assertEqual(choice["selected"]["units"]["B"], 100)
        self.assertEqual(self.act(2, "finish"), process(Workspace(self.cat, Model(), self.root), self.p))

    def test_saleable_subset_incoming_and_submit(self):
        self.p["anchor"] = self.report("B复点205件，其中100件可售")
        v = process(self.w, self.p)
        self.assertEqual(v["stock_limits"]["B"]["free"], 68)
        self.assertFalse(v.get("stock_disputes"))
        self.assertIsNone(v.get("selected"))
        with self.assertRaises(ValueError):
            self.act(1, "finish")
        self.act(1, "choose", "profit")
        final = self.act(2, "finish")
        self.assertEqual(final["selected"]["units"], dict(A=222, B=68, C=110))
        self.assertEqual(final, process(Workspace(self.cat, Model(), self.root), self.p))

    def test_direct_recount_resolves_only_the_verified_saleable_quantity(self):
        v = self.act(1, "message", "B复点205件，B复点可售100件")
        self.assertEqual(v["stock_disputes"]["B"]["status"], "conflict")
        with self.assertRaises(ValueError):
            self.act(2, "finish")
        v = self.act(2, "message", "B复点205件，其中只有100件可售")
        self.assertFalse(v.get("stock_disputes"))
        self.assertEqual(v["stock_limits"]["B"]["free"], 68)
        self.assertTrue(v["options"])
        for option in v["options"].values():
            self.assertLessEqual(option["units"].get("B", 0), 68)
        self.act(3, "choose", "profit")
        final = self.act(4, "finish")
        self.assertEqual(final["selected"]["units"]["B"], 68)
        self.assertEqual(final, process(Workspace(self.cat, Model(), self.root), self.p))

    def test_archive_checks_both_revisions(self):
        from promotion.web import SessionChanged
        last = self.p["anchor"]
        req = dict(action="finish", last=last)
        for rev in (None, True, 0, 2, "1"):
            with self.assertRaises(SessionChanged):
                self.w.apply(self.key, dict(req, archive_joint_revision=rev))
        self.act(1, "choose", "profit")
        with self.assertRaises(SessionChanged):
            self.w.apply(self.key, dict(req, archive_joint_revision=1))
        self.assertTrue(self.w.view(self.key)["editable"])
        self.assertFalse(process(self.w, self.p)["closed"])
        final = self.w.apply(self.key, dict(req, archive_joint_revision=2))
        self.assertFalse(final["editable"])
        self.assertFalse(process(self.w, self.p)["closed"])
        with self.assertRaises(ValueError):
            self.act(2, "finish")

    def test_closed_combination_does_not_need_archive_warning(self):
        from promotion.web import SessionChanged
        final = self.act(1, "finish")
        req = dict(action="finish", last=self.p["anchor"])
        with self.assertRaises(SessionChanged):
            self.w.apply(self.key, dict(req, archive_joint_revision=1))
        self.assertFalse(self.w.apply(self.key, req)["editable"])
        self.assertEqual(final, process(Workspace(self.cat, Model(), self.root), self.p))

    def test_later_count_replaces_only_the_correct_warehouse(self):
        self.p["anchor"] = self.report(
            "华东仓复点：A库存300件，其中240件可售，B库存205件，其中100件可售，C库存110件")
        self.assertEqual(self.act(1, "choose", "profit")["selected"]["units"]["B"], 68)
        latest = self.report("华南仓复点：A库存120件，B库存150件，华东仓复点："
                             "A库存300件，B库存205件，C库存110件，B更正为90件")
        with self.assertRaises(ValueError):
            self.act(2, "finish")
        self.p["anchor"] = latest
        current = process(self.w, self.p)
        self.assertIsNone(current["selected"])
        self.assertEqual(current["stock_limits"]["B"]["free"], 58)
        self.act(2, "choose", "profit")
        closed = self.act(3, "finish")
        self.assertEqual(closed["selected"]["units"], dict(A=232, B=58, C=110))
        self.assertEqual(closed, process(Workspace(self.cat, Model(), self.root), self.p))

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
