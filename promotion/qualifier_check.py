"""Independently labelled synthetic messages and an offline replay of two local runs."""
from collections import Counter
from itertools import product
from pathlib import Path

from .claims import parse_message
from .data import Catalog, read_json, same_value
from .joint import Meeting, ReplyTape


def examples():
    labels = ("只剩", "只剩下", "仅剩", "还剩", "还有", "库存只有", "库存只剩", "实际可售只有",
              "仅有", "现货只剩", "可用库存还剩", "目前仅余", "只余", "就剩", "现在剩余", "库存为")
    for sku, pred, count in product("ABCDE", labels, ("100", "１００", "一百")):
        yield ("余量与拟售量", f"仓库反馈，{sku}{pred}{count}件，活动先放200件。",
               [(sku, "stock", 100), (sku, "quantity", 200)], 0)
    for name, tag, stop in product(("说法", "信息", "数据", "数字", "结论", "记录", "消息", "判断"),
                                   ("未经证实", "尚未得到证实", "均未经确认", "都只是猜测", "有待核实"),
                                   ("，", "。", "\n")):
        yield "限定整组", f"A有300件，利润21元{stop}以上{name}{tag}。", [], 2
    for source, sku in product(("听同事说", "听说", "据传", "听朋友讲", "有人说", "假如", "据说"), "ABCDE"):
        yield "假设或转述", f"{source}，{sku}只剩100件，活动先放200件。", [], 2
    for sku, region in product("ABCDE", ("华南", "华北", "西北", "东北", "西南")):
        yield "地区对照", f"{region}仓{sku}只剩100件，活动先放200件。", [], 2
    for sku, value in product("ABCDE", ("不只剩100件", "只剩100件吗？", "只有100元", "只剩100件左右", "只剩一百二件")):
        yield "否定疑问或歧义", sku + value, [], 1
    for sku, stop in product("ACDE", ("，", "。")):
        yield "局部限定", f"{sku}有300件，利润21元{stop}后者未核实。", [(sku, "stock", 300)], 1
        yield "局部限定", f"{sku}有300件，利润21元{stop}利润尚未确认。", [(sku, "stock", 300)], 1
        yield "局部限定", f"{sku}有300件，B有210件{stop}前者未经证实。", [("B", "stock", 210)], 1
        yield ("局部限定", f"B有210件。{sku}有300件，利润21元{stop}这两项都是猜测。",
               [("B", "stock", 210)], 2)
        yield ("明确确认", f"{sku}有300件，利润21元{stop}以上说法已证实。",
               [(sku, "stock", 300), (sku, "margin", 2100)], 0)


def matches(cat, policy, text, rows, pending):
    facts, held = parse_message(text, cat, "华东", policy=policy)
    return [(x["sku"], x["metric"], x["claimed"]) for x in facts] == rows and len(held) == pending


def replay(cat, strategy):
    path = Path(__file__).resolve().parents[1] / "evidence/qualifiers" / (strategy + ".json")
    run = read_json(path)
    assert run["parent"]["strategy"] == strategy and run["parent"]["review_policy"] == 7
    assert len(run["history"]) == 8
    meeting = Meeting(cat, run["parent"])
    for i, turn in enumerate(run["history"]):
        start = meeting.turns
        meeting.step(turn["event"], ReplyTape(None, turn))
        assert turn["mode"] == "local-llm" and turn["name"] == "qwen2.5-0.5b-instruct"
        if i in (0, 7):
            continue
        assert turn["event"]["kind"] == "message"
        rows = run["records"][run["history"][i-1]["upto"]:turn["upto"]]
        memo, = [r["data"] for r in rows if r["kind"] == "extraction"]
        results = [r["data"]["value"] for r in rows if r["kind"] == "message"
                   and isinstance(r["data"].get("value"), dict) and "verified" in r["data"]["value"]]
        if i <= 3:
            assert len(turn["calls"]) == 2 and memo["model"]["agrees"]
            assert [(x["sku"], x["metric"], x["claimed"], x["verified"], x["status"]) for x in results] == [
                ("B", "stock", 100, 178, "拒绝"), ("B", "quantity", 200, 178, "拒绝")]
            assert meeting.turns - start == (2 if strategy == "dynamic" else 3)
        else:
            assert not turn["calls"] and not results and not memo["claims"] and len(memo["unclear"]) == 2
            assert meeting.turns == start
    assert run["closed"] and run["selected"]["units"] == {"A": 190, "B": 100, "C": 110}
    assert same_value(meeting.dump(), run)
    print(strategy, "6 条消息、6 次数字摘录、定稿及完整记录复算通过")


def main():
    if not __debug__:
        raise SystemExit("请关闭 Python 的 -O 选项后复核")
    cat = Catalog()
    total, old, new = Counter(), Counter(), Counter()
    failed, regressions = [], []
    seen = set()
    for group, text, rows, held in examples():
        assert text not in seen
        seen.add(text)
        total[group] += 1
        a, b = (matches(cat, v, text, rows, held) for v in (6, 7))
        old[group] += int(a)
        new[group] += int(b)
        if not b:
            failed.append(text)
            if a:
                regressions.append(text)
    for key in total:
        print(key, old[key], new[key], total[key])
    print("合计", sum(old.values()), sum(new.values()), len(seen), "原通过后失败", len(regressions))
    assert not failed, failed[:5]
    for strategy in ("dynamic", "round-robin"):
        replay(cat, strategy)


if __name__ == "__main__":
    main()
