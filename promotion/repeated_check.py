"""Independently score the saved full runs without making new model requests."""
from pathlib import Path
from .data import Catalog, read_json, same_value, unique_fields
from .evaluation import load_cases, score_records, replay
from .joint import require
from .review_variants import run
import json


class SavedReplies:
    """Supply only the already logged annotations. All business operations run again."""
    def __init__(self, meta, records):
        self.name, self.mode, self.device = meta["model_name"], meta["model_mode"], meta["model_device"]
        self.calls = iter(t["data"] for t in records if t["kind"] == "model_call")
        self.messages = iter(t["data"] for t in records if t["kind"] == "message")

    def describe(self, trace, role, facts, fallback, refs, *, output=None):
        trace.add("model_call", next(self.calls), refs)
        return {k: v for k, v in next(self.messages).items() if k != "speaker"}


def rebuild(case, cat, meta, records):
    fresh = replay(case, cat, SavedReplies(meta, records), meta["strategy"], 9)
    for current, original in zip(fresh.trace.records, records, strict=True):
        if current["kind"] == "session":
            # Only the generated run ID and superseded session format flag differ.
            expected = dict(original["data"])
            expected.pop("check_order", None)
            expected["run_id"] = fresh.trace.run_id
            original = dict(original, data=expected)
        require(same_value(current, original), "复跑结果不同 " + current["id"])


def audit_runs(base):
    cases = load_cases()
    cat = Catalog()
    raw = read_json(base / "report.json")
    keys = {(i, s, k) for i in (1, 2, 3) for s in ("dynamic", "round-robin") for k in cases}
    results, seen = {}, set()
    for r in raw:
        key = r["iteration"], r["strategy"], r["case"]
        require(key in keys and r["run_id"] not in seen, "重复或多余的试验")
        keys.remove(key)
        seen.add(r["run_id"])
        path = base / r["trace"]
        require(path.resolve().is_relative_to(base.resolve()), "记录须在试验目录内")
        with path.open(encoding="utf8") as f:
            records = [json.loads(line, object_pairs_hook=unique_fields) for line in f]
        trial = score_records(cases[key[2]], records, cat)
        meta = next(t["data"] for t in records if t["kind"] == "session")
        require(meta["max_turns"] == 9 and meta["model_mode"] == "local-llm" and
                meta["model_name"].lower() == "qwen2.5-0.5b-instruct", "实验条件改变")
        require(all(same_value(r[k], v) for k,v in trial.items()), "评分与日志不符")
        require(trial["passed"] and trial["model_verified"] and
                r["final_record"] == records[-1]["id"], "业务或模型结果未通过")
        rebuild(cases[key[2]], cat, meta, records)
        results[key] = trial
    require(not keys, "试验不齐全")
    for i in (1, 2, 3):
        for strategy in ("dynamic", "round-robin"):
            group = [results[i,strategy,k] for k in cases]
            print(i, strategy, {key:sum(t[key] for t in group) for key in
                  ("turns","model_calls","input_tokens","output_tokens","evidence_valid","evidence_total")})
    print("独立运行",len(results),"次，均已按原始记录重新计分。")
    return results


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1] / "evidence" / "recheck"
    audit_runs(root / "repeats")
    samples = run(root / "variants")
    require(all(t["exact"] and t["corrections"] and t["completed"] and t["agrees"]
                and t["failures"] == 0 and t["preference"] == ["profit","balance"] for t in samples),
            "表述变化复测存在差异，请检查对应记录")
    print("六组组合讨论已按模型原答逐步复算，数量、处置与终稿一致。")
