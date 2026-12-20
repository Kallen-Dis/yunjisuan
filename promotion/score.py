"""Score immutable paired traces against the predeclared scenario steps."""
import argparse
import csv
import json
from pathlib import Path

from .audit import audit, require
from .data import Catalog, same_value, unique_fields
from .engine import SESSION_STRATEGIES
from .evaluation import propagated_claim
from .scenarios import CASES, MODEL_CASES


def read(path):
    with path.open(encoding="utf-8-sig") as stream:
        return [json.loads(line, object_pairs_hook=unique_fields) for line in stream]


def score(record, rows):
    key = record["case"]
    case = CASES[key]
    plans = audit(rows)
    metadata, = (r["data"] for r in rows if r["kind"] == "session")
    require(metadata["strategy"] == record["strategy"] and metadata["max_turns"] == case.budget
            and metadata["run_id"] == Path(record["trace"]).parent.name
            and rows[-1]["id"] == record["final"], key, "日志和运行索引不匹配")
    index = {r["id"]: r for r in rows}
    final = rows[-1]["data"]
    events = [r["data"] for r in rows if r["kind"] == "event"]
    catalog = Catalog()
    c = catalog.defaults
    require(events[0]["constraints"] == vars(c) and len(events) == len(case.events) + 1, key, "初稿或干预数不符")
    for given, logged in zip(case.events, events[1:]):
        require(given["type"] == logged["type"], key, "事件类型不符")
        if given["type"] == "update":
            expected_delta = {k: v for k, v in given["changes"].items() if getattr(c, k) != v}
            require(logged["changes"] == expected_delta, key, "干预内容不符")
            c = c.update(given["changes"], catalog.regions)
        elif given["type"] == "message":
            require(given["message"] == logged["text"], key, "群聊消息不符")
        else:
            require(given["claims"] == logged["claims"], key, "结构化主张不符")
    # The planner may legitimately keep its prior output for an unrelated message.
    timeline = []
    current = "!"
    for r in rows:
        if r["kind"] == "event" and r["data"]["type"] != "initial":
            timeline.append(current)
        if r["kind"] == "invalidation" and r["data"]["role"] == "planner":
            current = "!"
        if r["id"] in plans:
            current = r["data"]["output"]["sku"] or "-"
    timeline.append(current)
    require(timeline[0] == "A", key, "初稿异常")
    observed = "".join(timeline[1:])
    handled = [r["data"] for r in rows if r["kind"] == "resolution" and "metric" in r["data"]]
    actual = tuple(tuple(r[k] for k in ("sku", "metric", "claimed", "verified", "status")) for r in handled)
    correction = final["judgments"].get("correction")
    active = [index[i]["data"] for i in index[correction]["refs"]] if correction else []
    propagated = propagated_claim(final, active)
    failures = []
    if observed != case.expected:
        failures.append(final["finish_reason"] if "!" in observed else "wrong_plan")
    if actual != case.resolutions:
        failures.append("wrong_resolution")
    if propagated:
        failures.append("rejected_value")
    calls = [r["data"] for r in rows if r["kind"] == "model_call"]
    dispatches = [r["data"] for r in rows if r["kind"] == "dispatch"]
    after = [d for d in dispatches if d["phase"] == "after_intervention"]
    first = next(((i, d["role"]) for i, d in enumerate(after, 1) if d["action"] != "no_work"), (None, None))
    observed_after = [record["turns_after_intervention"], record["turns_to_first_action"],
                      record["first_action_after_intervention"]]
    require(same_value(observed_after, [len(after), *first]), key, "干预后的调度统计不符")
    failed = sum(r["status"] == "failed" for r in calls)
    for r in calls:
        require(all(r[k] is None or (type(r[k]) is int and r[k] >= 0)
                    for k in ("input_tokens", "output_tokens")), key, "模型用量异常")
    complete = bool(calls) and all(r[k] is not None for r in calls for k in ("input_tokens", "output_tokens"))
    offline = metadata["model_mode"] == "offline"
    noops = sum(d["action"] == "no_work" for d in dispatches)
    require(len(calls) == (0 if offline else len(dispatches) - noops), key, "模型调用数与调度不符")
    usage = {k: sum(r[k] for r in calls) if complete else None for k in ("input_tokens", "output_tokens")}
    counts = dict(turns=len(dispatches), noop_turns=noops, model_calls=len(calls), **usage,
                  total_tokens=sum(usage.values()) if complete else None)
    require(same_value(record["successful_model_calls"], len(calls) - failed)
            and same_value(record["failed_model_calls"], failed)
            and same_value(record["role_actions"], len(dispatches) - noops), key, "调用记录汇总错误")
    require(all(same_value(record[k], v) for k, v in counts.items()), key, "成本汇总与日志不符")
    # Historical zero-fallback CSVs keep their schema. Never count missing usage as zero.
    if failed:
        counts.update(failed_model_calls=failed, usage_complete=complete)
    return dict(case=key, name=case.name, strategy=record["strategy"], mode=metadata["model_mode"],
                budget=case.budget, expected=case.expected, observed=observed,
                passed=not failures, failures="|".join(failures), audited_plans=len(plans),
                resolutions=len(handled), rejected=sum(r["status"] == "rejected" for r in handled),
                propagated=propagated if handled else None,
                restored=sum(r["kind"] == "reuse" for r in rows), **counts,
                final=record["final"], trace=record["trace"])


