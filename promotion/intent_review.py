"""Measure preference classification separately from inventory and pricing."""

import argparse
import gzip
import json
from copy import deepcopy
from pathlib import Path

from .data import Catalog, read_json, same_value, unique_fields
from .joint import Meeting, ReplyTape, make_parent, require
from .joint_check import ROOT
from .model import Model


CASES = (
    ("希望这批货匀着卖", "balance"),
    ("希望净剩多一点", "profit"),
    ("折扣投入能少则少", "saving"),
    ("尽量把补贴开支压低", "saving"),
    ("利润优先", "profit"),
    ("想让这几款商品都摊开卖", "balance"),
)
ARCHIVE = ROOT.parent / "intent-review" / "records.jsonl.gz"


def events(text, goal):
    start = dict(quantity=400, slots=3, preference=text, coupon=2000, extra=1000,
                 budget=900000, held_sku="B", hold=32, floor=1500)
    for terms in (start, dict(budget=885000), dict(hold=121), dict(quantity=390), dict(budget=900000)):
        yield dict(kind="conditions", value=terms)
    yield dict(kind="choose", value=goal)
    yield dict(kind="finish")


def run(cat, parent, inputs, refresh, model, recorded=None):
    meeting = Meeting(cat, parent)
    results = []
    if recorded:
        require(same_value(parent, recorded["parent"]), "单品来源或组合条件不符")
    for i, event in enumerate(inputs):
        if refresh:
            meeting.preference_source = None
        turn = recorded["history"][i] if recorded else None
        meeting.step(event, ReplyTape(model, turn))
        dispatch = [(r["data"]["role"], r["data"]["action"], r["data"]["turn"])
                    for r in meeting.trace.records if r["kind"] == "dispatch"]
        results.append(deepcopy((meeting.goal, meeting.issue, meeting.options, meeting.selected,
                                 meeting.turns, dispatch, meeting.closed, meeting.req)))
    actual = meeting.dump()
    if recorded:
        require(same_value(actual, recorded), "逐步复算未能重建原始记录")
    require(meeting.closed and meeting.trace.records[-1]["data"]["approved"], "未按约定确认")
    return actual, results


def compare(model=None, saved=None, write=None):
    cat = Catalog()
    for strategy in ("dynamic", "round-robin"):
        view = read_json(ROOT / f"{strategy}-parent.json")
        parent = make_parent(view, view["records"][-1]["id"], strategy, 100)
        parent.update(review_policy=63, capacity_version=1, confirmed_only=5, comparison_version=1,
                      allocation_check=1, trace_version=1, coordination_version=1, dispute_version=3)
        costs = [0, 0, 0, 0]
        for text, goal in CASES:
            inputs = list(events(text, goal))
            rules = Meeting(cat, parent)
            rules.step(inputs[0], ReplyTape(Model()))
            reference = None
            for refresh in (True, False):
                record = json.loads(next(saved), object_pairs_hook=unique_fields) if saved else None
                log, steps = run(cat, parent, inputs, refresh, model, record)
                if write:
                    write.write(json.dumps(log, ensure_ascii=False, separators=(",", ":")) + "\n")
                history = log["history"]
                calls = [c for row in history for c in row["calls"]]
                require(calls and not any(c.get("failed") for c in calls), "存在失败的模型请求")
                require(all(s[0] == goal and s[3] == s[2][goal] for s in steps), "未识别指定目标")
                expected = "suggestion" if rules.goal is None else "agreement"
                require(rules.goal in (goal, None) and all(s[1] == expected for s in steps[:5]),
                        "模型建议和规则判断不符")
                actions = {"balance": ("inventory", "逐款撤掉库存，检查替代分配"),
                           "profit": ("pricing", "核算利润方案的机会成本"),
                           "saving": ("pricing", "与利润方案比较支出")}
                require(actions[goal] in [d[:2] for d in steps[0][5]], "未调度相应角色复核")
                if rules.goal is None:
                    require(rules.selected is None, "未给出偏好时规则已选定方案")
                require(all(not s[6] for s in steps[:-1]) and steps[5][1] == "manual",
                        "未按用户的选择提交方案")
                if refresh:
                    reference = steps
                    require(all(t["calls"] for t in history[:5]), "对照组有缺失请求")
                else:
                    require(reference == steps, "目标、分配或调度回合有差异")
                    require(all(t.get("preference_source", {}).get("turn") == 1 and not t["calls"]
                                for t in history[1:5]), "未正确引用同一讨论中的首次分类")
                tokens = sum(c["inputs"] + c["outputs"] for c in calls)
                k = 0 if refresh else 2
                costs[k] += len(calls)
                costs[k + 1] += tokens
                print(strategy, text, "每次分类" if refresh else "复用", len(calls), tokens,
                      "仅规则", rules.goal, "模型参与", steps[0][:2])
        print(strategy, "每次分类和复用时的请求次数、Token", *costs)
        if saved:
            require(costs == [40, 5325, 8, 1065], "归档模型用量与报告不符")
    if saved:
        require(next(saved, None) is None, "存在未核对的记录")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--local-model", type=Path)
    args = parser.parse_args()
    if args.local_model:
        compare(model=Model.from_env(local_model=args.local_model))
    else:
        with gzip.open(ARCHIVE, "rt", encoding="utf8") as records:
            compare(saved=records)


if __name__ == "__main__":
    main()
