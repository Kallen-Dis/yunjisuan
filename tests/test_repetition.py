"""Repeated messages may save turns, never substitute for a different check."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from promotion.audit import audit, AuditError
from promotion.data import Catalog
from promotion.engine import Session
from promotion.model import Model
from promotion.repetition import measure
from promotion.scenarios import CASES, SOUTH, UP, message, update
from promotion.score import score
from promotion.trials import run


def start():
    c = Catalog()
    s = Session(c, c.defaults, Model(), "reuse", 20)
    s.start()
    return s


class RepeatTests(unittest.TestCase):
    def test_minimum_budget(self):
        for strategy, minimum in (("dynamic", 9), ("reuse", 7), ("round-robin", 12)):
            for budget in range(6, 14):
                s, result = measure(strategy, Model(), budget)
                self.assertEqual(result["passed"], budget >= minimum, (strategy, budget, result))
                self.assertEqual(s.finish()["sku"], "B" if budget >= minimum else None)

    def test_mixed_message_only_checks_new_claims(self):
        s = start()
        s.apply_event(message("A 有500件"))
        first, = s.corrections
        s.apply_event(message("A库存500件，B利润21元，C库存500件，A限量500件"))
        event = s.trace.index[s.last_event]
        self.assertEqual(event["data"]["prior_checks"], [first, None, None, None])
        self.assertEqual(event["refs"], [first])
        self.assertEqual(len(s.corrections), 4)
        self.assertEqual(s.turn, 8)
        self.assertEqual(s.finish()["sku"], "A")
        rows = deepcopy(s.trace.records)
        corrupt = rows[event["seq"] - 1]
        corrupt["data"]["prior_checks"] = [None, None, first, None]
        with self.assertRaisesRegex(AuditError, "商品"):
            audit(rows)

    def test_region_change_reopens_stock_check(self):
        s = start()
        event = message("A 有300件")
        s.apply_event(event)
        first, = s.corrections
        s.apply_event(UP)
        before = s.turn
        s.apply_event(event)
        self.assertEqual(before, s.turn)
        s.apply_event(SOUTH)
        s.apply_event(event)
        current, = s.corrections
        self.assertNotEqual(current, first)
        self.assertEqual(s.trace.index[current]["data"]["verified"], 120)
        self.assertEqual(s.trace.index[current]["data"]["status"], "rejected")
        s.finish()
        rows = deepcopy(s.trace.records)
        stale = rows[s.trace.index[s.last_event]["seq"] - 1]
        stale["data"]["prior_checks"] = [first]
        stale["refs"] = [first]
        with self.assertRaisesRegex(AuditError, "失效"):
            audit(rows)

    def test_new_coupon_can_make_previous_error_true(self):
        s = start()
        event = message("B 利润21元")
        s.apply_event(event)
        first, = s.corrections
        self.assertEqual(s.trace.index[first]["data"]["status"], "rejected")
        s.apply_event(UP)
        s.apply_event(event)
        second, = s.corrections
        self.assertEqual(s.trace.index[second]["data"]["status"], "verified")
        self.assertEqual(s.finish()["sku"], "B")

    def test_repetition_does_not_confirm_missing_stock_or_override_user(self):
        s = start()
        event = message("E有999件，B限量150件")
        s.apply_event(event)
        s.apply_event(update(quantity=210))
        ids = s.current_ids()
        for _ in range(20):
            s.apply_event(event)
        self.assertEqual(s.current_ids(), ids)
        self.assertEqual(s.turn, 6)
        final = s.finish()
        self.assertIn("E", final["pending_skus"])
        self.assertEqual(final["limit_reviews"][0]["status"], "different_limit")
        self.assertEqual(final["quantity"], 210)

    def test_fallback_cost_is_not_dropped_or_invented(self):
        for usage, expected in [({"prompt_tokens": 17, "completion_tokens": 5}, 132), ({}, None)]:
            response = {"choices": [{"message": {"content": "invalid"}}], "usage": usage}
            with patch.object(Model, "request", return_value=response):
                s = run(CASES["R01"], "reuse", Model("http://model.invalid", "mock"))
            index = dict(case="R01", strategy="reuse", trace=s.trace.run_id + "/trace.jsonl",
                         final=s.final_id, **s.metrics())
            result = score(index, s.trace.records)
            self.assertTrue(result["passed"])
            self.assertEqual(result["failed_model_calls"], 6)
            self.assertEqual(result["total_tokens"], expected)
            self.assertEqual(result["usage_complete"], bool(usage))
            with self.assertRaises(AuditError):
                score(dict(index, failed_model_calls=0), s.trace.records)
