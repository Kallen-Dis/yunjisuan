"""Compare the same intervention sequences at tight and nonbinding turn limits."""
from dataclasses import asdict
from pathlib import Path
import csv

from promotion.audit import replay_chat
from promotion.data import Catalog, read_json
from promotion.model import Model
from .factor import MODES, TrialSession, check
from .paired import DESIGN
from .scale import verify


def exercise(mode, key, cap):
    case = DESIGN["cases"][key]
    cat = Catalog()
    data, wanted = read_json(cat.path), asdict(cat.defaults)
    chat = TrialSession(cat, cat.defaults, Model(), mode, cap)
    chat.start()
    output = chat.artifacts["planner"].output
    verify(output, data, wanted)
    path, stop, needed = output["sku"], None, 0
    for i, event in enumerate(case["events"], 1):
        initial, turns = len(chat.trace.records), chat.turn
        if event["type"] == "message":
            cost = chat.preview_message(event)
        elif event["type"] == "update":
            cost = chat.preview_update(event["changes"])
        else:
            cost = dict(turns=0, fits=True)
        check(initial == len(chat.trace.records) and chat.turn == turns, "预估改变会话")
        if not cost["fits"]:
            stop, needed = i, cost["turns"]
            check(turns + needed > cap, "错误拒绝")
            break
        chat.apply_event(event)
        wanted.update(event.get("changes", {}))
        check(chat.turn-turns == cost["turns"], "调度预估不符")
        output = chat.artifacts["planner"].output
        verify(output, data, wanted)
        path += output["sku"] or "-"
    check(path == case["sequence"][:len(path)] and chat.turn <= cap, "选品或回合错误")
    # Never confirm an earlier plan if a later user request did not fit.
    if stop is None:
        verify(chat.finish(), data, wanted)
    replay_chat(chat.trace.records, cat, finished=stop is None)
    return dict(case=key, strategy=mode, budget=cap, complete=int(stop is None),
                path=path, turns=chat.turn, refused_step=stop, needed=needed,
                remaining=cap-chat.turn, actions=chat.metrics()["role_actions"])


def sweep():
    budgets = (*range(3, 16), 24, 1000)
    rows = []
    for key in DESIGN["cases"]:
        for mode in MODES:
            group = [exercise(mode, key, cap) for cap in budgets]
            completed = [r for r in group if r["complete"]]
            minimum = completed[0]["budget"]
            check(minimum <= 15 and minimum == group[-1]["turns"], "紧预算与充足预算不一致")
            for row in group:
                check(bool(row["complete"]) == (row["budget"] >= minimum), "完成状态非单调")
                if row["complete"]:
                    check(all(row[k] == group[-1][k] for k in ("turns", "actions", "path")),
                          "额外回合改变了业务结果")
            print(key, mode, "最低回合", minimum, "有效动作", group[-1]["actions"], group[-1]["path"])
            rows.extend(group)
    return rows


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--csv", type=Path)
    args = p.parse_args()
    result = sweep()
    if args.csv:
        with args.csv.open("x", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(result[0]))
            writer.writeheader()
            writer.writerows(result)
    print("离线验证", len(result), "组，完整执行", sum(r["complete"] for r in result), "组，其余按预算停止。")
