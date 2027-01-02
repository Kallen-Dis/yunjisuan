"""End-to-end safety checks for corrections and attribution."""
import tempfile
import unittest
from pathlib import Path

from promotion.audit import audit
from promotion.claims import CLAIM_POLICY, parse_message
from promotion.data import Catalog, read_json, same_value
from promotion.engine import Session
from promotion.joint import Meeting, ReplyTape
from promotion.model import Model
from promotion.qualifier_check import examples, matches
from promotion.revision_check import additional, cases
from promotion.web import Workspace


class RevisionTests(unittest.TestCase):
    def setUp(self):
        self.cat = Catalog()

    def rows(self, text, expected):
        facts, held = parse_message(text, self.cat, "华东")
        self.assertEqual([(r["sku"], r["metric"], r["claimed"]) for r in facts], expected, text)
        if not expected:
            self.assertTrue(held, text)
        return held

    def test_previous_grid(self):
        for _, text, rows, count in examples():
            self.assertTrue(matches(self.cat, CLAIM_POLICY, text, rows, count), text)

    def test_contrast_grid(self):
        for _, text, rows in cases():
            self.rows(text, rows)
        for text, rows in additional():
            self.rows(text, rows)

    def test_revise_target(self):
        for end in ("A改为300件", "刚才看错了，实际A有300件", "A库存更正为300件"):
            self.rows("A有500件，B有210件，" + end, [("A","stock",300), ("B","stock",210)])
        self.rows("A有500件，B改为300件", [("A","stock",500)])
        self.rows("A有500件，刚才说错了，B有210件", [("B","stock",210)])

    def test_contrast(self):
        for text in ("A库存不是500件，而是300件", "A不是500件，是300件", "A有五百件，更正：库存三百件"):
            self.rows(text, [("A","stock",300)])
        self.rows("A利润不是1元，是21元", [("A","margin",2100)])
        self.rows("A利润1.50元，改为21.15元", [("A","margin",2115)])

    def test_independent_fields(self):
        self.rows("A有500件，实际利润21元", [("A","stock",500),("A","margin",2100)])
        self.rows("A库存500件，利润21元，库存更正为300件", [("A","stock",300),("A","margin",2100)])
        self.rows("A有300件，限量200件，只有库存已核实", [("A","stock",300)])
        self.rows("A库存500件，利润1元，库存和利润都待核实", [])

    def test_local_notes(self):
        for text in ("A有500件。B有210件。其中A来源不明。", "A有500件，B有210件，A来源不明。", "A有500件。B有210件。前者来源不明。",
                     "A有500件，活动先放400件，B有210件，A库存来源不明"):
            self.rows(text, [("B","stock",210)])
        self.rows("更正：A库存300件", [("A","stock",300)])
        self.rows("A有300件，利润21元，A的利润来源不明", [("A","stock",300)])
        self.rows("华南仓：A有500件，B有210件，A来源不明。", [])

    def test_no_partial_number(self):
        for original in ("1234567890123", "1 00", "3.5", "－12"):
            self.rows("A有" + original + "件，改成300件", [])
        for text in ("A库存500件，实际是300件左右", "A有500件，改成1 00件",
                     "A库存500件，更正为300件吗？", "A库存500件，更正为20元"):
            self.rows(text, [])

    def test_attribution(self):
        for suffix in ("来源不明（仅供参考）", "消息来源无法确认", "以上消息来自未经核实的渠道",
                       "数据不一定是真的", "目前还不能确认是否属实", "以上只是传言"):
            self.rows("A有500件，先放400件，" + suffix, [])
        self.rows("华南仓：A库存500件，改为120件。华东仓：B有210件", [("B","stock",210)])

    def test_tight_budget_reopen(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = Workspace(self.cat, Model(), Path(tmp))
            for source in ("来源不明","消息不一定准确","暂时无法确认","以上说法未经证实"):
                p = w.create_chat(dict(max_turns=4))
                a = w.apply(p["id"], dict(action="message",text="A有500件，可以卖400件，" + source))
                self.assertEqual(a["metrics"]["turns"], 3)
                f = w.apply(p["id"], dict(action="finish"))
                self.assertEqual([f["output"][k] for k in ("status","sku","quantity")], ["ready","A",200])
            self.assertFalse(Workspace(self.cat, Model(), Path(tmp)).archive_errors)

    def test_verify_against_snapshot(self):
        for strategy in ("dynamic","round-robin"):
            for n, expected in [(300,"verified"), (310,"rejected")]:
                s = Session(self.cat, self.cat.defaults, Model(), strategy, 9)
                s.start()
                t = f"A有500件，刚才看错了，实际是{n}件。"
                s.apply_event(dict(type="message", message=t))
                answer = s.finish()
                audit(s.trace.records, self.cat)
                self.assertEqual(answer["quantity"], 200)
                decisions = [x["data"] for x in s.trace.records if x["kind"] == "resolution"]
                self.assertEqual([(d["claimed"],d["verified"],d["status"]) for d in decisions], [(n,300,expected)])
                self.assertIn(t, [r["data"].get("text") for r in s.trace.records if r["kind"]=="event"])

    def test_continue_v7(self):
        root = Path(__file__).resolve().parents[1]
        for mode in ("dynamic", "round-robin"):
            run = read_json(root / "evidence/qualifiers" / (mode + ".json"))
            m = Meeting(self.cat,run["parent"])
            for row in run["history"][:-1]:
                m.step(row["event"], ReplyTape(None,row))
            before = m.turns
            m.step(dict(kind="message",value="A库存500件，来源不明。"), ReplyTape(Model()))
            self.assertEqual(before,m.turns)
            data = m.dump()
            self.assertEqual(data["history"][:-1],run["history"][:-1])
            self.assertEqual(data["history"][-1]["review_policy"],CLAIM_POLICY)
            replay = Meeting(self.cat, data["parent"])
            for r in data["history"]:
                replay.step(r["event"],ReplyTape(None,r))
            self.assertTrue(same_value(data,replay.dump()))
