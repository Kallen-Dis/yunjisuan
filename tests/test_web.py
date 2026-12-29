from copy import deepcopy
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

from promotion.data import Catalog, read_json
from promotion.model import Model
from promotion.web import EVIDENCE, SUBMISSION_COMPARISON, Workspace


class WebWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.workspace = Workspace(Catalog(), Model(), self.directory.name)

    def test_recount_replaces_pause_without_changing_ledger_or_history(self):
        session = self.workspace.create_chat({"max_turns": 24})
        key = session["id"]
        self.workspace.apply(key, {"action": "coupon", "coupon": "35"})
        for count, status in ((100, "blocked"), (205, "ready")):
            view = self.workspace.apply(key, {"action": "message", "text": f"华东仓B复点后确认可售{count}件"})
            self.assertEqual(view["output"]["status"], status)
        self.assertEqual(view["stock_limits"]["B"]["count"], 205)
        self.assertEqual(view["output"]["available"], 210)
        final = self.workspace.apply(key, {"action": "finish"})
        before = self.workspace.history()
        self.assertEqual((before[0]["coupon"], before[0]["sku"]), (3500, "B"))
        response = self.workspace.ask(key, {"text": "现有库存有多少？", "sku": "B", "last": final["final_id"]})
        for term in ("账面可售 210 件", "盘点上限为 205 件", "追加5件"):
            self.assertIn(term, response["text"])
        self.assertEqual(before, self.workspace.history())

    def test_live_flow_persists_auditable_history(self):
        view = self.workspace.create_chat({})
        self.assertEqual(view["output"]["sku"], "A")
        session_id = view["id"]
        view = self.workspace.apply(session_id, {"action": "coupon", "coupon": "35"})
        self.assertEqual(view["output"]["sku"], "B")
        self.assertEqual(view["artifact_ids"]["inventory"], view["draft_artifact_ids"]["inventory"])

        self.workspace.apply(session_id, {"action": "stock-demo"})
        final = self.workspace.apply(session_id, {"action": "finish"})
        self.assertEqual(final["output"]["quantity"], 200)
        self.assertFalse(final["editable"])
        resolutions = [r["data"] for r in final["records"] if r["kind"] == "resolution"]
        self.assertEqual([(r["claimed"], r["verified"], r["status"]) for r in resolutions],
                         [(500, 210, "rejected"), (400, 210, "rejected")])
        self.assertIn("stock:B:华东", {r["id"] for r in final["records"]})

        restarted = Workspace(Catalog(), Model(), self.directory.name)
        self.assertEqual(restarted.history()[0]["id"], session_id)
        self.assertEqual(restarted.history()[0]["coupon"], 3500)
        self.assertEqual(restarted.history()[0]["sku"], "B")
        self.assertEqual(restarted.view(session_id)["final_id"], final["final_id"])
        self.assertFalse(restarted.view(session_id)["editable"])

    def test_spot_checks_call_only_selected_role(self):
        cases = [
            ({"role": "inventory", "sku": "A", "region": "华南"},
             lambda out: out["rows"]["A"]["available"] == 120),
            ({"role": "pricing", "sku": "D", "coupon": "21", "min_margin": "15"},
             lambda out: out["rows"]["D"]["margin"] == 1400),
            ({"role": "planner", "quantity": 211},
             lambda out: out["status"] == "blocked" and out["alternative"]["quantity"] == 210),
        ]
        for payload, verify in cases:
            with self.subTest(role=payload["role"]):
                result = self.workspace.spot(payload)
                self.assertTrue(verify(result["output"]))
                self.assertEqual([r["data"]["role"] for r in result["records"] if r["kind"] == "dispatch"],
                                 [payload["role"]])

    def test_documented_demo_presets_deliver_boundary_results(self):
        inventory = self.workspace.spot({"role": "inventory", "sku": "B", "region": "华南"})
        self.assertEqual(inventory["output"]["rows"]["B"]["available"], 150)
        self.assertEqual(inventory["output"]["rows"]["B"]["warehouse"], "SC")

        pricing = self.workspace.spot({"role": "pricing", "sku": "D", "coupon": "20.01", "min_margin": "15"})
        row = pricing["output"]["rows"]["D"]
        self.assertEqual((row["margin"], row["eligible"], row["max_coupon"]), (1499, False, 2000))

        planner = self.workspace.spot({"role": "planner", "quantity": 211})
        self.assertEqual(planner["output"]["status"], "blocked")
        self.assertEqual(planner["output"]["alternative"],
                         {"sku": "B", "quantity": 210, "requires_approval": True})
        self.assertEqual(planner["output"]["pending_skus"], ["E"])

    def test_report_review_recalculates_messages_without_changing_source(self):
        old = self.workspace.reviewed_comparisons()
        new = self.workspace.reviewed_comparisons(retest=True)
        self.assertEqual(sum(r["complete_model_calls"] for r in old), 16)
        self.assertEqual(sum(r["incomplete_model_calls"] for r in old), 20)
        self.assertEqual(sum(r["complete_model_calls"] for r in new), 36)
        self.assertTrue(all(r["passed"] and r["archived_model_verified"] for r in old + new))
        self.assertTrue(all(not r["model_verified"] for r in old))
        self.assertTrue(all(r["model_verified"] for r in new))
        self.assertEqual(self.workspace.comparisons, read_json(SUBMISSION_COMPARISON / "report.json"))
        self.workspace.retests[0]["model_calls"] += 1
        with self.assertRaisesRegex(ValueError, "统计"):
            self.workspace.reviewed_comparisons(retest=True)

    def test_report_rejects_wrong_business_claims_even_when_usage_matches(self):
        w = self.workspace
        for retest, rows in ((False, w.comparisons), (True, w.retests)):
            row = next(r for r in rows if r["case"] == "E03")
            for field, wrong in dict(passed=False, sku="E", status="blocked", name="E04",
                                     evidence_valid=999, evidence_details={}, error_propagated=True,
                                     corrections_handled=0, model_verified=False, model_device="gpu",
                                     failed_model_calls=False, evidence_ratio=True).items():
                with self.subTest(retest=retest, field=field):
                    original = row[field]
                    row[field] = wrong
                    with self.assertRaisesRegex(ValueError, "统计"):
                        w.comparison_trace(row["run_id"], retest=retest)
                    row[field] = original

    def test_report_rejects_missing_duplicate_and_relabelled_trials(self):
        w = self.workspace
        original = w.retests
        for variant in ("missing", "duplicate", "swap", "iteration", "complete"):
            w.retests = deepcopy(original)
            if variant == "missing":
                w.retests.pop()
            elif variant == "duplicate":
                w.retests[1] = w.retests[0]
            elif variant == "iteration":
                w.retests[0]["iteration"] = True
            elif variant == "complete":
                w.retests[0]["complete_model_calls"] += 1
            else:
                w.retests[0]["case"], w.retests[2]["case"] = w.retests[2]["case"], w.retests[0]["case"]
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                w.reviewed_comparisons(retest=True)
        self.assertEqual(len(w.reviewed_comparisons()), 8)

    def test_unreadable_report_does_not_stop_sessions_or_other_archive(self):
        def read_with_error(path):
            if path == SUBMISSION_COMPARISON / "report.json":
                raise ValueError("truncated")
            return read_json(path)

        with patch("promotion.web.read_json", side_effect=read_with_error):
            w = Workspace(Catalog(), Model(), self.directory.name)
            self.assertEqual(w.create_chat({})["output"]["sku"], "A")
            with self.assertRaises(ValueError):
                w.reviewed_comparisons()
            self.assertEqual(len(w.reviewed_comparisons(retest=True)), 8)

    def test_retest_traces_match_their_own_report(self):
        workspace = self.workspace
        self.assertTrue(workspace.meta()["has_retest"])
        self.assertEqual(len(workspace.retests), 8)
        for row in workspace.retests:
            key = row["run_id"]
            with self.assertRaises(KeyError):
                workspace.comparison_trace(key)
            trace = workspace.comparison_trace(key, retest=True)
            self.assertEqual(trace["final_id"], row["final_record"])
            self.assertEqual(trace["records"][-1]["data"]["sku"], row["sku"])
            calls = [r["data"] for r in trace["records"] if r["kind"] == "model_call"]
            self.assertEqual(len(calls), row["model_calls"])
            self.assertEqual(sum(r["input_tokens"] + r["output_tokens"] for r in calls), row["total_tokens"])

    def test_comparison_opens_submission_trace(self):
        submitted = read_json(SUBMISSION_COMPARISON / "report.json")
        pilot_ids = {row["run_id"] for row in read_json(EVIDENCE / "comparison" / "report.json")}
        self.assertEqual(self.workspace.comparisons, submitted)
        run = next(row for row in self.workspace.comparisons if row["case"] == "E03")
        self.assertNotIn(run["run_id"], pilot_ids)
        trace = self.workspace.comparison_trace(run["run_id"])
        self.assertEqual(trace["final_id"], run["final_record"])
        self.assertIn(trace["final_id"], {r["id"] for r in trace["records"]})
        with self.assertRaises(KeyError):
            self.workspace.comparison_trace("../missing")
