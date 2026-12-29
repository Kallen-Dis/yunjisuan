"""Compare single-outage results with an independent integer allocation search."""
from copy import deepcopy
from itertools import product
import unittest

from promotion.data import Catalog
from promotion.portfolio import Request, outage_review, preference_call


def supply(req, caps):
    # SIM-001: price less purchase cost and fee, before either voucher.
    rows = {}
    for sku, n, net in zip("ABCDE", (*caps, None), (4100, 5600, 5700, 3500, 7100)):
        discount = req.coupon + (req.extra if sku == "B" else 0)
        rows[sku] = dict(free=n, margin=net - discount, coupon=discount,
                         eligible=net - discount >= req.floor)
    return rows


def plans(cat, req, caps, allowed):
    # Do not call the production parser, solver, scoring or price functions.
    for counts in product(*(range(n + 1) for n in caps)):
        units = {k: n for k, n in zip("ABCD", counts) if n}
        quantity = sum(counts)
        if not quantity or quantity > req.quantity or len(units) > req.slots:
            continue
        spend = quantity * req.coupon + counts[1] * req.extra
        if spend > req.budget or not allowed(units, spend, req):
            continue
        profit = 0
        for k, n in units.items():
            item = cat.products[k]
            paid = item["price"] - req.coupon - (req.extra if k == "B" else 0)
            margin = paid - item["cost"] - item["fee"]
            if paid <= 0 or margin < req.floor:
                break
            profit += n * margin
        else:
            yield dict(units=units, quantity=quantity, peak=max(counts), spend=spend, profit=profit)


class OutageRankingTests(unittest.TestCase):
    def setUp(self):
        self.cat = Catalog()

    def test_c_outage(self):
        for note, goal, expected, spend, profit in (
            ("", "profit", dict(A=300, B=100), 9000, 8900),
            ("", "saving", dict(A=300, D=100), 8000, 7800),
            ("", "balance", dict(A=150, B=100, D=150), 9000, 8000),
            ("禁止超过两款", "saving", dict(A=300, D=100), 8000, 7800),
            ("必须选三款", "balance", dict(A=150, B=100, D=150), 9000, 8000),
            ("两种券不能同时用", "balance", dict(A=200, D=200), 8000, 7200),
            ("必须用完预算", "profit", dict(A=300, B=100), 9000, 8900),
        ):
            req = Request(held_sku="B", hold=32, preference=note)
            rows = supply(req, (300, 178, 110, 250))
            selected = dict(units={"profit": dict(A=190, B=100, C=110),
                                   "saving": dict(A=290, C=110),
                                   "balance": dict(A=145, C=110, D=145)}[goal])
            before = deepcopy((rows, selected))
            cases = outage_review(self.cat, req, rows, selected, goal=goal)
            if goal == "profit":
                self.assertEqual(cases, outage_review(self.cat, req, rows, selected))
            plan = next(case["backup"] for case in cases if case["sku"] == "C")
            self.assertEqual((plan["units"], plan["spend"], plan["profit"]),
                             (expected, spend * 100, profit * 100), (note, goal))
            self.assertEqual((rows, selected), before)

    def test_enumerate_all_small_allocations(self):
        ranking = {
            "profit": (("profit", max), ("spend", min)),
            "saving": (("spend", min), ("profit", max)),
            "balance": (("peak", min), ("profit", max), ("spend", min)),
        }
        constraints = {
            "": lambda u, s, q: True,
            "必须选三款": lambda u, s, q: len(u) == 3,
            "禁止超过两款": lambda u, s, q: len(u) <= 2,
            "不能选1款、3款": lambda u, s, q: len(u) == 2,
            "至少两款，券费不能用完": lambda u, s, q: len(u) >= 2 and s < q.budget,
            "必须用完预算": lambda u, s, q: s == q.budget,
            "只能选两款且必须用完预算": lambda u, s, q: len(u) == 2 and s == q.budget,
            "两种券不能同时用": lambda u, s, q: not (q.coupon and q.extra and "B" in u),
            "不发通用券": lambda u, s, q: q.coupon == 0,
            "不发追加券": lambda u, s, q: not (q.extra and "B" in u),
            "不发券": lambda u, s, q: s == 0,
            "每件优惠金额相同": lambda u, s, q: not (len(u) > 1 and q.extra and "B" in u),
        }
        # Cover exact spend, strict caps, zero face values, a tight floor, and
        # recount quantities lower than the snapshot. E has no stock record.
        for note, allowed in constraints.items():
            seen = set()
            for base, extra, budget, floor in (
                (2000, 1000, 12000, 1500), (2000, 1000, 10001, 1500),
                (2000, 0, 10000, 1501), (0, 1000, 2000, 1500), (0, 0, 0, 1500),
            ):
                req = Request(quantity=5, preference=note, coupon=base, extra=extra, budget=budget, floor=floor)
                caps = (3, 2, 2, 1)
                rows = supply(req, caps)
                candidates = list(plans(self.cat, req, caps, allowed))
                selected = next((p for p in candidates if p["quantity"] == req.quantity), None)
                if selected is None:
                    continue
                for goal, criteria in ranking.items():
                    for case in outage_review(self.cat, req, rows, selected, goal=goal):
                        seen.add(goal)
                        sku = case["sku"]
                        choices = [p for p in candidates if sku not in p["units"]]
                        for field, order in (("quantity", max), *criteria):
                            if choices:
                                value = order(p[field] for p in choices)
                                choices = [p for p in choices if p[field] == value]
                        if choices:
                            fewest = min(len(p["units"]) for p in choices)
                            choices = [p for p in choices if len(p["units"]) == fewest]
                            self.assertIn(case["backup"], choices, (req, goal, sku))
                            self.assertEqual(case["capacity_without"], choices[0]["quantity"])
                        else:
                            self.assertIsNone(case["backup"])
                            self.assertEqual(case["capacity_without"], 0)
            self.assertEqual(seen, set(ranking), note)

    def test_preference_token_limit(self):
        class Reply:
            mode = "local-llm"
            name = "test"

            def request(self, payload):
                return dict(choices=[dict(message=dict(content="利润"))],
                            usage=dict(prompt_tokens=70, completion_tokens=payload["max_tokens"] + delta))

        for delta in (-1, 0, 1):
            decision = preference_call(Request(preference="利润最高"), Reply())
            if delta > 0:
                self.assertEqual((decision["route"], decision["goal"]), ("unavailable", None))
            else:
                self.assertEqual(decision["goal"], "profit")
