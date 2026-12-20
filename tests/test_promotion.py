from contextlib import redirect_stdout
from io import BytesIO, StringIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from promotion.__main__ import interactive_event, main
from promotion.data import Catalog
from promotion.engine import STRATEGIES
from promotion.evaluation import compare, evaluate, load_cases, replay
from promotion.model import Model
from promotion.trace import read_trace, walk_records


class PromotionTests(unittest.TestCase):
    def setUp(self):
        self.catalog = Catalog()
        self.cases = load_cases()

    def test_both_strategies_meet_all_case_assertions(self):
        for case in self.cases.values():
            for strategy in STRATEGIES:
                with self.subTest(case=case["id"], strategy=strategy):
                    session = replay(case, self.catalog, Model(), strategy, 9)
                    report = evaluate(case, session)
                    self.assertTrue(report["passed"], report["failures"])
                    self.assertEqual(report["evidence_valid"], report["evidence_total"])
                    self.assertIsNone(report["total_tokens"])

    def test_coupon_invalidation_and_baseline_turns(self):
        case = self.cases["E02"]
        dynamic, baseline = [replay(case, self.catalog, Model(), strategy, 9) for strategy in STRATEGIES]
        self.assertEqual(dynamic.metrics()["first_action_after_intervention"], "pricing")
        self.assertEqual(dynamic.metrics()["turns_to_first_action"], 1)
        self.assertEqual(baseline.metrics()["turns_to_first_action"], 2)
        self.assertEqual(dynamic.finish()["sku"], "B")
        self.assertEqual(dynamic.artifacts["inventory"].id, dynamic.draft_artifacts["inventory"])
        self.assertNotEqual(dynamic.artifacts["pricing"].id, dynamic.draft_artifacts["pricing"])

    def test_claims_do_not_change_formal_conditions(self):
        session = replay(self.cases["E03"], self.catalog, Model(), "dynamic", 9)
        outcome = session.finish()
        resolved = [record["data"] for record in session.trace.records if record["kind"] == "resolution"]
        self.assertEqual([(row["claimed"], row["verified"], row["status"]) for row in resolved],
                         [(500, 300, "rejected"), (400, 300, "rejected")])
        self.assertEqual(outcome["quantity"], 200)
        self.assertEqual(outcome["constraint_version"], 1)
        proof = session.trace.walk(outcome["judgments"]["correction"])
        self.assertIn("stock:A:华东", {record["id"] for record in proof})
        self.assertEqual(interactive_event("/claim margin A 6.25")["claims"][0]["claimed"], 625)

    def test_exhausted_budget_cannot_export_stale_plan(self):
        session = replay(self.cases["E02"], self.catalog, Model(), "dynamic", 3)
        self.assertEqual(session.finish()["reason"], "turn_budget_exhausted")
        self.assertIsNone(session.finish()["sku"])
        self.assertFalse(evaluate(self.cases["E02"], session)["passed"])

    def test_export_has_replayable_paths_and_final_ids(self):
        with TemporaryDirectory() as directory:
            location, reports = compare(self.cases.values(), self.catalog, Model(), directory)
            self.assertEqual(len(reports), 8)
            self.assertTrue((location / "report.csv").is_file())
            for report in reports:
                records = read_trace(location / report["trace"])
                final = records[report["final_record"]]
                linked = walk_records(records, final["id"])
                self.assertIn("rules", {row["id"] for row in linked})

    def test_independent_roles_and_planner_supplied_inputs(self):
        with TemporaryDirectory() as directory:
            location = Path(directory)
            inventory, pricing = location / "inventory.json", location / "pricing.json"
            commands = [
                ["inventory", "--save", str(inventory)],
                ["pricing", "--coupon", "35", "--save", str(pricing)],
                ["planner", "--coupon", "35", "--inventory", str(inventory), "--pricing", str(pricing)],
            ]
            outputs = []
            for command in commands:
                with redirect_stdout(StringIO()) as stream:
                    self.assertEqual(main(["agent", *command, "--offline", "--out", directory]), 0)
                outputs.append(json.loads(stream.getvalue()))
            self.assertEqual(outputs[0]["output"]["rows"]["A"]["available"], 300)
            self.assertEqual(outputs[1]["output"]["rows"]["A"]["margin"], 600)
            self.assertEqual(outputs[2]["output"]["sku"], "B")
            records = read_trace(outputs[2]["trace"])
            called_roles = [row["data"]["role"] for row in records.values() if row["kind"] == "dispatch"]
            self.assertEqual(called_roles, ["planner"])

    def test_utf8_interactive_cli_with_pipe(self):
        with TemporaryDirectory() as directory:
            process = subprocess.run(
                [sys.executable, "-B", "-m", "promotion", "chat", "--offline", "--interactive", "--out", directory],
                input="/set coupon 35\nB 有 500 件，活动可以卖 400 件。\n/finish\n",
                encoding="utf-8", capture_output=True, check=True,
            )
            self.assertIn("选择 B", process.stdout)
            trace_path, = Path(directory).glob("*/trace.jsonl")
            records = read_trace(trace_path)
            statuses = [row["data"]["status"] for row in records.values() if row["kind"] == "resolution"]
            self.assertEqual(statuses, ["rejected", "rejected"])

    def test_truthful_partial_answer_is_not_complete(self):
        model = Model("http://model.invalid/api", "mock")
        case = self.cases["E01"]
        for selected in ("inventory", "pricing", "planner", None):
            def respond(payload):
                facts = json.loads(payload["messages"][1]["content"])
                text, ids = facts["verified_summary"], facts["evidence_ids"]
                if selected == "inventory" and "库存" in text:
                    text, ids = "A可售300件", ids[:1]
                elif selected == "pricing" and "达标" in text:
                    text = "最低单件利润为15元"
                elif selected == "planner" and "选择" in text:
                    text = "选择A"
                content = json.dumps(dict(summary=text, evidence_ids=ids))
                return dict(choices=[dict(message=dict(content=content))],
                            usage=dict(prompt_tokens=17, completion_tokens=5))
            with self.subTest(selected=selected), patch.object(Model, "request", side_effect=respond):
                session = replay(case, self.catalog, model, "dynamic", 9)
                report = evaluate(case, session)
                self.assertTrue(report["passed"], report["failures"])
                self.assertEqual(report["failed_model_calls"], 0)
                self.assertEqual(report["complete_model_calls"], 2 if selected else 3)
                self.assertEqual(report["incomplete_model_calls"], 1 if selected else 0)
                self.assertIs(report["model_verified"], selected is None)
                for record in session.trace.records:
                    if record["kind"] == "model_call":
                        record["data"].pop("missing_results", None)
                self.assertEqual(evaluate(case, session)["model_verified"], selected is None)

    def test_model_annotations_and_usage_are_validated(self):
        def fake_urlopen(request, timeout):
            request_body = json.loads(request.data)
            facts = json.loads(request_body["messages"][1]["content"])
            content = {"summary": "已检查当前产物。", "evidence_ids": facts["evidence_ids"][:1]}
            response = {"choices": [{"message": {"content": json.dumps(content)}}],
                        "usage": {"prompt_tokens": 17, "completion_tokens": 5}}
            return BytesIO(json.dumps(response).encode())

        with patch("promotion.model.urlopen", side_effect=fake_urlopen):
            session = replay(self.cases["E01"], self.catalog, Model("http://model.invalid/api", "mock"), "dynamic", 9)
        self.assertEqual(session.metrics()["total_tokens"], 66)
        self.assertEqual(session.metrics()["failed_model_calls"], 0)
        notes = [row["data"] for row in session.trace.records if row["kind"] == "message"]
        self.assertEqual([note["origin"] for note in notes], ["llm"] * 3)
        report = evaluate(self.cases["E01"], session)
        self.assertTrue(report["passed"])
        self.assertFalse(report["model_verified"])
        self.assertEqual((report["complete_model_calls"], report["incomplete_model_calls"]), (0, 3))

        fabricated = {"choices": [{"message": {"content": '{"summary":"存疑","evidence_ids":["made-up"]}'}}]}
        with patch("promotion.model.urlopen", side_effect=lambda *args, **kwargs: BytesIO(json.dumps(fabricated).encode())):
            session = replay(self.cases["E01"], self.catalog, Model("http://model.invalid/api", "mock"), "dynamic", 9)
        self.assertEqual(session.metrics()["failed_model_calls"], 3)
        self.assertEqual(session.finish()["sku"], "A")


if __name__ == "__main__":
    unittest.main()
