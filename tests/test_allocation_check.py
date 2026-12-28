"""Check the independent bounds against enumeration, including wrong feasible plans."""
from dataclasses import replace
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from promotion.allocation_check import inspect_allocation
from promotion.allocation_study import run
from promotion.data import Catalog
from promotion.portfolio import Request, evaluate
from promotion.web import Model


class AllocationCheckTests(TestCase):
    def test_wrong_feasible_objectives(self):
        cat = Catalog()
        q = Request()
        result = evaluate(cat, Model(), {})
        options = result["options"]
        for goal, wrong in [("profit","saving"), ("saving","profit"), ("balance","profit")]:
            with self.subTest(goal=goal), self.assertRaises(ValueError):
                inspect_allocation(cat, q, {**options, goal:options[wrong]}, [])
        with self.assertRaises(ValueError):
            inspect_allocation(cat, q, {}, [])
        with self.assertRaises(ValueError):
            inspect_allocation(cat, q, options, [], counts={"B":{"count":99}})
        with self.assertRaises(ValueError):
            inspect_allocation(cat, q, options, [], pending={"C"})

    def test_recovery_must_be_minimal(self):
        cat = Catalog()
        paths = evaluate(cat, Model(), dict(budget=799999))["adjustments"]
        q = replace(Request(), budget=799999)
        self.assertEqual(paths[0]["increase"], 1)
        for bad in ([], [dict(paths[0], increase=2)]):
            with self.assertRaises(ValueError):
                inspect_allocation(cat, q, {}, bad)

    def test_wrong_capacity_is_blocked(self):
        with patch("promotion.portfolio.maximum", return_value=398):
            with self.assertRaisesRegex(ValueError, "可供件数"):
                evaluate(Catalog(), Model(), dict(budget=799999))

    def test_repeated_changes(self):
        with TemporaryDirectory() as d:
            for mode in ("dynamic", "round-robin"):
                result = run(Path(d) / mode, Model(), mode)
                self.assertTrue(all(result["checks"].values()), result)

    def test_small_catalog_exhaustive(self):
        cat = Catalog()
        skus = ("A", "B", "C", "D")
        for k, qty in zip(skus, (3, 2, 4, 2)):
            row = cat.stock[k, "华东"]
            row["on_hand"] = qty + row["reserved"] + row["safety"]
        # Enumerate every allocation, without calling either optimization routine.
        for coupon, extra, slots in product((0, 2000), (0, 517, 2101), (1, 2, 3)):
            for budget in (0, 6 * coupon - 1 if coupon else 516, 6 * coupon + 517):
                data = dict(quantity=6, slots=slots, coupon=coupon, budget=budget, extra=extra)
                feasible = []
                for a, b, c, d in product(range(4), range(3), range(5), range(3)):
                    amounts = a,b,c,d
                    if sum(x>0 for x in amounts)>slots or sum(amounts)>6:
                        continue
                    spend = coupon*sum(amounts)+b*extra
                    if spend>budget or (b and 5600-coupon-extra<1500):
                        continue
                    feasible.append((sum(amounts), 4100*a+5600*b+5700*c+3500*d-spend,
                                     spend, max(amounts)))
                # Use in-memory rows, leaving source-file protection in place in live use.
                with patch.object(cat, "check_source"):
                    result = evaluate(cat, Model(), data)
                self.assertEqual(result["maximum"], max(x[0] for x in feasible), data)
                exact = [v for v in feasible if v[0]==6]
                self.assertEqual(bool(result["options"]), bool(exact))
                if exact:
                    o = result["options"]
                    self.assertEqual(o["profit"]["profit"], max(x[1] for x in exact))
                    self.assertEqual(o["saving"]["spend"], min(x[2] for x in exact))
                    self.assertEqual(o["balance"]["peak"], min(x[3] for x in exact))
