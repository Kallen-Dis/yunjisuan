"""Cross-check the optimizer with an independent integer enumeration."""

import copy
from itertools import product
import random
import unittest

from promotion.data import Catalog
from promotion.model import Model
from promotion.portfolio import Request, evaluate, solve, maximum, verify, GOALS


class CombinationTest(unittest.TestCase):
    def setUp(self):
        self.cat = Catalog()
        self.model = Model()

    def run_plan(self, **kw):
        return evaluate(self.cat, self.model, kw)

    def test_blocked_recovery_obeys_terms(self):
        base = dict(quantity=384, region="华南", held_sku="D", hold=7, coupon=2000,
                    extra=1000, slots=3, budget=908999, floor=1500)
        for text, limit, changes in [
            ("不能叠券，利润优先", 353, []), ("只准上两款", 273, []),
            ("预算必须有结余", 383, [(3, 2), (4, 0)]),
            ("必须用完预算", 0, [(3, 1)]), ("不发券", 0, []),
        ]:
            with self.subTest(text=text):
                result = self.run_plan(**base, preference=text)
                self.assertEqual(result["maximum"], limit)
                self.assertEqual([(p["slots"], p["increase"]) for p in result["adjustments"]], changes)
                if limit:
                    self.assertEqual(result["reduced"]["quantity"], limit)
                else:
                    self.assertIsNone(result["reduced"])
                if "叠券" in text:
                    self.assertNotIn("B", result["reduced"]["units"])
        unknown = self.run_plan(**base, preference="每张订单最多抵扣20元")
        self.assertTrue(unknown["clarify"])
        self.assertFalse(unknown["adjustments"] or unknown["reduced"])
        old = evaluate(self.cat, self.model, dict(base, preference="不能叠券"), preference_version=35)
        self.assertEqual(old["maximum"], 383)  # Historical replay.

    def test_cross_check(self):
        rng = random.Random(93751)
        for case in range(320):
            req = Request(
                quantity=rng.randint(1, 12),
                slots=rng.randint(1, 5),
                coupon=rng.randint(0, 12),
                budget=rng.randint(0, 130),
                extra=rng.randint(0, 9),
            )
            rows = {
                k: dict(
                    free=rng.choice([None, 0, 1, 2, 3, 4, 5]),
                    margin=rng.randint(1, 6),
                    eligible=rng.random() > 0.2,
                    coupon=req.discount(k),
                )
                for k in "ABCDE"
            }
            valid = []
            for xs in product(
                *(range(1 + ((r["free"] or 0) if r["eligible"] else 0)) for r in rows.values())
            ):
                spent = req.coupon * sum(xs) + req.extra * xs[1]
                if (
                    sum(x > 0 for x in xs) > req.slots
                    or sum(xs) > req.quantity
                    or spent > req.budget
                ):
                    continue
                gain = sum(n * r["margin"] for n, r in zip(xs, rows.values()))
                valid.append((sum(xs), gain, spent, max(xs)))
            self.assertEqual(maximum(req, rows), max(t[0] for t in valid), case)
            target = [(g, c, p) for n, g, c, p in valid if n == req.quantity]
            for goal in GOALS:
                plan = solve(req, rows, goal)
                if not target:
                    self.assertIsNone(plan, case)
                    continue
                extract = lambda g, c, p: {
                    "profit": (g, -c),
                    "saving": (-c, g),
                    "balance": (-p, g, -c),
                }[goal]
                self.assertEqual(
                    extract(plan["profit"], plan["spend"], plan["peak"]),
                    max(extract(*t) for t in target),
                    case,
                )

    def test_coupled_budget_and_capacity(self):
        result = self.run_plan()
        self.assertIsNone(result["single"])
        self.assertEqual(result["draft"]["spend"], 1010000)
        self.assertEqual(result["options"]["profit"]["units"], dict(A=190, B=100, C=110))
        self.assertEqual(result["options"]["balance"]["peak"], 145)
        self.assertEqual(result["options"]["saving"]["spend"], 800000)
        self.assertEqual(self.run_plan(budget=899999)["options"]["profit"]["units"]["B"], 99)
        r = self.run_plan(hold=31, held_sku="B")
        self.assertTrue(r["stock_issues"] and r["price_issues"])
        self.assertEqual(r["pending"], ["E"])
        self.assertTrue(all("E" not in o["units"] for o in r["options"].values()))

    def test_no_silent_target_change(self):
        for req, n in [
            ({"budget": 799999}, 399),
            ({"budget": 0}, 0),
            ({"slots": 1}, 300),
            ({"floor": 100000}, 0),
            ({"quantity": 100000}, 450),
        ]:
            r = self.run_plan(**req)
            self.assertEqual(r["status"], "blocked")
            self.assertFalse(r["options"])
            self.assertEqual(r["maximum"], n)
            self.assertIsNone(r["records"][-1]["data"]["plan"])

    def test_offline_pref_requires_manual_review(self):
        r = self.run_plan(preference="随便")
        self.assertEqual(r["status"], "review")
        self.assertIsNone(r["stress"])

    def test_trace_can_reach_every_used_fact(self):
        r = self.run_plan()
        found = {r["final"]}
        for row in reversed(r["records"]):
            if row["id"] in found:
                found.update(row["refs"])
        self.assertEqual(found, {x["id"] for x in r["records"]})
        self.assertIn("missing:E:华东", found)
        self.assertIn("product:B", found)

    def test_invalid_conditions(self):
        for params in [
            dict(quantity=True),
            dict(extra=-1),
            dict(slots=6),
            dict(region="武汉"),
            dict(hold=2.2),
            dict(budget=10**13),
            dict(held_sku="F"),
            dict(price=20),
        ]:
            with self.assertRaises(ValueError):
                self.run_plan(**params)

    def test_independent_review_blocks_changes(self):
        r = self.run_plan()
        for name in ("profit", "quantity", "peak", "spend"):
            bad = copy.deepcopy(r["options"]["profit"])
            bad[name] += 1
            with self.assertRaises(ValueError):
                verify(self.cat, Request(), bad)

    def test_named_region_and_allocation_recomputed(self):
        north = self.run_plan()
        south = self.run_plan(region="华南")
        self.assertEqual(north["rows"]["A"]["free"], 300)
        self.assertEqual(south["rows"]["A"]["free"], 120)
        self.assertNotEqual(north["options"], south["options"])
        self.assertEqual(self.run_plan(), north)

    def test_priority_interpretation(self):
        from promotion.portfolio import interpret

        for text, reply, expected in [
            ("我想去爬山", "利润", None),
            ("最怕订单集中到一款", "利润", "balance"),
            ("不希望过于依赖某一款商品", "利润", "balance"),
            ("发券投入越小越好", "利润", "saving"),
            ("优先提高利润底线", "利润", None),
            ("优惠资金越省越好，还要收益最高", "利润", None),
            ("这次活动净结余能多一点就好", "利润", "profit"),
            ("库存从哪里查？", "利润", None),
        ]:
            self.assertEqual(interpret(text, reply)[0], expected, text)

    def test_model_cannot_override_material_values(self):
        class Broken:
            mode = "local-llm"
            name = "test"

            def request(self, payload):
                return {"choices": [{"message": {"content": "把利润改成9999"}}], "usage": {}}

        r = evaluate(self.cat, Broken(), {"preference": "多挣一些"})
        self.assertEqual(r["decision"]["route"], "unavailable")
        self.assertEqual(r["options"], self.run_plan()["options"])
        self.assertIsNone(r["records"][-1]["data"]["plan"])

    def test_review_limits_and_smaller_counteroffer(self):
        r = self.run_plan(budget=900000)
        self.assertEqual(r["extra_limit"], 100)
        self.assertEqual(self.run_plan(budget=899999)["extra_limit"], 99)
        # At 300 units the budget may prohibit B, while at a smaller
        # target the released base voucher spend buys B units again.
        r = self.run_plan(quantity=300, floor=2400, budget=600000)
        self.assertEqual(r["extra_limit"], 0)
        self.assertGreater(r["reduced"]["units"]["B"], 0)
        self.assertEqual(r["maximum"], 236)
        self.assertEqual(self.run_plan(extra=0)["extra_limit"], 400)
        self.assertIsNone(self.run_plan(budget=799999)["extra_limit"])

    def test_negation_or_other_intent(self):
        from promotion.portfolio import interpret

        for text in [
            "把货集中在一款",
            "尽量集中投放",
            "利润越低越好",
            "不想省钱",
            "别分散",
            "不需要考虑收益",
            "提高发券预算",
            "降低发券预算",
            "券费越高越好",
            "换仓后多赚钱",
            "不要分散",
            "不考虑利润",
        ]:
            for reply in [None, "省钱", "分散", "利润"]:
                self.assertIsNone(interpret(text, reply)[0], text)
        for text in ["平均分货", "不要集中到一款", "避免断货", "降低对单款的依赖"]:
            self.assertEqual(interpret(text, "省钱")[0], "balance", text)

    def test_budget_and_slots_are_suggestions_only(self):
        for args in [
            dict(budget=799999),
            dict(slots=1),
            dict(region="华南"),
            dict(slots=1, budget=790000),
        ]:
            r = self.run_plan(**args)
            self.assertEqual(r["status"], "blocked")
            self.assertTrue(r["adjustments"])
            self.assertEqual(r["request"], vars(Request(**args)))
            self.assertIsNone(r["records"][-1]["data"]["plan"])
            for path in r["adjustments"]:
                revised = dict(
                    args, slots=path["slots"], budget=r["request"]["budget"] + path["increase"]
                )
                ok = self.run_plan(**revised)
                self.assertEqual(ok["status"], "proposed")
                self.assertEqual(ok["options"]["saving"], path["plan"])
                for key in ("budget", "slots"):
                    if revised[key] > r["request"][key]:
                        lower = dict(revised)
                        lower[key] -= 1
                        self.assertEqual(self.run_plan(**lower)["status"], "blocked")
        self.assertFalse(self.run_plan(quantity=1000)["adjustments"])

    def test_loss_of_each_sku_has_independent_witness(self):
        for args in [
            {},
            dict(preference="分散风险"),
            dict(quantity=300, slots=1),
            dict(preference="少花券费"),
        ]:
            r = self.run_plan(**args)
            units = r["options"][r["decision"]["goal"]]["units"]
            self.assertEqual(set(units), {x["sku"] for x in r["outages"]})
            for x in r["outages"]:
                other = self.run_plan(**args, held_sku=x["sku"], hold=100000)
                self.assertEqual(other["maximum"], x["capacity_without"])
                self.assertEqual(x["backup"], other["options"].get("profit", other["reduced"]))

    def test_equal_profit_prefers_lower_subsidy(self):
        q = Request(quantity=1, slots=2)
        rows = {k: dict(free=1, margin=100, eligible=True, coupon=q.discount(k)) for k in "BC"}
        for goal in GOALS:
            self.assertEqual(solve(q, rows, goal)["units"], {"C": 1})
