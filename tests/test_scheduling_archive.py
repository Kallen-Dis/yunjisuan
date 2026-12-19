"""Replay saved annotations without contacting a model or rewriting raw traces."""
import csv
from pathlib import Path
import unittest

from promotion.model import Model
from promotion.scenarios import CASES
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

    def describe(self, trace, role, facts, fallback, refs):
        call = next(self.calls)
        trace.add("model_call", call["data"], refs)
        message = next(self.messages)["data"]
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

    def test_control_experiments(self):
        with (ROOT / "sensitivity.csv").open(encoding="utf-8-sig", newline="") as stream:
            expected = list(csv.DictReader(stream))
        self.assertEqual(expected, [{k: "" if v is None else str(v) for k, v in row.items()}
                                    for row in measurements()])
