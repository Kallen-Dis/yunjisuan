"""Exercise the negotiation boundary with identical messages in both schedulers."""
import json
from pathlib import Path
from .data import Catalog, same_value, read_json
from .linked_check import parent
from .joint import Meeting, ReplyTape, require
from .model import Model


def exercise(strategy, budget, message, *, check=True):
    m = Meeting(Catalog(), dict(parent(strategy), budget=budget))

    def act(kind, value=None):
        event = dict(kind=kind)
        if value is not None:
            event["value"] = value
        m.step(event, ReplyTape(Model(), stock_control=1))

    act("conditions", dict(quantity=400, held_sku="B", hold=32))
    first = m.turns
    rejection = None
    try:
        act("message", message)
    except ValueError as exc:
        if check:
            raise
        # An unsuccessful operation is not persisted by the web service.
        rejection = str(exc)
        m = Meeting(m.cat, m.parent)
        act("conditions", dict(quantity=400, held_sku="B", hold=32))
    if not m.closed and m.selected:
        act("finish")
    elif not m.closed:
        if m.turns + (2 if strategy == "dynamic" else 3) <= budget:
            act("choose", "profit")
            act("finish")
        else:
            act("stop")
    rec = m.dump()
    copy = Meeting(m.cat, m.parent)
    for step in rec["history"]:
        copy.step(step["event"], ReplyTape(None, step))
    require(same_value(copy.dump(), rec), "讨论回放与原记录不一致")
    final = rec["records"][-1]["data"]
    return dict(strategy=strategy, budget=budget, message=message, first=first,
                turns=m.turns, calls=sum(len(h["calls"]) for h in m.history),
                rejected=rejection, route=m.issue, approved=final["approved"],
                assigned=final["plan"]["units"].get("B", 0) if final["approved"] else None), rec


def collect(check=True):
    rows = []
    tapes = {}
    for st, first, review, choose in [("dynamic", 7, 2, 2), ("round-robin", 9, 3, 3)]:
        for extra in range(8):
            for key, msg in [
                ("short", "华东仓盘点发现商品 B 只剩下 40 件。"),
                ("mixed", "商品 B 只剩 40 件，商品 A 的单件利润为 21 元。"),
                ("withdrawn", "商品 B 只剩 40 件，别用这个数字。"),
                ("other", "华南仓盘点发现商品 B 只剩下 40 件。"),
            ]:
                row, rec = exercise(st, first + extra, msg, check=check)
                work = review + int(key == "mixed" and st == "dynamic")
                impact = key in ("short", "mixed")
                expected = (8 if extra >= work + choose else None) if impact else 100
                row.update(case=key, expected=expected, passed=row["assigned"] == expected)
                if check:
                    require(row["passed"] and row["first"] == first and row["turns"] <= row["budget"],
                            str(row))
                    if impact and extra < work:
                        guard = rec["records"][-2]
                        require(guard["kind"] == "review_limit" and guard["data"]["needed"] == work
                                and guard["data"]["remaining"] == extra and row["turns"] == first,
                                "回合不足时的处理不一致")
                rows.append(row)
                if key == "short" and extra in (0, review, review + choose):
                    tapes[f"{st}-{extra}.json"] = rec
    return rows, tapes


def main():
    path = Path(__file__).resolve().parents[1] / "evidence" / "turn-review"
    rows, tapes = collect()
    require(same_value(rows, read_json(path / "after.json")), "本版结果与存档不同")
    for file, rec in tapes.items():
        saved = read_json(path / file)
        original = Meeting(Catalog(), saved["parent"])
        for step in saved["history"]:
            original.step(step["event"], ReplyTape(None, step))
        require(same_value(original.dump(), saved), "旧版回放与存档不同")
        # A fresh message in an earlier meeting carries its own parser version.
        from .claims import CLAIM_POLICY
        for step in saved["history"]:
            if step["event"]["kind"] == "message" and saved["parent"]["review_policy"] != CLAIM_POLICY:
                step["review_policy"] = CLAIM_POLICY
        for record in saved["records"]:
            for report in record["data"].get("reports", []):
                if report.get("recount"):
                    report.setdefault("verified", True)
        require(same_value(rec, saved), "新版重跑与旧版逐步记录不同")
    before = read_json(path / "before.json")
    for old, new in zip(before, rows, strict=True):
        require(all(old[k] == new[k] for k in ("message", "strategy", "budget", "expected")),
                "两版输入不同")
    print("回合边界复验通过。共", len(rows), "组，上一版", sum(r["passed"] for r in before),
          "组符合预期，本版", sum(r["passed"] for r in rows), "组符合预期。")


if __name__ == "__main__":
    main()
