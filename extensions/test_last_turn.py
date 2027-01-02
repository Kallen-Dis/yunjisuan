"""Boundary and integrity tests for the optional demonstration."""
import io
import json
import shutil
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from promotion.data import Catalog
from promotion.audit import replay_chat
from promotion.trace import read_trace
from .confirm import check_replies
from .factor import ROOT, MODES
from .factor_demo import show
from .frontier import verify_csv, verify_message
from .last_turn import inspect


class LastTurnTests(unittest.TestCase):
    def test_revisit_at_new_floor(self):
        required = {("B", 210, 2000), ("C", 110, 3500)}
        for mode in MODES:
            expected, found, over = inspect(mode, "华东", 301, 5000, 2200)
            self.assertEqual(found, required if mode == "dynamic-history" else set())
            self.assertEqual(found, expected)
            self.assertFalse(over)

    def test_rotation_cannot_skip_idle_turns(self):
        for floor in (1500, 2101, 2200):
            self.assertEqual(inspect("rotation-history", "华南", 200, 5000, floor),
                             (set(), set(), set()))

    def test_one_cent_crossing(self):
        # At 20 yuan off A, B and C retain 21, 36 and 37 yuan respectively.
        for floor, sku in [(2100, "A"), (2101, "B"), (3600, "B"), (3601, "C"),
                           (3700, "C"), (3701, None)]:
            wanted, found, over = inspect("dynamic-history", "华东", 301, 5000, floor)
            self.assertEqual((found, over), (wanted, set()))
            self.assertEqual([k for k, _, c in found if c == 2000], [sku] if sku else [])

    def test_demo_does_not_adopt_a_suggestion(self):
        with TemporaryDirectory() as d, redirect_stdout(io.StringIO()) as text:
            out = Path(d) / "run"
            show(8, 5000, 2200, 301, out)
            self.assertIn("可执行，需1回合  B 限量210件", text.getvalue())
            self.assertIn("回合不足，需2回合", text.getvalue())
            self.assertIn("库存待核实", text.getvalue())
            (log,) = (out / "dynamic-history").glob("*/trace.jsonl")
            records = list(read_trace(log).values())
            replay_chat(records, Catalog(), finished=True)
            self.assertEqual(records[-1]["data"]["status"], "blocked")
            self.assertEqual(records[-1]["data"]["constraints"]["quantity"], 301)
            with self.assertRaises(FileExistsError):
                show(8, 5000, 2200, 301, out)

    def test_no_op_and_insufficient_budget(self):
        with redirect_stdout(io.StringIO()) as text:
            show(6, 3500, 1500, 200)
        self.assertEqual(text.getvalue().count("条件未变"), 5)
        with redirect_stdout(io.StringIO()) as text:
            show(3, 2000, 1500, 200)
        self.assertEqual(text.getvalue().count("第1次变更未执行"), 5)
        self.assertNotIn("选品记录", text.getvalue())

    def test_invalid_cli_exit_without_traceback(self):
        for name, key, value in (("refresh", "--reserve", "221"), ("refresh", "--reserve", "-1"),
                                 ("factor_demo", "--floor", "2.005"), ("factor_demo", "--cap", "2"),
                                 ("factor_demo", "--limit", "0")):
            proc = subprocess.run([sys.executable, "-B", "-m", "extensions." + name, key, value],
                                  cwd=ROOT.parents[1], capture_output=True)
            self.assertEqual(proc.returncode, 2)
            self.assertNotIn(b"Traceback", proc.stderr)

    def test_duplicate_column_and_truncated_budget_file(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "budgets.csv"
            for s in ("a,a,b\n9,1,2\n", "a,b\n", "a,b\n1,2\n1,2\n", "a,b\n1,0\n"):
                path.write_text(s, encoding="utf8")
                with self.assertRaises(ValueError):
                    verify_csv(path, [dict(a=1, b=2)])

    def test_wrong_corrections_are_rejected_even_if_winner_unchanged(self):
        for name in ("P05", "P06", "R08", "P08"):
            with self.assertRaises(ValueError):
                verify_message(name, [])
        wrong = dict(sku="A", metric="stock", claimed=500, verified=300, status="verified")
        with self.assertRaises(ValueError):
            verify_message("P05", [{"kind": "resolution", "data": wrong}])

    def test_changed_failed_reply_cannot_hide_behind_fallback(self):
        with TemporaryDirectory() as d:
            base = Path(d)
            for name in ("factor", "inventory-variant"):
                shutil.copytree(ROOT.parent / name, base / name)
            f = base / "factor/R03/dynamic/calls.jsonl"
            lines = f.read_text(encoding="utf8").splitlines()
            f.write_bytes(("\r\n".join(lines) + "\r\n").encode("utf8"))
            with redirect_stdout(io.StringIO()):
                check_replies(base)
            row = json.loads(lines[6])
            row["reply"]["choices"][0]["message"]["content"] = "缺失"
            lines[6] = json.dumps(row)
            f.write_text("\n".join(lines) + "\n", encoding="utf8")
            with self.assertRaisesRegex(ValueError, "R03/dynamic"):
                check_replies(base)
