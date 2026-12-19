"""Replay a blocked promotion, user approval and a later price change."""
import argparse
import json
from pathlib import Path

from .audit import audit, require
from .data import Catalog
from .engine import Session
from .model import Model


def exercise(model):
    catalog = Catalog()
    initial = catalog.defaults.update({"region": "华南"}, catalog.regions)
    s = Session(catalog, initial, model, "reuse", 12)
    s.start()
    steps = []

    def checkpoint(label, expected, roles):
        plan = s.artifacts["planner"]
        output = plan.output
        reviews = output.get("limit_reviews", [])
        observed = (output["sku"], s.constraints.quantity, reviews[0]["status"] if reviews else None)
        require(observed == expected, label, str(observed))
        start = steps[-1]["turn"] if steps else 0
        actual = [r["data"]["role"] for r in s.trace.records
                  if r["kind"] == "dispatch" and r["data"]["turn"] > start]
        require(actual == roles, label, str(actual))
        steps.append(dict(step=label, plan=plan.id, turn=s.turn, roles=actual,
                          sku=observed[0], quantity=observed[1], review=observed[2]))

    checkpoint("初稿", (None, 200, None), ["inventory", "pricing", "planner"])
    s.apply_event({"type": "message", "message": "B 限量150件"})
    checkpoint("群聊提出限量", (None, 200, "different_limit"), ["inventory", "planner"])
    s.apply_event({"type": "approve_limit", "plan_id": s.artifacts["planner"].id,
                   "sku": "B", "quantity": 150})
    checkpoint("确认调整", ("B", 150, "matches_plan"), ["planner"])
    s.apply_event({"type": "update", "changes": {"coupon": 4101}, "message": "优惠券改为41.01元"})
    checkpoint("利润低于底线一分", (None, 150, "price_blocked"), ["pricing", "planner"])
    s.apply_event({"type": "update", "changes": {"coupon": 2000}, "message": "恢复20元券"})
    checkpoint("恢复原券额", ("B", 150, "matches_plan"), ["planner"])
    s.finish()
    audit(s.trace.records)
    return s, steps


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--local-model", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    session, steps = exercise(Model.from_env(not args.local_model, args.local_model))
    path = session.trace.write(args.output)
    result = dict(steps=steps, metrics=session.metrics(), trace=path.relative_to(args.output).as_posix())
    (args.output / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n",
                                               encoding="utf-8")
    print(result)


if __name__ == "__main__":
    main()
