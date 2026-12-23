import tempfile, json, unittest
from pathlib import Path
from promotion.web import Workspace
from promotion.data import Catalog
from promotion.model import Model
from promotion.joint import process
from promotion.claims import parse_message
from promotion.speech import cn, warehouse


class JointTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.cat = Catalog()
        self.w = Workspace(self.cat, Model(), self.folder)
        self.parent = self.w.create_chat({})
        self.key = self.parent["id"]
        self.args = dict(
            session=self.key,
            revision=0,
            anchor=self.parent["records"][-1]["id"],
            strategy="dynamic",
            budget=60,
        )
        self.file = self.folder / "joint" / (self.key + ".json")

    def step(self, kind="conditions", value=None):
        event = dict(kind=kind)
        if value is not None:
            event["value"] = value
        a = process(self.w, dict(**self.args, event=event))
        self.args["revision"] = a["revision"]
        return a

    def test_spoken(self):
        for a, b in [
            ("一千零三", 1003),
            ("一千一百一十一", 1111),
            ("二百一十", 210),
            ("五百", 500),
            ("一百二", None),
            ("零十", None),
        ]:
            self.assertEqual(cn(a), b)
        texts = ["仓库说B还剩五百件，先按四百件卖吧", "库房反馈Ｂ还剩５００件，计划卖４００件。"]
        for text in texts:
            x, _ = parse_message(text, self.cat, "华东")
            self.assertEqual(
                [(r["metric"], r["claimed"]) for r in x], [("stock", 500), ("quantity", 400)]
            )
        for t in [
            "仓库说B还剩五百件吗？",
            "华南仓B还剩三百件",
            "仓库说A还剩二百三件",
            "B还剩五百件，尚未核实",
            "B还剩五百件，先按四百件卖吧？",
        ]:
            self.assertFalse(warehouse(t, self.cat, "华东"), t)
        v = self.w.apply(self.key, dict(action="message", text=texts[0]))
        self.assertEqual(
            [r["data"]["status"] for r in v["records"] if r["kind"] == "resolution"],
            ["rejected", "rejected"],
        )
        w = Workspace(self.cat, Model(), self.folder)
        self.assertIn(self.key, w.views)

    def test_recompute(self):
        r = self.step(value=dict(quantity=400, hold=32, held_sku="B"))
        objections = [
            t["data"]["value"]
            for t in r["records"]
            if t["kind"] == "message" and "issues" in t["data"]["value"]
        ]
        self.assertEqual(len(objections), 2)
        self.assertEqual(objections[1]["peer"], objections[0]["alternative"])
        a = self.step(value=dict(budget=799999))
        self.assertEqual(r["active"], a["active"])
        self.assertIsNone(a["selected"])
        self.assertEqual(a["paths"][0]["increase"], 1)
        b = self.step(value=dict(region="华南", hold=0, budget=900000))
        self.assertEqual(a["active"]["pricing"], b["active"]["pricing"])
        self.assertNotEqual(a["active"]["inventory"], b["active"]["inventory"])
        self.assertEqual([(x["slots"], x["increase"]) for x in b["paths"]], [(3, 50000), (4, 0)])
        self.assertRaises(ValueError, self.step, "finish")
        self.step(value=dict(slots=4))
        self.step("choose", "saving")
        r = self.step(value=dict(quantity=399))
        self.assertEqual(r["goal"], "saving")
        s = self.step("finish")
        self.assertRaises(ValueError, self.step, "message", "B 有 500 件")
        self.assertEqual(
            process(Workspace(self.cat, Model(), self.folder), dict(session=self.key)), s
        )
        self.assertEqual(self.parent, self.w.view(self.key))

    def test_archive_protection(self):
        r = self.step(value=dict(quantity=400))
        for key, value in [("selected", None), ("revision", True), ("active", {})]:
            self.file.write_text(json.dumps(dict(r, **{key: value})), encoding="utf8")
            self.assertRaises(ValueError, self.step, "finish")
        self.file.write_text("null", encoding="utf8")
        self.assertRaises(ValueError, self.step, "finish")

    def test_stale_revision(self):
        self.step(value=dict(quantity=400))
        old = self.file.read_bytes()
        self.args["revision"] = 0
        self.assertRaises(ValueError, self.step, "finish")
        self.assertEqual(old, self.file.read_bytes())

    def test_limits(self):
        self.args["budget"] = 6
        self.step(value=dict(quantity=400))
        old = self.file.read_bytes()
        self.assertRaises(ValueError, self.step, "message", "B 有 500 件")
        self.assertEqual(old, self.file.read_bytes())
        self.assertTrue(self.step("stop")["closed"])

    def test_claims_preserve_choices(self):
        s = self.step(value=dict(quantity=400))
        r = self.step("message", "仓库说B还剩五百件，先按四百件卖吧")
        self.assertEqual(s["selected"], r["selected"])
        self.assertEqual(s["terms"], r["terms"])
        self.assertEqual(r["turns"] - s["turns"], 2)
        a = self.step("message", "明天的天气怎么样？")
        self.assertEqual(a["turns"], r["turns"])

    def test_role_changes(self):
        self.step(value=dict(quantity=400))
        for goal, role in [("saving", "pricing"), ("balance", "inventory")]:
            a = self.step("choose", goal)
            self.assertEqual(
                [r["data"]["role"] for r in a["records"] if r["kind"] == "dispatch"][-2:],
                [role, "planner"],
            )
        x = self.step(value=dict(preference="利润和省钱都要"))
        self.assertIsNone(x["selected"])
        self.assertRaises(ValueError, self.step, "finish")

    def test_bad_model_reply(self):
        class Wrong:
            name = "fixture"
            mode = "local-llm"

            def request(self, payload):
                return dict(
                    choices=[dict(message=dict(content="504"))],
                    usage=dict(prompt_tokens=50, completion_tokens=1),
                )

        self.w.model = Wrong()
        self.step(value=dict(quantity=400))
        a = self.step("message", "仓库说B还剩五百件，先按四百件卖吧")
        x = next(r["data"] for r in a["records"] if r["kind"] == "extraction")
        self.assertFalse(x["model"]["agrees"])
        self.assertEqual([r["claimed"] for r in x["claims"]], [500, 400])

    def test_changed_parent(self):
        a = self.step(value=dict(quantity=400))
        self.w.apply(self.key, dict(action="coupon", coupon="35"))
        self.assertEqual(process(self.w, dict(session=self.key)), a)
        self.assertEqual(a["terms"]["coupon"], 2000)

    def test_warehouse_area_prefix_and_quantity_boundaries(self):
        initial = self.step(value=dict(quantity=400))
        for text, expected in [
            ("华东，B还剩500件", ["500"]),
            ("华东仓库，B还剩五百件，先按四百件卖吧", ["五百", "四百"]),
            ("华东仓, 商品Ｂ库存有５００件 ；计划卖４００件。", ["500", "400"]),
            ("华东仓库：B剩余 500 件，准备卖 400 件", ["500", "400"]),
        ]:
            a = self.step("message", text)
            memo = [r["data"] for r in a["records"] if r["kind"] == "extraction"][-1]
            self.assertEqual(memo["model"]["grounded"], expected)
            self.assertEqual(len(memo["model"]["reply"]), len(expected))
            self.assertEqual([c["claimed"] for c in memo["claims"]], [500, 400][:len(expected)])
            self.assertEqual(a["selected"], initial["selected"])
            self.assertEqual(process(self.w, dict(session=self.key)), a)
        for text in ["华南仓库，B还剩500件，先按400件卖吧", "B还剩1 2件", "仓库说B还剩一 百件"]:
            a = self.step("message", text)
            memo = [r["data"] for r in a["records"] if r["kind"] == "extraction"][-1]
            self.assertIsNone(memo["model"])
            self.assertFalse(memo["claims"])
            self.assertEqual(a["selected"], initial["selected"])
