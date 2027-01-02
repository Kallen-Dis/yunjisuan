"""Recalculate outcome counts, answers and web checks from stored observations."""

import json
from pathlib import Path
from types import SimpleNamespace

from .compare import choose, inputs, report, views
from .followup import answer, classify, control

SUITES = ("questions", "blind", "stress", "validation", "final_set", "fresh")


def rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def check_web(root):
    before, after = [
        rows(root / f"web-{stage}" / "sessions.jsonl") for stage in ("before", "after")
    ]
    check(len(before) == len(after) == 8, "缺少网页对照记录")
    pairs = set()
    for a, b in zip(before, after, strict=True):
        key = b["size"], b["strategy"]
        check(
            all(
                a[k] == b[k]
                for k in (
                    "size",
                    "seed",
                    "strategy",
                    "initial",
                    "after_coupon",
                    "expected",
                )
            ),
            key,
        )
        check(key not in pairs and b["seed"] == 811, key)
        sku, stock = {
            5: ("B", 210),
            50: ("P00043", 201),
            500: ("P00327", 201),
            2000: ("P01126", 200),
        }[b["size"]]
        target = [
            ["stock", 500, stock, "rejected", sku],
            ["quantity", 400, stock, "rejected", sku],
        ]
        check(b["after_coupon"] == sku and b["expected"] == target, key)
        check(a["observed"] == (target if b["size"] == 5 else []), key)
        pairs.add(key)
        check(
            len(b["expected"]) == 2 and b["observed"] == b["expected"] and b["passed"],
            key,
        )
        check((a["observed"] == a["expected"]) == a["passed"], key)
        check(a["passed"] == (a["size"] == 5), key)
    check(
        pairs == {(k, s) for k in (5, 50, 500, 2000) for s in ("dynamic", "reuse")},
        "网页测试条件有误",
    )
    print(
        "web",
        sum(r["passed"] for r in before),
        sum(r["passed"] for r in after),
        len(pairs),
    )


def main():
    folder = Path(__file__).resolve().parent
    root = folder.parents[0] / "evidence/expanded"
    pair = views()
    check_web(root)
    seen = set()
    for name in SUITES:
        d = root / "paired" / name
        data = rows(d / "answers.jsonl")
        for i, ((expected, q), r) in enumerate(
            zip(inputs(folder / f"{name}.txt"), data, strict=True)
        ):
            v, sku = choose(pair, i)
            check(
                q not in seen
                and (q, expected, sku) == (r["text"], r["expected"], r["sku"]),
                q,
            )
            seen.add(q)

            def replay(texts, record=r):
                from .semantic import clean

                check(texts == [clean(record["text"])], "复算问句不符")
                return [{k: record[k] for k in ("scores", "matched", "label")}]

            router = SimpleNamespace(
                model=SimpleNamespace(name=r.get("model")), predict=replay
            )
            decision = classify(q, router)
            check(
                decision["role"] == r["role"]
                and decision["via"] == r["via"]
                and control(q) == r["rules"],
                q,
            )
            expected = dict(r["answer"])
            expected["text"] = expected["text"].replace("，距活动数量还差", "，还差").replace("件；单件利润", "件。单件利润")
            check(answer(v, sku, q, decision) == expected, q)
        s = report(data)
        check(s == json.loads((d / "summary.json").read_text(encoding="utf8")), name)
        print(
            name,
            s["prior"]["correct"],
            s["rules"]["correct"],
            s["role"]["correct"],
            len(data),
            s["model_calls"],
        )


if __name__ == "__main__":
    main()
