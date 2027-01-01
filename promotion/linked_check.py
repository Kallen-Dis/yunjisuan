"""Recheck stock observations and replay the two scheduling strategies offline."""
from pathlib import Path

from .model import Model
from .data import Catalog, read_json, same_value
from .joint import Meeting, ReplyTape, make_parent, require
from .joint_check import ROOT, report_parent
from .review_cases import OBSERVATIONS, CONTROLS
from .stock_review import run, audit

HERE = Path(__file__).resolve().parents[1] / "evidence" / "linked"
STRATEGIES = ("dynamic", "round-robin")


def parent(strategy):
    src = read_json(ROOT / "dynamic-parent.json")
    p = make_parent(src, src["records"][-1]["id"], strategy, 80)
    p.update(review_policy=15, capacity_version=1)  # original model transcripts
    return p


def collect():
    cat = Catalog()
    rows = []
    for strategy in STRATEGIES:
        p = report_parent(read_json(ROOT / "current" / f"{strategy}-parent.json"), strategy, 80)
        for text in OBSERVATIONS + CONTROLS:
            # An explicit saleable quantity is now treated as a stock observation.
            changed = text in OBSERVATIONS or text == "商品 B 可售库存为 40 件。"
            records = run(cat, strategy, text)
            audit(records, cat)
            status = records[-1]["data"]["status"]
            m = Meeting(cat, p)
            m.step(dict(kind="conditions", value=dict(quantity=400, held_sku="B", hold=32)), ReplyTape(Model()))
            m.step(dict(kind="message", value=text), ReplyTape(Model()))
            paused = m.selected is None
            if paused:
                m.step(dict(kind="choose", value="profit"), ReplyTape(Model()))
            m.step(dict(kind="finish"), ReplyTape(Model()))
            units = m.selected["units"]
            rows.append(dict(strategy=strategy, text=text, changed=changed, status=status,
                             paused=paused, units=units,
                             single_ok=status == ("blocked" if changed else "ready"),
                             joint_ok=paused == changed and units["B"] == (8 if changed else 100)
                             and sum(units.values()) == 400))
    return rows


def variations():
    from .claims import parse_message
    cat = Catalog()
    positives = [
        "商品{s}刚刚清点完，只剩下{n}件。",
        "{s}的可售库存现为{n}件。",
        "仓库刚刚盘点，商品{s}还剩{n}件。",
        "{s}库存已降为{n}件。",
        "商品{s}刚刚盘点，只有{n}件。",
        "华东仓盘点发现商品{s}只剩下{n}件。",
    ]
    negatives = [
        "{s}的可售库存现为{n}件吗？",
        "华南仓盘点发现商品{s}只剩下{n}件。",
        "{s}库存已降到{n}件，请忽略这个数字。",
        "如果商品{s}只剩{n}件。",
        "商品{s}只剩{n}件，别用这个数字。",
    ]
    failures = []
    total = 0
    for sku in "ABCDE":
        for n in [0, 1, 31, 32, 33, 40, 199, 200, 210, 211]:
            for template in positives + negatives:
                text = template.format(s=sku, n=n)
                actual = []
                parse_message(text, cat, "华东", quantity=200, reports=actual)
                expected = [(sku, n, "华东")] if template in positives else []
                received = [(item["sku"], item["count"], item["region"]) for item in actual]
                if received != expected:
                    failures.append((text, expected, received))
                total += 1
    return total, failures


def current_rows(rows):
    """One row per input and strategy, in the order used in section 9.2."""
    return [
        [r["strategy"], r["text"], r["status"], "重选" if r["paused"] else "保留",
         *[str(r["units"].get(sku, 0)) for sku in "ABCD"]]
        for r in rows
    ]


def audit_table(rows):
    import csv

    with (HERE / "current.csv").open(encoding="utf-8-sig", newline="") as stream:
        require(list(csv.reader(stream))[1:] == current_rows(rows), "库存联动逐例结果不符")
    for strategy in STRATEGIES:
        group = [r for r in rows if r["strategy"] == strategy]
        changed = sum(r["paused"] for r in group)
        require(len(group) == 32 and changed == 17, "短缺与保留的数量不符")
        print(strategy, "触发短缺", changed, "保留原分配", len(group) - changed)


def main():
    total, failures = variations()
    require(not failures, f"库存解析不符 {failures[:3]}")
    print(total, "条商品和数量组合的解析结果符合预期。")
    rows = collect()
    audit_table(rows)
    stored = read_json(HERE / "after.json")
    old = read_json(HERE / "before.json")
    for a, archived, b in zip(old, stored, rows, strict=True):
        require(a["text"] == b["text"] and a["strategy"] == b["strategy"], "输入不同")
        if b["text"] == "商品 B 可售库存为 40 件。":
            require(archived["text"] == b["text"] and archived["strategy"] == b["strategy"]
                    and archived["status"] == "ready" and not archived["paused"]
                    and archived["units"]["B"] == 100 and not archived["changed"], "历史库存对照不符")
            require(b["single_ok"] and b["joint_ok"] and b["units"] == {"A":282,"B":8,"C":110}, b["text"])
            continue
        require(same_value(b, archived), b["text"])
        require(all(a[k] == b[k] for k in ("text", "strategy", "changed")), "两版输入不一致")
        require(b["single_ok"] and b["joint_ok"], b["text"])
    print("两版输入一致。当前版本通过", len(rows), "组单品与组合核查。")
    cat = Catalog()
    for strategy in STRATEGIES:
        turns = calls = tokens = 0
        for i, text in enumerate(OBSERVATIONS[:4] + [CONTROLS[0], CONTROLS[7]], 1):
            rec = read_json(HERE / f"{i}-{strategy}.json")
            m = Meeting(cat, parent(strategy))
            require(rec["history"][1]["event"] == dict(kind="message", value=text), "原始消息不一致")
            for h in rec["history"]:
                m.step(h["event"], ReplyTape(None, h))
            require(same_value(m.dump(), rec) and m.closed, "模型记录回放不一致")
            require(m.selected["units"]["B"] == (8 if i <= 4 else 100), "库存分配错误")
            used = [c for h in m.history for c in h["calls"]]
            require(len(used) == int(i <= 4), "模型调用次数异常")
            turns += m.turns
            calls += len(used)
            tokens += sum(c["inputs"] + c["outputs"] for c in used)
        print(strategy, "回放 6 次，角色轮次", turns, "模型调用", calls, "输入和输出合计", tokens, "Token")


if __name__ == "__main__":
    main()
