"""Check the same business constraints before selection and after recalculation."""
import unittest
from copy import deepcopy
from itertools import permutations, product

from promotion.claims import CLAIM_POLICY
from promotion.data import Catalog
from promotion.joint import Meeting, ReplyTape
from promotion.linked_check import parent
from promotion.model import Model
from promotion.portfolio import (Request, assortment_warning, backup_limits,
                                 constrained_backup, constrained_recovery,
                                 preference_guard, offer, check_allocation, PREFERENCE_VERSION)


class AllocationTermsTests(unittest.TestCase):
    def setUp(self):
        self.cat = Catalog()

    def send(self, session, kind, value=None):
        event = dict(kind=kind)
        if value is not None:
            event["value"] = value
        session.step(event, ReplyTape(Model()))

    def meeting(self, note, strategy="dynamic", **changes):
        settings = dict(parent(strategy), review_policy=CLAIM_POLICY, dispute_version=3,
                        confirmed_only=5, allocation_check=1, coordination_version=1,
                        comparison_version=1, trace_version=1, budget=100)
        s = Meeting(self.cat, settings)
        terms = dict(quantity=400, slots=3, preference=note, extra=1000, coupon=2000,
                     budget=900000, held_sku="B", hold=32, floor=1500)
        self.send(s, "conditions", {**terms, **changes})
        return s

    def check_choices(self, s, valid):
        for goal in ("profit", "saving", "balance"):
            trial = deepcopy(s)
            if goal not in valid:
                before = trial.dump()
                with self.assertRaises(ValueError, msg=(s.req.preference, goal)):
                    self.send(trial, "choose", goal)
                self.assertEqual(before, trial.dump())
                continue
            self.send(trial, "choose", goal)
            self.send(trial, "finish")
            self.assertTrue(trial.trace.records[-1]["data"]["approved"])
            replay = Meeting(self.cat, trial.parent)
            for turn in trial.history:
                replay.step(turn["event"], ReplyTape(None, turn))
            self.assertEqual(replay.dump(), trial.dump())

    def test_binding_goal_scope(self):
        for strategy in ("dynamic", "round-robin"):
            for note in ("只选择券费最低就行", "券费最低是硬性要求",
                         "先考虑总利润最高，最后决定只选券费最低",
                         "一开始想分散供货，现在只接受券费最低",
                         "只选利润最高，最后决定只选券费最低"):
                with self.subTest(note=note, strategy=strategy):
                    m = self.meeting(note, strategy)
                    self.check_choices(m, {"saving"})
                    m.selected, m.goal, m.explicit = m.options["profit"], "profit", True
                    with self.assertRaises(ValueError):
                        self.send(m, "finish")
            self.check_choices(self.meeting("只能从分散供货和券费最低里选", strategy),
                               {"balance", "saving"})
            for note in ("不要求只选券费最低", "如果只选券费最低呢？", "只选券费最低，撤回"):
                self.check_choices(self.meeting(note, strategy), {"profit", "saving", "balance"})

    def test_count_source_binding(self):
        for strategy in ("dynamic", "round-robin"):
            for text in ("华东仓B可售55件，这是仓库刚复点的结果。", "经仓库核实，华东仓B可售55件。",
                         "刚盘点完华东仓B可售55件，华南仓B可售203件。",
                         "华东仓商品B刚复点，210件里只能卖55件。"):
                with self.subTest(text=text, strategy=strategy):
                    m = self.meeting("", strategy)
                    self.send(m, "message", text)
                    self.assertEqual(m.caps["B"]["free"], 23)
                    self.check_choices(m, {"profit", "balance", "saving"})
            for text in ("如果华东仓复点后B可售55件呢？", "华南仓B可售55件，这是刚盘点的结果。"):
                m = self.meeting("", strategy)
                self.send(m, "message", text)
                self.assertEqual(m.options["profit"]["units"]["B"], 100)

    def test_unallocated_warehouse_total(self):
        for strategy in ("dynamic", "round-robin"):
            m = self.meeting("利润最高", strategy)
            self.send(m, "message", "华东仓复点，B、C两款合计只有115件。")
            self.assertTrue({"B", "C"}.issubset(m.unresolved()))
            self.send(m, "choose", "profit")
            self.send(m, "finish")
            self.assertEqual(m.selected["units"], {"A": 300, "D": 100})

    def test_confirmation_recomputes_supply(self):
        m = self.meeting("只选利润最高")
        self.send(m, "choose", "profit")
        draft = deepcopy(m.selected)
        self.send(m, "message", "华东仓B可售69件，这是仓库复点的结果。商品C盘点后可售82件。")
        self.assertEqual([m.caps[k]["free"] for k in "BC"], [37, 82])
        # A stale preview cannot supply the values used for approval.
        m.caps, m.selected, m.goal = {}, draft, "profit"
        with self.assertRaisesRegex(ValueError, "最多可分配"):
            self.send(m, "finish")

    def test_local_ceiling_cannot_release_a_recount(self):
        for strategy in ("dynamic", "round-robin"):
            m = self.meeting("只选利润最高", strategy)
            for text, free in (("华东仓B可售55件。", 23), ("华东仓B可售210件。", 23),
                               ("华南仓B盘点后可售195件。", 23), ("华东仓B复点后可售205件。", 173)):
                self.send(m, "message", text)
                self.assertEqual(m.caps["B"]["free"], free)
            self.check_choices(m, {"profit"})

    def test_exclusive_targets_and_complements(self):
        goals = {"总利润最高": "profit", "分散供货": "balance", "券费最低": "saving"}
        for label, target in goals.items():
            for note in (f"必须选择{label}方案", f"我仅接受{label}", f"只要{label}",
                         f"除了{label}，其他方案一律不接受", f"{label}之外的方案都排除",
                         f"只选{label}，其余方案一律排除", f"{label}之外的选项请全部排除", f"{label}是唯一允许的方案"):
                with self.subTest(note=note):
                    m = self.meeting(note)
                    for goal in goals.values():
                        result = check_allocation(m.req, m.options, dict(goal=goal, route="agreement"),
                                                  version=PREFERENCE_VERSION)
                        self.assertEqual(result["goal"], goal if goal == target else None)
                    self.check_choices(m, {target})
        self.check_choices(self.meeting("只接受分散供货或券费最低，其他都不要"), {"balance", "saving"})
        self.check_choices(self.meeting("不选总利润最高，其他都可以"), {"balance", "saving"})
        self.check_choices(self.meeting("必须选择券费最低，同时禁止使用追加券"), {"saving"})

    def test_shared_recount_covers_each_sku(self):
        for strategy in ("dynamic", "round-robin"):
            for text in ("华东仓刚盘完，B和C各剩六十二件。", "华东仓商品C、B目前均只剩下62件。",
                         "华东仓B和C都还有62件。",
                         "华东仓复点，C与B的可售量均为62件。"):
                m = self.meeting("", strategy)
                self.send(m, "message", text)
                self.assertEqual([m.caps[k]["free"] for k in "BC"], [30, 62])
                self.send(m, "choose", "profit")
                self.send(m, "finish")
                self.assertEqual(m.selected["units"], {"A": 300, "C": 62, "D": 38})
            for text in ("华南仓B和C各剩六十二件。", "假设华东仓B和C均可售62件，会怎样？"):
                m = self.meeting("", strategy)
                self.send(m, "message", text)
                self.assertFalse(m.unresolved())
                self.assertEqual(m.options["profit"]["units"], {"A": 190, "B": 100, "C": 110})


    def test_exclusive_scope_after_revision_and_stock_changes(self):
        for strategy in ("dynamic", "round-robin"):
            m = self.meeting("仅接受利润最高，但我改成只接受分散供货", strategy)
            self.check_choices(m, {"balance"})
            self.send(m, "conditions", dict(preference="只选券费最低，其余方案一律排除"))
            self.send(m, "message", "华东仓B和C合计只剩97件。")
            self.assertEqual(set(m.unresolved()), {"B", "C"})
            self.check_choices(m, {"saving"})
            self.send(m, "message", "华东仓刚盘完，C与B各自可售八十三件。")
            self.assertFalse(m.unresolved())
            self.assertEqual([m.caps[k]["free"] for k in "BC"], [51, 83])
            self.check_choices(m, {"saving"})
            self.send(m, "conditions", dict(preference="我不要求利润最高"))
            self.check_choices(m, {"profit", "balance", "saving"})

    def test_warehouse_list_binding_and_partial_clarification(self):
        for strategy in ("dynamic", "round-robin"):
            for text in ("华东仓刚复点，商品B和C现在分别可售53件和74件。",
                         "刚才盘点，华东仓C、B的可售库存分别为七十四件、五十三件。"):
                m = self.meeting("", strategy)
                self.send(m, "message", text)
                self.assertEqual((m.caps["B"]["free"], m.caps["C"]["free"]), (21, 74))
                self.send(m, "choose", "profit")
                self.send(m, "finish")
                self.assertEqual(m.selected["units"], {"A": 300, "C": 74, "D": 26})
            m = self.meeting("利润最高", strategy)
            self.send(m, "message", "华东仓刚复点，商品B和C现在分别可售53件。")
            self.assertEqual(set(m.unresolved()), {"B", "C"})
            self.send(m, "message", "华东仓确认复点，商品B复点后可售65件。")
            self.assertEqual(set(m.unresolved()), {"C"})
            self.send(m, "message", "华东仓商品C复点后可售81件。")
            self.assertFalse(m.unresolved())
            self.send(m, "choose", "profit")
            self.send(m, "finish")
            self.assertLessEqual(m.selected["units"].get("B", 0), 33)
            self.assertLessEqual(m.selected["units"].get("C", 0), 81)

    def test_preserve_explicit_veto_on_agreement_and_manual_choice(self):
        labels = {"利润最高": "profit", "分散供货": "balance", "券费最低": "saving"}
        for name, goal in labels.items():
            for note in (f"希望不要选{name}的方案", f"{name}的那一项请直接剔除",
                         f"{name}这个选项请去掉", f"我不接受{name}的方案"):
                m = self.meeting(note)
                decision = check_allocation(m.req, m.options, dict(goal=goal, route="agreement"),
                                            version=PREFERENCE_VERSION)
                self.assertIsNone(decision["goal"], note)
                self.check_choices(m, set(labels.values()) - {goal})
            for note in (f"不要把{name}的选项去掉", f"{name}的方案不需要排除",
                         f"{name}的那一项不需要排除",
                         f"不选{name}，撤回这个要求"):
                self.check_choices(self.meeting(note), set(labels.values()))
        self.check_choices(self.meeting("既不选利润最高，也不选分散供货"), {"saving"})

    def test_voucher_restrictions_and_caps_share_the_same_feasible_set(self):
        for strategy, cap in product(("dynamic", "round-robin"), (79, 86, 98, 109)):
            note = f"禁止使用追加券，C最多{cap}件"
            m = self.meeting(note, strategy)
            for p in m.options.values():
                self.assertNotIn("B", p["units"])
                self.assertLessEqual(p["units"].get("C", 0), cap)
                self.assertEqual(p["spend"], 800000)
            best = m.options["profit"]
            self.assertEqual(best["units"], {"A": 300, "C": cap, "D": 100 - cap}
                             if cap < 100 else {"A": 400 - cap, "C": cap})
            self.assertEqual(best["profit"], sum(n * {"A": 2100, "C": 3700, "D": 1500}[sku]
                                                 for sku, n in best["units"].items()))
            self.check_choices(m, {"profit", "balance", "saving"})
        self.check_choices(self.meeting("不发追加券，B必须参加，C最多86件"), set())
        self.assertIn("B", self.meeting("不发追加券，C最多86件", extra=0).options["profit"]["units"])

    def test_warehouse_list_applies_to_every_item(self):
        for strategy in ("dynamic", "round-robin"):
            for sentence in ("华东仓刚复点，商品B可售四十七件，商品C可售六十九件。",
                             "华东仓刚复点，商品B可售47件。商品C可售69件。",
                             "华东仓刚盘点，B这款只有47件，C这款还剩69件。"):
                with self.subTest(sentence=sentence, strategy=strategy):
                    m = self.meeting("", strategy)
                    self.send(m, "message", sentence)
                    self.send(m, "choose", "profit")
                    self.send(m, "finish")
                    self.assertEqual(m.selected["units"], {"A": 300, "C": 69, "D": 31})
                    self.assertTrue(m.trace.records[-1]["data"]["approved"])

    def test_changed_after_count(self):
        for sentence, cap in [
            ("仓库说B还剩一百三十三件，盘点后又出了五件。", 96),
            ("华东仓刚盘点，商品B库存145件，已锁99件，实际可售46件。", 14),
            ("华东仓刚盘点，商品B库存145件，已锁99件，实际可售80件。", 0),
        ]:
            with self.subTest(sentence=sentence):
                m = self.meeting("")
                self.send(m, "message", sentence)
                self.send(m, "choose", "profit")
                self.assertLessEqual(m.selected["units"].get("B", 0), cap)

    def test_negative_preferences_at_confirmation(self):
        all_goals = {"profit", "balance", "saving"}
        for text, excluded in [
            ("绝对不能追加补贴", "profit"), ("不可以追加补贴", "profit"),
            ("严格禁止发额外的券", "profit"), ("券费一定要结余", "profit"),
            ("券费必须留一点", "profit"), ("除利润最高的以外都行", "profit"),
            ("不选利润最高的那个", "profit"), ("放弃券费最低的方案", "saving"),
            ("排除分散供货方案", "balance"),
        ]:
            with self.subTest(text=text):
                self.check_choices(self.meeting("优先利润，" + text), all_goals - {excluded})
        self.check_choices(self.meeting("绝对不能追加补贴", extra=0), all_goals)
        self.check_choices(self.meeting("券费必须留一点", budget=900001), all_goals)
        self.check_choices(self.meeting("券费一定要结余，撤回这个要求"), all_goals)
        self.check_choices(self.meeting("不选利润最高的那个，撤回这个要求"), all_goals)

    def test_matching_wrong_ranking_never_overrides_the_request(self):
        for note, allowed in [
            ("不要选利润最高的，也不要选分散供货的", {"saving"}),
            ("不选利润最高的且不要选券费最低的", {"balance"}),
            ("排除利润最高，排除分散供货，排除券费最低", set()),
            ("优先利润，不要追加补贴，预算也要留点余额", {"balance", "saving"}),
            ("利润优先，B必须参加，绝对禁止追加补贴", set()),
            ("利润优先，券费一定要结余", {"balance", "saving"}),
        ]:
            with self.subTest(note=note):
                m = self.meeting(note)
                self.check_choices(m, allowed)
                for goal in set(m.options) - allowed:
                    vote = dict(goal=goal, route="agreement")
                    checked = check_allocation(m.req, m.options, vote, version=PREFERENCE_VERSION)
                    self.assertIsNone(checked["goal"])
                    self.assertTrue(checked["constraint"])

    def test_parallel_counts_follow_the_order_of_the_products(self):
        for strategy in ("dynamic", "round-robin"):
            for text in ("华东仓盘点，B和C分别可售47件和69件。",
                         "华东仓复点，商品C、商品B可售量分别为六十九件、四十七件。",
                         "今天华东仓复点，B、C分别可售47件、69件。",
                         "目前，华东仓，B、C可售量分别为47、69件。",
                         "华东仓盘点，B与C分别可售４７件和６９件。"):
                with self.subTest(text=text, strategy=strategy):
                    session = self.meeting("", strategy)
                    self.send(session, "message", text)
                    self.assertEqual(session.options["profit"]["units"], {"A": 300, "C": 69, "D": 31})
                    self.check_choices(session, set(session.options))

    def test_incomplete_count_list_does_not_restore_previous_stock(self):
        for text in ("华东仓复点，B和C分别可售52件。", "华东仓盘点，B和C分别可售52件、65件、70件。"):
            s = self.meeting("")
            self.send(s, "message", text)
            self.assertTrue(s.options)
            for plan in s.options.values():
                self.assertTrue({"B", "C"}.isdisjoint(plan["units"]))
            self.send(s, "message", "华东仓复点，B和C分别可售132件、110件。")
            self.assertEqual(s.options["profit"]["units"], {"A": 190, "B": 100, "C": 110})

    def test_settled_sale_does_not_hide_subsequent_movement(self):
        for note, expected in [
            ("这个数已经扣掉刚卖的8件", 100),
            ("这个数还没扣掉刚卖的8件", 0),
            ("这个数已经扣掉刚卖的8件，随后又卖出6件", 0),
            ("盘点后又卖掉8件", 0),
        ]:
            s = self.meeting("")
            self.send(s, "message", "华东仓复点，B可售135件，" + note + "。")
            self.assertEqual(s.options["profit"]["units"].get("B", 0), expected)
            self.check_choices(s, set(s.options))

    def test_rank_scope_survives_agreement_and_manual_confirmation(self):
        for note, permitted in [
            ("唯独利润最高的方案不行", {"balance", "saving"}),
            ("除了利润最高的方案，其他都可以", {"balance", "saving"}),
            ("利润最高的不要，分散供货也不要", {"saving"}),
            ("我拒绝分散供货的方案", {"profit", "saving"}),
            ("利润最高和分散供货都不要", {"saving"}),
            ("我只接受券费最低的方案", {"saving"}),
            ("利润最高、分散供货都不要", {"saving"}),
            ("不选利润最高以及分散供货", {"saving"}),
            ("不要利润最高而要券费最低", {"saving", "balance"}),
            ("只考虑分散供货", {"balance"}),
            ("不选利润最高的，撤回这个要求", {"profit", "balance", "saving"}),
            ("不要排除利润最高的方案", {"profit", "balance", "saving"}),
            ("如果我不选分散供货的方案呢？", {"profit", "balance", "saving"}),
        ]:
            with self.subTest(note=note):
                m = self.meeting(note)
                for goal in set(m.options) - permitted:
                    vote = dict(goal=goal, route="agreement")
                    self.assertIsNone(check_allocation(m.req, m.options, vote, version=PREFERENCE_VERSION)["goal"])
                self.check_choices(m, permitted)

    def test_goal_scope_across_pair_orders(self):
        from promotion.portfolio import excluded_rankings

        goals = {"分散供货": "balance", "利润最高": "profit", "券费最低": "saving"}
        for a, b in permutations(goals, 2):
            both = {goals[a], goals[b]}
            for join in ("、", "和", "与", "或者", "或", "及", "以及", "跟"):
                for pattern, veto in [
                    ("我不接受{}的方案", both), ("{}都不选", both), ("请排除{}", both),
                    ("只接受{}的方案", set(goals.values()) - both),
                    ("不要排除{}的方案", set()), ("是否排除{}？", set()),
                    ("不选{}，撤回这个要求", set()),
                ]:
                    text = pattern.format(a + join + b)
                    self.assertEqual(excluded_rankings(text, PREFERENCE_VERSION), veto, text)

    def test_recount_order_and_warehouse_scope(self):
        from promotion.count_language import paired_report

        for items in permutations("ABCD", 3):
            expected = "；".join(f"华东仓商品{k}复点后可售{n}件"
                                for k, n in zip(items, (49, 68, 73)))
            for join, prefix in product(("、", "和", "与", "及"), (
                "今天华东仓盘点，", "今日，华东仓，复点：", "华东仓库盘点确认：",
                "现在华东仓，", "刚才华东仓刚刚复点，", "华东仓，",
            )):
                text = prefix + join.join(items) + "可售量分别为49、68、73件。"
                self.assertEqual(paired_report(text, "华东"), (expected, set()), text)
                self.assertEqual(paired_report(text, "华南"), (text, set()), text)

    def test_forced_agreement_cannot_override_required_items_and_vetoes(self):
        goals = {"分散供货": "balance", "利润最高": "profit", "券费最低": "saving"}
        for strategy, goal, join, term in product(
            ("dynamic", "round-robin"), goals.values(), ("、", "以及", "与"),
            ("商品B最多九十一件", "商品B必须参加", "C最多96件", "B必须参加，不能追加补贴"),
        ):
            note = join.join(k for k, v in goals.items() if v != goal) + "都不要，" + term
            with self.subTest(note=note, strategy=strategy):
                session = self.meeting(note, strategy)
                allowed = set() if "补贴" in term else {goal}
                for key in set(session.options) - allowed:
                    result = check_allocation(session.req, session.options,
                                              dict(goal=key, route="agreement"),
                                              version=PREFERENCE_VERSION)
                    self.assertIsNone(result["goal"])
                if allowed:
                    plan = session.options[goal]
                    self.assertEqual(sum(plan["units"].values()), 400)
                    self.assertLessEqual(plan["spend"], 900000)
                    if "参加" in term:
                        self.assertGreater(plan["units"].get("B", 0), 0)
                    if "九十" in term:
                        self.assertLessEqual(plan["units"].get("B", 0), 91)
                    if "96" in term:
                        self.assertLessEqual(plan["units"].get("C", 0), 96)
                self.check_choices(session, allowed)

    def test_recompute_only_when_all_permitted_options_fail(self):
        for strategy in ("dynamic", "round-robin"):
            for text, goal, expected in [
                ("分散供货、券费最低均不选，商品B最多八十九件", "profit", 89),
                ("分散供货和利润最高都不要，B必须参加", "saving", 1),
            ]:
                with self.subTest(text=text, strategy=strategy):
                    session = self.meeting(text, strategy)
                    self.assertTrue(session.revised)
                    self.assertIsNone(session.goal)
                    count = session.options[goal]["units"].get("B", 0)
                    self.assertEqual(count, expected)
                    self.check_choices(session, {goal})
            self.assertFalse(self.meeting("利润最高和分散供货都不要", strategy).revised)

    def test_exclusion_and_spelled_quantity_constraints_are_independent(self):
        m = self.meeting("利润最高的那个不选，商品C最多一百零七件")
        self.check_choices(m, {"balance", "saving"})
        for plan in m.options.values():
            self.assertLessEqual(plan["units"].get("C", 0), 107)

    def test_manual_choices_and_replay(self):
        for strategy in ("dynamic", "round-robin"):
            for note, valid in [
                ("不能只靠两款供货", {"profit", "balance"}),
                ("利润优先，券费预算至少剩500元", {"saving", "balance"}),
                ("不使用商品B", {"saving", "balance"}),
                ("不能只靠两款供货，预算至少剩五百元，不使用商品B", {"balance"}),
                ("三款平均分配", set()),
                ("优先少用券，商品D不能缺席", {"balance"}),
                ("利润优先，但不要用B的追加券", {"saving", "balance"}),
                ("只在不动用B的前提下争取最大利润", {"saving", "balance"}),
                ("争取最高利润，B最多分配99件", {"saving", "balance"}),
                ("以总利润为先，B最多分配100件", {"profit", "saving", "balance"}),
            ]:
                with self.subTest(strategy=strategy, note=note):
                    self.check_choices(self.meeting(note, strategy), valid)

    def test_planner_describes_only_permitted_choices(self):
        for note, names in [
            ("不能只靠两款供货", ["利润最高", "分散供货"]),
            ("利润优先，预算至少剩500元", ["券费最低", "分散供货"]),
            ("不能只靠两款供货，预算至少剩五百元，不使用商品B", ["分散供货"]),
        ]:
            s = self.meeting(note)
            message = next(r["data"]["text"] for r in reversed(s.trace.records)
                           if r["data"].get("role") == "planner")
            self.assertNotIn("目标不明确", message)
            for name in ("利润最高", "券费最低", "分散供货"):
                self.assertEqual(name in message, name in names, (note, message))

    def test_binding_limits_in_everyday_language(self):
        for strategy in ("dynamic", "round-robin"):
            for note, valid in [
                ("希望利润尽量高，B最多只能安排99件", {"balance", "saving"}),
                ("利润优先，B最多安排100件", {"balance", "profit", "saving"}),
                ("尽量多赚，B款控制在90件以内", {"balance", "saving"}),
                ("利润优先，券费至少留一百元备用", {"balance", "saving"}),
                ("利润优先，券费预算至少预留0.01元备用", {"balance", "saving"}),
                ("券费压低，必须选满三款", {"balance", "profit"}),
                ("优先省券，B商品也得参加", {"profit"}),
                ("必须选满3款，B控制在99件以内，预算至少留500元备用", {"balance"}),
                ("B最多安排99件，B必须参加", {"profit", "saving", "balance"}),
            ]:
                with self.subTest(note=note, strategy=strategy):
                    s = self.meeting(note, strategy)
                    self.assertEqual(s.req.preference, note)
                    if "B必须参加" in note:
                        self.assertIsNone(s.selected)
                        for plan in s.options.values():
                            self.assertTrue(1 <= plan["units"]["B"] <= 99)
                    elif len(valid) == 3:
                        self.assertIn("均符合", s.trace.records[-1]["data"]["text"])
                    self.check_choices(s, valid)

    def test_bound_wording_and_explicit_reselection(self):
        for strategy in ("dynamic", "round-robin"):
            for clause in ("B不得超过99件", "商品B的数量不可超出99件", "B最多安排99件"):
                s = self.meeting(clause + "，利润最高", strategy)
                self.check_choices(s, {"balance", "saving"})
                s = self.meeting("总利润优先，" + clause + "且C最多分配109件", strategy)
                self.assertEqual(s.options["profit"]["units"], {"A": 192, "B": 99, "C": 109})
                self.assertEqual(s.options["profit"]["profit"], 1063900)
                self.assertEqual(s.options["balance"]["peak"], 146)
                self.assertEqual(s.options["saving"]["spend"], 800000)
                self.assertIsNone(s.selected)
                with self.assertRaises(ValueError):
                    self.send(s, "finish")
                self.check_choices(s, {"profit", "balance", "saving"})
                self.send(s, "choose", "profit")
                self.send(s, "message", "华东仓B复点可售135件，刚刚其中10件已经卖了。")
                self.assertIsNone(s.selected)
                self.assertTrue(all("B" not in plan["units"] for plan in s.options.values()))
                self.check_choices(s, {"profit", "balance", "saving"})

    def test_recalculation_cannot_relax_an_infeasible_cap(self):
        self.check_choices(self.meeting("B不得超过99件，B必须参加，预算至少留1000元备用"), set())

    def test_coupon_message_matches_the_rejected_allocation(self):
        for strategy in ("dynamic", "round-robin"):
            s = self.meeting("利润优先，另外不发追加券", strategy)
            msg = s.trace.records[-1]["data"]["text"]
            self.assertIn("商品 B 使用了追加券", msg)
            self.assertNotIn("张数", msg)
            self.assertNotIn("利润最高", msg)
            self.check_choices(s, {"balance", "saving"})
            self.send(s, "conditions", {"extra": 0})
            self.assertNotIn("张数", s.trace.records[-1]["data"]["text"])
            self.check_choices(s, {"balance", "saving", "profit"})

    def test_exact_words_not_fragments_or_old_replays(self):
        from promotion.allocation_terms import normalize
        for note in ("能否把B控制在99件以内？", "B控制在99件左右", "B至少安排99件",
                     "不要把B控制在99件以内", "如果必须选满三款", "券费至少留100元吗"):
            self.assertEqual(normalize(note, extended=True), note)
        plan = self.meeting("").options["profit"]
        note = "B最多只能安排99件"
        self.assertIsNone(assortment_warning(note, plan, version=51))
        self.assertIn("99 件", assortment_warning(note, plan))

    def test_coupon_is_not_an_exclusion(self):
        self.check_choices(self.meeting("不要用B的追加券", extra=0),
                           {"profit", "saving", "balance"})
        s = self.meeting("不使用商品B", extra=0)
        self.check_choices(s, {g for g, p in s.options.items() if "B" not in p["units"]})

    def test_count_is_not_the_slot_ceiling(self):
        for note in ("不能只靠两款供货", "不得仅依赖2种商品", "这次不能只靠两款商品来供货",
                     "利润优先但不能仅靠两款供货", "供货不能只靠两款商品", "不能只由２款商品负责发货"):
            for n in range(1, 6):
                plan = dict(units=dict.fromkeys("ABCDE"[:n], 1), spend=0)
                self.assertEqual(bool(assortment_warning(note, plan)), n < 3, note)
        plan = dict(units={"A": 290, "C": 110}, spend=800000)
        self.assertIsNone(assortment_warning("不能只靠两款供货", plan, version=50))
        self.assertIsNone(assortment_warning("不能只靠两款供货，撤回这个要求", plan))
        self.assertIsNone(assortment_warning("如果不能只靠两款供货呢？", plan))

    def test_exact_cents_and_actual_spending(self):
        for text in ("券费预算至少剩500元", "至少保留５００元预算", "预算至少预留五百元",
                     "预算余额不得低于500.00元", "券费预算要留出500元"):
            self.assertIsNone(preference_guard(text), text)
            for cents in (49999, 50000, 50001):
                plan = dict(units={"A": 200}, spend=900000-cents)
                self.assertEqual(bool(assortment_warning(text, plan, budget=900000)), cents < 50000, text)
        for note in ("不使用商品B，撤回这个要求", "预算至少剩500元，取消这个要求"):
            self.assertIsNone(assortment_warning(note, dict(units={"B": 1}, spend=900000), budget=900000))

    def test_manual_confirmation_cannot_reuse_invalidated_choice(self):
        s = self.meeting("利润优先")
        self.send(s, "choose", "profit")
        self.send(s, "conditions", {"preference": "利润优先，预算至少剩500元"})
        self.assertIsNone(s.selected)
        with self.assertRaises(ValueError):
            self.send(s, "finish")
        self.check_choices(s, {"saving", "balance"})

    def test_budget_recovery_keeps_the_reserve(self):
        s = self.meeting("预算至少剩500元，不使用商品B", budget=849999)
        rec = constrained_recovery(self.cat, s.req, s.rows)
        self.assertEqual(rec["maximum"], 399)
        self.assertEqual(rec["paths"][0]["increase"], 1)
        self.assertNotIn("B", rec["paths"][0]["plan"]["units"])
        self.assertEqual(rec["paths"][0]["plan"]["spend"], 800000)

    def test_equal_shares_when_divisible(self):
        s = self.meeting("三款平均分配", quantity=300)
        self.assertEqual(sorted(s.options["balance"]["units"].values()), [100]*3)
        self.check_choices(s, {"balance"})

    def test_exhaustive_small_catalog(self):
        predicates = [
            ("不能只靠两款供货", lambda u, left: len(u) > 2),
            ("预算至少剩0.05元", lambda u, left: left >= 5),
            ("不使用商品B", lambda u, left: "B" not in u),
            ("商品C不能缺席，B最多分配1件", lambda u, left: "C" in u and u.get("B", 0) <= 1),
            ("三款平均分配", lambda u, left: len(u) == 3 and len(set(u.values())) == 1),
            ("预算至少剩0.05元，不能只靠两款供货，不使用商品B",
             lambda u, left: left >= 5 and len(u) >= 3 and "B" not in u),
        ]
        for missing in ("", "C"):
            rows = {k: dict(eligible=True, free=0 if k == missing else cap, coupon=5 if k == "B" else 2,
                            margin=margin) for k, cap, margin in zip("ABCD", (3, 2, 3, 2), (6, 8, 11, 4))}
            plans = [offer({k: v for k, v in zip(rows, values) if v}, rows)
                     for values in product(*(range(row["free"] + 1) for row in rows.values()))
                     if 0 < sum(values) <= 7 and values.count(0) >= 1]
            for text, ok in predicates:
                for budget in (4, 12, 17, 22, 40):
                    req = Request(preference=text, coupon=2, extra=3, quantity=7, budget=budget)
                    valid = [p for p in plans if p["spend"] <= budget and ok(p["units"], budget-p["spend"])]
                    for goal in ("profit", "saving", "balance"):
                        best = constrained_backup(req, rows, backup_limits(req), goal=goal)
                        def score(p):
                            return (p["quantity"], -p["peak"] if goal == "balance" else 0,
                                    -p["spend"] if goal == "saving" else 0, p["profit"])
                        self.assertEqual(score(best) if best else None, max(map(score, valid), default=None),
                                         (text, missing, budget, goal))
                        if best:
                            self.assertIn(best, valid)
