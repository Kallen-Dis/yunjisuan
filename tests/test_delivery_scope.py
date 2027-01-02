"""An expected delivery does not replace a confirmed shortage."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from promotion.audit import audit
from promotion.claims import parse_message
from promotion.count_language import partial_counts
from promotion.data import Catalog
from promotion.joint import process
from promotion.model import Model
from promotion.web import Workspace


class DeliveryScope(unittest.TestCase):
    def test_shortage_then_recount_from_each_chat(self):
        for source in ("single", "joint"):
            for strategy in ("dynamic", "round-robin"):
                with self.subTest(source=source, strategy=strategy), TemporaryDirectory() as root:
                    self.check_chat(Path(root), strategy, source)

    def check_chat(self, root, strategy, source):
        w = Workspace(Catalog(), Model(), root)
        key = w.create_chat(dict(strategy=strategy, max_turns=90))["id"]
        w.apply(key, dict(action="coupon", coupon=35))

        def act(kind, value=None):
            previous = process(w, dict(session=key)) or {}
            event = dict(kind=kind)
            if value is not None:
                event["value"] = value
            return process(w, dict(session=key, anchor=w.view(key)["records"][-1]["id"],
                                   revision=previous.get("revision", 0), strategy=strategy,
                                   budget=96, event=event))

        def report(text):
            if source == "joint":
                return act("message", text)
            w.apply(key, dict(action="message", text=text))
            return process(w, dict(session=key))

        start = act("conditions", dict(quantity=400, held_sku="B", hold=32, coupon=2000))
        self.assertEqual(start["selected"]["units"]["B"], 100)
        for text, count in (("B已断供，预计后天恢复。", None),
                            ("B只剩二十件，计划下周补货三百件，能否继续提交？", 20),
                            ("华东仓B已售罄，预计明天到货40件，C只剩50件。", 0)):
            view = report(text)
            self.assertEqual(w.view(key)["output"]["status"], "blocked")
            self.assertIsNone(view["selected"])
            if count is None:
                self.assertIn("B", view["stock_disputes"])
            else:
                self.assertEqual(view["stock_limits"]["B"]["count"], count)
            self.assertTrue(view["options"])
            for offer in view["options"].values():
                self.assertNotIn("B", offer["units"])
            with self.assertRaises(ValueError):
                act("finish")
            view = report("华东仓B复点确认可售205件。")
            self.assertEqual(view["stock_limits"]["B"]["free"], 173)
            self.assertEqual(w.view(key)["output"]["status"], "ready")
            act("choose", "profit")
        final = act("finish")
        self.assertEqual(final["stock_limits"]["C"]["count"], 50)
        archived = w.apply(key, dict(action="finish", last=w.view(key)["records"][-1]["id"],
                                     seen_joint_stock=w.view(key).get("joint_count", {})))
        audit(archived["records"], w.catalog)
        other = Workspace(Catalog(), Model(), root)
        self.assertFalse(other.archive_errors)
        self.assertEqual(process(other, dict(session=key)), final)

    def test_future_uncertain_and_historical_reports(self):
        cat = Catalog()
        for text in ("如果B已断货，预计后天恢复。", "华南仓B已断供，预计明天恢复。",
                     "B已售罄，预计明天到货40件，消息还没有确认。", "B已售罄，预计明天到货40件，以上仅为假设。",
                     "B复点后实际可售205件，预计明天到货", "B复点后只剩205件，预计明天到货",
                     "B复点205件，明天补货后才能卖。"):
            reports = []
            parse_message(text, cat, "华东", reports=reports)
            self.assertFalse(reports, text)
            self.assertFalse(partial_counts(text, "华东", details=34)[1], text)
        reports = []
        parse_message("B已售罄，预计明天到货40件。", cat, "华东", reports=reports, policy=63)
        self.assertFalse(reports)
        self.assertFalse(partial_counts("B已断供，预计后天恢复。", "华东", details=33)[1])
