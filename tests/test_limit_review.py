from copy import deepcopy
import json
from unittest.mock import Mock, patch
from tempfile import TemporaryDirectory
import unittest

from promotion.audit import audit, AuditError
from promotion.data import Catalog
from promotion.engine import Session
from promotion.limit_check import exercise
from promotion.model import Model
from promotion.web import Workspace


def south(strategy="reuse", budget=15):
    catalog = Catalog()
    session = Session(catalog, catalog.defaults.update({"region": "华南"}, catalog.regions),
                      Model(), strategy, budget)
    session.start()
    return session


def approval(session):
    return dict(type="approve_limit", plan_id=session.current_ids()["planner"], sku="B", quantity=150)


class LimitReviewTests(unittest.TestCase):
    def test_capacity_alone_does_not_imply_acceptance(self):
        for sku, n, coupon, verdict in (("A", 200, 3500, "price_blocked"),
                                        ("B", 200, 2000, "lower_priority"),
                                        ("C", 110, 2000, "different_limit"),
                                        ("A", 200, 2000, "matches_plan")):
            c = Catalog()
            s = Session(c, c.defaults.update({"coupon": coupon}, c.regions), Model(), "reuse", 9)
            s.start()
            s.apply_event(dict(type="message", message=f"{sku} 限量{n}件"))
            output = s.finish()
            self.assertEqual(output["limit_reviews"][0]["status"], verdict)
            self.assertEqual(output["quantity"], 200)
            self.assertEqual(output["sku"], "B" if coupon == 3500 else "A")

    def test_cross_role_review_and_cache(self):
        s, steps = exercise(Model())
        self.assertEqual([r["turn"] for r in steps], [3, 5, 6, 8, 9])
        self.assertEqual(s.finish()["margin"], 3600)
        self.assertEqual(s.finish()["sku"], "B")

    def test_one_cent_boundary_with_same_inventory(self):
        s = south()
        s.apply_event(approval(s))
        s.apply_event(dict(type="message", message="B 限量150件"))
        stock = s.current_ids()["inventory"]
        for cents, state in ((4100, "ready"), (4101, "blocked"), (4100, "ready")):
            s.apply_event(dict(type="update", changes={"coupon": cents}))
            self.assertEqual(s.current_ids()["inventory"], stock)
            self.assertEqual(s.artifacts["planner"].output["status"], state)
        self.assertEqual(s.finish()["margin"], 1500)

    def test_stale_or_edited_approval_does_not_change_state(self):
        s = south()
        prior = approval(s)
        for edits in ({"sku": "A"}, {"quantity": 151}, {"quantity": 150.0}, {"plan_id": "missing"}):
            with self.assertRaises(ValueError):
                s.apply_event(dict(prior, **edits))
        self.assertEqual((s.version, s.turn), (1, 3))
        s.apply_event(dict(type="update", changes={"coupon": 2100}))
        with self.assertRaises(ValueError):
            s.apply_event(prior)
        current = approval(s)
        s.apply_event(current)
        with self.assertRaises(ValueError):
            s.apply_event(current)
        self.assertEqual(s.finish()["quantity"], 150)

    def test_approval_ties_back_to_original_decision(self):
        s, _ = exercise(Model())
        rows = deepcopy(s.trace.records)
        event = next(row for row in rows if "approved_plan" in row["data"])
        self.assertEqual(event["refs"], [event["data"]["approved_plan"]])
        event["data"]["approved_plan"] = s.draft_artifacts["planner"]
        with self.assertRaisesRegex(AuditError, "当前方案"):
            audit(rows)

    def test_added_amounts_and_swapped_units(self):
        trace = Mock()
        fact = "选择 B，活动限量 150 件，单件利润 36.00 元。"
        for text, expected in [("B限量150件，单件利润36元。", "llm"),
                               ("选择B，活动限量150件，每件18元，单件利润36元.", "fallback"),
                               ("选择B，每件15元", "fallback"),
                               ("B共36件，利润150元", "fallback"),
                               ("B利润−36元", "fallback")]:
            reply = json.dumps(dict(summary=text, evidence_ids=["r0001"]))
            response = {"choices": [{"message": {"content": reply}}]}
            with patch.object(Model, "request", return_value=response):
                result = Model("http://model.invalid", "mock").describe(
                    trace, "活动策划", {}, fact, ["r0001"])
            self.assertEqual(result["origin"], expected)
            if expected == "fallback":
                self.assertIn(fact, result["text"])

    def test_placeholder_is_not_a_successful_model_summary(self):
        trace = Mock()
        for text in ["核验结论", "摘要。", "verified_summary", "...", "　"]:
            reply = json.dumps(dict(summary=text, evidence_ids=["r0001"]))
            response = {"choices": [{"message": {"content": reply}}]}
            with patch.object(Model, "request", return_value=response):
                result = Model("http://model.invalid", "mock").describe(
                    trace, "活动策划", {}, "活动不可发布", ["r0001"])
            self.assertEqual(result["origin"], "fallback")
            self.assertIn("活动不可发布", result["text"])
            self.assertEqual(trace.add.call_args.args[1]["status"], "failed")

    def test_tampered_limit_verdict_is_rejected(self):
        s, _ = exercise(Model())
        rows = deepcopy(s.trace.records)
        for row in rows:
            if row["kind"] == "artifact" and row["data"]["output"].get("limit_reviews"):
                row["data"]["output"]["limit_reviews"][0]["status"] = "matches_plan"
                break
        with self.assertRaisesRegex(AuditError, "策划判断"):
            audit(rows)

    def test_insufficient_budget(self):
        s = south(budget=3)
        with self.assertRaisesRegex(ValueError, "剩余回合"):
            s.apply_event(approval(s))
        self.assertEqual(s.constraints.quantity, 200)

    def test_parallel_browser_views(self):
        with TemporaryDirectory() as d:
            w = Workspace(Catalog(), Model(), d)
            key = w.create_chat({"strategy": "reuse"})["id"]
            view = w.apply(key, dict(action="conditions", region="华南", quantity=200, coupon=20, min_margin=15))
            old = view["records"][-1]["id"]
            approved = w.apply(key, dict(action="approve_limit", last=old, plan_id=view["artifact_id"],
                                         sku="B", quantity=150))
            self.assertTrue(approved["editable"])
            self.assertEqual(approved["output"]["quantity"], 150)
            for action in ["finish", "coupon"]:
                with self.assertRaisesRegex(ValueError, "会话已更新"):
                    w.apply(key, dict(action=action, last=old, coupon=35))
            final = w.apply(key, dict(action="finish", last=approved["records"][-1]["id"]))
            audit(final["records"])
            self.assertEqual(final["output"]["sku"], "B")
