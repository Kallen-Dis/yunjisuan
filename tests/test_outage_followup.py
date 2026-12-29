"""A question about the financial effect does not withdraw a reported outage."""

import unittest
from copy import deepcopy
from dataclasses import replace

from promotion.claims import CLAIM_POLICY
from promotion.count_language import partial_counts
from promotion.data import Catalog
from promotion.engine import Session
from promotion.joint import Meeting, ReplyTape
from promotion.linked_check import parent
from promotion.model import Model


class FinanceVote:
    mode = "local-llm"
    name = "test-review"

    def request(self, payload):
        return dict(choices=[dict(message=dict(content="财务"))],
                    usage=dict(prompt_tokens=123, completion_tokens=2))


class OutageFollowupTests(unittest.TestCase):
    def setUp(self):
        self.cat = Catalog()

    @staticmethod
    def step(s, kind, value=None):
        event = dict(kind=kind)
        if value is not None:
            event["value"] = value
        s.step(event, ReplyTape(Model()))

    def meeting(self, strategy="dynamic", policy=CLAIM_POLICY):
        settings = dict(parent(strategy), review_policy=policy, dispute_version=3,
                        confirmed_only=5, allocation_check=1, coordination_version=1,
                        comparison_version=1)
        s = Meeting(self.cat, settings)
        self.step(s, "conditions", dict(quantity=400, slots=3, preference="利润优先",
                  extra=1000, coupon=2000, budget=900000, held_sku="B", hold=32, floor=1500))
        self.step(s, "choose", "saving")
        self.assertEqual(s.selected["units"], {"A": 290, "C": 110})
        return s

    def replay(self, s):
        again = Meeting(self.cat, s.parent)
        for turn in s.history:
            again.step(turn["event"], ReplyTape(None, turn))
        self.assertEqual(again.dump(), s.dump())

    def test_current_warehouse_report_blocks_old_choice_before_model_routing(self):
        for strategy in ("dynamic", "round-robin"):
            original = self.meeting(strategy)
            for text in ("华东仓确认C断货，利润会降多少？", "仓库确认C断供，利润能有多少？",
                         "C已经断供，利润能有多少？", "华东仓确认C断货。", "C已经断供，全场利润会降多少？",
                         "C断供了，能补齐吗？", "华东仓库确认：商品Ｃ断供, 券费会增加多少?",
                         "C暂时缺货，活动会受到什么影响？", "C已断供，利润还能有多少，请帮我算算？",
                         "C库存已经没有了，剩余库存够吗？", "商品C断货了，发券要花多少？",
                         "C已断供，按券费最低分配还可以赚多少？", "C断供了，整场活动的用券成本是多少？"):
                with self.subTest(text=text, strategy=strategy):
                    s = deepcopy(original)
                    s.step(dict(kind="message", value=text), ReplyTape(FinanceVote()))
                    self.assertEqual(s.history[-1]["calls"], [])
                    self.assertEqual(set(s.unresolved()), {"C"})
                    self.assertIsNone(s.selected)
                    self.assertTrue(all("C" not in opt["units"] for opt in s.options.values()))
                    with self.assertRaises(ValueError):
                        self.step(s, "finish")
                    self.step(s, "choose", "saving")
                    self.step(s, "finish")
                    self.assertEqual(s.selected["units"], {"A": 300, "D": 100})
                    self.replay(s)

    def test_confirmation_questions_forecasts_and_other_warehouses_do_not_suspend(self):
        original = self.meeting()
        for text in ("请确认C断货吗", "C断供了，能确定吗？", "C断供了，真的吗？", "C断货，能不能核实？",
                     "若C断货，全场利润会降多少？", "假设C已经断供，利润能有多少？",
                     "有人说，C已经断供，利润能有多少？", "C已断供，但我不确定，利润能有多少？",
                     "C已经断供，仓库尚未证实，利润多少？", "C断货，撤回，利润能有多少？",
                     "华南仓确认C断货，利润会降多少？", "C并未断货，利润能有多少？",
                     "C断供，影响利润的消息属实吗？", "C断供，发券前能核实一下吗？"):
            with self.subTest(text=text):
                s = deepcopy(original)
                self.step(s, "message", text)
                self.assertFalse(s.unresolved())
                self.assertEqual(s.selected, original.selected)
                self.step(s, "finish")

    def test_conditional_question_still_routes_and_keeps_allocation(self):
        s = self.meeting()
        before = deepcopy(s.selected)
        s.step(dict(kind="message", value="如果C断供，利润会降多少？"), ReplyTape(FinanceVote()))
        self.assertEqual(len(s.history[-1]["calls"]), 1)
        self.assertIn("1260.00", s.trace.records[-1]["data"]["text"])
        self.assertEqual(s.selected, before)
        self.step(s, "finish")
        self.replay(s)

    def test_single_chat_records_the_new_policy_without_losing_recounts(self):
        for recount in (False, True):
            s = Session(self.cat, self.cat.defaults, Model(), max_turns=12)
            s.start()
            s.apply_event(dict(type="message", message="华东仓确认A断货，利润会降多少？"))
            self.assertTrue(s.candidate()["stock_conflict"]["pending"])
            self.assertEqual(s.trace.index[s.last_event]["data"]["partial_control"], 36)
            if recount:
                s.apply_event(dict(type="message", message="华东仓商品A复点后可售205件"))
            self.assertEqual(s.finish()["status"], "ready" if recount else "blocked")

    def test_prior_outage_policy_is_replayable(self):
        text = "C已经断供，利润能有多少？"
        self.assertFalse(partial_counts(text, "华东", details=32)[1])
        s = self.meeting(policy=62)
        old = dict(mode="offline", name="", calls=[], stock_control=2, backup_control=16)
        s.step(dict(kind="message", value=text), ReplyTape(None, old))
        self.assertEqual(s.selected["units"]["C"], 110)
        self.replay(s)
        self.step(s, "message", text)
        self.assertIsNone(s.selected)
        self.replay(s)

    def test_confirmed_count_uses_the_warehouse_before_the_comma(self):
        forms = ("华东仓复点后，商品B确认可售205件", "华东仓的B复点后确认可售205件",
                 "华东仓复点后，确认商品B可售205件", "华东仓库清点后: 商品 B 经确认可售库存为 205 件")
        controls = ("华南仓复点后，商品B确认可售205件", "华东仓复点后，商品B尚未确认可售205件",
                    "华东仓复点后，商品B确认可售205件吗？", "如果华东仓复点后，商品B确认可售205件",
                    "华东仓复点后，商品B确认可售205件，消息已撤回", "华东仓复点后，商品B确认可售215件")
        for strategy in ("dynamic", "round-robin"):
            base = Session(self.cat, replace(self.cat.defaults, coupon=3500), Model(), strategy, 40)
            base.start()
            base.apply_event(dict(type="message", message="华东仓的B只剩100件"))
            self.assertEqual(base.candidate()["status"], "blocked")
            for text in forms + controls:
                with self.subTest(text=text, strategy=strategy):
                    s = deepcopy(base)
                    s.apply_event(dict(type="message", message=text))
                    result = s.finish()
                    self.assertEqual(result["status"], "ready" if text in forms else "blocked")
                    if text in forms:
                        self.assertEqual((result["sku"], result["quantity"]), ("B", 200))

    def test_recount_reopens_a_feasible_combination_without_changing_its_target(self):
        for strategy in ("dynamic", "round-robin"):
            m = Meeting(self.cat, self.meeting(strategy).parent)
            self.step(m, "conditions", dict(quantity=200, slots=1, preference="利润优先",
                                            extra=0, coupon=3500, floor=1500, budget=900000))
            self.step(m, "message", "华东仓的B只剩100件")
            self.assertFalse(any("B" in plan["units"] for plan in m.options.values()))
            self.step(m, "message", "华东仓复点后，商品B确认可售205件")
            self.step(m, "choose", "profit")
            self.assertEqual(m.selected["units"], {"B": 200})
            self.step(m, "finish")
            self.replay(m)


if __name__ == "__main__":
    unittest.main()
