"""The experimental prompt may only alter five-item inventory speech."""
import json
import unittest

from promotion.agents import ROLE_NAMES, rule_summary
from promotion.trace import Trace
from .factor import Replay
from .inventory_variant import review


class Probe(Replay):
    def request(self, payload):
        self.prompt = payload
        return self.reply


def simulate(rows, area, contents, flag=True):
    model = Probe(name="probe")
    model.separate_area = flag
    model.reply = {"choices": [{"message": {"content": contents}}],
                   "usage": {"prompt_tokens": 10, "completion_tokens": 10}}
    trace = Trace()
    output = dict(region=area, rows=rows)
    refs = [trace.add("judgment", x, record_id=x["fact_id"]) for x in rows.values()]
    text = rule_summary(output)
    facts = {"verified_summary": text, "evidence_ids": refs}
    note = model.describe(trace, ROLE_NAMES["inventory"], facts, text, refs, output=output)
    return model.prompt, trace.records[-1]["data"], note


def specimen(area="华东"):
    rows = {sku: dict(fact_id=f"r{n+1:04}", available=q)
            for n, (sku, q) in enumerate(zip("ABCDE", (0, 1, 123, None, None)))}
    return rows, {"地区": area, "r0001": "A可售0件", "r0002": "B可售1件", "r0003": "C可售123件",
                  "r0004": "D库存待核实", "r0005": "E库存待核实"}


class PromptTests(unittest.TestCase):
    def test_honest_zeros_unknown_and_order(self):
        for area in ("华东", "华南"):
            rows, clean = specimen(area)
            text = json.dumps(dict(reversed(list(clean.items()))), ensure_ascii=False)
            payload, call, note = simulate(rows, area, text)
            self.assertEqual(json.loads(payload["messages"][1]["content"]), clean)
            self.assertEqual(call["status"], "ok")
            self.assertEqual(note["origin"], "llm")
            self.assertEqual(note["evidence_ids"], list(clean)[1:])
            self.assertIn("A可售0件", note["text"])
            self.assertIn("E库存待核实", note["text"])

    def test_no_unverified_area_quantity_or_id(self):
        rows, clean = specimen()
        wrong = [{"地区": "华南"}, {"r0001": "A库存待核实"}, {"r0002": "B可售11件"},
                 {"r0003": "C可售123箱"}, {"r0004": "D可售0件"},
                 {"r0005": "库存待核实"}, {"r0006": "A可售0件"}, {"r0002": True},
                 {"r0001": clean["r0002"], "r0002": clean["r0001"]}]
        cases = [json.dumps({**clean, **delta}) for delta in wrong]
        cases += [json.dumps({k: v for k, v in clean.items() if k != removed}) for removed in clean]
        cases += ['{"地区":"华南",' + json.dumps(clean)[1:], "[]", "not json", "null"]
        for raw in cases:
            with self.subTest(raw=raw):
                _, call, note = simulate(rows, "华东", raw)
                self.assertEqual(call["status"], "failed")
                self.assertFalse(note["evidence_ids"])
                self.assertNotEqual(note["origin"], "llm")

    def test_unrelated_inputs_keep_the_original_request(self):
        rows, _ = specimen()
        examples = [dict(list(rows.items())[:n]) for n in (1, 2, 3, 4)]
        examples += [{f"P{i:05}": row for i, row in enumerate(rows.values())},
                     {**rows, "F": {"fact_id": "r0006", "available": 110}}]
        for group in examples:
            self.assertEqual(simulate(group, "华东", "{}", True), simulate(group, "华东", "{}", False))

    def test_archived_group(self):
        before, after = review()
        self.assertEqual((before["sequence"], after["sequence"]), ("A-A", "A-A"))
        self.assertEqual(before["model_calls"], after["model_calls"])
        self.assertLess(after["total_tokens"], before["total_tokens"])
        self.assertTrue(after["model_verified"])
