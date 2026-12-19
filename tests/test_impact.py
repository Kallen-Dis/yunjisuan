"""Check every simulated option against a fresh three-role session."""
from copy import deepcopy
from itertools import product
from pathlib import Path
import unittest

from promotion.audit import audit, AuditError
from promotion.data import Catalog
from promotion.engine import Session
from promotion.impact import latest_change
from promotion.model import Model
from promotion.scenarios import message, update
from promotion.score import read


ROOT = Path(__file__).resolve().parents[1] / "evidence" / "scheduling" / "impact"


def start(strategy="reuse", budget=15, **params):
    catalog = Catalog()
    s = Session(catalog, catalog.defaults.update(params, catalog.regions), Model(), strategy, budget)
    s.start()
    return s


def business_rows(s):
    rows = s.artifacts["pricing"].output["rows"]
    return {sku: {k: v for k, v in row.items() if k != "fact_id"} for sku, row in rows.items()}


class ImpactTests(unittest.TestCase):
    def test_repricing_grid(self):
        for coupon in (0, 2000, 3500, 4101, 9900, 14900):
            s = start(coupon=coupon)
            prior = deepcopy(s.artifacts["pricing"].output)
            for n, floor in enumerate((0, 1, 1499, 1500, 1501, 2100, 2101, 3600, 3601, 10000), 1):
                s.apply_event(update(min_margin=floor))
                control = start("dynamic", coupon=coupon, min_margin=floor)
                self.assertEqual(s.turn, 3 + n)
                self.assertEqual(business_rows(s), business_rows(control))
                for field in ("sku", "status", "alternative", "candidates", "pending_skus"):
                    self.assertEqual(s.artifacts["planner"].output.get(field),
                                     control.artifacts["planner"].output.get(field))
                self.assertEqual(s.trace.index[s.draft_artifacts["pricing"]]["data"]["output"], prior)
            s.finish()

    def test_boundary_and_budget(self):
        for mode, minimum in (("reuse", 5), ("dynamic", 7), ("round-robin", 9)):
            for budget in (minimum - 1, minimum):
                s = start(mode, budget)
                s.apply_event(update(min_margin=2101))
                self.assertEqual(s.artifacts["pricing"].output["rows"]["A"]["max_coupon"], 1999)
                s.apply_event(update(min_margin=2100))
                final = s.finish()
                if budget == minimum:
                    self.assertEqual(final["sku"], "A")
                    self.assertEqual(s.artifacts["pricing"].output["rows"]["A"]["max_coupon"], 2000)
                else:
                    self.assertEqual(final["reason"], "turn_budget_exhausted")
                    self.assertIsNone(latest_change(s.trace.records))

    def test_joint_change_and_prior_claim(self):
        s = start()
        s.apply_event(message("B利润32元"))
        s.apply_event(update(coupon=2400, min_margin=1800))
        self.assertEqual(s.finish()["sku"], "B")
        self.assertFalse(any(r["kind"] == "reuse" for r in s.trace.records))
        original = deepcopy(s.trace.records)
        report = latest_change(s.trace.records)
        self.assertEqual(report["minimal"], [["coupon", "min_margin"]])
        self.assertEqual([r["sku"] for r in report["cases"]], ["A", "A", "A", "B"])
        item, = report["comparisons"]
        self.assertEqual((item["claimed"], item["was"], item["now"]), (3200, 3600, 3200))
        self.assertEqual(s.trace.index[item["resolution"]]["data"]["status"], "rejected")
        self.assertEqual(s.trace.index[item["proof"]]["data"]["value"]["margin"], 3200)
        self.assertNotIn("correction", s.finish()["judgments"])
        self.assertEqual(s.trace.records, original)

    def test_all_combinations_against_new_runs(self):
        for quantity, coupon, floor in product((110, 151, 301), (2400, 3500, 9900), (0, 1800, 3700)):
            s = start()
            s.apply_event(update(region="华南", quantity=quantity, coupon=coupon, min_margin=floor))
            s.finish()
            report = latest_change(s.trace.records)
            self.assertEqual(len(report["cases"]), 16)
            outcomes = {}
            for case in report["cases"]:
                subset = frozenset(case["fields"])
                params = {k: report["after"][k] for k in subset}
                actual = start("dynamic", **params).finish()["sku"]
                self.assertEqual(actual, case["sku"], params)
                outcomes[subset] = actual
            target = s.finish()["sku"]
            matches = [group for group, winner in outcomes.items() if winner == target]
            minimal = {group for group in matches if group and not any(other < group for other in matches)}
            self.assertEqual(minimal, set(map(frozenset, report["minimal"])))

    def test_margin_claim_survives_only_floor_change(self):
        for amount, verdict in ((36, "verified"), (21, "rejected")):
            s = start(budget=7)
            claim = message(f"B利润{amount}元")
            s.apply_event(claim)
            original, = s.corrections
            s.apply_event(update(min_margin=2101))
            event = s.trace.index[s.last_event]
            self.assertEqual(event["refs"], [original])
            self.assertEqual(s.trace.index[original]["data"]["status"], verdict)
            s.apply_event(claim)
            self.assertEqual(s.turn, 6)
            self.assertEqual(s.finish()["sku"], "B")
            rows = deepcopy(s.trace.records)
            rows[event["seq"]-1]["data"]["changes"]["coupon"] = 3500
            with self.assertRaisesRegex(AuditError, "利润金额核查"):
                audit(rows)

    def test_claim_preserved_when_unrelated_scope_changes(self):
        s = start()
        s.apply_event(message("A有300件，B利润36元"))
        stock, margin = s.corrections
        s.apply_event(update(min_margin=3700, region="华南"))
        self.assertEqual(list(s.corrections), [margin])
        self.assertFalse(s.artifacts["pricing"].output["rows"]["B"]["eligible"])
        s.apply_event(message("A有300件，B利润36元"))
        self.assertEqual(s.trace.index[s.last_event]["data"]["prior_checks"], [None, margin])
        self.assertNotIn(stock, s.corrections)
        s.apply_event(update(coupon=3500))
        self.assertNotIn(margin, s.corrections)
        s.finish()

    def test_floor_proof(self):
        s = start()
        s.apply_event(update(min_margin=2101))
        s.finish()
        for key in ("operation", "from"):
            rows = deepcopy(s.trace.records)
            reuse = next(r for r in rows if r["kind"] == "reuse")
            reuse["data"][key] = "incorrect"
            with self.assertRaises(AuditError):
                audit(rows)
        rows = deepcopy(s.trace.records)
        price = next(r for r in rows if r["id"] == s.current_ids()["pricing"])
        price["data"]["output"]["rows"]["A"]["eligible"] = True
        with self.assertRaises(AuditError):
            audit(rows)

    def test_preserved_claim_logs(self):
        old = read(ROOT / "before/ef58723dfef9/trace.jsonl")
        new = read(ROOT / "after/3774659be848/trace.jsonl")
        def events(rows):
            audit(rows)
            return [{k: v for k, v in r["data"].items() if k not in ("prior_checks", "retained_margins")}
                    for r in rows if r["kind"] == "event"]
        self.assertEqual(events(old), events(new))
        self.assertEqual(old[-1]["data"]["finish_reason"], "turn_budget_exhausted")
        self.assertEqual(new[-1]["data"]["sku"], "B")
        self.assertEqual([sum(r["kind"] == "dispatch" for r in rows) for rows in (old, new)], [8, 6])

    def test_separate_sufficient_changes(self):
        s = start()
        s.apply_event(update(coupon=3500, min_margin=2100 + 1))
        # Each edit alone selects B, but together they eliminate B as well.
        s.finish()
        report = latest_change(s.trace.records)
        self.assertEqual([r["sku"] for r in report["cases"]], ["A", "B", "B", None])
        self.assertEqual(report["minimal"], [["coupon", "min_margin"]])
        s = start()
        s.apply_event(update(coupon=2700, min_margin=2200))
        self.assertEqual(latest_change(s.trace.records)["minimal"], [["coupon"], ["min_margin"]])

    def test_real_logs(self):
        for folder, path, expected, calls, tokens, failures in [
            ("before", "7a65d6aca0c6", "ABA", 7, (1565, 563), 3),
            ("after", "6a4f0f3d406c", "ABA", 5, (1060, 417), 3),
            ("joint", "4c295930e34b", "AAB", 7, (1481, 573), 5),
        ]:
            rows = read(ROOT / folder / path / "trace.jsonl")
            plans = audit(rows)
            index = {r["id"]: r for r in rows}
            self.assertEqual([index[i]["data"]["output"]["sku"] for i in plans], list(expected))
            actual = [r["data"] for r in rows if r["kind"] == "model_call"]
            self.assertEqual(len(actual), calls)
            self.assertEqual(sum(c["status"] == "failed" for c in actual), failures)
            self.assertEqual(tuple(sum(c[k] for c in actual) for k in ("input_tokens", "output_tokens")), tokens)
            if folder == "before":
                events = [r["data"] for r in rows if r["kind"] == "event"]
            elif folder == "after":
                self.assertEqual(events, [r["data"] for r in rows if r["kind"] == "event"])
            else:
                self.assertEqual(latest_change(rows)["minimal"], [["coupon", "min_margin"]])
