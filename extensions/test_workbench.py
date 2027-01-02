"""Web entry points must keep catalogs, persisted evidence and questions isolated."""

import json
import unittest
from contextlib import closing
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from extensions.mixed import MESSAGE
from promotion.data import Catalog
from promotion.model import Model
from promotion.web import SessionChanged, Workspace, handler_for


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.w = Workspace(Catalog(), Model(), self.dir)

    def finish(self, v, **changes):
        for event in ([changes] if changes else []) + [{"action": "finish"}]:
            v = self.w.apply(v["id"], dict(event, last=v["records"][-1]["id"]))
        return v

    def ask(self, v, sku="B", text="现有库存有多少？"):
        return self.w.ask(
            v["id"], {"sku": sku, "text": text, "last": v.get("final_id")}
        )

    def test_http_followup_readonly_and_conflict(self):
        class Quiet(handler_for(self.w)):
            def log_message(self, *args):
                pass

        api = ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
        self.addCleanup(api.server_close)
        Thread(
            target=api.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        ).start()
        self.addCleanup(api.shutdown)

        def call(url, data, code):
            with closing(HTTPConnection(*api.server_address, timeout=10)) as conn:
                conn.request(
                    "POST",
                    "/api/sessions" + url,
                    json.dumps(data),
                    {"Content-Type": "application/json"},
                )
                res = conn.getresponse()
                out = json.loads(res.read())
                self.assertEqual(res.status, code, out.get("error"))
                return out

        v = call("", {"scenario": "ex50"}, 201)
        url = "/" + v["id"]
        ask = {"sku": "P00043", "text": "还有多少库存？"}
        call(url + "/questions", ask, 400)
        for payload in [
            {"action": "coupon", "coupon": "35"},
            {"action": "stock-demo"},
            {"action": "finish"},
        ]:
            v = call(url + "/events", dict(payload, last=v["records"][-1]["id"]), 200)
        self.assertEqual(v["output"]["sku"], "P00043")
        call(url + "/questions", dict(ask, last="stale"), 409)
        path = self.dir / (v["id"] + ".json")
        old = path.read_bytes()
        for text, role, expected in [
            ("还有多少库存？", "stock", "201件"),
            ("Ｐ０００４３最多还可以降几块？", "price", "0.01元"),
            ("为什么选这款商品？", "plan", "按活动优先级入选"),
            ("华南还有多少库存？", "clarify", "当前"),
            ("请改券", "clarify", "当前"),
            ("P00042的库存呢", "clarify", "只问一款"),
        ]:
            answer = call(
                url + "/questions", dict(ask, last=v["final_id"], text=text), 200
            )
            self.assertEqual(answer["role"], role, text)
            self.assertIn(expected, answer["text"])
            self.assertEqual(bool(answer["refs"]), role != "clarify")
            self.assertTrue(set(answer["refs"]) <= {row["id"] for row in v["records"]})
        self.assertEqual(old, path.read_bytes())
        self.assertEqual(v, self.w.view(v["id"]))
        call(url + "/events", {"action": "stock-demo"}, 409)

    def mixed_chat(self, strategy):
        v = self.w.create_chat({"scenario": "numbered", "strategy": strategy})
        self.w.apply(v["id"], {"action": "coupon", "coupon": "35"})
        return self.w.apply(v["id"], {"action": "message", "text": MESSAGE})

    def test_price_claim_uses_only_matching_live_evidence(self):
        for strategy in ("dynamic", "reuse", "round-robin"):
            with self.subTest(strategy=strategy):
                v = self.finish(self.mixed_chat(strategy))
                proof = next(
                    r
                    for r in v["records"]
                    if r["kind"] == "resolution" and r["data"]["metric"] == "margin"
                )
                a = self.ask(v, "P00002", "单件利润是多少？")
                self.assertIn("单件利润21元", a["text"])
                self.assertIn("「单件利润20.99元」与核算金额不符", a["text"])
                self.assertNotIn("211件", a["text"])
                self.assertEqual(len(a["refs"]), len(set(a["refs"])))
                for ref in (
                    proof["id"],
                    proof["data"]["event"],
                    proof["data"]["proof"],
                ):
                    self.assertIn(ref, a["refs"])
                for other in (
                    self.ask(v, "P00002"),
                    self.ask(v, "P00001", "单件利润是多少？"),
                ):
                    self.assertNotIn("20.99元", other["text"])
                    self.assertNotIn(proof["id"], other["refs"])

    def test_repricing_drops_old_margin_but_keeps_inventory_check(self):
        v = self.finish(self.mixed_chat("reuse"), action="coupon", coupon="30")
        a = self.ask(v, "P00002", "利润是多少？")
        self.assertIn("单件利润26元", a["text"])
        self.assertNotIn("20.99元", a["text"])
        self.assertIn("建议限量211件", self.ask(v, "P00002")["text"])

    def test_verified_margin_is_not_a_profit_threshold_verdict(self):
        v = self.w.create_chat({"scenario": "numbered", "strategy": "reuse"})
        self.w.apply(v["id"], {"action": "coupon", "coupon": "35"})
        v = self.w.apply(v["id"], {"action": "message", "text": "P00002单件利润21元。"})
        v = self.finish(
            v,
            action="conditions",
            coupon="35",
            region="华东",
            quantity=200,
            min_margin="22",
        )
        a = self.ask(v, "P00002", "单件利润比底线差多少？")
        self.assertIn("「单件利润21元」与核算金额一致", a["text"])
        self.assertIn("比利润底线低1元", a["text"])
        self.assertNotEqual(v["output"]["sku"], "P00002")

    def test_interleaving_and_restart(self):
        opened = [
            self.w.create_chat({"scenario": key, "strategy": "reuse"})
            for key in ("standard", "numbered", "ex50")
        ]
        cases = list(
            zip(opened, ("B", "P00002", "P00043"), ("210件", "210件", "201件"))
        )
        finished = []
        for v, sku, expected in reversed(cases):
            saved = self.finish(v, action="coupon", coupon="35")
            self.assertEqual(saved["output"]["sku"], sku)
            finished.append((saved, sku, expected))
        self.w = Workspace(Catalog(), Model(), self.dir)
        self.assertEqual(len(self.w.history()), 3)
        for v, sku, expected in finished:
            self.assertEqual(self.w.view(v["id"])["title"], v["title"])
            a = self.ask(v, sku)
            self.assertIn(expected, a["text"])
            self.assertEqual(v["id"], a["run"])
        with self.assertRaises(ValueError):
            self.ask(finished[-1][0], "P00043")

    def test_invalid_requests_do_not_change_history(self):
        for scenario in ("EX50", None, 2000, "", [], {}):
            with self.assertRaises(ValueError):
                self.w.create_chat({"scenario": scenario})
        self.assertFalse(self.w.history())
        v = self.finish(self.w.create_chat({}))
        for sku, text in [
            ("Z", "库存"),
            ("A", None),
            ("A", " "),
            ("A", "多" * 91),
            (None, "库存"),
        ]:
            with self.assertRaises(ValueError):
                self.ask(v, sku, text)
        with self.assertRaises(SessionChanged):
            self.w.ask(v["id"], {"sku": "A", "text": "库存"})
        with self.assertRaises(ValueError):
            self.ask(self.w.spot({"role": "inventory", "region": "华东", "sku": "A"}))

    def test_bad_snapshot_and_edited_archive_are_rejected(self):
        v = self.finish(self.w.create_chat({"scenario": "numbered"}))
        self.assertIn("缺少", self.ask(v, "P00005")["text"])
        file = self.dir / (v["id"] + ".json")
        original = file.read_bytes()
        bad = json.loads(original)
        bad["output"]["quantity"] += 1
        file.write_text(json.dumps(bad), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "归档"):
            self.ask(v, "P00002")
        file.write_bytes(original)
        (self.dir / "catalogs/numbered/catalog.json").write_text("{}", encoding="utf8")
        self.w = Workspace(Catalog(), Model(), self.dir)
        self.assertIn(file.name, self.w.archive_errors)
        self.assertEqual(self.w.create_chat({})["output"]["sku"], "A")

    def test_blocked_and_restore(self):
        v = self.finish(
            self.w.create_chat({"strategy": "reuse", "scenario": "ex50"}),
            action="conditions",
            coupon="35",
            region="华南",
            min_margin="15",
            quantity=50000,
        )
        self.assertEqual(v["output"]["status"], "blocked")
        self.assertIn("阻塞", self.ask(v, "P00043", "选品理由是什么？")["text"])
        self.assertIn("华南", self.ask(v, "P00043")["text"])
