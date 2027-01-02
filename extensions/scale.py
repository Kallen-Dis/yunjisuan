"""Reproducible, offline scale experiment. All amounts are cents."""

import argparse
import csv
import json
import random
import tempfile
from dataclasses import asdict
from pathlib import Path
from time import perf_counter

from promotion.audit import audit
from promotion.data import FIXTURES, Catalog, read_json
from promotion.engine import Session
from promotion.model import Model
from promotion.scenarios import update
from promotion.trace import read_trace


def expanded(size, seed):
    data = read_json(FIXTURES / "catalog.json")
    if size == 5:
        return data
    if size < 10:
        raise ValueError("扩展样本至少10款")
    rng = random.Random(seed)
    data["dataset"] = f"EX-{size}-{seed}"
    for i in range(5, size):
        sku = f"P{i:05d}"
        cost = rng.randrange(100, 15000)
        fee = rng.randrange(0, 1500)
        gross = rng.choice(
            [3499, 3500, 3501, 4999, 5000, 5001, rng.randrange(-50, 8000)]
        )
        data["products"].append(
            {
                "sku": sku,
                "name": f"样品{i}",
                "price": cost + fee + gross,
                "cost": cost,
                "fee": fee,
            }
        )
        data["rules"]["priority"].append(sku)
        for area in data["rules"]["regions"]:
            if rng.random() < 0.12:
                continue
            qty = rng.choice([0, 199, 200, 201, 300, rng.randrange(1, 501)])
            data["stock"].append(
                {
                    "sku": sku,
                    "region": area,
                    "warehouse": area + "01",
                    "on_hand": qty + 10,
                    "reserved": 15 if qty == 0 else 5,
                    "safety": 5,
                }
            )
    rng.shuffle(data["rules"]["priority"])
    return data


def verify(actual, data, expected):
    """Independent oracle: do not call stock/price/selection helpers."""
    prices = {p["sku"]: p for p in data["products"]}
    available = {
        s["sku"]: max(0, s["on_hand"] - s["safety"] - s["reserved"])
        for s in data["stock"]
        if s["region"] == expected["region"]
    }
    accepted, unknown, usable = [], [], []

    def check(test, description):
        if not test:
            raise ValueError(f"{data['dataset']} {description} {expected}")

    check(actual["constraints"] == expected, "条件错误")
    check(
        [r["sku"] for r in actual["candidates"]] == data["rules"]["priority"],
        "商品遗漏或顺序不符",
    )
    for r in actual["candidates"]:
        key = r["sku"]
        item = prices[key]
        stock = available.get(key)
        paid = item["price"] - expected["coupon"]
        profit = paid - item["cost"] - item["fee"]
        reasons = []
        if stock is None:
            unknown.append(key)
            reasons.append("stock_pending")
        elif stock < expected["quantity"]:
            reasons.append("insufficient_stock")
        if paid < 1 or profit < expected["min_margin"]:
            reasons.append("pricing_ineligible")
        elif stock:
            usable.append((stock, key))
        check(
            (r["available"], r["margin"], r["reasons"]) == (stock, profit, reasons), key
        )
        if not reasons:
            accepted.append((key, stock, paid, profit))
    check(actual["pending_skus"] == unknown, "缺失库存处理")
    if accepted:
        check(
            actual["status"] == "ready"
            and actual["quantity"] == expected["quantity"]
            and tuple(actual[k] for k in ("sku", "available", "pay_price", "margin"))
            == accepted[0],
            "选品错误",
        )
    else:
        top = max(usable, key=lambda x: x[0], default=None)
        alt = (
            {"sku": top[1], "quantity": top[0], "requires_approval": True}
            if top
            else None
        )
        check(
            actual["status"] == "blocked"
            and actual["sku"] is None
            and actual["alternative"] == alt
            and actual["max_known_available"] == max(available.values(), default=None),
            "阻塞或备选错误",
        )


# Same changes in each pair. Exercise exact floors, region switches and reversions.
CHANGES = [
    {"coupon": 3500},
    {"coupon": 2000},
    {"min_margin": 1501},
    {"min_margin": 1500},
    {"region": "华南"},
    {"region": "华东"},
    {"quantity": 510},
    {"quantity": 200},
]


def run(data, path, strategy, keep=None):
    catalog = Catalog(path)
    s = Session(catalog, catalog.defaults, Model(), strategy, 32)
    expected = asdict(catalog.defaults)
    answers = []
    elapsed = 0
    for change in [{}, *CHANGES]:
        expected.update(change)
        t = perf_counter()
        if not change:
            s.start()
        else:
            s.apply_event(update(**change))
        elapsed += perf_counter() - t
        actual = s.artifacts["planner"].output
        verify(actual, data, expected)
        answers.append({k: v for k, v in actual.items() if k != "judgments"})
    t = perf_counter()
    s.finish()
    if strategy != "reuse":  # reuse validates in finish()
        audit(s.trace.records, catalog)
    elapsed += perf_counter() - t
    if keep:
        keep.mkdir(parents=True, exist_ok=True)
        (keep / "catalog.json").write_bytes(path.read_bytes())
        log = s.trace.write(keep)
        audit(list(read_trace(log).values()), Catalog(keep / "catalog.json"))
    counts = s.metrics()
    return answers, {
        "snapshot": catalog.dataset,
        "size": len(catalog.products),
        "strategy": strategy,
        "plans": len(answers),
        "candidate_checks": len(answers) * len(catalog.products),
        "blocked": sum(a["status"] == "blocked" for a in answers),
        "turns": s.turn,
        "actions": counts["role_actions"],
        "audit": "pass",
        "runtime_ms": round(elapsed * 1000, 1),
        "choices": " ".join(a["sku"] or "-" for a in answers),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--sizes", type=int, nargs="+", default=[5, 50, 500, 2000])
    ap.add_argument("--seeds", type=int, nargs="+", default=[271, 811, 1907])
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    with (
        tempfile.TemporaryDirectory() as tmp,
        (args.out / "scale.csv").open("w", newline="", encoding="utf8") as stream,
    ):
        writer = None
        for size in args.sizes:
            for seed in args.seeds[:1] if size == 5 else args.seeds:
                data = expanded(size, seed)
                path = Path(tmp) / "catalog.json"
                path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
                ref = None
                for strategy in ("dynamic", "reuse"):
                    keep = (
                        args.out / strategy
                        if size == 50 and seed == args.seeds[0]
                        else None
                    )
                    result, row = run(data, path, strategy, keep)
                    if ref is not None and result != ref:
                        raise ValueError("复用改变业务结果")
                    ref = result
                    if not writer:
                        writer = csv.DictWriter(stream, fieldnames=list(row))
                        writer.writeheader()
                    writer.writerow(row)
                    stream.flush()
                    print(
                        data["dataset"],
                        strategy,
                        row["actions"],
                        row["runtime_ms"],
                        flush=True,
                    )


if __name__ == "__main__":
    main()
