"""Product association, money, missing information and offline regressions."""

import json
import unittest
from pathlib import Path

from promotion.grounding import (
    check_summary,
    matches_price_rows,
    missing_results,
    uncited_results,
)

from .audit_results import SUITES
from .compare import inputs
from .followup import classify, when_unavailable


def offline_report():
    report = {}
    for name in SUITES:
        before = after = wrong = regressed = 0
        cases = list(inputs(Path(__file__).with_name(name + ".txt")))
        for expected, q in cases:
            decision = classify(q, None)
            old = decision["role"]
            new = when_unavailable(q, decision)["role"]
            before += old == expected
            after += new == expected
            wrong += new not in (expected, "clarify")
            regressed += old == expected != new
        report[name] = {
            "total": len(cases),
            "before": before,
            "after": after,
            "wrong_role": wrong,
            "regressions": regressed,
        }
    return report


class NumberedCases(unittest.TestCase):
    def test_confusable_products(self):
        data = {
            "region": "华东",
            "rows": {
                "P00043": {"available": 201, "fact_id": "r1"},
                "P00044": {"available": 200, "fact_id": "r2"},
                "P": {"available": 43201, "fact_id": "r3"},
            },
        }
        text = "华东，P00043可售201件；P00044可售200件"
        self.assertTrue(check_summary(text, data))
        self.assertEqual(uncited_results(text, data, ["r2"]), ["r1"])
        self.assertEqual(missing_results(text, data), ["P"])
        self.assertTrue(check_summary("P00043和P00044分别可售201件和200件", data))
        for msg in [
            "P00043201件",
            "P00043可售200件",
            "P00044库存待核实",
            "P000430可售201件",
            "P00043和P00044分别可售200件和201件",
            "P00043可售201件；P00044可售201件",
            "P00043可售201件；P00045可售201件",
            "华南，P00043可售201件",
        ]:
            self.assertFalse(check_summary(msg, data), msg)
        self.assertTrue(
            check_summary(
                "A123456件", {"region": "华东", "rows": {"A": {"available": 123456}}}
            )
        )

    def test_zero_is_not_missing(self):
        out = {
            "region": "华东",
            "rows": {
                "P00011": {"available": None, "fact_id": "r1"},
                "P00012": {"available": 0, "fact_id": "r2"},
            },
        }
        ok = "P00011库存待核实；P00012可售0件"
        self.assertTrue(check_summary(ok, out))
        self.assertEqual(missing_results(ok, out), [])
        self.assertFalse(check_summary("P00011可售0件", out))
        self.assertFalse(check_summary("P00012库存待核实", out))

    def test_margin_by_reference(self):
        out = {
            "coupon": 3500,
            "min_margin": 1500,
            "rows": {
                "P00001": {"margin": 1500, "eligible": True, "fact_id": "r1"},
                "P00002": {"margin": 1499, "eligible": False, "fact_id": "r2"},
                "P00003": {"margin": 0, "eligible": False, "fact_id": "r3"},
            },
        }
        good = [
            "P00001利润15元，达标",
            "P00002利润14.99元，不达标",
            "P00003利润0元，不达标",
        ]
        self.assertTrue(matches_price_rows(good, out))
        self.assertFalse(matches_price_rows(good[::-1], out))
        self.assertEqual(uncited_results("；".join(good), out, ["r1", "r2"]), ["r3"])
        for x in [
            "P00001利润15.01元，达标",
            "P00001利润15元，不达标",
            "P00001利润15元",
            "P00001利润15元，达标；P00002利润14.99元，不达标",
        ]:
            self.assertFalse(matches_price_rows([x, *good[1:]], out))

    def test_conservative_without_weights(self):
        stats = offline_report()
        for row in stats.values():
            self.assertEqual(row["wrong_role"], 0)
            self.assertEqual(row["regressions"], 0)
            self.assertGreater(row["after"], row["before"])
        for q in (
            "下调多少？",
            "能用吗？",
            "这批货送给客户好吗？",
            "它的价格和库存是多少？",
        ):
            self.assertEqual(when_unavailable(q, classify(q, None))["role"], "clarify")
        q = "最多还可以降几块？"
        self.assertEqual(when_unavailable(q, classify(q, None))["role"], "price")
        d = {"via": "qwen", "role": "clarify"}
        self.assertEqual(when_unavailable(q, d), d)


if __name__ == "__main__":
    print(json.dumps(offline_report(), ensure_ascii=False, indent=2))
