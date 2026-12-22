"""Check budget alternatives and single outages against all integer allocations."""

import itertools
import random
import unittest
from types import SimpleNamespace

from promotion.portfolio import Request, recovery_paths, outage_review, solve


class AlternativeTest(unittest.TestCase):
    def test_integer_alternatives(self):
        rng = random.Random(950013)
        blocked = tie = success = outages = paths = 0
        for case in range(1300):
            keys = "ABCDEFGH"[: rng.randint(2, 8)]
            req = Request(
                quantity=rng.randint(1, 12),
                coupon=rng.randint(0, 10),
                extra=rng.randint(0, 10),
                slots=rng.randint(1, len(keys)),
                budget=rng.randint(0, 140),
                floor=2,
            )
            rows = {
                k: dict(
                    free=rng.choice([None, 0, 1, 2, 3]),
                    margin=rng.randint(1, 5),
                    coupon=req.discount(k),
                )
                for k in keys
            }
            # In the last 100 cases, B makes it possible to hold the slot count
            # fixed, or an additional slot can eliminate the extra subsidy.
            if case >= 1200:
                keys = "ABCD"
                q = rng.randint(1, 3)
                req = Request(
                    quantity=q * 3,
                    slots=2,
                    coupon=5,
                    extra=rng.randint(1, 10),
                    floor=2,
                    budget=q * 15,
                )
                rows = {
                    k: dict(free=(2 * q if k == "B" else q), margin=3, coupon=req.discount(k))
                    for k in keys
                }
            cat = SimpleNamespace(priority=keys, products={}, stock={})
            for k, r in rows.items():
                r["eligible"] = r["margin"] >= 2
                cat.products[k] = dict(price=r["coupon"] + r["margin"] + 10, cost=9, fee=1)
                if r["free"] is not None:
                    cat.stock[(k, req.region)] = dict(on_hand=r["free"], safety=0, reserved=0)
            valid = []
            for vector in itertools.product(
                *(range(1 + ((r["free"] or 0) if r["eligible"] else 0)) for r in rows.values())
            ):
                n = sum(vector)
                if n > req.quantity:
                    continue
                c = req.coupon * n + vector[1] * req.extra
                g = sum(x * r["margin"] for x, r in zip(vector, rows.values()))
                used = [k for x, k in zip(vector, keys) if x]
                valid.append((n, c, g, used))
            goal = rng.choice(["profit", "balance", "saving"])
            plan = solve(req, rows, goal)
            if not plan:
                blocked += 1
                required = {}
                for n, c, g, used in valid:
                    if n != req.quantity:
                        continue
                    t = max(req.slots, len(used))
                    required[t] = min(required.get(t, 10**12), max(0, c - req.budget))
                want = [
                    (t, c)
                    for t, c in sorted(required.items())
                    if not any(x < t and y <= c for x, y in required.items())
                ]
                actual = recovery_paths(cat, req, rows)
                self.assertEqual(want, [(a['slots'], a['increase']) for a in actual], case)
                paths += len(want)
                tie += len(want) > 1
            else:
                success += 1
                for a in outage_review(cat, req, rows, plan):
                    outages += 1
                    n, g, negative = max(
                        (n, g, -c)
                        for n, c, g, used in valid
                        if c <= req.budget and len(used) <= req.slots and a["sku"] not in used
                    )
                    self.assertEqual(a["capacity_without"], n, case)
                    self.assertEqual(a["backup"] is None, n == 0, case)
                    if n:
                        self.assertEqual((g, negative), (a["backup"]["profit"], -a["backup"]["spend"]), case)
        self.assertEqual(blocked + success, 1300)
        self.assertGreaterEqual(tie, 100)
        self.assertGreaterEqual(paths, 200)
        self.assertGreater(outages, 0)
