"""Replay saved annotations without contacting a model or rewriting raw traces."""
import csv
import json
from pathlib import Path
import unittest

from promotion.audit import audit
from promotion.limit_check import exercise
from promotion.model import Model, amounts_and_counts
from promotion.scenarios import CASES
from promotion.repetition import measure as repeat_measure
from promotion.score import collect, read
from promotion.sensitivity import measurements
from promotion.trials import run


ROOT = Path(__file__).resolve().parents[1] / "evidence" / "scheduling"


class RecordedAnnotations:
    """Test double only. No cached response is ever counted as a fresh experiment."""

    def __init__(self, rows):
        meta = next(r["data"] for r in rows if r["kind"] == "session")
        self.mode, self.name, self.device = meta["model_mode"], meta["model_name"], meta["model_device"]
        self.calls = iter(r for r in rows if r["kind"] == "model_call")
        self.messages = iter(r for r in rows if r["kind"] == "message")

    def describe(self, trace, role, facts, fallback, refs, *, output=None):
        call = next(self.calls)
        trace.add("model_call", call["data"], refs)
        message = next(self.messages)["data"]
        if getattr(self, "check_values", False) and message["origin"] == "llm":
            if amounts_and_counts(message["text"]) - amounts_and_counts(fallback):
                raise AssertionError(message["text"])
        return {k: v for k, v in message.items() if k != "speaker"}


class ArchiveTests(unittest.TestCase):
    def test_final_code_replays_business_records(self):
        rows = collect(ROOT, ["offline-before", "offline-reuse", "model-before", "model-reuse"])
        with (ROOT / "results.csv").open(encoding="utf-8-sig", newline="") as stream:
            self.assertEqual(list(csv.DictReader(stream)), [
                {k: "" if v is None else str(v) for k, v in row.items()} for row in rows])
        self.assertEqual(len(rows), 48)
        for row in rows:
            with self.subTest(path=row["trace"]):
                expected = read(ROOT / row["trace"])
                model = Model() if row["mode"] == "offline" else RecordedAnnotations(expected)
                session = run(CASES[row["case"]], row["strategy"], model)
                for seq, r in enumerate(session.trace.records):
                    if r["kind"] == "session":
                        r["data"]["run_id"] = expected[seq]["data"]["run_id"]
                    self.assertEqual(r, expected[seq])
                self.assertEqual(len(session.trace.records), len(expected))

    def test_grounding_model_keeps_original_business_results(self):
        traces = []
        for root in (ROOT / "limits" / "validated", ROOT / "grounding" / "model"):
            report = json.loads((root / "result.json").read_text(encoding="utf-8"))
            rows = read(root / report["trace"])
            audit(rows)
            session, steps = exercise(RecordedAnnotations(rows))
            self.assertEqual(steps, report["steps"])
            self.assertEqual(session.metrics()["total_tokens"], report["metrics"]["total_tokens"])
            for row in rows:
                if row["kind"] == "session":
                    row["data"].pop("run_id")
                if row["kind"] == "model_call":
                    row["data"].pop("checked_summary", None)
            traces.append(rows)
        self.assertEqual(*traces)

    def test_limit_pairs_change_explanation_only(self):
        root = ROOT / "limits"

        def by_input(folder):
            pairs = {}
            for path in (root / folder).glob("*/trace.jsonl"):
                rows = read(path)
                events = [r["data"].copy() for r in rows if r["kind"] == "event"]
                key = json.dumps(events, sort_keys=True)
                self.assertNotIn(key, pairs)
                pairs[key] = rows
            return pairs

        before, after = by_input("before"), by_input("after")
        self.assertEqual(len(before), 3)
        self.assertEqual(before.keys(), after.keys())
        for key, rows in after.items():
            audit(rows)
            final = rows[-1]["data"].copy()
            self.assertEqual(len(final.pop("limit_reviews")), 1)
            self.assertEqual(final, before[key][-1]["data"])

    def test_repeat_study_archives(self):
        root = ROOT / "repetition"
        originals = {}
        for folder in ("before", "after", "offline"):
            for report in read(root / folder / "runs.jsonl"):
                rows = read(root / folder / report["trace"])
                audit(rows)
                calls = [r["data"] for r in rows if r["kind"] == "model_call"]
                self.assertEqual(report["model_calls"], len(calls))
                self.assertEqual(report["failed_model_calls"], sum(d["status"] == "failed" for d in calls))
                if calls:
                    self.assertEqual(report["total_tokens"], sum(d["input_tokens"] + d["output_tokens"]
                                                                 for d in calls))
                events = [r["data"].copy() for r in rows if r["kind"] == "event"]
                for event in events:
                    event.pop("prior_checks", None)
                if folder == "before":
                    originals = events
                    self.assertEqual(rows[-1]["data"]["finish_reason"], "turn_budget_exhausted")
                    self.assertFalse(report["passed"])
                    continue
                self.assertEqual(events, originals)
                model = RecordedAnnotations(rows) if calls else Model()
                session, measured = repeat_measure(report["strategy"], model, report["budget"])
                for key, value in measured.items():
                    if key != "elapsed_ms":
                        self.assertEqual(report[key], value)
                # Compare full records with only run identifiers normalized.
                for r in session.trace.records:
                    if r["kind"] == "session":
                        r["data"]["run_id"] = rows[r["seq"] - 1]["data"]["run_id"]
                self.assertEqual(session.trace.records, rows)

    def test_limit_experiment_replay(self):
        for folder in ("model", "retest", "example", "validated"):
            root = ROOT / "limits" / folder
            result = json.loads((root / "result.json").read_text(encoding="utf-8"))
            expected = read(root / result["trace"])
            model = RecordedAnnotations(expected)
            model.check_values = folder == "validated"
            session, steps = exercise(model)
            self.assertEqual(steps, result["steps"])
            self.assertEqual(len(session.trace.records), len(expected))
            for row, saved in zip(session.trace.records, expected):
                if row["kind"] == "session":
                    row["data"]["run_id"] = saved["data"]["run_id"]
                self.assertEqual(row, saved)
            for key, value in result["metrics"].items():
                if key != "elapsed_ms":
                    self.assertEqual(session.metrics()[key], value)

    def test_control_experiments(self):
        with (ROOT / "sensitivity.csv").open(encoding="utf-8-sig", newline="") as stream:
            expected = list(csv.DictReader(stream))
        self.assertEqual(expected, [{k: "" if v is None else str(v) for k, v in row.items()}
                                    for row in measurements()])
