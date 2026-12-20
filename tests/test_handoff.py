"""Independent planner inputs, trace integrity and partial conversations."""
from copy import deepcopy
from itertools import product
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from promotion.audit import audit, AuditError
from promotion.data import Catalog, read_json, same_value
from promotion.engine import Session, SESSION_STRATEGIES
from promotion.grounding import assess_explanations, check_summary
from promotion.independent import run_independent
from promotion.model import Model
from promotion.scenarios import message, update
from promotion.score import read
from promotion.web import EVIDENCE, Workspace


INPUTS = EVIDENCE / "independent"
ROLES = ("inventory", "pricing")


def business(output):
    return {k: v for k, v in output.items() if k != "judgments"}


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.catalog = Catalog()
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.paths = {r: INPUTS / (r + ".json") for r in ROLES}

    def plan(self, n=210):
        c = self.catalog.defaults.update(dict(quantity=n, coupon=3500), self.catalog.regions)
        return run_independent(self.catalog, Model(), "planner", c, [], *self.paths.values())

    def test_single_sku_explanation_and_amounts(self):
        def reply(payload):
            facts = json.loads(payload["messages"][1]["content"])
            if "verified_summary" in facts:
                text = facts["verified_summary"]
                if invalid:
                    text = text.replace("14.99 元", "15 元")
                content = json.dumps(dict(summary=text, evidence_ids=facts["evidence_ids"]))
            else:
                key, = facts
                self.assertEqual(facts[key], "华南，B可售150件")
                content = json.dumps({key: "华南，B可售151件" if invalid else facts[key]})
            return {"choices": [{"message": {"content": content}}]}

        model = Model("http://model.invalid", "controlled")
        for role, sku, changes in (("inventory", "B", dict(region="华南")), ("pricing", "D", dict(coupon=2001))):
            constraints = self.catalog.defaults.update(changes, self.catalog.regions)
            for invalid in (False, True):
                with self.subTest(role=role, invalid=invalid), patch.object(Model, "request", side_effect=reply):
                    _, trace = run_independent(self.catalog, model, role, constraints, [sku])
                    self.assertEqual(trace.records[-1]["data"]["origin"], "fallback" if invalid else "llm")

    def test_stock_annotation_requires_correct_sku_region_count_and_reference(self):
        model = Model("http://model.invalid", "controlled")
        c = self.catalog.defaults.update(dict(region="华南"), self.catalog.regions)
        for bad in ("华东，B可售150件", "B可售150件", "华南，可售150件", "华南，A可售150件",
                    "华南，B可售151件", "华南，B库存待核实", "已核对当前产物", None):
            def respond(payload):
                ref, = json.loads(payload["messages"][1]["content"])
                content = json.dumps({ref: bad} if bad else {"other": "华南，B可售150件"})
                return dict(choices=[dict(message=dict(content=content))])
            with self.subTest(text=bad), patch.object(Model, "request", side_effect=respond):
                result, trace = run_independent(self.catalog, model, "inventory", c, ["B"])
                self.assertEqual(result.output["rows"]["B"]["available"], 150)
                self.assertEqual(trace.records[-1]["data"]["origin"], "fallback")

    def test_replay_changed_input_annotations_and_archive(self):
        # Recheck stored raw answers with no model requests. Test both live output and restart.
        path = EVIDENCE.parent / "scheduling/input-review/model.jsonl"
        samples = [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]
        self.assertEqual({(r["sku"], r["region"]) for r in samples if r["role"] == "inventory"},
                         set(product(self.catalog.priority, self.catalog.regions)))
        self.assertEqual(sum(r["role"] == "pricing" for r in samples), 6)
        model = Model("http://model.invalid", "replay")
        workspace = Workspace(self.catalog, model, self.folder)
        for sample in samples:
            data = sample["after"]
            def respond(payload):
                usage = dict(prompt_tokens=data["call"]["input_tokens"], completion_tokens=data["call"]["output_tokens"])
                return dict(choices=[dict(message=dict(content=data["raw"]))], usage=usage)
            payload = dict(role=sample["role"], sku=sample["sku"])
            if sample["role"] == "inventory":
                payload.update(region=sample["region"])
            else:
                payload.update(coupon=f'{sample["coupon"] / 100:.2f}', min_margin="15")
            with self.subTest(payload=payload), patch.object(Model, "request", side_effect=respond):
                view = workspace.spot(payload)
                self.assertEqual(view["output"]["rows"][sample["sku"]], sample["output"])
                self.assertEqual(view["records"][-1]["data"], data["message"])
                self.assertTrue(view["assessment"]["model_verified"])
        fresh = Workspace(self.catalog, model, self.folder)
        self.assertEqual(fresh.archive_errors, {})
        self.assertEqual(len(fresh.views), len(samples))
        for view in fresh.views.values():
            self.assertTrue(assess_explanations(view["records"], view["mode"])["model_verified"])

    def test_imported_rows_keep_both_sources_and_one_dispatch(self):
        for n in (200, 210, 211):
            result, trace = self.plan(n)
            rows = trace.walk(result.id)
            self.assertEqual([r["data"]["role"] for r in rows if r["kind"] == "dispatch"], ["planner"])
            self.assertEqual(result.output["pending_skus"], ["E"])
            self.assertEqual(result.output["sku"], "B" if n <= 210 else None)
            for kind, source, label in (("inventory", "stock:B:华东", "region"),
                                        ("pricing", "product:B", "coupon")):
                row = next(r for r in rows if r["data"].get("judgment") == "supplied_" + kind
                           and source in r["refs"])
                refs = [trace.index[r]["data"] for r in row["refs"]]
                self.assertEqual(refs[0]["snapshot"], self.catalog.dataset)
                self.assertEqual(Path(refs[1]["source"]), self.paths[kind])
                self.assertEqual(refs[1]["locator"], "output.rows.B")
                self.assertEqual(refs[2]["field"], label)
            pending = next(r for r in rows if "missing:E:华东" in r["refs"])
            self.assertEqual(pending["data"]["status"], "pending")

    def test_malformed_or_stale_input_never_reaches_description(self):
        cases = [
            ("inventory", "B", dict(available=211)), ("inventory", "E", dict(available=500, warehouse="EC")),
            ("inventory", "B", dict(warehouse="SC")), ("inventory", "B", dict(available=210.0)),
            ("pricing", "A", dict(formula=[9900, 3500, 4000, 800], margin=1600, eligible=True, max_coupon=3600)),
            ("pricing", "B", dict(eligible=1)), ("pricing", "B", dict(max_coupon=4000)),
            ("pricing", "B", dict(fact_id="r0009")), ("pricing", "B", dict(formula=[12900.0, 3500, 6500, 800])),
            ("pricing", "B", dict(formula=None)), ("pricing", "D", dict(pay_price=False)),
        ]
        for role, sku, change in cases:
            with self.subTest(change=change), patch.object(Model, "describe") as describe:
                data = read_json(INPUTS / (role + ".json"))
                data["output"]["rows"][sku].update(change)
                path = self.paths[role] = self.folder / (role + ".json")
                path.write_text(json.dumps(data), encoding="utf-8-sig")
                with self.assertRaisesRegex(ValueError, "商品 " + sku):
                    self.plan(211)
                describe.assert_not_called()
                self.paths[role] = INPUTS / (role + ".json")

    def test_missing_rows_null_values_and_repeated_keys(self):
        inv = read_json(self.paths["inventory"])
        rows = inv["output"]["rows"]
        path = self.paths["inventory"] = self.folder / "input.json"
        del rows["E"]["available"]
        for content in ("null", "[]", '{"role":"inventory","role":"pricing"}', json.dumps(inv),
                        json.dumps(dict(inv, output=dict(region="华东", rows={"A": []})))):
            path.write_text(content, encoding="utf-8")
            with self.assertRaises(ValueError):
                self.plan()

    def test_full_sessions_match_independent_inputs(self):
        for region, coupon, minimum in product(self.catalog.regions, (0, 2000, 3500, 4101, 14900), (0, 1500, 2101)):
            c = self.catalog.defaults.update(dict(region=region, coupon=coupon, min_margin=minimum),
                                             self.catalog.regions)
            for role in ROLES:
                a, _ = run_independent(self.catalog, Model(), role, c)
                path = self.paths[role] = self.folder / (role + ".json")
                path.write_text(json.dumps(dict(role=role, output=a.output)), encoding="utf-8-sig")
            for n in (1, 110, 120, 150, 151, 210, 211, 250, 300, 301):
                current = c.update(dict(quantity=n), self.catalog.regions)
                solo, _ = run_independent(self.catalog, Model(), "planner", current, [], *self.paths.values())
                team = Session(self.catalog, current, Model())
                team.start()
                expected = team.artifacts["planner"].output
                self.assertTrue(same_value(business(solo.output), business(expected)), current)

    def test_option_label_checks_all_facts(self):
        out = self.plan()[0].output
        for sku, count, margin in product("AB", (210, 211), (21, 22)):
            text = f"{sku} 选项：限量 {count} 件，单件利润 {margin} 元。"
            self.assertEqual(check_summary(text, out), (sku, count, margin) == ("B", 210, 21))

    def test_budget_prediction_matches_actual_dispatch_including_idle_turns(self):
        for strategy, event in product(SESSION_STRATEGIES, (
                message("A有300件，B单件利润21元"), message("B单件利润36元"),
                update(region="华南", coupon=3500), update(min_margin=2101), update(quantity=211))):
            def run(budget):
                session = Session(self.catalog, self.catalog.defaults, Model(), strategy, budget)
                session.start()
                session.apply_event(event)
                return session

            full = run(12)
            issued = [dict(role=r["data"]["role"], action=r["data"]["action"])
                      for r in full.trace.records if r["kind"] == "dispatch"]
            for cut in range(3, len(issued) + 1):
                s = run(cut)
                before = deepcopy(s.trace.records)
                self.assertEqual(s.remaining_steps(), issued[cut:])
                self.assertEqual(s.trace.records, before)
                final = s.finish()
                self.assertEqual(final["finish_reason"] == "turn_budget_exhausted", cut < len(issued))
                audit(s.trace.records)

    def test_no_old_alternative_or_stale_claim_after_interruption(self):
        w = Workspace(self.catalog, Model(), self.folder)
        session = Session(self.catalog, self.catalog.defaults, Model(), "reuse", 6)
        session.start()
        session.apply_event(message("B单件利润36元"))
        session.apply_event(update(coupon=3500))
        view = w.save(w.chat_view(session))
        w.sessions[view["id"]] = session
        self.assertIsNone(view["output"])
        saved = w.apply(view["id"], {"action": "finish"})
        self.assertFalse(saved["active_checks"])
        self.assertEqual(saved["remaining_steps"], [dict(role="planner", action="produce")])
        self.assertFalse(any(r["data"].get("type") == "confirm" for r in saved["records"]))
        self.assertEqual(Workspace(self.catalog, Model(), self.folder).view(view["id"]), saved)
        for key, value in (("alternative", dict(sku="A", quantity=200, requires_approval=True)),
                           ("coupon", 2000), ("constraint_version", 2.0), ("judgments", [])):
            records = deepcopy(saved["records"])
            records[-1]["data"][key] = value
            with self.assertRaises(AuditError):
                audit(records)


    def test_supplied_files_original_traces_and_real_planner_runs(self):
        root = EVIDENCE.parent / "scheduling" / "handoff"
        for role in ROLES:
            supplied = read_json(self.paths[role])
            trace = INPUTS / "traces" / Path(supplied["trace"]).parent.name / "trace.jsonl"
            index = {r["id"]: r for r in read(trace)}
            original = index[supplied["artifact_id"]]
            self.assertEqual(original["data"]["role"], role)
            self.assertTrue(same_value(supplied["output"], original["data"]["output"]))
        control = read(root / "model" / "84aad21b395b" / "trace.jsonl")
        self.assertEqual(control[-1]["data"]["origin"], "fallback")
        self.assertEqual(sum(control[-3]["data"][k] for k in ("input_tokens", "output_tokens")), 284)
        solo, team = {}, []
        for path in (root / "checked").glob("*/trace.jsonl"):
            records = read(path)
            if records[-1]["kind"] == "final":
                plans = audit(records)
                index = {r["id"]: r for r in records}
                team = [index[k]["data"]["output"] for k in plans]
                calls = [r["data"] for r in records if r["kind"] == "model_call"]
                self.assertEqual([c["status"] for c in calls], ["ok"] * 6)
                self.assertEqual(sum(c["input_tokens"] + c["output_tokens"] for c in calls), 1484)
                continue
            call, artifact, note = records[-3:]
            output = artifact["data"]["output"]
            quantity = output["constraints"]["quantity"]
            expected, trace = self.plan(quantity)
            self.assertTrue(same_value(expected.output, output))
            self.assertEqual(artifact["refs"], trace.index[expected.id]["refs"])
            self.assertEqual(len(records[:-3]), len(trace.records[:-2]))
            for actual, replay in zip(records[:-3], trace.records[:-2]):
                if actual["data"].get("source_kind") == "supplied_artifact":
                    actual["data"]["source"] = actual["data"]["source"].replace(chr(92), "/")
                    replay["data"]["source"] = Path(replay["data"]["source"]).relative_to(EVIDENCE.parents[1]).as_posix()
                self.assertTrue(same_value(actual, replay), actual["id"])
            self.assertEqual(call["data"]["status"], "ok")
            self.assertEqual(call["refs"], artifact["refs"][1:])
            self.assertEqual(note["data"]["origin"], "llm")
            self.assertEqual(note["refs"], [artifact["id"], output["judgments"]["selection"]])
            self.assertTrue(check_summary(note["data"]["text"], output))
            self.assertEqual(call["data"]["input_tokens"] + call["data"]["output_tokens"],
                             150 if quantity == 211 else 170)
            solo[quantity] = output
        self.assertEqual(set(solo), {200, 210, 211})
        self.assertEqual([t["sku"] for t in team], ["A", None, "B"])
        self.assertEqual(business(control[-2]["data"]["output"]), business(solo[210]))
        for n, out in zip((211, 210), team[1:]):
            self.assertTrue(same_value(business(out), business(solo[n])))

    def test_model_cannot_cite_an_unrelated_valid_record(self):
        def reply(payload):
            task = json.loads(payload["messages"][1]["content"])
            self.assertEqual(len(task["evidence_ids"]), 1)
            text = json.dumps(dict(summary=task["verified_summary"], evidence_ids=["rules"]))
            return {"choices": [{"message": {"content": text}}]}

        with patch.object(Model, "request", side_effect=reply):
            c = self.catalog.defaults.update(dict(coupon=3500, quantity=210), self.catalog.regions)
            result, trace = run_independent(self.catalog, Model("http://model.invalid", "mock"),
                                            "planner", c, [], *self.paths.values())
        self.assertEqual(trace.records[-1]["data"]["origin"], "fallback")
        self.assertEqual(result.output["sku"], "B")
