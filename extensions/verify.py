"""Check the submitted comparison against traces, model responses and paired records."""

import csv
import json
from pathlib import Path

from promotion.data import Catalog, same_value
from promotion.evaluation import load_cases, score_records
from promotion.trace import read_trace

from . import audit_results, budget, holdout, mixed, spot_replay
from .audit_results import check, rows
from .scale import CHANGES, expanded
from .test_model_scale import offline_report

ROOT = Path(__file__).resolve().parents[1] / "evidence/expanded"


def load(path):
    return json.loads(path.read_text(encoding="utf8"))


def csv_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def trials(folder):
    cases = load_cases()
    catalog = Catalog()
    out = {}
    for row, flat in zip(
        load(folder / "report.json"), csv_rows(folder / "report.csv"), strict=True
    ):
        key = row["case"], row["strategy"]
        check(key not in out and row["iteration"] == 1, key)
        check(row["trace"] == f"traces/{row['run_id']}/trace.jsonl", key)
        records = list(read_trace(folder / row["trace"]).values())
        scored = score_records(cases[key[0]], records, catalog)
        check(records[-1]["id"] == row["final_record"], key)
        check(
            next(x for x in records if x["kind"] == "session")["data"]["max_turns"]
            == 9,
            key,
        )
        check(
            scored["passed"]
            and scored["model_verified"]
            and scored["model_mode"] == "local-llm",
            key,
        )
        check(all(same_value(row[k], v) for k, v in scored.items()), key)
        expected = {
            k: "" if v is None or k == "failures" else str(v)
            for k, v in row.items()
            if k != "evidence_details"
        }
        check(flat == expected, (key, "CSV"))
        out[key] = {
            k: v for k, v in row.items() if k not in {"trace", "run_id", "elapsed_ms"}
        }
    check(
        set(out) == {(k, s) for k in cases for s in ("dynamic", "round-robin")}, folder
    )
    return out


def compare_runs(root):
    before = trials(root.parent / "scheduling/input-review/comparison")
    after = trials(root / "comparison")
    check(
        same_value(list(before.values()), list(after.values())),
        "四案例的复测结果出现变化",
    )
    for strategy in ("dynamic", "round-robin"):
        data = [v for k, v in after.items() if k[1] == strategy]
        stats = [
            sum(v[k] for v in data)
            for k in ("turns", "model_calls", "total_tokens", "evidence_valid")
        ]
        check(stats == [18 if strategy == "dynamic" else 21, 18, 4212, 13], strategy)
        print(strategy, "回合、调用、Token、有效证据", *stats)


def expected_choices(size, seed):
    """Rebuild the winners from the raw inputs, even when both CSVs agree."""
    raw = expanded(size, seed)
    params = raw["rules"]["defaults"].copy()
    stock = {
        (s["region"], s["sku"]): max(0, s["on_hand"] - s["reserved"] - s["safety"])
        for s in raw["stock"]
    }
    products = {row["sku"]: row for row in raw["products"]}
    winners = []
    for delta in [{}, *CHANGES]:
        params.update(delta)
        for sku in raw["rules"]["priority"]:
            item = products[sku]
            price = item["price"] - params["coupon"]
            if (
                price >= 1
                and price - item["fee"] - item["cost"] >= params["min_margin"]
                and stock.get((params["region"], sku), 0) >= params["quantity"]
            ):
                winners.append(sku)
                break
        else:
            winners.append("-")
    return winners


def verify_scale(path):
    data = csv_rows(path)
    results = {}
    for row in data:
        n = int(row["size"])
        choices = row["choices"].split()
        key = row["snapshot"], row["strategy"]
        check(key not in results and row["audit"] == "pass", key)
        check(
            len(choices) == int(row["plans"]) == 9
            and int(row["candidate_checks"]) == 9 * n,
            key,
        )
        check(choices.count("-") == int(row["blocked"]), key)
        check(
            int(row["turns"])
            == int(row["actions"])
            == (17 if row["strategy"] == "dynamic" else 13),
            key,
        )
        results[key] = (n, choices)
    datasets = {
        "SIM-001": 5,
        **{f"EX-{n}-{seed}": n for n in (50, 500, 2000) for seed in (271, 811, 1907)},
    }
    check(len(results) == 2 * len(datasets), path)
    for k, n in datasets.items():
        seed = 271 if n == 5 else int(k.split("-")[-1])
        expected = (n, expected_choices(n, seed))
        for strategy in ("dynamic", "reuse"):
            check(
                results.get((k, strategy)) == expected,
                (k, strategy, "独立复算选品不符"),
            )
    totals = [
        sum(int(v[k]) for v in data) for k in ("plans", "candidate_checks", "blocked")
    ]
    check(totals == [180, 137790, 22], totals)
    print("方案、候选行、阻塞", *totals)


