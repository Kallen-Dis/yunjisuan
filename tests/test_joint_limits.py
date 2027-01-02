"""Cross-check live, submitted and reopened stock figures against a separate discussion."""
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from promotion.audit import audit
from promotion.data import Catalog
from promotion.joint import process
from promotion.model import Model
from promotion.web import Workspace


class JointLimits(unittest.TestCase):
    def start(self, coupon=35, quantity=200, strategy="dynamic"):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.w = self.reload()
        self.key = self.w.create_chat(dict(strategy=strategy, max_turns=90))["id"]
        view = self.w.apply(self.key, dict(action="conditions", quantity=quantity, coupon=coupon,
                                          min_margin=15, region="华东"))
        self.parent = dict(session=self.key, anchor=view["records"][-1]["id"],
                           strategy=strategy, budget=96)
        self.revision = 0
        self.act("conditions", dict(quantity=400, held_sku="B", hold=32, coupon=2000))

    def reload(self):
        return Workspace(Catalog(), Model(), self.root)

    def act(self, kind, value=None):
        event = dict(kind=kind)
        if value is not None:
            event["value"] = value
        result = process(self.w, dict(self.parent, revision=self.revision, event=event))
        self.revision = result["revision"]
        self.closed = result["closed"]
        return result

    def finish(self):
        view = self.w.view(self.key)
        data = dict(action="finish", last=view["records"][-1]["id"],
                    seen_joint_stock=view.get("joint_count", {}))
        if not self.closed:
            data["archive_joint_revision"] = self.revision
        final = self.w.apply(self.key, data)
        audit(final["records"], self.w.catalog)
        return final

    def ask(self, w, sku="B", text="现有库存有多少？"):
        last = w.view(self.key)["final_id"]
        return w.ask(self.key, dict(last=last, sku=sku, text=text))

    def test_higher_linked_recount_is_visible_but_requires_confirmation(self):
        for text in ("华东仓B复点40件", "B库存待确认", "华东仓B复点90件，B复点120件"):
            with self.subTest(text=text):
                self.start()
                self.w.apply(self.key, dict(action="message", text=text))
                self.assertNotIn("joint_recount", self.w.view(self.key))
                self.act("message", "华东仓B复点确认可售205件")
                self.act("choose", "profit")
                self.act("finish")
                view = self.w.view(self.key)
                self.assertEqual(view["output"]["reason"], "stock_conflict")
                self.assertEqual(view["joint_recount"]["count"], 205)
                archived = self.reload().view(self.key)
                self.assertFalse(archived["editable"])
                self.assertEqual(archived["output"]["reason"], "stock_conflict")
                self.assertNotIn("joint_recount", archived)
                self.w.apply(self.key, dict(action="message", text="华东仓商品 B 复点后可售 205 件。"))
                self.assertNotIn("joint_recount", self.w.view(self.key))
                self.assertEqual(self.finish()["output"]["status"], "ready")
                self.assertEqual(self.reload().view(self.key)["output"]["sku"], "B")

    def test_warehouse_balance_is_the_saleable_count(self):
        for strategy in ("dynamic", "round-robin"):
            for text in ("华东仓B库存210件，扣除已锁定的20件后，实际可售190件。",
                         "华东仓商品Ｂ库存２１０件扣除已锁定的２０件后实际可售１９０件。",
                         "华东仓B库存二百一十件，扣掉预留的二十件后B实际可售一百九十件。",
                         "刚盘点完，华东仓B只剩190件，够不够？",
                         "B库存210件，扣除已锁定的20件后实际可售190件，能卖200件吗？",
                         "刚盘点完，华东仓B只剩190件。"):
                with self.subTest(strategy=strategy, text=text):
                    self.start(strategy=strategy)
                    view = self.w.apply(self.key, dict(action="message", text=text))
                    self.assertEqual(view["output"]["status"], "blocked")
                    facts = [r["data"] for r in view["records"] if r["kind"] == "resolution"]
                    self.assertEqual([(r.get("sku"), r.get("claimed")) for r in facts], [("B", 190)])
                    self.assertEqual(self.finish()["output"]["status"], "blocked")
                    self.assertEqual(self.reload().view(self.key)["output"]["status"], "blocked")

    def test_incomplete_balance_and_confirmed_recount(self):
        for text in ("华东仓B库存210件，扣除已锁定的20件后，实际可售205件。",
                     "华东仓B库存210件，扣除已锁定的20件后，华南仓B实际可售190件。",
                     "华东仓B库存210件，扣除已锁定的20件后，A实际可售190件。",
                     "华东仓B库存210件，扣除已锁定的20件。"):
            with self.subTest(text=text):
                self.start()
                view = self.w.apply(self.key, dict(action="message", text=text))
                self.assertEqual(view["output"]["status"], "blocked")
                self.w.apply(self.key, dict(action="message", text="刚复点完，华东仓B还有205件。"))
                self.assertEqual(self.finish()["output"]["status"], "ready")

    def test_warehouse_query_does_not_change_current_count(self):
        self.start()
        for text in ("华东仓盘点，A可售50件；B可售不到200件吗？",
                     "刚盘点完，华南仓B只剩190件。", "如果刚盘点完，华东仓B只剩190件呢？"):
            view = self.w.apply(self.key, dict(action="message", text=text))
            self.assertEqual(view["output"]["status"], "ready")
        self.assertEqual(self.finish()["output"]["status"], "ready")

    def test_joint_balance_respects_extra_hold(self):
        for strategy in ("dynamic", "round-robin"):
            self.start(strategy=strategy)
            view = self.act("message", "华东仓B库存210件，扣除已锁定的100件后，实际可售110件。")
            expected = {"A": 212, "B": 78, "C": 110}
            self.assertEqual(view["options"]["profit"]["units"], expected)
            self.act("choose", "profit")
            result = self.act("finish")
            self.assertTrue(result["records"][-1]["data"]["approved"])
            self.assertEqual(result["selected"]["units"], expected)
            self.assertEqual(process(self.reload(), self.parent), result)

    def test_explicit_choice_cannot_override_payment_terms(self):
        self.start()
        for text in ("不能用两种优惠", "不可以用双券", "券费要留出一分钱", "券费不能全部用完"):
            result = self.act("conditions", {"preference": text + "，利润优先"})
            self.assertIsNone(result["selected"])
            with self.assertRaises(ValueError):
                self.act("choose", "profit")
            self.assertEqual(process(self.reload(), self.parent), result)
            self.assertIsNotNone(self.act("choose", "saving")["selected"])
        for text in ("如果不能用两种优惠呢？", "不要求券费留出一分钱", "尽量留点余量"):
            result = self.act("conditions", {"preference": text})
            from promotion.portfolio import assortment_warning, Request
            self.assertIsNone(assortment_warning(text, result["options"]["profit"],
                                                 budget=900000, terms=Request(**result["terms"])))

    def test_clear_preference_in_same_turn_as_external_recount(self):
        self.start()
        self.act("conditions", dict(preference="不能叠券", quantity=805, budget=1500000))
        self.w.apply(self.key, dict(action="message", text="华东仓A复点可售180件"))
        preview = process(self.w, self.parent)
        self.assertEqual(preview["records"][-1]["data"]["bounds"]["maximum"], 540)
        result = self.act("conditions", dict(preference="", quantity=400))
        self.assertEqual(process(self.reload(), self.parent), result)

    def test_recovery_after_recount_keeps_voucher_policy(self):
        self.start()
        data = dict(quantity=384, region="华南", held_sku="D", hold=7, coupon=2000,
                    extra=1000, slots=3, budget=908999, floor=1500, preference="不能叠券")
        for kind, value, expected in [
            ("conditions", data, 353), ("message", "华南仓A复点后确认可售102件", 335),
            ("message", "华南仓A复点后确认可售120件", 353),
        ]:
            result = self.act(kind, value)
            self.assertEqual(result["records"][-1]["data"]["bounds"]["maximum"], expected)
            self.assertFalse(result["paths"] or result["selected"])
            self.assertEqual(process(self.reload(), self.parent), result)
        result = self.act("conditions", {"preference": "预算必须有结余"})
        self.assertEqual(result["records"][-1]["data"]["bounds"]["minimum_budget"], 909001)
        self.assertEqual(result["paths"][0]["increase"], 2)
        self.assertEqual(process(self.reload(), self.parent), result)

    def test_stock_survives_submission_and_restart(self):
        for strategy in ("dynamic", "round-robin"):
            for sku, coupon in (("B", 35), ("A", 20)):
                self.start(coupon=coupon, strategy=strategy)
                self.act("message", f"华东仓{sku}复点后确认可售205件")
                self.act("choose", "profit")
                self.act("finish")
                view = self.w.view(self.key)
                self.assertEqual(view["combination_status"], "finish")
                self.assertIn("205 件", view["review"]["summary"])
                final = self.finish()
                link = final["stock_limits"][sku]["event"]
                self.assertIn(link, final["records"][-1]["refs"])
                for w in (self.w, self.reload()):
                    self.assertFalse(w.archive_errors)
                    answer = self.ask(w, sku)
                    self.assertIn("追加5件", answer["text"])
                    self.assertIn(link, answer["refs"])
                    self.assertIn("205 件", self.ask(w, sku, "选品理由")["text"])
                    self.assertEqual(w.view(self.key)["output"]["quantity"], 200)

    def test_alternative_rechecked_and_reapproved(self):
        self.start(quantity=211)
        self.act("message", "华东仓B复点可售205件")
        v = self.w.view(self.key)
        self.assertEqual(v["output"]["alternative"]["quantity"], 205)
        self.assertTrue(any(o["quantity"] == 205 and o["coupon"] == 3500
                            for o in v["review"]["options"]))
        action = dict(action="approve_limit", plan_id=v["artifact_id"], sku="B", quantity=205)
        self.act("message", "华东仓B复点可售203件")
        with self.assertRaises(ValueError):
            self.w.apply(self.key, action)
        self.assertEqual(v["records"], self.w.view(self.key)["records"])
        v = self.w.apply(self.key, dict(action, quantity=203))
        self.assertEqual(v["output"]["status"], "ready")
        self.assertEqual(self.finish()["output"]["quantity"], 203)
        self.assertIn("刚好够用", self.ask(self.reload())["text"])

    def test_reserve_is_local_and_unknown_is_not_zero(self):
        for message, expected in (("B库存已耗尽", "待核实"), ("华东仓B复点可售80件", "还差120件")):
            self.start(coupon=20)
            self.act("message", message)
            final = self.finish()
            self.assertEqual(final["output"]["sku"], "A")
            self.assertIn(expected, self.ask(self.reload())["text"])
            self.assertNotIn("追加10件", self.ask(self.w)["text"])
            self.assertNotIn("盘点上限为 48", self.ask(self.w)["text"])

    def test_below_limit_still_stops_and_other_warehouse_has_no_effect(self):
        self.start(quantity=206)
        self.act("message", "华东仓B复点可售205件")
        self.assertEqual(self.finish()["output"]["reason"], "stock_conflict")
        self.assertFalse(self.reload().archive_errors)
        self.start()
        self.act("message", "华南仓B复点可售80件")
        final = self.finish()
        self.assertFalse(any(r["kind"] == "joint_limits" for r in final["records"]))
        self.assertIn("追加10件", self.ask(self.reload())["text"])

    def test_paused_plan_preserves_other_counts_across_restart(self):
        for msg, count in (("华东仓B复点后确认可售80件", 80), ("华东仓B库存已耗尽", None)):
            self.start(coupon=20)
            self.act("message", "华东仓A复点后确认可售199件。" + msg + "。")
            for v in (self.w.view(self.key), self.finish(), self.reload().view(self.key)):
                self.assertEqual(v["output"]["reason"], "stock_conflict")
                self.assertIsNone(v["review"])
                self.assertEqual(v["stock_limits"]["A"]["count"], 199)
                other = v["stock_limits"]["B"]
                self.assertTrue(other["joint_ref"])
                self.assertEqual(bool(other.get("pending")), count is None)
                if count is not None:
                    self.assertEqual(other["count"], count)

    def test_changed_evidence_cannot_approve_or_support_followup(self):
        self.start()
        self.act("message", "华东仓B复点后确认可售205件")
        final = self.finish()
        records = deepcopy(final["records"])
        for count in (199, 211, True, None):
            records[-2]["data"]["limits"]["B"]["count"] = count
            with self.assertRaises(ValueError):
                audit(records, self.w.catalog)
        path = self.root / "joint" / (self.key + ".json")
        raw = json.loads(path.read_text("utf8"))
        raw["revision"] += 1
        path.write_text(json.dumps(raw), "utf8")
        restored = self.reload()
        self.assertTrue(restored.view(self.key)["combination_error"])
        with self.assertRaises(ValueError):
            self.ask(restored)
