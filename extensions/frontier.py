"""The same intervention stream at each cap; never score an unapplied change as success."""
import csv
from collections import Counter
from .factor import MODES, TrialSession, CASES_TESTED, execute, ROOT, check
from promotion.audit import replay_chat
from promotion.model import Model
from promotion.data import Catalog, read_json, same_value
from dataclasses import asdict
from .scale import verify
from promotion.scenarios import Case, UP, DOWN, EAST, SOUTH, update, message

# Additional cases: new prices, repeated claims, affected and unaffected evidence.

EXTRA = {
    "P01": Case("新券额不可沿用旧金额", (UP, update(coupon=2001, min_margin=2100)), "BB"),
    "P02": Case("限量改变与改回", (update(quantity=301), update(quantity=200)), "-A"),
    "P03": Case("先调底线再恢复旧券", (update(coupon=3500, min_margin=2200), DOWN), "-B"),
    "P04": Case("两地交替", (SOUTH, EAST, SOUTH), "-A-"),
    "P05": Case("库存纠偏后改券", (message("A有500件"), UP), "AB"),
    "P06": Case("库存纠偏后换区改回", (message("A有500件"), SOUTH, EAST), "A-A"),
    "P07": Case("更改利润要求后再次降券", (UP, update(min_margin=2101), DOWN), "B-B"),
    "P08": Case("不改变约束", (message("午饭吃什么"), DOWN), "AA"),
}
DESIGNS = {**CASES_TESTED, **EXTRA}


def verify_message(name, records):
    rows = [r["data"] for r in records if r["kind"] == "resolution"]
    if name == "P08":
        check(rows == [{"status": "pending", "reason": "no_supported_claim"}], "无关消息被误用")
        return
    expected = DESIGNS[name].resolutions
    if name in ("P05", "P06"):
        expected = (("A", "stock", 500, 300, "rejected"),)
    observed = [[r.get(k) for k in ("sku", "metric", "claimed", "verified", "status")] for r in rows]
    check(expected and same_value(observed, [list(x) for x in expected]), f"{name} 群聊处置不符")


def trial(key, mode, cap):
    case = DESIGNS[key]
    cat = Catalog()
    s = TrialSession(cat, cat.defaults, Model(), mode, cap)
    s.start()
    raw, constraints = read_json(cat.path), asdict(cat.defaults)
    verify(s.artifacts["planner"].output, raw, constraints)
    sequence = ["A"]
    check(s.artifacts["planner"].output["sku"] == "A", "初稿错误")
    for event in case.events:
        forecast = (s.preview_update(event["changes"]) if event["type"] == "update"
                    else s.preview_message(event))
        if not forecast["fits"]:
            break
        start, cursor = s.turn, len(s.trace.records)
        s.apply_event(event)
        if event["type"] == "update":
            constraints.update(event["changes"])
        else:
            verify_message(key, s.trace.records[cursor:])
        verify(s.artifacts["planner"].output, raw, constraints)
        check(s.turn - start == forecast["turns"], "预估与实际不一致")
        sequence.append(s.artifacts["planner"].output["sku"] or "-")
    final = s.finish()
    verify(final, raw, constraints)
    replay_chat(s.trace.records, cat, finished=True)
    sequence = "".join(sequence)
    check(("A" + case.expected).startswith(sequence), f"{key} 选品异常 {sequence}")
    return dict(case=key, mode=mode, cap=cap, turns=s.turn, actions=s.metrics()["role_actions"],
                sequence=sequence, complete=int(sequence == "A" + case.expected))


def run():
    for case in DESIGNS:
        for mode in MODES:
            trials = [trial(case, mode, cap) for cap in range(3, 16)]
            last = trials[-1]
            check(last["complete"], f"{case} 最大预算仍不能完成")
            if case in CASES_TESTED:
                _, stats = execute(case, mode, Model())
                check((last["actions"], last["turns"]) == (stats["role_actions"], stats["turns"]),
                      "离线和实验入口不一致")
            for result in trials:
                check(result["complete"] == (result["cap"] >= last["turns"]), "预算扫描出现异常")
                yield result


def verify_csv(path, rows):
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f, strict=True)
        check(next(reader, None) == list(rows[0]), "预算扫描列缺失、重复或错位")
        for i, (actual, expected) in enumerate(zip(reader, rows, strict=True), 2):
            check(actual == list(map(str, expected.values())), f"预算扫描第{i}行不一致")


def compare(rows):
    sets = [("primary", CASES_TESTED), ("extra", EXTRA), ("all", DESIGNS)]
    for label, keys in sets:
        print(label)
        for mode in MODES:
            part = [r for r in rows if r["case"] in keys and r["mode"] == mode]
            sums = Counter(r["cap"] for r in part if r["complete"])
            print(mode, sum(sums.values()), "/", len(part), "caps 3-15",
                  [sums[cap] for cap in range(3, 16)])


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--save", action="store_true")
    args = p.parse_args()
    path = ROOT / "budgets.csv"
    rows = list(run())
    if args.save:
        with path.open("x", encoding="utf8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    verify_csv(path, rows)
    compare(rows)
