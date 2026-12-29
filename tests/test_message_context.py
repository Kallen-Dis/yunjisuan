"""Cross-check the same statements in a single session, a group and its archive."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from promotion.data import Catalog
from promotion.model import Model
from promotion.web import Workspace
from promotion.joint import Meeting, ReplyTape, process


class MessageContext(unittest.TestCase):
    def create(self, strategy="dynamic"):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.w = Workspace(Catalog(), Model(), self.path)
        v = self.w.create_chat(dict(strategy=strategy, max_turns=60))
        self.key = v["id"]
        self.strategy = strategy
        self.revision = 0
        return v

    def message(self, text):
        return self.w.apply(self.key, dict(action="message", text=text))

    def group(self, kind, value=None):
        event = dict(kind=kind)
        if value is not None:
            event["value"] = value
        v = self.w.view(self.key)
        data = process(self.w, dict(session=self.key, strategy=self.strategy, budget=100,
                                    anchor=v["records"][-1]["id"], revision=self.revision, event=event))
        self.revision = data["revision"]
        return data

    def replay(self, group=None):
        w = Workspace(Catalog(), Model(), self.path)
        self.assertFalse(w.archive_errors)
        self.assertEqual(w.view(self.key)["output"], self.w.view(self.key)["output"])
        if group is not None:
            self.assertEqual(process(w, dict(session=self.key)), group)

    def test_stock_change_requires_new_balance(self):
        for strategy in ("dynamic", "round-robin"):
            for tail in ("刚又卖了12件", "刚有20件被锁定", "刚刚卖出去12件", "这说的是华南仓",
                         "盘点数量有误", "盘点数错了，应为95件", "尚未扣除已锁订单20件"):
                with self.subTest(strategy=strategy, tail=tail):
                    self.create(strategy)
                    self.w.apply(self.key, dict(action="coupon", coupon="35"))
                    self.message("B只剩100件")
                    paused = self.message("B复点205件，" + tail)
                    self.assertEqual(paused["output"]["status"], "blocked")
                    restored = self.message("华东仓商品 B 复点后可售 205 件。")
                    self.assertEqual(restored["output"]["status"], "ready")
                    self.assertEqual(restored["stock_limits"]["B"]["count"], 205)
                    self.replay()

    def test_unchanged_and_explicit_net(self):
        for tail, expected in (("已扣除刚卖出的12件", 205), ("又卖了0件", 205),
                               ("如果再卖12件呢？", 205), ("华南仓又卖了12件", 205),
                               ("刚又卖了12件，实际可售193件", 193)):
            with self.subTest(tail=tail):
                self.create()
                self.w.apply(self.key, dict(action="coupon", coupon="35"))
                self.message("B只剩100件")
                v = self.message("B复点205件，" + tail)
                self.assertEqual(v["stock_limits"]["B"]["count"], expected)
                self.assertEqual(v["output"]["status"], "ready" if expected >= 200 else "blocked")

    def test_group_change_with_parent_and_recovery(self):
        for st in ("dynamic", "round-robin"):
            self.create(st)
            self.w.apply(self.key, dict(action="coupon", coupon="35"))
            self.group("conditions", dict(quantity=200, slots=1, extra=0))
            self.group("message", "B只剩100件")
            disputed = self.group("message", "B复点205件，刚又卖了12件")
            self.assertFalse(disputed["selected"])
            self.assertEqual(self.w.view(self.key)["output"]["status"], "blocked")
            with self.assertRaises(ValueError):
                self.group("finish")
            self.group("message", "华东仓商品B复点后可售205件")
            self.group("choose", "profit")
            final = self.group("finish")
            self.assertEqual(final["selected"]["units"], {"B": 200})
            self.assertEqual(self.w.view(self.key)["output"]["status"], "ready")
            self.replay(final)

    def test_discount_bound_to_margin(self):
        for st in ("dynamic", "round-robin"):
            for amount in [21, 36]:
                self.create(st)
                v = self.message(f"在发35元券的情况下，商品B的单件利润是{amount}元，A库存300件")
                decisions = [r["data"] for r in v["records"] if r["kind"] == "resolution"]
                self.assertFalse(any(d.get("metric") == "margin" for d in decisions))
                self.assertTrue(any(d.get("metric") == "stock" and d["status"] == "verified" for d in decisions))
                self.assertTrue(any(d["status"] == "pending" for d in decisions))
                self.w.apply(self.key, dict(action="coupon", coupon="35"))
                v = self.message("发35元券时，A利润6元，B利润21元")
                correct = [r["data"]["sku"] for r in v["records"] if r["kind"] == "resolution"
                           and r["data"].get("metric") == "margin" and r["data"]["status"] == "verified"]
                self.assertEqual(sorted(correct), ["A", "B"])
                self.replay()

    def test_manual_selection_cannot_overrule_a_limit(self):
        for st in ("dynamic", "round-robin"):
            self.create(st)
            for note in ("限两款，利润优先", "上限为两款", "最多两款", "预算不能用尽", "追加券禁用", "不发追加券"):
                with self.subTest(strategy=st, note=note):
                    self.group("conditions", dict(quantity=400, extra=1000, held_sku="B",
                                                 hold=32, budget=900000, slots=3, preference=note))
                    with self.assertRaises(ValueError):
                        self.group("choose", "profit")
                    cheaper = self.group("choose", "saving")
                    self.assertEqual(cheaper["selected"]["units"], {"A": 290, "C": 110})
            self.replay(self.group("finish"))

    def test_history_scoped_recounts_and_changed_coupon(self):
        self.create()
        self.w.apply(self.key, dict(action="coupon", coupon="35"))
        self.message("B只剩100件")
        for tail in ("这个数不准确", "上条作废", "盘点数量有误", "刚又卖了12件"):
            with self.subTest(tail=tail):
                v = self.message("B复点205件，" + tail)
                self.assertEqual(v["output"]["status"], "blocked")
        good = self.message("B复点205件，已扣除刚卖出的12件")
        self.assertEqual(good["output"]["status"], "ready")
        changed = dict(action="conditions", region="华东", coupon="35", quantity=206, min_margin="15")
        v = self.w.apply(self.key, changed)
        self.assertEqual(v["output"]["status"], "blocked")
        v = self.w.apply(self.key, dict(changed, quantity=205))
        self.assertEqual(v["output"]["status"], "ready")
        self.replay()

    def test_mixed_group_prices(self):
        self.create()
        self.group("conditions", dict(quantity=400, extra=1000, coupon=2000))
        v = self.group("message", "发20元券时，A利润21元，B利润36元")
        result = [r["data"].get("text", "") for r in v["records"]]
        self.assertTrue(any("商品 B" in t and "暂不采纳" in t for t in result))
        self.assertTrue(any("商品 A" in t and "两者一致" in t for t in result))
        self.replay(v)

    def test_local_model_archives(self):
        root = Path(__file__).resolve().parents[1] / "evidence" / "linked" / "context"
        w = Workspace(Catalog(), Model(), root)
        self.assertFalse(w.archive_errors)
        keys = {"dynamic": "a32e42ddbc9c", "round-robin": "e36826554066"}
        for strategy, key in keys.items():
            with self.subTest(strategy=strategy):
                v = w.view(key)
                self.assertEqual(v["strategy"], strategy)
                output = v["output"]
                self.assertEqual((output["sku"], output["quantity"], output["margin"]), ("B", 200, 2100))
                self.assertEqual(output["available"], 210)
                self.assertEqual(v["stock_limits"]["B"]["count"] - output["quantity"], 5)
                self.assertEqual([r["text"] for r in output["unadopted"]],
                                 ["在发35元券的情况下，商品B的单件利润是36元", "B复点205件，刚又卖了12件"])
                saved = json.loads((root / "joint" / (key + ".json")).read_text(encoding="utf-8"))
                first = saved["history"][0]
                self.assertEqual(first["calls"][0]["reply"], "利润")
                m = Meeting(w.catalog, saved["parent"])
                m.step(first["event"], ReplyTape(None, first))
                with self.assertRaises(ValueError):
                    m.step(dict(kind="choose", value="profit"), ReplyTape(Model()))
                group = process(w, dict(session=key))
                self.assertTrue(group["closed"])
                self.assertEqual(group["selected"]["units"], {"A": 290, "C": 110})
                self.assertEqual(group["selected"]["spend"], 800000)
                self.assertEqual(group["selected"]["profit"], 1016000)

    def test_coupon_change_uses_destination(self):
        for q in ("券额35", "券从20元改成35元后", "优惠券由二十元调至三十五元后",
                  "将券面额从20提高到35后", "优惠券改到35", "券提高至35元", "券面金额为35元"):
            with self.subTest(q=q):
                self.create()
                v = self.message(q + "，商品B的利润是36元，A库存300件")
                resolutions = [r["data"] for r in v["records"] if r["kind"] == "resolution"]
                self.assertTrue(any(d["status"] == "pending" for d in resolutions))
                self.assertFalse(any(d.get("metric") == "margin" for d in resolutions))
                self.assertTrue(any(d.get("metric") == "stock" for d in resolutions))
                self.w.apply(self.key, dict(action="coupon", coupon="35"))
                v = self.message(q + "，商品B的利润是21元")
                verified = [r["data"] for r in v["records"] if r["kind"] == "resolution"
                            and r["data"].get("metric") == "margin" and r["data"]["status"] == "verified"]
                self.assertEqual([d["sku"] for d in verified], ["B"])
                self.replay()
