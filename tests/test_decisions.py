"""Simulate policy changes and check proposed tradeoffs against a fresh planner."""
from copy import deepcopy
from itertools import product
from pathlib import Path
import json
from tempfile import TemporaryDirectory
import unittest

from promotion.audit import audit, AuditError
from promotion.brief import explain
from promotion.data import Catalog, read_json
from promotion.web import Workspace
from promotion.engine import Session, SESSION_STRATEGIES
from promotion.grounding import check_summary, missing_results
from promotion.model import Model
from promotion.scenarios import message, update
from promotion.score import read


ROOT = Path(__file__).resolve().parents[1] / "evidence" / "scheduling"
CASES = {
    "region": (update(quantity=211, coupon=3500), message("E有999件，B有210件，B单件利润21元"),
               update(region="华南"), update(region="华东", min_margin=2101),
               update(quantity=300, coupon=2000, min_margin=2100)),
    "shortage": (update(quantity=301, coupon=4101), update(min_margin=7101),
                 update(region="华南", quantity=151, coupon=4200, min_margin=1500),
                 update(quantity=150, coupon=4100)),
    "withdraw": (message("A有300件，活动可以卖300件，B利润21元"), update(coupon=3500, quantity=211),
                 update(region="华南", quantity=150), update(min_margin=2101),
                 update(region="华东", coupon=2000, min_margin=1500, quantity=200)),
}
# Each tuple gives the selected SKU and all undominated (SKU, quantity, coupon in cents) options.
AB = [("A", 211, 2600), ("B", 210, 3500)]
EXPECTED = {
    "region": [(None, AB), (None, AB), (None, [("B", 150, 3500)]),
               (None, [("A", 211, 1999), ("B", 210, 3499), ("C", 110, 3500)]), ("A", [])],
    "shortage": [(None, [("A", 300, 2600), ("B", 210, 4100), ("C", 110, 4101)]),
                 (None, []), (None, [("B", 150, 4100), ("C", 110, 4200)]), ("B", [])],
    "withdraw": [("A", []), (None, AB), ("B", []),
                 (None, [("B", 150, 3499), ("C", 110, 3500)]), ("A", [])],
}


def start(catalog, strategy="reuse", budget=36, **changes):
    session = Session(catalog, catalog.defaults.update(changes, catalog.regions), Model(), strategy, budget)
    session.start()
    return session


def options(review):
    return [(r["sku"], r["quantity"], r["coupon"]) for r in review["options"]]


