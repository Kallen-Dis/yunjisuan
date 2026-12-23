"""Paired test with identical questions, archived sessions and scope filters."""

import argparse
import json
from pathlib import Path
from time import perf_counter

from promotion.data import Catalog
from promotion.model import Model

from .followup import answer, classify, control
from .review import SOURCE, Review
from .semantic import EXAMPLES, LABELS, Router, clean, route


def metrics(records, field):
    return {
        "total": len(records),
        "correct": sum(x["expected"] == x[field] for x in records),
        "wrong_role": sum(x[field] not in ("clarify", x["expected"]) for x in records),
        "missed": sum(
            x[field] == "clarify" and x["expected"] != "clarify" for x in records
        ),
        "useful": sum(x[field] == x["expected"] != "clarify" for x in records),
    }


def inputs(path):
    seen = {clean(s).rstrip("?") for group in EXAMPLES.values() for s in group}
    for line in path.read_text(encoding="utf8").splitlines():
        role, q = line.split(maxsplit=1)
        key = clean(q).rstrip("?")
        if key in seen or role not in LABELS:
            raise ValueError(line)
        seen.add(key)
        yield role, q


def report(rows):
    result = {key: metrics(rows, key) for key in ("prior", "rules", "role")}
    for key in ("prior", "rules"):
        result[key]["gains"] = sum(r[key] != r["expected"] == r["role"] for r in rows)
        result[key]["regressions"] = sum(
            r[key] == r["expected"] != r["role"] for r in rows
        )
    result["model_calls"] = sum(r["via"] == "qwen" for r in rows)
    return result


def views():
    d = Path(__file__).resolve().parents[1] / "evidence/expanded/web-after/example"
    (path,) = (d / "archives").glob("*.json")
    return Review(Catalog(), SOURCE), Review(Catalog(d / "catalog.json"), path)


def choose(pair, i):
    return (pair[1], pair[1].result["sku"]) if i % 3 == 2 else (pair[0], "ABCDE"[i % 5])


def run(path, router, out):
    pair = views()
    rows = []
    out.mkdir(parents=True, exist_ok=False)
    with (out / "answers.jsonl").open("x", encoding="utf8") as f:
        for i, (expected, q) in enumerate(inputs(path)):
            v, sku = choose(pair, i)
            before = route(q, router)
            after = classify(q, router)
            if before["via"] in ("unavailable", "error") or after["via"] in (
                "unavailable",
                "error",
            ):
                raise ValueError(q)
            result = answer(v, sku, q, after)
            if (after["role"] != "clarify") != bool(result["refs"]):
                raise ValueError("回答与引用不符")
            row = dict(
                text=q,
                sku=sku,
                expected=expected,
                prior=before["role"],
                rules=control(q),
                answer=result,
                **after,
            )
            rows.append(row)
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            if after["role"] != expected:
                print(q, expected, after["role"], after.get("label"), flush=True)
    s = report(rows)
    (out / "summary.json").write_text(json.dumps(s, indent=2), encoding="utf8")
    print(path.name, s, flush=True)
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--local-model", required=True)
    ap.add_argument("suites", nargs="+", type=Path)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    t = perf_counter()
    router = Router(Model.from_env(local_model=args.local_model))
    print("启动秒数", round(perf_counter() - t, 2), flush=True)
    seen = set()
    fail = False
    for path in args.suites:
        for _, q in inputs(path):
            key = clean(q).rstrip("?")
            if key in seen:
                raise ValueError(q)
            seen.add(key)
        s = run(path, router, args.out / path.stem)
        fail |= bool(
            s["role"]["wrong_role"]
            or s["prior"]["regressions"]
            or s["role"]["correct"] < s["rules"]["correct"]
        )
    if fail:
        raise SystemExit("有错派、旧版回退或低于规则对照。保留记录供排查。")


if __name__ == "__main__":
    main()
