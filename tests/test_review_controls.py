import unittest

from promotion.data import Catalog
from promotion.model import Model
from promotion.claims import parse_message
from promotion.portfolio import interpret


class ReviewControls(unittest.TestCase):
    def setUp(self):
        self.cat = Catalog()

    def test_batch_preferences_keep_their_scope(self):
        for prefix in ("", "本轮", "这批订单"):
            for text, goal in (("利润优先", "profit"), ("先保证总利润最高", "profit"),
                               ("追求更高的总利润", "profit"), ("在现有条件下尽量省钱", "saving"),
                               ("希望花最少的钱", "saving"), ("避免过度集中在单品上", "balance"),
                               ("尽量让各款分到的件数接近", "balance")):
                for vote in ("省钱", "利润", "分散", None):
                    self.assertEqual(interpret(prefix + text, vote)[0], goal)
                    self.assertIsNone(interpret(prefix + text + "吗？", vote)[0])
        for q in ("这批订单每单利润最高", "这批订单降低运输成本", "在现有条件下先不做决定",
                  "这批订单提高总利润，每人最多一件", "追求更高的总利润，先别选"):
            self.assertIsNone(interpret(q, "利润")[0])

    def test_complete_rankings_preserve_metric_and_direction(self):
        from promotion.portfolio import preference_guard
        for text, goal in (("争取总利润最大化", "profit"), ("按预计总利润从高到低排", "profit"),
                           ("把发券支出降下来", "saving"), ("选券费总额最低的组合", "saving"),
                           ("降低对单个商品的依赖", "balance"), ("选供货最均匀的组合", "balance")):
            for vote in ("分散", "利润", "省钱", "未知", None):
                self.assertIsNone(preference_guard(text))
                self.assertEqual(interpret(text, vote)[0], goal, text)
                for other in ("请问能否" + text, text + "吗", text + "，暂不决定"):
                    self.assertIsNone(interpret(other, vote)[0], other)
        for text in ("按总利润从低到高排", "按券费从高到低排序", "先考虑节约成本",
                     "只看总收益", "各款利润均衡分配", "选每单利润最高的组合"):
            self.assertIsNone(interpret(text, "利润")[0], text)
        self.assertIsNone(interpret("争取总利润最大化", "利润", version=20)[0])

    def test_equal_offers_keep_balance_separate_from_mandatory_coverage(self):
        from types import SimpleNamespace
        from promotion.portfolio import unique_decision, preference_guard
        offers = {goal: {"units": {"A": 300, "D": 250}} for goal in ("profit", "saving", "balance")}
        req = SimpleNamespace(preference="让每款分到的数量接近一点")
        self.assertEqual(unique_decision(req, offers)["route"], "unique")
        self.assertEqual(unique_decision(req, offers, version=20)["route"], "ambiguous")
        for text in ("确保每款都分到货", "每个商品都要上架", "尽量均衡，每款都必须分到"):
            req.preference = text
            self.assertIsNone(unique_decision(req, offers)["goal"])
            self.assertEqual(preference_guard(text), "terms")

    def test_recount_notes_do_not_change_saleable_quantity(self):
        for note, accepted in (("其中10件已完成包装", True), ("其中10件已贴标", True),
                               ("其中10件已贴标但不能发货", False), ("其中10件已锁定", False),
                               ("待重新清点", False), ("另有疑问，先不要采用", False)):
            reports = []
            parse_message("华东仓商品B复点后可售205件，" + note + "。", self.cat, "华东", reports=reports)
            self.assertEqual([r["count"] for r in reports], [205] if accepted else [], note)

    def test_remaining_after_count_and_confirmed_sellout(self):
        def observed(text, **kwargs):
            reports = []
            parse_message(text, self.cat, "华东", reports=reports, **kwargs)
            return [(item["sku"], item["count"], item["recount"]) for item in reports]

        for text in ("华东仓商品B复点后还有205件。", "B复点后，仍有２０５件", "盘点后B还有二百零五件"):
            self.assertEqual(observed(text), [("B", 205, True)], text)
        self.assertEqual(observed("华东仓商品B复点后还有205件。", policy=36), [])
        for text in ("C已售罄", "华东仓商品 C 卖完了。", "C目前没货"):
            self.assertEqual(observed(text), [("C", 0, False)], text)
        for text in ("华南仓B复点后还有205件", "B复点后还有205件吗？", "B还有205件",
                     "B复点后还有205件，其中10件被冻结", "B复点后还有205件，确认后再说",
                     "B复点后还有205件，尚未核实", "华南C卖完了", "C没卖完", "C已售罄吗？",
                     "如果C卖完了", "C昨天卖完了", "C已售罄，尚待确认"):
            self.assertFalse(observed(text), text)

    def test_sellout_and_recount_in_one_message(self):
        def counts(text, **args):
            reports = []
            parse_message(text, self.cat, "华东", reports=reports, **args)
            return {item["sku"]: item["count"] for item in reports}

        mixed = "华东仓B复点后还有205件，C已售罄。"
        self.assertEqual(counts(mixed, policy=37), {"B": 205})
        self.assertEqual(counts(mixed), {"B": 205, "C": 0})
        self.assertEqual(counts("C已售罄，B复点后还有205件。"), {"B": 205, "C": 0})
        self.assertEqual(counts("B已售罄、C已卖完"), {"B": 0, "C": 0})
        self.assertEqual(counts("B可售量为0件，请重新分配"), {"B": 0})
        self.assertEqual(counts("华南仓B已售罄，华东仓C已售罄"), {"C": 0})
        for text in ("华南仓B卖完了，C也没货了", "B卖完了，C已售罄，尚未核实",
                     "B已售罄，C卖完了吗？", "B没卖完", "B可售量为0件吗？"):
            self.assertFalse(counts(text), text)

    def test_restricted_recount_cannot_release_an_old_hold(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from promotion.web import Workspace
        with TemporaryDirectory() as tmp:
            w = Workspace(self.cat, Model(), Path(tmp))
            for strategy in ("dynamic", "round-robin"):
                for note in ("已全部冻结", "现已全部预留给其他订单", "已全部锁定", "随后发现数据错误"):
                    v = w.create_chat(dict(strategy=strategy, max_turns=60))
                    key = v["id"]
                    w.apply(key, dict(action="coupon", coupon=35))
                    for message in ("华东仓B只剩100件", "华东仓B复点后还有205件，" + note):
                        v = w.apply(key, dict(action="message", text=message))
                        self.assertEqual(v["output"]["status"], "blocked", message)
                    v = w.apply(key, dict(action="message", text="华东仓B复点后还有205件"))
                    self.assertEqual(v["output"]["status"], "ready")
                    self.assertEqual(v["output"]["sku"], "B")
            restored = Workspace(self.cat, Model(), Path(tmp))
            self.assertFalse(restored.archive_errors)
            self.assertEqual(len(restored.views), 8)

    def test_named_stock_holds_are_scoped(self):
        from promotion.count_language import partial_counts

        for message, expected in (
            ("B库存全部冻结", "B"), ("B、C均已售罄", "BC"), ("B已售罄，请换一款", "B"),
            ("B全部库存被冻结", "B"), ("B的所有库存为0件", "B"), ("B已全部冻结，C也已售罄", "BC"),
            ("B已解除冻结，C已重新上架", ""), ("B单件利润为0元", ""), ("B限量为0件", ""),
            ("华南仓B和C均已售罄，华东仓D暂不可售", "D"), ("B库存为0件", "B"),
            ("华东仓：B已售罄，C复点后可售30件", "B"), ("华南仓B库存全部冻结", ""),
            ("B没有被冻结", ""), ("B库存冻结了吗？", ""), ("B库存冻结已解除", ""),
            ("B已售罄，C已售罄，尚未核实", ""), ("B复点后还有205件，已扣除10件预留", ""),
        ):
            self.assertEqual(partial_counts(message, "华东", details=9)[1], set(expected), message)
        self.assertFalse(partial_counts("B库存全部冻结", "华东", details=8)[1])

    def test_single_stock_hold_invalidates_an_open_combination(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from promotion.web import Workspace
        from promotion.joint import process
        with TemporaryDirectory() as tmp:
            w = Workspace(self.cat, Model(), Path(tmp))
            for strategy in ("dynamic", "round-robin"):
                v = w.create_chat(dict(strategy=strategy, max_turns=60))
                key = v["id"]
                v = w.apply(key, dict(action="coupon", coupon=35))
                args = dict(session=key, strategy=strategy, anchor=v["records"][-1]["id"],
                            revision=0, budget=120)

                def step(kind, value=None):
                    event = dict(kind=kind)
                    if value is not None:
                        event["value"] = value
                    current = process(w, dict(args, event=event))
                    args["revision"] = current["revision"]
                    return current

                step("conditions", dict(quantity=319, slots=3, coupon=2000, extra=1000,
                                        budget=1000000, preference="利润优先"))
                v = w.apply(key, dict(action="message", text="B和C都卖完了"))
                self.assertEqual(v["output"]["status"], "blocked")
                for current in (process(w, args), step("message", "华南仓B复点后可售205件")):
                    for offer in current["options"].values():
                        self.assertFalse({"B", "C"}.intersection(offer["units"]))
                updated = step("message", "华东仓B复点后可售205件")
                self.assertEqual(updated["options"]["profit"]["units"]["B"], 205)
                self.assertTrue(all("C" not in p["units"] for p in updated["options"].values()))
                step("choose", "profit")
                final = step("finish")
                reopened = Workspace(self.cat, Model(), Path(tmp))
                self.assertFalse(reopened.archive_errors)
                self.assertEqual(process(reopened, args), final)

    def test_scoped_recount(self):
        cat = self.cat
        prefix = "华东仓商品 B 复点后可售 205 件"
        for note in ("结果作废","该数字无效","仓管还在核对","先别解除暂停","这条先不要用",
                     "只是初步结果","再核实一下","需确认后再用","还没来得及确认",
                     "已确认，先不采用","复核中","暂不生效","这条盘点结果已作废","205件作废"):
            with self.subTest(note=note):
                r=[]
                parse_message(prefix+"，"+note+"，华东仓商品 A 复点后可售 201 件。",cat,"华东",quantity=200,reports=r)
                self.assertEqual([(x["sku"], x["count"]) for x in r],[("A",201)])
        for note in ("A 的数字有误","已确认","以此为准","旧数据作废","库存无误"):
            r=[]
            parse_message(prefix+"，"+note,cat,"华东",quantity=200,reports=r)
            self.assertEqual([x["count"] for x in r],[205])

    def test_named_and_group_retractions(self):
        for first, second in (("A", "B"), ("B", "A")):
            prefix = f"华东仓复点：{first}可售184件，{second}可售203件，"
            for note, keep in (("仅A作废", ["B"]), ("只有商品B的盘点结果未确认", ["A"]),
                               ("这两个数都先别用", []), ("A数据作废", ["B"]),
                               ("C的数据有误", [first, second]), ("仅撤回B", ["A"]),
                               ("A和B都作废", []), ("B作废，A作废", [])):
                with self.subTest(prefix=prefix, note=note):
                    reports = []
                    parse_message(prefix + note + "。", self.cat, "华东", reports=reports)
                    self.assertEqual([x["sku"] for x in reports], keep)

    def test_recount_wait_and_referenced_amount(self):
        for note in ("等主管核对之后再确认", "仓库说还没确认", "刚才的197件作废",
                     "暂时别改", "等负责人签字", "仓管还要复点一次",
                     "这个数字暂缓采用", "先不要录入", "仓库还没核实库存", "确认后才有效", "但是已经确认作废了", "已确认，不过仓管说仍需核实"):
            with self.subTest(note=note):
                reports = []
                parse_message("华东仓B复点可售197件，" + note + "。", self.cat, "华东", reports=reports)
                self.assertEqual(reports, [])
        for note in ("旧数据作废", "仓库说已经核对无误", "刚才的170件作废"):
            reports = []
            parse_message("华东仓B复点可售197件，" + note + "。", self.cat, "华东", reports=reports)
            self.assertEqual([x["count"] for x in reports], [197])

    def test_previous_policy(self):
        msg="华东仓商品 B 复点后可售 205 件，这条盘点结果作废。"
        old=[]
        parse_message(msg,self.cat,"华东",quantity=200,reports=old,policy=24)
        self.assertEqual(old[0]["count"],205)
        new=[]
        parse_message(msg,self.cat,"华东",quantity=200,reports=new)
        self.assertEqual(new,[])

    def test_uncertain_preference(self):
        for text in ["以省钱为主，我还没最终决定","领导说利润优先","先按利润最高，等我确认",
                     "分散供货是不是更好","利润优先，不过先不要按这个执行"]:
            for response in ("利润","省钱","分散",None):
                self.assertIsNone(interpret(text,response)[0])

    def test_replacement_preserves_quantity(self):
        for note in ("这条盘点结果作废", "别用这个数字", "这个数有误"):
            for change in ("实际是", "改为", "更正为", "现在是"):
                reports = []
                parse_message("华东仓商品 B 复点后可售 205 件，"+note+"，"+change+"80 件。",
                              self.cat, "华东", quantity=200, reports=reports)
                self.assertEqual([r["count"] for r in reports], [80])

    def test_limit_is_not_a_count(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from promotion.web import Workspace
        from promotion.joint import process

        with TemporaryDirectory() as root:
            w = Workspace(self.cat, Model(), Path(root))
            msg = "华东仓商品 B 盘点后可售不足 200 件。"
            for strategy in ("dynamic", "round-robin"):
                v = w.create_chat(dict(strategy=strategy, max_turns=48))
                v = w.apply(v["id"], dict(action="coupon", coupon=35))
                for neutral in (msg.replace("华东","华南"), msg.replace("。","吗？"),"如果"+msg):
                    v = w.apply(v["id"],dict(action="message",text=neutral))
                    self.assertEqual(v["output"]["status"],"ready")
                args = dict(session=v["id"],strategy=strategy,budget=72,anchor=v["records"][-1]["id"])
                s = process(w,dict(args,revision=0,event=dict(kind="conditions",
                            value=dict(quantity=400,coupon=2000,held_sku="B",hold=32))))
                self.assertEqual(s["selected"]["units"]["B"],100)
                v = w.apply(v["id"],dict(action="message",text=msg))
                self.assertTrue(v["output"]["stock_conflict"]["pending"])
                s = process(w,dict(session=v["id"]))
                self.assertIn("B",s["stock_disputes"])
                self.assertTrue(all("B" not in o["units"] for o in s["options"].values()))
                v = w.apply(v["id"],dict(action="message",text="华东仓商品 B 复点后可售 205 件。"))
                self.assertEqual(v["output"]["status"],"ready")
                s = process(w,dict(session=v["id"]))
                self.assertEqual(s["options"]["profit"]["units"]["B"],100)
                args["anchor"] = v["records"][-1]["id"]
                s = process(w,dict(args,revision=s["revision"],event=dict(kind="message",value=msg)))
                self.assertIn("B",s["stock_disputes"])
                self.assertEqual(s,process(w,dict(session=v["id"])))
                self.assertTrue(all("B" not in o["units"] for o in s["options"].values()))

    def test_range_and_exact_count_travel_together(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from promotion.web import Workspace
        from promotion.joint import process

        with TemporaryDirectory() as root:
            w = Workspace(self.cat, Model(), Path(root))
            for text in ("华东仓盘点，B可售不足200件，A可售50件。",
                         "华东仓复点：A可售50件，B可售最多200件。",
                         "华东仓商品 B 复点后可售不足 200 件。商品 A 盘点后可售 50 件。"):
                for direct in (False, True):
                    v = w.create_chat(dict(strategy="dynamic", max_turns=48))
                    v = w.apply(v["id"], dict(action="coupon", coupon=35))
                    args = dict(session=v["id"], strategy="dynamic", budget=72, anchor=v["records"][-1]["id"])
                    s = process(w, dict(args, revision=0, event=dict(kind="conditions",
                                value=dict(quantity=200, coupon=2000))))
                    if direct:
                        s = process(w, dict(args, revision=s["revision"], event=dict(kind="message", value=text)))
                    else:
                        v = w.apply(v["id"], dict(action="message", text=text))
                        self.assertEqual(v["output"]["status"], "blocked")
                        self.assertEqual(v["stock_limits"]["A"]["count"], 50)
                        args["anchor"] = v["records"][-1]["id"]
                        s = process(w, dict(session=v["id"]))
                    self.assertIn("B", s["stock_disputes"])
                    self.assertTrue(s["options"])
                    for opt in s["options"].values():
                        self.assertNotIn("B", opt["units"])
                        self.assertLessEqual(opt["units"].get("A", 0), 50)
                    s = process(w, dict(args, revision=s["revision"], event=dict(
                        kind="message", value="华东仓商品 B 复点后可售 205 件。")))
                    self.assertFalse(s.get("stock_disputes"))
                    self.assertEqual(s, process(w, dict(session=v["id"])))

    def test_waiting_for_confirmation_is_not_a_stock_update(self):
        prefix = "华东仓商品 B 复点后可售 205 件，"
        for tail in ("该结果已撤回", "此条作废", "暂时先别用", "目前还在复核", "暂定",
                     "等我确认", "待确认后再用", "等仓库确认", "该数值无效", "先不确认", "暂时不能用", "确认后再执行"):
            reports = []
            parse_message(prefix+tail+"。", self.cat, "华东", reports=reports)
            self.assertEqual(reports, [], tail)

    def test_opposite_preference_never_selects_automatically(self):
        for text in ("提高发券成本", "最大化成本", "降低毛利", "希望净收益最小",
                     "最小化净收益", "利润少一点", "增加开销", "成本越大越好"):
            for reply in (None, "利润", "省钱", "分散"):
                self.assertIsNone(interpret(text, reply)[0], text)
        for text, goal in (("提高总利润", "profit"), ("降低发券成本", "saving"),
                           ("几款尽量平均铺货", "balance"), ("折扣投入能少则少", "saving"), ("不要集中在一款商品上", "balance")):
            self.assertEqual(interpret(text)[0], goal, text)

    def test_range_question_does_not_update_either_product(self):
        from promotion.count_language import pending_notices

        for rows in ("B可售不足200件，A可售120件", "A可售120件，B可售不足200件"):
            for q in ("？", "吗？"):
                text = "华东仓复点，" + rows + q
                reports = []
                parse_message(text, self.cat, "华东", reports=reports)
                self.assertEqual(reports, [])
                self.assertFalse(pending_notices(text, "华东"))

    def test_archived_preferences_and_live_decisions(self):
        from promotion.data import read_json
        from promotion.portfolio import evaluate
        from promotion.portfolio_check import ARCHIVE_VERSION, EVIDENCE, Recorded

        for file in ("preferences.json", "contrast.json"):
            cases = read_json(EVIDENCE / file)
            self.assertEqual(len(cases), 20)
            for case in cases:
                with self.subTest(file=file, text=case["text"]):
                    args = dict(preference=case["text"])
                    saved = case["decision"]
                    replay = Recorded(saved)
                    prior = evaluate(self.cat, replay, args, preference_version=ARCHIVE_VERSION)
                    self.assertTrue(replay.used)
                    self.assertEqual(prior["decision"], saved)
                    self.assertEqual(prior["stress"], case["stress"])
                    current = Recorded(saved)
                    live = evaluate(self.cat, current, args)
                    self.assertTrue(current.used)
                    self.assertEqual(live["decision"]["goal"], saved["goal"])
                    self.assertEqual(live["stress"], case["stress"])
                    if case["text"] == "库存不对，请核实":
                        self.assertIsNone(live["decision"]["goal"])
                        self.assertEqual(live["decision"]["route"], "ambiguous")

    def test_retraction_after_sale_proposal_and_separate_pending_stock(self):
        for sku in self.cat.priority:
            for proposal in ("活动先放400件", "活动可卖400件", "建议限量400件"):
                with self.subTest(sku=sku, proposal=proposal):
                    claims, notes = parse_message(
                        f"{sku}有500件，{proposal}，消息有误", self.cat, "华东", quantity=200
                    )
                    self.assertFalse(claims)
                    self.assertTrue(notes)
        claims, notes = parse_message(
            "商品 B 的限量改成 215 件，商品 D 的库存待核实。", self.cat, "华东", quantity=200
        )
        self.assertEqual(claims, [dict(sku="B", metric="quantity", claimed=215)])
        self.assertEqual(len(notes), 1)

    def test_hold_before_number_and_net_recount(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from promotion.web import Workspace
        from promotion.audit import audit
        with TemporaryDirectory() as folder:
            w = Workspace(self.cat, Model(), Path(folder))
            for mode in ("dynamic", "round-robin"):
                chat = w.create_chat(dict(strategy=mode, max_turns=90))
                key = chat["id"]
                w.apply(key, dict(action="coupon", coupon=35))
                for note, status in (
                    ("华东仓 B 只剩199件", "blocked"),
                    ("暂扣10件", "blocked"), ("已扣除10件冻结库存", "ready"),
                    ("截止今天，暂扣10件", "blocked"), ("已扣10件", "ready"),
                    ("另有10件在途，冻结10件", "blocked"), ("另有10件在途", "ready"),
                    ("已扣除10件，仍需扣除5件", "blocked"), ("已扣除10件预留", "ready"),
                    ("暂时锁定10件", "blocked"), ("暂扣0件", "ready"),
                    ("需另留10件", "blocked"), ("已核实", "ready")
                ):
                    text = note if note.startswith("华东") else "华东仓 B 复点后可售205件，" + note + "。"
                    result = w.apply(key, dict(action="message", text=text))
                    self.assertEqual(result["output"]["status"], status, text)
                audit(w.apply(key, dict(action="finish"))["records"], self.cat)

    def test_restrictions_survive_manual_selection_and_replay(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from promotion.web import Workspace
        from promotion.joint import process
        with TemporaryDirectory() as folder:
            w = Workspace(self.cat, Model(), Path(folder))
            source = w.create_chat(dict(strategy="dynamic", max_turns=60))
            params = dict(session=source["id"], revision=0, strategy="dynamic",
                          anchor=source["records"][-1]["id"], budget=80)

            def step(kind, value):
                result = process(w, dict(params, event=dict(kind=kind, value=value)))
                params["revision"] = result["revision"]
                self.assertEqual(process(w, params), result)
                return result

            step("conditions", dict(quantity=400, held_sku="B", hold=32))
            state = step("message", "华东仓 B 复点后可售205件，暂扣10件。")
            self.assertIn("B", state["stock_disputes"])
            for offer in state["options"].values():
                self.assertNotIn("B", offer["units"])
            state = step("message", "华东仓 B 复点后可售205件，已扣除10件冻结库存。")
            self.assertEqual(state["records"][-1]["data"]["bounds"]["capacity"]["B"], 173)
            for note in ("只允许老用户参加", "需要门店自取"):
                for ranking in ("优先考虑利润", "先考虑均衡供货"):
                    for text in (note + "，" + ranking, ranking + "，" + note):
                        step("conditions", dict(preference=text))
                        with self.assertRaisesRegex(ValueError, "未计入"):
                            step("choose", "profit")
            for term in ("两款不能同时卖", "禁止混卖", "同类商品不得一起上架",
                         "销量翻倍", "每个商品都要上架", "偏远地区不能发", "支持无理由退货"):
                old = step("conditions", dict(preference="总利润最高，" + term))
                with self.assertRaisesRegex(ValueError, "未计入"):
                    step("choose", "profit")
                with self.assertRaisesRegex(ValueError, "未计入"):
                    process(w, dict(params, event=dict(kind="finish")))
                self.assertEqual(process(w, params), old)

    def test_return_from_combination_rechecks_only_the_same_warehouse_and_product(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from promotion.web import Workspace, SessionChanged
        from promotion.joint import process
        for strategy in ("dynamic", "round-robin"):
            for note, follow, blocked in (
                ("华东仓商品A复点后可售40件", "", True),
                ("华东仓商品A库存待核实", "", True),
                ("华东仓商品A只剩199件", "华东仓商品A复点后可售205件", False),
                ("华东仓商品A只剩199件", "华南仓商品A复点后可售200件", True),
                ("华东仓商品A只剩199件", "华东仓商品B复点后可售205件", True),
                ("华东仓商品A只剩200件", "", False),
                ("华南仓商品A只剩40件", "", False),
                ("华东仓商品B只剩40件", "", False),
            ):
                with self.subTest(strategy=strategy, note=note, follow=follow), TemporaryDirectory() as tmp:
                    w = Workspace(self.cat, Model(), Path(tmp))
                    s = w.create_chat(dict(strategy=strategy, max_turns=60))
                    key = s["id"]
                    args = dict(session=key, revision=0, strategy=strategy, anchor=s["records"][-1]["id"], budget=80)

                    def step(kind, value=None):
                        event = dict(kind=kind)
                        if value is not None:
                            event["value"] = value
                        result = process(w, dict(args, event=event))
                        args["revision"] = result["revision"]
                        return result

                    step("conditions", dict(quantity=400, coupon=2000, slots=3, budget=800000,
                                            hold=32, held_sku="A"))
                    result = step("message", note)
                    if result["options"]:
                        step("choose", "profit")
                        step("finish")
                    else:
                        step("stop")
                    if follow:
                        w.apply(key, dict(action="message", text=follow))
                    view = w.view(key)
                    self.assertEqual(view["output"]["status"], "blocked" if blocked else "ready")
                    if blocked:
                        with self.assertRaises(SessionChanged):
                            w.apply(key, dict(action="finish", seen_joint_stock={}))
                    final = w.apply(key, dict(action="finish", seen_joint_stock=view.get("joint_count", {})))
                    self.assertEqual(final["output"]["status"], view["output"]["status"])
                    reopened = Workspace(self.cat, Model(), Path(tmp))
                    self.assertFalse(reopened.archive_errors)
                    self.assertEqual(reopened.view(key)["output"], final["output"])

    def test_manual_choice_checks_the_actual_number_of_products(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from promotion.web import Workspace
        from promotion.joint import process
        for strategy in ("dynamic", "round-robin"):
            with TemporaryDirectory() as tmp:
                w = Workspace(self.cat, Model(), Path(tmp))
                s = w.create_chat(dict(strategy=strategy, max_turns=60))
                args = dict(session=s["id"], revision=0, strategy=strategy, anchor=s["records"][-1]["id"], budget=120)

                def step(kind, value=None):
                    event = dict(kind=kind)
                    if value is not None:
                        event["value"] = value
                    result = process(w, dict(args, event=event))
                    args["revision"] = result["revision"]
                    return result

                for note in ("同一账号只能下单一次", "只考虑自营商品", "只限首购用户", "所有商品当天出库",
                             "一人一单", "限制单人领券次数"):
                    prev = step("conditions", dict(preference="利润优先，" + note, quantity=400,
                                                   coupon=2000, slots=3, budget=800000))
                    with self.assertRaisesRegex(ValueError, "未计入"):
                        step("choose", "profit")
                    self.assertEqual(process(w, args), prev)
                for note in ("不要超过两款", "至多可选２款", "两款以内", "不多于两种",
                             "不能多于两款", "最多只能选两款", "少于三款", "不足三款"):
                    prev = step("conditions", dict(preference="利润优先，" + note))
                    with self.assertRaisesRegex(ValueError, "有 3 款"):
                        step("choose", "balance")
                    self.assertEqual(process(w, args), prev)
                    step("choose", "profit")
                s = w.create_chat(dict(strategy=strategy, max_turns=60))
                args.update(session=s["id"], revision=0, anchor=s["records"][-1]["id"])
                step("conditions", dict(quantity=400, coupon=2000, slots=3, budget=800000))
                for note in ("至少使用三款", "至少上3款", "最少上架３款商品", "三款都要有", "只选单品",
                             "只用单款", "不能少于三款", "三款起", "三款以上", "不要只选两款",
                             "超过两款", "不止两款", "三款都得有", "不能低于三款"):
                    prev = step("conditions", dict(preference="利润优先，" + note))
                    with self.assertRaisesRegex(ValueError, "有 2 款"):
                        step("choose", "profit")
                    self.assertEqual(process(w, args), prev)
                step("choose", "balance")
                final = step("finish")
                self.assertEqual(len(final["selected"]["units"]), 3)
                self.assertEqual(process(w, args), final)

    def test_count_bounds_accept_all_allowed_sizes(self):
        from promotion.portfolio import assortment_warning
        for condition, expected in (
            ("最多只能选两款", {1, 2}), ("不能多于两款", {1, 2}), ("少于三款", {1, 2}),
            ("不能少于两款", {2, 3}), ("超过两款", {3}), ("不止两款", {3}),
            ("不超过两款", {1, 2}), ("只能选两款", {2}), ("两款至三款", {2, 3}),
            ("最多使用三种优惠券", {1, 2, 3}), ("避免集中在一款商品上", {1, 2, 3}),
        ):
            allowed = {n for n in (1, 2, 3) if not assortment_warning(
                condition, {"units": dict.fromkeys("ABC"[:n], 1)})}
            self.assertEqual(allowed, expected, condition)

    def test_implicit_review_uses_the_request_and_requires_confirmation(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from promotion.web import Workspace
        from promotion.joint import process

        class Reviewer:
            mode = "local-llm"
            name = "test"

            def request(self, payload):
                calls.append(payload)
                label = "未知" if len(calls) == 1 else vote
                return dict(choices=[dict(message=dict(content=label))],
                            usage=dict(prompt_tokens=100, completion_tokens=2))

        for vote, expected in (("分散", "balance"), ("利润", None), ("未知", None)):
            with TemporaryDirectory() as tmp:
                calls = []
                w = Workspace(self.cat, Model(), Path(tmp))
                s = w.create_chat(dict(strategy="dynamic", max_turns=60))
                w.model = Reviewer()
                args = dict(session=s["id"], revision=0, strategy="dynamic", anchor=s["records"][-1]["id"], budget=120)
                text = "我想把货摊开卖"
                terms = dict(quantity=319, preference=text, extra=1000, coupon=2000, slots=3, budget=1000000)
                result = process(w, dict(args, event=dict(kind="conditions", value=terms)))
                self.assertEqual(len(calls), 2)
                self.assertEqual(calls[1]["messages"][-1]["content"], text)
                self.assertEqual(result["goal"], expected)
                if expected:
                    self.assertEqual(result["route"], "suggestion")
                args["revision"] = result["revision"]
                with self.assertRaises(ValueError):
                    process(w, dict(args, event=dict(kind="finish")))
                self.assertEqual(process(w, args), result)
                self.assertEqual(len(calls), 2)

    def test_spoken_goals_and_review_budget(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from promotion.web import Workspace
        from promotion.joint import process

        class Votes:
            mode = "local-llm"
            name = "test"

            def request(self, payload):
                return dict(choices=[dict(message=dict(content=next(replies)))],
                            usage=dict(prompt_tokens=100, completion_tokens=2))

        for text, first, second, expected, budget in (
            ("把货摊开", "均摊", "未知", "balance", 7),
            ("把货摊开", "均摊", "未知", None, 6),
            ("希望各个商品铺开", "利润", "分散", "balance", 7),
            ("我想把货摊开卖", "利润", "利润", None, 7),
            ("我想把货摊开卖", "利润或均摊", "未知", None, 7),
            ("希望压货少一点", "省钱", "分散", None, 7),
            ("请让这几款商品都匀着卖", "均摊", "未知", "balance", 7),
            ("请让这几款商品都匀着卖吗", "均摊", "未知", None, 7),
            ("不希望几款商品都匀着卖", "均摊", "未知", None, 7),
            ("这批货的赚头要大点", "多赚钱", "未知", "profit", 7),
            ("希望净剩多些", "赚钱", "未知", "profit", 7),
            ("我想净剩更多些", "减少", "利润", "profit", 7),
            ("希望净剩越少越好", "利润", "利润", None, 7),
            ("净剩再多点", "提高净收益", "未知", "profit", 7),
            ("这次净剩再高一点吗", "提高净收益", "未知", None, 7),
            ("我希望净剩再多点", "提高净收益或降低券费", "未知", None, 7),
        ):
            with self.subTest(text=text, budget=budget), TemporaryDirectory() as tmp:
                w = Workspace(self.cat, Model(), Path(tmp))
                s = w.create_chat(dict(strategy="dynamic", max_turns=60))
                args = dict(session=s["id"], revision=0, strategy="dynamic", anchor=s["records"][-1]["id"], budget=budget)
                replies = iter((first, second))
                w.model = Votes()
                terms = dict(quantity=319, preference=text, extra=1000, coupon=2000, slots=3, budget=1000000)
                result = process(w, dict(args, event=dict(kind="conditions", value=terms)))
                self.assertEqual(result["goal"], expected)
                if "压货" in text:
                    message = result["records"][-1]["data"]["text"]
                    self.assertIn("319 件", message)
                    self.assertIn(str(result["options"]["balance"]["peak"]) + " 件", message)
                args["revision"] = result["revision"]
                with self.assertRaises(ValueError):
                    process(w, dict(args, event=dict(kind="finish")))
                approved = process(w, dict(args, event=dict(kind="choose", value="balance")))
                args["revision"] = approved["revision"]
                final = process(w, dict(args, event=dict(kind="finish")))
                self.assertEqual(final["goal"], "balance")
                self.assertTrue(final["closed"])

    def test_exact_unit_profit_and_loss_messages(self):
        for text, cents in (("B单件利润只有20.99元",2099),("B每件净赚21元",2100),
                            ("B每件亏损2.01元",-201),("B每卖出一件就亏损5元",-500),
                            ("B单件利润为负3元",-300),("B单件利润为−1元",-100)):
            claims, unknown = parse_message(text, self.cat, "华东")
            self.assertEqual(claims, [dict(sku="B",metric="margin",claimed=cents)],text)
            self.assertFalse(unknown)
            self.assertFalse(parse_message(text, self.cat, "华东",policy=39)[0])
        for text in ("B每件亏损2元吗？","B亏损2元","B单件利润至少21元","B每件亏损2.001元",
                     "B每件要亏2元，尚未核实","B预计每件净赚21元","B单件利润只有5元？"):
            self.assertFalse(parse_message(text,self.cat,"华东")[0],text)

    def test_exact_distribution_cannot_be_acknowledged_by_choosing_a_goal(self):
        from promotion.portfolio import preference_guard
        for q in ("每种商品均分","希望尽量分散，每款都必须参加","一款都不能少","每一款都参加","各款件数完全相同",
                  "利润优先，所有商品全部入选","各款必须严格平分"):
            self.assertEqual(preference_guard(q),"terms",q)
            self.assertIsNone(interpret(q,"分散")[0])
        for q in ("希望尽量分散，每款都选","希望每款都分到，尽量均匀","各款分配尽量均匀","尽量让每款数量一样","不要求每款件数相同","优先考虑总利润"):
            self.assertNotEqual(preference_guard(q),"terms",q)

    def test_explicit_peak_ranking_is_not_a_discount(self):
        for q in ("优先降低单款峰值","按单款峰值最低来分","请尽量压低单款供货峰值"):
            for reply in ("省钱","利润","分散",None):
                self.assertEqual(interpret(q,reply)[0],"balance")
            self.assertIsNone(interpret(q+"吗？","分散")[0])
            self.assertIsNone(interpret(q+"，每种商品均分","分散")[0])

    def test_outage_fact_is_distinct_from_consequence_and_rumor(self):
        from promotion.count_language import partial_counts
        for text, expected in (("B断货了，现在还够卖吗？", {"B"}), ("B暂时断供，怎么补？", {"B"}),
                               ("B和C都缺货了", {"B","C"}), ("B已售罄，利润会少多少？", {"B"}),
                               ("B没货了，消息属实吗？", set()), ("如果B断货，C也缺货", set()),
                               ("B未断货", set()), ("华南B停供了", set()), ("B已售罄，尚未核实", set())):
            self.assertEqual(partial_counts(text, "华东", details=11)[1], expected, text)

    def _question_session(self, strategy):
        from promotion.joint import Meeting, ReplyTape
        from promotion.linked_check import parent
        from promotion.claims import CLAIM_POLICY
        settings = dict(parent(strategy), review_policy=CLAIM_POLICY, dispute_version=3,
                        confirmed_only=5, allocation_check=1, coordination_version=1)
        s = Meeting(self.cat, settings)
        terms = dict(quantity=319, preference="利润最高", extra=1000, coupon=2000, slots=3, budget=1000000)
        s.step(dict(kind="conditions", value=terms), ReplyTape(Model()))
        return s

    def test_questions_leave_all_choices_intact_and_replay(self):
        from copy import deepcopy
        from promotion.joint import Meeting, ReplyTape

        class Reviewer:
            mode = "local-llm"
            name = "test"

            def request(self, payload):
                return dict(choices=[dict(message=dict(content=vote))],
                            usage=dict(prompt_tokens=100, completion_tokens=2))

        for strategy in ("dynamic", "round-robin"):
            s = self._question_session(strategy)
            before = deepcopy((s.selected, s.options, s.goal, s.issue, s.req, s.caps, s.probe))
            both = "如果某款断供，预计利润少多少？"
            for text, vote, roles, expected in (
                    ("节约券费会少赚多少？", "财务", ["pricing"], "1045.00"),
                    ("节约券费会少赚多少？", "库存", [], "未能确定"),
                    ("哪款断货影响最大？", "仓库", ["inventory"], "209"),
                    (both, "财务", ["pricing", "inventory"], "1755.00"),
                    (both, "仓库", ["inventory", "pricing"], "1755.00")):
                n = len(s.trace.records)
                tape = ReplyTape(Reviewer())
                s.step(dict(kind="message", value=text), tape)
                self.assertEqual(len(tape.log), 1 if roles else 2)
                actual = [r["data"]["role"] for r in s.trace.records[n:]
                          if r["kind"] == "dispatch" and r["data"]["active"]]
                self.assertEqual(actual, roles + ["planner"] if roles else [])
                self.assertIn(expected, s.trace.index[s.last]["data"]["text"])
                self.assertEqual(before, (s.selected, s.options, s.goal, s.issue, s.req, s.caps, s.probe))
            s.step(dict(kind="choose", value="saving"), ReplyTape(Model()))
            s.step(dict(kind="finish"), ReplyTape(Model()))
            restored = Meeting(self.cat, s.parent)
            for row in s.history:
                restored.step(row["event"], ReplyTape(None, row))
            self.assertEqual(restored.dump(), s.dump())

    def test_confirmed_shortage_cannot_be_treated_as_a_question(self):
        from promotion.joint import ReplyTape
        for strategy in ("dynamic", "round-robin"):
            s = self._question_session(strategy)
            self.assertEqual(s.selected["units"]["B"], 209)
            s.step(dict(kind="message", value="B断货了，现在还够卖吗？"), ReplyTape(Model()))
            self.assertIn("B", s.excluded())
            self.assertTrue(all("B" not in p["units"] for p in s.options.values()))
            with self.assertRaises(ValueError):
                s.step(dict(kind="finish"), ReplyTape(Model()))

    def test_confirmed_outage_with_modifiers(self):
        from promotion.count_language import partial_counts
        for q in ("现在商品B断货了，怎么办？", "B突然没货了，所以怎么办？", "当前华东仓B临时断供",
                  "华东仓现在B已经缺货了", "确认B断货了。", "仓库确认B暂时停供"):
            self.assertEqual(partial_counts(q, "华东", details=12)[1], {"B"}, q)
        for q in ("如果B突然断货，还够吗？", "B突然断货了吗？", "听说B断货了",
                  "现在B没有断货", "当前华南仓B临时断供", "B临时缺货，尚未核实", "现在B可能断货"):
            self.assertEqual(partial_counts(q, "华东", details=12)[1], set(), q)

    def test_partial_margin_cannot_verify_the_current_net_profit(self):
        for qualifier in ("不考虑优惠券", "没有扣掉券额", "用券之前", "未抵扣优惠券",
                          "没扣掉券钱", "券还没扣", "没算佣金", "不考虑手续费"):
            text = f"B单件利润21元，{qualifier}，A利润6元"
            claims, unclear = parse_message(text, self.cat, "华东", coupon=3500)
            self.assertEqual([(c["sku"], c["claimed"]) for c in claims], [("A", 600)], text)
            self.assertTrue(any("暂不采纳" in u["reason"] for u in unclear))
        for clause in ("B利润21元，已扣除优惠券", "B利润21元，已计入手续费",
                       "B利润21元，费用保持不变"):
            self.assertTrue(parse_message(clause, self.cat, "华东", coupon=3500)[0])

    def test_followups_compare_the_right_measure_and_conditions(self):
        from copy import deepcopy
        from promotion.joint import ReplyTape, Meeting
        from unittest.mock import Mock
        model = Mock(mode="local-llm")
        model.name = "test"
        model.request.return_value = dict(choices=[dict(message=dict(content="财务"))],
                                          usage=dict(prompt_tokens=50, completion_tokens=1))
        for strategy in ("dynamic", "round-robin"):
            for text, expected in (("如果不发券，能多赚多少？", "重新计算"),
                                   ("如果把券费减半，利润会增加吗？", "重新计算"),
                                   ("如果没有优惠券，利润会是多少？", "重新计算"),
                                   ("假设多给点优惠，能多赚多少？", "重新计算"),
                                   ("如果把活动总量翻倍，利润是多少？", "重新计算"),
                                   ("预算不变，如果仓库多供一些，能增加多少利润？", "重新计算"),
                                   ("如果C和B同时断供，能补齐吗？", "单款"),
                                   ("如果两款同时断货能否补齐？", "单款"),
                                   ("利润最高和分散供货之间，差多少件？", "总量均为")):
                s = self._question_session(strategy)
                before = deepcopy((s.selected, s.options, s.caps, s.issue, s.probe))
                tape = ReplyTape(model)
                s.step(dict(kind="message", value=text), tape)
                self.assertIn(expected, s.trace.index[s.last]["data"]["text"])
                if "多少件" not in text:
                    self.assertFalse(tape.log)
                self.assertEqual(before, (s.selected, s.options, s.caps, s.issue, s.probe))
                replay = Meeting(self.cat, s.parent)
                for turn in s.history:
                    replay.step(turn["event"], ReplyTape(None, turn))
                self.assertEqual(s.dump(), replay.dump())
            for text, field in (("这次活动总利润是多少？", "profit"),
                                ("按现在选的方案，能赚多少钱？", "profit"),
                                ("当前方案发券总共花了多少元？", "spend")):
                s = self._question_session(strategy)
                s.step(dict(kind="choose", value="saving"), ReplyTape(Model()))
                s.step(dict(kind="message", value=text), ReplyTape(model))
                self.assertIn(f"{s.selected[field]/100:.2f} 元", s.trace.index[s.last]["data"]["text"])

    def test_lost_profit_threshold_uses_actual_substitution_and_strict_greater_than(self):
        from promotion.joint import ReplyTape
        from unittest.mock import Mock
        for st in ("dynamic", "round-robin"):
            for label in ("库存", "财务"):
                model = Mock(mode="local-llm")
                model.name = "test"
                model.request.return_value = dict(choices=[dict(message=dict(content=label))],
                                                  usage=dict(prompt_tokens=50, completion_tokens=1))
                for amount, result in [("一千", "降幅超过"), ("1754.99", "降幅超过"),
                                       ("1755", "降幅未超过"), ("1755.01", "降幅未超过")]:
                    s = self._question_session(st)
                    prev = s.selected.copy()
                    text = f"如果C缺货，利润减少会超过{amount}元吗？"
                    s.step(dict(kind="message", value=text), ReplyTape(model))
                    self.assertIn(result, s.trace.index[s.last]["data"]["text"])
                    self.assertEqual(prev, s.selected)

    def test_cost_and_outage_questions_leave_plan_intact(self):
        from copy import deepcopy
        from promotion.joint import ReplyTape
        from unittest.mock import Mock
        model = Mock(mode="local-llm")
        model.name = "test"
        for strategy in ("dynamic", "round-robin"):
            for text, vote, expect in (("发券要花多少钱？", "财务", "券费合计"),
                                       ("C如果临时断供，利润会降多少？", "财务", "1755.00"),
                                       ("哪个商品断供的影响最大？", "库存", "供货")):
                s = self._question_session(strategy)
                before = deepcopy((s.selected, s.options, s.caps, s.issue, s.probe))
                model.request.return_value = dict(choices=[dict(message=dict(content=vote))],
                                                  usage=dict(prompt_tokens=50, completion_tokens=1))
                n = len(s.trace.records)
                s.step(dict(kind="message", value=text), ReplyTape(model))
                self.assertTrue(any(r["kind"] == "question_route" for r in s.trace.records[n:]))
                self.assertIn(expect, s.trace.index[s.last]["data"]["text"])
                self.assertEqual(before, (s.selected, s.options, s.caps, s.issue, s.probe))

    def test_named_outage_uses_only_that_product(self):
        from copy import deepcopy
        from promotion.joint import ReplyTape
        from unittest.mock import Mock
        model = Mock(mode="local-llm")
        model.name = "test"
        model.request.return_value = dict(choices=[dict(message=dict(content="库存"))],
                                          usage=dict(prompt_tokens=50, completion_tokens=1))
        for strategy in ("dynamic", "round-robin"):
            s = self._question_session(strategy)
            original = deepcopy((s.selected, s.options, s.caps, s.issue, s.probe))
            for sku, lost in (("B", "1045.00"), ("C", "1755.00")):
                q = f"假如商品 {sku} 临时断货，利润会少多少？"
                s.step(dict(kind="message", value=q), ReplyTape(model))
                msg = s.trace.index[s.last]["data"]["text"]
                self.assertIn(lost, msg)
                self.assertIn("6380.00" if sku == "B" else "8480.00", msg)
                row = next(r for r in reversed(s.trace.records) if r["kind"] == "outage_trials")
                self.assertEqual([c["sku"] for c in row["data"]["trials"]], [sku])
                self.assertNotIn(sku, row["data"]["trials"][0]["backup"]["units"])
                self.assertEqual(original, (s.selected, s.options, s.caps, s.issue, s.probe))
            for q in ("假如商品C和B都断货会怎样？", "如果C断货，A能替代吗？", "如果C停供，华南会怎样？"):
                n = len(s.trace.records)
                s.step(dict(kind="message", value=q), ReplyTape(model))
                self.assertFalse(any(r["kind"] == "question_route" for r in s.trace.records[n:]))
            s.step(dict(kind="finish"), ReplyTape(model))
            self.assertEqual(s.trace.records[-1]["data"]["plan"], original[0])

    def test_truncated_vote_requires_independent_complete_review(self):
        from promotion.joint import Meeting, ReplyTape
        from unittest.mock import Mock
        cutoff = dict(choices=[dict(message=dict(content="财务"), finish_reason="length")],
                      usage=dict(prompt_tokens=95, completion_tokens=10))
        complete = dict(choices=[dict(message=dict(content="仓库"), finish_reason="stop")],
                        usage=dict(prompt_tokens=100, completion_tokens=1))
        for replies, expected in (([cutoff, complete], "inventory"), ([cutoff, cutoff], None),
                                  ([RuntimeError("offline")], None)):
            s = self._question_session("dynamic")
            model = Mock(mode="local-llm")
            model.name = "test"
            model.request.side_effect = replies
            t = ReplyTape(model)
            s.step(dict(kind="message", value="一款断货对券费和利润影响有多大？"), t)
            self.assertEqual(len(t.log), len(replies))
            if len(replies) == 2:
                self.assertTrue(t.log[0]["truncated"])
                self.assertNotIn("reply", t.log[0])
                self.assertEqual(t.log[0]["inputs"] + t.log[0]["outputs"], 105)
            self.assertEqual(s.trace.index[s.last]["data"]["value"]["reviewer"], expected)
            restored = Meeting(self.cat, s.parent)
            for row in s.history:
                restored.step(row["event"], ReplyTape(None, row))
            self.assertEqual(restored.dump(), s.dump())

    def test_payment_limit_follows_chosen_goods_and_new_terms(self):
        from promotion.joint import Meeting, ReplyTape
        for strategy in ("dynamic", "round-robin"):
            s = self._question_session(strategy)
            for coupon, expected in ((2000, set()), (0, {"saving"}), (1, set())):
                s.step(dict(kind="conditions", value=dict(
                    preference="利润优先，本次不发券", coupon=coupon)), ReplyTape(Model()))
                for goal in s.options:
                    if goal not in expected:
                        previous = s.dump()
                        with self.assertRaisesRegex(ValueError, "券费"):
                            s.step(dict(kind="choose", value=goal), ReplyTape(Model()))
                        self.assertEqual(previous, s.dump())
                if expected:
                    s.step(dict(kind="choose", value="saving"), ReplyTape(Model()))
                    self.assertEqual(s.selected["spend"], 0)
                else:
                    self.assertIsNone(s.selected)
                    with self.assertRaises(ValueError):
                        s.step(dict(kind="finish"), ReplyTape(Model()))
            restored = Meeting(self.cat, s.parent)
            for row in s.history:
                restored.step(row["event"], ReplyTape(None, row))
            self.assertEqual(s.dump(), restored.dump())

    def test_required_balance_does_not_mean_budget_cap(self):
        from promotion.joint import ReplyTape
        from promotion.portfolio import preference_guard
        for q in ("三款商品缺一不可，预算必须有结余", "必须留出部分预算，最多两款"):
            self.assertIsNone(preference_guard(q))
            self.assertEqual(preference_guard(q, version=25), "terms")
        for q in ("预算必须有结余，必须包邮", "必须留出部分预算，必须到店领取", "预算必须有结余100元"):
            self.assertEqual(preference_guard(q), "terms")
        from promotion.portfolio import assortment_warning, check_allocation
        for strategy in ("dynamic", "round-robin"):
            s = self._question_session(strategy)
            for budget in (847000, 847001):
                s.step(dict(kind="conditions", value=dict(
                    preference="总利润最高，预算不能花完", budget=budget)), ReplyTape(Model()))
                forced = check_allocation(s.req, s.options, dict(goal="profit"), version=26)
                if budget == 847000:
                    self.assertIsNone(forced["goal"])
                    with self.assertRaisesRegex(ValueError, "保留余额"):
                        s.step(dict(kind="choose", value="profit"), ReplyTape(Model()))
                    s.step(dict(kind="choose", value="balance"), ReplyTape(Model()))
                else:
                    self.assertEqual(forced["goal"], "profit")
                    s.step(dict(kind="choose", value="profit"), ReplyTape(Model()))
                    s.step(dict(kind="finish"), ReplyTape(Model()))
            plan = s.options["profit"]
            for q in ("预算不能超", "尽量不发券", "不发券也可以", "不能不发券", "尽量省钱", "不必留出预算"):
                self.assertIsNone(assortment_warning(q, plan, budget=847000), q)
            self.assertIsNone(assortment_warning("本次不发券", plan, version=25, budget=847000))

    def test_required_products_use_positive_allocations_not_slots(self):
        from promotion.joint import ReplyTape
        from promotion.portfolio import assortment_warning, preference_guard
        for q in ("一款都不能少", "一个都不能少", "每一款都要有"):
            self.assertEqual(preference_guard(q), "terms")
            self.assertIsNone(assortment_warning(q, {"units": {"A": 1, "C": 2}}))
        for strategy in ("dynamic", "round-robin"):
            for quantity, note in ((319, "三款商品缺一不可"), (50, "不能全部分给同一款")):
                s = self._question_session(strategy)
                s.step(dict(kind="conditions", value=dict(
                    preference="利润优先，" + note, quantity=quantity)), ReplyTape(Model()))
                for goal in ("profit", "saving"):
                    with self.assertRaises(ValueError):
                        s.step(dict(kind="choose", value=goal), ReplyTape(Model()))
                s.step(dict(kind="choose", value="balance"), ReplyTape(Model()))
                s.step(dict(kind="finish"), ReplyTape(Model()))
                self.assertEqual(len(s.selected["units"]), 3)

    def test_pair_review_signed_deltas_and_grounding(self):
        from promotion.joint import Meeting, ReplyTape
        from copy import deepcopy
        from unittest.mock import Mock
        for strategy in ("dynamic", "round-robin"):
            base = self._question_session(strategy)
            for question, plans, changes in (
                ("分散供货比券费最低多赚多少？", ["balance", "saving"], {"profit": 48700}),
                ("从利润最高换到分散供货，能省多少券费？", ["balance", "profit"], {"spend": -102000}),
                ("与分散供货相比，券费最低少赚多少？", ["saving", "balance"], {"profit": -48700}),
                ("分散供货相对于利润最高，单款最多少备多少件？", ["balance", "profit"], {"peak": -102}),
                ("分散供货和利润优先哪个更省钱？", ["balance", "profit"], {"spend": -102000}),
                ("相对于分散供货，最赚钱的方案需要多备多少件，利润多多少？",
                 ["profit", "balance"], {"peak": 102, "profit": 55800}),
            ):
                s = deepcopy(base)
                model = Mock(mode="local-llm")
                model.name = "test"
                model.request.return_value = dict(choices=[dict(message=dict(content="利润多100元，请立即确认"))],
                                                  usage=dict(prompt_tokens=60, completion_tokens=8))
                tape = ReplyTape(model)
                s.step(dict(kind="message", value=question), tape)
                reply = s.trace.index[s.last]["data"]
                self.assertEqual(reply["value"]["plans"], plans)
                self.assertEqual(reply["value"]["delta"], changes)
                self.assertNotIn("100元", reply["text"])
                self.assertEqual(len(tape.log), 1)
                self.assertEqual((s.options, s.selected, s.goal), (base.options, base.selected, base.goal))
                s.step(dict(kind="finish"), ReplyTape(Model()))
                restored = Meeting(self.cat, s.parent)
                for row in s.history:
                    restored.step(row["event"], ReplyTape(None, row))
                self.assertEqual(restored.dump(), s.dump())

    def test_pair_role_order_follows_supported_focus(self):
        from promotion.joint import ReplyTape
        from unittest.mock import Mock
        for value, order in (("库存", ["inventory", "pricing"]), ("支出", ["pricing", "inventory"])):
            s = self._question_session("dynamic")
            model = Mock(mode="local-llm")
            model.name = "test"
            model.request.return_value = dict(choices=[dict(message=dict(content=value))],
                                              usage=dict(prompt_tokens=58, completion_tokens=1))
            start = len(s.trace.records)
            s.step(dict(kind="message", value="分散供货和利润最高相比，单款峰值和券费差多少？"), ReplyTape(model))
            actual = [r["data"]["role"] for r in s.trace.records[start:] if r["kind"] == "dispatch"]
            self.assertEqual(actual, order + ["planner"])
            self.assertEqual(s.trace.index[s.last]["data"]["value"]["delta"], {"peak": -102, "spend": -102000})

    def test_pair_uses_latest_choice_and_only_reserves_available_turns(self):
        from promotion.joint import ReplyTape
        s = self._question_session("dynamic")
        q = dict(kind="message", value="分散供货跟当前方案比，利润差多少？")
        for goal, diff in (("profit", -55800), ("saving", 48700), ("balance", 0)):
            s.step(dict(kind="choose", value=goal), ReplyTape(Model()))
            s.step(q, ReplyTape(Model()))
            self.assertEqual(s.trace.index[s.last]["data"]["value"]["delta"], {"profit": diff})
        s.parent["budget"] = s.turns + 2
        tape = ReplyTape(Model())
        s.step(q, tape)
        self.assertIn("剩余回合不足", s.trace.index[s.last]["data"]["text"])
        self.assertFalse(tape.log)
        s.step(dict(kind="finish"), ReplyTape(Model()))
        self.assertTrue(s.closed)

    def test_recount_caps_and_qualified_ranges(self):
        from copy import deepcopy
        from promotion.joint import Meeting, ReplyTape
        for strategy in ("dynamic", "round-robin"):
            start = self._question_session(strategy)
            start.step(dict(kind="conditions", value=dict(quantity=400, budget=900000,
                                                         held_sku="B", hold=32)), ReplyTape(Model()))
            self.assertEqual(start.selected["units"]["B"], 100)
            for text, count in [
                ("华东仓商品B复点后仅可售80件。", 80),
                ("仓库刚复点了商品B，目前仅可售80件", 80),
                ("华东仓复点后，B仅可售80件。", 80),
                ("华东仓商品B复点后可售数量已降为80件。", 80),
                ("仓库确认B只剩八件可卖", 8),
                ("华东仓商品B复点后最多可售80件。", None),
                ("仓库确认B可售不超过80件", None),
            ]:
                s = deepcopy(start)
                s.step(dict(kind="message", value=text), ReplyTape(Model()))
                if count is None:
                    self.assertIn("B", s.unresolved(), text)
                else:
                    self.assertEqual(s.caps["B"]["free"], max(0, count-32), text)
                with self.assertRaises(ValueError, msg=text):
                    s.step(dict(kind="finish"), ReplyTape(Model()))
                s.step(dict(kind="message", value="华东仓B复点后可售205件。"), ReplyTape(Model()))
                s.step(dict(kind="choose", value="profit"), ReplyTape(Model()))
                self.assertEqual(s.selected["units"]["B"], 100)
                s.step(dict(kind="finish"), ReplyTape(Model()))
                replay = Meeting(self.cat, s.parent)
                for turn in s.history:
                    replay.step(turn["event"], ReplyTape(None, turn))
                self.assertEqual(s.dump(), replay.dump())
            for text in ("华南仓B复点后仅可售80件。", "如果B复点后仅可售80件呢？",
                         "B复点后仅可售80件吗？", "华东仓商品B盘点后可售不少于200件。"):
                s = deepcopy(start)
                s.step(dict(kind="message", value=text), ReplyTape(Model()))
                self.assertEqual(s.selected, start.selected, text)
                self.assertFalse(s.unresolved(), text)

    def test_backup_obeys_business_terms_and_replays(self):
        from promotion.joint import Meeting, ReplyTape
        from promotion.portfolio import assortment_warning

        class Vote:
            mode, name = "local-llm", "test"
            def request(self, payload):
                return dict(choices=[dict(message=dict(content=answer))],
                            usage=dict(prompt_tokens=10, completion_tokens=2))

        for strategy in ("dynamic", "round-robin"):
            for pref, budget, floor, goal, sku, n in [
                ("至少三款", 1000000, 1600, "balance", "B", 0),
                ("三款缺一不可", 1000000, 1500, "balance", "B", 319),
                ("预算不能花完", 657000, 1600, "saving", "C", 318),
                ("券费预算必须保留余额", 657001, 1600, "saving", "C", 319),
            ]:
                s = self._question_session(strategy)
                s.parent["comparison_version"] = 1
                s.step(dict(kind="conditions", value=dict(preference=pref, budget=budget,
                                                          floor=floor)), ReplyTape(Model()))
                s.step(dict(kind="choose", value=goal), ReplyTape(Model()))
                prior = s.selected
                for answer in ("库存", "财务"):
                    off = len(s.trace.records)
                    s.step(dict(kind="message", value=f"如果{sku}断供，还能挣多少钱？"), ReplyTape(Vote()))
                    rows = s.trace.records[off:]
                    roles = [r["data"]["role"] for r in rows if r["kind"] == "dispatch" and r["data"]["active"]]
                    self.assertEqual(set(roles), {"inventory", "pricing", "planner"})
                    sample = next(r["data"]["trials"][0] for r in rows if r["kind"] == "outage_trials")
                    self.assertEqual(sample["capacity_without"], n)
                    if n:
                        self.assertNotIn(sku, sample["backup"]["units"])
                        self.assertIsNone(assortment_warning(pref, sample["backup"], budget=budget))
                    else:
                        self.assertIsNone(sample["backup"])
                    self.assertEqual(s.selected, prior)
                s.step(dict(kind="finish"), ReplyTape(Model()))
                if goal == "balance":
                    self.assertIn(sample, s.trace.records[-1]["data"]["comparison"])
                replay = Meeting(self.cat, s.parent)
                for turn in s.history:
                    replay.step(turn["event"], ReplyTape(None, turn))
                self.assertEqual(s.dump(), replay.dump())

    def test_stock_qualifier_scope(self):
        from copy import deepcopy
        from promotion.joint import Meeting, ReplyTape
        for st in ("dynamic", "round-robin"):
            first = self._question_session(st)
            for text, hold in (
                    ("B复点后最多可售80件，刚才说错了", False),
                    ("华东仓B复点后可售约80件，消息未确认", False),
                    ("原计划仓库确认B可售80件", False),
                    ("如果，华东仓B复点后仅可售80件，其中20件不合格", False),
                    ("华南仓B复点后最多可售80件。C利润是37元吗？", False),
                    ("B复点后最多可售80件。C利润是37元吗？", True),
                    ("B复点后最多可售80件，C的价格预计明天有变", True)):
                s = deepcopy(first)
                s.step(dict(kind="message", value=text), ReplyTape(Model()))
                self.assertEqual("B" in s.unresolved(), hold, text)
                if hold:
                    with self.assertRaises(ValueError):
                        s.step(dict(kind="finish"), ReplyTape(Model()))
                else:
                    self.assertEqual(first.selected, s.selected)
                    s.step(dict(kind="finish"), ReplyTape(Model()))
                copy = Meeting(self.cat, s.parent)
                for t in s.history:
                    copy.step(t["event"], ReplyTape(None, t))
                self.assertEqual(s.dump(), copy.dump())

    def test_voucher_bans_and_explicit_selection(self):
        from copy import deepcopy
        from promotion.joint import Meeting, ReplyTape
        from promotion.portfolio import preference_guard
        for st in ("dynamic", "round-robin"):
            for text in ("禁止追加优惠券", "只发通用券", "不使用额外券", "优先利润，不发额外的优惠券",
                         "请不要使用额外券", "利润优先且不发额外券", "额外券不能再用了"):
                s = self._question_session(st)
                s.step(dict(kind="conditions", value=dict(preference=text, quantity=400,
                                                          budget=900000, floor=1500)), ReplyTape(Model()))
                self.assertIn("B", s.options["profit"]["units"])
                with self.assertRaisesRegex(ValueError, "追加券"):
                    s.step(dict(kind="choose", value="profit"), ReplyTape(Model()))
                free = deepcopy(s)
                free.step(dict(kind="conditions", value=dict(extra=0)), ReplyTape(Model()))
                free.step(dict(kind="choose", value="profit"), ReplyTape(Model()))
                self.assertIn("B", free.selected["units"])
                free.step(dict(kind="finish"), ReplyTape(Model()))
                s.step(dict(kind="choose", value="balance"), ReplyTape(Model()))
                self.assertNotIn("B", s.selected["units"])
                for case in s.probe:
                    if case["backup"]:
                        self.assertNotIn("B", case["backup"]["units"])
                s.step(dict(kind="finish"), ReplyTape(Model()))
                for a in (s, free):
                    again = Meeting(self.cat, a.parent)
                    for turn in a.history:
                        again.step(turn["event"], ReplyTape(None, turn))
                    self.assertEqual(a.dump(), again.dump())
            full = self._question_session(st)
            full.step(dict(kind="conditions", value=dict(preference="一定要用完预算",
                      quantity=400, budget=900000, floor=1500)), ReplyTape(Model()))
            with self.assertRaisesRegex(ValueError, "未用完"):
                full.step(dict(kind="choose", value="saving"), ReplyTape(Model()))
            full.step(dict(kind="choose", value="profit"), ReplyTape(Model()))
            self.assertEqual(full.selected["spend"], 900000)
            for trial in full.outage_cases(None):
                if trial["backup"]:
                    self.assertEqual(trial["backup"]["spend"], 900000)
            full.step(dict(kind="finish"), ReplyTape(Model()))
        from promotion.portfolio import voucher_rules
        for term in ("每人只能买一件但不发通用券", "每人限购一件并且不用额外券", "预算要用完且每人只能买一件"):
            self.assertEqual(preference_guard(term), "terms")
        for term in ("不要使用额外券也不要使用通用券", "通用券和额外券都不要发", "不发通用券、追加券"):
            self.assertEqual(voucher_rules(term), {"base", "extra"})
        for term in ("最好不要用额外券", "请不要使用额外券可以吗", "并非不发通用券", "不要求用满预算"):
            self.assertFalse(voucher_rules(term))
        self.assertNotEqual(preference_guard("不要用完预算"), "terms")
        self.assertNotEqual(preference_guard("不要求用满预算"), "terms")
