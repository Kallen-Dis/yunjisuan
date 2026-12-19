"""Controlled model replies. No network calls or simulated usage totals in evidence."""
import json
from unittest.mock import patch
import unittest

from promotion.agents import verification_note
from promotion.audit import AuditError, audit
from promotion.grounding import check_summary
from promotion.data import Catalog
from promotion.engine import Session
from promotion.model import Model

# Each pair uses the same session inputs and changes one part of the reply.
PAIRS = [
    ("华东", "inventory", "A可售300件，B可售210件", "A可售210件，B可售300件"),
    ("华东", "inventory", "E库存待核实", "E可售300件"),
    ("华南", "inventory", "华南地区A可售120件", "华东地区A可售120件"),
    ("华南", "inventory", "B可售150件", "Z可售150件"),
    ("华东", "pricing", "A利润21元，B利润36元", "A利润36元，B利润21元"),
    ("华东", "pricing", "D单件利润15元，达标", "D单件利润15元，不达标"),
    ("华东", "pricing", "优惠券20元，最低单件利润15元", "优惠券15元，最低单件利润20元"),
    ("华东", "planner", "选择A，限量200件，利润21元", "选择B，限量200件，利润21元"),
    ("华东", "planner", "选择A，活动可发布", "选择A，活动不可发布"),
    ("华南", "planner", "活动不可发布", "活动可发布"),
    ("华南", "planner", "当前无符合条件的商品", "建议选择B"),
]


def probe(area, role, text):
    c = Catalog()
    s = Session(c, c.defaults.update({"region": area}, c.regions),
                Model("http://model.invalid", "controlled"), "reuse")

    def reply(payload):
        facts = json.loads(payload["messages"][1]["content"])
        summary = facts["verified_summary"]
        dispatch = next(r for r in reversed(s.trace.records) if r["kind"] == "dispatch")
        if dispatch["data"]["role"] == role:
            summary = text
        content = json.dumps(dict(summary=summary, evidence_ids=facts["evidence_ids"]))
        return {"choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1}}

    with patch.object(Model, "request", side_effect=reply):
        s.start()
        final = s.finish()
    note = next(r["data"] for r in s.trace.records if r["kind"] == "message" and r["data"]["speaker"] == role)
    return s, dict(region=area, role=role, reply=text, origin=note["origin"], selected=final["sku"])


def results():
    for area, role, good, bad in PAIRS:
        for text, valid in [(good, True), (bad, False)]:
            yield dict(probe(area, role, text)[1], valid=valid)


class GroundingTests(unittest.TestCase):
    def test_all_product_permutations(self):
        checked = 0
        for region in Catalog().regions:
            session, _ = probe(region, "inventory", "E库存待核实")
            for role in ("inventory", "pricing"):
                output = session.artifacts[role].output
                rows = output["rows"]
                for sku, row in rows.items():
                    for other in rows.values():
                        if role == "inventory":
                            n = other["available"]
                            text = f"{sku}库存待核实" if n is None else f"{sku}可售{n}件"
                            expected = n == row["available"]
                        else:
                            text = f"{sku}单件利润{other['margin']/100:.2f}元"
                            expected = other["margin"] == row["margin"]
                        self.assertEqual(check_summary(text, output), expected, (region, text))
                        checked += 1
        self.assertEqual(checked, 2 * len(session.catalog.regions) * len(session.catalog.products) ** 2)

    def test_resolution_claim_is_not_observed_value(self):
        row = dict(metric="stock", sku="C", claimed=500, verified=110, status="rejected", proof="r0048")
        output = {"resolutions": [row]}
        note = "库存与履约助手：" + verification_note(row)
        self.assertTrue(check_summary(note, output))
        self.assertFalse(check_summary(note.replace("110", "500"), output))
        self.assertFalse(check_summary(note.replace("拒绝", "接受"), output))
        self.assertFalse(check_summary(note.replace("r0048", "r0049"), output))

    def test_audit_rejects_rewritten_message(self):
        session, _ = probe("华东", "pricing", "B单件利润36.00元")
        rows = session.trace.records
        audit(rows)
        note = next(r["data"] for r in rows if r["kind"] == "message" and r["data"]["speaker"] == "pricing")
        self.assertEqual(note["origin"], "llm")
        note["text"] = "A单件利润36元"
        with self.assertRaisesRegex(AuditError, "模型说明"):
            audit(rows)

    def test_paired_model_replies(self):
        for row in results():
            with self.subTest(reply=row["reply"]):
                self.assertEqual(row["origin"], "llm" if row["valid"] else "fallback")
                self.assertEqual(row["selected"], "A" if row["region"] == "华东" else None)


if __name__ == "__main__":
    for item in results():
        print(json.dumps(item, ensure_ascii=False))
