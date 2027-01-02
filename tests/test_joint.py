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

    def test_same_allocation_must_not_hide_product_restrictions(self):
        data = dict(quantity=550, slots=2, extra=0, budget=1100000, preference="D 不上架")
        state = self.step(value=data)
        self.assertIsNone(state["selected"])
        for option in state["options"].values():
            self.assertEqual(option["units"], {"A": 300, "D": 250})
        saved = self.file.read_bytes()
        for kind, value in [("choose", "profit"), ("finish", None)]:
            with self.assertRaisesRegex(ValueError, "调整组合条件"):
                self.step(kind, value)
            self.assertEqual(saved, self.file.read_bytes())
        state = self.step(value=dict(preference="利润优先", held_sku="D", hold=250, quantity=300))
        self.assertNotIn("D", state["selected"]["units"])
        self.assertTrue(self.step("finish")["closed"])

    def test_request_for_a_number_does_not_authorize_a_choice(self):
        from promotion.portfolio import interpret
        for text in ("先给我总利润", "这次先给我总利润", "请给我这轮的总收益", "把总利润给我", "给我这次的开销"):
            for reply in ("利润", "省钱", "分散", None):
                self.assertIsNone(interpret(text, reply)[0])
        self.assertEqual(interpret("请给我利润最高的方案", "利润")[0], "profit")
        self.step(value=dict(quantity=373, preference="利润优先"))
        self.step("choose", "saving")
        self.assertIsNone(self.step(value={"preference": "先给我总利润"})["selected"])
        with self.assertRaises(ValueError):
            self.step("finish")
        self.step("choose", "balance")
        self.assertTrue(self.step("finish")["closed"])

    def test_manual_selection_cannot_waive_unmodelled_constraints(self):
        for text in ("利润最高，每款不超85件", "优先总利润，每款≤80件", "利润优先，预算封顶五千",
                     "券费最低，限上海仓发货", "按2：3分货", "货按三七开"):
            s = self.step(value=dict(quantity=331, preference=text))
            self.assertIsNone(s["selected"])
            self.assertTrue(s["options"])
            stored = self.file.read_bytes()
            with self.assertRaisesRegex(ValueError, "调整组合条件"):
                self.step("choose", "profit")
            with self.assertRaisesRegex(ValueError, "调整组合条件"):
                self.step("finish")
            self.assertEqual(self.file.read_bytes(), stored)
        self.step(value=dict(preference="请按利润最高的方案做"))
        self.assertTrue(self.step("finish")["closed"])

    def test_question_is_not_an_order_even_if_model_agrees(self):
        from promotion.portfolio import interpret
        for text in ("这轮活动的总收益", "我想要这次的总利润", "能选利润最高的方案",
                     "可以优先省券费", "分散供货可以吧"):
            for label in ("利润", "省钱", "分散", None):
                self.assertIsNone(interpret(text, label)[0])
        self.assertEqual(interpret("总利润放在首位", "分散")[0], "profit")
        self.assertEqual(interpret("这轮给我选总利润最高的方案")[0], "profit")
        self.assertEqual(interpret("这轮活动的总收益", "利润", version=11)[0], "profit")

    def test_equal_offers_still_require_confirmation_for_an_unclear_goal(self):
        s = self.step(value=dict(quantity=550, slots=2, extra=0, budget=1100000,
                                 preference="均摊再集中"))
        self.assertEqual(s["route"], "unique")
        with self.assertRaisesRegex(ValueError, "先明确选择"):
            self.step("finish")
        self.step("choose", "balance")
        self.assertTrue(self.step("finish")["closed"])

    def test_feasibility_checks_do_not_choose_a_goal(self):
        from promotion.portfolio import interpret
        for text, label in (("我们能省点钱", "省钱"), ("总利润最高这回能做到", "利润"),
                            ("均衡供货这场活动可以做到", "分散")):
            self.assertIsNone(interpret(text, label)[0])
        self.assertEqual(interpret("我们能省点钱", "省钱", version=14)[0], "saving")
        self.assertEqual(interpret("希望能省下更多的钱", "省钱")[0], "saving")
        self.assertEqual(interpret("尽量把总利润做高", "利润")[0], "profit")

    def test_sale_obligations_survive_manual_choices(self):
        for detail in ("必须支持开箱验货", "要加收包装费", "只限新注册用户"):
            s = self.step(value=dict(quantity=337, preference="利润优先，" + detail))
            self.assertIsNone(s["selected"])
            snapshot = self.file.read_bytes()
            for action, v in (("choose", "saving"), ("choose", "profit"), ("finish", None)):
                with self.assertRaisesRegex(ValueError, "调整组合条件"):
                    self.step(action, v)
                self.assertEqual(snapshot, self.file.read_bytes())

    def test_allocating_by_rank_is_not_splitting_the_metric(self):
        from promotion.portfolio import interpret
        for q, goal in (("请按总利润最高的方案来分", "profit"), ("按发券成本最低的方案分货", "saving")):
            self.assertIsNone(interpret(q, version=16)[0])
            for reply in ("利润", "省钱", "分散", "未知", None):
                self.assertEqual(interpret(q, reply)[0], goal)
        for q in ("把总利润平均分配", "请按总利润最高的方案来分吗", "按最低券费来分，限会员",
                  "请按利润最高的方案来分，先别选", "按总利润最高的方案分配给每个商品"):
            self.assertIsNone(interpret(q, "利润")[0])

    def test_possible_outcome_does_not_set_a_goal(self):
        from promotion.portfolio import interpret
        for text, vote, goal in (("这次就能多赚些钱", "利润", "profit"),
                                 ("本轮就能少花点钱", "省钱", "saving"),
                                 ("这回就能分散供货", "分散", "balance")):
            self.assertEqual(interpret(text, vote, version=17)[0], goal)
            self.assertIsNone(interpret(text, vote)[0])
            self.assertEqual(interpret("希望" + text, vote)[0], goal)

    def test_order_batch_is_not_per_order(self):
        from promotion.portfolio import interpret
        for q, goal in (("请按这批订单发券成本最低的方案选", "saving"),
                        ("这批订单请按总利润最高的方案来分", "profit"),
                        ("这次请让各款承担的数量尽量均匀", "balance")):
            for vote in ("利润", "省钱", "分散", None):
                self.assertEqual(interpret(q, vote)[0], goal)
        for q in ("这批订单每单利润最高", "这批订单优先降低运费", "各款利润尽量均匀",
                  "这批订单每单券费最低", "请按这批订单发券成本最低的方案选吗"):
            self.assertIsNone(interpret(q, "省钱")[0])

    def test_eligibility_is_not_cleared_by_a_ranking(self):
        for rule in ("仅向新注册的会员发放", "优惠券过期不补", "店内购买才有效"):
            self.step(value=dict(quantity=341, preference="利润最高，" + rule))
            before = self.file.read_bytes()
            for goal in ("profit", "saving", "balance"):
                with self.assertRaisesRegex(ValueError, "调整组合条件"):
                    self.step("choose", goal)
            self.assertEqual(before, self.file.read_bytes())

    def test_feasible_does_not_mean_chosen(self):
        from promotion.portfolio import interpret
        for phrase, label, goal in (("总利润能够更高", "利润", "profit"),
                                    ("券费能够更低", "省钱", "saving"),
                                    ("供货能够更均衡", "分散", "balance")):
            self.assertEqual(interpret(phrase, label, version=15)[0], goal)
            for reply in ("利润", "省钱", "分散", None):
                self.assertIsNone(interpret(phrase, reply)[0])
                self.assertEqual(interpret("希望" + phrase, reply)[0], goal)
        self.assertEqual(interpret("这单按预计总利润最高选")[0], "profit")

    def test_transaction_terms_cannot_be_accepted_by_choosing_a_ranking(self):
        for detail in ("不可与店铺券叠加", "禁止跨区调货", "限微信支付", "不允许拆单"):
            s = self.step(value=dict(quantity=341, preference="利润优先，" + detail))
            self.assertIsNone(s["selected"])
            before = self.file.read_bytes()
            for goal in ("profit", "saving", "balance"):
                with self.assertRaisesRegex(ValueError, "调整组合条件"):
                    self.step("choose", goal)
                self.assertEqual(before, self.file.read_bytes())
        s = self.step(value=dict(preference="希望总利润能够更高"))
        self.assertEqual(s["goal"], "profit")
        self.assertTrue(s["selected"])

    def test_recount_uses_destination_and_negation(self):
        self.step(value=dict(quantity=337, slots=4, extra=231, preference="利润优先"))
        for note in ("17件专供华南", "当中17件已被锁定", "17件不能供华东",
                     "17件客户已经下单", "17件仅用于展览", "17件分作内部培训材料",
                     "当中17件可售", "17件均可正常销售"):
            s = self.step("message", "华东仓 B 复点可售205件。" + note + "。")
            self.assertIn("B", s.get("stock_disputes", {}))
            self.assertTrue(all("B" not in o["units"] for o in s["options"].values()))
            s = self.step("message", "华东仓 B 复点可售188件。17件只能在华东销售。")
            self.assertEqual(s["options"]["profit"]["units"]["B"], 188)

    def test_campaign_modal_is_not_approval_even_with_agreement(self):
        from promotion.portfolio import interpret
        for text, reply in (("这回可以多赚些吧", "利润"), ("此次可以均衡供货吧", "分散"),
                            ("这回可以少花点钱吧", "省钱")):
            self.assertIsNone(interpret(text, reply)[0])
        self.assertEqual(interpret("这回可以多赚些吧", "利润", version=13)[0], "profit")
        self.assertEqual(interpret("这回请选利润最高的方案吧", "利润")[0], "profit")

    def test_comparison_of_identical_offers_needs_a_choice(self):
        s = self.step(value=dict(quantity=550, slots=2, extra=0, budget=1100000,
                                 preference="先比较各方案的供货压力"))
        self.assertIsNone(s["selected"])
        with self.assertRaises(ValueError):
            self.step("finish")
        self.step("choose", "balance")
        self.assertTrue(self.step("finish")["closed"])

    def test_campaign_conditions_cannot_be_overridden_by_ranking(self):
        for rule in ("先到先得", "限首次下单", "需支持分期付款", "只限线上"):
            s = self.step(value=dict(quantity=329, preference="利润优先，" + rule))
            self.assertIsNone(s["selected"])
            saved = self.file.read_bytes()
            for name in ("profit", "balance", "saving"):
                with self.assertRaisesRegex(ValueError, "调整组合条件"):
                    self.step("choose", name)
            with self.assertRaisesRegex(ValueError, "调整组合条件"):
                self.step("finish")
            self.assertEqual(saved, self.file.read_bytes())

    def test_scope_of_stock_restriction_without_pronoun(self):
        self.step(value=dict(quantity=329, preference="利润优先", extra=150, slots=4))
        for detail in ("17件用作赠品", "17件待返厂", "17件只发给华南"):
            state = self.step("message", "华东仓 B 复点可售205件。" + detail + "。")
            self.assertIn("B", state.get("stock_disputes", {}))
            self.assertTrue(all("B" not in o["units"] for o in state["options"].values()))
            s = self.step("message", "华东仓 B 复点可售188件。17件只发给华东。")
            self.assertEqual(s["options"]["profit"]["units"]["B"], 188)

    def test_metric_and_feasibility_are_not_a_decision(self):
        from promotion.portfolio import interpret
        for text in ("这次促销的总收益", "利润最高能选吧"):
            for reply in ("利润", "省钱", "分散", None):
                self.assertIsNone(interpret(text, reply)[0])
        self.assertEqual(interpret("希望总利润能更高", "利润")[0], "profit")
        self.assertEqual(interpret("这次促销的总收益", "利润", version=12)[0], "profit")

    def test_sales_terms_cannot_be_waived_by_choosing_an_objective(self):
        for extra in ("满两百减三十", "运费全免", "按比例分配", "只卖红色款"):
            state = self.step(value=dict(quantity=346, preference="利润优先，" + extra))
            self.assertIsNone(state["selected"])
            saved = self.file.read_bytes()
            for kind, value in [("choose", "profit"), ("finish", None)]:
                with self.assertRaisesRegex(ValueError, "调整组合条件"):
                    self.step(kind, value)
                self.assertEqual(saved, self.file.read_bytes())

    def test_physical_subtotal_and_contradictory_net_counts(self):
        self.step(value=dict(quantity=316, preference="利润优先", slots=4))
        s = self.step("message", "华东仓B库存205件，已确认，其中100件可以卖。")
        self.assertEqual(s["options"]["profit"]["units"]["B"], 100)
        s = self.step("message", "华东仓B复点后可售205件（其中98件可售）。")
        self.assertIn("B", s.get("stock_disputes", {}))
        self.assertTrue(all("B" not in o["units"] for o in s["options"].values()))

    def test_partial_transfer_and_completed_inspection(self):
        self.step(value=dict(quantity=316, preference="利润优先", extra=317, budget=900000, slots=4))
        s = self.step("message", "华东仓 B 复点后可售 167 件。其中19件需调往华南仓。")
        self.assertIn("B", s["stock_disputes"])
        for option in s["options"].values():
            self.assertNotIn("B", option["units"])
        s = self.step("message", "华东仓 B 复点后可售 147 件。其中10件已通过复检。")
        self.assertNotIn("B", s.get("stock_disputes", {}))
        self.assertEqual(s["options"]["profit"]["units"]["B"], 147)
        self.assertEqual(process(self.w, dict(session=self.key))["selected"], s["selected"])

    def test_count_status_keeps_previous_limit(self):
        text = "华东仓商品 B 复点后可售 205 件，"
        for note in ("数据还在复核中", "这个数已经过期", "还不是最终结果",
                     "这是假设的数量", "请暂时忽略这条记录", "先别按这个数发货"):
            reports = []
            claims, _ = parse_message(text + note, self.cat, "华东", quantity=199, reports=reports)
            self.assertFalse(claims or reports, note)
        for note in ("这个数已经过期", "数据还在复核中", "请暂时忽略这条记录"):
            reports = []
            parse_message(text + note + "，实际是 80 件。", self.cat, "华东", reports=reports)
            self.assertEqual([r["count"] for r in reports], [80])
        old = []
        parse_message(text + "数据还在复核中", self.cat, "华东", policy=25, reports=old)
        self.assertEqual(old[0]["count"], 205)
        for note in ("之前的记录已作废", "价格还在复核中", "已复核无误"):
            reports = []
            parse_message(text + note, self.cat, "华东", reports=reports)
            self.assertEqual(reports[0]["count"], 205)
        for sku, keep in (("A", "B"), ("B", "A")):
            reports = []
            parse_message(f"华东仓复点：B可售205件，A可售123件，{sku}数据还在复核中。",
                          self.cat, "华东", reports=reports)
            self.assertEqual([r["sku"] for r in reports], [keep])

    def test_agreement_does_not_override_an_unsupported_objective(self):
        from promotion.portfolio import interpret
        for text, vote in [("希望尽可能省券", "省钱"), ("集中供货风险", "分散")]:
            self.assertIsNone(interpret(text, vote)[0])
            self.assertEqual(interpret(text, vote, version=7)[1], "agreement")
        self.assertEqual(interpret("省点券费", "省钱")[0], "saving")
        self.assertEqual(interpret("降低集中风险", "分散")[0], "balance")

    def test_coupon_count_and_savings_are_distinct(self):
        from promotion.portfolio import interpret
        for reply in ("省钱", "利润", "分散", "未知", None):
            for text in ("发券最少的方案", "发券的商品越少越好", "少省一些钱",
                         "节省的券费越少越好", "先分散再集中", "降低主力商品供货压力"):
                self.assertIsNone(interpret(text, reply)[0], (text, reply))
            for text in ("发券费用越少越好", "降低发券的成本", "节省的券费越多越好"):
                self.assertEqual(interpret(text, reply)[0], "saving", (text, reply))
        self.assertEqual(interpret("发券要尽量少", "省钱", version=6)[0], "saving")
        s = self.step(value=dict(quantity=358, preference="我怕主力单品临时断货"))
        self.assertEqual(s["goal"], "balance")
        self.assertIn("当前未指定主力商品", str(s["records"]))
        s = self.step(value=dict(preference="降低主力商品断货风险"))
        self.assertIsNone(s["selected"])
        self.assertRaises(ValueError, self.step, "finish")
        self.assertEqual(process(self.w, dict(session=self.key)), s)

    def test_compare_and_defer_never_choose_an_objective(self):
        from promotion.portfolio import interpret

        for text in ("请比较利润最高的方案", "只想比较券费最低的方案", "先比较分散供货",
                     "利润优先对吧", "这次是均摊供货吧", "我想确认是总利润最高的方案",
                     "先考虑总利润再决定", "利润优先再确认", "各款均摊都可以"):
            for reply in (None, "利润", "分散", "省钱"):
                self.assertIsNone(interpret(text, reply)[0], (text, reply))
        for text, goal in [("利润比较高", "profit"), ("券费比较低", "saving"),
                           ("希望供货比较均衡", "balance"), ("利润优先吧", "profit"),
                           ("我确认选择利润优先", "profit")]:
            self.assertEqual(interpret(text, "未知")[0], goal)
        self.assertEqual(interpret("请比较利润最高的方案", "利润", version=5)[0], "profit")

    def test_recount_reopens_choice_when_objectives_diverge(self):
        self.step(value=dict(quantity=100, budget=200000, preference="只比较总利润"))
        for sku in ("A", "D"):
            self.step("message", f"华东仓商品 {sku} 盘点后可售 0 件。")
        original = self.step(value=dict(quantity=90, budget=180000, preference="先不决定"))
        self.assertEqual(original["route"], "unique")
        updated = self.step("message", "华东仓商品 A 复点后可售 100 件。")
        self.assertEqual(updated["options"]["profit"]["units"], {"C": 90})
        self.assertEqual(updated["options"]["balance"]["units"], {"A": 45, "C": 45})
        self.assertIsNone(updated["selected"])
        self.assertIsNone(updated["goal"])
        self.assertEqual(updated["route"], "stock_review")
        self.assertRaises(ValueError, self.step, "finish")
        self.assertEqual(process(self.w, dict(session=self.key)), updated)
        self.step("choose", "balance")
        self.assertEqual(self.step("finish")["selected"]["units"], {"A": 45, "C": 45})

    def test_no_auto_selection_for_unsupported_or_mixed_goals(self):
        from promotion.portfolio import interpret

        for text in ("希望少挣一点", "希望赚得尽可能少", "希望净剩越少越好",
                     "供货压力越大越好", "少分散一点", "均摊越少越好",
                     "花销尽量大", "不希望总利润更高", "压货越多越好",
                     "多挣点钱，节省券费", "希望匀着卖，利润放在第一位",
                     "少掏点钱，把货摊开卖", "分货尽量多"):
            for reply in (None, "省钱", "分散", "利润", "未知"):
                with self.subTest(text=text, reply=reply):
                    self.assertIsNone(interpret(text, reply)[0])
        for text, target in (("分散供货", "balance"), ("提高净收益", "profit"),
                             ("净利润越高越好", "profit"), ("希望花费少一些", "saving"),
                             ("希望控制单款供货压力", "balance"), ("节省发券费用", "saving")):
            for reply in ("利润", "分散", "省钱"):
                self.assertEqual(interpret(text, reply)[0], target)

    def test_coupon_savings_are_not_merchandise_cost_savings(self):
        from promotion.portfolio import Request, price_review, stock_review

        state = self.step(value=dict(quantity=384, held_sku="B", hold=35,
                                     preference="尽量降低商品成本"))
        self.assertIsNone(state["selected"])
        self.assertRaises(ValueError, self.step, "finish")
        req = Request.parse(state["terms"], self.cat)
        saving = state["options"]["saving"]["units"]
        alternative = {"A": 134, "D": 250}
        costs = []
        for units in (saving, alternative):
            self.assertFalse(stock_review(self.cat, req, units))
            errors, spend, _ = price_review(self.cat, req, units)
            self.assertFalse(errors)
            self.assertEqual(spend, 768000)
            costs.append(sum(self.cat.products[k]["cost"] * n for k, n in units.items()))
        self.assertEqual(costs, [1964000, 1720000])

    def test_matching_votes_do_not_authorize_a_different_measure(self):
        from promotion.portfolio import interpret
        for vote in ("省钱", "利润", "分散", None, "未知"):
            for text in ("希望降低供货成本", "商品开支最低", "优先增收", "提高订单收益",
                         "节省配货费用", "减少活动总成本", "提高商品收入", "商品成本低，券费也低"):
                self.assertIsNone(interpret(text, vote)[0], (text, vote))
            for text, goal in (("降低发券成本", "saving"), ("控制发券投入", "saving"),
                               ("提高总利润", "profit"), ("降低供货压力", "balance")):
                self.assertEqual(interpret(text, vote)[0], goal, (text, vote))

    def test_units_spending_and_per_product_earnings_are_distinct(self):
        from promotion.portfolio import interpret

        for vote in (None, "利润", "省钱", "分散", "未知"):
            for text in ("优先平均分配优惠券", "希望各款商品的收益差不多", "每款毛利尽量高",
                         "把成本分给每款商品", "尽量减少优惠券", "尽可能少用优惠券",
                         "总利润优先，尽量多卖货", "把钱分摊给各款商品", "均摊补贴"):
                with self.subTest(text=text, vote=vote):
                    self.assertIsNone(interpret(text, vote)[0])
            for text, goal in (("单款峰值最低", "balance"), ("平均配货", "balance"),
                               ("希望减少发券费用", "saving"), ("总利润最高的分配方案", "profit")):
                self.assertEqual(interpret(text, vote)[0], goal, (text, vote))

    def test_measure_change_requires_new_selection(self):
        self.step(value=dict(quantity=373, preference="券费最低"))
        self.step("choose", "profit")
        for text in ("把优惠券平均分给各款商品", "尽量让各款商品的利润差不多"):
            state = self.step(value=dict(preference=text))
            self.assertFalse(state["selected"])
            self.assertEqual(len(state["options"]), 3)
            self.assertRaises(ValueError, self.step, "finish")
            self.assertEqual(process(self.w, dict(session=self.key)), state)
        state = self.step(value=dict(preference="单款峰值最低"))
        self.assertEqual(self.step("finish")["selected"], state["options"]["balance"])

    def test_indirect_reversal_and_positive_risk_controls(self):
        from promotion.portfolio import interpret

        for reply in (None, "利润", "省钱", "分散", "未知"):
            for text in ("避免把利润放在第一位", "避免让净收益更高", "避免过度均摊",
                         "利润先减一点", "避免降低供货压力", "请避免把成本放在第一位",
                         "尽量避免把货分散", "最怕利润优先", "让断货风险先提高一点"):
                with self.subTest(text=text, reply=reply):
                    self.assertIsNone(interpret(text, reply)[0])
            for text, goal in (("避免单品缺货", "balance"), ("希望降低供货压力", "balance"),
                               ("多节省一点券费", "saving"), ("把总利润放在第一位", "profit")):
                self.assertEqual(interpret(text, reply)[0], goal, (text, reply))

    def test_reversed_priority_invalidates_manual_choice_even_after_recount(self):
        self.step(value=dict(quantity=382, preference="优先提高利润"))
        self.step("choose", "profit")
        self.step(value=dict(preference="避免把利润放在第一位"))
        state = self.step("message", "华东仓商品 B 复点后可售 146 件。")
        self.assertIsNone(state["selected"])
        self.assertEqual(process(self.w, dict(session=self.key)), state)
        self.assertRaises(ValueError, self.step, "finish")
        self.step("choose", "saving")
        self.assertEqual(self.step("finish")["goal"], "saving")

    def test_review_vote_cannot_reverse_or_invent_a_goal(self):
        class Votes:
            mode = "local-llm"
            name = "test"

            def __init__(self):
                self.calls = []

            def request(self, payload):
                self.calls.append(payload)
                return {"choices": [{"message": {"content": "利润"}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 9, "completion_tokens": 1}}

        model = Votes()
        self.w.model = model
        for text, count in (("希望净剩越少越好", 1), ("希望压货少一点", 2),
                            ("希望这批货匀着卖", 2), ("希望少挣一点", 1)):
            before = len(model.calls)
            s = self.step(value=dict(quantity=396, preference=text))
            self.assertIsNone(s["goal"], text)
            self.assertIsNone(s["selected"])
            with self.assertRaises(ValueError):
                self.step("finish")
            self.assertEqual(process(self.w, dict(session=self.key)), s)
            self.assertEqual(len(model.calls)-before, count)
        s = self.step(value=dict(preference="想尽可能多挣点"))
        self.assertEqual((s["goal"], s["route"]), ("profit", "suggestion"))
        with self.assertRaises(ValueError):
            self.step("finish")
        s = self.step("choose", "balance")
        self.assertEqual(s["selected"], s["options"]["balance"])
        self.assertTrue(self.step("finish")["closed"])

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

    def test_conditional_counts_do_not_replace_today_s_stock(self):
        for tail in ("要等明天才生效", "如果明天能到货的话", "还没扣除预留量", "含在途库存",
                     "明日生效", "以明天实盘为准", "未签字", "先不要录入系统"):
            with self.subTest(tail=tail):
                reports = []
                parse_message("华东仓复点：A可售184件，B可售205件，B" + tail, self.cat, "华东", reports=reports)
                self.assertEqual([(r["sku"], r["count"]) for r in reports], [("A", 184)])
        for tail in ("优惠券明天生效", "预计明天发货", "已扣除预留量", "不含在途库存", "之前的记录已作废"):
            reports = []
            parse_message("华东仓B复点可售205件，" + tail, self.cat, "华东", reports=reports)
            self.assertEqual([(r["sku"], r["count"]) for r in reports], [("B", 205)], tail)

    def test_same_allocation_does_not_override_an_item_limit(self):
        from promotion.portfolio import evaluate
        data = dict(quantity=550, slots=2, extra=0, budget=1100000, preference="只选一款")
        decision = evaluate(self.cat, Model(), data)
        self.assertIsNone(decision["decision"]["goal"])
        self.assertEqual(decision["status"], "review")
        result = self.step("conditions", data)
        self.assertFalse(result["selected"])
        self.assertEqual(result["options"]["profit"]["units"], {"A": 300, "D": 250})
        with self.assertRaises(ValueError):
            self.step("finish")
        fixed = self.step("conditions", {"slots": 1, "quantity": 300})
        self.assertEqual(fixed["selected"]["units"], {"A": 300})
        self.assertTrue(self.step("finish")["closed"])

    def test_assortment_is_not_a_ranking_vote(self):
        from promotion.portfolio import interpret
        for message in ("我只选单品，分散供货", "少选几款，券费最低", "选择更多商品，分散供货",
                        "只用单款，均衡供货", "只靠单品，降低断货风险"):
            for reply in ("分散", "省钱", "利润", None):
                self.assertEqual(interpret(message, reply), (None, "ambiguous"))
        self.assertEqual(interpret("避免过于集中在一款商品上", "分散"), ("balance", "agreement"))

    def test_total_includes_unavailable_units(self):
        from promotion.audit import audit
        for note in ("其中有80件还没到仓", "含30件待检品", "其中20件已经卖出"):
            v = self.w.create_chat(dict(strategy="dynamic", max_turns=50))
            for txt in ("华东仓商品 B 复点后可售 205 件，" + note, "华南仓 B 复点可售 209 件。"):
                if txt.startswith("华东"):
                    v = self.w.apply(v["id"], dict(action="conditions", quantity=201, coupon=39, min_margin=17, region="华东"))
                v = self.w.apply(v["id"], dict(action="message", text=txt))
                self.assertEqual(v["output"]["status"], "blocked")
                self.assertTrue(v["output"]["stock_conflict"]["pending"])
            v = self.w.apply(v["id"], dict(action="message", text="华东仓B复点可售205件，不包括尚未入库的货物。"))
            self.assertEqual(v["output"]["status"], "ready")
            audit(self.w.apply(v["id"], dict(action="finish"))["records"], self.cat)

    def test_recount_scope_and_net_quantity(self):
        from promotion.claims import parse_message
        from promotion.count_language import partial_counts
        for head in ("B复点库存205件", "商品B复点后有205件", "B复点：可售205件"):
            for note in ("，含在途库存", "（包含30件待检品）", "。其中有50件没到仓"):
                text = "华东仓" + head + note
                reports = []
                parse_message(text, self.cat, "华东", reports=reports, quantity=201)
                self.assertFalse(reports)
                self.assertEqual(partial_counts(text, "华东")[1], {"B"})
                self.assertEqual(partial_counts(text, "华南")[1], set())
            for note in ("，另有30件在途", "，不包含30件在途库存"):
                reports = []
                parse_message("华东仓" + head + note, self.cat, "华东", reports=reports, quantity=201)
                self.assertEqual([(r["sku"], r["count"]) for r in reports], [("B", 205)])

    def test_recount_scope_is_checked_before_releasing_stock(self):
        from promotion.audit import audit
        v = self.w.create_chat(dict(strategy="dynamic", max_turns=80))
        v = self.w.apply(v["id"], dict(action="conditions", quantity=202, coupon=39, min_margin=17, region="华东"))
        for note, expected in [
            ("150件", 150), ("206件，这是理论值", 150), ("206件，统计时重复算了50件", 150),
            ("206件，其中30件不参与本次活动", None), ("206件（已确认无误）", 206),
            ("206件，其中20件只供华南", None), ("206件，其中20件只供华东", 206),
            ("206件，其中70件客户已付款", None), ("206件，另有30件留给门店", 206),
        ]:
            v = self.w.apply(v["id"], dict(action="message", text="华东仓商品 B 复点后可售" + note + "。"))
            self.assertEqual(v["output"]["status"], "ready" if expected == 206 else "blocked", note)
            if expected is None:
                self.assertTrue(v["output"]["stock_conflict"]["pending"])
            else:
                self.assertEqual(v["stock_limits"]["B"]["count"], expected)
        audit(self.w.apply(v["id"], dict(action="finish"))["records"], self.cat)

    def test_later_stock_conditions_remain_binding(self):
        from promotion.audit import audit
        for st in ("dynamic", "round-robin"):
            v = self.w.create_chat(dict(strategy=st, max_turns=110))
            v = self.w.apply(v["id"], dict(action="conditions", quantity=203, coupon=39, min_margin=17, region="华东"))
            for text, expected in [
                ("华东仓 B 复点可售 172 件。", 172),
                ("华东仓 B 复点可售 207 件，累计有20件重复计入。", 172),
                ("华东仓 B 复点可售 207 件，不含在途库存，已确认无误。", 207),
                ("华东仓 B 复点可售 207 件，已确认无误，但其中20件只供华南。", None),
                ("华东仓 B 复点可售 207 件，不含在途库存，其中10件只供华东。", 207),
                ("华东仓 B 复点可售 207 件（已扣预留，其中15件尚未入库）。", None),
                ("华东仓 B 复点可售 207 件，已扣预留但仍需减去10件安全库存。", None),
                ("华东仓 B 复点可售 207 件，已扣预留。其中18件已被客户预订。", None),
                ("华东仓 B 复点可售 207 件，已确认无误。\n但还要扣掉20件预留。", None),
                ("华东仓 B 复点可售 207 件，已扣预留。其中15件待检吗？", 207),
                ("华东仓 B 复点可售 207 件，已扣预留，另外还要扣掉10件。", None),
                ("华东仓 B 复点后库存 207 件。\n其中20件已通过验收。", 207),
                ("华东仓 B 复点可售 207 件！已核实！其中15件待检。", None),
                ("华东仓商品B盘点库存207件\n不含在途库存\n其中20件只供华东。", 207),
                ("华东仓复点：A可售280件，B可售207件，已扣预留，其中10件还没到仓，C可售80件。", None),
            ]:
                v = self.w.apply(v["id"], dict(action="message", text=text))
                self.assertEqual(v["output"]["status"], "ready" if expected == 207 else "blocked", text)
                if expected is None:
                    self.assertTrue(v["output"]["stock_conflict"]["pending"], text)
                else:
                    self.assertEqual(v["stock_limits"]["B"]["count"], expected)
            self.assertEqual({k: r["count"] for k, r in v["stock_limits"].items()}, {"A": 280, "C": 80})
            audit(self.w.apply(v["id"], dict(action="finish"))["records"], self.cat)

    def test_catalog_coverage_is_not_peak_minimization(self):
        from promotion.portfolio import interpret, evaluate
        for text in ("分散供货，分给每款商品", "每款都选，均衡供货", "希望分散供货，都给单品"):
            self.assertIsNone(interpret(text, "分散")[0])
            r = evaluate(self.cat, Model(), dict(quantity=550, slots=2, budget=1100000, extra=0, preference=text))
            self.assertEqual(r["status"], "review")
        self.assertEqual(interpret("供货压力尽量小", "分散")[0], "balance")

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

    def test_withdrawn_preference_needs_a_new_choice_even_when_model_votes(self):
        from types import SimpleNamespace
        from promotion.portfolio import interpret

        for text in ("利润优先，这句撤回", "省钱优先吗", "分散的提议作废", "先不按利润排",
                     "不看利润", "刚才是口误，利润不重要", "上次说省钱，这次还没定",
                     "想分散，先别按这个做", "选利润最高行不行", "能不能按券费最低来"):
            for vote in (None, "利润", "省钱", "分散"):
                self.assertIsNone(interpret(text, vote)[0], (text, vote))
        self.w.model = SimpleNamespace(name="test", mode="local-llm", request=lambda _:
            dict(choices=[dict(message=dict(content="利润"))],
                 usage=dict(prompt_tokens=30, completion_tokens=2)))
        self.step(value=dict(quantity=400))
        self.step("choose", "profit")
        x = self.step(value=dict(preference="利润优先，这句撤回"))
        self.assertIsNone(x["selected"])
        self.assertEqual(len(x["options"]), 3)
        self.assertEqual(process(self.w, {"session": self.key}), x)
        self.assertRaises(ValueError, self.step, "finish")
        self.step("choose", "saving")
        self.assertEqual(self.step("finish")["selected"], x["options"]["saving"])

    def test_spoken_questions_and_previews_are_not_goal_choices(self):
        from promotion.portfolio import interpret

        for text in ("利润优先是什么意思", "省钱优先是啥意思", "分散供货有哪些风险",
                     "利润最高能赚多少", "利润最高会选哪几款", "分散供货要花多少钱",
                     "能省多少券费", "利润优先，等我确认", "只是一个例子，利润优先",
                     "先给我看看利润最高的方案", "省钱优先还在讨论", "利润最高暂时搁置",
                     "上一轮选的省钱优先", "暂定分散供货", "利润最高值不值得", "我想了解省钱方案",
                     "要是选利润最高", "客户说省钱优先", "分散供货仅供参考", "待店长确认利润最高"):
            for answer in ("利润", "省钱", "分散", None):
                self.assertEqual(interpret(text, answer), (None, "ambiguous"), (text, answer))
        for text, goal in (("就按利润最高的方案来", "profit"), ("请尽量节省券费", "saving"),
                           ("这次选分散供货", "balance"), ("不要集中到一款", "balance"),
                           ("能省下多少券费就省多少", "saving"), ("总收益放在第一位", "profit")):
            self.assertEqual(interpret(text)[0], goal)
        self.step(value=dict(quantity=400))
        for text in ("利润最高能赚多少", "省钱优先，等我确认", "分散供货有哪些风险"):
            x = self.step(value=dict(preference=text))
            self.assertIsNone(x["selected"])
            self.assertEqual(len(x["options"]), 3)
            self.assertRaises(ValueError, self.step, "finish")
            self.assertEqual(process(self.w, {"session": self.key}), x)
        self.step("choose", "balance")
        self.assertTrue(self.step("finish")["closed"])

    def test_interrupted_model_reply_cannot_confirm_a_goal_or_stock(self):
        class Interrupted:
            name = "fixture"
            mode = "local-llm"

            def request(self, payload):
                text = "利润" if payload["max_tokens"] == 6 else "81"
                return dict(choices=[dict(message=dict(content=text), finish_reason="length")],
                            usage=dict(prompt_tokens=60, completion_tokens=2))

        self.w.model = Interrupted()
        a = self.step(value=dict(quantity=400, preference="利润优先"))
        self.assertEqual(a["route"], "unavailable")
        self.assertIsNone(a["selected"])
        self.assertRaises(ValueError, self.step, "finish")
        b = self.step("message", "华东仓商品 B 复点后可售 81 件。")
        x = next(r["data"] for r in b["records"] if r["kind"] == "extraction")
        self.assertFalse(x["model"]["agrees"])
        self.assertEqual(x["claims"][0]["claimed"], 81)
        self.assertEqual(process(self.w, {"session": self.key}), b)
        c = self.step("choose", "profit")
        self.assertEqual(c["selected"]["units"]["B"], 81)
        self.assertTrue(self.step("finish")["closed"])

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
