"""Check trace reachability and replay both model runs without network access."""
import json
from pathlib import Path

from .data import Catalog, same_value
from .joint import Meeting, ReplyTape, require

ROOT = Path(__file__).resolve().parents[1] / "evidence" / "trace-review"
CASES = {
    "stock": ("华东仓盘点发现商品 B 只剩下 40 件。", 40),
    "count": ("商品 B 刚刚盘点，只有 40 件。", 40),
    "decline": ("B 库存已降为 40 件。", 40),
    "floor": ("B 库存已降为 32 件。", 32),
    "withdraw": ("商品 B 只剩 40 件，别用这个数字。", None),
    "south": ("华南仓盘点发现商品 B 只剩下 40 件。", None),
    "mixed": ("商品 B 只剩 40 件，商品 A 的单件利润为 21 元。", 40),
}


def inspect(cat, key, tape, current):
    tag, strategy, left = key
    msg, n = CASES[tag]
    initial, review, choose = ((7, 2 + int(tag == "mixed"), 2)
                               if strategy == "dynamic" else (9, 3, 3))
    expected = 100 if n is None else None if left < review + choose else max(0, n-32)
    p = tape["parent"]
    require(p["strategy"] == strategy and p["budget"] == initial + left, "调度设置不同")
    require(tape["history"][0]["event"] == dict(kind="conditions", value=dict(
        quantity=400, held_sku="B", hold=32)), "初始条件不同")
    require(tape["history"][1]["event"] == dict(kind="message", value=msg), "消息不同")
    m = Meeting(cat, p)
    calls = []
    for i, turn in enumerate(tape["history"]):
        require(turn["mode"] == "local-llm", "模型模式不一致")
        m.step(turn["event"], ReplyTape(None, turn))
        if i == 0:
            require(m.turns == initial and m.selected["units"]["B"] == 100, "初稿不同")
        calls.extend(turn["calls"])
    require(same_value(m.dump(), tape) and m.closed, "逐步回放不一致")
    records = tape["records"]
    final = records[-1]["data"]
    actual = final["plan"]["units"].get("B", 0) if final["approved"] else None
    require(expected == actual and tape["turns"] <= p["budget"], "确认结果或回合数错误")
    if final["approved"]:
        units = final["plan"]["units"]
        require(sum(units.values()) == 400 and units.get("E", 0) == 0, "活动数量或待核实商品错误")
    require(len(calls) == int(n is not None and left >= review and tag != "mixed"),
            "模型调用与核查路径不同")
    require(all(not c.get("failed") and c["reply"].strip() == str(n) and
                c["inputs"] > 0 and c["outputs"] > 0 for c in calls), "模型摘录或用量错误")
    seen = set()
    for row in records:
        require(row["id"] not in seen and set(row["refs"]) <= seen, "引用缺失或重复")
        seen.add(row["id"])
    reachable = {tape["conclusion"]}
    for row in reversed(records):
        if row["id"] in reachable:
            reachable.update(row["refs"])
    message = next(r for r in records if r["kind"] == "input" and r["data"]["kind"] == "message")
    handling = [r for r in records if r["kind"] in ("review_limit", "review_deferred")
                or (r["kind"] == "message" and r["seq"] > message["seq"])]
    linked = message["id"] in reachable and any(r["id"] in reachable for r in handling)
    governed = "rules" in reachable
    if current:
        require(linked and governed, "无法从结论定位处置与规则")
        if n is None:
            require(any((r["data"].get("value") or {}).get("status") == "not_applied"
                        for r in handling if r["kind"] == "message"), "未标明排除决定")
    return dict(tag=tag, strategy=strategy, remaining=left, budget=p["budget"],
                actual=actual, expected=expected, linked=linked, rules=governed,
                turns=m.turns, calls=len(calls), inputs=sum(c["inputs"] for c in calls),
                outputs=sum(c["outputs"] for c in calls), source=message["id"],
                handling=handling[0]["id"], final=tape["conclusion"])


def collect(root=ROOT):
    cat = Catalog()
    rows = []
    for version in ("before", "after"):
        with (root / (version + ".jsonl")).open(encoding="utf8") as f:
            raw = [json.loads(line) for line in f]
        keys = [(tag, st, i) for tag in CASES for st in ("dynamic", "round-robin") for i in range(7)]
        for key, tape in zip(keys, raw, strict=True):
            row = inspect(cat, key, tape, version == "after")
            rows.append(dict(version=version, **row))
    return rows


def main():
    rows = collect()
    expected = json.loads((ROOT / "results.json").read_text("utf8"))
    require(same_value(expected, rows), "计算结果与逐例表不同")
    for version in ("before", "after"):
        group = [r for r in rows if r["version"] == version]
        print(version, "消息与处理可追溯", sum(r["linked"] for r in group),
              "规则可追溯", sum(r["rules"] for r in group), "总数", len(group))
    for st in ("dynamic", "round-robin"):
        group = [r for r in rows if r["version"] == "after" and r["strategy"] == st and 9 <= r["budget"] <= 13]
        print(st, "相同上限下确认", sum(r["actual"] is not None for r in group),
              "/", len(group), "模型调用", sum(r["calls"] for r in group),
              "Token", sum(r["inputs"] + r["outputs"] for r in group))


if __name__ == "__main__":
    main()
