import unittest
from copy import deepcopy

from promotion.claims import CLAIM_POLICY
from promotion.data import Catalog
from promotion.joint import Meeting, ReplyTape
from promotion.linked_check import parent
from promotion.model import Model


class SupplyScope(unittest.TestCase):
    def setUp(self):
        self.cat = Catalog()

    def scenarios(self):
        for strategy in ("dynamic", "round-robin"):
            settings = dict(parent(strategy), review_policy=CLAIM_POLICY, dispute_version=3,
                            confirmed_only=5, allocation_check=1, coordination_version=1)
            s = Meeting(self.cat, settings)
            terms = dict(quantity=400, slots=3, preference="利润最高", extra=1000, coupon=2000,
                         budget=900000, held_sku="B", hold=32, floor=1500)
            self.step(s, "conditions", terms)
            self.assertEqual(s.selected["units"]["B"], 100)
            yield s

    def step(self, s, kind, value=None):
        event = dict(kind=kind)
        if value is not None:
            event["value"] = value
        s.step(event, ReplyTape(Model()))

    def check_replay(self, s):
        copy = Meeting(self.cat, s.parent)
        for record in s.history:
            copy.step(record["event"], ReplyTape(None, record))
        self.assertEqual(s.dump(), copy.dump())

    def test_count_before_hypothetical(self):
        for start in self.scenarios():
            for msg in ("华东仓B复点后仅可售80件。如果明天补货，能赚多少钱？",
                        "华东仓B复点后可售80件；如果明天补货，最多可以卖205件吗？"):
                s = deepcopy(start)
                self.step(s, "message", msg)
                self.assertEqual(s.caps["B"]["free"], 48, msg)
                self.assertIsNone(s.selected)
                with self.assertRaises(ValueError):
                    self.step(s, "finish")
                self.step(s, "choose", "profit")
                self.assertLessEqual(s.selected["units"].get("B", 0), 48)
                self.step(s, "finish")
                self.check_replay(s)

    def test_depleted_requires_verification(self):
        for start in self.scenarios():
            for msg in ("B库存已耗尽", "华东仓B库存已全部售出", "B一件也不剩了", "复点发现商品 B 一件都没有了",
                        "华东仓B库存不足，无法参与本次活动"):
                s = deepcopy(start)
                self.step(s, "message", msg)
                self.assertIn("B", s.unresolved(), msg)
                self.assertTrue(all("B" not in x["units"] for x in s.options.values()))
                with self.assertRaises(ValueError):
                    self.step(s, "finish")
                self.step(s, "message", "华东仓B复点后确认可售205件")
                self.assertFalse(s.unresolved())
                self.assertEqual(s.caps["B"]["free"], 173)
                self.step(s, "choose", "profit")
                self.step(s, "finish")
                self.check_replay(s)

    def test_no_spurious_depletion(self):
        for start in self.scenarios():
            for msg in ("假如B库存已耗尽，怎么调整？", "华南仓B库存已耗尽", "B库存已耗尽，之前说错了",
                        "B库存已全部售出吗？", "B的库存并未耗尽", "B库存已耗尽，消息未确认",
                        "B库存已经卖出12件", "B一件也不剩了，是否属实？"):
                s = deepcopy(start)
                self.step(s, "message", msg)
                self.assertEqual(s.selected, start.selected, msg)
                self.assertFalse(s.unresolved())
                self.step(s, "finish")
                self.check_replay(s)

    def test_single_item_audit_and_recovery(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from promotion.audit import audit
        from promotion.web import Workspace

        with TemporaryDirectory() as folder:
            w = Workspace(self.cat, Model(), Path(folder))
            for strategy in ("dynamic", "round-robin"):
                key = w.create_chat(dict(strategy=strategy, max_turns=90))["id"]
                w.apply(key, dict(action="coupon", coupon=35))
                for msg, status in (("B库存已耗尽", "blocked"), ("华东仓B复点后确认可售205件", "ready"),
                                    ("华东仓B复点后仅可售80件。如果明天补货，能赚多少钱？", "blocked"),
                                    ("华东仓B复点后确认可售205件", "ready")):
                    result = w.apply(key, dict(action="message", text=msg))
                    self.assertEqual(result["output"]["status"], status, msg)
                audit(w.apply(key, dict(action="finish"))["records"], self.cat)

    def test_followup_does_not_clear_supply_limits(self):
        for start in self.scenarios():
            for fact in ("华东仓B复点后仅可售80件", "华东仓B已售罄", "华东仓B库存已耗尽", "商品B已经卖完了", "B没货了"):
                for suffix in ("。如果明天补货，能赚多少钱", "，如果明天补货，能赚多少钱？",
                               "，明天能不能补齐？", "。如果不足，改用其他产品。",
                               "。补货预计周三到，现有库存够吗？", "。如果可以，帮我算一下。",
                               "，如果明天补货，B可售205件。", "，需要暂停吗？", "，那能不能提交？",
                               "，明天才能补货。", "，供应商预计周三补货。", "，改成哪个商品好？",
                               "，预计明天补货，能不能提交？", "，是不是得换方案？"):
                    s = deepcopy(start)
                    self.step(s, "message", fact + suffix)
                    self.assertIsNone(s.selected, fact + suffix)
                    if "80" in fact:
                        self.assertEqual(s.caps["B"]["free"], 48)
                    for option in s.options.values():
                        self.assertLessEqual(option["units"].get("B", 0), 48 if "80" in fact else 0)
                    self.check_replay(s)
                for suffix in ("，刚才说错了，如果能补货呢？", "，以上仅为假设", "，如果确认属实，能赚多少钱？"):
                    s = deepcopy(start)
                    self.step(s, "message", fact + suffix)
                    self.assertEqual(s.selected, start.selected, fact + suffix)
            for msg in ("华东仓B复点后仅可售80件，明天补货后才能卖。", "华东仓B库存已耗尽，能否确认？",
                        "如果华东仓B库存已耗尽，需要暂停吗？", "华东仓B复点后仅可售80件，消息未核实，能提交吗？"):
                s = deepcopy(start)
                self.step(s, "message", msg)
                self.assertEqual(s.selected, start.selected, msg)
                self.assertFalse(s.caps, msg)
                self.check_replay(s)
            s = deepcopy(start)
            self.step(s, "message", "华东仓B复点后仅可售80件，其中预留50件。如果明天补货，能赚多少钱？")
            self.assertIn("B", s.unresolved())
