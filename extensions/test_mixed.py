"""Reject wrong facts or evidence, even when the other seven replies are right."""

import json
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from promotion.audit import replay_chat
from promotion.data import Catalog
from promotion.engine import Session
from promotion.model import Model
from promotion.scenarios import message
from promotion.trace import read_trace

from .audit_results import rows
from .mixed import run
from .verify import ROOT


class MixedTests(unittest.TestCase):
    def test_qualified_claims_and_independent_fact(self):
        catalog = Catalog(ROOT / "mixed/final/catalog.json")
        group = ["P00002有209件", "活动可以卖211件"]
        for suffix in ("以上数据均未核实。", "库存是否属实？", "库存待核实。"):
            with self.subTest(suffix=suffix):
                chat = Session(
                    catalog, catalog.defaults, Model(), "dynamic", max_turns=12
                )
                chat.start()
                text = "，".join([*group, suffix]) + "P00001有300件。"
                chat.apply_event(message(text))
                chat.finish()
                records = chat.trace.records
                state = replay_chat(records, catalog, finished=True)
                self.assertEqual(state["output"]["sku"], "P00001")
                decisions = [x["data"] for x in records if x["kind"] == "resolution"]
                self.assertEqual(len(decisions), 2)
                pending = next(d for d in decisions if d["status"] == "pending")
                self.assertEqual(pending["reason"], "clarification_required")
                self.assertEqual([r["text"] for r in pending["clauses"]], group)
                fact = next(d for d in decisions if d["status"] == "verified")
                self.assertEqual((fact["sku"], fact["verified"]), ("P00001", 300))

    def test_model_errors_remain_local(self):
        observations = rows(ROOT / "mixed/final/responses.jsonl")
        changes = [
            (0, "P00005库存待核实", "库存待核实"),
            (0, "华东", "华南"),
            (0, "P00005库存待核实", "P00005可售0件"),
            (0, "P00002可售210件", "P00002可售211件"),
            (1, "P00004利润15元，达标", "P00004利润15元，不达标"),
            (2, "选择P00001", "选择P00002"),
            (3, "P00002利润21元", "P00002利润20.99元"),
            (4, "活动限量200件", "活动限量211件"),
            (5, "建议限量211件", "建议限量210件"),
            (6, "主张利润20.99元", "主张利润21元"),
            (7, "单件利润21元", "单件利润20.99元"),
        ]
        for i, old, new in changes:
            with self.subTest(mistake=(i, old, new)):
                data = observations[i]["reply"]["choices"][0]["message"]["content"]
                self.assertIn(old, data)
                self.check_failure(observations, i, data.replace(old, new, 1))

    def test_correct_figures_bound_to_wrong_ids(self):
        observations = rows(ROOT / "mixed/final/responses.jsonl")
        for i in (0, 1, 3, 5):
            with self.subTest(turn=i):
                valid = json.loads(observations[i]["payload"]["messages"][1]["content"])
                a, b = list(valid)[:2]
                valid[a], valid[b] = valid[b], valid[a]
                self.check_failure(
                    observations, i, json.dumps(valid, ensure_ascii=False)
                )

    def check_failure(self, observations, position, wrong):
        class Changed(Model):
            device = "cpu"

            @property
            def mode(self):
                return "local-llm"

            def request(self, payload):
                n, record = next(sequence)
                if payload != record["payload"]:
                    raise AssertionError("earlier errors changed a later request")
                response = json.loads(json.dumps(record["reply"]))
                if n == position:
                    response["choices"][0]["message"]["content"] = wrong
                return response

        sequence = iter(enumerate(observations))
        with TemporaryDirectory() as name, redirect_stdout(StringIO()):
            directory = Path(name) / "test"
            quality, metrics = run(directory, Changed(name="qwen2.5-0.5b-instruct"))
            self.assertFalse(quality["model_verified"])
            self.assertEqual(metrics["failed_model_calls"], 1)
            records = read_trace(next(directory.glob("*/trace.jsonl")))
            messages = [r["data"] for r in records.values() if r["kind"] == "message"]
            self.assertEqual(
                [i for i, m in enumerate(messages) if m["origin"] == "fallback"],
                [position],
            )
            self.assertEqual(messages[position]["evidence_ids"], [])
