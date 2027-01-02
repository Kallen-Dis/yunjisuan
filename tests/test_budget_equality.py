"""A strict budget bound follows the actual bill, including after a manual choice."""

from copy import deepcopy
import unittest

from promotion.claims import CLAIM_POLICY
from promotion.data import Catalog
from promotion.joint import Meeting, ReplyTape
from promotion.linked_check import parent
from promotion.model import Model
from promotion.portfolio import Request, backup_limits, evaluate, preference_guard


class BudgetEqualityTests(unittest.TestCase):
    def setUp(self):
        self.cat = Catalog()

    def meeting(self, strategy):
        return Meeting(self.cat, dict(parent(strategy), review_policy=CLAIM_POLICY,
                                      dispute_version=3, confirmed_only=5, allocation_check=1,
                                      coordination_version=1, comparison_version=1))

    def replay(self, session):
        other = Meeting(self.cat, session.parent)
        for record in session.history:
            other.step(record["event"], ReplyTape(None, record))
        self.assertEqual(other.dump(), session.dump())

    def test_manual_choice_fallback_and_one_cent_boundary(self):
        for strategy in ("dynamic", "round-robin"):
            for text in ("券费和预算不能相等", "预算不得等于券费", "券费要有结余", "券费 != 预算"):
                terms = dict(quantity=400, slots=3, preference="利润优先，" + text, coupon=2000,
                             extra=1000, budget=900000, held_sku="B", hold=32, floor=1500)
                s = self.meeting(strategy)
                s.step(dict(kind="conditions", value=terms), ReplyTape(Model()))
                before = deepcopy(s.dump())
                with self.assertRaisesRegex(ValueError, "余额", msg=text):
                    s.step(dict(kind="choose", value="profit"), ReplyTape(Model()))
                self.assertEqual(s.dump(), before)
                s.step(dict(kind="choose", value="saving"), ReplyTape(Model()))
                self.assertEqual(s.selected["spend"], 800000)
                for case in s.outage_cases(None):
                    if case["backup"]:
                        self.assertLess(case["backup"]["spend"], terms["budget"])
                s.step(dict(kind="finish"), ReplyTape(Model()))
                self.replay(s)

                # With one more cent, the same 9,000-yuan plan is valid.
                s = self.meeting(strategy)
                s.step(dict(kind="conditions", value=dict(terms, budget=900001)), ReplyTape(Model()))
                s.step(dict(kind="choose", value="profit"), ReplyTape(Model()))
                s.step(dict(kind="finish"), ReplyTape(Model()))
                self.assertEqual(s.trace.index[s.last]["data"]["plan"]["spend"], 900000)
                self.replay(s)

    def test_explicit_bounds_and_other_constraints(self):
        for note in ("券费≠预算", "预算！＝券费", "预算与券费不得一样", "券费不能跟预算相同",
                     "券费要有结余", "要求券费留有余额", "预算得比券费多", "券费和预算不相等",
                     "券费与预算不应相等", "预算不应该等于实际券费"):
            req = Request(preference=note + "，最多两款，停发追加券")
            self.assertEqual(backup_limits(req), ([1, 2], 899999, {"extra"}), note)
        result = evaluate(self.cat, Model(), dict(preference="券费≠预算，必须用完预算"))
        self.assertEqual(set(result["decision"]["excluded"]), {"profit", "saving", "balance"})
        self.assertIsNone(result["decision"]["trial"])
        self.assertEqual(preference_guard("券费要有100元结余"), "terms")

    def test_zero_spend_only_leaves_a_balance_with_a_positive_budget(self):
        terms = dict(preference="券费≠预算", coupon=0, extra=0)
        for budget in (0, 1):
            result = evaluate(self.cat, Model(), dict(terms, budget=budget))
            self.assertTrue(result["options"])
            rejected = result["decision"].get("excluded", {})
            self.assertEqual(set(rejected), set(result["options"]) if budget == 0 else set())

    def test_equal_spending_is_not_always_forbidden(self):
        for text in ("券费可以等于预算", "券费与预算不必相等", "不要求券费和预算相等",
                     "希望券费要有结余", "券费和预算不能相等吗？", "如果券费≠预算，能卖几件？",
                     "券费和预算不能相等，撤回这条要求", "券费 != 预算，这项要求作废"):
            self.assertIsNone(backup_limits(Request(preference=text)), text)
        self.assertEqual(backup_limits(Request(preference="券费和预算必须相等"))[2], {"full"})

    def test_replay_preserves_previous_choice_but_new_confirmation_rechecks_it(self):
        old = dict(mode="offline", name="", calls=[], preference_control=42, backup_control=16)
        s = self.meeting("dynamic")
        terms = dict(quantity=400, preference="利润优先，券费和预算不能相等")
        s.step(dict(kind="conditions", value=terms), ReplyTape(None, old))
        s.step(dict(kind="choose", value="profit"), ReplyTape(None, old))
        self.assertEqual(s.selected["spend"], 900000)
        with self.assertRaisesRegex(ValueError, "余额"):
            s.step(dict(kind="finish"), ReplyTape(Model()))
        s.step(dict(kind="finish"), ReplyTape(None, old))
        self.assertTrue(s.trace.index[s.last]["data"]["approved"])
        self.replay(s)


if __name__ == "__main__":
    unittest.main()
