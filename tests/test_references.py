"""End-to-end safety checks for multi-item corrections."""
import unittest
from pathlib import Path

from promotion.audit import audit
from promotion.claims import CLAIM_POLICY, parse_message
from promotion.data import Catalog, read_json, same_value
from promotion.engine import Session
from promotion.joint import Meeting, ReplyTape
from promotion.model import Model
from promotion.reference_check import cases


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.cat = Catalog()

    def test_pairs(self):
        for group, text, expected, pending in cases():
            with self.subTest(group=group, text=text):
                claims, held = parse_message(text, self.cat, "华东")
                self.assertEqual([(x["sku"], x["metric"], x["claimed"]) for x in claims], expected)
                self.assertEqual(len(held), pending)

    def test_follow_up(self):
        for tail, expected, held in [
            ("更正一下，A有300件，B有178件", [("A",300),("B",178)], []),
            ("更正为A有300件、B有178件", [("A",300),("B",178)], []),
            ("前者应为300件，后者应为178件", [("A",300),("B",178)], []),
            ("前者改为300件，再改为290件", [("A",290),("B",210)], []),
            ("前者改为300元", [("B",210)], ["A库存500件"]),
            ("更正一下，A有300件，暂时无法确认", [("B",210)], ["A库存300件"]),
            ("更正一下，A有300件，B的库存不确定", [("A",300)], ["B库存210件"]),
            ("更正一下，C有300件", [("A",500),("B",210)], ["C有300件"]),
            ("更正一下，实际是300件", [], ["A库存500件","B库存210件"])
        ]:
            with self.subTest(tail=tail):
                text = "A库存500件，B库存210件，" + tail + "。"
                claims, pending = parse_message(text, self.cat, "华东")
                self.assertEqual([(x["sku"],x["claimed"]) for x in claims], expected)
                self.assertEqual([x["text"] for x in pending], held)

    def test_warehouse_header(self):
        for sep in ("", "\n"):
            message = "华南仓：" + sep + "A库存500件，B库存210件，更正一下，华东仓A有300件。"
            claims, pending = parse_message(message, self.cat, "华东")
            self.assertEqual([(x["sku"],x["claimed"]) for x in claims], [("A",300)])
            self.assertEqual([x["text"] for x in pending], ["A库存500件","B库存210件"])

    def test_check_after_correction(self):
        for strategy in ("dynamic","round-robin"):
            for n, expected in [(300,"verified"),(310,"rejected")]:
                s = Session(self.cat, self.cat.defaults, Model(), strategy, 9)
                s.start()
                t = f"A库存500件，B库存210件，更正一下，A有{n}件。"
                s.apply_event(dict(type="message", message=t))
                answer = s.finish()
                audit(s.trace.records, self.cat)
                self.assertEqual((answer["sku"],answer["quantity"]), ("A",200))
                decisions = [x["data"] for x in s.trace.records if x["kind"] == "resolution"]
                self.assertEqual([(d["sku"],d["claimed"],d["verified"],d["status"]) for d in decisions],
                                 [("A",n,300,expected), ("B",210,210,"verified")])
                self.assertIn(t, [r["data"].get("text") for r in s.trace.records if r["kind"]=="event"])

    def test_continue_v8(self):
        root = Path(__file__).resolve().parents[1]
        for mode in ("dynamic","round-robin"):
            run = read_json(root / "evidence/revisions" / ("v8-" + mode + ".json"))
            meeting = Meeting(self.cat,run["parent"])
            for row in run["history"][:2]:
                meeting.step(row["event"], ReplyTape(None,row))
            meeting.step(dict(kind="message",value="A库存500件，B库存178件，前者改为300件。"), ReplyTape(Model()))
            data = meeting.dump()
            self.assertEqual(data["history"][:2],run["history"][:2])
            self.assertEqual(data["history"][-1]["review_policy"],CLAIM_POLICY)
            replay = Meeting(self.cat, data["parent"])
            for row in data["history"]:
                replay.step(row["event"],ReplyTape(None,row))
            self.assertTrue(same_value(data,replay.dump()))

    def test_written_corrections(self):
        for t in ["商品 A 的库存不是 500 件，而是 300 件。商品 B 的库存仍为 210 件。", "商品 A 的库存从 500 件更正为 300 件，商品 B 的库存仍为 210 件。",
                  "A库存500件，B库存210件，A不是500件，是300件。",
                  "A库存500件，B库存210件，刚才A说错了，应该是300件。"]:
            with self.subTest(t=t):
                claims, pending = parse_message(t, self.cat, "华东")
                self.assertFalse(pending)
                self.assertEqual([(x["sku"],x["claimed"]) for x in claims], [("A",300),("B",210)])

    def test_scoped_correction(self):
        for other in ("A","B"):
            t = f"华东仓A库存500件，华南仓{other}库存150件，更正一下，华东仓A有300件。"
            for region, expected in [("华东",("A",300)),("华南",(other,150))]:
                claims, pending = parse_message(t, self.cat, region)
                self.assertEqual([(x["sku"],x["claimed"]) for x in claims], [expected])
                self.assertEqual(len(pending),1)

    def test_correction_guards(self):
        for tail, expected in [
            ("A不是450件，是300件", [("B",210)]),
            ("A不是500件，是300件，B的库存不确定", [("A",300)]),
            ("刚才A说错了，应该是300件，暂时无法确认", [("B",210)]),
            ("A不是500件，是300件，以上信息未经核实", []),
        ]:
            t = "A库存500件，B库存210件，" + tail + "。"
            claims, pending = parse_message(t,self.cat,"华东")
            self.assertEqual([(x["sku"],x["claimed"]) for x in claims], expected, t)
            self.assertTrue(pending)
        for t in ("A的库存不是500件，而是300件？", "A的库存不是500件，而是300元。"):
            self.assertFalse(parse_message(t,self.cat,"华东")[0])

    def test_new_wording_in_session(self):
        for n,status in [(300,"verified"),(310,"rejected")]:
            for strategy in ("dynamic","round-robin"):
                t = f"商品 A 的库存不是 500 件，而是 {n} 件。商品 B 的库存仍为 210 件。"
                s = Session(self.cat,self.cat.defaults,Model(),strategy,9)
                s.start()
                s.apply_event(dict(type="message",message=t))
                f = s.finish()
                audit(s.trace.records,self.cat)
                self.assertEqual((f["sku"],f["quantity"]), ("A",200))
                decisions = [x["data"] for x in s.trace.records if x["kind"]=="resolution"]
                self.assertEqual([(d["sku"],d["claimed"],d["status"]) for d in decisions],
                                 [("A",n,status),("B",210,"verified")])
                self.assertIn(t,[x["data"].get("text") for x in s.trace.records if x["kind"]=="event"])

    def test_suggestions_do_not_change_quantity(self):
        for n in (200, 210, 211, 230):
            for strategy in ("dynamic", "round-robin"):
                text = f"建议把商品 B 的活动限量提高到 {n} 件。"
                s = Session(self.cat, self.cat.defaults, Model(), strategy, 12)
                s.start()
                s.apply_event(dict(type="message", message=text))
                result = s.finish()
                audit(s.trace.records, self.cat)
                self.assertEqual(result["quantity"], 200)
                checks = [r["data"] for r in s.trace.records if r["kind"]=="resolution"]
                self.assertEqual([(r.get("sku"),r.get("metric"),r.get("claimed"),r.get("verified"),r["status"])
                                  for r in checks], [("B","quantity",n,210,"verified" if n<=210 else "rejected")])

    def test_proposal_scope(self):
        for text in ("商品 B 的可售库存为 250 件，建议把活动限量提高到 230 件。",
                     "商品 B 的可售库存为 250 件，建议将商品 B 的限量调整为 230 件。"):
            claims, held = parse_message(text, self.cat, "华东")
            self.assertFalse(held)
            self.assertEqual([(x["sku"], x["metric"], x["claimed"]) for x in claims],
                             [("B","stock",250),("B","quantity",230)])
        for text in ("建议把商品 B 的活动限量提高到 230 件？", "不建议把商品 B 的活动限量提高到 230 件。",
                     "建议把活动限量提高到 230 件。", "建议将商品 B 的限量调整为 230 件，以上信息未经核实。",
                     "建议把商品 B 的活动限量提高到 230 件左右。", "建议把商品 B 的活动限量提高到 2.5 件。"):
            claims, held = parse_message(text,self.cat,"华东")
            self.assertFalse(claims,text)
            self.assertTrue(held,text)
