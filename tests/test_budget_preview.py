"""Compare cost previews and budget-limited alternatives with actual executions."""
from copy import deepcopy
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from promotion.__main__ import interactive_event
from promotion.audit import audit
from promotion.brief import session_review
from promotion.data import Catalog
from promotion.engine import SESSION_STRATEGIES, Session
from promotion.model import Model
from promotion.scenarios import update
from promotion.score import read
from promotion.web import Workspace


ROOT = Path(__file__).resolve().parents[1] / "evidence/scheduling/budget"


def start(strategy="reuse", turns=18):
    c = Catalog()
    s = Session(c, c.defaults, Model(), strategy, turns)
    s.start()
    return s


def affordable(s):
    review = session_review(s, s.current_ids()["planner"])
    return [o for o in review["options"] + review.get("extra_options", [])
            if o["turns"] <= s.max_turns - s.turn]


class BudgetPreviewTests(unittest.TestCase):
    def test_preview_equals_dispatch_including_idle_and_restored_roles(self):
        # 108 schedules, including exact restoration, a floor-only rescreen and no change.
        for strategy, area, n, amount, floor in product(
                SESSION_STRATEGIES, ("华东", "华南"), (200, 211), (2000, 3500, 3501), (1500, 2100, 2101)):
            s = start(strategy)
            s.apply_event(update(region="华南", coupon=3500))
            change = dict(region=area, quantity=n, coupon=amount, min_margin=floor)
            old = deepcopy(s.trace.records)
            predicted = s.preview_update(change)
            self.assertEqual(old, s.trace.records)
            s.apply_event(update(**change))
            records = s.trace.records[len(old):]
            steps = [dict(role=r["data"]["role"], action=r["data"]["action"])
                     for r in records if r["kind"] == "dispatch"]
            restored = {r["data"]["role"]: dict(source=r["data"]["from"],
                        rescreen=r["data"].get("operation") == "rescreen") for r in records if r["kind"] == "reuse"}
            self.assertEqual((predicted["steps"], predicted["reused"]), (steps, restored))
            self.assertEqual(predicted["turns"], len(steps))
            s.finish()
            audit(s.trace.records)

    def test_last_turn_frontier_against_independent_enumeration(self):
        # Gross unit contribution before coupons, known sellable stock, SIM-001.
        margins = dict(A=4100, B=5600, C=5700, D=3500)
        counts = {"华东": [300, 210, 110, 250], "华南": [120, 150, 110, 130]}
        for region, qty, coupon in product(counts, (110, 150, 200, 211, 301), (3501, 4101, 4200, 5000)):
            s = start(turns=10 + int(region == "华南"))
            for amount in (2600, 3500):
                s.apply_event(update(coupon=amount))
            s.apply_event(update(region=region, quantity=qty, coupon=coupon))
            self.assertEqual(s.max_turns - s.turn, 1)
            feasible = {}
            for q, a in product(range(1, qty + 1), (2000, 2600, 3500, coupon)):
                for sku, n in zip(margins, counts[region]):
                    if q <= n and margins[sku] - a >= 1500:
                        feasible[q, a] = sku
                        break
            expected = set()
            if (qty, coupon) not in feasible:
                for (q, a), sku in feasible.items():
                    if (q+1, a) not in feasible and not any(n >= q and v > a for n, v in feasible):
                        expected.add((sku, q, a))
            actual = affordable(s)
            self.assertEqual({(o["sku"], o["quantity"], o["coupon"]) for o in actual}, expected)
            self.assertEqual(len(actual), len(expected))
            for o in actual:
                branch = deepcopy(s)
                branch.apply_event(update(quantity=o["quantity"], coupon=o["coupon"]))
                final = branch.finish()
                self.assertEqual((final["sku"], final["margin"]), (o["sku"], o["margin"]))
                self.assertEqual(branch.turn, branch.max_turns)
                audit(branch.trace.records)

    def test_other_floor_cannot_supply_a_coupon_and_no_extra_choices_after_finish(self):
        s = start(turns=6)
        s.apply_event(update(coupon=5000, min_margin=1501))
        self.assertEqual(affordable(s), [])
        s.finish()
        self.assertNotIn("extra_options", session_review(s, s.current_ids()["planner"]))
        with self.assertRaises(ValueError):
            s.preview_update({"coupon": 2000})

    def test_rejected_edit_preserves_session_and_acceptance_requires_current_version(self):
        s = start(turns=6)
        s.apply_event(update(coupon=5000))
        with TemporaryDirectory() as tmp:
            w = Workspace(s.catalog, s.model, tmp)
            view = w.save(w.chat_view(s))
            key = view["id"]
            w.sessions[key] = s
            old = deepcopy(view)
            proposal = dict(action="coupon", coupon="20.01", last=view["records"][-1]["id"])
            prediction = w.apply(key, proposal, preview=True)
            self.assertEqual((prediction["turns"], prediction["remaining"], prediction["fits"]), (2, 1, False))
            with self.assertRaisesRegex(ValueError, "保留原方案"):
                w.apply(key, proposal)
            with self.assertRaisesRegex(ValueError, "已更新"):
                w.apply(key, dict(proposal, last="stale"), preview=True)
            with self.assertRaises(ValueError):
                w.apply(key, dict(action="finish"), preview=True)
            self.assertEqual(w.view(key), old)
            self.assertEqual(s.trace.records, old["records"])
            accepted = w.apply(key, dict(proposal, coupon="20"))
            self.assertEqual((accepted["remaining"], accepted["output"]["sku"]), (0, "A"))
            saved = w.apply(key, dict(action="finish"))
            audit(saved["records"])

    def test_round_robin_approval_includes_idle_turns(self):
        c = Catalog()
        s = Session(c, c.defaults.update({"region": "华南"}, c.regions), Model(), "round-robin", 4)
        s.start()
        before = deepcopy(s.trace.records)
        with self.assertRaisesRegex(ValueError, "剩余回合不足"):
            s.apply_event(dict(type="approve_limit", plan_id=s.current_ids()["planner"], sku="B", quantity=150))
        self.assertEqual(s.trace.records, before)

    def test_cli_combines_changes_in_one_approved_event(self):
        for invalid in ("/set coupon 20 coupon 35", "/set coupon 20 quantity", "/set region 华南 sku A"):
            with self.assertRaises(ValueError):
                interactive_event(invalid)
        s = start(turns=6)
        s.apply_event(interactive_event("/set quantity 301 coupon 50"))
        event = interactive_event("/set quantity 300 coupon 20")
        self.assertTrue(s.preview_update(event["changes"])["fits"])
        s.apply_event(event)
        self.assertEqual(s.finish()["quantity"], 300)
        self.assertEqual(s.turn, 6)
        audit(s.trace.records)

    def test_before_and_after_share_the_same_decision_point(self):
        for prefix in ("", "model-"):
            old, new = [read(ROOT / (prefix+side) / "results.jsonl") for side in ("before", "after")]
            self.assertEqual(len(old), 1 if prefix else 4)
            self.assertEqual(len(old), len(new))
            for prior, current in zip(old, new):
                for field in ("case", "budget", "request", "history"):
                    self.assertEqual(prior[field], current[field])
                s = start(turns=current["budget"])
                for coupon in current["history"]:
                    s.apply_event(update(coupon=coupon))
                n, amount = current["request"]
                s.apply_event(update(quantity=n, coupon=amount))
                expected_choices = affordable(s)
                if prefix:
                    saved = read(ROOT / "model-after" / current["trace"])
                    original = next(r["id"] for r in saved if r["kind"] == "artifact"
                                    and r["data"]["role"] == "pricing")
                    self.assertEqual(len(expected_choices), 1)
                    expected_choices[0]["pricing_source"] = original
                self.assertEqual(current["choices"], expected_choices)
                prefixes = []
                for side, record in (("before", prior), ("after", current)):
                    rows = read(ROOT / (prefix+side) / record["trace"])
                    audit(rows)
                    meta, = [r["data"] for r in rows if r["kind"] == "session"]
                    self.assertEqual(meta["max_turns"], current["budget"])
                    self.assertEqual(meta["strategy"], "reuse")
                    for k, v in record["final"].items():
                        self.assertEqual(rows[-1]["data"].get(k), v)
                    calls = [r["data"] for r in rows if r["kind"] == "model_call"]
                    self.assertEqual(len(calls), record["model_calls"])
                    self.assertTrue(all(c["status"] == "ok" for c in calls))
                    self.assertEqual(record["total_tokens"], sum(c["input_tokens"] + c["output_tokens"]
                                                                   for c in calls) if calls else None)
                    events = [r for r in rows if r["kind"] == "event"]
                    anchor = events[1+len(record["history"])]
                    self.assertEqual(anchor["data"]["changes"].get("quantity", 200), n)
                    self.assertEqual(anchor["data"]["changes"]["coupon"], amount)
                    end = next(i for i, r in enumerate(rows) if i >= anchor["seq"] and r["kind"] in ("event", "final"))
                    meta.pop("run_id")
                    prefixes.append(rows[:end])
                    choice = max(record["choices"], key=lambda o: (o["quantity"], o["coupon"]), default=None)
                    self.assertEqual(choice, record["selected"])
                    if choice:
                        for k in ("sku", "quantity", "coupon", "margin"):
                            self.assertEqual(record["final"][k], choice[k])
                self.assertEqual(*prefixes)
