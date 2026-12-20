"""Check claim identity in the queue, the model reply and saved evidence."""
from copy import deepcopy
import csv
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from promotion.audit import audit, AuditError
from promotion.data import Catalog
from promotion.engine import Session
from promotion.model import Model
from promotion.scenarios import message
from promotion.score import read


SAMPLE = "A库存500件，A有500件，A库存300件，A库存500件"
ROOT = Path(__file__).resolve().parents[1] / "evidence/scheduling/binding"


def start(strategy="reuse", turns=9, model=None, area="华东"):
    catalog = Catalog()
    initial = catalog.defaults.update({"region": area}, catalog.regions)
    s = Session(catalog, initial, model or Model(), strategy, turns)
    s.start()
    return s


def controlled(transform, event=None, area="华东"):
    def respond(payload):
        facts = json.loads(payload["messages"][1]["content"])
        if "verified_summary" in facts:
            facts = dict(summary=facts["verified_summary"], evidence_ids=facts["evidence_ids"])
        reply = transform(facts)
        return {"choices": [{"message": {"content": json.dumps(reply)}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1}}

    with patch.object(Model, "request", side_effect=respond):
        s = start(model=Model("http://model.invalid", "controlled"), area=area)
        if event:
            s.apply_event(message(event))
        s.finish()
        return s.trace.records


def citation_grid():
    """Only the supplied reference changes across the five replies to each question."""
    for area in Catalog().regions:
        s = start(area=area)
        for role in ("inventory", "pricing"):
            items = s.artifacts[role].output["rows"]
            for sku, fact in items.items():
                if role == "pricing":
                    text = f"{sku}利润{fact['margin'] / 100:.2f}元"
                elif fact["available"] is None:
                    text = f"{sku}库存待核实"
                else:
                    text = f"{sku}可售{fact['available']}件"
                for pos, cited in enumerate(items):
                    def change(reply):
                        if len(reply["evidence_ids"]) == 5 and ("可售" in reply["summary"]) == (role == "inventory"):
                            return dict(summary=text, evidence_ids=[reply["evidence_ids"][pos]])
                        return reply
                    rows = controlled(change, area=area)
                    note = next(r["data"] for r in rows if r["kind"] == "message" and r["data"]["speaker"] == role)
                    yield dict(area=area, role=role, text=text, sku=sku, cited=cited,
                               origin=note["origin"], selected=rows[-1]["data"]["sku"])


class BindingTests(unittest.TestCase):
    def test_citation_grid(self):
        cases = list(citation_grid())
        self.assertEqual(len(cases), 100)
        with (ROOT / "citations.csv").open(encoding="utf-8-sig", newline="") as stream:
            recorded = list(csv.DictReader(stream))
        self.assertEqual(len(recorded), len(cases))
        for case, row in zip(cases, recorded):
            self.assertEqual(row.pop("before"), "llm")
            row["origin"] = row.pop("after")
            row["selected"] = row["selected"] or None
            self.assertEqual(case, row)
            self.assertEqual(case["origin"], "llm" if case["sku"] == case["cited"] else "fallback", case)
            self.assertEqual(case["selected"], "A" if case["area"] == "华东" else None)

    def test_collapsing_repeats_preserves_disagreement_and_original(self):
        for strategy in ("dynamic", "round-robin", "reuse"):
            s = start(strategy)
            s.apply_event(message(SAMPLE))
            original = s.trace.index[s.last_event]["data"]
            self.assertEqual(original["text"], SAMPLE)
            self.assertEqual(len(original["claims"]), 4)
            self.assertEqual(s.finish()["sku"], "A")
            audit(s.trace.records)
            if strategy != "reuse":
                self.assertEqual(len(s.corrections), 4)
                self.assertNotIn("repeat_of", original)
                continue
            self.assertEqual(original["repeat_of"], [[2, 1], [4, 1]])
            self.assertEqual([s.trace.index[ref]["data"]["status"] for ref in s.corrections],
                             ["rejected", "verified"])
            for wrong in ([[2, 1], [4, 3]], [[2, True], [4, 1]], [[2, 1]]):
                original["repeat_of"] = wrong
                with self.assertRaisesRegex(AuditError, "重复主张"):
                    audit(s.trace.records)

    def test_historical_and_new_claims_share_neither_metric_nor_product(self):
        s = start()
        s.apply_event(message("A有500件"))
        prior, = s.corrections
        s.apply_event(message("A有500件，A限量500件，B有500件，A限量500件，A有500件"))
        data = s.trace.index[s.last_event]["data"]
        self.assertEqual(data["prior_checks"], [prior, None, None, None, prior])
        self.assertEqual(data["repeat_of"], [[4, 2]])
        self.assertEqual(len(s.corrections), 3)
        s.finish()
        audit(s.trace.records)

    def test_unknown_stock_and_no_budget(self):
        for turns in (3, 5):
            s = start(turns=turns)
            s.apply_event(message("E有100件，E有100件，E有200件"))
            result = s.finish()
            if turns == 3:
                self.assertEqual(result["status"], "blocked")
                self.assertEqual([c["claimed"] for c in result["unverified_claims"]], [100, 200])
            else:
                self.assertEqual([s.trace.index[r]["data"]["status"] for r in s.corrections],
                                 ["pending", "pending"])
            audit(s.trace.records)

    def test_same_turn_wrong_reference_and_replay(self):
        for role, text, supplied, missing in [
            ("inventory", "A可售300件", [1], 0),
            ("inventory", "E库存待核实", [0], 4),
            ("inventory", "A可售300件，B可售210件", [0], 1),
            ("inventory", "A、B分别可售300件、210件", [1], 0),
            ("pricing", "B利润36元", [0], 1),
            ("pricing", "A利润21元，达标；B利润36元", [0], 1),
        ]:
            def change(reply):
                if ("可售" in reply["summary"]) == (role == "inventory") and len(reply["evidence_ids"]) == 5:
                    return dict(summary=text, evidence_ids=[reply["evidence_ids"][n] for n in supplied])
                return reply

            rows = controlled(change)
            self.assertEqual(rows[-1]["data"]["sku"], "A")
            call, = [r for r in rows if "citation_error" in r["data"]]
            self.assertEqual(call["data"]["citation_error"]["missing"], [call["refs"][missing]])
            self.assertEqual(rows[call["seq"] + 1]["data"]["origin"], "fallback")
            call["data"]["citation_error"]["missing"] = []
            with self.assertRaisesRegex(AuditError, "缺少的引用"):
                audit(rows)

    def test_partial_summary_and_swapped_trace(self):
        def change(reply):
            if "可售" in reply["summary"]:
                return dict(summary="B可售210件", evidence_ids=reply["evidence_ids"][1:2])
            return reply
        rows = controlled(change)
        note = next(r for r in rows if r["kind"] == "message")
        self.assertEqual(note["data"]["origin"], "llm")
        note["refs"][1] = note["data"]["evidence_ids"][0] = rows[note["seq"] - 3]["refs"][0]
        with self.assertRaisesRegex(AuditError, "未覆盖"):
            audit(rows)

    def test_single_claim_must_retain_sku_metric_number_and_verdict(self):
        for text, valid, wrong in (
            ("A库存500件", "A主张可售量500件，实际可售300件，主张不成立",
             ["核验结论", "A主张可售量300件，实际可售500件，主张不成立"]),
            ("D限量120件", "D建议限量120件，实际可售250件，库存足够",
             ["建议限量120件，实际可售250件，库存足够", "D建议限量120件，实际可售250件，主张不成立"]),
            ("E限量50件", None, ["E建议限量50件，实际可售10件，主张不成立"]),
        ):
            for mutation in [None, "wrong_id", "add", *wrong]:
                def change_reply(facts):
                    if "summary" in facts:
                        return facts
                    (ref, value), = facts.items()
                    if mutation == "wrong_id":
                        return {"invalid": value}
                    if mutation == "add":
                        return {ref: value + "，库存为10件"}
                    return {ref: mutation or value}

                with self.subTest(text=text, reply=mutation):
                    rows = controlled(change_reply, text)
                    audit(rows)
                    call, = [r for r in rows if r["data"].get("per_resolution")]
                    note = rows[call["seq"] + 1]["data"]
                    if mutation is None:
                        self.assertEqual(note["origin"], "llm")
                        self.assertEqual(note["evidence_ids"], call["refs"])
                        if valid:
                            self.assertEqual(note["text"], valid)
                        else:
                            self.assertIn("E建议限量50件，缺少库存记录", note["text"])
                    else:
                        self.assertEqual(note["origin"], "fallback")
                        self.assertFalse(note["evidence_ids"])
                    self.assertEqual(rows[-1]["data"]["quantity"], 200)

    def test_multi_stock_verdict_alone_is_not_a_complete_reply(self):
        for text in ("A库存300件，B库存210件", "A库存500件，B库存210件"):
            for omit in (False, True):
                def transform(facts):
                    if not omit or "summary" in facts:
                        return facts
                    return {key: value[0] + value.split("，")[-1] for key, value in facts.items()}

                rows = controlled(transform, text)
                audit(rows)
                call, = [r for r in rows if r["data"].get("per_resolution")]
                note = rows[call["seq"] + 1]["data"]
                self.assertEqual(note["origin"], "fallback" if omit else "llm")
                self.assertIn("300", note["text"])
                self.assertIn("210", note["text"])

    def test_multi_claim_key_order_not_value_order(self):
        for text in (SAMPLE, "B利润21元，B利润36元", "A有500件，A限量200件", "E有100件，E有200件"):
            rows = controlled(lambda d: dict(reversed(d.items())), text)
            call, = [r for r in rows if r["data"].get("per_resolution")]
            self.assertEqual(call["data"]["missing_results"], [])
            broken = deepcopy(rows)
            note = broken[call["seq"] + 1]["data"]
            note["text"] = "；".join(reversed(note["text"].split("；")))
            with self.assertRaisesRegex(AuditError, "对应说明"):
                audit(broken)
            for corrupt in (lambda d: dict(zip(d, reversed(d.values()))), lambda d: dict(list(d.items())[:1])):
                rows = controlled(lambda d: d if "summary" in d else corrupt(d), text)
                call, = [r for r in rows if r["data"].get("per_resolution")]
                self.assertEqual(call["data"]["status"], "failed")
                self.assertEqual(rows[-1]["data"]["sku"], "A")

    def test_artifact_cannot_drop_a_resolution_together_with_its_link(self):
        s = start()
        s.apply_event(message(SAMPLE))
        s.finish()
        rows = s.trace.records
        artifact = next(r for r in rows if r["kind"] == "artifact" and "resolutions" in r["data"]["output"])
        artifact["refs"].pop()
        artifact["data"]["output"]["resolutions"].pop()
        with self.assertRaisesRegex(AuditError, "未逐项收录"):
            audit(rows)

    def test_local_limits_follow_the_number_of_checks_not_input_length(self):
        class LocalReply(Model):
            mode = "local-llm"

        for count in (1, 2, 3, 5, 9):
            def respond(payload):
                facts = json.loads(payload["messages"][1]["content"])
                if "verified_summary" in facts:
                    self.assertNotIn("max_tokens", payload)
                    data = dict(summary=facts["verified_summary"], evidence_ids=facts["evidence_ids"])
                else:
                    expected = None if count < 3 else min(384, 48 * count)
                    self.assertEqual(payload.get("max_tokens"), expected)
                    data = facts
                return dict(choices=[dict(message=dict(content=json.dumps(data)))],
                            usage=dict(prompt_tokens=20, completion_tokens=30))

            with self.subTest(count=count), patch.object(Model, "request", side_effect=respond):
                session = start(model=LocalReply(name="controlled"))
                session.apply_event(message("，".join(f"A库存{i}件" for i in range(1, count + 1))))
                session.finish()
                rows = session.trace.records
                audit(rows)
                self.assertEqual(session.metrics()["model_calls"], 5)
                call, = [r["data"] for r in rows if r["data"].get("per_resolution")]
                self.assertEqual(call["status"], "ok")
                if count >= 3:
                    call["output_tokens"] = call["reply_limit"] + 1
                    with self.assertRaisesRegex(AuditError, "上限"):
                        audit(rows)

    def test_claim_archive_replays_raw_replies(self):
        class LocalReply(Model):
            mode = "local-llm"

        folder = ROOT.parent / "claim-review"
        old, new = (read(folder / name) for name in ("before.jsonl", "after.jsonl"))
        self.assertEqual((len(old), len(new)), (8, 8))
        self.assertEqual(sum(row["note"]["origin"] == "llm" for row in old), 2)
        old.extend(read(folder / "batch-before.jsonl"))
        new.extend(read(folder / "batch-after.jsonl"))
        self.assertEqual((len(old), len(new)), (11, 11))
        for before, after in zip(old, new):
            self.assertEqual(before["text"], after["text"])
            self.assertEqual(before["checks"], after["checks"])
        stocks = read(ROOT.parent / "message-scope" / "batch.jsonl")
        self.assertEqual(len(stocks), 4)
        for after in new + stocks:
            session = start(strategy="dynamic")
            session.apply_event(message(after["text"]))
            artifact, = [r for r in session.trace.records if r["kind"] == "artifact"
                         and "resolutions" in r["data"]["output"]]
            output = artifact["data"]["output"]
            self.assertEqual(output["resolutions"], after["checks"])
            refs = artifact["refs"][1:]
            call = after["call"]
            reply = dict(choices=[dict(message=dict(content=after["raw"]))],
                         usage=dict(prompt_tokens=call["input_tokens"], completion_tokens=call["output_tokens"]))
            model = LocalReply(name=call["model"])
            with patch.object(Model, "request", return_value=reply) as request:
                note = model.describe(session.trace, call["role"], {}, "", refs, output=output)
            self.assertEqual(request.call_args.args[0]["messages"], after["messages"])
            self.assertEqual(note, after["note"])
            self.assertEqual(note["origin"], "llm")
            self.assertEqual(session.trace.records[-1]["data"], call)
            self.assertEqual(call["missing_results"], [])
        rows = read(folder / "trace.jsonl")
        audit(rows)
        self.assertEqual(rows[-1]["data"]["sku"], "B")
        self.assertEqual(sum(r["kind"] == "model_call" for r in rows), 11)

    def test_recorded_pair(self):
        for version, count, failures, billed in (
                ("before", 4, 1, (906, 336)), ("after", 2, 0, (737, 353))):
            rows = read(ROOT / version / "trace.jsonl")
            audit(rows)
            session, = [r["data"] for r in rows if r["kind"] == "session"]
            self.assertEqual((session["strategy"], session["max_turns"], session["model_mode"]),
                             ("reuse", 5, "local-llm"))
            event, = [r["data"] for r in rows if r["kind"] == "event" and r["data"]["type"] == "message"]
            self.assertEqual((event["text"], len(event["claims"])), (SAMPLE, 4))
            checks = [r["data"] for r in rows if r["kind"] == "resolution"]
            self.assertEqual(len(checks), count)
            self.assertEqual({(r["claimed"], r["verified"], r["status"]) for r in checks},
                             {(500, 300, "rejected"), (300, 300, "verified")})
            calls = [r["data"] for r in rows if r["kind"] == "model_call"]
            self.assertEqual(len(calls), 5)
            self.assertEqual(sum(c["status"] == "failed" for c in calls), failures)
            self.assertEqual(tuple(sum(c[k] for c in calls) for k in ("input_tokens", "output_tokens")), billed)
            plan = rows[-1]["data"]
            self.assertEqual((plan["sku"], plan["quantity"], plan["margin"]), ("A", 200, 2100))
