"""Offline replay of two policies, two schedules, one fixed intervention sequence."""
from pathlib import Path

from .data import Catalog, read_json, same_value
from .joint import Meeting, ReplyTape

BASE = Path(__file__).resolve().parents[1] / "evidence/revisions"


def check(ok, why):
    if not ok:
        raise ValueError(why)


def replay(catalog, strategy, policy):
    run = read_json(BASE / f"v{policy}-{strategy}.json")
    parent = run["parent"]
    check(parent["strategy"] == strategy and parent["review_policy"] == policy, "版本或策略不一致")
    turns = run["history"]
    check(len(turns) == 12 and turns[-1]["event"]["kind"] == "finish", "干预序列不完整")
    conversation = Meeting(catalog, parent)
    for index, row in enumerate(turns):
        check(row["mode"] == "local-llm" and row["name"] == "qwen2.5-0.5b-instruct", "模型配置不同")
        before = conversation.turns
        conversation.step(row["event"], ReplyTape(None, row))
        if policy != 8 or index in (0, 11):
            continue
        records = run["records"][turns[index-1]["upto"]:row["upto"]]
        memo, = [x["data"] for x in records if x["kind"] == "extraction"]
        if index in (2,3,4,8):
            check(not memo["claims"] and memo["unclear"] and not row["calls"], "待澄清内容触发了核查")
            check(conversation.turns == before, "待澄清消息消耗了调度回合")
        if index in (1,10):
            check(len(row["calls"]) == 2 and memo["model"]["agrees"], "数字摘录与原文不符")
        outcomes = [x["data"]["value"] for x in records if x["kind"] == "message"
                    and isinstance(x["data"].get("value"), dict) and "verified" in x["data"]["value"]]
        checks = {
            1: [("B", "stock", 100, 178, "拒绝"), ("B", "quantity", 200, 178, "拒绝")],
            5: [("A", "stock", 300, 300, "通过")],
            6: [("B", "stock", 178, 178, "通过")],
            7: [("A", "stock", 310, 300, "拒绝")],
            9: [("A", "stock", 300, 300, "通过")],
        }
        got = [(v["sku"],v["metric"],v["claimed"],v["verified"],v["status"]) for v in outcomes]
        check(got == checks.get(1 if index == 10 else index, []), f"消息 {index} 的处置结果异常")
    check(run["closed"] and same_value(run, conversation.dump()), "记录不能重放")
    check(run["selected"]["units"] == {"A":190, "B":100, "C":110}, "配货结果异常")
    calls = [c for t in turns for c in t["calls"]]
    print(strategy, policy, run["turns"], len(calls), sum(x["inputs"] for x in calls),
          sum(x["outputs"] for x in calls))
    return run


def main():
    catalog = Catalog()
    print("调度 版本 总回合 数字摘录调用 输入Token 输出Token")
    events = None
    for strategy in ("dynamic", "round-robin"):
        before, after = [replay(catalog, strategy, v) for v in (7,8)]
        check(same_value(dict(before["parent"], review_policy=8), after["parent"]), "初始快照不同")
        check(same_value(before["selected"], after["selected"]), "最终方案不同")
        for result in (before, after):
            current = [r["event"] for r in result["history"]]
            if events is None:
                events = current
            check(same_value(events, current), "测试输入不一致")
    print("四场讨论的输入一致，逐步重放与配货核对通过")


if __name__ == "__main__":
    main()
