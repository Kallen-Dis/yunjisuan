"""A catalog candidate can remain unchanged while stock reports pause publication."""
import json
import unittest
from unittest.mock import patch

from promotion.audit import AuditError, audit
from promotion.data import Catalog
from promotion.engine import Session
from promotion.grounding import assess_explanations
from promotion.model import Model
from promotion.scenarios import message, update


SHORTAGE = message("华东仓刚盘点完，商品 B 只剩 100 件。")
RECOUNT = message("华东仓重新盘点后，商品 B 可售 205 件。")


def run_session(events, planner_notes):
    phrases = iter(planner_notes)

    def answer(payload):
        result = json.loads(payload["messages"][1]["content"])
        if "verified_summary" in result:
            summary = result.pop("verified_summary")
            if summary.startswith("选择"):
                summary = summary.rstrip("。") + next(phrases)
            result["summary"] = summary
        return dict(choices=[dict(message=dict(content=json.dumps(result)))],
                    usage=dict(prompt_tokens=140, completion_tokens=80))

    catalog = Catalog()
    terms = catalog.defaults.update({"coupon": 3500}, catalog.regions)
    session = Session(catalog, terms, Model("http://model.invalid", "controlled"))
    with patch.object(Model, "request", side_effect=answer):
        session.start()
        for event in events:
            session.apply_event(event)
        result = session.finish()
    rows = session.trace.records
    audit(rows)
    notes = [r["data"] for r in rows if r["kind"] == "message" and r["data"]["speaker"] == "planner"]
    return rows, notes, result


class PublicationSummaryTests(unittest.TestCase):
    def test_release_claim_falls_back_for_low_or_pending_stock(self):
        for events, phrase in (([SHORTAGE], "，活动可以发布"),
                               ([message("B库存待确认"), update(quantity=199)], "（可 发布）")):
            with self.subTest(phrase=phrase):
                rows, notes, result = run_session(events, ["，活动可发布", phrase])
                self.assertEqual(result["reason"], "stock_conflict")
                self.assertEqual([note["origin"] for note in notes], ["llm", "fallback"])
                self.assertNotIn("发布", notes[-1]["text"])
                self.assertFalse(assess_explanations(rows, "llm")["model_verified"])

    def test_recheck_uses_stock_at_the_time_of_each_message(self):
        rows, notes, result = run_session([SHORTAGE, RECOUNT], ["，可发布", "", "，活动可以发布"])
        self.assertEqual(result["status"], "ready")
        self.assertTrue(assess_explanations(rows, "llm")["model_verified"])
        notes[1]["text"] += "，活动可发布"
        score = assess_explanations(rows, "llm")
        self.assertFalse(score["model_verified"])
        self.assertEqual(score["incomplete_model_calls"], 1)
        with self.assertRaisesRegex(AuditError, "模型说明与本回合产物不符"):
            audit(rows)