class DecisionTests(unittest.TestCase):
    def test_interventions_against_fresh_sessions(self):
        c = Catalog()
        logged = read(ROOT / "decisions/paired.jsonl")
        paired = {(r["strategy"], r["case"], r["step"]): r for r in logged}
        self.assertEqual(len(logged), 42)
        for strategy, key in product(SESSION_STRATEGIES, CASES):
            s = start(c, strategy)
            for step, (event, expected) in enumerate(zip(CASES[key], EXPECTED[key])):
                s.apply_event(event)
                plan = s.artifacts["planner"]
                prior = deepcopy(s.trace.records)
                review = explain(s.trace.index, plan.id)
                self.assertEqual(prior, s.trace.records)
                self.assertEqual((plan.output["sku"], options(review)), expected, (strategy, key, step))
                saved = paired.pop((strategy, key, step + 1))
                self.assertEqual((saved["turn"], saved["event"], saved["constraints"]), (s.turn, event, vars(s.constraints)))
                self.assertEqual((saved["sku"], saved["alternative"], saved["pending"]),
                                 (plan.output["sku"], plan.output.get("alternative"), plan.output["pending_skus"]))
                self.assertEqual(saved["trial_options"], [
                    {k: r[k] for k in ("sku", "quantity", "coupon", "margin")} for r in review["options"]])
                for row in review["details"]:
                    for field, role in (("stock", "inventory"), ("pricing", "pricing")):
                        current = s.artifacts[role].output["rows"][row["sku"]]
                        self.assertEqual(row[field], current["fact_id"])
                for item in review["options"]:
                    conditions = dict(vars(s.constraints), quantity=item["quantity"], coupon=item["coupon"])
                    check = start(c, "dynamic", **conditions).finish()
                    self.assertEqual((check["sku"], check["margin"]), (item["sku"], item["margin"]))
            s.finish()
            audit(s.trace.records)
        self.assertFalse(paired)

    def test_old_offer_expires_and_pending_stock_never_becomes_supply(self):
        s = start(Catalog())
        s.apply_event(CASES["region"][0])
        old = dict(type="approve_limit", plan_id=s.current_ids()["planner"], sku="B", quantity=210)
        for event in CASES["region"][1:]:
            s.apply_event(event)
            with self.assertRaises(ValueError):
                s.apply_event(old)
            self.assertEqual(s.artifacts["planner"].output["pending_skus"], ["E"])
        s.finish()

    def test_budget_cut_clears_explanation(self):
        s = start(Catalog(), budget=6)
        for event in CASES["region"][:2]:
            s.apply_event(event)
        self.assertIsNone(explain(s.trace.index, s.current_ids().get("planner")))
        self.assertEqual(s.finish()["reason"], "turn_budget_exhausted")

    def test_all_reductions_on_small_catalog(self):
        # Brute force every permitted (quantity, coupon) and each SKU in priority order.
        raw = read_json(Catalog().path)
        for item, price, cost in zip(raw["products"], (5, 7, 8, 5, 12), (0, 1, 1, 0, 0)):
            item.update(price=price, cost=cost, fee=0)
        for row in raw["stock"]:
            n = {"A": 4, "B": 3, "C": 2, "D": 4}[row["sku"]]
            row.update(on_hand=n, reserved=0, safety=0)
        with TemporaryDirectory() as folder:
            path = Path(folder) / "small.json"
            path.write_text(json.dumps(raw), encoding="utf-8")
            c = Catalog(path)
            for n, coupon, floor in product(range(1, 7), range(10), range(9)):
                s = start(c, quantity=n, coupon=coupon, min_margin=floor)
                review = explain(s.trace.index, s.current_ids()["planner"])
                feasible = {}
                for q, a in product(range(1, n + 1), range(coupon + 1)):
                    for sku in c.priority:
                        stock = c.stock.get((sku, "华东"))
                        item = c.products[sku]
                        pay = item["price"] - a
                        if stock and stock["on_hand"] >= q and pay > 0 and pay - item["cost"] >= floor:
                            feasible[q, a] = sku
                            break
                want = [] if (n, coupon) in feasible else [
                    (sku, q, a) for (q, a), sku in feasible.items()
                    if (q + 1, a) not in feasible and (q, a + 1) not in feasible]
                self.assertEqual(sorted(options(review)), sorted(want), (n, coupon, floor))
                self.assertEqual(s.artifacts["planner"].output["sku"], feasible.get((n, coupon)))

    def test_completeness_and_correctness_are_separate(self):
        s = start(Catalog(), coupon=4101)
        price = s.artifacts["pricing"].output
        for text, missing in [
                ("最低单件利润为15元", "ABCDE"), ("B利润14.99元", "ABCDE"),
                ("B利润14.99元，不达标", "ACDE"),
                ("A: -0.01元, 不达标; B: 14.99元, 不达标; C: 15.99元, 达标", "DE")]:
            self.assertTrue(check_summary(text, price))
            self.assertEqual(missing_results(text, price), list(missing))
        for text in ("A:0.01元,不达标", "B:14.99元,达标", "A:-0.01元", "C:14.99元,不达标"):
            self.assertFalse(check_summary(text, price))
        self.assertEqual(missing_results("B可售210件", s.artifacts["inventory"].output),
                         list("ACDE"))
        ready = start(Catalog()).artifacts["planner"].output
        self.assertEqual(missing_results("选择A", ready), ["限量", "单件利润"])
        self.assertEqual(missing_results("选择A，限量200件，利润21元", ready), [])

    def test_real_run_before_and_after(self):
        old = read(ROOT / "handoff/checked/18f3921eefdc/trace.jsonl")
        new = read(ROOT / "decisions/model/842c81d88d36/trace.jsonl")
        for rows, total, omissions in [(old, 1484, list("ABCDE")), (new, 1337, [])]:
            audit(rows)
            calls = [r["data"] for r in rows if r["kind"] == "model_call"]
            self.assertEqual([r["status"] for r in calls], ["ok"] * 6)
            self.assertEqual(sum(r["input_tokens"] + r["output_tokens"] for r in calls), total)
            notes = [r for r in rows if r["kind"] == "message" and r["data"]["speaker"] == "pricing"]
            index = {r["id"]: r for r in rows}
            for note, missing in zip(notes, [omissions, []]):
                output = index[note["refs"][0]]["data"]["output"]
                self.assertEqual(missing_results(note["data"]["text"], output), missing)
        def business(rows):
            return [r for r in rows if r["kind"] not in ("session", "model_call", "message")]
        self.assertEqual(business(old), business(new))
        self.assertEqual([r["data"]["missing_results"] for r in new if r["kind"] == "model_call"], [[]] * 6)
        note = next(r for r in new if r["kind"] == "message" and r["data"]["speaker"] == "pricing")
        note["data"]["text"] = "最低单件利润15元"
        with self.assertRaisesRegex(AuditError, "遗漏项"):
            audit(new)
        decimal = read(ROOT / "decisions/model/03fce39a24df/trace.jsonl")
        call, product_row, msg = decimal[-3:]
        self.assertEqual(call["data"]["status"], "ok")
        self.assertEqual(product_row["data"]["output"]["coupon"], 4101)
        self.assertTrue(check_summary(msg["data"]["text"], product_row["data"]["output"]))
        self.assertEqual(missing_results(msg["data"]["text"], product_row["data"]["output"]), [])

    def test_form_only_suggests_affordable_dispatches(self):
        c = Catalog()
        with TemporaryDirectory() as tmp:
            w = Workspace(c, Model(), tmp)
            for seen in (True, False):
                s = start(c, budget=8 if seen else 6)
                if seen:
                    s.apply_event(update(coupon=2600))
                s.apply_event(CASES["region"][0])
                view = w.chat_view(s)
                self.assertEqual(view["remaining"], 1)
                a, b = view["review"]["options"]
                self.assertEqual(a["turns"], 1 if seen else 2)
                self.assertEqual(b["turns"], 1)
                choice = a if seen else b
                s.apply_event(update(coupon=choice["coupon"], quantity=choice["quantity"]))
                self.assertEqual(s.finish()["sku"], choice["sku"])
                self.assertEqual(s.turn, s.max_turns)
