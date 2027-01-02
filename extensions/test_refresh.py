"""Boundary sweep for the stock refresh demonstration."""
import contextlib
import io
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from promotion.data import Catalog, FIXTURES, read_json
from .refresh import MODES, snapshot, run, drill


class RestockTests(unittest.TestCase):
    def setUp(self):
        self.base = read_json(FIXTURES / "catalog.json")
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.directory = Path(work.name)

    def replay(self, extra, mode):
        path = self.directory / "catalog.json"
        data = snapshot(self.base, "temp", extra)
        path.write_text(json.dumps(data), encoding="utf8")
        return run(Catalog(path), mode, 210)

    def test_all_reservations(self):
        pristine = deepcopy(self.base)
        for extra in range(221):
            qty = max(0, 210 - extra)
            for mode in MODES:
                with self.subTest(extra=extra, mode=mode):
                    s, plan = self.replay(extra, mode)
                    row = s.artifacts["inventory"].output["rows"]["B"]
                    self.assertEqual(qty, row["available"])
                    self.assertNotIn("B", plan["pending_skus"])
                    if extra <= 10:
                        self.assertEqual(("ready", "B", 2100, 200),
                                         (plan["status"], plan["sku"], plan["margin"], plan["quantity"]))
                    else:
                        self.assertEqual((None, "blocked"), (plan["sku"], plan["status"]))
                        self.assertEqual(plan["alternative"], {
                            "sku": "B" if qty >= 110 else "C", "quantity": max(qty, 110),
                            "requires_approval": True,
                        })
                    (rid,) = s.corrections
                    self.assertEqual(s.trace.index[rid]["data"]["status"], "verified" if not extra else "rejected")
        self.assertEqual(self.base, pristine)

    def test_unknown_is_not_zero(self):
        for extra, status in ((210, "rejected"), (None, "pending")):
            s, plan = self.replay(extra, "dynamic")
            (rid,) = s.corrections
            self.assertEqual(s.trace.index[rid]["data"]["status"], status)
            self.assertEqual("B" in plan["pending_skus"], extra is None)

    def test_reject_invalid_changes(self):
        for value in (-1, 221, 1.0, True, "10"):
            with self.assertRaises(ValueError):
                snapshot(self.base, "tmp", value)

    def test_tampering_source_summary_and_reference(self):
        for target in ("source", "summary", "quote"):
            folder = self.directory / target
            with contextlib.redirect_stdout(io.StringIO()):
                drill(folder, save=True)
            if target == "source":
                file = folder / "reserve-ten" / "catalog.json"
                data = read_json(file)
                data["stock"][0]["reserved"] += 1
            else:
                file = folder / "summary.json"
                data = read_json(file)
                if target == "summary":
                    data[-1]["available"] = 0
                else:
                    data[4]["quoted_from"]["run"] = "another"
            file.write_text(json.dumps(data), encoding="utf8")
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(ValueError):
                drill(folder)
