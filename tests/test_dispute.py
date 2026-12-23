import unittest
from promotion.linked_check import Catalog, Meeting, Model, ReplyTape, parent

MESSAGE = "华东仓反馈，B 还剩 40 件，B 还剩 80 件。"


def start(st="dynamic",budget=48, flag=True):
    source = dict(parent(st),budget=budget,review_policy=17,coordination_version=1,
                  trace_version=1,comparison_version=1)
    if flag:
        source["dispute_version"] = 1
    m = Meeting(Catalog(),source)
    send(m,"conditions",dict(quantity=400,held_sku="B",hold=32))
    return m


def send(m,kind,value=None):
    event = {"kind":kind}
    if value is not None:
        event["value"] = value
    m.step(event,ReplyTape(Model()))


class Disputes(unittest.TestCase):
    def replay(self,m):
        copy=Meeting(m.cat,m.parent)
        for step in m.history:
            copy.step(step["event"],ReplyTape(None,step))
        self.assertEqual(m.dump(),copy.dump())

    def test_disagreement_blocks_commit_not_other_skus(self):
        for st in ("dynamic","round-robin"):
            m=start(st)
            send(m,"message",MESSAGE)
            self.assertEqual(m.caps,{})
            self.assertEqual(m.unresolved()["B"]["counts"],[40,80])
            n=len(m.trace.records)
            for kind,arg in [("finish",None),("choose","profit")]:
                with self.assertRaisesRegex(ValueError,"库存仍待核实"):
                    send(m,kind,arg)
                self.assertEqual(n,len(m.trace.records))
            send(m,"choose","saving")
            send(m,"finish")
            final=m.trace.records[-1]
            self.assertTrue(final["data"]["approved"])
            self.assertNotIn("B",final["data"]["plan"]["units"])
            self.assertIn("B",final["data"]["pending"])
            self.assertIn(m.unresolved()["B"]["ref"],final["refs"])
            self.replay(m)

    def test_resolution_order_and_area(self):
        for a,b in [(40,80),(80,40)]:
            m=start()
            send(m,"message",f"华东仓回复，B库存{a}件，B库存{b}件。")
            send(m,"message","华南仓盘点，B 库存 80 件。")
            send(m,"message","华东仓反馈，B 只剩 80 件吗？")
            self.assertIn("B",m.unresolved())
            send(m,"message","华东仓盘点，B 库存 80 件。")
            self.assertFalse(m.unresolved())
            self.assertEqual(m.caps["B"]["free"],48)
            self.assertIsNone(m.selected)
            self.replay(m)

    def test_qualified_item_only(self):
        for ending,unresolved in [("还没核实",True),("先别用",False)]:
            m=start()
            send(m,"message","华东仓反馈，B 库存 40 件，C 库存 50 件，B 的数量"+ending+"。")
            self.assertEqual(set(m.caps),{"C"})
            self.assertEqual(m.caps["C"]["free"],50)
            self.assertEqual(bool(m.unresolved()),unresolved)
            self.replay(m)

    def test_explicit_change_and_repetition(self):
        for t,n in [("更正为 80 件",48),("B 还剩 40 件",8)]:
            m=start()
            send(m,"message","华东仓反馈，B 还剩 40 件，"+t+"。")
            self.assertFalse(m.unresolved())
            self.assertEqual(m.caps["B"]["free"],n)
            self.replay(m)

    def test_previous_transcript(self):
        m=start(flag=False)
        send(m,"message",MESSAGE)
        self.assertNotIn("stock_disputes",m.dump())
        self.assertEqual(m.caps["B"]["free"],8)
        self.replay(m)

    def test_no_turns_left(self):
        m=start(budget=7)
        send(m,"message",MESSAGE)
        with self.assertRaisesRegex(ValueError,"库存仍待核实"):
            send(m,"finish")
        send(m,"stop")
        self.assertIn("B",m.trace.records[-1]["data"]["pending"])
        self.replay(m)

    def test_short_budget_preserves_disagreement(self):
        for st,n in [("dynamic",7),("round-robin",9)]:
            m=start(st,n)
            send(m,"message",MESSAGE+"A利润30元。")
            self.assertTrue(m.closed)
            self.assertFalse(m.trace.records[-1]["data"]["approved"])
            self.assertEqual(m.turns,n)
            self.assertEqual(m.trace.records[-2]["kind"],"review_limit")
            self.assertEqual(m.unresolved()["B"]["counts"],[40,80])
            self.replay(m)
