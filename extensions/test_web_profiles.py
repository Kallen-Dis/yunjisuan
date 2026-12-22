"""Test the real web service paths against the matched local-model records."""
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest

from promotion.data import Catalog, read_json
from promotion.model import Model
from promotion.web import Workspace, SessionChanged
from .factor import Replay, MODES
from .paired import DESIGN, ROOT


def payload(changes, current):
    values = {**current, **changes}
    return dict(action="conditions", region=values["region"], quantity=values["quantity"],
                min_margin=str(values["min_margin"]/100), coupon=str(values["coupon"]/100))


class WebProfiles(unittest.TestCase):
    def test_controlled_runs_match_response_by_response(self):
        root = ROOT.parent / "paired-prices"
        for case, trial in DESIGN["cases"].items():
            for mode in DESIGN["modes"]:
                folder = root / case / mode
                metrics = read_json(folder / "metrics.json")
                for limit in (metrics["turns"], 1000):
                    with self.subTest(case=case, mode=mode, limit=limit), TemporaryDirectory() as tmp:
                        model = Replay(name="qwen2.5-0.5b-instruct")
                        model.calls = read_json(folder / "requests.json")
                        w = Workspace(Catalog(), model, tmp)
                        v = w.create_chat(dict(strategy=mode, max_turns=limit))
                        key = v["id"]
                        sequence = v["output"]["sku"]
                        for e in trial["events"]:
                            if e["type"] == "confirm":
                                sequence += v["output"]["sku"]
                                continue
                            if e["type"] == "message":
                                action = dict(action="message", text=e["message"])
                            else:
                                action = payload(e["changes"], v["constraints"])
                                before = len(model.calls)
                                previous = v["remaining"]
                                estimate = w.apply(key, action, preview=True)
                                self.assertEqual(before, len(model.calls))
                            v = w.apply(key, action)
                            if e["type"] == "update":
                                self.assertEqual(previous-v["remaining"], estimate["turns"])
                            sequence += v["output"]["sku"] or "-"
                        self.assertEqual(sequence, trial["sequence"])
                        final = w.apply(key, dict(action="finish"))
                        self.assertEqual(model.calls, [])
                        self.assertFalse(model.keyed_prices or model.separate_area)
                        for item in ("turns", "model_calls", "total_tokens", "failed_model_calls"):
                            self.assertEqual(final["metrics"][item], metrics[item])
                        self.assertEqual(final["assessment"]["complete_model_calls"], metrics["model_calls"])
                        history = Workspace(Catalog(), Model(), tmp)
                        self.assertFalse(history.archive_errors)
                        self.assertEqual(history.views[key]["output"], final["output"])

    def test_invalid_limits_no_side_effects(self):
        with TemporaryDirectory() as tmp:
            w = Workspace(Catalog(), Model(), tmp)
            for cap in (None, True, False, 3.5, 2, -1, "12", 2**53):
                with self.assertRaises(ValueError):
                    w.create_chat({"max_turns": cap})
            self.assertFalse(w.sessions or w.views)
            self.assertFalse(list(Path(tmp).glob("*.json")))
            for mode in MODES:
                v = w.create_chat(dict(strategy=mode, max_turns=3))
                self.assertEqual(v["remaining"], 0)
                with self.assertRaises(ValueError):
                    w.apply(v["id"], dict(action="coupon", coupon="35"))
                self.assertEqual(w.apply(v["id"], dict(action="finish"))["output"]["sku"], "A")

    def test_unaffordable_and_stale_options_preserve_the_last_decision(self):
        with TemporaryDirectory() as tmp:
            w = Workspace(Catalog(), Model(), tmp)
            v = w.create_chat(dict(strategy="dynamic-history", max_turns=8))
            key = v["id"]
            old = v["records"][-1]["id"]
            w.apply(key, dict(action="coupon", coupon="35"))
            v = w.apply(key, dict(action="conditions", region="华东", quantity=301, coupon="50", min_margin="22"))
            file = Path(tmp)/(key+".json")
            original = file.read_bytes()
            options = v["review"]["options"] + v["review"]["extra_options"]
            usable = [o for o in options if o["turns"] <= v["remaining"]]
            self.assertEqual({(o["sku"], o["quantity"], o["coupon"]) for o in usable},
                             {("B", 210, 2000), ("C", 110, 3500)})
            self.assertTrue(all(o["rescreen"] for o in usable))
            for o in options:
                request = payload({k:o[k] for k in ("quantity","coupon")}, v["constraints"])
                with self.assertRaises(SessionChanged):
                    w.apply(key, dict(request, last=old))
                if o not in usable:
                    with self.assertRaises(ValueError):
                        w.apply(key, request)
                self.assertEqual(file.read_bytes(), original)
                self.assertEqual(w.sessions[key].turn, 7)
