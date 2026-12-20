"""Check publication, rollback, and turns under partial failure."""
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import random
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from promotion.__main__ import main
from promotion.audit import AuditError, audit, decision
from promotion.data import Catalog, read_json
from promotion.engine import Session, SESSION_STRATEGIES
from promotion.evaluation import evaluate, load_cases, replay
from promotion.model import Model
from promotion.scenarios import message, update
from promotion.score import read
from promotion.web import BudgetWarning, Workspace


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.catalog = Catalog()
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.w = Workspace(self.catalog, Model(), self.path)

    def test_failed_write_does_not_advance_or_finish_the_session(self):
        view = self.w.create_chat({"strategy": "reuse"})
        key = view["id"]
        target = self.path / (key + ".json")
        for action in (dict(action="coupon", coupon="35"), dict(action="message", text="B有500件"),
                       dict(action="finish")):
            original = deepcopy(view)
            action["last"] = view["records"][-1]["id"]
            with patch.object(Path, "replace", side_effect=OSError("write failed")):
                with self.assertRaises(OSError):
                    self.w.apply(key, action)
            self.assertEqual(read_json(target), original)
            self.assertEqual(self.w.view(key), original)
            self.assertEqual(self.w.sessions[key].trace.records, original["records"])
            self.assertEqual(list(self.path.glob("*.tmp")), [])
            view = self.w.apply(key, action)
        self.assertEqual(view["output"]["sku"], "B")
        self.assertEqual(len(view["active_checks"]), 1)
        audit(view["records"])

    def test_replay_rebuilds_check_status_and_rejects_stale_outputs(self):
        for strategy in SESSION_STRATEGIES:
            key = self.w.create_chat({"strategy": strategy})["id"]
            view = self.w.apply(key, dict(action="stock-demo"))
            for finished in (False, True):
                if finished:
                    view = self.w.apply(key, dict(action="finish"))
                path = self.path / (key + ".json")
                saved = read_json(path)
                saved.update(active_checks=[], pending=[{}], review=None)
                path.write_text(json.dumps(saved), encoding="utf8")
                fresh = Workspace(self.catalog, Model(), self.path)
                self.assertNotIn(path.name, fresh.archive_errors, fresh.archive_errors)
                replayed = fresh.view(key)
                self.assertEqual(replayed["active_checks"], view["active_checks"])
                self.assertEqual(len(replayed["active_checks"]), 2)
                self.assertEqual(replayed["pending"], [])
                self.assertTrue(replayed["review"])
                self.assertFalse(replayed["editable"])
                self.assertEqual(read_json(path), saved)
                saved["output"]["sku"] = "E"
                path.write_text(json.dumps(saved), encoding="utf8")
                self.assertIn(path.name, Workspace(self.catalog, Model(), self.path).archive_errors)

    def test_spot_replay_checks_evidence_even_when_cache_matches(self):
        for payload in [dict(role="inventory", sku="B", region="华南"),
                        dict(role="inventory", sku="E", region="华东"),
                        dict(role="pricing", sku="D", coupon="20.01", min_margin="15"),
                        dict(role="planner", quantity=210), dict(role="planner", quantity=211)]:
            view = self.w.spot(payload)
            path = self.path / (view["id"] + ".json")
            fresh = Workspace(self.catalog, Model(), self.path)
            self.assertNotIn(path.name, fresh.archive_errors, fresh.archive_errors)
            self.assertEqual(fresh.view(view["id"])["output"], view["output"])
            saved = read_json(path)
            if view["role"] == "planner":
                saved["output"]["sku"] = "E"
            else:
                row, = saved["output"]["rows"].values()
                row["available" if view["role"] == "inventory" else "margin"] = 999
            for record in saved["records"]:
                if record["id"] == view["artifact_id"]:
                    record["data"]["output"] = saved["output"]
            path.write_text(json.dumps(saved), encoding="utf8")
            self.assertIn(path.name, Workspace(self.catalog, Model(), self.path).archive_errors)

    def test_missing_and_inconsistent_planner_inputs_are_isolated(self):
        original = self.w.reference_stock
        folder = self.path / "input"
        folder.mkdir()
        self.w.reference_stock = folder / "inventory.json"
        bad = read_json(original)
        bad["output"]["rows"]["A"]["available"] += 1
        for content in (None, "{", "[]", json.dumps(bad)):
            if content is not None:
                self.w.reference_stock.write_text(content, encoding="utf8")
            meta = self.w.meta()
            self.assertIsNone(meta["planner_inputs"])
            self.assertIn("策划抽测", meta["planner_error"])
            with self.assertRaisesRegex(ValueError, "输入文件"):
                self.w.spot(dict(role="planner", quantity=211))
        self.assertEqual(self.w.history(), [])
        self.assertEqual(self.w.create_chat({})["output"]["sku"], "A")
        self.assertEqual(self.w.spot(dict(role="inventory", sku="B", region="华南"))["metrics"]["model_calls"], 0)
        self.w.reference_stock.write_bytes(original.read_bytes())
        pricing = self.w.reference_pricing
        self.w.reference_pricing = folder / "pricing.json"
        for content in (None, "{}", json.dumps(read_json(original))):
            if content is not None:
                self.w.reference_pricing.write_text(content, encoding="utf8")
            meta = self.w.meta()
            self.assertIsNone(meta["planner_inputs"])
            self.assertIn("pricing.json", meta["planner_error"])
            self.assertNotIn(str(folder), meta["planner_error"])
        self.assertEqual(self.w.spot(dict(role="pricing", sku="A", coupon="35",
                                          min_margin="15"))["metrics"]["model_calls"], 0)
        self.w.reference_pricing = pricing
        self.assertIsNone(self.w.meta()["planner_error"])
        self.assertEqual(self.w.spot(dict(role="planner", quantity=211))["output"]["status"], "blocked")

    def test_spot_usage_is_rebuilt_when_reopened_in_a_different_mode(self):
        def answer(payload):
            source = json.loads(payload["messages"][1]["content"])
            return dict(choices=[dict(message=dict(content=json.dumps(source)))],
                        usage=dict(prompt_tokens=52, completion_tokens=14))

        online = Workspace(self.catalog, Model("http://model.invalid", "controlled"), self.path)
        with patch.object(Model, "request", side_effect=answer):
            view = online.spot(dict(role="inventory", sku="B", region="华南"))
        self.assertEqual(view["metrics"]["total_tokens"], 66)
        self.assertTrue(view["assessment"]["model_verified"])
        path = self.path / (view["id"] + ".json")
        saved = read_json(path)
        for fake in (None, dict(model_calls=999, total_tokens=999)):
            saved.pop("metrics", None)
            if fake:
                saved["metrics"] = fake
            saved["impact"] = {"current": "wrong"}
            path.write_text(json.dumps(saved), encoding="utf8")
            fresh = Workspace(self.catalog, Model(), self.path).view(view["id"])
            self.assertEqual(fresh["mode"], "llm")
            self.assertEqual(fresh["metrics"], view["metrics"])
            self.assertNotIn("impact", fresh)
            self.assertEqual(read_json(path), saved)

    def test_spot_replay_rejects_cross_product_reference(self):
        view = self.w.spot(dict(role="planner", quantity=210))
        path = self.path / (view["id"] + ".json")
        saved = read_json(path)
        facts = [r for r in saved["records"] if r["data"].get("judgment") == "supplied_inventory"]
        facts[1]["refs"][0] = facts[0]["refs"][0]
        path.write_text(json.dumps(saved), encoding="utf8")
        self.assertIn(path.name, Workspace(self.catalog, Model(), self.path).archive_errors)

    def test_corrupt_archives_do_not_hide_healthy_chats(self):
        keys = [self.w.create_chat({"strategy": "reuse"})["id"] for _ in range(5)]
        for key in keys:
            self.w.apply(key, {"action": "finish"})
        for key, field in zip(keys, ("output", "constraints", "records", "metrics")):
            path = self.path / (key + ".json")
            view = read_json(path)
            if field == "records":
                view[field].pop()
            elif field == "metrics":
                view[field]["model_calls"] += 1
            elif field == "constraints":
                view[field]["quantity"] += 1
            else:
                view[field]["sku"] = "E"
            path.write_text(json.dumps(view), encoding="utf8")
        broken = self.path / "partial.json"
        broken.write_text("{", encoding="utf8")
        fresh = Workspace(self.catalog, Model(), self.path)
        self.assertEqual([x["id"] for x in fresh.history()], keys[-1:])
        self.assertEqual(len(fresh.meta()["unavailable_archives"]), 5)
        self.assertEqual(broken.read_text(), "{")
        self.assertEqual(fresh.view(keys[-1])["output"]["sku"], "A")

    def test_changed_offline_and_fallback_statements_are_rejected(self):
        for model in (Model(), Model("http://model.invalid", "failed")):
            s = Session(self.catalog, self.catalog.defaults, model, "reuse")
            with patch.object(Model, "request", side_effect=OSError("offline")):
                s.start()
                s.apply_event(message("A有500件，E有200件，B利润21元"))
                s.finish()
            for record in s.trace.records:
                if record["kind"] == "message":
                    rows = deepcopy(s.trace.records)
                    rows[record["seq"] - 1]["data"]["text"] = "E有500件，可发布"
                    with self.assertRaisesRegex(AuditError, "规则说明"):
                        audit(rows)

    def test_replay_rejects_lookalike_numbers_and_invalid_failure_usage(self):
        s = Session(self.catalog, self.catalog.defaults, Model("http://model.invalid", "failed"))
        with patch.object(Model, "request", side_effect=OSError()):
            s.start()
            s.apply_event(message("A限量1件"))
            s.finish()
        audit(s.trace.records)
        for kind, key, value in (("event", "version", True), ("constraint", "version", 1.0),
                                 ("model_call", "output_tokens", -1), ("model_call", "input_tokens", False)):
            rows = deepcopy(s.trace.records)
            next(r["data"] for r in rows if r["kind"] == kind)[key] = value
            with self.subTest(kind=kind, key=key), self.assertRaises(AuditError):
                audit(rows)
        rows = deepcopy(s.trace.records)
        event = next(r["data"] for r in rows if r["kind"] == "event" and r["data"]["type"] == "message")
        event["claims"][0]["claimed"] = True
        with self.assertRaises(AuditError):
            audit(rows)

    def test_usage_missing_or_malformed_is_not_a_model_pass(self):
        case = load_cases()["E01"]
        for value in (None, True, 0, -1, "7", 1.5):
            def reply(payload):
                data = json.loads(payload["messages"][1]["content"])
                text = json.dumps(dict(summary=data["verified_summary"], evidence_ids=data["evidence_ids"]))
                return dict(choices=[dict(message=dict(content=text))],
                            usage=dict(prompt_tokens=5, completion_tokens=value) if value is not None else {})

            with patch.object(Model, "request", side_effect=reply):
                s = replay(case, self.catalog, Model("http://model.invalid", "test"), "reuse", 9)
            report = evaluate(case, s)
            self.assertTrue(report["passed"], report["failures"])
            self.assertFalse(report["model_verified"])
            self.assertIsNone(report["total_tokens"])
            call = next(r for r in s.trace.records if r["kind"] == "model_call")
            self.assertTrue(call["data"].pop("usage_incomplete"))
            with self.assertRaisesRegex(AuditError, "用量"):
                audit(s.trace.records)

    def test_warning_preserves_draft_and_binds_confirmation_to_turn(self):
        s = Session(self.catalog, self.catalog.defaults, Model(), "reuse", 4)
        s.start()
        view = self.w.save(self.w.chat_view(s))
        key = view["id"]
        self.w.sessions[key] = s
        original = deepcopy(view)
        request = dict(action="message", text="A库存500件，A利润36元", last=view["records"][-1]["id"])
        with self.assertRaisesRegex(BudgetWarning, "需要 3 回合"):
            self.w.apply(key, request)
        self.assertEqual(self.w.view(key), original)
        self.assertEqual(s.trace.records, original["records"])
        other = self.w.apply(key, dict(action="message", text="华南，A库存500件"))
        self.assertEqual(other["remaining"], 1)
        with self.assertRaisesRegex(ValueError, "已更新"):
            self.w.apply(key, dict(request, accept_incomplete=True))
        self.w.apply(key, dict(request, last=other["records"][-1]["id"], accept_incomplete=True))
        saved = self.w.apply(key, dict(action="finish"))
        self.assertIsNone(saved["output"]["sku"])
        self.assertEqual(saved["output"]["finish_reason"], "turn_budget_exhausted")
        self.assertEqual(saved["output"]["unverified_claims"][0]["metric"], "margin")
        audit(saved["records"])
        fresh = Workspace(self.catalog, Model(), self.path)
        self.assertEqual(fresh.archive_errors, {})
        for field in ("remaining_steps", "pending", "active_checks"):
            self.assertEqual(fresh.view(key)[field], saved[field])

    def test_cli_accept_and_cancel(self):
        for answer, sku in (("y", None), ("n", "A")):
            folder = self.path / answer
            with patch("builtins.input", side_effect=["A有500件", answer, "/finish"]), patch("sys.stdout", new=StringIO()):
                main(["chat", "--interactive", "--offline", "--strategy", "reuse", "--max-turns", "4",
                      "--out", str(folder)])
            path, = folder.glob("*/trace.jsonl")
            rows = read(path)
            audit(rows)
            self.assertEqual(rows[-1]["data"]["sku"], sku)
            self.assertEqual(any(r["kind"] == "resolution" for r in rows), answer == "y")

    def test_seeded_schedules(self):
        rng = random.Random(20261219)
        events = [message(x) for x in (
            "A有500件，A库存300件，A有500件", "E有100件，E有100件", "华南B有210件，A利润21元",
            "A限量200件，A利润21元，E有100件", "B利润21元，B利润21元", "A利润21元，A限量200件",
            "B库存500件，A有500件", "B有300件？", "A库存300件，A限量200件，B利润21元",
            "E库存100件，A有500件，E库存100件，A有500件")]
        events += [update(**d) for d in (
            dict(coupon=2000), dict(coupon=3500), dict(coupon=4101), dict(coupon=2000, min_margin=2200),
            dict(min_margin=1500), dict(min_margin=3500), dict(region="华南"), dict(region="华东"),
            dict(quantity=300), dict(quantity=110), dict(quantity=301, coupon=5000))]
        for strategy in SESSION_STRATEGIES:
            for trial in range(350):
                s = Session(self.catalog, self.catalog.defaults, Model(), strategy, rng.randint(3, 24))
                s.start()
                for _ in range(rng.randint(1, 11)):
                    if s.turn == s.max_turns:
                        break
                    event = rng.choice(events)
                    n = len(s.trace.records)
                    cost = (s.preview_update(event["changes"]) if event["type"] == "update"
                            else s.preview_message(event))
                    self.assertEqual(len(s.trace.records), n)
                    s.apply_event(event)
                    issued = [{k: r["data"][k] for k in ("role", "action")}
                              for r in s.trace.records[n:] if r["kind"] == "dispatch"]
                    self.assertEqual(cost["steps"], issued + s.remaining_steps(), (strategy, trial, event))
                    self.assertEqual(cost["fits"], not s.find_actions())
                final = s.finish()
                audit(s.trace.records)
                if final["finish_reason"] == "turn_budget_exhausted":
                    self.assertIsNone(final["sku"])
                    self.assertEqual(s.turn, s.max_turns)
                else:
                    self.assertEqual(final["sku"], decision(self.catalog, s.constraints)["sku"])
