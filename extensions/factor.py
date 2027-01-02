"""Matched scheduling, historical evidence and threshold controls on SIM-001."""
import argparse
import json
from pathlib import Path

from promotion.audit import replay_chat
from promotion.data import Catalog, read_json, same_value, unique_fields
from promotion.engine import Session, trace_metrics
from promotion.grounding import assess_explanations
from promotion.model import Model
from promotion.scenarios import CASES, Case, UP, update
from promotion.trace import read_trace
from .mixed import capture

ROOT = Path(__file__).resolve().parents[1] / "evidence" / "factor"
MODES = ("round-robin", "dynamic", "rotation-history", "dynamic-history", "reuse")
CASES_TESTED = {
    "R03": CASES["R03"],
    "R05": CASES["R05"],
    "R08": CASES["R08"],
    "F01": Case("跨过一分钱边界后恢复", (
        UP, update(coupon=2000, min_margin=2101, quantity=211),
        update(min_margin=2100),
    ), "B-A"),
}


class TrialSession(Session):
    """Experiment policies. The command-line defaults remain unchanged."""
    supported = MODES


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def spec(key, mode):
    case = CASES_TESTED[key]
    return dict(case=key, strategy=mode, budget=15, events=list(case.events),
                winners="A" + case.expected, resolutions=[list(x) for x in case.resolutions])


def execute(key, mode, model):
    config = spec(key, mode)
    cat = Catalog()
    s = TrialSession(cat, cat.defaults, model, mode, max_turns=config["budget"])
    s.start()
    actual = [s.artifacts["planner"].output["sku"] or "-"]
    for event in config["events"]:
        estimate = (s.preview_update(event["changes"]) if event["type"] == "update"
                    else s.preview_message(event))
        start = s.turn
        s.apply_event(event)
        check(estimate["fits"] and s.turn - start == estimate["turns"], "回合预估不符")
        actual.append(s.artifacts["planner"].output["sku"] or "-")
    s.finish()
    records = s.trace.records
    replay_chat(records, cat, finished=True)
    rows = [r["data"] for r in records if r["kind"] == "resolution"]
    corrections = [[r[k] for k in ("sku", "metric", "claimed", "verified", "status")] for r in rows]
    check("".join(actual) == config["winners"] and corrections == config["resolutions"],
          f"{key} {mode} 业务结果错误 {actual} {corrections}")
    reuse = [r for r in records if r["kind"] == "reuse"]
    stats = dict(case=key, strategy=mode, sequence="".join(actual), checks=corrections,
                 history=[r["id"] for r in reuse],
                 rescreen=[r["id"] for r in reuse if r["data"].get("operation") == "rescreen"],
                 **trace_metrics(records), **assess_explanations(records, model.mode))
    return s.trace, stats


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def collect(out, weights):
    out.mkdir(parents=True, exist_ok=False)
    dump(out / "design.json", [spec(k, m) for k in CASES_TESTED for m in MODES])
    model = capture(weights)
    for j, key in enumerate(CASES_TESTED):
        for mode in MODES[j:] + MODES[:j]:
            model.samples.clear()
            trace, row = execute(key, mode, model)
            dest = out / key / mode
            trace.write(dest)
            dump(dest / "metrics.json", row)
            with (dest / "calls.jsonl").open("x", encoding="utf8") as f:
                for call in model.samples:
                    print(json.dumps(call, ensure_ascii=False), file=f)
            print(key, mode, row["sequence"], row["turns"], row["model_calls"],
                  row["total_tokens"], row["complete_model_calls"], flush=True)
    verify(out)


class Replay(Model):
    @property
    def mode(self):
        return "local-llm"

    def request(self, payload):
        check(self.calls, "缺少回复")
        call = self.calls.pop(0)
        check(same_value(payload, call["payload"]), "请求与原记录不一致")
        return call["reply"]


def verify_one(dest, key, mode):
    (path,) = dest.glob("*/trace.jsonl")
    saved = read_trace(path)
    state = replay_chat(list(saved.values()), Catalog(), finished=True)
    meta = state["session"]
    check(meta["run_id"] == path.parent.name and meta["model_mode"] == "local-llm",
          "模型或运行标识不匹配")
    model = Replay(name=meta["model_name"])
    model.device = meta["model_device"]
    model.calls = [json.loads(line, object_pairs_hook=unique_fields)
                   for line in (dest / "calls.jsonl").read_text(encoding="utf8").splitlines()]
    run, stats = execute(key, mode, model)
    check(not model.calls and run.index.keys() == saved.keys(), "调用或记录数量不符")
    for rid, record in run.index.items():
        if record["kind"] == "session":
            record["data"]["run_id"] = meta["run_id"]
        check(same_value(record, saved[rid]), f"{key}/{mode}/{rid} 回放不一致")
    check(same_value(stats, read_json(dest / "metrics.json")), "指标不一致")
    return stats, meta


def verify(root=ROOT, *, verbose=True):
    expected = [spec(k, m) for k in CASES_TESTED for m in MODES]
    check(same_value(read_json(root / "design.json"), expected), "实验预设不符")
    if verbose:
        print("策略  回合  空转  调用  输入Token  输出Token  总Token  完整说明  失败调用")
    identifiers, settings = set(), set()
    for mode in MODES:
        rows = []
        for key in CASES_TESTED:
            row, meta = verify_one(root / key / mode, key, mode)
            identifiers.add(meta["run_id"])
            settings.add((meta["model_name"], meta["model_device"], meta["max_turns"]))
            rows.append(row)
        if verbose:
            print(mode, *[sum(r[k] for r in rows) for k in (
                "turns", "noop_turns", "model_calls", "input_tokens", "output_tokens",
                "total_tokens", "complete_model_calls", "failed_model_calls")])
    check(len(identifiers) == len(expected) and len(settings) == 1, "实验重复或配置不一致")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--local-model", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.local_model:
        if not args.out:
            parser.error("实测需指定新的 --out 目录")
        collect(args.out, args.local_model)
    else:
        verify(args.out or ROOT)
