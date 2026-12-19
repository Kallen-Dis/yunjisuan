"""Keep discussion context distinct from the proof used to score a trial."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from promotion.audit import AuditError
from promotion.data import Catalog
from promotion.engine import SESSION_STRATEGIES
from promotion.evaluation import evaluate, load_cases, replay
from promotion.model import Model
from promotion.score import collect, read, score
from promotion.trace import read_trace


ROOT = Path(__file__).resolve().parents[1] / "evidence" / "scheduling" / "inspection"


def probe(strategy, label):
    case = load_cases()["E02"]
    session = replay(case, Catalog(), Model(), strategy, 9)
    row = session.trace.index["stock:B:华东"]["data"]
    if label == "原地改库存":
        row["value"]["on_hand"] = 999
    elif label == "替换库存行":
        row["value"] = dict(row["value"], on_hand=999)
    elif label == "改发言引用":
        first = next(r for r in session.trace.records if r["kind"] == "message")
        first["refs"] = ["rules"]
    elif label == "替换干预":
        case["intervention"].update(changes={"coupon": 3600}, message="把优惠券改成 36 元，其他条件不变。")
    assert session.catalog.stock["B", "华东"]["on_hand"] != 999
    result = evaluate(case, session)
    return dict(strategy=strategy, probe=label, passed=result["passed"], valid=result["evidence_valid"],
                total=result["evidence_total"], failures=result["failures"])


class TrialIntegrityTests(unittest.TestCase):
    def test_same_identifiers_do_not_guarantee_correct_evidence(self):
        actual = []
        for strategy in SESSION_STRATEGIES:
            for label in ("原样", "原地改库存", "替换库存行", "改发言引用", "替换干预"):
                with self.subTest(strategy=strategy, label=label):
                    row = probe(strategy, label)
                    self.assertEqual(row["passed"], label == "原样")
                    self.assertEqual(row["valid"], 3 if label == "原样" else 0)
                    actual.append(row)
        self.assertEqual(actual, read(ROOT / "after.jsonl"))

    def test_crossed_links_and_wrong_phase_are_rejected(self):
        case = load_cases()["E03"]
        for kind, patch in [
            ("checkpoint", {"refs": ["rules"]}), ("dispatch", {"phase": "initial"}),
            ("resolution", {"verified": 300.0}), ("resolution", {"extra_ref": "product:E"}),
            ("resolution", {"wrong_metric": True}), ("stock:A:华东", {"kind": "judgment"}),
            ("dispatch", {"phase": None}),
        ]:
            with self.subTest(kind=kind, patch=patch):
                s = replay(case, Catalog(), Model(), "dynamic", 9)
                r = next(r for r in reversed(s.trace.records) if kind in (r["kind"], r["id"]))
                if "extra_ref" in patch:
                    r["refs"].append(patch["extra_ref"])
                elif "wrong_metric" in patch:
                    s.trace.index[r["data"]["proof"]]["data"]["judgment"] = "unit_economics"
                elif "refs" in patch or "kind" in patch:
                    r.update(patch)
                elif patch.get("phase", "") is None:
                    del r["data"]["phase"]
                else:
                    r["data"].update(patch)
                self.assertEqual(evaluate(case, s)["status"], "invalid_trace")

    def test_same_answer_cannot_substitute_for_prescribed_input(self):
        case = load_cases()["E02"]
        session = replay(case, Catalog(), Model(), "dynamic", 9)
        case["intervention"]["changes"]["coupon"] = 3600
        self.assertIn("变更参数不符", evaluate(case, session)["failures"][0])

    def test_duplicate_and_forward_references_are_rejected_on_load(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "trace.jsonl"
            valid = json.dumps(dict(seq=1, id="r1", refs=[]))
            for bad in (valid + '\n{"seq":2,"id":"r1","refs":[]}',
                        '{"seq":1,"id":"r1","id":"r2","refs":[]}',
                        '{"seq":1,"id":"r1","refs":["r2"]}'):
                path.write_text(bad, encoding="utf8")
                with self.assertRaises(ValueError):
                    read_trace(path)

    def test_local_model_trials_match_declared_inputs_and_costs(self):
        rows = collect(ROOT, ["model"], ["R10", "R08", "R11"])
        self.assertEqual(len(rows), 9)
        for row in rows:
            self.assertEqual(row["mode"], "local-llm")
            self.assertEqual(row["passed"], row["case"] != "R10" or row["strategy"] == "reuse")
            self.assertEqual(row.get("failed_model_calls", 0), 0)
            self.assertEqual(row["total_tokens"], row["input_tokens"] + row["output_tokens"])
        record = read(ROOT / "model" / "runs.jsonl")[0]
        with self.assertRaisesRegex(AuditError, "干预后的调度统计不符"):
            score(dict(record, turns_to_first_action=99), read(ROOT / "model" / record["trace"]))
