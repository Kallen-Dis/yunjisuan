import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock

from promotion.audit import AuditError
from promotion.data import Catalog

from .review import SOURCE, Review
from .scale import expanded, run, verify
from .semantic import route


class ExtensionTests(unittest.TestCase):
    def test_read_only_followup(self):
        raw = SOURCE.read_bytes()
        view = Review(Catalog(), SOURCE)
        price = view.answer("B", "price")
        self.assertIn("最多再让利6元", price["text"])
        self.assertIn("product:B", price["refs"])
        stock = view.answer("B", "stock")
        self.assertIn("还能追加10件", stock["text"])
        self.assertIn("stock:B:华东", stock["refs"])
        self.assertIn("至少减券9元", view.answer("A", "price")["text"])
        self.assertIn("不达标", view.answer("A", "plan")["text"])
        self.assertIn("待核实", view.answer("E", "plan")["text"])
        self.assertIn("缺少", view.answer("E", "stock")["text"])
        self.assertEqual(SOURCE.read_bytes(), raw)

    def test_damaged_evidence_not_used(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.jsonl"
            rows = [
                json.loads(r) for r in SOURCE.read_text(encoding="utf8").splitlines()
            ]
            row = next(x for x in rows if x["id"] == "stock:B:华东")
            row["data"]["value"]["on_hand"] += 1
            path.write_text(
                "".join(json.dumps(r) + "\n" for r in rows), encoding="utf8"
            )
            with self.assertRaises(AuditError):
                Review(Catalog(), path)

    def test_commands_have_no_side_effect(self):
        router = Mock()
        for query in [
            "把券改为20元",
            "能否改成两百件？",
            "A库存500件",
            "华南有多少库存？",
            "Ａ库存５００件，对吗？",
            "确认提交方案吗？",
            "库存和价格各多少？",
            "发票什么时候能给？",
        ]:
            self.assertEqual(route(query, router)["role"], "clarify", query)
        router.predict.assert_not_called()

    def test_ambiguous_and_unavailable(self):
        for q in ("还能接几笔单？", "能再少收几元？"):
            self.assertEqual(route(q, None)["role"], "clarify")
            router = SimpleNamespace(model=SimpleNamespace(name="controlled"))
            router.predict = Mock(side_effect=RuntimeError("busy"))
            self.assertEqual(route(q, router)["role"], "clarify")
            router.predict = Mock(
                return_value=[
                    {
                        "label": "stock",
                        "scores": {
                            "stock": 0.33,
                            "price": 0.32,
                            "plan": 0.12,
                            "clarify": 0.07,
                        },
                    }
                ]
            )
            self.assertEqual(route(q, router)["role"], "clarify")
        self.assertEqual(route("可售数量是多少？", None)["role"], "stock")

    def test_malformed_prediction_cannot_route(self):
        router = SimpleNamespace(model=SimpleNamespace(name="controlled"))
        scores = {"stock": 0.73, "price": 0.11, "plan": 0.07, "clarify": 0.03}
        for result in (
            None,
            {},
            {"label": "stock", "scores": {}},
            {"label": "price", "scores": scores},
            {"label": "stock", "scores": scores, "via": "rule"},
            *(
                {"label": "stock", "scores": {**scores, "stock": n}}
                for n in (True, "0.91", None, float("nan"), float("inf"), 2)
            ),
        ):
            with self.subTest(result=result):
                router.predict = Mock(return_value=[result])
                self.assertEqual(
                    route("还能接几笔单？", router), {"role": "clarify", "via": "error"}
                )

    def test_late_winner_and_corrupt_row(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "catalog.json"
            data = expanded(100, 349)
            last = data["rules"]["priority"][-1]
            for p in data["products"]:
                p.update(price=10000, cost=3000 if p["sku"] == last else 9999, fee=0)
            data["stock"] = [
                {
                    "region": "华东",
                    "sku": last,
                    "on_hand": 201,
                    "reserved": 1,
                    "safety": 0,
                    "warehouse": "EC",
                }
            ]
            path.write_text(json.dumps(data), encoding="utf8")
            a, _ = run(data, path, "dynamic")
            b, _ = run(data, path, "reuse")
            self.assertEqual(a, b)
            self.assertEqual(a[0]["sku"], last)
            self.assertEqual(len(a[0]["pending_skus"]), 99)
            self.assertEqual(a[5]["status"], "blocked")
            self.assertIsNone(a[5]["max_known_available"])
            a[0]["candidates"][-1]["available"] = 199
            with self.assertRaises(ValueError):
                verify(a[0], data, data["rules"]["defaults"])

    def test_all_saved_main_cases(self):
        files = sorted(SOURCE.parents[1].glob("*/trace.jsonl"))
        self.assertEqual(len(files), 8)
        for path in files:
            v = Review(Catalog(), path)
            for sku in "ABCDE":
                for role in ["stock", "price", "plan"]:
                    out = v.answer(sku, role)
                    self.assertTrue(out["refs"])
                    self.assertTrue(set(out["refs"]) <= v.records.keys())
                    if role == "plan" and v.result["status"] == "blocked":
                        self.assertIn("阻塞发布", out["text"])