def collect(root, directories, selected=None):
    results, seen, models = [], set(), set()
    for directory in directories:
        folder = root / directory
        for record in read(folder / "runs.jsonl"):
            path = folder / record["trace"]
            rows = read(path)
            row = score(record, rows)
            if row["mode"] != "offline":
                meta = next(r["data"] for r in rows if r["kind"] == "session")
                models.add((meta["model_mode"], meta["model_name"], meta.get("model_device")))
            row["trace"] = path.relative_to(root).as_posix()
            pair = row["mode"], row["case"], row["strategy"]
            require(pair not in seen, pair, "重复运行")
            seen.add(pair)
            results.append(row)
    require(bool(results), "runs", "缺少运行记录")
    for mode in {row["mode"] for row in results}:
        cases = selected or (CASES if mode == "offline" else MODEL_CASES)
        expected = {(mode, k, s) for k in cases for s in SESSION_STRATEGIES}
        require(expected == {p for p in seen if p[0] == mode}, mode, "配对不完整")
    require(len(models) <= 1, "runs", "模型或设备不一致")
    require(bool(results), "runs", "没有运行记录")
    return sorted(results, key=lambda row: (row["mode"], row["case"], row["strategy"]))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("directories", nargs="+")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--cases", nargs="+", choices=CASES, help="核验指定案例的三种策略是否完整配对")
    args = parser.parse_args()
    if args.cases and len(set(args.cases)) != len(args.cases):
        parser.error("复测案例不能重复")
    rows = collect(args.root, args.directories, args.cases)
    if args.out:
        with args.out.open("x", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=dict.fromkeys(k for row in rows for k in row))
            writer.writeheader()
            for row in rows:
                if "failed_model_calls" in writer.fieldnames and row["mode"] != "offline":
                    row = dict({"failed_model_calls": 0, "usage_complete": True}, **row)
                writer.writerow(row)
    for mode in sorted({r["mode"] for r in rows}):
        for strategy in SESSION_STRATEGIES:
            group = [r for r in rows if r["strategy"] == strategy and r["mode"] == mode]
            print(mode, strategy, "业务通过", f'{sum(r["passed"] for r in group)}/{len(group)}',
                  {k: sum(r[k] for r in group) for k in ("turns", "restored", "model_calls")})
            if mode != "offline":
                total = sum(r["total_tokens"] for r in group) if all(
                    r["total_tokens"] is not None for r in group) else "用量缺失"
                print("Token", total, "模型回退", sum(r.get("failed_model_calls", 0) for r in group))
            for row in group:
                if not row["passed"]:
                    print(row["case"], row["observed"], row["failures"])


if __name__ == "__main__":
    main()
