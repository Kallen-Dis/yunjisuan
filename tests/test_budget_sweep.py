"""Rerun the seven intervention cases against identical total turn limits."""
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from promotion.data import Catalog
from promotion.joint import process
from promotion.model import Model
from promotion.trace_review import CASES
from promotion.web import Workspace


def run(strategy, budget, text):
    with TemporaryDirectory() as folder:
        work = Workspace(Catalog(), Model(), folder)
        source = work.create_chat(dict(strategy=strategy))
        request = dict(session=source["id"], anchor=source["records"][-1]["id"],
                       strategy=strategy, budget=budget, revision=0)

        def act(kind, value=None):
            event = dict(kind=kind)
            if value is not None:
                event["value"] = value
            result = process(work, dict(request, event=event))
            request["revision"] = result["revision"]
            return result

        draft = act("conditions", dict(quantity=400, held_sku="B", hold=32, extra=1000,
                                       budget=900000, slots=3, coupon=2000, floor=1500))
        state = act("message", text)
        if not state["closed"] and not state["selected"]:
            try:
                state = act("choose", "profit")
            except ValueError as exc:
                if "回合" not in str(exc):
                    raise
                state = act("stop")
        if not state["closed"]:
            state = act("finish")
        replay = process(Workspace(Catalog(), Model(), folder), dict(session=source["id"]))
        if replay != state:
            raise AssertionError("归档与运行结果不同")
        final = state["records"][-1]["data"]
        units = final["plan"]["units"] if final["approved"] else {}
        return dict(first=draft["turns"], turns=state["turns"], approved=int(final["approved"]),
                    B=units.get("B", 0) if units else "", total=sum(units.values()))


def rows():
    for budget in range(9, 17):
        for label, (text, count) in CASES.items():
            for strategy in ("dynamic", "round-robin"):
                result = run(strategy, budget, text)
                expected = 100 if count is None else max(0, count - 32)
                if result["approved"] and (result["total"] != 400 or result["B"] != expected):
                    raise AssertionError((strategy, text, result))
                yield dict(case=label, text=text, strategy=strategy, budget=budget, **result)


class BudgetSweep(unittest.TestCase):
    def test_budget_and_replay(self):
        path = Path(__file__).resolve().parents[1] / "evidence/trace-review/budget-sweep.csv"
        with path.open(encoding="utf-8-sig", newline="") as stream:
            saved = list(csv.DictReader(stream))
        actual = [{k: str(v) for k, v in row.items()} for row in rows()]
        self.assertEqual(len(actual), 112)
        self.assertEqual(saved, actual)
