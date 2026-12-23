"""Single offline check for the optional evidence. Does not overwrite files or load model weights."""
from collections import Counter
from hashlib import sha256

from promotion.data import read_json, same_value
from . import factor, frontier, inventory_variant, refresh, stock_holdout, last_turn
from .factor import ROOT, MODES, CASES_TESTED, check

METRICS = ("turns", "noop_turns", "model_calls", "input_tokens", "output_tokens",
           "total_tokens", "complete_model_calls", "failed_model_calls")


def totals():
    rows = {(name, mode): read_json(ROOT / name / mode / "metrics.json")
            for name in CASES_TESTED for mode in MODES}
    for name in CASES_TESTED:
        control = rows[name, "dynamic"]
        for mode in MODES:
            item = rows[name, mode]
            check(all(same_value(item[k], control[k]) for k in ("sequence", "checks")),
                  f"{name} / {mode} 选品或群聊纠偏不同")
            check(item["turns"] == item["model_calls"] + item["noop_turns"]
                  and item["total_tokens"] == item["input_tokens"] + item["output_tokens"],
                  "调用或用量口径不一致")
    return {mode: {k: sum(rows[name, mode][k] for name in CASES_TESTED) for k in METRICS}
            for mode in MODES}


def check_budget():
    rows = list(frontier.run())
    frontier.verify_csv(ROOT / "budgets.csv", rows)
    result = {}
    for mode in MODES:
        counts = Counter(row["cap"] for row in rows if row["mode"] == mode and row["complete"])
        result[mode] = dict(completed=sum(counts.values()), at_seven=counts[7])
    return result


def check_replies(base=ROOT.parent):
    # A failed model reply may give the same fallback after the text is changed.
    # Keep the original raw requests/replies checkable as well as their effects.
    expected = read_json(base / "factor" / "replies.json")
    paths = [p for section in ("factor", "inventory-variant")
             for p in (base / section).rglob("*.jsonl") if p.name in ("calls.jsonl", "holdout.jsonl")]
    names = {p.relative_to(base).as_posix(): p for p in paths}
    check(expected.keys() == names.keys(), "归档请求文件清单不符")
    for name, path in names.items():
        content = path.read_bytes().replace(b"\r\n", b"\n")
        check(sha256(content).hexdigest() == expected[name], f"归档请求或回答有变化 {name}")
    print(f"原始请求与回复文件一致，共{len(names)}份")


def main():
    print("独立复算调度、业务结果及模型调用记录")
    check_replies()
    factor.verify(verbose=False)
    total = totals()
    budgets = check_budget()
    for mode in MODES:
        row = total[mode]
        n = budgets[mode]
        print(f"{mode}  {row['turns']} 回合，空转 {row['noop_turns']} 回合，"
              f"说明完整 {row['complete_model_calls']}/{row['model_calls']} 次，"
              f"{row['total_tokens']} Token。预算扫描 {n['completed']}/156，7 回合 {n['at_seven']}/12。")
    inventory_variant.review()
    stock_holdout.review()
    refresh.drill(refresh.ROOT)
    last_turn.sweep()
    print("补充对照复查完成。复查使用归档回复或离线工具，不产生新的模型推理。")


if __name__ == "__main__":
    main()
