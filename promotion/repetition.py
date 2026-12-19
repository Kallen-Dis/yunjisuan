"""Same two inventory reports, then a coupon change. SIM-001 expected A/A/B."""
import argparse
import json
from pathlib import Path

from .audit import audit
from .engine import SESSION_STRATEGIES
from .model import Model
from .scenarios import Case, message, update
from .trials import run


CASE = Case("重复库存误报后改券",
            (message("C 有500件"), message("商品C库存为500件"), update(coupon=3500)),
            "AAB", budget=8)


def measure(strategy, model, budget):
    s = run(CASE, strategy, model, budget)
    rows = s.trace.records
    audit(rows)
    final = s.finish()
    outcomes = []
    current = None
    for r in rows:
        data = r["data"]
        if r["kind"] == "event" and data["type"] != "initial":
            outcomes.append(current)
        if r["kind"] == "invalidation" and data["role"] == "planner":
            current = None
        if r["kind"] == "artifact" and data["role"] == "planner":
            current = data["output"]["sku"]
    outcomes.append(final["sku"])
    corrected = [r for r in rows if r["kind"] == "resolution" and r["data"].get("metric")]
    hits = sum(bool(ref) for r in rows for ref in r["data"].get("prior_checks", []))
    valid = len(corrected) + hits == 2 and all(
        (r["data"]["sku"], r["data"]["metric"], r["data"]["claimed"],
         r["data"]["verified"], r["data"]["status"]) == ("C", "stock", 500, 110, "rejected")
        for r in corrected)
    observed = "".join(x or "-" for x in outcomes[1:])
    passed = valid and observed == CASE.expected and final.get("margin") == 2100
    return s, dict(strategy=strategy, budget=budget, expected=CASE.expected, observed=observed,
                   passed=passed, reason=final["finish_reason"], repeats=hits, **s.metrics())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--local-model", type=Path)
    parser.add_argument("--strategies", choices=SESSION_STRATEGIES, nargs="+", default=SESSION_STRATEGIES)
    parser.add_argument("--budget", type=int, default=CASE.budget)
    args = parser.parse_args()
    if len(set(args.strategies)) != len(args.strategies):
        parser.error("调度策略不能重复")
    model = Model.from_env(not args.local_model, args.local_model)
    args.output.mkdir(parents=True, exist_ok=False)
    for strategy in args.strategies:
        session, result = measure(strategy, model, args.budget)
        result["trace"] = session.trace.write(args.output).relative_to(args.output).as_posix()
        with (args.output / "runs.jsonl").open("a", encoding="utf-8") as stream:
            print(json.dumps(result, ensure_ascii=False), file=stream)
        print(result, flush=True)


if __name__ == "__main__":
    main()
