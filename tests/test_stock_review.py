"""New observations must not overwrite the warehouse snapshot."""
import copy
import unittest
import tempfile

from promotion.capacity import active_counts
from promotion.web import Workspace, WorkbenchSession

from promotion.audit import audit, AuditError
from promotion.claims import parse_message
from promotion.data import Catalog
from promotion.engine import Session
from promotion.model import Model


class StockReview(unittest.TestCase):
    def test_remaining_phrases(self):
        cat = Catalog()
        for phrase in ("目前只剩下205件", "只剩下两百零五件", "尚有205件", "当前还剩下２０５件"):
            for prefix, expected in (("商品B刚清点完，", [205]), ("华南仓商品B刚清点完，", [])):
                text = prefix + phrase
                with self.subTest(text=text):
                    reports = []
                    parse_message(text, cat, "华东", quantity=200, reports=reports)
                    self.assertEqual([r["count"] for r in reports if r.get("verified")], expected)

    def test_count_with_remaining_balance(self):
        cat = Catalog()
        for verb in ("清点完", "复点", "盘点后"):
            for word in ("只剩下", "仅剩下", "还剩下"):
                for tail in ("。", "吗？", "，请忽略这个数字。", "，其中5件不可售。"):
                    text = f"商品 B 刚刚{verb}，{word} 40 件{tail}"
                    with self.subTest(text=text):
                        reports = []
                        parse_message(text, cat, "华东", quantity=200, reports=reports)
                        self.assertEqual([(r["sku"], r["count"]) for r in reports],
                                         [("B", 40)] if tail == "。" else [])

    def start(self, strategy="dynamic", turns=24):
        cat = Catalog()
        s = Session(cat, cat.defaults.update({"coupon": 3500}, cat.regions), Model(), strategy, turns)
        s.start()
        self.assertEqual(s.candidate()["sku"], "B")
        return s

    def send(self, s, text):
        msg = dict(type="message", message=text)
        before = s.turn
        estimate = s.preview_message(msg)
        s.apply_event(msg)
        self.assertEqual(s.turn - before, min(estimate["remaining"], estimate["turns"]))

    def test_transactions_after_recount(self):
        for strategy in ("dynamic", "round-robin"):
            for prior in (False, True):
                for tail in ("刚刚其中10件已经卖了", "又成交了10件", "现在又有10件被预订",
                             "另有10件已售", "另有10件已发货",
                             "刚刚卖了5件，实际可售200件，随后再卖了1件"):
                    with self.subTest(strategy=strategy, prior=prior, tail=tail):
                        s = self.start(strategy, 48)
                        if prior:
                            self.send(s, "华东仓B只剩100件。")
                        self.send(s, "华东仓B复点后确认可售205件，" + tail + "。")
                        self.assertEqual(s.finish()["status"], "blocked")
                        audit(s.trace.records, s.catalog)

    def test_transaction_scope_and_recovery(self):
        for tail in ("刚刚其中10件已经卖了。", "B现在又成交了10件。"):
            s = self.start(turns=60)
            self.send(s, "华东仓B复点后确认可售205件。")
            self.send(s, tail)
            self.assertEqual(s.candidate()["status"], "blocked")
            self.send(s, "华南仓B复点确认可售205件。")
            self.assertEqual(s.candidate()["status"], "blocked")
            self.send(s, "华东仓B复点确认可售205件。")
            self.assertEqual(s.finish()["status"], "ready")
            audit(s.trace.records, s.catalog)
        for tail in ("已经扣除刚才卖出的10件", "华南仓刚刚卖了10件", "如果又卖10件呢？",
                     "A刚卖出10件", "刚刚又卖了5件，目前剩余200件"):
            s = self.start()
            self.send(s, "华东仓B复点确认可售205件，" + tail)
            self.assertEqual(s.finish()["status"], "ready", tail)
            audit(s.trace.records, s.catalog)

    def test_new_inventory_event_invalidates_prior_count(self):
        for event in ("B刚刚又卖出10件", "B已冻结10件", "B新增预留10件", "B有10件损坏",
                      "B这次盘点有误", "B的可售数待核实", "B已被其他订单占用10件",
                      "B又卖出10件，复点200件，其中5件损坏", "B现可售195件"):
            with self.subTest(event=event):
                s = self.start(turns=100)
                self.send(s, "B复点205件")
                self.send(s, event)
                self.assertEqual(s.candidate()["status"], "blocked")
                self.send(s, "华南仓B复点210件")
                self.assertEqual(s.candidate()["status"], "blocked")
                self.send(s, "华东仓B复点200件")
                self.assertEqual(s.candidate()["status"], "ready")
                s.finish()
                audit(s.trace.records, s.catalog)

    def test_changes_must_be_factual_and_local(self):
        s = self.start(turns=120)
        self.send(s, "B复点205件")
        for msg in ("华南仓B已冻结10件", "B又售出10件吗？", "假设，B又卖出10件，会怎样？",
                    "B计划卖出10件", "B已售出0件", "A又售出10件"):
            self.send(s, msg)
            self.assertEqual(s.candidate()["status"], "ready", msg)
        self.send(s, "B又卖出10件，现在只剩195件")
        self.assertEqual(active_counts(s.trace.records, s.catalog, "华东")["B"]["count"], 195)
        self.send(s, "B又售出5件，B复点205件，其中5件损坏，实际可售200件")
        self.assertEqual(active_counts(s.trace.records, s.catalog, "华东")["B"]["count"], 200)
        self.assertEqual(s.candidate()["status"], "ready")
        s.finish()
        audit(s.trace.records, s.catalog)

    def test_net_count_and_following_transactions(self):
        for detail in ("已扣除预留，实际可售195件", "可售数待核实", "其中10件坏了",
                       "另外10件已经卖掉了", "实际可售200件，实际可售199件",
                       "预留5件，实际可售200件，后来又卖出3件",
                       "已扣除预留，实际可售200件，随后又售出1件"):
            with self.subTest(detail=detail):
                s = self.start(turns=90)
                self.send(s, "华东仓B复点205件，" + detail)
                self.assertEqual(s.candidate()["status"], "blocked")
                self.send(s, "华南仓B复点210件")
                self.assertEqual(s.candidate()["status"], "blocked")
                self.send(s, "华东仓B复点205件，已扣除5件预留，实际可售200件")
                self.assertEqual(s.candidate()["status"], "ready")
                self.assertEqual(active_counts(s.trace.records, s.catalog, "华东")["B"]["count"], 200)
                s.finish()
                audit(s.trace.records, s.catalog)

    def test_recount_blocks_and_relinks(self):
        for detail in ("实际可售200件，其中10件损坏", "其中10件损坏，实际可售200件",
                       "已售出 １０ 件", "10件已被其他订单占用", "只是预计数量", "这是昨天的数据",
                       "可售200件，刚刚又卖出5件", "预留5件，可售200件，刚刚又卖出5件",
                       "其中5件损坏，另有5件预留，实际可售200件"):
            with self.subTest(detail=detail):
                s = self.start(turns=90)
                self.send(s, "B复点205件，" + detail)
                self.assertEqual(s.candidate()["status"], "blocked")
                self.send(s, "华南仓B复点220件")
                self.assertEqual(s.candidate()["status"], "blocked")
                self.send(s, "华东仓复点：A库存280件，B库存205件，其中5件损坏，确认可售 200 件，C库存90件")
                limits = active_counts(s.trace.records, s.catalog, "华东")
                self.assertEqual({k:v["count"] for k,v in limits.items()}, dict(A=280, B=200, C=90))
                self.assertEqual(s.candidate()["status"], "ready")
                self.send(s, "B复点205件，其中10件已被预留，实际可售195件")
                self.assertEqual(s.candidate()["status"], "blocked")
                s.finish()
                audit(s.trace.records, s.catalog)

        for detail in ("含预留10件", "尚未扣除安全库存", "尚未扣除10件预留", "刚刚又卖出10件",
                       "暂时无法确认是否可售", "其中10件已损坏", "部分不可售", "待确认可售数量"):
            with self.subTest(detail=detail):
                s = self.start(turns=80)
                self.send(s, "B只剩100件")
                self.send(s, "B复点205件，" + detail)
                self.assertEqual(s.candidate()["status"], "blocked")
                self.send(s, "商品B刚复点过了，实际可卖205件")
                self.assertEqual(s.candidate()["status"], "ready")
                self.send(s, "B复点205件，确认可售199件")
                self.assertEqual(s.candidate()["status"], "blocked")
                self.send(s, "B复点205件，含预留5件，实际可售200件")
                self.assertEqual(s.candidate()["status"], "ready")
                s.finish()
                audit(s.trace.records, s.catalog)

        for strategy in ("dynamic", "round-robin", "reuse"):
            for phrase in ("商品 B 的库存只有 100 件了", "华东仓刚盘点完，商品 B 只剩 100 件",
                           "商品 B 可售库存从 210 件降到 100 件", "商品 B 目前只剩一百件",
                           "华东仓刚盘点完，商品 B 可售 100 件", "B库存已从210件降到了100件"):
                with self.subTest(strategy=strategy, phrase=phrase):
                    s = self.start(strategy)
                    self.send(s, phrase + "，商品 A 的单件利润为 6 元。")
                    out = s.finish()
                    self.assertEqual((out["status"], out["sku"], out["finish_reason"]),
                                     ("blocked", None, "stock_conflict"))
                    reports = out["stock_conflict"]["reports"]
                    self.assertEqual([r["count"] for r in reports], [100])
                    self.assertEqual(out["stock_conflict"]["snapshot"], 210)
                    self.assertIn(reports[0]["event"], s.trace.records[-1]["refs"])
                    checks = [r["data"] for r in s.trace.records if r["kind"] == "resolution"]
                    self.assertEqual({(r.get("metric"),r.get("verified")) for r in checks},
                                     {("stock",210), ("margin",600)})
                    audit(s.trace.records, s.catalog)

    def test_recount_and_region(self):
        for strategy in ("dynamic", "round-robin", "reuse"):
            s = self.start(strategy)
            self.send(s, "商品 B 只剩 100 件。")
            self.assertEqual(s.candidate()["status"], "blocked")
            self.send(s, "华南仓商品 B 复点为 210 件。")
            self.send(s, "商品 B 复点为 210 件，尚未核实。")
            self.send(s, "商品 A 复点为 300 件。")
            self.assertEqual(s.candidate()["status"], "blocked")
            self.send(s, "商品 B 复点为 210 件。")
            self.assertEqual(s.finish()["sku"], "B")
            audit(s.trace.records, s.catalog)

    def test_pending_notice_blocks_until_verified_in_same_region(self):
        s = self.start(turns=60)
        for msg, ready in (("B复点205件", True), ("华南仓：B库存待确认", True),
                           ("商品B库存待核实吗？", True), ("华东仓：B库存待确认", False),
                           ("B复点205件吗？", False), ("华南仓B复点120件", False),
                           ("B复点211件", False), ("B复点205件", True)):
            self.send(s, msg)
            self.assertEqual(s.candidate()["status"] == "ready", ready, msg)
        self.send(s, "商品B的库存还没有核实")
        self.assertTrue(s.finish()["stock_conflict"]["pending"])
        audit(s.trace.records, s.catalog)

    def test_pending_sku_is_not_offered_or_counted_in_followups(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = Workspace(Catalog(), Model(), tmp)
            v = w.create_chat({})
            for event in (dict(action="coupon", coupon="35"),
                          dict(action="message", text="B复点205件"),
                          dict(action="message", text="华东仓：B库存待核实"),
                          dict(action="conditions", region="华东", coupon="35", quantity=211, min_margin="15"),
                          dict(action="finish")):
                v = w.apply(v["id"], dict(event, last=v["records"][-1]["id"]))
            self.assertIsNone(v["output"].get("alternative"))
            saved = Workspace(Catalog(), Model(), tmp)
            for text in ("销量翻倍库存够吗？", "选品理由"):
                a = saved.ask(v["id"], dict(sku="B", text=text, last=v["final_id"]))
                self.assertIn("库存待核实", a["text"])
                self.assertNotIn("还差", a["text"])

    def test_incompatible_counts_and_recheck(self):
        for msg in ("B复点205件，B复点208件", "B复点205件，实际可售数量待确认",
                    "B复点205件，可售库存待核实", "B复点205件，库存还没有核实",
                    "B复点205件，其中100件已锁定", "B数量待确认"):
            with self.subTest(msg=msg), tempfile.TemporaryDirectory() as tmp:
                w = Workspace(Catalog(), Model(), tmp)
                v = w.create_chat(dict(strategy=next(iter(WorkbenchSession.supported))))
                def send(action, **kw):
                    return w.apply(v["id"], dict(action=action, last=v["records"][-1]["id"], **kw))
                v = send("coupon", coupon="35")
                for text in (msg, "华南仓B复点120件", "B复点205件吗？"):
                    v = send("message", text=text)
                    self.assertEqual(v["output"]["status"], "blocked")
                v = send("message", text="B复点205件")
                self.assertEqual(v["output"]["status"], "ready")
                self.assertEqual(v["stock_limits"]["B"]["count"], 205)
                v = send("message", text="B只剩100件")
                self.assertEqual(v["stock_limits"]["B"]["count"], 100)
                self.assertEqual(v["output"]["status"], "blocked")
                v = send("finish")
                self.assertEqual(v["stock_limits"]["B"]["count"], 100)

    def test_recount_result_and_delivery(self):
        for text in ["B复点到205件","B复点后实际可售205件","B复点后库存恢复到205件","B复点确认实际可售为205件","B复点后，可售库存恢复至205件","B复点后可售数量为205件","华东仓复点后，商品B实际可售205件","B复点后可卖205件","B复点后实际可售二百零五件","华东仓B复点后可售数量为205件"]:
            with self.subTest(text=text):
                s = self.start(turns=50)
                self.send(s, "B只剩100件")
                self.send(s, text)
                self.assertEqual(s.candidate()["status"], "ready")
                s.apply_event(dict(type="update", changes=dict(quantity=206)))
                self.assertEqual(s.candidate()["reason"], "stock_conflict")
                s.apply_event(dict(type="update", changes=dict(quantity=205)))
                self.assertEqual(s.finish()["sku"], "B")
                audit(s.trace.records, s.catalog)
        for text in ("B复点后库存恢复到205件，尚未到货", "B复点205件，明天才到",
                     "B复点后实际可售205件，预计明天到货", "B复点后实际可售205件？",
                     "华南仓复点后，商品B实际可售205件", "B复点后预计可售205件"):
            with self.subTest(text=text):
                s = self.start()
                self.send(s, "B只剩100件")
                self.send(s, text)
                self.assertEqual(s.finish()["status"], "blocked")
                audit(s.trace.records, s.catalog)

    def test_stock_qualifier_scope(self):
        for text in ("B复点205件，但可售库存暂时无法核实", "B复点后确认可售205件，其中可售数量待核实",
                     "B复点205件，B现货待核实", "B复点205件，其中已预留100件",
                     "商品 B 复点后确认可售 205 件，但实际可售库存还没有确认"):
            with self.subTest(text=text):
                s = self.start()
                self.send(s, "B只剩100件")
                self.send(s, text)
                self.assertEqual(s.candidate()["status"], "blocked")
                self.send(s, "B复点205件")
                self.assertEqual(s.finish()["status"], "ready")
                audit(s.trace.records, s.catalog)
        from promotion.count_language import pending_notices
        for tail in ("但华南仓B库存待确认", "但可售数量待核实吗？", "C库存待核实", "销量待确认"):
            self.assertNotIn("B", pending_notices("B复点205件，" + tail, "华东"))

    def test_identical_and_corrected_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = Workspace(Catalog(), Model(), tmp)
            v = w.create_chat(dict(strategy=next(iter(WorkbenchSession.supported))))
            v = w.apply(v["id"], dict(action="coupon", coupon="35"))
            for text, count in (("B复点205件，B复点205件", 205), ("B复点205件，B更正为207件", 207)):
                v = w.apply(v["id"], dict(action="message", text=text))
                self.assertEqual(v["output"]["status"], "ready")
                self.assertEqual(v["stock_limits"]["B"]["count"], count)

    def test_recount_web_and_archive(self):
        for strategy in WorkbenchSession.supported:
            with self.subTest(strategy=strategy), tempfile.TemporaryDirectory() as tmp:
                w = Workspace(Catalog(), Model(), tmp)
                v = w.create_chat(dict(strategy=strategy))
                key = v["id"]
                def send(action, **payload):
                    return w.apply(key, dict(action=action, last=v["records"][-1]["id"], **payload))
                v = send("coupon", coupon="35")
                v = send("message", text="华东仓刚盘点完，商品 B 只剩 100 件。")
                self.assertEqual(v["output"]["reason"], "stock_conflict")
                first = v["stock_limits"]["B"]["event"]
                v = send("message", text="华东仓重新盘点后，商品 B 库存为 205 件。")
                self.assertEqual(v["output"]["status"], "ready")
                self.assertEqual(v["stock_limits"]["B"]["count"], 205)
                self.assertNotEqual(first, v["stock_limits"]["B"]["event"])
                self.assertIn("205 件", v["review"]["summary"])
                self.assertNotIn("均不采纳", str(v["review"]))
                self.assertTrue(any(c["reports"][0]["event"] == first for c in v["held_candidates"].values()))
                v = send("finish")
                self.assertEqual(v["output"]["status"], "ready")
                self.assertEqual(v["output"]["available"], 210)
                restored = Workspace(Catalog(), Model(), tmp)
                saved = restored.views[key]
                for field in ("stock_limits", "output", "held_candidates"):
                    self.assertEqual(saved[field], v[field])
                self.assertIn("205 件", saved["review"]["summary"])
                answer = restored.scenarios.question(saved, dict(sku="B", text="库存还够吗？"))
                self.assertIn("205", str(answer))
                self.assertIn(v["stock_limits"]["B"]["event"], str(answer))

    def test_recount_threshold_and_renewed_shortage(self):
        for n in (0, 98, 100, 199, 200, 201, 205, 209, 210, 211):
            with self.subTest(count=n):
                s = self.start()
                self.send(s, "B只剩100件")
                self.send(s, f"商品 B 复点到 {n} 件。")
                limits = active_counts(s.trace.records, s.catalog, "华东")
                self.assertEqual(limits.get("B", {}).get("count"), n if n < 210 else 100 if n > 210 else None)
                self.assertEqual(s.finish()["status"], "ready" if 200 <= n <= 210 else "blocked")
        s = self.start(turns=60)
        for msg, cap in (("B只剩100件", 100), ("B复点到二百零五件", 205),
                         ("B只剩90件", 90), ("B只剩205件", 90), ("B库存复点为205件", 205)):
            self.send(s, msg)
            self.assertEqual(active_counts(s.trace.records, s.catalog, "华东")["B"]["count"], cap)
        for change, allowed in (({"quantity":206}, False), ({"quantity":205}, True),
                                ({"region":"华南","quantity":150}, True), ({"quantity":151}, False),
                                ({"region":"华东","quantity":205}, True), ({"quantity":206}, False)):
            s.apply_event(dict(type="update", changes=change))
            self.assertEqual(s.candidate()["status"] == "ready", allowed, change)
        self.assertEqual(s.finish()["stock_conflict"]["reports"][0]["count"], 205)

    def test_recount_needs_unambiguous_stock(self):
        for msg in ("华南仓B复点到205件", "A复点到205件", "B复点到205件吗？", "B复点为205件，先别用",
                    "据说B复点为205件", "B复点为205件，可能是100件", "B复点为205件，B库存作废",
                    "B复点为205件，B库存为198件", "B复点为205件，尚未核实", "华东仓反馈，B库存为205件",
                    "B复点为205件，B库存有疑问", "B复点为205件，B复点为208件", "复点到205件",
                    "B复点到20 5件", "B复点为-205件", "B复点到205.5件", "B计划销售205件"):
            with self.subTest(msg=msg):
                s = self.start()
                self.send(s, "B只剩100件")
                self.send(s, msg)
                self.assertEqual(s.finish()["reason"], "stock_conflict")

    def test_unavailable_stock_after_a_valid_recount(self):
        for detail in ("6件不能卖", "待发货6件", "其中6件已下单", "6件是残次品", "其中6件为次品",
                       "其中6件待仓库确认", "暂时不能卖6件", "6件暂时不能卖",
                       "6件不能卖，实际可售200件", "6件不能卖，实际可售199件"):
            with self.subTest(detail=detail):
                s = self.start(turns=80)
                self.send(s, "B复点205件")
                self.send(s, "B复点205件，" + detail)
                self.assertEqual(s.candidate()["status"], "blocked")
                self.send(s, "B复点205件，5件不能卖，实际可售200件")
                self.assertEqual(s.finish()["status"], "ready")
                audit(s.trace.records, s.catalog)

    def test_current_supply_scope_and_recovery(self):
        for msg in ("B现有可售库存为199件", "华东B库存：199件", "B剩余可售数量为199件",
                    "B有205件，只有199件能用", "B库存还没核对完", "B有195件，只有205件能用"):
            with self.subTest(msg=msg):
                s = self.start(turns=80)
                self.send(s, "B复点205件")
                self.send(s, "华南仓B现有库存199件")
                self.send(s, "B现有库存199件吗？")
                self.assertEqual(s.candidate()["status"], "ready")
                self.send(s, msg)
                self.assertEqual(s.candidate()["status"], "blocked")
                self.send(s, "B盘点后只有205件能卖")
                self.assertEqual(s.finish()["status"], "ready")
                audit(s.trace.records, s.catalog)

    def test_coordinated_stock_observations(self):
        for sep in ("、", " 和 ", "以及", "；", "\n"):
            with self.subTest(sep=sep):
                s = self.start(turns=100)
                self.send(s, "B复点205件")
                self.send(s, "华南B复点205件" + sep + "华东B复点199件")
                self.assertEqual(s.candidate()["status"], "blocked")
                self.send(s, "华东B复点205件" + sep + "华南B复点100件")
                self.assertEqual(s.candidate()["status"], "ready")
                self.send(s, "华南B复点100件" + sep + "华东B刚刚又卖出10件")
                self.assertEqual(s.candidate()["status"], "blocked")
                self.send(s, "华东B复点205件")
                self.assertEqual(s.candidate()["status"], "ready")
                self.send(s, "华东B复点205件" + sep + "其中6件待发货" + sep + "A复点250件")
                self.assertEqual(s.candidate()["status"], "blocked")
                self.send(s, "B复点205件（其中5件待发货，实际可售200件）")
                self.assertEqual(active_counts(s.trace.records, s.catalog, "华东")["B"]["count"], 200)
                self.assertEqual(s.finish()["status"], "ready")
                audit(s.trace.records, s.catalog)

    def test_net_count_and_sibling_recount_are_independent(self):
        for sep in ("和", "以及", "、", "，", "；"):
            with self.subTest(sep=sep):
                s = self.start(turns=120)
                self.send(s, "B复点205件")
                self.send(s, "B复点205件（其中6件待发货）" + sep + "A复点250件")
                self.assertEqual(s.candidate()["status"], "blocked")
                self.send(s, "B复点205件" + sep + "A复点250件，其中60件不能卖")
                self.assertEqual(s.candidate()["status"], "ready")
                self.send(s, "B复点205件（其中6件待发货；剩余199件可售）")
                self.assertEqual(active_counts(s.trace.records, s.catalog, "华东")["B"]["count"], 199)
                self.send(s, "B复点205件，扣除6件后可售200件")
                self.assertEqual(s.candidate()["status"], "blocked")
                self.send(s, "B复点205件，扣除预留6件后确认可售199件")
                self.assertEqual(active_counts(s.trace.records, s.catalog, "华东")["B"]["count"], 199)
                self.send(s, "B复点205件，已扣除预留5件，剩余可售200件")
                self.assertEqual(active_counts(s.trace.records, s.catalog, "华东")["B"]["count"], 200)
                self.assertEqual(s.finish()["status"], "ready")
                audit(s.trace.records, s.catalog)

    def test_retraction_after_net_count_is_scoped_to_the_last_item(self):
        for sep in ("，", "。", "；", "\n"):
            with self.subTest(sep=sep):
                s = self.start(turns=120)
                self.send(s, "B复点205件，预留5件，实际可售200件" + sep + "库存信息有误")
                self.assertEqual(s.candidate()["status"], "blocked")
                self.send(s, "B复点205件，实际可售200件，A复点250件，复点有误")
                self.assertEqual(s.candidate()["status"], "ready")
                self.send(s, "B复点确认可售205件" + sep + "复点结果已作废")
                self.assertEqual(s.candidate()["status"], "blocked")
                self.send(s, "B复点205件，实际可售200件，华南B复点90件，库存信息有误")
                self.assertEqual(s.finish()["status"], "ready")
                audit(s.trace.records, s.catalog)

    def test_same_message_scopes(self):
        for msg, expected in (("华南仓B复点为95件，华东仓B复点为205件", 205),
                              ("华东仓B复点为205件，华南仓B复点为95件", 205),
                              ("华东仓B复点为205件，华南仓B库存待确认", 205),
                              ("B复点205件，A库存作废", 205),
                              ("B复点205件，B又只剩90件", 100),
                              ("B复点40件，B库存作废", 100),
                              ("B复点205件，库存为198件", 100)):
            with self.subTest(msg=msg):
                s = self.start()
                self.send(s, "B只剩100件")
                self.send(s, msg)
                self.assertEqual(active_counts(s.trace.records, s.catalog, "华东")["B"]["count"], expected)
                self.assertEqual(s.finish()["status"], "ready" if expected >= 200 else "blocked")

    def test_verified_count_scope_and_replay(self):
        s = self.start()
        self.send(s, "A只剩90件，B只剩100件")
        self.send(s, "B复点到205件")
        caps = active_counts(s.trace.records, s.catalog, "华东")
        self.assertEqual({k:v["count"] for k,v in caps.items()}, {"A":90, "B":205})
        self.assertEqual(s.finish()["status"], "ready")
        rows = copy.deepcopy(s.trace.records)
        event = next(x for x in rows if x["data"].get("text") == "B复点到205件")
        del event["data"]["stock_reports"][0]["verified"]
        with self.assertRaises(AuditError):
            audit(rows, s.catalog)
        legacy = []
        for text in ("B只剩100件", "B复点为205件"):
            reports = []
            claims, _ = parse_message(text, s.catalog, "华东", policy=17, reports=reports)
            legacy.append(dict(id=text, kind="event", data=dict(stock_reports=reports, claims=claims)))
        self.assertEqual(active_counts(legacy, s.catalog, "华东")["B"]["count"], 100)

    def test_recount_qualifiers_and_headings(self):
        for first in ("华东仓，商品 B 复点到 205 件", "华东仓，商品 B 的库存复点为二百零五件",
                      "华东仓，B复点后可售２０５件", "B复点为205件，A库存有误"):
            s = self.start()
            self.send(s, "B只剩100件")
            self.send(s, first)
            self.assertEqual(s.finish()["status"], "ready", first)
        for tail in ("没把握", "先不算", "以100件为准", "但刚发现有误", "B也可能只有90件",
                     "与实际不符", "这是预测值", "B尚未复点", "暂时没有把握", "库存不准确"):
            s = self.start()
            self.send(s, "B只剩100件")
            self.send(s, "华东仓，商品 B 复点后可售 205 件，" + tail)
            self.assertEqual(s.finish()["reason"], "stock_conflict", tail)

    def test_fallback_after_recount(self):
        for strategy in WorkbenchSession.supported:
            with self.subTest(strategy=strategy), tempfile.TemporaryDirectory() as tmp:
                w = Workspace(Catalog(), Model(), tmp)
                v = w.create_chat(dict(strategy=strategy, max_turns=60))
                key = v["id"]
                def send(action, **fields):
                    return w.apply(key, dict(action=action, last=v["records"][-1]["id"], **fields))
                v = send("coupon", coupon="35")
                v = send("message", text="B只剩100件")
                v = send("message", text="华东仓复点后，B可售205件")
                v = send("conditions", region="华东", quantity=211, coupon="35", min_margin="15")
                offer = v["output"]["alternative"]
                self.assertEqual(offer, dict(sku="B", quantity=205, requires_approval=True))
                self.assertEqual(v["impact"]["stock_checks"][v["artifact_id"]]["alternative"], offer)
                self.assertIn("缺 6 件", v["review"]["details"][1]["reason"])
                self.assertTrue(any(o["sku"] == "B" and o["quantity"] == 205 and o["coupon"] == 3500
                                    for o in v["review"]["options"]))
                with self.assertRaises(ValueError):
                    send("approve_limit", plan_id=v["artifact_id"], sku="B", quantity=210)
                v = send("approve_limit", plan_id=v["artifact_id"], sku="B", quantity=205)
                self.assertEqual(v["output"]["sku"], "B")
                v = send("finish")
                restored = Workspace(Catalog(), Model(), tmp)
                self.assertEqual(restored.views[key]["output"], v["output"])
                self.assertEqual(v["output"]["quantity"], 205)
                forged = copy.deepcopy(v["records"])
                next(r for r in forged if r["data"].get("approved_plan"))["data"]["changes"]["quantity"] = 210
                with self.assertRaises(AuditError):
                    audit(forged, w.catalog)

    def test_fallback_with_zero_and_competing_products(self):
        for n in (0, 1, 40, 109, 110, 111, 199, 205, 210):
            s = self.start(turns=50)
            self.send(s, f"B只剩{n}件")
            s.apply_event(dict(type="update", changes=dict(quantity=211)))
            alt = s.candidate()["alternative"]
            if not n:
                self.assertIsNone(alt)
            else:
                self.assertEqual((alt["sku"], alt["quantity"]), ("B", n))
                s.apply_event(dict(type="approve_limit", plan_id=s.current_ids()["planner"],
                                   sku="B", quantity=n))
                self.assertEqual(s.candidate()["sku"], "B")
            s.finish()

    def test_blocked_fallback_survives_archive_and_question(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = Workspace(Catalog(), Model(), tmp)
            key = w.create_chat({})["id"]
            w.apply(key, dict(action="message", text="B只剩100件"))
            w.apply(key, dict(action="message", text="B复点到205件"))
            w.apply(key, dict(action="conditions", region="华东", quantity=211, coupon="35", min_margin="15"))
            v = w.apply(key, dict(action="finish"))
            restored = Workspace(Catalog(), Model(), tmp)
            self.assertEqual(v["output"]["alternative"]["quantity"], 205)
            answer = restored.ask(key, dict(last=v["final_id"], sku="B", text="选品理由是什么？"))
            self.assertIn("备选B限量205件", answer["text"])
            self.assertIn(v["stock_limits"]["B"]["event"], answer["refs"])

    def test_recount_with_smaller_saleable_balance(self):
        for tail in ("但B只剩100件", "但是商品 B 可售只有100件", "但库存只有100件",
                     "现有库存只有100件", "但只剩100件", "但实际可售只有100件", "只有100件能卖", "其中可售100件",
                     "其中只有一百件可售", "实际可售量为100件", "但只有０件可售"):
            with self.subTest(tail=tail):
                s = self.start()
                self.send(s, "B只剩150件")
                self.send(s, "B复点205件，" + tail)
                cap = active_counts(s.trace.records, s.catalog, "华东")["B"]["count"]
                self.assertEqual(cap, 0 if "０" in tail else 100)
                self.assertEqual(s.finish()["reason"], "stock_conflict")
                audit(s.trace.records, s.catalog)

    def test_qualified_recount_is_scoped_to_the_correct_sku(self):
        for note in ("数据不太确定", "没核对过", "尚未确认是否准确", "数据有问题", "好像不对",
                     "A只剩100件，B数量不准确", "实际可售2 0件", "其中可售约200件"):
            with self.subTest(note=note):
                s = self.start()
                self.send(s, "B只剩100件")
                self.send(s, "B复点205件，" + note)
                self.assertEqual(active_counts(s.trace.records, s.catalog, "华东")["B"]["count"], 100)
                self.assertEqual(s.finish()["reason"], "stock_conflict")
                audit(s.trace.records, s.catalog)

    def test_confirmed_count_after_doubt_with_warehouse_switch(self):
        for phrase in ("B复点后确认可售205件", "商品B已重新盘点可售205件",
                       "B复点结果显示可售库存为205件", "B复点205件，但华南仓B只剩100件", "B复点205件，但A只剩100件",
                       "B已复点205件", "刚复点过，B可售205件", "华东仓B已复点到205件",
                       "B复点205件，A数据不太确定", "B复点205件，华南仓B数据有问题"):
            with self.subTest(phrase=phrase):
                s = self.start(turns=60)
                self.send(s, "B只剩100件")
                self.send(s, "B复点205件，没核对过")
                self.assertEqual(s.candidate()["status"], "blocked")
                self.send(s, phrase)
                self.assertEqual(s.candidate()["status"], "ready")
                s.apply_event(dict(type="update", changes=dict(region="华南")))
                self.send(s, "B只剩50件")
                s.apply_event(dict(type="update", changes=dict(region="华东", quantity=205)))
                self.assertEqual(s.candidate()["sku"], "B")
                s.apply_event(dict(type="update", changes=dict(quantity=206)))
                self.assertEqual(s.finish()["reason"], "stock_conflict")
                audit(s.trace.records, s.catalog)

    def test_changes_keep_earlier_warning(self):
        s = self.start()
        self.send(s, "B库存降到了100件。")
        for changes, sku in [({"quantity":100},"B"), ({"quantity":101},None), ({"coupon":2000},"A"),
                             ({"coupon":3500},None), ({"region":"华南"},"B"), ({"region":"华东"},None)]:
            s.apply_event(dict(type="update",changes=changes))
            self.assertEqual(s.candidate()["sku"], sku, changes)
        self.assertEqual(s.finish()["reason"], "stock_conflict")

    def test_below_zero_and_wrong_direction(self):
        for text in ("B只剩-2件", "B只剩 1 2 件", "B库存从100件降至200件", "B库存从200件升到100件",
                     "B不只剩100件", "B只剩100件吗？", "B只剩约100件", "B只剩100件吧",
                     "华南仓刚盘点完，商品 B 只剩 100 件", "B只剩100件，尚未核实", "如果B只剩100件"):
            reports = []
            facts, wait = parse_message(text,Catalog(),"华东",quantity=200,reports=reports)
            self.assertFalse(reports or facts, text)
            self.assertTrue(wait, text)

    def test_physical_total_and_saleable_subset(self):
        for msg in ("B复点205件，其中100件可售", "B复点205件，其中只有100件可售",
                    "B复点205件（其中一百件可售）", "华东仓复点后，B库存205件，其中可售100件",
                    "B复点后，库存为205件，其中可卖100件", "B复点205件，已预留105件，实际可售100件",
                    "B复点205件，其中可售100件、预留105件"):
            with self.subTest(msg=msg):
                s = self.start(turns=40)
                self.send(s, "B只剩40件")
                self.send(s, msg)
                caps = active_counts(s.trace.records, s.catalog, "华东")
                self.assertEqual(caps["B"]["count"], 100)
                self.assertEqual(s.candidate()["reason"], "stock_conflict")
                s.apply_event(dict(type="update", changes=dict(quantity=211)))
                self.assertEqual(s.candidate()["alternative"]["quantity"], 100)
                s.apply_event(dict(type="update", changes=dict(quantity=100)))
                self.assertEqual(s.finish()["quantity"], 100)
                audit(s.trace.records, s.catalog)

    def test_bad_subset_cannot_clear_an_earlier_limit(self):
        for msg in ("B复点205件，其中206件可售", "B复点205件，其中200件可售，数据不太确定",
                    "B复点205件，预留105件，可售200件", "B复点205件，其中可售200件，另105件不可售",
                    "B复点205件，其中约200件可售", "华南仓B复点205件，其中200件可售"):
            with self.subTest(msg=msg):
                s = self.start()
                self.send(s, "B只剩40件")
                self.send(s, msg)
                self.assertEqual(active_counts(s.trace.records, s.catalog, "华东")["B"]["count"], 40)
                self.assertEqual(s.finish()["reason"], "stock_conflict")
                audit(s.trace.records, s.catalog)

    def test_inline_recount_scope_and_replay(self):
        for first, pending in (("商品A可售148件", False), ("A库存待核实", True),
                               ("A库存不足120件", True)):
            with self.subTest(first=first):
                s = self.start(turns=60)
                self.send(s, f"华东仓复点后确认{first}，商品B可售91件。")
                event = next(r["data"] for r in reversed(s.trace.records) if r["kind"] == "event")
                self.assertEqual(event.get("pending_stock", {}).get("skus", []), ["A"] if pending else [])
                self.assertEqual(s.candidate()["reason"], "stock_conflict")
                for text in ("华东仓复点确认A可售148件，B可售205件吗？",
                             "华南仓盘点结果A库存100件、B库存205件。",
                             "如果华东仓复点确认A可售148件，B可售205件呢？"):
                    self.send(s, text)
                    self.assertEqual(s.candidate()["reason"], "stock_conflict")
                self.send(s, "华东仓复点确认商品A可售148件，商品B可售205件。")
                self.assertEqual(s.finish()["sku"], "B")
                audit(s.trace.records, s.catalog)

    def test_inline_recount_preserves_previous_transcripts(self):
        text = "华东仓复点确认商品A可售148件，商品B可售91件。"
        for version, counts in ((57, [148]), (58, [148, 91])):
            reports = []
            parse_message(text, Catalog(), "华东", policy=version, reports=reports)
            self.assertEqual([r["count"] for r in reports], counts)

    def test_mixed_recount_separators(self):
        for sep in ("、", " 和 ", "及", "，", "\n"):
            text = f"华东仓盘点结果A库存待核实{sep}商品B可售91件。"
            reports = []
            parse_message(text, Catalog(), "华东", reports=reports)
            self.assertEqual([(r["sku"], r["count"]) for r in reports], [("B", 91)], text)

    def test_recount_list_uses_every_item(self):
        for sep in ("、", "；", "，", " 和 ", "\n"):
            msg = "华东仓复点结果：" + sep.join(("商品A库存为300件", "B库存100件", "C可售80件"))
            with self.subTest(sep=sep):
                s = self.start(turns=50)
                self.send(s, "B只剩40件")
                self.send(s, msg)
                caps = active_counts(s.trace.records, s.catalog, "华东")
                self.assertEqual({k:v["count"] for k,v in caps.items()}, {"B":100, "C":80})
                self.assertEqual(s.finish()["reason"], "stock_conflict")
                audit(s.trace.records, s.catalog)

    def test_recount_list_qualifiers_and_warehouse_boundaries(self):
        for msg in ("华东仓复点结果：B库存205件、A库存300件吗？",
                    "华东仓复点结果：B库存205件、A库存300件？",
                    "华东仓复点后，A库存300件，B库存205件，B库存待核实",
                    "华南仓复点结果：A库存120件、B库存150件",
                    "华东仓复点后，A库存300件；C可售80件；华南仓复点后，B库存150件、A库存120件"):
            with self.subTest(msg=msg):
                s = self.start(turns=50)
                self.send(s, "B只剩40件")
                self.send(s, msg)
                self.assertEqual(active_counts(s.trace.records,s.catalog,"华东")["B"]["count"], 40)
                self.assertEqual(s.finish()["reason"], "stock_conflict")
                audit(s.trace.records, s.catalog)

    def test_recount_breakdown_is_local_to_each_row(self):
        for sep in ("，", "、", "；", "\n"):
            rows = sep.join(("A库存300件，其中240件可售", "B库存205件（其中100件可售）",
                             "C库存110件，已预留30件，实际可售80件"))
            for other_first in (False, True):
                east = "华东仓复点结果：" + rows
                south = "华南仓复点：A库存120件，B库存150件"
                msg = "，".join((south, east) if other_first else (east, south))
                with self.subTest(msg=msg):
                    s = self.start(turns=50)
                    self.send(s, "B只剩40件")
                    self.send(s, msg)
                    limits = active_counts(s.trace.records, s.catalog, "华东")
                    self.assertEqual({k:v["count"] for k,v in limits.items()}, dict(A=240, B=100, C=80))
                    self.assertEqual(s.finish()["reason"], "stock_conflict")
                    audit(s.trace.records, s.catalog)

    def test_impossible_subtotal_does_not_cancel_other_skus(self):
        for breakdown in ("（可售210件）", "，其中可售100件，已预留110件", "，已预留30件"):
            with self.subTest(breakdown=breakdown):
                s = self.start(turns=50)
                self.send(s, "B只剩40件")
                self.send(s, f"华东仓复点：A库存280件，B库存205件{breakdown}，C库存80件")
                limits = active_counts(s.trace.records, s.catalog, "华东")
                self.assertEqual({k:v["count"] for k,v in limits.items()}, dict(A=280, B=40, C=80))
                self.assertEqual(s.finish()["reason"], "stock_conflict")
                audit(s.trace.records, s.catalog)

    def test_followup_uses_saleable_amount_for_rejected_products(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = Workspace(Catalog(), Model(), tmp)
            view = w.create_chat({})
            for event in (
                dict(action="message", text="A复点50件，C复点30件"),
                dict(action="conditions", quantity=100, coupon="20", region="华东", min_margin="15"),
                dict(action="coupon", coupon="35"),
                dict(action="finish"),
            ):
                view = w.apply(view["id"], dict(event, last=view["records"][-1]["id"]))
            w = Workspace(Catalog(), Model(), tmp)
            def ask(text):
                return w.ask(view["id"], dict(sku="C", text=text, last=view["final_id"]))
            answer = ask("入选原因")
            self.assertIn("还差 70 件", answer["text"])
            self.assertNotIn("符合条件，但", answer["text"])
            self.assertIn("暂停发布", answer["text"])
            self.assertIn(view["stock_limits"]["C"]["event"], answer["refs"])
            self.assertIn("还差170件", ask("销量翻倍库存够吗？")["text"])
            self.assertEqual(ask("库存翻倍够吗？")["role"], "clarify")
            self.assertEqual(ask("上海销量翻倍库存够吗？")["role"], "clarify")

    def test_followup_distinguishes_paused_and_resumed_plans(self):
        for count in (206, 209, 210):
            with self.subTest(count=count), tempfile.TemporaryDirectory() as tmp:
                w = Workspace(Catalog(), Model(), tmp)
                view = w.create_chat({})
                for event in (
                    dict(action="coupon", coupon="35"),
                    dict(action="message", text="B复点205件"),
                    dict(action="conditions", quantity=206, coupon="35", region="华东", min_margin="15"),
                    dict(action="message", text=f"B复点{count}件"),
                    dict(action="finish"),
                ):
                    view = w.apply(view["id"], dict(event, last=view["records"][-1]["id"]))
                old, new = [r["id"] for r in view["records"] if r["kind"] == "event"
                            and r["data"].get("stock_reports")]
                for service in (w, Workspace(Catalog(), Model(), tmp)):
                    reply = service.ask(view["id"], dict(sku="B", text="为什么选这个商品？",
                                                        last=view["final_id"]))
                    self.assertIn("暂停发布", reply["text"])
                    self.assertIn(f"随后复点确认商品 B 可售 {count} 件", reply["text"])
                    self.assertIn("已解除暂停", reply["text"])
                    self.assertTrue({old, new}.issubset(reply["refs"]))

    def test_recount_corrections_and_questions(self):
        for msg, expected in (
            ("华东仓复点：A库存300件，B库存205件（可售100件）", 100),
            ("华东仓复点：B库存205件 (100件可售)，C库存110件", 100),
            ("B复点205件（可售100件吗？）", 40),
            ("B复点205件，不是205件，而是100件", 100),
            ("B复点205件，不是105件，而是100件", 40),
            ("B复点205件，其中可售100件吗？", 40),
            ("华东仓复点：B库存205件，其中100件可售", 100),
            ("华东仓复点：A库存300件，B库存205件，其中可售100件？", 40),
            ("华东仓复点：B库存205件，C库存80件，B以100件为准", 40),
            ("华东仓复点：B库存205件，其中100件可售，C库存80件，B更正为90件", 90)):
            with self.subTest(msg=msg):
                s = self.start(turns=50)
                self.send(s, "B只剩40件")
                self.send(s, msg)
                limits = active_counts(s.trace.records, s.catalog, "华东")
                self.assertEqual(limits["B"]["count"], expected)
                self.assertEqual(s.finish()["reason"], "stock_conflict")
                audit(s.trace.records, s.catalog)

    def test_hold_boundary(self):
        for n in (0, 1, 199, 200, 201, 210, 211):
            s = self.start()
            self.send(s, f"B只剩{n}件")
            self.assertEqual(s.finish()["status"], "blocked" if n < 200 else "ready")

    def test_proposals(self):
        for tail in ("吧", "试试", "试一下", "好了", ""):
            s = self.start()
            self.send(s, "建议把商品 B 的活动限量从 200 件改成 230 件" + tail + "，商品 A 的单件利润为 6 元。")
            self.assertEqual(s.finish()["quantity"], 200)
            self.assertEqual(sorted((r["data"].get("metric"),r["data"]["status"]) for r in s.trace.records
                                    if r["kind"] == "resolution"), [("margin","verified"),("quantity","rejected")])

    def test_trace_cannot_claim_approval(self):
        s = self.start()
        self.send(s,"B库存只有99件了。")
        s.finish()
        for change in ("count","delete","status","source"):
            rows = copy.deepcopy(s.trace.records)
            event = next(x for x in rows if x["data"].get("stock_reports"))
            if change == "count":
                event["data"]["stock_reports"][0]["count"] = 200
            elif change == "delete":
                del event["data"]["stock_reports"]
            elif change == "source":
                rows[-1]["data"]["stock_conflict"]["reports"][0]["event"] = "r0001"
            else:
                rows[-1]["data"]["status"] = "ready"
            with self.assertRaises(AuditError):
                audit(rows, s.catalog)

    def test_no_budget_for_check(self):
        s = self.start(turns=3)
        self.send(s, "B 只剩 100 件。")
        self.assertEqual(s.finish()["finish_reason"],"turn_budget_exhausted")
