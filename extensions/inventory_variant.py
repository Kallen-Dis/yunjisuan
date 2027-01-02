"""Full R03 group chat using the separate-area prompt. No default policy changes."""
import argparse
import json
from pathlib import Path

from promotion.data import same_value, unique_fields, read_json
from promotion.trace import read_trace
from .factor import ROOT, execute, verify_one, Replay, check, dump
from .mixed import capture

EXPERIMENT = ROOT.parent / "inventory-variant"


def collect(weights, folder):
    folder.mkdir(parents=True, exist_ok=False)
    model = capture(weights)
    model.separate_area = True
    trace, stats = execute("R03", "dynamic", model)
    trace.write(folder)
    dump(folder / "metrics.json", stats)
    with (folder / "calls.jsonl").open("x", encoding="utf8") as stream:
        for row in model.samples:
            print(json.dumps(row, ensure_ascii=False), file=stream, flush=True)
    print(stats)


def read_calls(folder):
    return [json.loads(line, object_pairs_hook=unique_fields)
            for line in (folder / "calls.jsonl").read_text(encoding="utf8").splitlines()]


def review(folder=EXPERIMENT):
    baseline = ROOT / "R03" / "dynamic"
    before, meta = verify_one(baseline, "R03", "dynamic")
    (path,) = folder.glob("*/trace.jsonl")
    saved = read_trace(path)
    model = Replay(name=meta["model_name"])
    model.device = meta["model_device"]
    model.separate_area = True
    model.calls = read_calls(folder)
    run, after = execute("R03", "dynamic", model)
    check(not model.calls and same_value(after, read_json(folder / "metrics.json")), "模型统计不符")
    check(run.index.keys() == saved.keys() and path.parent.name != meta["run_id"], "会话复用或记录错位")
    (old_path,) = baseline.glob("*/trace.jsonl")
    original = read_trace(old_path)
    check(original.keys() == saved.keys(), "基线与试验记录编号不匹配")
    for rid, rec in run.index.items():
        if rec["kind"] == "session":
            rec["data"]["run_id"] = path.parent.name
        elif rec["kind"] not in ("model_call", "message"):
            check(same_value(rec, original[rid]), f"调度或业务证据发生变化 {rid}")
        check(same_value(rec, saved[rid]), f"回放不一致 {rid}")
    calls = [row["data"] for row in run.index.values() if row["kind"] == "model_call"]
    differences = []
    for i, (a, b, call) in enumerate(zip(read_calls(baseline), read_calls(folder), calls, strict=True), 1):
        if a["payload"] != b["payload"]:
            check(call["role"] == "库存与履约" and call.get("numbered_stock"), "非库存调用发生变化")
            differences.append(i)
        else:
            check(same_value(a["reply"], b["reply"]), f"相同输入的输出发生变化 {i}")
    check(len(differences) == 3, "调度未覆盖三个库存回合")
    print("变化的请求序号", differences)
    for name, r in (("原提示", before), ("地区独立", after)):
        print(name, r["sequence"], r["turns"], "回合", r["complete_model_calls"], "/",
              r["model_calls"], "说明完整", r["total_tokens"], "Token")
    return before, after


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--local-model", type=Path)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    if a.local_model:
        if not a.out:
            p.error("请指定新目录")
        collect(a.local_model, a.out)
    review(a.out or EXPERIMENT)
