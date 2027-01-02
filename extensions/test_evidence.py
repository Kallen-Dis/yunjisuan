"""Negative controls for the evidence shipped with the integration."""

import json
import unittest
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory

from .holdout import verify
from .verify import ROOT, trials, verify_scale


class EvidenceTests(unittest.TestCase):
    def test_paired_collection_uses_recorded_requests(self):
        from promotion.local_model import LocalModel
        from . import paired

        class Recorded(LocalModel):
            def __init__(self, samples):
                object.__setattr__(self, "name", samples[0]["payload"]["model"])
                self.samples = iter(samples)

            def request(self, payload):
                sample = next(self.samples)
                if payload != sample["payload"]:
                    raise AssertionError("对照实验的模型请求与归档不符")
                return sample["reply"]

        for keyed in (False, True):
            root = paired.ROOT.parent / ("paired-prices" if keyed else "paired")
            for case in paired.DESIGN["cases"]:
                for strategy in paired.MODES:
                    with self.subTest(keyed=keyed, case=case, strategy=strategy):
                        path = root / case / strategy / "requests.json"
                        model = Recorded(json.loads(path.read_text(encoding="utf-8")))
                        paired.configure_control(model, keyed)
                        paired.run(case, strategy, model)
                        self.assertIsNone(next(model.samples, None))

    def test_trial_summary_cannot_override_trace(self):
        with TemporaryDirectory() as name:
            folder = copytree(ROOT / "comparison", Path(name) / "run")
            path = folder / "report.json"
            data = json.loads(path.read_text(encoding="utf8"))
            data[0]["turns"] += 1
            path.write_text(json.dumps(data), encoding="utf8")
            with self.assertRaises(ValueError):
                trials(folder)

    def test_missing_strategy_not_credited(self):
        with TemporaryDirectory() as name:
            path = Path(name) / "scale.csv"
            lines = (ROOT / "scale/scale.csv").read_text(encoding="utf8").splitlines()
            lines[-1] = lines[-2]
            path.write_text("\n".join(lines), encoding="utf8")
            with self.assertRaises(ValueError):
                verify_scale(path)

    def test_same_wrong_winner_in_both_strategies(self):
        with TemporaryDirectory() as name:
            path = Path(name) / "scale.csv"
            raw = (ROOT / "scale/scale.csv").read_text(encoding="utf8")
            self.assertEqual(raw.count("A B A A A - A - A"), 2)
            path.write_text(
                raw.replace("A B A A A - A - A", "D B A A A - A - A"), encoding="utf8"
            )
            with self.assertRaisesRegex(ValueError, "独立复算"):
                verify_scale(path)

    def test_holdout_different_region(self):
        with TemporaryDirectory() as name:
            path = Path(name) / "test.jsonl"
            data = (ROOT / "model/holdout-after.jsonl").read_text(encoding="utf8")
            path.write_text(data.replace("华南", "华东", 1), encoding="utf8")
            with self.assertRaises(ValueError):
                verify(path)
