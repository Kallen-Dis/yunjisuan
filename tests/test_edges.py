"""Independent SIM-001 boundary checks and cross-window delivery tests."""
from copy import deepcopy
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from promotion.__main__ import interactive_event
from promotion.audit import AuditError, audit
from promotion.data import Catalog, Constraints, money
from promotion.engine import SESSION_STRATEGIES, Session
from promotion.model import Model
from promotion.scenarios import message, update
from promotion.web import Workspace, handler_for


# Calculated from SIM-001 by hand, independent of the engine and its audit code.
SKUS = "ABCDE"
STOCK = {"华东": (300, 210, 110, 250, None), "华南": (120, 150, 110, 130, None)}
GROSS = (4100, 5600, 5700, 3500, 7100)
PRICES = (9900, 12900, 11900, 8500, 14900)


class EdgeTests(unittest.TestCase):
    def setUp(self):
        self.catalog = Catalog()

    def test_decisions_at_one_cent_and_one_item_boundaries(self):
        for region, stock in STOCK.items():
            quantities = {n + d for n in stock[:4] for d in (-1, 0, 1)} | {1, 200}
            for floor in (0, 1500, 2101, 4101, 5701, 7100):
                coupons = {g - floor + d for g in GROSS for d in (-1, 0, 1)} | {0, 2000, 3500, 14900}
                for coupon in sorted(c for c in coupons if c >= 0):
                    eligible = [i for i in range(4) if GROSS[i] >= floor + coupon]
                    for qty in sorted(quantities):
                        conditions = Constraints(region, qty, coupon, floor)
                        with self.subTest(conditions=conditions):
                            s = Session(self.catalog, conditions, Model(), "reuse", 3)
                            s.start()
                            final = s.finish()
                            self.assertEqual(final["pending_skus"], ["E"])
                            rows = s.artifacts["pricing"].output["rows"]
                            for i, sku in enumerate(SKUS):
                                row = rows[sku]
                                self.assertEqual(row["margin"], GROSS[i] - coupon)
                                self.assertEqual(row["pay_price"], PRICES[i] - coupon)
                                self.assertEqual(row["eligible"], GROSS[i] >= floor + coupon)
                                ceiling = GROSS[i] - floor
                                self.assertEqual(row["max_coupon"], ceiling if ceiling >= 0 else None)
                            pick = next((i for i in eligible if stock[i] >= qty), None)
                            if pick is not None:
                                self.assertEqual((final["status"], final["sku"], final["quantity"],
                                                  final["available"], final["margin"]),
                                                 ("ready", SKUS[pick], qty, stock[pick], GROSS[pick] - coupon))
                            else:
                                self.assertEqual((final["status"], final["sku"]), ("blocked", None))
                                best = max(eligible, key=stock.__getitem__, default=None)
                                expected = None if best is None else dict(
                                    sku=SKUS[best], quantity=stock[best], requires_approval=True)
                                self.assertEqual(final["alternative"], expected)

    def test_repeated_old_message_after_change_and_restore(self):
        for strategy in SESSION_STRATEGIES:
            for i, sku in enumerate(SKUS):
                with self.subTest(strategy=strategy, sku=sku):
                    s = Session(self.catalog, self.catalog.defaults, Model(), strategy, 24)
                    s.start()
                    n = STOCK["华东"][i] or 210
                    margin = GROSS[i] - 2000
                    claim = message(f"{sku}有{n}件，{sku}利润{margin // 100}元")
                    for region, coupon in (("华东", 2000), ("华东", 2000), ("华南", 3500), ("华东", 2000)):
                        if region != s.constraints.region:
                            s.apply_event(update(region=region, coupon=coupon))
                            self.assertFalse(s.corrections)
                        s.apply_event(claim)
                        facts = [s.trace.index[key]["data"] for key in s.corrections]
                        self.assertEqual({f["metric"] for f in facts}, {"stock", "margin"})
                        for f in facts:
                            actual = STOCK[region][i] if f["metric"] == "stock" else GROSS[i] - coupon
                            stated = n if f["metric"] == "stock" else margin
                            status = "pending" if actual is None else "verified" if actual == stated else "rejected"
                            self.assertEqual((f["sku"], f["claimed"], f["verified"], f["status"]),
                                             (sku, stated, actual, status))
                    self.assertEqual(s.finish()["sku"], "A")
                    audit(s.trace.records, self.catalog)

    def test_new_catalog_priority_ties_and_zero_price(self):
        data = json.loads(self.catalog.path.read_text(encoding="utf8"))
        data["dataset"] = "TEST-ONLY"
        data["rules"]["priority"] = list("EDCBA")
        data["stock"].append(dict(sku="E", region="华东", warehouse="EC", on_hand=250, reserved=0, safety=0))
        data["products"][-1].update(price=2001, cost=0, fee=0)
        # A has no sellable units. D and E tie at 250. E is cheaper by design.
        data["stock"][0]["on_hand"] = 1
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test.json"
            path.write_text(json.dumps(data), encoding="utf8")
            catalog = Catalog(path)
            for strategy in SESSION_STRATEGIES:
                for qty, coupon, sku, alternative in (
                    (250, 2000, "E", None), (250, 2001, "D", None),
                    (251, 2000, None, "E"), (251, 2001, None, "D"),
                ):
                    with self.subTest(strategy=strategy, qty=qty, coupon=coupon):
                        s = Session(catalog, Constraints("华东", qty, coupon, 0), Model(), strategy, 3)
                        s.start()
                        result = s.finish()
                        self.assertEqual(result["sku"], sku)
                        self.assertEqual(result["pending_skus"], [])
                        self.assertEqual(s.artifacts["inventory"].output["rows"]["A"]["available"], 0)
                        self.assertEqual(s.artifacts["pricing"].output["rows"]["E"]["max_coupon"], 2000)
                        if alternative:
                            self.assertEqual(result["alternative"], dict(
                                sku=alternative, quantity=250, requires_approval=True))
                        audit(s.trace.records, catalog)

    def test_model_replies_against_control(self):
        def reply(payload):
            facts = json.loads(payload["messages"][1]["content"])
            summary, refs = facts["verified_summary"], facts["evidence_ids"]
            if case == "swap":
                summary = summary.translate(str.maketrans("AB", "BA"))
            elif case == "wrong_values":
                summary = summary.replace("300 件", "301 件").replace("21元", "21.01元").replace("200 件", "201 件")
            elif case == "false_claim":
                summary += "，E可售300件"
            elif case == "fake_ref":
                refs = ["r9999"]
            elif case == "partial":
                summary = summary.split("；E")[0].split("，活动限量")[0]
            raw = json.dumps(dict(summary=summary, evidence_ids=refs), ensure_ascii=False)
            variants = {"duplicate": '{"summary":"冲突",' + raw[1:], "truncated": raw[:-1],
                        "fenced": "```json\n" + raw + "\n```", "empty": None}
            return {"choices": [{"message": {"content": variants.get(case, raw)}}]}

        for case in ("control", "fenced", "partial", "swap", "wrong_values", "false_claim",
                     "fake_ref", "duplicate", "truncated", "empty"):
            with self.subTest(case=case), patch.object(Model, "request", side_effect=reply):
                s = Session(self.catalog, self.catalog.defaults, Model("http://model.invalid", "test"), "reuse", 3)
                s.start()
                result = s.finish()
                self.assertEqual((result["sku"], result["margin"], result["quantity"]), ("A", 2100, 200))
                calls = [r["data"] for r in s.trace.records if r["kind"] == "model_call"]
                expected = "ok" if case in ("control", "fenced", "partial") else "failed"
                self.assertEqual([c["status"] for c in calls], [expected] * 3)
                if expected == "ok":
                    missing = [["E"], ["E"], ["限量", "单件利润"]] if case == "partial" else [[], [], []]
                    self.assertEqual([c["missing_results"] for c in calls], missing)

    def test_price_ids_cannot_be_swapped_or_lost(self):
        def reply(payload):
            facts = json.loads(payload["messages"][1]["content"])
            if "verified_summary" in facts:
                value = dict(summary=facts["verified_summary"], evidence_ids=facts["evidence_ids"])
            else:
                value = dict(reversed(facts.items()))
                key = next(iter(value))
                if variant == "swap":
                    value = dict(zip(facts, value.values()))
                elif variant == "omit":
                    value.pop(key)
                elif variant == "round":
                    value[key] = value[key].replace(".99", "")
                elif variant == "verdict":
                    value[key] = value[key].split("，")[-1]
                elif variant == "extra":
                    value["r0000"] = value[key]
            return {"choices": [{"message": {"content": json.dumps(value)}}]}

        for variant in ("reordered", "swap", "omit", "round", "verdict", "extra"):
            with self.subTest(variant=variant), patch.object(Model, "request", side_effect=reply):
                c = Constraints("华东", 200, 2601, 1500)
                s = Session(self.catalog, c, Model("http://model.invalid", "test"), "reuse", 5)
                s.start()
                s.apply_event(message("A利润15元"))
                self.assertEqual(s.finish()["sku"], "B")
                rows = deepcopy(s.trace.records)
                prices, = [r for r in rows if r["data"].get("per_price")]
                check, = [r for r in rows if r["data"].get("per_resolution")]
                self.assertEqual(prices["data"]["status"], "ok" if variant == "reordered" else "failed")
                self.assertEqual(check["data"]["status"], "ok" if variant in ("reordered", "swap") else "failed")
                if variant == "reordered":
                    note = rows[prices["seq"] + 1]["data"]
                    note["text"] = "；".join(reversed(note["text"].split("；")))
                    with self.assertRaisesRegex(AuditError, "定价编号"):
                        audit(rows, self.catalog)

    def test_cli_numeric_inputs(self):
        self.assertEqual(interactive_event("/claim margin B -0.01")["claims"][0]["claimed"], -1)
        for command in ("/set quantity 2_00", "/claim stock A 3_00", "/claim margin B -+36", "/set coupon 1.001"):
            with self.subTest(command=command), self.assertRaises(ValueError):
                interactive_event(command)

    def test_decimal_input(self):
        for source, cents in (("0", 0), (".01", 1), (" 35.1 ", 3510), ("20.00", 2000), ("0.29", 29)):
            self.assertEqual(money(source), cents)
        for source in ("3_5", "20.0000000000000000000000000001", "1e1", "2.000", "-1", "NaN", "inf",
                       "70368744177664.01", ".", ""):
            with self.subTest(source=source), self.assertRaises(ValueError):
                money(source)

    def test_restart_isolates_unreadable_metadata_and_preserves_draft(self):
        with TemporaryDirectory() as tmp:
            w = Workspace(self.catalog, Model(), tmp)
            draft = w.create_chat({})
            bad = w.create_chat({})
            file = Path(tmp) / (bad["id"] + ".json")
            for invalid in (float("nan"), float("inf"), chr(0xd800)):
                with self.subTest(invalid=repr(invalid)):
                    raw = json.dumps(dict(bad, extra=invalid)).encode()
                    file.write_bytes(raw)
                    restart = Workspace(self.catalog, Model(), tmp)
                    self.assertIn(file.name, restart.archive_errors)
                    self.assertNotIn(bad["id"], restart.views)
                    restored = restart.view(draft["id"])
                    self.assertFalse(restored["editable"])
                    self.assertIsNone(restored["final_id"])
                    self.assertEqual(restored["status"], "active")
                    self.assertEqual(file.read_bytes(), raw)

    def test_cleanup_failure_after_atomic_replacement(self):
        with TemporaryDirectory() as tmp:
            w = Workspace(self.catalog, Model(), tmp)
            v = w.create_chat({})
            key = v["id"]
            v = w.apply(key, dict(action="coupon", coupon="35"))
            path = Path(tmp) / (key + ".json")
            before = path.read_bytes()
            change = dict(action="message", text="B刚刚又卖出10件", last=v["records"][-1]["id"])
            for operation in ("write_bytes", "replace"):
                with patch.object(Path, operation, side_effect=PermissionError), self.assertRaises(PermissionError):
                    w.apply(key, change)
                self.assertEqual(path.read_bytes(), before)
                self.assertEqual(w.view(key), v)
            cleanup = TemporaryDirectory.cleanup

            def interrupted(stage):
                cleanup(stage)
                raise PermissionError("Temporary directory busy")

            with patch.object(TemporaryDirectory, "cleanup", interrupted):
                v = w.apply(key, change)
                self.assertEqual(v["output"]["status"], "blocked")
                self.assertEqual(json.loads(path.read_bytes())["records"], v["records"])
                v = w.apply(key, dict(action="message", text="B复点205件"))
                self.assertEqual(v["output"]["status"], "ready")
                v = w.apply(key, dict(action="finish"))
            self.assertFalse(v["editable"])
            self.assertEqual(Workspace(self.catalog, Model(), tmp).view(key)["output"], v["output"])

    def test_http_precision_duplicate_and_stale_submissions(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        w = Workspace(self.catalog, Model(), temp.name)
        with self.assertRaises(ValueError):
            w.spot({"role": "planner", "quantity": 2**53 + 1})
        view = w.create_chat({"strategy": "reuse"})
        key = view["id"]
        rev = view["records"][-1]["id"]
        handler = handler_for(w)
        with patch.object(handler, "log_message"), ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
            thread.start()

            def post(body, action="events"):
                client = HTTPConnection(*server.server_address, timeout=5)
                try:
                    client.request("POST", f"/api/sessions/{key}/{action}", body.encode("utf8"),
                                   {"Content-Type": "application/json"})
                    response = client.getresponse()
                    return response.status, json.loads(response.read())
                finally:
                    client.close()

            try:
                for action in ("preview", "events"):
                    for raw in ('20.0000000000000000000000000001', '20,"coupon":35', '"3_5"', '20.001'):
                        self.assertEqual(post('{"action":"coupon","last":"' + rev + '","coupon":' + raw + '}', action)[0], 400)
                        self.assertEqual(w.view(key)["records"][-1]["id"], rev)
                for action in ("finish", "approve_limit", "coupon", "message", "conditions"):
                    for version in ({}, {"last": None}, {"last": ""}, {"last": rev + "-old"}):
                        status, error = post(json.dumps(dict(action=action, coupon="35", text="B只剩100件", **version)))
                        self.assertEqual((status, error["code"]), (409, "session_changed"))
                        self.assertTrue(w.view(key)["editable"])
                        self.assertEqual(w.view(key)["records"][-1]["id"], rev)
                body = json.dumps(dict(action="coupon", last=rev, coupon=26.01))
                with patch.object(Path, "replace", side_effect=PermissionError):
                    self.assertEqual(post(body)[0], 500)
                self.assertEqual(w.view(key)["records"][-1]["id"], rev)
                status, saved = post(body)
                self.assertEqual((status, saved["constraints"]["coupon"], saved["output"]["sku"]), (200, 2601, "B"))
                for action in ("preview", "events"):
                    status, conflict = post(body, action)
                    self.assertEqual((status, conflict["code"]), (409, "session_changed"))
                self.assertEqual(w.view(key), saved)
            finally:
                server.shutdown()
                thread.join()
