"""Controlled model replies. No network calls or simulated usage totals in evidence."""
import json
from unittest.mock import patch
import unittest

from promotion.agents import rule_summary, verification_note
from promotion.trace import Trace
from promotion.audit import AuditError, audit
from promotion.grounding import assess_explanations, check_summary, missing_results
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
    def test_session_prompt_does_not_change_archived_model_defaults(self):
        from promotion.local_model import LocalModel

        with patch.object(LocalModel, "__init__", return_value=None):
            active = Model.from_env(False, "local-model")
        self.assertEqual(active.single_margin_instruction, LocalModel.session_margin_instruction)
        self.assertEqual(LocalModel.single_margin_instruction, LocalModel.numbered_price_instruction)

    def test_profit_comparison_includes_claim_verified_amount_and_verdict(self):
        from promotion.local_model import LocalModel

        class LocalFixture(Model):
            mode = "local-llm"
            single_margin_instruction = LocalModel.session_margin_instruction

        def explain(claimed, replacement=None):
            row = dict(id="r0071", metric="margin", sku="A", claimed=claimed, verified=4100,
                       status="verified" if claimed == 4100 else "rejected", proof="r0001")
            output = dict(resolutions=[row])
            trace = Trace()
            trace.add("resolution", row, record_id=row["id"])

            def answer(payload):
                self.assertEqual(payload["messages"][0]["content"], LocalModel.session_margin_instruction)
                data = json.loads(payload["messages"][1]["content"])
                self.assertEqual(data[row["id"]]["商品"], "A")
                self.assertEqual(data[row["id"]]["实际利润"], "41.00元")
                if replacement is not None:
                    data[row["id"]] = replacement
                return dict(choices=[dict(message=dict(content=json.dumps(data)))],
                            usage=dict(prompt_tokens=70, completion_tokens=30))

            with patch.object(LocalFixture, "request", side_effect=answer):
                result = LocalFixture().describe(trace, "定价与利润", {}, rule_summary(output),
                                                 [row["id"]], output=output)
            return result["origin"]

        for claimed in (4099, 4100, 4101):
            self.assertEqual(explain(claimed), "llm")
        self.assertEqual(explain(4100, ["A", 41.00, "元", 41.00, "元"]), "fallback")
        self.assertEqual(explain(4100, "利润与实际不符，主张不成立"), "fallback")
        self.assertEqual(explain(4100, "A主张利润41元，实际利润41元，主张不成立"), "fallback")
        self.assertEqual(explain(4101, "A主张利润41.01元，实际利润41元，主张成立"), "fallback")
        original = {"商品": "A", "主张利润": "41.00元", "实际利润": "41.00元", "结论": "主张成立"}
        self.assertEqual(explain(4100, original), "llm")
        for k, v in [("商品", "B"), ("主张利润", "40.99元"), ("实际利润", "41.01元"), ("结论", "主张不成立")]:
            self.assertEqual(explain(4100, {**original, k: v}), "fallback")
            self.assertEqual(explain(4100, {key: value for key, value in original.items() if key != k}), "fallback")

    def test_combination_and_stock_labels_require_one_complete_reply(self):
        from types import SimpleNamespace
        from promotion.joint import ReplyTape
        from promotion.portfolio import Request, preference_call

        req = Request(preference="利润优先")
        message = dict(role="assistant", content="利润")
        good = dict(message=message, finish_reason="stop")
        for choices, tokens in [
            ([good], 2), ([dict(message=message)], 2), ([good, good], 2),
            ([dict(good, finish_reason="length")], 2), ([dict(good, finish_reason=None)], 2),
            ([dict(message=dict(message, refusal="拒绝"))], 2),
            ([dict(message=dict(message, role="user"))], 2),
            ([dict(message=dict(message, tool_calls=[{}]))], 2),
            ([dict(message=dict(content=" "))], 2), ([good], 0), ([good], True),
        ]:
            with self.subTest(choices=choices, tokens=tokens):
                valid = choices in ([good], [dict(message=message)]) and tokens == 2
                result = dict(choices=choices, usage=dict(prompt_tokens=80, completion_tokens=tokens))
                model = SimpleNamespace(mode="local-llm", name="fixture", request=lambda _: result)
                tape = ReplyTape(model)
                for source in (model, tape):
                    decision = preference_call(req, source)
                    self.assertEqual(decision["route"], "agreement" if valid else "unavailable")
                    self.assertEqual(decision["goal"], "profit" if valid else None)
                self.assertEqual(tape.label("分类", "多赚钱", []), "利润" if valid else None)
                archived = ReplyTape(None, dict(mode=tape.mode, name=tape.name, calls=tape.log))
                self.assertEqual(preference_call(req, archived), decision)
                self.assertEqual(archived.label("分类", "多赚钱", []), "利润" if valid else None)

    def test_planner_response_has_one_answer_and_unambiguous_numbers(self):
        output = dict(sku="B", quantity=196, status="ready", margin=2100,
                      judgments=dict(selection="r0007"))
        base = {"summary": rule_summary(output), "evidence_ids": ["r0007"]}
        model = Model("http://model.invalid", "controlled")

        def answer(value, *, count=1, reason="stop", header=None):
            raw = json.dumps(value, ensure_ascii=False)
            if header is not None:
                raw = chr(96) * 3 + header + "\n" + raw + "\n" + chr(96) * 3
            trace = Trace()
            trace.add("judgment", {}, record_id="r0007")
            reply = {"choices": [{"message": {"content": raw}, "finish_reason": reason}] * count,
                     "usage": {"prompt_tokens": 35, "completion_tokens": 28}}
            with patch.object(Model, "request", return_value=reply):
                note = model.describe(trace, "活动策划", {}, base["summary"], ["r0007"], output=output)
            return note["origin"], trace.records[-1]["data"].get("missing_results")

        self.assertEqual(answer(base, header="JSON"), ("llm", []))
        self.assertEqual(answer(dict(base, summary="选择Ｂ，限量１９６件，单件利润２１．００元")), ("llm", []))
        self.assertEqual(answer(dict(base, summary="选择B")), ("llm", ["限量", "单件利润"]))
        for value in (dict(base, advice="选C"), dict(base, evidence_ids=["r0007", "r0007"]),
                      dict(base, summary="B限量196件，单件利润2¹元"),
                      dict(base, summary="B限量¹⁹⁶件，单件利润21元"),
                      dict(base, summary="B限量196件，单件利润㉑元")):
            self.assertEqual(answer(value)[0], "fallback", value)
        for opts in (dict(count=2), dict(reason="length"), dict(header="json 选择 C")):
            self.assertEqual(answer(base, **opts)[0], "fallback", opts)

    def test_reassessment_checks_binding_even_if_all_values_are_present(self):
        session, _ = probe("华东", "pricing", "A利润21元，达标；B利润36元，达标；"
                           "C利润37元，达标；D利润15元，达标；E利润51元，达标")
        records = session.trace.records
        msg = next(r for r in records if r["kind"] == "message" and r["data"]["speaker"] == "pricing")
        call = records[msg["seq"] - 3]
        call["data"]["per_price"] = True
        rows = session.artifacts["pricing"].output["rows"]
        ids = [r["fact_id"] for r in rows.values()]
        msg["data"]["evidence_ids"] = ids
        msg["refs"] = [msg["refs"][0], *ids]

        def complete():
            return assess_explanations(records, "llm")["model_verified"]

        self.assertTrue(complete())
        original = msg["data"]["text"]
        msg["data"]["text"] = "；".join(reversed(original.split("；")))
        self.assertFalse(complete())
        msg["data"]["text"] = original
        for invalid in (ids[::-1], ids + ids[:1], [None], [[]], None, "r0007"):
            msg["data"]["evidence_ids"] = invalid
            msg["refs"] = [msg["refs"][0], *(invalid or [])]
            self.assertFalse(complete())

    def test_local_single_price_keeps_product_verdict_and_evidence_together(self):
        class LocalAnswer(Model):
            mode = "local-llm"

        model = LocalAnswer()
        for sku, coupon, floor, margin in (("D", 2100, 1402, 1400), ("A", 4326, 1500, -226),
                                           ("D", 3500, 0, 0), ("C", 3847, 1853, 1853)):
            row = dict(fact_id="r0009", margin=margin, eligible=margin >= floor)
            output = dict(coupon=coupon, min_margin=floor, rows={sku: row})
            fallback = rule_summary(output)
            verdict = "达标" if row["eligible"] else "不达标"
            result = {"商品": sku, "单件利润": f"{margin / 100:.2f}元", "结论": verdict}

            def answer(text, ref="r0009"):
                trace = Trace()
                trace.add("fact", row, record_id="r0009")
                raw = json.dumps({ref: text})
                reply = {"choices": [{"message": {"content": raw}}],
                         "usage": {"prompt_tokens": 10, "completion_tokens": 8}}
                with patch.object(LocalAnswer, "request", return_value=reply) as request:
                    note = model.describe(trace, "定价与利润", {}, fallback, ["r0009"], output=output)
                request.assert_called_once()
                sent = json.loads(request.call_args.args[0]["messages"][1]["content"])
                self.assertEqual(sent, {"r0009": result})
                call = trace.records[-1]["data"]
                self.assertTrue(call["per_price"])
                self.assertEqual(call["status"], "ok" if note["origin"] == "llm" else "failed")
                return note

            valid = answer(result)
            self.assertEqual(valid["origin"], "llm")
            self.assertEqual(valid["evidence_ids"], ["r0009"])
            self.assertTrue(check_summary(valid["text"], output))
            self.assertEqual(missing_results(valid["text"], output), [])
            missing = [{k: v for k, v in result.items() if k != omit} for omit in result]
            for text in (*missing, fallback.split("。")[0], {**result, "商品": "E"},
                         {**result, "结论": "不达标" if row["eligible"] else "达标"},
                         {**result, "单件利润": f"{(margin + 1) / 100:.2f}元"},
                         {**result, "单件利润": f"{-margin / 100:.2f}元"} if margin else None,
                         {**result, "库存": "100件"}, {**result, "优惠券": "99元"}):
                with self.subTest(sku=sku, text=text):
                    note = answer(text)
                    self.assertEqual(note["origin"], "fallback")
                    self.assertFalse(note["evidence_ids"])
                    self.assertIn("使用规则说明", note["text"])
            self.assertEqual(answer(result, "r0008")["origin"], "fallback")

    def test_compact_plan_variants_require_exact_result(self):
        for sku in ("C", "P00003"):
            output = dict(status="ready", sku=sku, quantity=87, margin=1853)
            for text in (f"商品 {sku} 的限量为 87 件，单件利润是 18.53 元",
                         f"选择{sku}活动限量：87件；每件利润为18.53元",
                         f"选用商品{sku}限量是87件。每件利润18.53元"):
                with self.subTest(text=text):
                    self.assertTrue(check_summary(text, output))
                    self.assertEqual(missing_results(text, output), [])
                    for old, new in ((sku, "B"), ("87", "88"), ("18.53", "18.52"),
                                     ("利润", "售价"), ("件", "元"), ("18.53", "-18.53")):
                        self.assertFalse(check_summary(text.replace(old, new, 1), output))
                    self.assertFalse(check_summary(text + "，库存不足", output))
                    self.assertFalse(check_summary(text, dict(status="blocked")))

    def test_compact_planner_summary_keeps_all_three_checks(self):
        plan = dict(status="ready", sku="C", quantity=103, margin=1936)
        original = "C 限量 103 件，单件利润 19.36 元"
        for sku in ("C", "P00003"):
            output = dict(plan, sku=sku)
            for prefix in ("限量", "活动限量"):
                text = original.replace("C", sku).replace("限量", prefix)
                self.assertTrue(check_summary(text, output))
                self.assertEqual(missing_results(text, output), [])
                self.assertFalse(check_summary(text, {"status": "blocked"}))
                for field, wrong in ((sku, "B"), ("103", "113"), ("103", "10 3"),
                                     ("19.36", "19.35"), ("19.36", "-19.36"),
                                     ("单件利润", "总利润"), ("件", "元")):
                    self.assertFalse(check_summary(text.replace(field, wrong, 1), output))
                for extra in ("，利润 25 元", "，库存充足", "，改选 B", "，E 已核实"):
                    self.assertFalse(check_summary(text + extra, output))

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
