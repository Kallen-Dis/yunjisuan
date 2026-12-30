import unittest
from copy import deepcopy
from unittest.mock import patch

from promotion.claims import CLAIM_POLICY
from promotion.data import Catalog
from promotion.joint import Meeting, ReplyTape
from promotion.linked_check import parent
from promotion.model import Model


class FinanceVote:
    mode = "local-llm"
    name = "finance-test"

    def request(self, payload):
        return dict(choices=[dict(message=dict(content="财务"))],
                    usage=dict(prompt_tokens=100, completion_tokens=2))


class ConfirmedQuestions(unittest.TestCase):
    def step(self, s, kind, value=None, model=None):
        event = dict(kind=kind)
        if value is not None:
            event["value"] = value
        s.step(event, ReplyTape(model or Model()))
        return s.trace.records[-1]["data"]

    def meeting(self, strategy, policy=CLAIM_POLICY):
        settings = dict(parent(strategy), review_policy=policy, dispute_version=3,
                        confirmed_only=5, capacity_version=1, allocation_check=1,
                        coordination_version=1, comparison_version=1)
        s = Meeting(Catalog(), settings)
        self.step(s, "conditions", dict(quantity=400, slots=3, extra=1000, coupon=2000,
                                        budget=900000, held_sku="B", hold=32, floor=1500))
        self.assertEqual(s.selected["units"]["B"], 100)
        return s

    def disputed(self, strategy, policy=CLAIM_POLICY):
        s = self.meeting(strategy, policy)
        self.step(s, "message", "B库存待核实")
        self.assertIsNone(s.selected)
        self.assertEqual(set(s.unresolved()), {"B"})
        return s

    def replay(self, s):
        restored = Meeting(s.cat, s.parent)
        for record in s.history:
            restored.step(record["event"], ReplyTape(None, record))
        self.assertEqual(restored.dump(), s.dump())

    def test_named_financial_totals_are_read_only(self):
        cases = [
            ("按刚才的方案预计利润是多少？", "当前方案", "9290.00"),
            ("这个组合准备多少券费？", "当前方案", "8000.00"),
            ("分散供货的利润是多少？", "分散供货方案", "9290.00"),
            ("券费最低的方案能挣多少？", "券费最低方案", "10160.00"),
            ("利润最高的方案要用多少券费？", "利润优先方案", "9000.00"),
            ("利润优先方案的利润和券费分别是多少？", "利润优先方案", "10660.00", "9000.00"),
        ]
        for strategy in ("dynamic", "round-robin"):
            s = self.meeting(strategy)
            self.step(s, "choose", "balance")
            original = deepcopy(s.selected)
            for question, *expected in cases:
                with self.subTest(strategy=strategy, question=question):
                    reply = self.step(s, "message", question, FinanceVote())
                    for word in expected:
                        self.assertIn(word, reply["text"])
                    self.assertEqual(len(s.history[-1]["calls"]), 1)
                    self.assertEqual(s.selected, original)
            self.step(s, "finish")
            self.replay(s)

    def test_switch_questions_keep_the_selected_plan_and_use_its_baseline(self):
        for strategy in ("dynamic", "round-robin"):
            base = self.meeting(strategy)
            self.step(base, "choose", "balance")
            for text, expected in (
                    ("当前方案预计利润加起来是多少？", ("当前方案", "9290.00")),
                    ("如果用券费最低的方案，利润和总券费分别是多少？", ("10160.00", "8000.00")),
                    ("改用利润优先，券费和利润分别是多少？", ("10660.00", "9000.00")),
                    ("假设按利润优先，利润差多少？", ("利润优先与分散供货相比", "多 1370.00")),
                    ("改选利润优先，券费会少多少？", ("券费多 1000.00",)),
                    ("改选分散供货后，利润少了多少？", ("没有差额",)),
                    ("从利润优先换到券费最低，利润是多少？", ("10160.00", "10660.00", "少 500.00")),
                    ("如果改选分散供货，按七折卖能赚多少？", ("已确认的活动条件",))):
                with self.subTest(strategy=strategy, question=text):
                    s = deepcopy(base)
                    answer = self.step(s, "message", text, FinanceVote())["text"]
                    for part in expected:
                        self.assertIn(part, answer)
                    self.assertEqual(s.selected, base.selected)
                    self.assertTrue(self.step(s, "finish")["approved"])
                    self.replay(s)

    def test_itemized_question_requests_one_known_measure(self):
        for strategy in ("dynamic", "round-robin"):
            s = self.meeting(strategy)
            original = deepcopy(s.selected)
            for question, expected in (
                ("按分散供货和券费最低分别能赚多少？", ("9290.00", "10160.00", "870.00")),
                ("利润优先和分散供货的券费各是多少？", ("9000.00", "8000.00", "1000.00")),
            ):
                reply = self.step(s, "message", question, FinanceVote())
                for amount in expected:
                    self.assertIn(amount, reply["text"])
                self.assertFalse(s.history[-1]["calls"])
                self.assertEqual(s.selected, original)
            self.step(s, "message", "分散供货比券费最低少赚多少？", FinanceVote())
            self.assertEqual(len(s.history[-1]["calls"]), 1)
            self.replay(s)

    def test_outage_terms_do_not_depend_on_punctuation(self):
        for strategy in ("dynamic", "round-robin"):
            s = self.meeting(strategy)
            original = deepcopy(s.selected)
            for question in ("券费和预算不能相等，哪款更赚钱？", "预算不能全部用完，哪款更赚钱？"):
                answer = self.step(s, "message", question, FinanceVote())
                self.assertIn("调整组合条件", answer["text"])
                self.assertFalse(s.history[-1]["calls"])
                self.assertEqual(s.selected, original)
                self.replay(s)
            for terms in ("不许花完预算", "券费要有结余", "只能发通用券", "必须用完预算"):
                for separator in ("", "，"):
                    text = f"如果C断供，{terms}{separator}能赚多少？"
                    answer = self.step(s, "message", text, FinanceVote())
                    self.assertIn("调整组合条件", answer["text"], text)
                    self.assertFalse(s.history[-1]["calls"])
                    self.assertTrue(s.history[-1].get("backup_control"))
                    self.assertEqual(s.selected, original)
            for text in ("如果C断供，按券费最低分配能赚多少？", "按券费最低分配，假如C断供，能赚多少？"):
                answer = self.step(s, "message", text, FinanceVote())
                self.assertIn("7800.00", answer["text"], text)
                self.assertEqual(s.selected, original)
            self.step(s, "finish")
            self.replay(s)

    def test_outage_replay_with_empty_legacy_preference(self):
        s = self.meeting("dynamic", 63)
        text = "如果C断供，必须用完预算，利润多少？"
        turn = dict(event=dict(kind="message", value=text), calls=[], mode="offline", name="", stock_control=2)
        # No backup_control was stored for an empty preference in policy 63.
        s.step(turn["event"], ReplyTape(None, turn))
        self.assertIn("上架款数、券种和券费限制", s.trace.records[-1]["data"]["text"])
        self.step(s, "message", text)
        self.replay(s)

    def test_reselected_plan_and_backup_use_confirmed_stock(self):
        for strategy in ("dynamic", "round-robin"):
            with self.subTest(strategy=strategy):
                s = self.disputed(strategy)
                before = deepcopy((s.options, s.req, s.unresolved(), s.turns))
                for question, metric in (("这次活动总利润是多少？", "总利润"),
                                         ("本次发券要花多少钱？", "券费")):
                    result = self.step(s, "message", question, FinanceVote())
                    self.assertIn("尚未选定组合", result["text"])
                    self.assertIn(metric, result["text"])
                    self.assertFalse(s.history[-1]["calls"])
                    self.assertIsNone(s.selected)
                    self.assertEqual((s.options, s.req, s.unresolved(), s.turns), before)
                with self.assertRaises(ValueError):
                    self.step(s, "finish")
                self.step(s, "choose", "profit")
                chosen = deepcopy(s.selected)
                self.assertEqual(chosen["units"], {"A": 290, "C": 110})
                for question, answer in (("这次活动总利润是多少？", "10160.00"),
                                         ("本次发券要花多少钱？", "8000.00"),
                                         ("分散供货比利润优先少赚多少？", "870.00"),
                                         ("如果C断供，利润会降多少？", "2360.00")):
                    result = self.step(s, "message", question, FinanceVote())
                    self.assertIn(answer, result["text"])
                    self.assertEqual(len(s.history[-1]["calls"]), 1)
                    self.assertEqual(s.selected, chosen)
                trials = [r["data"]["trials"] for r in s.trace.records if r["kind"] == "outage_trials"]
                self.assertEqual(trials[-1][0]["backup"]["units"], {"A": 300, "D": 100})
                result = self.step(s, "message", "如果B断供，利润会降多少？", FinanceVote())
                self.assertEqual(result["value"]["unassigned"], "B")
                self.assertFalse(s.history[-1]["calls"])
                final = self.step(s, "finish")
                self.assertTrue(final["approved"])
                self.assertEqual(final["plan"], chosen)
                self.assertEqual(final["pending"], ["B", "E"])
                self.replay(s)

    def test_previews_and_stale_candidates_are_blocked(self):
        s = self.disputed("dynamic")
        self.step(s, "choose", "profit")
        for source in ("preview", "stock", "selected", "balance"):
            candidate = deepcopy(s)
            if source == "preview":
                candidate.parent.pop("confirmed_only")
            elif source == "stock":
                candidate.rows["B"]["free"] = 1
            else:
                plan = candidate.selected if source == "selected" else candidate.options[source]
                plan["units"]["B"] = 1
            self.assertFalse(candidate.question_stock_ready(CLAIM_POLICY), source)

    def test_new_scope_cannot_reuse_the_previous_optimum(self):
        for strategy in ("dynamic", "round-robin"):
            original = self.meeting(strategy)
            self.step(original, "conditions", dict(region="华南", quantity=360))
            self.step(original, "choose", "balance")
            self.assertEqual(original.selected["profit"], 741800)
            for question, expected in (
                ("如果所有商品都缺货，利润还剩多少？", "只试算单款"),
                ("假设有两个商品同时没货，还能完成目标吗？", "只试算单款"),
                ("若全部商品断货，预计利润是多少？", "只试算单款"),
                ("如果改成只发通用券，比现在能多赚多少钱？", "按新条件"),
                ("如果只能上架两种商品，利润最高是多少？", "按新条件"),
                ("假如预留量翻倍，分散供货能赚多少？", "按新条件"),
                ("如果C断供，改成只用通用券，能赚多少？", "按新条件"),
                ("假如所有券都停用，利润最高的方案能赚多少？", "按新条件"),
                ("如果追加券用光了，当前方案能赚多少？", "按新条件"),
            ):
                with self.subTest(strategy=strategy, question=question):
                    s = deepcopy(original)
                    answer = self.step(s, "message", question, FinanceVote())
                    self.assertIn(expected, answer["text"])
                    self.assertFalse(s.history[-1]["calls"])
                    self.assertEqual(s.selected, original.selected)
                    self.assertEqual(s.options, original.options)
                    self.assertEqual(self.step(s, "finish")["plan"], original.selected)
                    self.replay(s)

    def test_single_outage_and_same_terms_still_calculate(self):
        for question, expected in (
            ("如果B断供，按分散供货的目标，还能赚多少？", "8540.00"),
            ("现在的方案和券费最低的方案各能赚多少？", "7418.00"),
            ("当前方案比利润优先多花了多少券费？", "1180.00"),
            ("每款断供后，哪种情况的利润损失最大？", "逐款模拟断供"),
            ("如果B断供，券费能不能减少？", "1180.00"),
        ):
            s = self.meeting("dynamic")
            self.step(s, "conditions", dict(region="华南", quantity=360))
            self.step(s, "choose", "balance")
            reply = self.step(s, "message", question, FinanceVote())
            self.assertIn(expected, reply["text"], question)
            self.replay(s)

    def test_old_scope_question_replays_before_new_review(self):
        question = "如果所有商品都缺货，利润还剩多少？"
        with patch("promotion.joint.CLAIM_POLICY", 64):
            s = self.meeting("dynamic", policy=64)
            old = self.step(s, "message", question, FinanceVote())
            self.assertIn("逐款", old["text"])
        self.replay(s)
        answer = self.step(s, "message", question, FinanceVote())
        self.assertIn("只试算单款", answer["text"])
        self.replay(s)

    def test_archive_and_new_question_in_same_session(self):
        question = "这次活动总利润是多少？"
        with patch("promotion.joint.CLAIM_POLICY", 58):
            s = self.disputed("dynamic", policy=58)
            self.step(s, "choose", "profit")
            self.step(s, "message", question, FinanceVote())
            self.assertFalse(s.history[-1]["calls"])
        self.replay(s)
        answer = self.step(s, "message", question, FinanceVote())
        self.assertEqual(s.history[-1]["review_policy"], CLAIM_POLICY)
        self.assertIn("10160.00", answer["text"])
        self.replay(s)
