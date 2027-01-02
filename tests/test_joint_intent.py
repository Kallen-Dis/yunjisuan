import unittest
from copy import deepcopy

from promotion.claims import CLAIM_POLICY
from promotion.data import Catalog
from promotion.intent_review import events
from promotion.joint import Meeting, ReplyTape
from promotion.linked_check import parent
from promotion.model import Model


class Vote:
    mode = "local-llm"

    def __init__(self, text, name="test"):
        self.text = text
        self.name = name

    def request(self, payload):
        return dict(choices=[dict(message=dict(content=self.text))],
                    usage=dict(prompt_tokens=92, completion_tokens=2))


def start(strategy="dynamic"):
    return Meeting(Catalog(), dict(parent(strategy), review_policy=CLAIM_POLICY, dispute_version=3,
                                  confirmed_only=5, allocation_check=1, comparison_version=1,
                                  coordination_version=1, budget=100))


def first(preference=""):
    return next(events(preference, "profit"))


class IntentChecks(unittest.TestCase):
    def replay(self, meeting):
        clone = Meeting(meeting.cat, meeting.parent)
        for turn in meeting.history:
            clone.step(turn["event"], ReplyTape(None, turn))
        self.assertEqual(meeting.dump(), clone.dump())

    def test_reuse_only_classification_not_terms_or_allocation(self):
        for strategy in ("dynamic", "round-robin"):
            m = start(strategy)
            vote = Vote("利润")
            m.step(first("利润优先"), ReplyTape(vote))
            self.assertEqual(m.selected["units"]["B"], 100)
            for changes, expected in ((dict(budget=885000), 85), (dict(hold=170), 40)):
                m.step(dict(kind="conditions", value=changes), ReplyTape(vote))
                self.assertEqual(m.selected["units"]["B"], expected)
                self.assertFalse(m.history[-1]["calls"])
                self.assertEqual(m.history[-1]["preference_source"]["turn"], 1)
            self.replay(m)

    def test_change_of_source_or_preference_forces_new_vote(self):
        m = start()
        m.step(first("利润优先"), ReplyTape(Vote("利润")))
        for edit, vote in ((dict(hold=33), Vote("利润", "other")),
                           (dict(preference="券费最低"), Vote("省钱", "other"))):
            m.step(dict(kind="conditions", value=edit), ReplyTape(vote))
            self.assertTrue(m.history[-1]["calls"])
            self.assertNotIn("preference_source", m.history[-1])
        self.assertEqual(m.goal, "saving")
        self.replay(m)

    def test_no_reuse_after_failed_or_unclear_reply(self):
        for text in ("", "不确定"):
            m = start()
            m.step(first("希望这批货匀着卖"), ReplyTape(Vote(text)))
            m.step(dict(kind="conditions", value=dict(hold=33)), ReplyTape(Vote("均摊")))
            self.assertTrue(m.history[-1]["calls"])
            self.assertNotIn("preference_source", m.history[-1])
            self.assertEqual(m.issue, "suggestion")
            self.replay(m)

    def test_sharing_vote_is_advisory_and_requires_a_complete_request(self):
        for strategy in ("dynamic", "round-robin"):
            for text in ("想让几个产品一起分担销量", "希望几款商品共同分摊供货压力"):
                m = start(strategy)
                m.step(first(text), ReplyTape(Vote("分散")))
                self.assertEqual((m.goal, m.issue), ("balance", "suggestion"))
                self.assertEqual(len(m.history[-1]["calls"]), 1)
                with self.assertRaises(ValueError):
                    m.step(dict(kind="finish"), ReplyTape(Vote("分散")))
                m.step(dict(kind="choose", value="saving"), ReplyTape(Vote("分散")))
                self.assertEqual(m.goal, "saving")
                self.replay(m)
            for text, vote in (("想让几个产品一起分担销量", "利润"),
                               ("不要让几款商品共同分摊供货压力", "分散"),
                               ("想让几种货一起承担销量，利润最高", "分散"),
                               ("希望几种货共同分摊销量吗", "分散")):
                m = start(strategy)
                m.step(first(text), ReplyTape(Vote(vote)))
                self.assertIsNone(m.goal, text)
                self.replay(m)

    def test_sharing_prompt_preserves_old_requests_for_replay(self):
        from types import SimpleNamespace
        from promotion.portfolio import preference_call

        def messages(text, version):
            req = SimpleNamespace(preference=text)
            return preference_call(req, Vote("分散"), version=version)["request"]["messages"]

        text = "我希望让几种产品一起承担销量"
        self.assertEqual(messages(text, 47)[5]["content"], "几款尽量平均铺货")
        self.assertIn("分摊销量", messages(text, 48)[5]["content"])
        self.assertEqual(messages(text, 48)[-1]["content"], text)
        for other in ("提高净收益", "降低补贴", "希望销量越高越好"):
            self.assertEqual(messages(other, 47), messages(other, 48))

    def test_goal_in_question_changes_trial_only(self):
        for strategy in ("dynamic", "round-robin"):
            m = start(strategy)
            m.step(first(), ReplyTape(Model()))
            m.step(dict(kind="choose", value="saving"), ReplyTape(Model()))
            before = deepcopy(m.selected)
            for target, expected in (("原来的目标", "7800.00"), ("利润最高", "8900.00"),
                                     ("券费最低", "7800.00"), ("分散供货", "8000.00"),
                                     ("省钱方案", "7800.00"), ("平均供货", "8000.00")):
                text = f"如果C断供，按{target}分配，预计利润是多少？"
                m.step(dict(kind="message", value=text), ReplyTape(Vote("财务")))
                self.assertIn("预计利润 " + expected, m.trace.records[-1]["data"]["text"])
                self.assertEqual(m.selected, before)
                self.assertEqual(m.goal, "saving")
            self.replay(m)

    def test_new_constraints_are_not_priced_as_the_current_plan(self):
        m = start()
        m.step(first(), ReplyTape(Model()))
        for term in ("实际券费不变", "只上一款", "其他库存减半", "停发追加券", "利润最高和券费最低",
                     "每款优惠一致", "不额外发券", "券费必须有剩余", "券费维持原样"):
            m.step(dict(kind="message", value=f"如果C断供，{term}，利润是多少？"),
                   ReplyTape(Vote("财务")))
            self.assertNotIn("预计利润", m.trace.records[-1]["data"]["text"])
            self.assertFalse(m.history[-1]["calls"])
        self.replay(m)

    def test_usage_limits_on_saved_and_interrupted_votes(self):
        for key, bad in (("inputs", -10), ("outputs", 7), ("outputs", True), ("reply", " ")):
            call = dict(request=dict(max_tokens=6), inputs=100, outputs=6, reply="库存")
            call[key] = bad
            with self.assertRaises(ValueError):
                ReplyTape(None, dict(mode="local-llm", name="test", calls=[call]))
        vote = Vote("利润")
        vote.request = lambda _: dict(choices=[dict(finish_reason="length", message=dict(content="利润"))],
                                      usage=dict(prompt_tokens=111, completion_tokens=6))
        tape = ReplyTape(vote)
        with self.assertRaises(RuntimeError):
            tape.request(dict(max_tokens=6))
        self.assertTrue(tape.log[0]["failed"] and tape.log[0]["truncated"])
        self.assertEqual(tape.log[0]["inputs"] + tape.log[0]["outputs"], 117)
        ReplyTape.check_call(tape.log[0])
