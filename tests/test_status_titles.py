import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from promotion.count_language import partial_counts
from promotion.data import Catalog
from promotion.joint import process
from promotion.model import Model
from promotion.web import Workspace


class StatusTitles(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.w = Workspace(Catalog(), Model(), self.root)
        self.key = self.w.create_chat({})["id"]
        self.revision = 0

    def joint(self, kind=None, value=None):
        payload = dict(session=self.key, anchor=self.w.view(self.key)["records"][-1]["id"],
                       strategy="dynamic", budget=80, revision=self.revision)
        if kind:
            payload["event"] = dict(kind=kind)
            if value is not None:
                payload["event"]["value"] = value
        result = process(self.w, payload)
        self.revision = result["revision"]
        return result

    def single(self, action, **fields):
        self.w.apply(self.key, dict(action=action, **fields))
        return self.w.view(self.key)

    def test_only_factual_local_statuses_hold_stock(self):
        for text, names in (
            ("华东仓复点：B已售罄", {"B"}),
            ("华东仓库存：B已售罄", {"B"}),
            ("华东仓库盘点结果：商品Ｂ、D均已售罄。", {"B", "D"}),
            ("华东库存：B全部冻结，明天到货50件。", {"B"}),
            ("华南仓复点：B已售罄。华东仓清点：C无法供货。", {"C"}),
            ("华东仓复点：B已断供，华南仓复点：C已断供。", {"B"}),
            ("华南仓复点：B已售罄", set()),
            ("华南仓：\n复点：A可售100件。\n库存：B已售罄", set()),
            ("华南仓：\n复点：A可售100件。\n库存：B已售罄\n华东仓：\n复点：C已售罄", {"C"}),
            ("华东仓复点：B已售罄吗？", set()),
            ("华东仓复点：B已售罄，刚才说错了。", set()),
            ("华东仓复点：B已售罄，消息未核实。", set()),
            ("华东仓复点：B已断供，以上消息未经核实。", set()),
            ("华东仓复点：B已断供。以上仅为假设。", set()),
            ("以下消息尚未核实：\n华东仓复点：B已断供，C已售罄。", set()),
            ("华东仓复点：B、C同时断供。", {"B", "C"}),
            ("华东仓复点：B、C同时断供，消息可靠吗？", set()),
            ("如果华东仓复点：B、C同时断供，还能赚多少？", set()),
            ("如果华东仓复点：B已售罄，怎么办？", set()),
            ("华东仓复点：B库存0件", set()),  # exact recount, not a pending status
        ):
            self.assertEqual(partial_counts(text, "华东", details=35)[1], names, text)
        v = self.single("message", text="华东仓复点：B库存0件")
        self.assertEqual(v["stock_limits"]["B"]["count"], 0)

    def test_outage_question_does_not_override_a_confirmed_status(self):
        original = self.joint("conditions", dict(quantity=400, held_sku="B", hold=32))
        self.single("coupon", coupon=35)
        for text in ("华东仓复点：B已断供。以上仅为假设。",
                     "以下消息尚未核实：\n华东仓复点：B已断供。",
                     "华南仓：\n复点：A可售100件。\n库存：B已售罄"):
            self.assertEqual(self.single("message", text=text)["output"]["sku"], "B")
            self.assertEqual(self.joint("message", text)["selected"], original["selected"])
        joint = self.joint("message", "华东仓复点：B、C同时断供，还能赚多少？")
        self.assertEqual(set(joint["stock_disputes"]), {"B", "C"})
        self.assertIsNone(joint["selected"])
        for option in joint["options"].values():
            self.assertFalse({"B", "C"}.intersection(option["units"]))
        self.assertEqual(self.w.view(self.key)["output"]["reason"], "stock_conflict")
        self.assertFalse(Workspace(Catalog(), Model(), self.root).archive_errors)

    def test_single_report_reaches_joint_and_survives_region_change(self):
        self.joint("conditions", dict(quantity=400, held_sku="B", hold=32))
        self.single("coupon", coupon=35)
        v = self.single("message", text="华南仓复点：B可售120件。华东仓复点：B已售罄")
        self.assertTrue(v["output"]["stock_conflict"]["pending"])
        j = self.joint()
        self.assertIsNone(j["selected"])
        self.assertIn("B", j["stock_disputes"])
        with self.assertRaises(ValueError):
            self.joint("finish")
        south = self.joint("conditions", dict(region="华南", quantity=200))
        self.assertIn("B", south["selected"]["units"])
        east = self.joint("conditions", dict(region="华东", quantity=400))
        for option in east["options"].values():
            self.assertNotIn("B", option["units"])
        v = self.single("message", text="华东仓B复点确认可售205件")
        self.assertEqual(v["output"]["sku"], "B")
        self.assertEqual(self.joint()["stock_limits"]["B"]["free"], 173)
        self.joint("choose", "profit")
        self.joint("finish")
        self.assertEqual(self.single("finish")["output"]["status"], "ready")
        self.assertFalse(Workspace(Catalog(), Model(), self.root).archive_errors)

    def test_joint_report_invalidates_single_reduced_offer(self):
        self.joint("conditions", dict(quantity=400, held_sku="B", hold=32))
        old = self.single("conditions", region="华东", coupon=35, quantity=240, min_margin=15)
        self.assertEqual(old["output"]["alternative"]["quantity"], 210)
        self.joint("message", "华东仓复点：B已售罄")
        self.assertIsNone(self.w.view(self.key)["output"]["alternative"])
        with self.assertRaises(ValueError):
            self.single("approve_limit", plan_id=old["artifact_id"], sku="B", quantity=210)
        self.single("conditions", region="华东", coupon=35, quantity=200, min_margin=15)
        self.joint("choose", "profit")
        self.assertNotIn("B", self.joint("finish")["selected"]["units"])
        self.assertEqual(self.single("finish")["output"]["reason"], "stock_conflict")
        self.assertFalse(Workspace(Catalog(), Model(), self.root).archive_errors)

    def test_action_request_preserves_confirmed_outage_only(self):
        for question in ("华东仓复点：B已售罄，怎么应对？", "华东仓B断供，应该如何处理？",
                         "华东仓B断货，下一步怎么做？", "华东仓B缺货，该怎样补救？"):
            self.assertEqual(partial_counts(question, "华东", details=36)[1], {"B"})
            self.assertFalse(partial_counts(question, "华南", details=36)[1])
        for text in ("以下是模拟情况：华东仓复点：C已售罄，B已断供。",
                     "假设华东仓B断供，下一步怎么做？",
                     "华东仓B已断供，如何确认？", "华东仓B已断供，这条消息可靠吗？",
                     "华东仓B已断供，刚才说错了。"):
            self.assertFalse(partial_counts(text, "华东", details=36)[1], text)

    def test_examples_do_not_change_adjacent_reports(self):
        example = "以下是模拟情况：华东仓复点：B可售45件，C已售罄。"
        for region, expected in (("华东", {"A"}), ("华南", set())):
            fact = region + "仓A已断供。"
            for text in (example + fact, fact + example):
                self.assertEqual(partial_counts(text, "华东", details=36)[1], expected, text)

    def test_outage_then_recount_before_confirmation(self):
        self.joint("conditions", dict(quantity=400, held_sku="B", hold=32))
        self.single("coupon", coupon=35)
        self.single("message", text="以下是模拟情况：华东仓复点：C已售罄，B已断供。")
        self.single("message", text="以下是假设：B可售45件，C已售罄。")
        self.joint("message", "以下是模拟情况：B已断供，C已售罄。")
        self.assertEqual(self.joint()["selected"]["units"]["B"], 100)
        view = self.single("message", text="华东仓复点：B已售罄，怎么应对？")
        self.assertEqual(view["output"]["reason"], "stock_conflict")
        self.assertIsNone(self.joint()["selected"])
        with self.assertRaises(ValueError):
            self.joint("finish")
        view = self.single("message", text="华东仓B复点确认可售205件。")
        self.assertEqual(view["output"]["sku"], "B")
        self.joint()
        self.joint("choose", "profit")
        self.assertEqual(self.joint("finish")["selected"]["units"]["B"], 100)
        self.assertEqual(self.single("finish")["output"]["status"], "ready")
        self.assertFalse(Workspace(Catalog(), Model(), self.root).archive_errors)

    def test_action_request_version_transition(self):
        text = "华东仓B断供，应该如何处理？"
        with patch("promotion.joint.CLAIM_POLICY", 65):
            self.joint("conditions", dict(quantity=400, held_sku="B", hold=32))
            prior = self.joint("message", text)
        self.assertEqual(prior["selected"]["units"]["B"], 100)
        self.assertEqual(self.joint(), prior)
        self.assertIn("B", self.joint("message", text)["stock_disputes"])
        self.assertFalse(Workspace(Catalog(), Model(), self.root).archive_errors)

    def test_saved_turn_keeps_its_original_rule(self):
        text = "华东仓复点：B已售罄"
        with patch("promotion.joint.CLAIM_POLICY", 64):
            self.joint("conditions", dict(quantity=400, held_sku="B", hold=32))
            prior = self.joint("message", text)
        self.assertEqual(prior["selected"]["units"]["B"], 100)
        self.assertEqual(self.joint(), prior)
        self.assertIn("B", self.joint("message", text)["stock_disputes"])
        self.assertFalse(Workspace(Catalog(), Model(), self.root).archive_errors)
