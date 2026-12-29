import json
import unittest
from unittest.mock import patch

from promotion.audit import AuditError, audit
from promotion.data import Catalog
from promotion.engine import Session
from promotion.grounding import assess_explanations
from promotion.model import Model
from promotion.scenarios import message


class LocalReply(Model):
    mode = "local-llm"


def sample(count, *, online=False, batch=False, truncated=False):
    """Keep the business answers fixed while changing completion accounting."""
    def answer(payload):
        facts = json.loads(payload["messages"][1]["content"])
        if "verified_summary" in facts:
            facts = dict(summary=facts["verified_summary"], evidence_ids=facts["evidence_ids"])
        target = not batch or "max_tokens" in payload
        choice = dict(message=dict(content=json.dumps(facts)),
                      finish_reason="length" if target and truncated else "stop")
        return dict(choices=[choice], usage=dict(prompt_tokens=200, completion_tokens=count if target else 30))

    catalog = Catalog()
    model = Model("https://example.invalid", "fixture") if online else LocalReply(name="fixture")
    with patch.object(Model, "request", side_effect=answer):
        session = Session(catalog, catalog.defaults, model)
        session.start()
        if batch:
            session.apply_event(message("A库存300件，B库存100件，C库存110件"))
        session.finish()
    rows = session.trace.records
    audit(rows)
    call = next(r["data"] for r in rows if r["kind"] == "model_call"
                and ("reply_limit" in r["data"]) == batch)
    return session, call


class SingleTokenAuditTests(unittest.TestCase):
    def test_local_limit_includes_last_token_and_covers_failed_calls(self):
        for batch, limit in ((False, 128), (True, 144)):
            for truncated in (False, True):
                with self.subTest(batch=batch, truncated=truncated):
                    session, call = sample(limit, batch=batch, truncated=truncated)
                    self.assertEqual(call["output_tokens"], limit)
                    self.assertEqual(call["status"], "failed" if truncated else "ok")
                    self.assertIsNotNone(session.metrics()["total_tokens"])
                    call["output_tokens"] += 1
                    with self.assertRaisesRegex(AuditError, "上限"):
                        audit(session.trace.records)

    def test_impossible_counts_preserve_known_input_but_not_a_cost_total(self):
        for batch, count in ((False, 129), (True, 145)):
            for truncated in (False, True):
                with self.subTest(batch=batch, truncated=truncated):
                    session, call = sample(count, batch=batch, truncated=truncated)
                    self.assertEqual(call["input_tokens"], 200)
                    self.assertIsNone(call["output_tokens"])
                    self.assertIsNone(session.metrics()["total_tokens"])
                    self.assertFalse(assess_explanations(session.trace.records, "local-llm")["model_verified"])

    def test_online_reply_has_no_local_generation_limit(self):
        session, call = sample(250, online=True)
        self.assertEqual(call["output_tokens"], 250)
        self.assertEqual(session.metrics()["total_tokens"], 3 * (200 + 250))
