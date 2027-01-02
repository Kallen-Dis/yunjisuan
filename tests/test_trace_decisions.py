import tempfile
import unittest
from pathlib import Path

from promotion.data import Catalog, read_json
from promotion.joint import process, Meeting, ReplyTape
from promotion.model import Model
from promotion.web import Workspace


def ancestors(doc):
    reachable = {doc["conclusion"]}
    for row in reversed(doc["records"]):
        if row["id"] in reachable:
            reachable.update(row["refs"])
    return reachable


class TraceDecisions(unittest.TestCase):
    def test_final_traces_all_decisions(self):
        for strategy in ("dynamic", "round-robin"):
            with tempfile.TemporaryDirectory() as tmp:
                w = Workspace(Catalog(), Model(), tmp)
                v = w.create_chat({})
                args = dict(session=v["id"], anchor=v["records"][-1]["id"],
                            strategy=strategy, budget=60)
                events = [
                    ("conditions", dict(quantity=400, held_sku="B", hold=32)),
                    ("message", "华南仓商品 B 只剩 40 件。"),
                    ("message", "商品 B 只剩 40 件吗？"),
                    ("message", "明天的天气怎么样？"),
                    ("message", "商品 B 只剩 40 件，别用这个数字。"),
                    ("message", "B 库存已降为 40 件。"),
                    ("choose", "profit"),
                    ("finish", None),
                ]
                for rev, (kind, value) in enumerate(events):
                    e = dict(kind=kind)
                    if value is not None:
                        e["value"] = value
                    rec = process(w, dict(args, revision=rev, event=e))
                    if 0 < rev <= 4:
                        self.assertEqual(rec["selected"]["units"]["B"], 100)
                        self.assertEqual(rec["records"][-1]["data"]["value"]["status"], "not_applied")
                        self.assertEqual(rec["turns"], first)
                    if not rev:
                        first = rec["turns"]
                ids = ancestors(rec)
                self.assertIn("rules", ids)
                self.assertEqual([r["id"] for r in rec["records"] if r["kind"] in
                                  ("input", "extraction", "message", "terms") and r["id"] not in ids], [])
                self.assertEqual(rec["selected"]["units"]["B"], 8)
                self.assertEqual(rec, process(Workspace(Catalog(), Model(), tmp), args))

    def test_previous_exclusions_replay_unchanged(self):
        root = Path(__file__).resolve().parents[1] / "evidence/linked"
        for strategy in ("dynamic", "round-robin"):
            rec = read_json(root / f"6-{strategy}.json")
            meeting = Meeting(Catalog(), rec["parent"])
            for turn in rec["history"]:
                meeting.step(turn["event"], ReplyTape(None, turn))
            self.assertEqual(meeting.dump(), rec)
