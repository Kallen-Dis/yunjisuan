"""Reproduce the report's independent tasks and linked decisions without a model server."""
from pathlib import Path
import unittest

from promotion.data import Catalog, read_json
from promotion.joint import Meeting, ReplyTape
from promotion.model import Model
from promotion.web import Workspace, read_archive


EVIDENCE = Path(__file__).resolve().parents[1] / "evidence"


class ReportCases(unittest.TestCase):
    def test_warehouse_and_preference_records(self):
        self.check_scope_records("confirmation.jsonl.gz", 180)

    def test_warehouse_and_choice_scope(self):
        self.check_scope_records("scope.jsonl.gz", 200)

    def test_warehouse_and_exclusions(self):
        self.check_scope_records("decision.jsonl.gz", 120)

    def test_mandatory_goals_and_stock_scope(self):
        self.check_scope_records("scope-check.jsonl.gz", 144)

    def test_verified_receipts_and_goal_revisions(self):
        self.check_scope_records("receipt-scope.jsonl.gz", 144)

    def check_scope_records(self, name, count):
        import gzip
        import json
        from copy import deepcopy

        archive = EVIDENCE / "allocation-terms" / name
        with gzip.open(archive, "rt", encoding="utf-8") as stream:
            rows = [json.loads(line) for line in stream]
        self.assertEqual(len({(r["strategy"], r["id"]) for r in rows}), count)
        self.assertEqual(len(rows), count)
        catalog = Catalog()
        # The two series use identical starting terms for each strategy.
        templates = {}
        for row in rows:
            if "view" not in row:
                continue
            saved = row["view"]
            strategy = row["strategy"]
            self.assertEqual(strategy, saved["parent"]["strategy"])
            templates[strategy] = saved
            self.assertEqual(saved["history"][1]["event"]["value"], row["note"])
            if "denied" in row:
                self.assertIsNone(saved["selected"])
                self.assertFalse(saved["closed"])
            else:
                self.assertEqual(saved["selected"], row["plan"])
                self.assertTrue(saved["records"][-1]["data"]["approved"])
            session = Meeting(catalog, saved["parent"])
            for turn in saved["history"]:
                session.step(turn["event"], ReplyTape(None, turn))
            self.assertEqual(session.dump(), saved)
            if "denied" in row:
                with self.assertRaises(ValueError) as caught:
                    session.step(dict(kind="choose", value="profit"), ReplyTape(Model()))
                self.assertEqual(str(caught.exception), row["denied"])
                self.assertEqual(session.dump(), saved)

        for row in rows:
            if "offers" not in row:
                continue
            template = templates[row["strategy"]]
            turn = deepcopy(template["history"][0])
            turn["event"]["value"]["preference"] = row["note"]
            turn["calls"] = row["calls"]
            session = Meeting(catalog, template["parent"])
            session.step(turn["event"], ReplyTape(None, turn))
            self.assertEqual(session.goal, row["initial"])
            self.assertEqual(set(row["offers"]), {"profit", "balance", "saving"})
            for goal, result in row["offers"].items():
                with self.subTest(case=row["id"], strategy=row["strategy"], goal=goal):
                    trial = deepcopy(session)
                    event = dict(kind="choose", value=goal)
                    if isinstance(result, str):
                        before = trial.dump()
                        with self.assertRaises(ValueError) as caught:
                            trial.step(event, ReplyTape(Model()))
                        self.assertEqual(str(caught.exception), result)
                        self.assertEqual(trial.dump(), before)
                        continue
                    trial.step(event, ReplyTape(Model()))
                    trial.step(dict(kind="finish"), ReplyTape(Model()))
                    self.assertTrue(trial.trace.records[-1]["data"]["approved"])
                    self.assertEqual(trial.selected, result)

    def test_recount_and_restricted_allocation(self):
        import gzip
        import json
        from promotion.audit import audit
        archive = EVIDENCE / "allocation-terms" / "verification.jsonl.gz"
        coverage = set()
        totals = {}
        with gzip.open(archive, "rt", encoding="utf-8") as stream:
            for line in stream:
                row = json.loads(line)
                case, data = row["case"], row["data"]
                totals[case] = totals.get(case, 0) + 1
                catalog = Catalog()
                final = data["records"][-1]
                self.assertEqual(final["kind"], "final")
                if case == "single":
                    coverage.add((case, data["strategy"]))
                    audit(data["records"], catalog)
                    self.assertTrue(data["assessment"]["model_verified"])
                    self.assertEqual(final["data"]["status"], "blocked")
                    continue
                coverage.add((case, data["parent"]["strategy"]))
                meeting = Meeting(catalog, data["parent"])
                for turn in data["history"]:
                    if case == "allocation" and turn["event"]["kind"] == "choose":
                        self.assertIsNone(meeting.selected)
                    meeting.step(turn["event"], ReplyTape(None, turn))
                self.assertEqual(meeting.dump(), data)
                self.assertTrue(final["data"]["approved"])
                plan = meeting.selected
                if case == "recount":
                    self.assertNotIn("B", plan["units"])
                    self.assertIn("B", final["data"]["pending"])
                    self.assertEqual(plan["quantity"], 400)
                else:
                    self.assertEqual(plan["units"], {"A": 192, "B": 99, "C": 109})
                    self.assertEqual((plan["spend"], plan["profit"]), (899000, 1063900))
        self.assertEqual(totals, {"single": 4, "recount": 4, "allocation": 2})
        self.assertEqual(coverage, {(c, s) for c in ("single", "recount", "allocation")
                                    for s in ("dynamic", "round-robin")})

    def test_three_independent_products(self):
        directory = EVIDENCE / "scheduling" / "independent"
        results = {}
        for role, key, tokens in (("inventory", "e6baa0d75d3e", 92), ("pricing", "419cb759e091", 95),
                                  ("planner", "90f0ca075a03", 150)):
            view = read_archive(directory / (key + ".json"), Catalog())
            self.assertEqual(view["role"], role)
            self.assertEqual(view["metrics"]["model_calls"], 1)
            self.assertEqual(view["metrics"]["total_tokens"], tokens)
            self.assertTrue(view["assessment"]["model_verified"])
            results[role] = view["output"]
        b = results["inventory"]["rows"]["B"]
        self.assertEqual((b["available"], b["warehouse"]), (150, "SC"))
        d = results["pricing"]["rows"]["D"]
        self.assertEqual((d["margin"], d["eligible"]), (1499, False))
        plan = results["planner"]
        self.assertEqual(plan["status"], "blocked")
        self.assertEqual(plan["alternative"], dict(sku="B", quantity=210, requires_approval=True))
        self.assertIn("E", plan["pending_skus"])

    def test_allocation_trials_are_not_user_choices(self):
        folder = EVIDENCE / "linked" / "terms"
        w = Workspace(Catalog(), Model(), folder)
        self.assertFalse(w.archive_errors)
        for key, strategy, turns, first, second in (
            ("89e21f9d97d3", "dynamic", (9, 14), "r0043", "r0071"),
            ("5908980b3d38", "round-robin", (12, 27), "r0045", "r0080"),
        ):
            view = w.view(key)
            self.assertEqual(view["strategy"], strategy)
            self.assertEqual(view["stock_limits"]["B"]["count"], 205)
            self.assertEqual(view["output"]["quantity"], 200)
            self.assertTrue(view["assessment"]["model_verified"])
            metrics = view["metrics"]
            self.assertEqual((metrics["model_calls"], metrics["input_tokens"], metrics["output_tokens"]),
                             (9, 1037, 459))
            group = read_json(folder / "joint" / (key + ".json"))
            self.assertEqual((metrics["turns"], group["turns"]), turns)
            m = Meeting(w.catalog, group["parent"])
            for i, step in enumerate(group["history"]):
                m.step(step["event"], ReplyTape(None, step))
                if i in (0, 2):
                    self.assertIsNone(m.selected)
                    trial = m.trace.index[m.last]["data"]["value"]["trial"]
                    if i == 0:
                        self.assertEqual(step["calls"], [])
                        self.assertEqual(m.last, first)
                        self.assertEqual(trial["units"], {"A": 200})
                        self.assertEqual((trial["spend"], trial["profit"]), (400000, 420000))
                    else:
                        self.assertEqual(m.last, second)
                        self.assertEqual(trial["units"], {"A": 240, "B": 50, "C": 110})
                        self.assertEqual((trial["spend"], trial["profit"]), (900000, 991000))
                elif i == 1:
                    self.assertEqual(m.options["profit"]["units"], {"A": 200})
                elif i == 3:
                    self.assertEqual((m.issue, m.goal), ("suggestion", "balance"))
            self.assertEqual(m.dump(), group)
            self.assertTrue(m.trace.index[m.last]["data"]["approved"])
            self.assertEqual(m.selected["units"], {"A": 145, "C": 110, "D": 145})
            self.assertEqual((m.selected["spend"], m.selected["profit"]), (800000, 929000))
            calls = [c for h in group["history"] for c in h["calls"]]
            self.assertEqual([c["reply"] for c in calls], ["都摊", "均摊", "分散"])
            self.assertEqual((sum(c["inputs"] for c in calls), sum(c["outputs"] for c in calls)), (394, 8))

    def test_subsidy_and_stock_evidence(self):
        folder = EVIDENCE / "linked" / "confirmation"
        w = Workspace(Catalog(), Model(), folder / "sessions")
        self.assertFalse(w.archive_errors)
        for strategy, turns, outputs in (("dynamic", 10, 316), ("round-robin", 12, 307)):
            case = read_json(folder / (strategy + ".json"))
            key = case["session"]
            view = w.view(key)
            self.assertTrue(view["assessment"]["model_verified"])
            self.assertEqual(view["strategy"], strategy)
            self.assertEqual(view["output"]["sku"], "B")
            self.assertEqual(view["output"]["quantity"], 200)
            self.assertEqual(view["stock_limits"]["B"]["count"], 205)
            met = view["metrics"]
            self.assertEqual((met["model_calls"], met["input_tokens"], met["output_tokens"]), (5, 581, outputs))
            saved = read_json(folder / "sessions" / "joint" / (key + ".json"))
            m = Meeting(w.catalog, saved["parent"])
            rejected = case["declined"]
            self.assertEqual(rejected["revision"], 2)
            self.assertEqual(rejected["event"], dict(kind="choose", value="profit"))
            for i, step in enumerate(saved["history"]):
                if i == rejected["revision"]:
                    self.assertIsNone(m.selected)
                    self.assertEqual(m.caps["B"]["free"], 173)
                    with self.assertRaises(ValueError) as failure:
                        m.step(rejected["event"], ReplyTape(Model()))
                    self.assertEqual(str(failure.exception), rejected["reason"])
                m.step(step["event"], ReplyTape(None, step))
            self.assertEqual(m.dump(), saved)
            self.assertEqual(m.turns, turns)
            self.assertEqual(m.selected["units"], {"A": 145, "C": 110, "D": 145})
            self.assertEqual(m.selected["spend"], 800000)
            calls = [c for h in m.history for c in h["calls"]]
            self.assertEqual([(c["reply"], c["inputs"], c["outputs"]) for c in calls],
                             [("省钱", 137, 2), ("205", 107, 4)])
            answer = w.ask(key, case["question"])
            self.assertEqual(answer, case["answer"])
            self.assertIn("追加5件", answer["text"])
            self.assertIn(view["stock_limits"]["B"]["event"], answer["refs"])

    def test_report_costs_match_joint_and_boundary_traces(self):
        import json
        import re

        doc = (EVIDENCE.parent / "docs" / "experiment-report.md").read_text(encoding="utf-8-sig")
        rows = [[re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s.strip()) for s in line.split("|")[1:-1]]
                for line in doc.splitlines() if line.startswith("|")]
        names = {"dynamic": "动态", "round-robin": "轮询"}
        root = EVIDENCE / "boundary-validation"
        cases = read_json(root / "report.json")["reports"]
        self.assertEqual({(r["case"], r["strategy"]) for r in cases},
                         {(key, st) for key in ("X01", "X02") for st in names})
        for r in cases:
            records = [json.loads(s) for s in (root / r["trace"]).read_text(encoding="utf8").splitlines()]
            self.assertTrue(r["passed"] and r["model_verified"])
            self.assertEqual(records[-1]["id"], r["final_record"])
            session = next(x["data"] for x in records if x["kind"] == "session")
            calls = [x["data"] for x in records if x["kind"] == "model_call"]
            turns = sum(x["kind"] == "dispatch" for x in records)
            for k in ("input_tokens", "output_tokens"):
                self.assertEqual(r[k], sum(c[k] for c in calls))
            total = r["input_tokens"] + r["output_tokens"]
            self.assertEqual(total, r["total_tokens"])
            self.assertIn([r["case"], str(session["max_turns"]), names[session["strategy"]],
                           str(turns), str(len(calls)), str(total), session["run_id"]], rows)

        for strategy, label in (("dynamic", "动态调度"), ("round-robin", "固定轮询")):
            group = read_json(EVIDENCE / "joint" / "current" / (strategy + ".json"))
            turns = [x["data"] for x in group["records"] if x["kind"] == "dispatch"]
            actions = sum(t["active"] for t in turns)
            calls = [c for event in group["history"] for c in event["calls"]]
            self.assertIn([label, str(len(turns)), str(actions), str(len(turns) - actions),
                           str(len(calls)), str(sum(c["inputs"] for c in calls)),
                           str(sum(c["outputs"] for c in calls))], rows)
