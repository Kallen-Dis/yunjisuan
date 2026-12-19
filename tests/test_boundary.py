import unittest

from promotion.boundary import run_case
from promotion.data import Catalog
from promotion.engine import STRATEGIES
from promotion.model import Model


class BoundaryTests(unittest.TestCase):
    def test_sequential_changes_do_not_reuse_obsolete_evidence(self):
        for strategy, turns in zip(STRATEGIES, (9, 12)):
            with self.subTest(strategy=strategy):
                session, report = run_case("X01", strategy, Catalog(), Model())
                self.assertTrue(report["passed"], report["checks"])
                self.assertEqual(report["turns"], turns)
                self.assertEqual(report["model_calls"], 0)
                self.assertEqual(session.trace.index[report["final_record"]]["data"]["constraints"]["region"], "华南")

    def test_exhausted_budget_cannot_release_the_draft(self):
        for strategy in STRATEGIES:
            with self.subTest(strategy=strategy):
                session, report = run_case("X02", strategy, Catalog(), Model())
                self.assertTrue(report["passed"], report["checks"])
                self.assertEqual(report["turns"], 3)
                final = session.trace.index[report["final_record"]]["data"]
                self.assertEqual(final["finish_reason"], "turn_budget_exhausted")
                self.assertEqual(set(final["artifact_ids"]), {"inventory"})
