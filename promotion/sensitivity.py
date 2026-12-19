"""Offline controls for budget effects and marginal contributions of reuse."""
import argparse
import csv
from pathlib import Path

from .audit import audit
from .engine import SESSION_STRATEGIES
from .model import Model
from .scenarios import CASES
from .trials import run


def measurements():
    for key in ("R01", "R02", "R03", "R05"):
        for budget in range(3, 11):
            for strategy in SESSION_STRATEGIES:
                yield measure(key, strategy, budget, None)
        for roles in ((), ("inventory",), ("pricing",), ("inventory", "pricing")):
            yield measure(key, "reuse", 15, roles)


def measure(key, strategy, budget, roles):
    session = run(CASES[key], strategy, Model(), budget, roles)
    plans = audit(session.trace.records)
    final = session.finish()
    steps = [session.trace.index[i]["data"]["output"]["sku"] or "-" for i in plans]
    completed = "".join(steps) == "A" + CASES[key].expected
    if not completed and final["finish_reason"] != "turn_budget_exhausted":
        raise ValueError(f"Unexpected result: {key} {strategy} {steps}")
    hits = [r["data"]["role"] for r in session.trace.records if r["kind"] == "reuse"]
    return dict(case=key, strategy=strategy, budget=budget,
                enabled="default" if roles is None else "+".join(roles) or "none",
                completed=completed, steps=">".join(steps), finish_reason=final["finish_reason"],
                turns=session.turn, role_actions=session.metrics()["role_actions"],
                restored="+".join(hits), final_sku=final["sku"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    rows = list(measurements())
    with args.path.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    print(len(rows), args.path)


if __name__ == "__main__":
    main()
