"""Negative controls for the optional scheduling comparison."""
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
import json
import tempfile
import unittest

from promotion.audit import AuditError, replay_chat
from promotion.data import Catalog
from promotion.engine import Session
from promotion.model import Model
from promotion.scenarios import CASES, update, message
from .factor import CASES_TESTED, MODES, TrialSession, execute, verify_one, ROOT
from .scale import expanded, verify


def begin(mode="dynamic-history", budget=15):
    cat = Catalog()
    s = TrialSession(cat, cat.defaults, Model(), mode, budget)
    s.start()
    return s


class Changes(unittest.TestCase):
    def test_commands_unchanged(self):
        cat = Catalog()
        for name in ("rotation-history", "dynamic-history"):
            with self.assertRaises(ValueError):
                Session(cat, cat.defaults, Model(), name)

    def test_identical_business_interventions(self):
        for key in CASES_TESTED:
            for mode in MODES:
                with self.subTest(key=key, mode=mode):
                    trace, stats = execute(key, mode, Model())
                    self.assertEqual(stats["model_calls"], 0)
                    self.assertEqual(stats["sequence"], "A" + CASES_TESTED[key].expected)
                    self.assertEqual(stats["noop_turns"] + stats["role_actions"], stats["turns"])

    def test_budget_sweep(self):
        for key in CASES_TESTED:
            for mode in MODES:
                full = execute(key, mode, Model())[1]
                for cap in range(3, 16):
                    with self.subTest(key=key, mode=mode, budget=cap):
                        s = begin(mode, cap)
                        sent = 0
                        for e in CASES_TESTED[key].events:
                            preview = (s.preview_update(e["changes"]) if e["type"] == "update"
                                       else s.preview_message(e))
                            if not preview["fits"]:
                                break
                            s.apply_event(e)
                            sent += 1
                        finished = sent == len(CASES_TESTED[key].events)
                        self.assertEqual(finished, cap >= full["turns"])
                        result = s.finish()
                        replay_chat(s.trace.records, s.catalog, finished=True)
                        if finished:
                            self.assertEqual(result["sku"] or "-", full["sequence"][-1])

    def test_joint_repricing_boundaries(self):
        for mode in ("rotation-history", "dynamic-history"):
            for floor, expected in ((2099, "A"), (2100, "A"), (2101, "B"), (3601, None)):
                s = begin(mode)
                s.apply_event(update(coupon=3500))
                event = dict(coupon=2000, min_margin=floor)
                before = deepcopy(s.trace.records)
                info = s.preview_update(event)
                self.assertTrue(info["reused"]["pricing"]["rescreen"])
                self.assertEqual(before, s.trace.records)
                s.apply_event(update(**event))
                self.assertEqual(s.finish()["sku"], expected)
                a = s.artifacts["pricing"].output["rows"]["A"]
                self.assertEqual((a["margin"], a["eligible"], a["max_coupon"]),
                                 (2100, floor <= 2100, 4100 - floor))

    def test_revisit_when_only_coupon_changes(self):
        s = begin()
        s.apply_event(update(coupon=3500, min_margin=2200))
        s.apply_event(update(coupon=2000))
        self.assertEqual(s.finish()["sku"], "B")
        self.assertEqual(s.metrics()["role_actions"], 6)

    def test_new_coupon_cannot_use_history(self):
        s = begin()
        s.apply_event(update(coupon=3500))
        delta = dict(coupon=2001, min_margin=2100)
        self.assertFalse(s.preview_update(delta)["reused"])
        s.apply_event(update(**delta))
        self.assertEqual(s.finish()["sku"], "B")
        self.assertEqual(s.metrics()["role_actions"], 7)

    def test_no_transfer_of_unrelated_claims(self):
        s = begin()
        s.apply_event(update(coupon=3500))
        s.apply_event(message("B单件利润21元"))
        self.assertTrue(s.corrections)
        s.apply_event(update(coupon=2000, min_margin=2200))
        self.assertFalse(s.corrections)
        s.apply_event(message("B单件利润21元"))
        (ref,) = s.corrections
        self.assertEqual(s.trace.index[ref]["data"]["status"], "rejected")
        self.assertEqual(s.finish()["sku"], "B")

    def test_snapshot_and_original_are_checked(self):
        for target in ("stock", "cost", "rule", "original"):
            s = begin()
            old = s.artifacts["pricing"].id
            s.apply_event(update(coupon=3500))
            if target == "stock":
                s.catalog.stock["A", "华东"]["reserved"] += 1
            elif target == "cost":
                s.catalog.products["A"]["cost"] += 1
            elif target == "rule":
                s.catalog.priority.reverse()
            else:
                s.trace.index[old]["data"]["output"]["rows"]["A"]["margin"] += 1
            with self.assertRaises(ValueError):
                s.preview_update(dict(coupon=2000, min_margin=2200))
            with self.assertRaises(ValueError):
                s.apply_event(update(coupon=2000, min_margin=2200))

    def test_trace_does_not_accept_mislabeled_reuse(self):
        trace, _ = execute("R05", "dynamic-history", Model())
        for field, bad in (("from", "rules"), ("operation", "copy"), ("version", 1),
                           ("snapshot", "new"), ("inputs", {"coupon": 2000})):
            rows = deepcopy(trace.records)
            row = next(r for r in rows if r["kind"] == "reuse")
            row["data"][field] = bad
            with self.assertRaises(AuditError):
                replay_chat(rows, Catalog(), finished=True)

    def test_changed_metrics_or_reply_fail(self):
        import shutil
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "test"
            shutil.copytree(ROOT / "R05/dynamic-history", dest)
            f = dest / "metrics.json"
            original = f.read_bytes()
            stats = json.loads(original)
            stats["turns"] -= 1
            f.write_text(json.dumps(stats), encoding="utf8")
            with self.assertRaises(ValueError):
                verify_one(dest, "R05", "dynamic-history")
            f.write_bytes(original)
            f = dest / "calls.jsonl"
            lines = f.read_text(encoding="utf8").splitlines()
            first = json.loads(lines[0])
            first["reply"]["choices"][0]["message"]["content"] = "invalid"
            lines[0] = json.dumps(first)
            f.write_text("\n".join(lines), encoding="utf8")
            with self.assertRaises(ValueError):
                verify_one(dest, "R05", "dynamic-history")

    def test_random_catalogs_and_interleaved_changes(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "catalog.json"
            for n, seed in ((17, 3), (83, 401), (213, 19)):
                data = expanded(n, seed)
                path.write_text(json.dumps(data), encoding="utf8")
                cat = Catalog(path)
                for mode in MODES:
                    s = TrialSession(cat, cat.defaults, Model(), mode, 36)
                    s.start()
                    expected = asdict(cat.defaults)
                    for delta in [
                        dict(coupon=3500), dict(region="华南", coupon=2000, min_margin=2101),
                        dict(quantity=211, coupon=3500, min_margin=1501),
                        dict(coupon=2000, region="华东"), dict(coupon=0),
                        dict(coupon=2000, min_margin=0), dict(coupon=3500, min_margin=99999),
                        dict(coupon=2000, min_margin=1500, quantity=200)
                    ]:
                        expected.update(delta)
                        s.apply_event(update(**delta))
                        verify(s.artifacts["planner"].output, data, expected)
                    s.finish()
                    replay_chat(s.trace.records, cat, finished=True)
