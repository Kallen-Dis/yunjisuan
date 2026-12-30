"""An amended limit remains binding through selection, approval and replay."""

from copy import deepcopy
import unittest

from promotion.claims import CLAIM_POLICY
from promotion.data import Catalog
from promotion.joint import Meeting, ReplyTape
from promotion.linked_check import parent
from promotion.model import Model
from promotion.portfolio import Request, backup_limits, evaluate


class WrongVote:
    mode = "local-llm"
    name = "fixed-vote"

    def request(self, payload):
        return dict(choices=[dict(message=dict(content="分散"))],
                    usage=dict(prompt_tokens=60, completion_tokens=2))


class LimitRevisionTests(unittest.TestCase):
    def setUp(self):
        self.cat = Catalog()
        self.terms = dict(quantity=400, slots=3, coupon=2000, extra=1000, budget=900000,
                          held_sku="B", hold=32, floor=1500)

    def meeting(self, strategy="dynamic"):
        return Meeting(self.cat, dict(parent(strategy), review_policy=CLAIM_POLICY,
                                      dispute_version=3, confirmed_only=5, allocation_check=1,
                                      coordination_version=1, comparison_version=1, trace_version=1))

    def replay(self, session):
        copy = Meeting(self.cat, session.parent)
        for entry in session.history:
            copy.step(entry["event"], ReplyTape(None, entry))
        self.assertEqual(copy.dump(), session.dump())

    def test_replacement_prohibits_the_actual_vouchers_despite_a_vote(self):
        for strategy in ("dynamic", "round-robin"):
            for note, allowed in (
                ("不能叠券，这个要求取消，改为两种券都不能用", set()),
                ("两种券都不能用，撤回这个要求，改为两种券不能同时用", {"saving", "balance"}),
                ("通用券停发，撤回这个要求，改为追加券停发", {"saving", "balance"}),
                ("最多两款并禁用优惠券，撤回这个要求，改为预算必须有结余", {"saving"}),
                ("必须用完预算，这个要求取消，改为预算必须有结余", {"saving", "balance"}),
                ("至少三款，禁用优惠券，撤回这个要求，改为必须用完预算，"
                 "这条要求作废，改为停发追加券", {"balance"}),
            ):
                with self.subTest(strategy=strategy, note=note):
                    original = self.meeting(strategy)
                    terms = dict(self.terms, preference=note)
                    original.step(dict(kind="conditions", value=terms), ReplyTape(WrongVote()))
                    self.assertIsNone(original.selected)
                    self.assertEqual(original.history[0]["calls"][0]["reply"], "分散")
                    excluded = evaluate(self.cat, Model(), terms)["decision"].get("excluded", {})
                    self.assertEqual(set(original.options) - set(excluded), allowed)
                    for goal in original.options:
                        s = deepcopy(original)
                        choice = dict(kind="choose", value=goal)
                        if goal not in allowed:
                            with self.assertRaises(ValueError):
                                s.step(choice, ReplyTape(Model()))
                            self.assertEqual(s.dump(), original.dump())
                            continue
                        s.step(choice, ReplyTape(Model()))
                        s.step(dict(kind="finish"), ReplyTape(Model()))
                        self.assertTrue(s.trace.index[s.last]["data"]["approved"])
                        self.assertEqual(s.selected["spend"], 800000)
                        self.replay(s)

    def test_stops_and_restorations_change_only_the_named_voucher(self):
        for note, allowed in (
            ("通用券已停发，追加券已停发，通用券恢复发放", "saving"),
            ("双券已停发，通用券已恢复，追加券已恢复", "profit"),
            ("通用券和追加券已停发。通用券恢复。追加券恢复。", "profit"),
            ("追加券停发，追加券恢复，追加券再次停发", "saving"),
            ("追加券已停发，已恢复，又停发了", "saving"),
            ("如果利润一样选券费最低，但追加券已停发", "saving"),
        ):
            with self.subTest(note=note):
                s = self.meeting()
                s.step(dict(kind="conditions", value=dict(self.terms, preference=note)), ReplyTape(Model()))
                if allowed == "saving":
                    with self.assertRaisesRegex(ValueError, "追加券"):
                        s.step(dict(kind="choose", value="profit"), ReplyTape(Model()))
                s.step(dict(kind="choose", value=allowed), ReplyTape(Model()))
                if allowed == "saving":
                    for case in s.outage_cases(None):
                        if case["backup"]:
                            self.assertNotIn("B", case["backup"]["units"])
                s.step(dict(kind="finish"), ReplyTape(Model()))
                self.assertEqual(s.selected["units"].get("B", 0), 100 if allowed == "profit" else 0)
                self.replay(s)

    def test_restoring_one_type_preserves_independent_restrictions(self):
        for note, blocked in (
            ("通用券已停发，追加券已停发，追加券恢复", {"base"}),
            ("双券暂停，追加券恢复，通用券恢复，通用券再停用", {"base"}),
            ("请务必停发追加券", {"extra"}),
            ("务必暂停发放通用券", {"base"}),
            ("通用券先停发，追加券也停发，通用券已恢复", {"extra"}),
            ("追加券停发，已恢复，现已再次停发追加券", {"extra"}),
            ("追加券停发，已恢复，目前又停了", {"extra"}),
            ("追加券停发，恢复发放追加券，这条要求撤回", {"extra"}),
            ("追加券停发，追加券已恢复吗？", {"extra"}),
            ("追加券停发，假设已恢复追加券，利润如何？", {"extra"}),
            ("禁止叠券，追加券停发，追加券恢复", {"no_stack"}),
        ):
            req = Request(preference="最多两款，" + note + "，预算不能用完")
            self.assertEqual(backup_limits(req), ([1, 2], 899999, blocked), note)
        for note in ("不要求改为停发追加券", "如果预算不足，停发追加券", "如果预算不足，停发通用券，追加券停发",
                     "通用券停发，撤回这个要求，改为停发追加券吗？"):
            self.assertIsNone(backup_limits(Request(preference=note)), note)

    def test_version_43_replays_but_new_approval_rechecks_the_limit(self):
        old = dict(mode="offline", name="", calls=[], preference_control=43, backup_control=17)
        for note in ("不能叠券，这个要求取消，改为两种券都不能用",
                     "追加券停发，追加券恢复，追加券再次停发"):
            s = self.meeting()
            s.step(dict(kind="conditions", value=dict(self.terms, preference=note)), ReplyTape(None, old))
            s.step(dict(kind="choose", value="profit"), ReplyTape(None, old))
            self.assertEqual(s.selected["spend"], 900000)
            with self.assertRaisesRegex(ValueError, "券"):
                s.step(dict(kind="finish"), ReplyTape(Model()))
            s.step(dict(kind="finish"), ReplyTape(None, old))
            self.assertTrue(s.trace.index[s.last]["data"]["approved"])
            self.replay(s)

    def test_recovery_uses_the_policy_stored_on_each_turn(self):
        note = "最多两款，不能叠券，这个要求取消，改为两种券都不能用"
        terms = dict(self.terms, preference=note, budget=700000)
        for version in (35, 36, 42, 43):
            with self.subTest(version=version):
                old = dict(mode="offline", name="", calls=[], preference_control=version,
                           backup_control=version - 26)
                s = self.meeting()
                s.step(dict(kind="conditions", value=terms), ReplyTape(None, old))
                result = evaluate(self.cat, Model(), terms, preference_version=version)
                self.assertEqual(result["maximum"], 350)
                self.assertEqual(s.paths, result["adjustments"])
                self.assertEqual(s.paths[0]["increase"], 100000)
                self.assertEqual(s.history[0]["backup_control"], version - 26)
                # A new calculation of the same demand rechecks the preference
                # even when the only field edited was the amount held back.
                s.step(dict(kind="conditions", value=dict(hold=33)), ReplyTape(Model()))
                self.assertEqual(s.paths, [])
                self.assertEqual(s.trace.index[s.last]["data"]["bounds"]["maximum"], 0)
                self.replay(s)

    def test_updated_count_can_still_offer_an_unapproved_trial(self):
        note = "只能选三款，这个要求取消，改为只能选一款"
        terms = dict(self.terms, preference=note, quantity=200)
        old = evaluate(self.cat, Model(), terms, preference_version=43)
        self.assertIsNone(old["decision"]["trial"])
        current = evaluate(self.cat, Model(), terms)
        self.assertEqual(current["decision"]["trial"]["units"], {"A": 200})
        self.assertIsNone(current["decision"]["goal"])

    def test_resuming_when_a_former_restriction_has_been_lifted(self):
        note = "通用券已停发，追加券已停发，通用券恢复发放，追加券恢复"
        terms = dict(self.terms, preference=note, budget=700000)
        old = dict(mode="offline", name="", calls=[], preference_control=43, backup_control=17)
        s = self.meeting()
        s.step(dict(kind="conditions", value=terms), ReplyTape(None, old))
        self.assertEqual(s.paths, [])
        stored = deepcopy(s.trace.records)
        s.step(dict(kind="message", value="为什么不能执行？"), ReplyTape(Model()))
        self.assertEqual(stored, s.trace.records[:len(stored)])
        self.assertEqual(s.trace.index[s.last]["data"]["bounds"]["maximum"], 350)
        self.assertEqual(s.paths[0]["increase"], 100000)
        self.assertEqual(s.paths, evaluate(self.cat, Model(), terms)["adjustments"])
        self.replay(s)
