"""Original IDs, generated IDs, all archived stock/price evidence and failures."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from promotion.claims import parse_message
from promotion.data import Catalog

from .compare import views
from .followup import answer, classify
from .review import Review
from .scale import expanded


class WorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original, cls.large = views()

    def test_all_ids_claim_scope(self):
        with TemporaryDirectory() as name:
            path = Path(name) / "catalog.json"
            path.write_text(json.dumps(expanded(2000, 811)), encoding="utf8")
            cat = Catalog(path)
            for sku in cat.products:
                rows, errors = parse_message(
                    f"{sku.lower()} 有500件，活动可以卖400件。", cat, "华东"
                )
                self.assertEqual(errors, [], sku)
                self.assertEqual(
                    [(r["sku"], r["metric"], r["claimed"]) for r in rows],
                    [(sku, "stock", 500), (sku, "quantity", 400)],
                )

    def test_numbered_identity_separators(self):
        cat = self.large.catalog
        for q in [
            "商品Ｐ０００４３在华东仓库存２０１件",
            "华东仓：p00043库存201件",
            "P00043，库存201件",
            "P00043：库存为201件",
        ]:
            self.assertEqual(
                parse_message(q, cat, "华东")[0],
                [{"sku": "P00043", "metric": "stock", "claimed": 201}],
                q,
            )
        for q in [
            "P000430库存201件",
            "P00043X库存201件",
            "P0004库存201件",
            "Z00043库存201件",
            "华南仓：P00043库存201件",
            "P00043库存201件？",
            "P00043库存201件，尚未核实",
            "P00043和B库存201件",
            "P00043不能卖201件",
        ]:
            self.assertEqual(parse_message(q, cat, "华东")[0], [], q)

    def test_numbered_scope_switch_and_uncertainty(self):
        cat = self.large.catalog
        for region, other in (("华东", "华南"), ("华南", "华东")):
            for sep in ("；", "，", "\n"):
                text = f"{other}仓：P00043有300件{sep}{region}仓：P00044有199件，活动可以卖200件"
                claims, _ = parse_message(text, cat, region)
                self.assertEqual(
                    [(v["sku"], v["claimed"]) for v in claims],
                    [("P00044", 199), ("P00044", 200)],
                    text,
                )
        for msg in (
            "P00043在华南仓库存201件，活动可以卖200件",
            "华东华南仓：P00043有201件",
            "P00043库存201件，对吗？",
            "P00043有201件，库存待核实",
            "P00043利润-0.015元",
            "P00043有201件，活动可以卖200件，以上数据尚未核实",
            "P00043利润15元，利润有待确认",
            "P00043有201件，库存还没有确认",
        ):
            claims, _ = parse_message(msg, cat, "华东")
            self.assertFalse(claims, msg)
        claims, unclear = parse_message(
            "P00043有201件，P00044有200件，活动可以卖100件", cat, "华东"
        )
        self.assertEqual(len(claims), 2)
        self.assertTrue(unclear)

    def test_numbered_detached_qualifiers(self):
        cat = self.large.catalog
        group = "P00043有201件，P00044有200件"
        for tail in (
            "库存待核实",
            "库存是否属实？",
            "以上均待核实",
            "以上数据均未核实",
            "以上信息仅供参考",
            "尚待核实",
            "实际未确认",
            "以上均不确定",
            "都还没核实",
            "是否属实？",
            "这些数字都对吗？",
        ):
            with self.subTest(tail=tail):
                claims, unclear = parse_message(group + "，" + tail, cat, "华东")
                self.assertEqual(claims, [])
                self.assertEqual([r["text"] for r in unclear], group.split("，"))
                reason = "疑问句" if tail.endswith("？") else "尚未核实"
                self.assertTrue(all(reason in r["reason"] for r in unclear))

    def test_numbered_qualifiers_do_not_cross_boundaries(self):
        cat = self.large.catalog
        for sep in ("。", "；", "\n", "，华东仓："):
            text = "P00043有201件" + sep + "P00044有200件，是否属实？P00045有8件"
            claims, unclear = parse_message(text, cat, "华东")
            self.assertEqual(
                [(row["sku"], row["claimed"]) for row in claims],
                [("P00043", 201), ("P00045", 8)],
                text,
            )
            self.assertEqual([r["text"] for r in unclear], ["P00044有200件"])
        for tail in ("以上数据均已核实", "已确认", "P00044库存待核实"):
            claims, _ = parse_message("P00043有201件，" + tail, cat, "华东")
            self.assertEqual([r["claimed"] for r in claims], [201], tail)

    def test_archives_reject_edits(self):
        path = next(
            (
                Path(__file__).resolve().parents[1]
                / "evidence/expanded/web-after/example/archives"
            ).glob("*.json")
        )
        raw = path.read_bytes()
        with TemporaryDirectory() as name:
            f = Path(name) / path.name
            for patch in [
                {"status": "active"},
                {"id": "wrong"},
                {"output": {}},
                {"records": []},
            ]:
                f.write_text(json.dumps({**json.loads(raw), **patch}), encoding="utf8")
                with self.assertRaises(ValueError):
                    Review(self.large.catalog, f)
        self.assertEqual(path.read_bytes(), raw)

    def test_recompute_all(self):
        for v in [self.original, self.large]:
            saved = json.dumps(v.records)
            for sku in v.catalog.products:
                for role in ["stock", "price", "plan"]:
                    r = answer(v, sku, "", {"role": role})
                    self.assertTrue(set(r["refs"]) <= v.records.keys())
                    self.assertEqual(v.run, r["run"])
                    self.assertIn(v.result["judgments"]["selection"], r["refs"])
                    self.assertIn(v.ids["planner"], r["refs"])
                    if role in {"stock", "plan"}:
                        key = (
                            "stock"
                            if (sku, v.c.region) in v.catalog.stock
                            else "missing"
                        )
                        self.assertIn(f"{key}:{sku}:{v.c.region}", r["refs"])
                    if role in {"price", "plan"}:
                        self.assertIn("product:" + sku, r["refs"])
            self.assertEqual(json.dumps(v.records), saved)

    def test_web_claim_proofs(self):
        v = self.large
        result = answer(v, "P00043", "库存够吗？", {"role": "stock"})
        self.assertIn("追加1件", result["text"])
        self.assertEqual(result["text"].count("未通过库存核验"), 2)
        self.assertIn("500件", result["text"])
        self.assertIn("400件", result["text"])
        self.assertEqual(
            sum(v.records[k]["kind"] == "resolution" for k in result["refs"]), 2
        )
        self.assertNotIn("核验", answer(v, "B", "库存", {"role": "stock"})["text"])

    def test_uncertainty_and_limits(self):
        def ask(v, k, q):
            return answer(v, k, q, classify(q, None))["text"]

        self.assertIn("还差190件", ask(self.original, "B", "订单翻倍库存够吗？"))
        self.assertIn("缺少", ask(self.original, "E", "可售多少？"))
        self.assertIn("0.01元", ask(self.large, "P00043", "利润比底线高出多少？"))
        self.assertIn("88元", ask(self.original, "B", "最低到手价是多少？"))
        self.assertIn("56元", ask(self.original, "B", "券额多大才保本？"))
        self.assertIn("低9元", ask(self.original, "A", "利润离底线差多少？"))

    def test_no_subregion_inference(self):
        for q in (
            "北京的库存够吗",
            "上海库存多少",
            "广州能卖几件",
            "苏州仓可售多少件",
            "江阴市有现货吗",
            "滨江仓库存够吗",
            "海外库存有多少",
            "别的仓库现货有多少",
        ):
            with self.subTest(q=q):
                self.assertEqual(classify(q, object())["role"], "clarify")
        for q in ("仓库现在有几件能卖", "仓里库存够吗", "库存够吗"):
            self.assertEqual(classify(q, None)["role"], "stock")

    def test_unsupported(self):
        for q in [
            "华南仓有几件？",
            "调整到五百件库存够吗？",
            "今天的价格和库存怎样？",
            "卖几件能退货？",
            "上次利润多少？",
            "这单要几块运费？",
            "B库存比A库存多吗？",
            "帮我提交方案",
            "把限量改成三百件",
            "可以换成华北吗？",
            "哪种合适送人？",
            "谁负责这批库存？",
        ]:
            d = classify(q, object())
            self.assertEqual(d["role"], "clarify", q)
            self.assertEqual(answer(self.original, "A", q, d)["refs"], [])
