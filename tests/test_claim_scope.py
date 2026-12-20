"""Interventions must not borrow the wrong warehouse, product or constraint."""
import unittest
from itertools import product
from pathlib import Path

from promotion.audit import audit
from promotion.brief import explain
from promotion.claims import parse_message
from promotion.data import Catalog
from promotion.engine import Session, SESSION_STRATEGIES
from promotion.grounding import check_summary, missing_results
from promotion.model import Model
from promotion.scenarios import message, update
from promotion.score import read


ROOT = Path(__file__).resolve().parents[1] / "evidence/scheduling/scope"


def start(strategy="reuse", turns=20):
    catalog = Catalog()
    s = Session(catalog, catalog.defaults, Model(), strategy, turns)
    s.start()
    return s


def review(s):
    return explain(s.trace.index, s.current_ids()["planner"])


class ClaimScopeTests(unittest.TestCase):
    def test_wrong_region_cannot_use_up_turns_needed_for_real_update(self):
        for strategy in SESSION_STRATEGIES:
            s = start(strategy, 6)
            draft = s.current_ids()
            s.apply_event(message("华南，A库存300件，B有150件，活动可以卖150件。"))
            self.assertEqual((s.turn, s.current_ids()), (3, draft))
            self.assertEqual(len(s.trace.records[-1]["data"]["clauses"]), 3)
            s.apply_event(update(coupon=3500))
            final = s.finish()
            self.assertEqual((final["sku"], final["available"], final["margin"]), ("B", 210, 2100))
            self.assertEqual(final["artifact_ids"]["inventory"], draft["inventory"])
            self.assertEqual(s.turn, 6 if strategy == "round-robin" else 5)
            audit(s.trace.records)

    def test_region_heading_is_not_lost_across_pasted_rows(self):
        catalog = Catalog()
        for region, other in (("华东", "华南"), ("华南", "华东")):
            for title in (other, other + "：", other + "地区:", "华北：", "华东和华南："):
                for newline in ("\n", "\r\n"):
                    rows = [title, "A库存120件", "B库存150件", region + "：", "C库存110件"]
                    claims, unclear = parse_message(newline.join(rows), catalog, region)
                    self.assertEqual([r["sku"] for r in claims], ["C"])
                    self.assertEqual(len(unclear), 2)
            claims, _ = parse_message(other + "：\nA库存120件\n\nB库存150件", catalog, region)
            self.assertEqual([r["sku"] for r in claims], ["B"])
        for strategy in SESSION_STRATEGIES:
            s = start(strategy, 6)
            s.apply_event(message("华南：\nA库存120件\nB库存150件"))
            self.assertEqual(s.turn, 3)
            self.assertTrue(s.preview_update({"coupon": 3500})["fits"])
            s.apply_event(update(coupon=3500))
            self.assertEqual(s.finish()["sku"], "B")
            audit(s.trace.records)

    def test_warehouse_section_covers_first_and_subsequent_rows(self):
        catalog = Catalog()
        for region, other in (("华东", "华南"), ("华南", "华东")):
            for header in (other + "仓", other + "仓库", other + "区仓库库存明细", other + "库存",
                           "【" + other + "仓】", "华东、华南", "华东，华南", "北京仓", "华北仓"):
                for break_after in ("", "\n", "\r\n"):
                    text = header + "：" + break_after + "A库存120件\nB库存150件\n" + region + "仓：C库存110件"
                    claims, unclear = parse_message(text, catalog, region)
                    self.assertEqual([q["sku"] for q in claims], ["C"], text)
                    self.assertEqual(len(unclear), 2, text)
            text = f"{other}仓：\nA库存120件\n{region}B库存210件\nC库存110件\n\nD库存250件"
            claims, unclear = parse_message(text, catalog, region)
            self.assertEqual([q["sku"] for q in claims], ["B", "D"])
            self.assertEqual(len(unclear), 2)
            self.assertEqual(len(parse_message("A库存300件", catalog, region)[0]), 1)

    def test_pasted_annotations_keep_their_warehouse_until_reset(self):
        catalog = Catalog()
        for region, other in (("华东", "华南"), ("华南", "华东")):
            headers = ("{}仓（第二批）", "{}仓 12月20日", "{}库", "{}仓库库存表（单位：件）", "【{}仓】",
                       "{}仓库存明细", "{}仓(已核实)", "当前区域：{}仓", "{}仓-库存表", "{}库存如下",
                       "{}仓库 2026-12-20", "{}地区仓")
            for template, sep, sku, newline in product(
                    headers, ("：", ":", "：\n", "\n"), catalog.products, ("\r\n", "\n")):
                data = newline.join([template.format(other) + sep + sku + "有333件", "B有150件",
                                     template.format(region) + sep + sku + "库存123件", "D库存456件"])
                claims, unclear = parse_message(data, catalog, region)
                self.assertEqual([(q["sku"], q["claimed"]) for q in claims], [(sku, 123), ("D", 456)], data)
                self.assertEqual(len(unclear), 2, data)
            for header in ("上海仓，", "地区：上海\n", "北京仓（待核实）：", "华南仓/华东仓：",
                           "【" + other + "仓】", other + "仓库 ", other + "仓"):
                data = header + "A有120件\nB有150件\n\nC库存110件"
                claims, unclear = parse_message(data, catalog, region)
                self.assertEqual([q["sku"] for q in claims], ["C"], data)
                self.assertEqual(len(unclear), 2, data)

    def test_message_comparisons_replay_all_strategies(self):
        folder = ROOT.parent / "message-scope"
        pairs = read(folder / "comparison.jsonl")
        texts = {pair["text"] for pair in pairs}
        self.assertEqual(len(texts), 9)
        self.assertCountEqual([(p["text"], p["strategy"]) for p in pairs], product(texts, SESSION_STRATEGIES))
        for pair in pairs:
            s = start(pair["strategy"], 6)
            s.apply_event(message(pair["text"]))
            event = next(r["data"] for r in s.trace.records
                         if r["kind"] == "event" and r["data"]["type"] == "message")
            result = dict(claims=event["claims"], turns=s.turn)
            if s.preview_update({"coupon": 3500})["fits"]:
                s.apply_event(update(coupon=3500))
            result.update(coupon=s.constraints.coupon, sku=s.finish()["sku"])
            self.assertEqual(result, pair["after"], pair["text"])
            audit(s.trace.records)
        for name, failures in (("prior", 1), ("trace", 0)):
            records = read(folder / (name + ".jsonl"))
            audit(records)
            calls = [r["data"] for r in records if r["kind"] == "model_call"]
            self.assertEqual(len(calls), 10)
            self.assertEqual(sum(c["status"] == "failed" for c in calls), failures)
            self.assertEqual(records[-1]["data"]["sku"], "B")

    def test_region_switch_in_one_line_and_following_row(self):
        catalog = Catalog()
        for region, first, stop, label, colon, tail in product(
                catalog.regions, catalog.regions, "，,；;。！？\n",
                ("仓", "仓库", "仓库存", "仓（今日）", "地区", "库存表", ""), "：:", "\n，；。"):
            second = next(a for a in catalog.regions if a != first)
            text = (f"{first}{label}{colon}A库存120件{stop}"
                    f"{second}{label}{colon}B库存210件{tail}C库存110件")
            claims, _ = parse_message(text, catalog, region)
            expected = ["B", "C"] if region == second else ([] if stop == "？" else ["A"])
            self.assertEqual([q["sku"] for q in claims], expected, text)
        for header in ("华南仓 ", "华南仓", "华南仓库"):
            for prefix in ("", "华东仓：A库存300件。"):
                text = prefix + header + "Ｂ库存１５０件\nＣ库存１１０件"
                self.assertEqual([q["sku"] for q in parse_message(text, catalog, "华东")[0]],
                                 ["A"] if prefix else [], text)
                self.assertEqual([q["sku"] for q in parse_message(text, catalog, "华南")[0]], ["B", "C"])
        for item in ("B库存：150件", "B：库存150件"):
            self.assertFalse(parse_message("华南，A库存120件；" + item, catalog, "华东")[0])

    def test_tag_questions_and_uncertain_claims_preserve_the_budget(self):
        for strategy in SESSION_STRATEGIES:
            s = start(strategy, 6)
            draft = s.current_ids()
            for tail in ("对吗？", "是真的吗？", "对不对?", "对吧", "暂未核实", "待确认", "还没确认"):
                event = message("A库存500件，限量400件，" + tail)
                self.assertEqual(s.preview_message(event)["turns"], 0)
                s.apply_event(event)
                self.assertEqual(s.current_ids(), draft)
                self.assertEqual(len(s.trace.records[-1]["data"]["clauses"]), 2)
            self.assertEqual(s.turn, 3)
            s.apply_event(update(coupon=3500))
            self.assertEqual(s.finish()["sku"], "B")
            audit(s.trace.records)
        claims, unclear = parse_message("A库存300件。B有150件，对吗？C有110件", Catalog(), "华东")
        self.assertEqual([q["sku"] for q in claims], ["A", "C"])
        self.assertEqual(len(unclear), 1)

    def test_full_width_values_keep_original_and_exact_cents(self):
        s = start()
        text = "Ａ库存３００件，单件利润－１．５０元；Ｂ限量２１０件"
        s.apply_event(message(text))
        event = next(r["data"] for r in s.trace.records if r["data"].get("type") == "message")
        self.assertEqual(event["text"], text)
        self.assertEqual([q["claimed"] for q in event["claims"]], [300, -150, 210])
        self.assertEqual(s.finish()["quantity"], 200)
        audit(s.trace.records)
        for invalid in ("Ａ不能卖２００件", "Ｂ利润１．００１元", "Ｃ限量０件", "Ａ可售３００件？"):
            self.assertFalse(parse_message(invalid, s.catalog, "华东")[0])

    def test_warehouse_heading_preserves_budget_and_disagreement_scope(self):
        for strategy in SESSION_STRATEGIES:
            s = start(strategy, 6)
            s.apply_event(message("华南仓：\nA库存120件\nB库存150件"))
            self.assertEqual(s.turn, 3)
            self.assertFalse(s.corrections)
            self.assertTrue(s.preview_update({"coupon": 3500})["fits"])
            s.apply_event(update(coupon=3500))
            self.assertEqual(s.finish()["sku"], "B")
            audit(s.trace.records)
        s = start()
        s.apply_event(message("华东仓：\nA库存300件\nA库存120件"))
        self.assertEqual([s.trace.index[r]["data"]["status"] for r in s.corrections], ["verified", "rejected"])
        s.finish()
        audit(s.trace.records)

    def test_both_directions_and_explicit_region_switch(self):
        catalog = Catalog()
        for region, other in (("华东", "华南"), ("华南", "华东")):
            for sku in catalog.priority:
                for prefix in (other, other + "地区：", other + "，", "华北，", "华东和华南，"):
                    text = f"{prefix}{sku}库存300件，利润21元；B有150件，{region}C可售110件"
                    claims, unclear = parse_message(text, catalog, region)
                    self.assertEqual([r["sku"] for r in claims], ["C"], text)
                    self.assertEqual(len(unclear), 3)
                claims, unclear = parse_message(f"商品{sku}在{other}有210件。B有150件", catalog, region)
                self.assertEqual([r["sku"] for r in claims], ["B"])
                self.assertEqual(len(unclear), 1)

    def test_single_subject_checks_each_metric_without_changing_the_limit(self):
        for strategy in SESSION_STRATEGIES:
            s = start(strategy, 6)
            s.apply_event(message("A的可售库存是300件，单件利润是36元，建议限量400件"))
            rows = [s.trace.index[i]["data"] for i in s.corrections]
            self.assertEqual({r["metric"]: (r["status"], r["verified"]) for r in rows},
                             {"stock": ("verified", 300), "quantity": ("rejected", 300),
                              "margin": ("rejected", 2100)})
            final = s.finish()
            self.assertEqual((final["sku"], final["quantity"], final["margin"]), ("A", 200, 2100))
            audit(s.trace.records)

    def test_ambiguous_does_not_imply_the_last_product(self):
        catalog = Catalog()
        for text in ("A有300件，B有210件，利润36元", "华东A有300件，华东B有210件，利润36元",
                     "A，B，利润36元", "A有300件，B的库存不详，利润36元", "A有300件。利润36元",
                     "A有300件，利润36元？", "A有300件，利润不是36元", "A有300件，利润36.001元"):
            claims, unclear = parse_message(text, catalog, "华东")
            self.assertFalse(any(r["metric"] == "margin" for r in claims), text)
            self.assertTrue(unclear, text)

    def test_conflicts_follow_only_current_evidence(self):
        s = start()
        s.apply_event(message("A库存500件，A利润36元，E库存999件，A限量120件"))
        s.apply_event(message("A库存600件，A利润21元，E库存100件，A限量180件"))
        groups = review(s)["conflicts"]
        self.assertEqual(len(groups), 3)
        self.assertEqual({(g["sku"], g["metric"], g["verified"]) for g in groups},
                         {("A", "stock", 300), ("A", "margin", 2100), ("E", "stock", None)})
        for group in groups:
            self.assertEqual(len(group["claims"]), 2)
            self.assertIn(group["fact"], s.trace.index)
            for claim in group["claims"]:
                for ref in claim["refs"]:
                    self.assertIn(ref, s.corrections)
        s.apply_event(update(coupon=3500))
        self.assertEqual([g["metric"] for g in review(s)["conflicts"]], ["stock", "stock"])
        s.apply_event(update(region="华南"))
        self.assertNotIn("conflicts", review(s))
        s.finish()
        audit(s.trace.records)

    def test_two_unknown_values_need_two_distinguishable_replies(self):
        s = start()
        s.apply_event(message("E有999件，E有100件"))
        output = next(r["data"]["output"] for r in s.trace.records
                      if r["kind"] == "artifact" and "resolutions" in r["data"]["output"])
        note = next(r["data"]["text"] for r in s.trace.records
                    if r["kind"] == "message" and "999 件" in r["data"]["text"])
        self.assertTrue(check_summary(note, output))
        self.assertEqual(missing_results(note, output), [])
        self.assertEqual(missing_results(note.split("；")[0], output), [output["resolutions"][1]["id"]])
        self.assertFalse(check_summary("E 缺少可核实资料，主张暂缓采纳", output))

    def test_before_after_pairs_and_actual_calls(self):
        for prefix in ("", "model-"):
            before, after = [read(ROOT / (prefix + side) / "results.jsonl") for side in ("before", "after")]
            self.assertEqual(len(before), 1 if prefix else 3)
            self.assertEqual(len(before), len(after))
            for old, new in zip(before, after):
                for k in ("case", "events", "budget"):
                    self.assertEqual(old[k], new[k])
                for side, result in (("before", old), ("after", new)):
                    rows = read(ROOT / (prefix + side) / result["trace"])
                    meta, = (r["data"] for r in rows if r["kind"] == "session")
                    self.assertEqual((meta["strategy"], meta["max_turns"]), ("reuse", result["budget"]))
                    inputs = [r["data"] for r in rows if r["kind"] == "event"][1:]
                    self.assertEqual(len(inputs), len(result["events"]))
                    for given, logged in zip(result["events"], inputs):
                        self.assertEqual(logged["text"], given.get("message", ""))
                        self.assertEqual(logged.get("changes"), given.get("changes"))
                    self.assertEqual(rows[-1]["data"]["sku"], result["sku"])
                    calls = [r["data"] for r in rows if r["kind"] == "model_call"]
                    self.assertEqual(len(calls), result["model_calls"])
                    self.assertEqual(sum(c["status"] == "failed" for c in calls), result["failed_model_calls"])
                    for k in ("input_tokens", "output_tokens"):
                        self.assertEqual(sum(c[k] for c in calls) if calls else None, result[k])
                    if side == "after":
                        audit(rows)
                        out = rows[-1]["data"]
                        report = explain({r["id"]: r for r in rows}, out["artifact_ids"]["planner"])
                        self.assertEqual(report.get("conflicts", []), result["conflicts"])
                if new["case"] == "region":
                    self.assertEqual((old["status"], old["turns"], new["sku"], new["turns"]),
                                     ("blocked", 6, "B", 5))
