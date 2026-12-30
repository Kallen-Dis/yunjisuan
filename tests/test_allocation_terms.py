"""Check the same business constraints before selection and after recalculation."""
import unittest
from copy import deepcopy
from itertools import product

from promotion.claims import CLAIM_POLICY
from promotion.data import Catalog
from promotion.joint import Meeting, ReplyTape
from promotion.linked_check import parent
from promotion.model import Model
from promotion.portfolio import (Request, assortment_warning, backup_limits,
                                 constrained_backup, constrained_recovery,
                                 preference_guard, offer)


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
