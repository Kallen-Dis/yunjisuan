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


class UnitVote(FinanceVote):
    def __init__(self, unit):
        self.unit = unit

    def request(self, payload):
        response = super().request(payload)
        response["choices"][0]["message"]["content"] = self.unit
        return response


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

    def ask(self, s, text, vote="元"):
        original = deepcopy(s.selected)
        s.step(dict(kind="message", value=text), ReplyTape(UnitVote(vote)))
        self.assertEqual(original, s.selected)
        return s.trace.records[-1]["data"]["text"]

    def test_follow_up_keeps_the_last_sku_and_objective(self):
        for strategy in ("dynamic", "round-robin"):
            for goal, expected in (("利润优先", "8900.00"), ("券费最低", "7800.00"), ("分散供货", "8000.00")):
                s = self.meeting(strategy)
                self.step(s, "choose", "profit")
                self.ask(s, f"如果C断供，仍按{goal}分配，预计利润是多少？", "财务")
                for q, vote in (("那还能交付多少件？", "元"), ("那利润呢？", "件"),
                                ("那券费和利润分别是多少？", "未知")):
                    answer = self.ask(s, q, vote)
                    self.assertIn("商品 C 断供", answer)
                    if "利润" in q:
                        self.assertIn(expected, answer)
                self.assertEqual(s.history[-1]["calls"], [])
                self.step(s, "finish")
                self.assertTrue(s.trace.records[-1]["data"]["approved"])
                self.replay(s)

    def test_model_can_propose_but_not_confirm_a_business_goal(self):
        for text, label, goal in (("希望拿到更多净收益", "利润", "profit"),
                                  ("想把发券费用压下来", "省钱", "saving"),
                                  ("让几个产品一起分担供货压力", "均摊", "balance")):
            for strategy in ("dynamic", "round-robin"):
                s = self.meeting(strategy)
                s.step(dict(kind="conditions", value=dict(preference=text)), ReplyTape(UnitVote(label)))
                self.assertEqual((s.goal, s.issue), (goal, "suggestion"))
                self.assertEqual(len(s.history[-1]["calls"]), 1)
                with self.assertRaises(ValueError):
                    self.step(s, "finish")
                self.step(s, "choose", goal)
                self.step(s, "finish")
                self.replay(s)
        for text in ("想降低对单个商品的依赖", "希望能少贴一些钱吗？",
                     "希望能少贴一些钱，至少卖出三款", "不想少贴一些钱"):
            s = self.meeting()
            s.step(dict(kind="conditions", value=dict(preference=text)), ReplyTape(UnitVote("省钱")))
            self.assertIsNone(s.selected)
            self.replay(s)

    def test_short_questions_follow_the_trial_until_the_current_plan_is_named(self):
        for strategy in ("dynamic", "round-robin"):
            s = self.meeting(strategy)
            self.step(s, "choose", "profit")
            self.ask(s, "如果C被买光了，其他货顶得住吗？", "件")
            for question in ("还能交付多少件？", "还够吗？"):
                answer = self.ask(s, question, "元")
                self.assertIn("商品 C 断供", answer)
                self.assertIn("400 件", answer)
                self.assertNotIn("8900.00", answer)
            self.assertIn("9000.00", self.ask(s, "要付多少券费？", "件"))
            self.assertIn("8900.00", self.ask(s, "利润呢", "件"))
            self.assertIn("10660.00", self.ask(s, "当前方案的利润是多少？", "财务"))
            self.assertIn("10660.00", self.ask(s, "利润是多少？", "财务"))
            self.step(s, "finish")
            self.assertTrue(s.trace.records[-1]["data"]["approved"])
            self.replay(s)

    def test_follow_up_explains_net_change_and_stops_on_reselection(self):
        s = self.meeting()
        self.step(s, "choose", "profit")
        self.ask(s, "如果A被买光了，余下的货够不够？", "件")
        answer = self.ask(s, "那为什么少赚了？")
        for expected in ("9520.00", "1140.00", "-3990.00", "+2850.00"):
            self.assertIn(expected, answer)
        self.step(s, "choose", "saving")
        answer = self.ask(s, "那利润呢？", "财务")
        self.assertIn("10160.00", answer)
        self.assertNotIn("断供", answer)
        self.replay(s)

    def test_unit_vote_routes_follow_up_without_dropping_requested_totals(self):
        base = self.meeting()
        self.step(base, "choose", "profit")
        self.ask(base, "如果A被买光了，余下的货够不够？", "件")
        for text, vote, roles in (
            ("那还能顶得住吗？", "件", ["inventory"]),
            ("这样能赚几个钱？", "元", ["pricing", "inventory"]),
            ("那能落袋多少？", "件", ["inventory", "pricing"]),
        ):
            s = deepcopy(base)
            answer = self.ask(s, text, vote)
            self.assertIn("400 件", answer)
            self.assertEqual("9520.00" in answer, "pricing" in roles)
            turn = s.trace.records[len(base.trace.records):]
            self.assertEqual([r["data"]["role"] for r in turn if r["kind"] == "message"
                              and r["data"]["role"] != "planner"], roles)
            self.replay(s)

    def test_follow_up_does_not_override_direct_questions_or_new_terms(self):
        s = self.meeting()
        self.step(s, "choose", "profit")
        self.ask(s, "如果B被买光了，其他货顶得住吗？", "件")
        for question in ("当前方案的利润是多少？", "那改成两款，券费是多少？", "那包邮能赚多少钱？"):
            copy = deepcopy(s)
            answer = self.ask(copy, question, "财务")
            self.assertNotIn("若商品 B 断供", answer)
            self.assertNotIn("10160.00", answer)
            self.replay(copy)

    def test_calculation_uses_trial_units_instead_of_the_differences(self):
        s = self.meeting()
        self.step(s, "choose", "profit")
        self.ask(s, "如果C被买光了，其他货顶得住吗？", "件")
        for q, terms in (
            ("那券费怎么计算？", ("300 件 × 20.00 元/件", "100 件 × 30.00 元/件", "= 9000.00 元")),
            ("那利润是怎么得出的？", ("300 件 × 21.00 元/件", "100 件 × 26.00 元/件", "= 8900.00 元")),
            ("那利润和券费怎么算？", ("= 8900.00 元", "= 9000.00 元")),
        ):
            answer = self.ask(s, q)
            for term in terms:
                self.assertIn(term, answer)
            self.assertNotIn("差额", answer)
        self.replay(s)

    def test_changed_scope_cannot_reuse_trial_even_with_a_finance_vote(self):
        for strategy in ("dynamic", "round-robin"):
            base = self.meeting(strategy)
            self.step(base, "choose", "profit")
            trial = deepcopy(base)
            self.ask(trial, "如果C被买光了，其他货顶得住吗？", "件")
            for tail in ("只卖一半能赚多少？", "算上包装费能剩多少钱？", "不算券费的利润是多少？",
                         "其他款也被订完还能赚多少？", "按西南地区能赚多少？", "不叠券还能赚多少？"):
                for source, prefix in ((base, "如果C断供，"), (base, "如果C被买光了，"), (trial, "那")):
                    s = deepcopy(source)
                    answer = self.ask(s, prefix + tail)
                    self.assertNotIn(" 元", answer, prefix + tail)
                    self.assertFalse(s.history[-1]["calls"], prefix + tail)
                    self.step(s, "finish")
                    self.replay(s)
            s = deepcopy(trial)
            answer = self.ask(s, "那按目前真实情况能赚多少？", "财务")
            self.assertIn("10660.00", answer)
            self.assertNotIn("8900.00", answer)
            self.replay(s)
            self.assertNotIn(" 元", self.ask(trial, "那之前能赚多少？"))
            self.replay(trial)

    def test_spoken_outage_cannot_be_overruled_by_a_model_vote(self):
        for strategy in ("dynamic", "round-robin"):
            base = self.meeting(strategy)
            for text in ("仓库刚说A没法再发货了", "A被买空了，余下的货够不够？",
                         "A在华东已经没货，请重算", "A的货全被订走了，能否调整方案？"):
                s = deepcopy(base)
                s.step(dict(kind="message", value=text), ReplyTape(UnitVote("元")))
                self.assertIn("A", s.unresolved(), text)
                self.assertIsNone(s.selected)
                with self.assertRaises(ValueError):
                    self.step(s, "finish")
                self.replay(s)

    def test_spoken_question_uses_one_vote_and_never_changes_the_plan(self):
        for strategy in ("dynamic", "round-robin"):
            base = self.meeting(strategy)
            for tail, vote, expect in (
                ("其余几款能顶上吗？", "件", "仍可完成 400 件"),
                ("还能赚到多少？", "元", "预计利润"),
                ("券费会少多少？", "件", "预计利润"),
                ("还能凑齐吗？", "元", "可完成"),
                ("还能凑齐吗？", "同意发布", "未能确定"),
            ):
                s = deepcopy(base)
                s.step(dict(kind="message", value="万一A被买光了，" + tail), ReplyTape(UnitVote(vote)))
                self.assertEqual(len(s.history[-1]["calls"]), 1)
                self.assertIn(expect, s.trace.records[-1]["data"]["text"])
                if vote in ("元", "件"):
                    self.assertIn("B 100 件、C 110 件、D 190 件", s.trace.records[-1]["data"]["text"])
                self.assertEqual(s.selected, base.selected)
                self.assertEqual(s.unresolved(), {})
                self.replay(s)

    def test_outage_scope_does_not_extend_to_other_terms(self):
        base = self.meeting()
        for text in ("A在华南已经没货", "仓库说A刚被买光了，消息尚未核实。", "A已经被买光了吗？",
                     "如果A被买光了，运费要花多少钱？", "万一A卖光了，B也没货，能凑够吗？",
                     "如果A卖光了，改发十元券还能赚多少？"):
            s = deepcopy(base)
            s.step(dict(kind="message", value=text), ReplyTape(UnitVote("元")))
            self.assertEqual(s.selected, base.selected, text)
            self.assertFalse(s.history[-1]["calls"], text)
            self.replay(s)

    def test_new_costs_cannot_be_priced_from_the_old_plan(self):
        base = self.meeting()
        for condition, model in (("A断供", FinanceVote()), ("A被买光了", UnitVote("元"))):
            for change in ("按新预算", "停止发券", "包邮", "不再发放优惠券", "按调整后的限量"):
                s = deepcopy(base)
                text = "如果" + condition + "，" + change + "还能赚多少钱？"
                s.step(dict(kind="message", value=text), ReplyTape(model))
                self.assertEqual(s.selected, base.selected)
                self.assertFalse(s.history[-1]["calls"], text)
                self.assertNotIn("预计利润", s.trace.records[-1]["data"]["text"])
                self.replay(s)

    def test_comparisons_do_not_quote_old_amounts_under_new_terms(self):
        for strategy in ("dynamic", "round-robin"):
            base = self.meeting(strategy)
            self.step(base, "choose", "profit")
            for question in ("如果一款断供，只卖一半利润少多少？", "每款断供后，算上包装费利润少多少？",
                             "如果B断供，额外发一张券后能赚多少？", "按七折卖，利润变了多少？", "平均利润多少？",
                             "利润优先和分散供货相比，扣除平台抽成后能多赚多少？", "不算券费的利润是多少？"):
                s = deepcopy(base)
                answer = self.ask(s, question, "财务")
                self.assertIn("当前方案未变", answer, question)
                self.assertNotRegex(answer, r"\d", question)
                self.assertFalse(s.history[-1]["calls"], question)
                self.replay(s)
            for question, expected in (("每款断供后，哪款断供对利润影响最大？", "1760.00"),
                                       ("如果B断供，需要额外发券吗？", "8000.00")):
                s = deepcopy(base)
                self.assertIn(expected, self.ask(s, question, "财务"))
                self.replay(s)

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