def check_models(folder):
    current = spot_replay.check(folder / "after.jsonl")
    check(same_value(current, load(folder / "final-check.json")), "模型复核结果不符")
    stages = [
        load(folder / f)
        for f in ("old-check.json", "validation-only.json", "final-check.json")
    ]
    totals = [sum(x["verified"] for x in stage) for stage in stages]
    rejects = sum(len(x["rejected"]) for x in current)
    check(totals == [0, 11, 12] and rejects == 71, totals)
    sources = [rows(folder / f) for f in ("before.jsonl", "after.jsonl")]
    for old, new, a, b, c in zip(*sources, *stages, strict=True):
        for k in ("size", "sku", "role"):
            check(len({v[k] for v in (old, new, a, b, c)}) == 1, k)
        check(
            same_value(old["output"], new["output"]) and old["model"] == new["model"],
            old["sku"],
        )
        check(same_value(old["note"], a["note"]), old["sku"])
        for item in (old, new):
            usage = item["reply"]["usage"]
            check(
                [usage["prompt_tokens"], usage["completion_tokens"]]
                == [item["call"]["input_tokens"], item["call"]["output_tokens"]],
                item["sku"],
            )
    tokens = [
        [
            sum(x["reply"]["usage"][k] for x in data)
            for k in ("prompt_tokens", "completion_tokens")
        ]
        for data in sources
    ]
    check(tokens == [[1209, 540], [949, 289]], tokens)
    print("单款完整说明", *totals, "错误回复拦截", rejects, "Token", *map(sum, tokens))


def verify_holdout(folder):
    old = rows(folder / "holdout-before.jsonl")
    new = holdout.verify(folder / "holdout-after.jsonl")
    for a, b in zip(old, new, strict=True):
        for k in ("model", "sku", "region", "coupon", "role", "output"):
            check(same_value(a[k], b[k]), (k, b["sku"]))
        if a["role"] == "inventory":
            check(a["payload"] == b["payload"], a["sku"])
        check(
            not a["assessment"]["model_verified"] and b["assessment"]["model_verified"],
            b["sku"],
        )
    totals = [
        [
            sum(x["reply"]["usage"][k] for x in data)
            for k in ("prompt_tokens", "completion_tokens")
        ]
        for data in (old, new)
    ]
    check(totals == [[1209, 499], [940, 280]], totals)
    print("华南复测，业务产物一致，Token", *map(sum, totals))


def main():
    compare_runs(ROOT)
    verify_scale(ROOT / "scale/scale.csv")
    check_models(ROOT / "model")
    verify_holdout(ROOT / "model")
    interim, previous = mixed.inspect(ROOT / "mixed/prior", verbose=False)
    mixed_folder = ROOT / "mixed/final"
    current, latest = mixed.inspect(mixed_folder)
    replayed, counts = mixed.replay_responses(mixed_folder)
    check(
        (
            interim["complete_model_calls"],
            previous["model_calls"],
            previous["total_tokens"],
        )
        == (1, 8, 1827),
        "修改前混合群聊数据不符",
    )
    check(
        current == replayed
        and current["model_verified"]
        and latest == counts
        and (latest["model_calls"], latest["total_tokens"]) == (8, 1512),
        "混合群聊逐条复核不符",
    )
    check(offline_report() == load(ROOT / "model/offline.json"), "离线追问结果不符")
    audit_results.main()
    budget.verify(ROOT / "budget")
    version = ROOT / "budget/mixed"
    revised = mixed.inspect(version, verbose=False)
    check(revised == mixed.replay_responses(version), "新定价提示回放不符")
    check(
        revised[0]["model_verified"] and revised[1]["total_tokens"] == 1484,
        "新定价说明有误",
    )
    print(
        "新提示混合消息",
        revised[0]["complete_model_calls"],
        "次完整，Token",
        revised[1]["total_tokens"],
    )
    print("归档核验通过。以上为现有记录复核，未重新调用模型。")


if __name__ == "__main__":
    main()
