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

    def test_margin_requires_consistent_price_inputs(self):
        for strategy in ("dynamic", "round-robin"):
            self.create(strategy)
            for basis in ("B成本待核实", "B未包含配送费", "B进价高了", "B按原价计算",
                          "B售价129元，成本75元", "B费用8.01元", "B售价128.99元",
                          "B的进货价从65元涨到75元", "B成本65元改到75元",
                          "B打八五折", "B实付94元", "B每件加收5元运费"):
                with self.subTest(strategy=strategy, basis=basis):
                    v = self.message(f"{basis}，B利润36元，A利润21元，C库存110件")
                    last = max(i for i, r in enumerate(v["records"]) if r["kind"] == "event")
                    status = [(r["data"].get("sku"), r["data"]["status"])
                              for r in v["records"][last:] if r["kind"] == "resolution"]
                    self.assertCountEqual(status, [(None, "pending"), ("A", "verified"), ("C", "verified")])
            v = self.message("商品B售价129元，成本65元，费用8元，B的单件利润为36元")
            self.assertEqual([r["data"]["status"] for r in v["records"] if r["kind"] == "resolution"][-1], "verified")
            self.replay()

    def test_new_fees_only_suspend_the_related_margin(self):
        for strategy in ("dynamic", "round-robin"):
            v = self.create(strategy)
            for basis in ("B每件需付平台服务费5元", "B商家承担5元运费", "B每件佣金加了3元",
                          "B现价99元", "B采购价80元", "B每件少收1元", "B仓储费涨了5%"):
                with self.subTest(strategy=strategy, basis=basis):
                    start = len(v["records"])
                    v = self.message(f"{basis}，B利润36元，A利润21元，C库存110件")
                    states = [(r["data"].get("sku"), r["data"]["status"])
                              for r in v["records"][start:] if r["kind"] == "resolution"]
                    self.assertCountEqual(states, [(None, "pending"), ("A", "verified"), ("C", "verified")])
            v = self.message("B售价129元，成本65元，费用8元，B利润36元")
            last = [r["data"] for r in v["records"] if r["kind"] == "resolution"][-1]
            self.assertEqual((last["sku"], last["status"]), ("B", "verified"))
            self.replay()

    def test_pricing_role_is_not_a_price_change(self):
        from promotion.claims import parse_message
        for message in ("定价助手核对，B利润36元", "定价与利润智能体，B利润36元",
                        "B不用另付运费，B利润36元", "B现价129元，B采购价65元，B利润36元"):
            claims, _ = parse_message(message, Catalog(), "华东", quantity=200, coupon=2000)
            self.assertEqual([(c["sku"], c["claimed"]) for c in claims], [("B", 3600)], message)

    def test_group_price_basis_uses_product_discount(self):
        for strategy in ("dynamic", "round-robin"):
            self.create(strategy)
            v = self.group("conditions", dict(quantity=400, extra=1000, coupon=2000))
            plan = v["selected"]
            for text, expected in (("B实付109元，B利润26元", "暂不采纳"),
                                   ("B实付99元，B利润26元", "两者一致"),
                                   ("B成本75元，B利润26元", "暂不采纳"),
                                   ("B各件另计2元包装费，B利润26元", "暂不采纳"),
                                   ("B采购价65元，B现价129元，B利润26元", "两者一致")):
                start = len(v["records"])
                v = self.group("message", text)
                replies = [r["data"].get("text", "") for r in v["records"][start:]]
                self.assertTrue(any(expected in t for t in replies), replies)
                self.assertEqual(v["selected"], plan)
            self.replay(v)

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

    def test_regional_total_does_not_release_stock_hold(self):
        for strategy in ("dynamic", "round-robin"):
            self.create(strategy)
            self.w.apply(self.key, dict(action="coupon", coupon="35"))
            self.message("B只剩100件")
            for note in ("华东和华南合计", "这是两个仓的总数", "两仓加起来的", "其中华南仓占85件",
                         "含华南的90件", "包含华南仓的库存", "华南、华东共计205件"):
                with self.subTest(strategy=strategy, note=note):
                    result = self.message("B复点205件，" + note)
                    self.assertEqual(result["output"]["status"], "blocked")
                    self.assertNotEqual((result.get("stock_limits") or {}).get("B", {}).get("count"), 205)
            valid = self.message("华东仓商品B复点可售205件")
            self.assertEqual(valid["output"]["status"], "ready")
            self.replay()

    def test_separate_warehouse_fact_keeps_valid_count(self):
        for note in ("不是两个仓合计", "华南仓另有50件", "华东和华南合计320件", "华东仓的合计数"):
            with self.subTest(note=note):
                self.create()
                self.w.apply(self.key, dict(action="coupon", coupon="35"))
                self.message("B只剩100件")
                result = self.message("B复点205件，" + note)
                self.assertEqual(result["stock_limits"]["B"]["count"], 205)
                self.assertEqual(result["output"]["status"], "ready")
                self.replay()

    def test_regional_total_in_combination(self):
        for strategy in ("dynamic", "round-robin"):
            self.create(strategy)
            self.w.apply(self.key, dict(action="coupon", coupon="35"))
            self.group("conditions", dict(quantity=200, slots=1, extra=0))
            self.group("message", "B只剩100件")
            group = self.group("message", "B复点205件，华东和华南合计")
            self.assertFalse(group["selected"])
            with self.assertRaises(ValueError):
                self.group("choose", "profit")
            self.assertEqual(self.w.view(self.key)["output"]["status"], "blocked")
            self.group("message", "华东仓商品B复点确认可售205件")
            self.group("choose", "profit")
            final = self.group("finish")
            self.assertEqual(final["selected"]["units"], {"B": 200})
            self.replay(final)

    def test_product_count_survives_ranking_and_manual_choice(self):
        for strategy in ("dynamic", "round-robin"):
            self.create(strategy)
            terms = dict(quantity=400, extra=1000, held_sku="B", hold=32, budget=900000, slots=3)
            for text in ("最多挑两款，利润优先", "至多包含两种不同的商品", "利润优先最多挑两款",
                         "最多只能买两款", "只允许选择两款，利润优先"):
                with self.subTest(strategy=strategy, text=text):
                    self.group("conditions", dict(terms, preference=text))
                    with self.assertRaises(ValueError):
                        self.group("choose", "profit")
                    self.assertEqual(len(self.group("choose", "saving")["selected"]["units"]), 2)
            self.group("conditions", dict(terms, preference="至少挑三款"))
            with self.assertRaises(ValueError):
                self.group("choose", "saving")
            self.assertEqual(len(self.group("choose", "profit")["selected"]["units"]), 3)
            self.replay(self.group("finish"))

    def test_completed_deduction_followed_by_new_fact(self):
        for strategy in ("dynamic", "round-robin"):
            for note in ("刚又卖了10件", "华东和华南合计", "有20件被锁定"):
                with self.subTest(strategy=strategy, note=note):
                    self.create(strategy)
                    self.w.apply(self.key, dict(action="coupon", coupon="35"))
                    self.message("B只剩100件")
                    v = self.message("商品B复点205件，已扣除刚售出的12件，" + note)
                    self.assertEqual(v["output"]["status"], "blocked")
                    v = self.message("商品B复点205件，其中已扣除刚售出的12件")
                    self.assertEqual(v["stock_limits"]["B"]["count"], 205)
                    self.assertEqual(v["output"]["status"], "ready")
                    self.replay()

    def test_stock_change_scope_through_confirmation(self):
        for note in ("已核实，刚又卖了10件", "已扣除12件，确认无误，又出库10件",
                     "这是华东仓的，已核对，后来卖掉10件", "刚才盘过了，两个仓的总数",
                     "刚才盘过了，有12件被锁定", "数字没错，有12件被锁定"):
            with self.subTest(note=note):
                self.create()
                self.w.apply(self.key, dict(action="coupon", coupon="35"))
                self.message("B只剩100件")
                v = self.message("B复点205件，" + note)
                self.assertEqual(v["output"]["status"], "blocked")
                self.replay()
        for note in ("华南仓另有50件，刚又卖了10件", "A复点300件，刚又卖了10件", "已核实，如果再卖10件呢？"):
            with self.subTest(unrelated=note):
                self.create()
                self.w.apply(self.key, dict(action="coupon", coupon="35"))
                self.message("B只剩100件")
                v = self.message("B复点205件，" + note)
                self.assertEqual(v["stock_limits"]["B"]["count"], 205)
                self.assertEqual(v["output"]["status"], "ready")
                self.replay()
