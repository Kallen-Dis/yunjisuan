import unittest
from promotion.linked_check import parent, Catalog, Meeting, ReplyTape, Model
from promotion.claims import CLAIM_POLICY

ALERT = "华东仓反馈，商品 B 的库存只剩下 40 件了，A 利润 30 元，C 利润 50 元。"


def send(m, **event):
    m.step(event, ReplyTape(Model()))


def run(strategy="dynamic", message=ALERT, floor=1500, budget=80):
    m = Meeting(Catalog(), dict(parent(strategy), budget=budget, comparison_version=1,
                                trace_version=1, coordination_version=1, review_policy=CLAIM_POLICY))
    send(m, kind="conditions", value=dict(quantity=400, held_sku="B", hold=32, floor=floor))
    send(m, kind="message", value=message)
    return m


def stages(m):
    return {v["stage"]: r for r in m.trace.records
            if isinstance(v := r["data"].get("value"), dict) and "stage" in v}


class TestCoordination(unittest.TestCase):
    def test_exchange(self):
        for st in ["dynamic", "round-robin"]:
            m = run(st)
            rows = m.trace.records[m.history[0]["upto"]:]
            self.assertEqual([r["data"]["role"] for r in rows
                              if r["kind"] == "dispatch" and r["data"]["active"]],
                             ["inventory", "pricing", "planner"])
            stock = stages(m)["stock_offer"]
            review = stages(m)["price_review"]
            self.assertIn(stock["id"], review["refs"])
            self.assertEqual(stock["data"]["value"]["gaps"], {"B": 92})
            check = review["data"]["value"]
            self.assertEqual(check["source"], stock["id"])
            self.assertTrue(check["accepted"])
            self.assertEqual((check["cost"], check["profit"]), (800000, 929000))
            self.assertEqual(m.options["profit"], check["alternative"])
            self.assertIsNone(m.selected)
            send(m, kind="choose", value="profit")
            self.assertEqual(m.selected["units"], {"A":282, "B":8, "C":110})
            self.assertEqual((m.selected["spend"], m.selected["profit"]), (808000,1020000))
            send(m, kind="finish")
            copy = Meeting(m.cat, m.parent)
            for h in m.history:
                copy.step(h["event"], ReplyTape(None,h))
            self.assertEqual(m.trace.records, copy.trace.records)

    def test_objection(self):
        m = run(floor=1600)
        v = stages(m)["price_review"]["data"]["value"]
        self.assertFalse(v["accepted"])
        self.assertEqual(v["issues"], ["商品 D 的单件利润为 15.00 元，低于 16.00 元的底线"])
        self.assertNotIn("D", v["alternative"]["units"])
        self.assertIsNone(m.selected)

    def test_shortage(self):
        m = run(message="A只剩10件，B只剩40件，C只剩20件，D利润50元。")
        self.assertEqual(stages(m)["stock_offer"]["data"]["value"]["capacity"], 280)
        self.assertFalse(m.options)
        self.assertIsNone(m.selected)

    def test_hold(self):
        for st in ["dynamic","round-robin"]:
            m = run(st, budget=9)
            self.assertFalse(m.options)
            self.assertIsNone(m.selected)
            self.assertNotIn("stock_offer", stages(m))
            self.assertFalse(m.trace.records[-1]["data"]["approved"])

    def test_no_unnecessary_renegotiation(self):
        for text in [ALERT.replace("40","180"), ALERT.replace("华东","华南"),
                     "华东仓反馈，B 只剩40件吗？", "华东仓反馈，B 只剩40件，别用这个数。"]:
            self.assertNotIn("stock_offer", stages(run(message=text)))
