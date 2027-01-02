"""Exercise the public submission paths, including a wrong model vote."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from promotion.web import Workspace
from promotion.model import Model
from promotion.data import Catalog
from promotion.joint import process


class ConfirmationBoundary(unittest.TestCase):
    def start(self, strategy):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.ws = Workspace(Catalog(), Model(), Path(root.name))
        view = self.ws.create_chat(dict(strategy=strategy, max_turns=60))
        self.key = view["id"]
        self.payload = dict(session=self.key, anchor=view["records"][-1]["id"],
                            strategy=strategy, budget=60)
        self.rev = 0

    def act(self, kind, value=None):
        event = dict(kind=kind)
        if value is not None:
            event["value"] = value
        result = process(self.ws, dict(self.payload, revision=self.rev, event=event))
        self.rev = result["revision"]
        return result

    def initial(self, preference=""):
        return self.act("conditions", dict(quantity=400, held_sku="B", hold=32,
                                           preference=preference))

    def test_previous_count_never_authorizes_old_plan(self):
        for strategy in ("dynamic", "round-robin"):
            for note in ("华东仓B复点205件，可售量已更新为85件",
                         "B上一轮盘点有205件，这次盘点只有85件",
                         "华东仓B可售85件。请勿沿用旧记录中的205件。",
                         "华东仓B只剩85件能卖，205件是没扣锁定数的总库存"):
                with self.subTest(strategy=strategy, note=note):
                    self.start(strategy)
                    self.initial()
                    j = self.act("message", note)
                    with self.assertRaises(ValueError):
                        self.act("finish")
                    self.assertEqual(j["stock_limits"]["B"]["free"], 53)
                    self.act("choose", "profit")
                    self.assertEqual(self.act("finish")["selected"]["units"]["B"], 53)
                    self.ws.apply(self.key, dict(action="coupon", coupon="35"))
                    v = self.ws.apply(self.key, dict(action="message", text=note))
                    self.assertEqual(v["output"]["status"], "blocked")

    def test_nonnegotiable_goal_outranks_manual_choice(self):
        for strategy in ("dynamic", "round-robin"):
            for note in ("优先利润，最终改成只看券费最低", "最终只看券费最低，其他方案不予考虑",
                         "要求是券费最低，其他方案不要", "只选券费最低，上一条利润优先作废"):
                with self.subTest(strategy=strategy, note=note):
                    self.start(strategy)
                    self.initial(note)
                    for goal in ("profit", "balance"):
                        with self.assertRaises(ValueError):
                            self.act("choose", goal)
                    self.act("choose", "saving")
                    self.assertEqual(self.act("finish")["selected"]["spend"], 800000)

    def test_recheck_restores_sale_but_old_and_nonlocal_counts_do_not(self):
        for strategy in ("dynamic", "round-robin"):
            self.start(strategy)
            self.ws.apply(self.key, dict(action="coupon", coupon="35"))
            for note, status in (
                    ("华东仓B复点205件，可售量已更新为85件", "blocked"),
                    ("华南仓B复点确认可售150件", "blocked"),
                    ("如果华东仓B复点可售205件，可以继续卖吗？", "blocked"),
                    ("华东仓B复点确认可售205件", "ready")):
                v = self.ws.apply(self.key, dict(action="message", text=note))
                self.assertEqual(v["output"]["status"], status, note)
            self.assertEqual(v["output"]["sku"], "B")
            final = self.ws.apply(self.key, dict(action="finish", last=v["records"][-1]["id"]))
            self.assertEqual(final["output"]["quantity"], 200)

    def test_changes_are_scoped_and_operator_is_preserved(self):
        for strategy in ("dynamic", "round-robin"):
            self.start(strategy)
            self.initial("利润优先改成只看券费最低")
            with self.assertRaises(ValueError):
                self.act("choose", "profit")
            self.act("conditions", dict(preference="不要求只看券费最低"))
            self.act("choose", "profit")
            self.act("conditions", dict(preference="只看总利润最高，B不得超过99件"))
            result = self.act("choose", "profit")
            self.assertLessEqual(result["selected"]["units"]["B"], 99)
            self.act("finish")

    def test_replay_keeps_the_former_decision_but_a_stale_offer_cannot_be_submitted(self):
        from promotion.joint import Meeting, ReplyTape
        from promotion.joint_check import ROOT, report_parent
        from promotion.data import read_json

        view = read_json(ROOT / "current" / "dynamic-parent.json")
        parent = report_parent(view, "dynamic", 60)
        meeting = Meeting(Catalog(), parent)
        meeting.step(dict(kind="conditions", value=dict(quantity=400, hold=32, held_sku="B")),
                     ReplyTape(Model()))
        old = deepcopy(meeting.selected)
        meeting.step(dict(kind="message", value="华东仓B复点205件，可售量已更新为85件"),
                     ReplyTape(Model()))
        # Simulate an already-open view with an old candidate and missing caps.
        meeting.observations.clear()
        meeting.caps.clear()
        meeting.goal = "profit"
        meeting.selected = meeting.options["profit"] = old
        with self.assertRaisesRegex(ValueError, "最新可售数"):
            meeting.step(dict(kind="finish"), ReplyTape(Model()))

    def test_time_and_units(self):
        from promotion.claims import parse_message
        catalog = Catalog()
        prior = ("华东仓B复点205件", "华东仓B之前可售205件", "B上次盘点205件",
                 "华东仓B账面数量205件", "华东仓B上一轮清点205件")
        current = ("现在可售85件", "最新可售八十五件", "这次盘点只剩85件",
                   "实际可售量为85件", "可售量已更新为85件", "复点后实际能卖85件",
                   "本次复点确认可售85件", "最新复点结果为85件", "现在只有85件可以卖",
                   "现在确认可售85件", "可售量已修正为85件", "本轮实际可供85件")
        for first in prior:
            for second in current:
                text = first + "，" + second
                rows = []
                parse_message(text, catalog, "华东", reports=rows)
                self.assertEqual([(r["sku"], r["count"]) for r in rows], [("B", 85)], text)
        for closing in ("之后", "以后", "过后", "完毕后", "已经结束，", "完成后", "后剩余"):
            rows = []
            text = "华东仓B复点" + closing + "可售118件"
            parse_message(text, catalog, "华东", reports=rows)
            self.assertEqual([(r["sku"], r["count"]) for r in rows], [("B", 118)], text)
        for note in ("如果华东仓B复点205件，可售量是85件吗？", "华南仓B复点后实际可售85件",
                     "举例，华东仓B之前可售205件，本次确认可售85件"):
            rows = []
            parse_message(note, catalog, "华东", reports=rows)
            self.assertFalse(rows, note)

    def test_goal_sets(self):
        from promotion.portfolio import GOALS, PREFERENCE_VERSION, excluded_rankings, preference_guard
        for old in ("", "先看其他方案，最后", "最初考虑总利润最高，现改成", "优先利润，最终改成"):
            for op in ("只选", "只看", "只能考虑", "只允许选择", "仅接受", "必须选择",
                       "只考虑", "只认准", "仅限", "只按照", "只能按", "仅允许采用"):
                for goal, title in GOALS.items():
                    text = old + op + title
                    self.assertEqual(excluded_rankings(text, PREFERENCE_VERSION), set(GOALS) - {goal}, text)
                    self.assertNotEqual(preference_guard(text), "terms", text)
        for text in ("不只看总利润最高", "不要求只看券费最低", "如果只看券费最低会怎样？",
                     "只看券费最低，撤回这个要求", "想比较利润最高和券费最低", "之前只看利润最高，现在都可以"):
            self.assertFalse(excluded_rankings(text, PREFERENCE_VERSION), text)

    def test_reordering_inventory_and_goal_changes_keeps_both_limits(self):
        from itertools import product
        from promotion.confirmation_check import ROOT, report_parent
        from promotion.claims import CLAIM_POLICY
        from promotion.data import read_json
        from promotion.joint import Meeting, ReplyTape

        goals = {"saving": "优先利润，最终改成只看券费最低",
                 "profit": "先看分散供货，最后只接受总利润最高",
                 "balance": "优先利润，最终改成只看单款峰值最低"}
        quantities = (85, 97, 118, 131, 132, 133, 205)
        catalog = Catalog()
        for strategy in ("dynamic", "round-robin"):
            source = read_json(ROOT / "joint/current" / (strategy + "-parent.json"))
            for n, goal, first in product(quantities, goals, (True, False)):
                with self.subTest(strategy=strategy, n=n, goal=goal, preference_first=first):
                    parent = report_parent(source, strategy, 60)
                    parent["review_policy"] = CLAIM_POLICY
                    meeting = Meeting(catalog, parent)

                    def step(kind, value=None):
                        event = {"kind": kind}
                        if value is not None:
                            event["value"] = value
                        meeting.step(event, ReplyTape(Model()))

                    step("conditions", dict(quantity=400, held_sku="B", hold=32,
                                            preference=goals[goal] if first else ""))
                    step("message", f"华东仓B上次盘点有214件，这次盘点只有{n}件")
                    if not first:
                        step("conditions", dict(preference=goals[goal]))
                    for alternative in goals.keys() - {goal}:
                        prior = deepcopy(meeting.dump())
                        with self.assertRaises(ValueError):
                            step("choose", alternative)
                        self.assertEqual(prior, meeting.dump())
                    step("choose", goal)
                    step("finish")
                    final = meeting.dump()["records"][-1]["data"]
                    self.assertTrue(final["approved"])
                    self.assertEqual(final["plan"]["quantity"], 400)
                    expected = min(100, n - 32) if goal == "profit" else 0
                    self.assertEqual(final["plan"]["units"].get("B", 0), expected)
