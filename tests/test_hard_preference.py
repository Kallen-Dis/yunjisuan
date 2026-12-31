"""Hard terms apply equally to manual choices and contingency allocations."""

from copy import deepcopy
import unittest

from promotion.claims import CLAIM_POLICY
from promotion.data import Catalog
from promotion.joint import Meeting, ReplyTape
from promotion.linked_check import parent
from promotion.model import Model


class HardPreferenceTests(unittest.TestCase):
    def setUp(self):
        self.cat = Catalog()

    def step(self, s, kind, value=None):
        event = dict(kind=kind)
        if value is not None:
            event["value"] = value
        s.step(event, ReplyTape(Model()))

    def meetings(self, note, **changes):
        for strategy in ("dynamic", "round-robin"):
            settings = dict(parent(strategy), review_policy=CLAIM_POLICY, dispute_version=3,
                            confirmed_only=5, allocation_check=1, coordination_version=1)
            settings["comparison_version"] = 1
            s = Meeting(self.cat, settings)
            terms = dict(quantity=400, slots=3, preference=note, extra=1000, coupon=2000,
                         budget=900000, held_sku="B", hold=32, floor=1500)
            self.step(s, "conditions", {**terms, **changes})
            yield s

    def check_replay(self, s):
        again = Meeting(self.cat, s.parent)
        for record in s.history:
            again.step(record["event"], ReplyTape(None, record))
        self.assertEqual(s.dump(), again.dump())

    def test_single_item_orders_check_actual_units_before_and_after_edits(self):
        for note in ("必须是单品促销", "不允许组合促销", "禁止多款商品一起销售",
                     "不允许多个商品共同承担供货压力", "让一个产品承担所有销量",
                     "允许同时上架三款，但这次只做单品"):
            for s in self.meetings(note):
                with self.subTest(note=note, strategy=s.parent["strategy"]):
                    before = deepcopy(s.dump())
                    for goal in ("profit", "saving", "balance"):
                        with self.assertRaises(ValueError):
                            self.step(s, "choose", goal)
                        self.assertEqual(s.dump(), before)
                    with self.assertRaises(ValueError):
                        self.step(s, "finish")
                    self.step(s, "conditions", dict(quantity=150, slots=1))
                    self.step(s, "choose", "saving")
                    self.step(s, "finish")
                    self.assertEqual(len(s.selected["units"]), 1)
                    self.check_replay(s)

    def test_single_item_wish_or_withdrawal_still_allows_explicit_selection(self):
        for note in ("尽量只做单品促销", "不允许组合促销吗？", "没有要求只做单品促销",
                     "禁止组合销售，撤回这个要求", "必须是单品促销，改为选三款",
                     "如果只做单品促销，能完成多少件？"):
            for s in self.meetings(note):
                self.step(s, "choose", "profit")
                self.step(s, "finish")
                self.assertEqual(len(s.selected["units"]), 3)
                self.check_replay(s)

    def test_parallel_limits_apply_together_to_the_actual_allocation(self):
        for note in ("预算必须有结余，另外至少卖出三款", "至少卖出三款 并要求预算必须有结余",
                     "预算必须有结余\n至少卖出三款", "禁止使用追加券，同时至少卖出三款"):
            for s in self.meetings(note):
                with self.subTest(note=note, strategy=s.parent["strategy"]):
                    before = deepcopy(s.dump())
                    for goal in ("profit", "saving"):
                        with self.assertRaises(ValueError):
                            self.step(s, "choose", goal)
                        self.assertEqual(before, s.dump())
                    self.step(s, "choose", "balance")
                    self.step(s, "finish")
                    self.assertTrue(s.trace.records[-1]["data"]["approved"])
                    self.check_replay(s)

    def test_incompatible_limits_and_withdrawal_of_only_the_last_requirement(self):
        for note in ("最多上架两款，另外不允许发通用券", "最多上架两款和至少卖出三款",
                     "最多上架两款\n至少卖出三款"):
            for s in self.meetings(note):
                with self.subTest(note=note, strategy=s.parent["strategy"]):
                    before = deepcopy(s.dump())
                    for goal in ("profit", "saving", "balance"):
                        with self.assertRaises(ValueError):
                            self.step(s, "choose", goal)
                        self.assertEqual(before, s.dump())
                    self.step(s, "conditions", dict(preference=note + "，取消这个要求"))
                    with self.assertRaisesRegex(ValueError, "3 款"):
                        self.step(s, "choose", "profit")
                    self.step(s, "choose", "saving")
                    self.step(s, "finish")
                    self.assertTrue(s.trace.records[-1]["data"]["approved"])
                    self.check_replay(s)

    def test_joint_question_does_not_create_a_partial_requirement(self):
        for note in ("如果最多上架两款和至少卖出三款，利润是多少？",
                     "预算必须有结余和至少卖出三款，能做到吗？",
                     "如果至少卖出三款，另外不允许发通用券，利润是多少？"):
            for s in self.meetings(note):
                with self.subTest(note=note, strategy=s.parent["strategy"]):
                    for goal in ("profit", "saving"):
                        attempt = deepcopy(s)
                        self.step(attempt, "choose", goal)
                        self.step(attempt, "finish")
                        self.assertTrue(attempt.trace.records[-1]["data"]["approved"])
                        self.check_replay(attempt)

    def test_direct_selection_counts_actual_products_and_respects_edits(self):
        for note, allowed in (
                ("请选三款商品", {"profit", "balance"}),
                ("希望少花券费，选三款", {"profit", "balance"}),
                ("选三款，改成两款", {"saving"}),
                ("请选三款商品，改选两款", {"saving"}),
                ("用足预算", {"profit"}),
                ("预算不留余额，选三款", {"profit"}),
                ("选三款，并且预算必须有结余", {"balance"}),
                ("要求三款均分", set()),
                ("要求平均分给三款", set())):
            for initial in self.meetings(note):
                for goal in ("profit", "saving", "balance"):
                    with self.subTest(note=note, strategy=initial.parent["strategy"], goal=goal):
                        s = deepcopy(initial)
                        if goal not in allowed:
                            with self.assertRaises(ValueError):
                                self.step(s, "choose", goal)
                            self.assertEqual(s.dump(), initial.dump())
                            continue
                        self.step(s, "choose", goal)
                        self.step(s, "finish")
                        self.assertTrue(s.trace.records[-1]["data"]["approved"])
                        self.check_replay(s)

    def test_order_scope_and_retraction_do_not_create_unintended_limits(self):
        for note in ("尽量选三款", "如果选三款，利润是多少？", "选三款，预算必须有结余，能做到吗？",
                     "要求平均分给三款？", "要求三款平分，撤回这个要求", "用足预算，取消这个要求",
                     "至少选两款", "最多选三款", "选三款，取消这个要求"):
            for s in self.meetings(note):
                with self.subTest(note=note, strategy=s.parent["strategy"]):
                    self.step(s, "choose", "saving")
                    self.step(s, "finish")
                    self.assertTrue(s.trace.records[-1]["data"]["approved"])
                    self.check_replay(s)

    def test_sale_count_applies_to_choice_replacement_and_replay(self):
        for text in ("至少卖出三款，先省券费", "最多两款，改为至少销售三款",
                     "必须覆盖三个商品", "把不到三款的方案排除"):
            for s in self.meetings(text):
                with self.subTest(text=text, strategy=s.parent["strategy"]):
                    before = deepcopy(s.dump())
                    with self.assertRaisesRegex(ValueError, "2 款"):
                        self.step(s, "choose", "saving")
                    self.assertEqual(before, s.dump())
                    self.step(s, "choose", "balance")
                    for trial in s.probe:
                        if trial["backup"]:
                            self.assertEqual(len(trial["backup"]["units"]), 3)
                    self.step(s, "finish")
                    self.check_replay(s)

    def test_count_edit_does_not_remove_budget_or_create_a_new_order(self):
        for s in self.meetings("预算留点余量，至少卖出三款，改为最多同时销售两款"):
            with self.assertRaises(ValueError):
                self.step(s, "choose", "balance")
            self.step(s, "choose", "saving")
            self.step(s, "finish")
            self.check_replay(s)
        for text in ("至少卖出三款，可以吗？", "至少卖出三款，取消这个限制", "希望至少卖出三款"):
            for s in self.meetings(text):
                self.step(s, "choose", "saving")
                self.step(s, "finish")
                self.check_replay(s)

    def test_worded_limits_are_checked_on_manual_choice(self):
        for text in ("只准上两款，利润优先", "仅允许使用2种商品", "只许卖两款"):
            for s in self.meetings(text):
                saved = deepcopy(s.dump())
                with self.assertRaises(ValueError, msg=text):
                    self.step(s, "choose", "profit")
                self.assertEqual(saved, s.dump())
                self.step(s, "choose", "saving")
                self.step(s, "finish")
                self.assertIsNone(s.trace.index[s.last]["data"]["comparison"])
                self.assertEqual(s.selected["units"], {"A": 290, "C": 110})
                self.check_replay(s)

    def test_ranking_does_not_authorize_an_extra_voucher(self):
        for note in ("利润优先，另外不发追加券", "利润优先（每款商品只能领通用券）",
                     "不发追加券\n利润优先", "优先利润，发券时不可以用追加券",
                     "利润优先，追加券先别发", "本次活动中绝对不能发追加券"):
            for s in self.meetings(note):
                with self.subTest(note=note, strategy=s.parent["strategy"]):
                    self.assertIn("B", s.options["profit"]["units"])
                    with self.assertRaises(ValueError):
                        self.step(s, "choose", "profit")
                    self.step(s, "choose", "saving")
                    self.step(s, "finish")
                    self.check_replay(s)

    def test_independent_mandates_intersect_in_either_order(self):
        from promotion.portfolio import assortment_warning, preference_guard

        s = next(self.meetings(""))
        goals = {"profit", "saving", "balance"}
        # Only profit uses B and exhausts the budget. Only saving sells two items.
        allowed = {
            "利润优先": goals, "不发追加券": goals - {"profit"},
            "不允许有结余预算": {"profit"}, "预算必须留有余额": goals - {"profit"},
            "至少选三款": goals - {"saving"}, "只能选两款": {"saving"},
            "禁止组合促销": set(), "优惠券一律停发": set(),
            "补贴一概不发": set(), "追加券先别发": goals - {"profit"},
            "只有通用券": goals - {"profit"},
            "通用券、追加券不得同时使用": goals - {"profit"},
        }
        for a, first in allowed.items():
            for b, second in allowed.items():
                if a == b:
                    continue
                for join in ("，另外", "，前提是", "；", "\n", " ", "、", "以及", " + ", "并"):
                    note = a + join + b
                    actual = set()
                    if preference_guard(note) != "terms":
                        actual = {g for g in goals if not assortment_warning(
                            note, s.options[g], terms=s.req, budget=s.req.budget)}
                    self.assertEqual(actual, first & second, note)

    def test_unresolved_ban_is_not_a_ranking(self):
        for note in ("利润优先，禁止给指定客户发追加券", "利润优先，补贴一概不发",
                     "利润优先，另外禁止组合促销", "禁发一切优惠券"):
            for s in self.meetings(note):
                for goal in ("profit", "saving", "balance"):
                    with self.assertRaises(ValueError, msg=note):
                        self.step(s, "choose", goal)
                with self.assertRaises(ValueError, msg=note):
                    self.step(s, "finish")

    def test_line_wraps_permissions_and_withdrawals(self):
        for note in ("预算\n必须用完", "不禁止使用优惠券", "利润优先，尽量不发追加券",
                     "利润优先，另外不发追加券，撤回这条限制"):
            for s in self.meetings(note):
                self.step(s, "choose", "profit")
                self.step(s, "finish")
                self.check_replay(s)

    def test_voucher_scope_checks_the_selected_recipient(self):
        for note in ("仅允许通用券", "每款商品只能领通用券", "商品B不得享受追加券",
                     "禁止商品B使用追加券", "B不能叠加用券", "优惠券一律停发，恢复通用券"):
            for s in self.meetings(note):
                with self.subTest(note=note, strategy=s.parent["strategy"]):
                    before = deepcopy(s.dump())
                    with self.assertRaises(ValueError):
                        self.step(s, "choose", "profit")
                    self.assertEqual(before, s.dump())
                    self.step(s, "choose", "saving")
                    self.assertNotIn("B", s.selected["units"])
                    self.step(s, "conditions", dict(extra=0))
                    self.step(s, "choose", "profit")
                    self.assertIn("B", s.selected["units"])
                    self.step(s, "finish")
                    self.check_replay(s)

    def test_no_subsidy_requires_zero_spend_even_for_manual_selection(self):
        for note in ("活动禁止补贴", "利润优先，禁止任何形式的补贴", "优惠券一律停发"):
            for s in self.meetings(note):
                for goal in ("profit", "saving", "balance"):
                    with self.assertRaises(ValueError):
                        self.step(s, "choose", goal)
                self.step(s, "conditions", dict(coupon=0, extra=0))
                self.step(s, "choose", "profit")
                self.assertEqual(s.selected["spend"], 0)
                self.step(s, "finish")
                self.check_replay(s)

    def test_exhaust_budget_rechecked_to_the_cent(self):
        for note in ("预算不能剩余", "这次不留一分钱预算", "把全部券费预算发完",
                     "本轮不允许留下预算余额"):
            for s in self.meetings(note):
                with self.assertRaises(ValueError):
                    self.step(s, "choose", "saving")
                self.step(s, "choose", "profit")
                self.step(s, "conditions", dict(budget=900001))
                with self.assertRaises(ValueError):
                    self.step(s, "choose", "profit")
                with self.assertRaises(ValueError):
                    self.step(s, "finish")
                self.step(s, "conditions", dict(budget=800000))
                self.step(s, "choose", "saving")
                self.step(s, "finish")
                self.check_replay(s)

    def test_actual_approved_options_under_combined_instructions(self):
        # Only profit uses B's extra coupon and spends the full 9,000 yuan.
        # Only saving uses two products. Balance uses three but excludes B.
        cases = {
            "超过两款不行": {"saving"},
            "上架超过2款不能接受": {"saving"},
            "不能同时三款上架": {"saving"},
            "少于三款无法接受": {"profit", "balance"},
            "三款及以上不允许入选": {"saving"},
            "两款及以下不接受": {"profit", "balance"},
            "少于三款不行": {"profit", "balance"},
            "券费必须严格小于预算，利润优先": {"saving", "balance"},
            "上架商品数上限是2款，预算正好用完": {"profit", "saving", "balance"},
            "款数≥3，券费<预算": {"balance"},
            "券费不得低于预算": {"profit"},
            "少于三款不允许，且券费要用完预算": {"profit"},
            "券费必须把预算全部用完": {"profit"},
            "发券成本必须花光整笔预算": {"profit"},
            "券费不能用完预算": {"saving", "balance"},
            "券费可以用完预算": {"profit", "saving", "balance"},
            "券费用完预算也可以": {"profit", "saving", "balance"},
            "券费要用完预算吗？": {"profit", "saving", "balance"},
            "券费要用完预算，这个要求取消": {"profit", "saving", "balance"},
            "券费≤预算": {"profit", "saving", "balance"},
            "券费应低于或等于预算": {"profit", "saving", "balance"},
            "券费不要高于预算": {"profit", "saving", "balance"},
            "预算不能低于券费": {"profit", "saving", "balance"},
            "提高利润，预算可以刚好用完": {"profit", "saving", "balance"},
            "券费刚好等于预算也行": {"profit", "saving", "balance"},
            "禁用优惠券": set(),
            "限两款商品参与，利润优先": {"saving"},
            "限制最多两款商品参与促销": {"saving"},
            "不能选择2款和3款": set(),
            "不能选两款到三款": set(),
            "不能选1款、3款": {"saving"},
            "不能选1款或2款": {"profit", "balance"},
            "每款优惠金额统一": {"saving", "balance"},
            "不要任何优惠券": set(),
            "不要通用券": set(),
            "不要额外优惠": {"saving", "balance"},
            "优惠券和追加券都不能用": set(),
            "通用券和追加券全部取消": set(),
            "两种券都不能用": set(),
            "两种券不能同时用": {"saving", "balance"},
            "最多三款、两种券都不能用": set(),
            "不能选一款与两款、两种券不能同时用": {"balance"},
            "预算必须有剩余并每款优惠金额统一": {"saving", "balance"},
            "两种券都不能用吗？": {"profit", "saving", "balance"},
            "限两款参与，撤回这个要求": {"profit", "saving", "balance"},
            "不要额外优惠，我不强求": {"profit", "saving", "balance"},
            "不要额外优惠，能做到吗？": {"profit", "saving", "balance"},
            "不要额外优惠，撤回这个要求，预算必须有剩余": {"saving", "balance"},
            "请不要任何券、限两款参与": set(),
            "禁用优惠券同时上架商品数上限是2款": set(),
            "不允许通用券和追加券同时生效并上架超过两款不行": {"saving"},
            "严禁叠券，还要至少三款": {"balance"},
            "预算正好用完，而且要禁用优惠券": set(),
            "通用券、追加券都不要": set(),
            "不能既用通用券又用追加券": {"saving", "balance"},
            "如果利润一样，优先省钱，不能叠券": {"saving", "balance"},
            "取消上一个要求，不允许通用券和追加券同时生效": {"saving", "balance"},
            "三款平分，能做到吗？": {"profit", "saving", "balance"},
            "超过两款不行吗？": {"profit", "saving", "balance"},
            "禁用优惠券，这个要求取消，预算不能全用": {"saving", "balance"},
        }
        for note, valid in cases.items():
            for original in self.meetings(note):
                for goal in ("profit", "saving", "balance"):
                    with self.subTest(note=note, goal=goal):
                        s = deepcopy(original)
                        if goal not in valid:
                            with self.assertRaises(ValueError):
                                self.step(s, "choose", goal)
                            self.assertEqual(s.dump(), original.dump())
                            continue
                        self.step(s, "choose", goal)
                        self.step(s, "finish")
                        self.assertTrue(s.trace.records[-1]["data"]["approved"])
                        if note == "上架商品数上限是2款，预算正好用完":
                            self.assertEqual(s.selected["units"], {"A": 300, "B": 100})
                            self.assertEqual(s.selected["spend"], 900000)
                        self.check_replay(s)

    def test_campaign_goal_does_not_erase_a_further_condition(self):
        from promotion.portfolio import interpret
        text = "想优先提高整场活动的总利润"
        self.assertEqual(interpret(text, "利润"), ("profit", "agreement"))
        self.assertEqual(interpret("尽可能降低整场活动的发券成本", "节省")[0], "saving")
        self.assertIsNone(interpret(text, "利润", version=39)[0])
        for suffix in ("吗？", "，但不许叠券", "，预算必须有余额"):
            self.assertIsNone(interpret(text + suffix, "利润")[0])
        for s in self.meetings(text + "，不许叠券"):
            with self.assertRaises(ValueError):
                self.step(s, "choose", "profit")
            self.step(s, "choose", "saving")
            self.step(s, "finish")
            self.check_replay(s)

    def test_subsidy_rules_follow_recipients_and_comparison(self):
        for text in ("不可以叠券，利润优先", "通用券和额外补贴不能同时用", "每款优惠金额保持一致",
                     "不能把两种券叠在一起用，优先提高总利润", "通用券和追加券不能同时抵扣",
                     "每件商品最多用一张优惠券", "追加券不跟通用券同用"):
            for s in self.meetings(text):
                before = deepcopy(s.dump())
                with self.assertRaises(ValueError):
                    self.step(s, "choose", "profit")
                self.assertEqual(s.dump(), before)
                self.step(s, "choose", "saving")
                self.step(s, "finish")
                self.assertEqual(s.selected["units"], {"A": 290, "C": 110})
                self.assertIsNone(s.trace.index[s.last]["data"].get("comparison"))
                self.check_replay(s)

    def test_voucher_limits_check_actual_spend_and_coexistence(self):
        for text, coupon, extra in (("两种券都不能用", 0, 0), ("不要通用券", 0, 1000),
                                    ("取消追加券", 2000, 0), ("每款优惠金额统一", 2000, 0),
                                    ("两种券不能同时用", 0, 1000)):
            for s in self.meetings(text, coupon=coupon, extra=extra):
                self.step(s, "choose", "profit")
                self.step(s, "finish")
                self.assertTrue(s.trace.records[-1]["data"]["approved"])
                self.assertIn("B", s.selected["units"])
                self.check_replay(s)

    def test_no_stacking_allows_a_single_voucher(self):
        for extra, coupon in ((0, 2000), (1000, 0), (0, 0)):
            for s in self.meetings("不能叠加优惠券", extra=extra, coupon=coupon):
                self.step(s, "choose", "profit")
                self.step(s, "finish")
                self.assertIn("B", s.selected["units"])
                self.check_replay(s)

    def test_uniform_discount_is_not_a_ban_on_product_b(self):
        from promotion.portfolio import Request, assortment_warning
        q = Request(preference="要求各款商品优惠金额一致")
        for units, mismatch in (({"B": 120}, False), ({"A": 50, "B": 70}, True),
                                ({"A": 50, "C": 70}, False)):
            plan = dict(units=units, spend=sum(q.discount(k)*n for k, n in units.items()))
            self.assertEqual(bool(assortment_warning(q.preference, plan, terms=q, budget=q.budget)), mismatch)

    def test_strict_equal_shares_and_no_subsidies(self):
        for note in ("三款平分", "严格平均分给三款商品", "利润优先，但三种商品一定要平分",
                     "不发补贴", "一分钱券都不发", "每款都卖一样多", "要求每款平均卖相同件数",
                     "活动里不放无线鼠标", "不要扩展坞，利润优先", "不得重复发放优惠券",
                     "禁止折上折，利润优先", "不做双重优惠，优先看利润", "只送广州市区", "不允许分开下单", "江浙沪以外不发"):
            for s in self.meetings(note):
                saved = deepcopy(s.dump())
                for target in ("profit", "saving", "balance"):
                    with self.assertRaises(ValueError, msg=note):
                        self.step(s, "choose", target)
                with self.assertRaises(ValueError, msg=note):
                    self.step(s, "finish")
                self.assertEqual(saved, s.dump())
                self.check_replay(s)
        for s in self.meetings("不发补贴", coupon=0, extra=0):
            self.step(s, "choose", "profit")
            self.step(s, "finish")
            self.assertEqual(s.selected["spend"], 0)
            self.check_replay(s)

    def test_check_actual_subsidies_and_reserve(self):
        for note in ("不能有额外补贴", "请不要给额外补贴", "不要动用全部预算"):
            for s in self.meetings(note):
                self.assertEqual(s.options["profit"]["spend"], 900000)
                with self.assertRaises(ValueError):
                    self.step(s, "choose", "profit")
                self.step(s, "choose", "balance")
                self.assertEqual(s.selected["spend"], 800000)
                for case in s.outage_cases(None):
                    if case["backup"]:
                        if "额外" in note:
                            self.assertNotIn("B", case["backup"]["units"])
                        else:
                            self.assertLess(case["backup"]["spend"], s.req.budget)
                self.step(s, "finish")
                self.check_replay(s)
        for s in self.meetings("不能有额外补贴", extra=0):
            self.step(s, "choose", "profit")
            self.assertIn("B", s.selected["units"])
            self.step(s, "conditions", dict(extra=1000))
            self.assertIsNone(s.selected)
            with self.assertRaises(ValueError):
                self.step(s, "finish")
            self.step(s, "conditions", dict(preference="利润最高"))
            self.step(s, "choose", "profit")
            self.step(s, "finish")
            self.check_replay(s)

    def test_explicit_product_count_and_budget_remain_binding(self):
        from promotion.portfolio import preference_guard
        for text in ("必须上架三款", "必须上架三款，预算必须有结余", "最多用两款且预算必须有结余"):
            self.assertIsNone(preference_guard(text))
        for text in ("必须上架三款，每人限购一件", "必须上架三款，B至少80件"):
            self.assertEqual(preference_guard(text), "terms")
        for s in self.meetings("必须上架三款，预算必须有结余", quantity=200):
            self.assertFalse(s.selected)
            with self.assertRaises(ValueError):
                self.step(s, "choose", "profit")
            self.step(s, "choose", "balance")
            self.step(s, "finish")
            self.assertEqual(len(s.selected["units"]), 3)
            self.assertLess(s.selected["spend"], 900000)
            self.check_replay(s)

    def test_trial_when_all_rankings_violate_count_or_budget(self):
        from dataclasses import asdict
        from promotion.portfolio import evaluate
        for text, changes, units, spend, profit in (
            ("只能选一款", dict(quantity=200), {"A": 200}, 400000, 420000),
            ("必须用完预算", dict(extra=2000), {"A": 240, "B": 50, "C": 110}, 900000, 991000),
        ):
            for s in self.meetings(text, **changes):
                final = s.trace.index[s.last]["data"]
                self.assertNotIn("没有符合全部要求", final["text"])
                witness = final["value"]["trial"]
                self.assertEqual((witness["units"], witness["spend"], witness["profit"]), (units, spend, profit))
                self.assertIsNone(s.selected)
                standalone = evaluate(self.cat, Model(), asdict(s.req))
                self.assertEqual(standalone["decision"]["trial"], witness)
                self.assertEqual(standalone["status"], "review")
                for goal in s.options:
                    copy = deepcopy(s)
                    self.step(copy, "choose", goal)
                    self.step(copy, "finish")
                    self.assertTrue(copy.trace.records[-1]["data"]["approved"])
                    self.check_replay(copy)
                    if len(units) == 1:
                        self.assertEqual(len(copy.selected["units"]), 1)
                    else:
                        self.assertEqual(copy.selected["spend"], 900000)
                with self.assertRaises(ValueError):
                    self.step(s, "finish")
                if len(units) == 1:
                    self.step(s, "conditions", {"slots": 1})
                    self.assertEqual(s.options["profit"]["units"], units)
                    self.assertIn("已设为 1", s.trace.index[s.last]["data"]["text"])
                    self.step(s, "choose", "profit")
                    self.step(s, "finish")
                self.check_replay(s)

    def test_trial_never_uses_partial_counts_or_unconfirmed_requirements(self):
        for note in ("只能选一款", "必须用完预算，B至少80件", "必须用完预算，这条取消", "请问，必须用完预算"):
            for s in self.meetings(note, extra=2000):
                final = s.trace.index[s.last]["data"]
                self.assertNotIn("trial", final["value"])
                self.assertIsNone(s.selected)
                self.check_replay(s)

    def test_trial_honors_counts_and_does_not_mutate_old_rankings(self):
        from promotion.portfolio import evaluate
        for s in self.meetings("利润优先", quantity=200):
            self.step(s, "message", "华东仓盘点确认商品 A 只剩 100 件。")
            self.step(s, "conditions", {"preference": "只能选一款"})
            trial = s.trace.index[s.last]["data"]["value"]["trial"]
            self.assertEqual(trial["units"], {"D": 200})
            self.assertFalse(s.selected)
            self.check_replay(s)
        args = dict(quantity=200, held_sku="B", hold=32, preference="只能选一款")
        old = evaluate(self.cat, Model(), args, preference_version=29)
        new = evaluate(self.cat, Model(), args)
        self.assertNotEqual(old["options"], new["options"])
        self.assertEqual(new["options"]["profit"], new["decision"]["trial"])
        self.assertNotIn("trial", old["decision"])

    def test_participation_and_remaining_budget(self):
        for text in ("最多只让两款参与活动", "至多允许２种商品参加促销", "最多两款参加活动",
                     "不能让超过两款商品参加活动", "让最多两款参与活动", "最多只让两款",
                     "预算不要刚好花完", "别正好把预算用光", "券费预算不得恰好用完",
                     "最多只让两款参与活动，预算不要刚好花完，利润优先"):
            for s in self.meetings(text):
                with self.subTest(text=text):
                    before = deepcopy(s.dump())
                    with self.assertRaises(ValueError):
                        self.step(s, "choose", "profit")
                    self.assertEqual(before, s.dump())
                    self.step(s, "choose", "saving")
                    self.step(s, "finish")
                    self.assertEqual(s.selected["units"], {"A": 290, "C": 110})
                    self.assertEqual(s.selected["spend"], 800000)
                    self.check_replay(s)

    def test_participation_is_not_exact_and_budget_uses_cents(self):
        from promotion.portfolio import assortment_warning
        for n in (1, 2, 3):
            plan = dict(units="ABC"[:n], spend=899999)
            for text, expected in (("最多只让两款参与活动", n > 2), ("只能让两款参与活动", n != 2),
                                   ("不能让超过两款商品参与", n > 2), ("不得安排少于两款参与活动", n < 2),
                                   ("至少让两款参与活动", n < 2), ("预算不要刚好花完", False)):
                self.assertEqual(bool(assortment_warning(text, plan, budget=900000)), expected, text)
        for text in ("最多只让两款参与活动", "预算不要刚好花完"):
            self.assertIsNone(assortment_warning(text, dict(units="ABC", spend=900000),
                                                budget=900000, version=36))

    def test_hard_limits_survive_choice_replay_and_recalculation(self):
        for s in self.meetings("两款不能同时卖", quantity=100):
            for goal in ("profit", "saving", "balance"):
                with self.assertRaisesRegex(ValueError, "未计入"):
                    self.step(s, "choose", goal)
        for text in ("不许选三款", "禁止选择三款", "不要三款一起上", "不能同时上三款",
                     "至少留一点预算", "券费不能等于预算", "预算留点余量",
                     "预留部分预算，利润优先", "不准三款同时参加，预算至少要留一点"):
            for s in self.meetings(text):
                before = deepcopy(s.dump())
                with self.assertRaises(ValueError, msg=text):
                    self.step(s, "choose", "profit")
                self.assertEqual(before, s.dump())
                self.step(s, "choose", "saving")
                self.step(s, "finish")
                self.assertEqual(s.selected["spend"], 800000)
                self.check_replay(s)

    def test_zero_supply_gaps_are_not_reported_as_a_unique_worst_outage(self):
        for s in self.meetings(""):
            self.step(s, "choose", "balance")
            self.assertTrue(all(r["capacity_without"] == 400 for r in s.probe))
            text = " ".join(r["data"]["text"] for r in s.trace.records if r["kind"] == "message")
            self.assertIn("缺口均为 0 件", text)
            self.assertNotIn("影响最大", text)
            self.check_replay(s)

    def test_negation_applies_to_only_not_to_the_number(self):
        for s in self.meetings("不许只选一款", quantity=100):
            with self.assertRaises(ValueError):
                self.step(s, "choose", "profit")
            self.step(s, "choose", "balance")
            self.assertGreater(len(s.selected["units"]), 1)
            self.step(s, "finish")
            self.check_replay(s)

    def test_prohibition_applies_to_the_comparison_not_just_the_count(self):
        from promotion.portfolio import Request, assortment_warning, backup_limits
        for note, allowed in (("禁止超过两款", [1, 2]), ("上架款数不许超过两款", [1, 2]),
                              ("商品种类不能多过两种", [1, 2]), ("不准上超过两款", [1, 2]),
                              ("最多可以上两款", [1, 2]), ("禁止三款及以上", [1, 2]),
                              ("不准上两款及以下", [3, 4]), ("禁止低于三款", [3, 4]),
                              ("禁止少于三款，禁止超过三款", [3])):
            req = Request(quantity=400, slots=4, budget=900000, preference=note)
            self.assertEqual(backup_limits(req)[0], allowed, note)
            for size in range(1, 5):
                plan = dict(units="ABCD"[:size], spend=800000)
                self.assertEqual(not assortment_warning(note, plan, terms=req), size in allowed, note)

    def test_mandates_apply_before_and_after_a_manual_choice(self):
        for text in ("禁止超过两款，利润优先", "不许多于两款", "严禁加发优惠券",
                     "不能派发额外的券，利润优先", "不准上架超过两款，预算不能用完"):
            for s in self.meetings(text):
                self.assertFalse(s.selected and "B" in s.selected["units"], text)
                with self.assertRaises(ValueError, msg=text):
                    self.step(s, "choose", "profit")
                self.step(s, "choose", "saving")
                self.step(s, "finish")
                self.assertEqual(s.selected["units"], {"A": 290, "C": 110})
                self.check_replay(s)
        for s in self.meetings("禁止少于三款，利润优先"):
            with self.assertRaises(ValueError):
                self.step(s, "choose", "saving")
            self.step(s, "choose", "profit")
            self.step(s, "finish")
            self.check_replay(s)

    def test_withdraw_only_the_named_limit(self):
        for s in self.meetings("禁止超过两款，撤回这个限制，预算不能用完"):
            with self.assertRaises(ValueError):
                self.step(s, "choose", "profit")
            self.step(s, "choose", "balance")
            self.step(s, "finish")
            self.assertEqual(len(s.selected["units"]), 3)
            self.check_replay(s)
        for text in ("不发追加券，我不强求", "不超过两款，取消这个限制", "希望最多两款"):
            for s in self.meetings(text):
                self.step(s, "choose", "profit")
                self.step(s, "finish")
                self.check_replay(s)

    def test_limits_do_not_turn_questions_into_orders(self):
        for text in ("最多只让两款参与活动吗？", "如果预算不要刚好花完呢？", "尽量只让两款参与活动",
                     "最多只让两款参与活动，撤回这个要求", "预算不要刚好花完，取消这个限制",
                     "预算不要刚好花完，我不强求", "我没有要求最多只让两款参与活动"):
            for s in self.meetings(text):
                self.step(s, "choose", "profit")
                self.step(s, "finish")
                self.assertEqual(s.selected["spend"], 900000)
                self.check_replay(s)

    def test_wishes_questions_and_withdrawals(self):
        for text in ("希望三款平分", "尽量三款平分", "三款平分，能做到吗？", "假如不发补贴，利润是多少？",
                     "不发补贴，取消这个限制", "不能有额外补贴，但是不强求", "不要给额外补贴。我撤回这条要求",
                     "不要动用全部预算吗？", "不发补贴政策介绍", "优先利润，尽量少补贴"):
            for s in self.meetings(text):
                self.step(s, "choose", "profit")
                self.step(s, "finish")
                self.assertEqual(s.selected["spend"], 900000)
                self.check_replay(s)
