"""Paired stock, price and budget interventions through the workbench API."""
import argparse
import json
from pathlib import Path
from .joint import process
from .web import Catalog, Model, Workspace


def run(folder, model, strategy):
    w = Workspace(Catalog(), model, folder)
    source = w.create_chat(dict(strategy=strategy, max_turns=80))
    args = dict(session=source["id"], anchor=source["records"][-1]["id"],
                strategy=strategy, revision=0, budget=80)
    checks = {}

    def step(kind, value=None):
        event = dict(kind=kind)
        if value is not None:
            event["value"] = value
        result = process(w, dict(args, event=event))
        args["revision"] = result["revision"]
        return result

    start = step("conditions", dict(quantity=400, extra=1000, budget=899999,
                 held_sku="B", hold=32, slots=3, preference="总利润最高"))
    checks["initial"] = (start["selected"] or {}).get("units") == {"C":110,"B":99,"A":191}
    after = step("message", "华东仓商品 B 盘点后可售 47 件，A 单件利润 30 元，C 单件利润 50 元。")
    checks["stale_choice_removed"] = after["selected"] is None and after["stock_limits"]["B"]["free"] == 15
    rows = after["records"][start["history"][-1]["upto"]:]
    roles = [r["data"]["role"] for r in rows if r["kind"] == "dispatch" and r["data"]["active"]]
    facts = [r["data"]["value"] for r in rows if r["kind"] == "message" and isinstance(r["data"]["value"],dict)]
    checks["cross_review"] = roles == ["inventory","pricing","planner"] and any(
        r.get("stage")=="stock_offer" for r in facts)
    checks["price_corrections"] = {r["sku"]: r["verified"] for r in facts
                                   if r.get("metric") == "margin"} == {"A":2100,"C":3700}
    choice = step("choose", "profit")
    checks["replacement"] = choice["selected"]["units"] == {"A":275,"B":15,"C":110}
    short = step("conditions", dict(budget=799999, floor=1600, preference=""))
    checks["partial_reuse"] = (short["active"]["inventory"] == choice["active"]["inventory"]
                               and short["active"]["pricing"] != choice["active"]["pricing"])
    checks["one_cent_short"] = (not short["options"] and short["paths"][0]["increase"] == 1 and
                                short["records"][-1]["data"]["bounds"]["maximum"] == 399)
    restored = step("conditions", dict(budget=800000))
    checks["reuse_after_budget"] = restored["active"] == short["active"]
    revision = restored["records"][short["history"][-1]["upto"]:]
    draft = next(r["data"]["value"] for r in revision
                 if r["kind"] == "message" and r["data"]["role"] == "planner")
    checks["draft_uses_count"] = (draft["units"].get("B", 0) <= 15 and
                                 not any(r["kind"] == "dispatch" and r["data"]["active"]
                                         and r["data"]["role"] == "inventory" for r in revision))
    final_count = step("message", "华东仓反馈，商品 B 只剩 37 件。")
    checks["unaffected_plan"] = (final_count["stock_limits"]["B"]["free"] == 5 and
                                 final_count["selected"] == restored["selected"])
    end = step("finish")
    final = end["records"][-1]["data"]
    checks["final"] = (final["approved"] and final["plan"]["units"] == {"A":290,"C":110}
                       and final["plan"]["spend"] == 800000 and final["plan"]["profit"] == 1016000)
    checks["replay"] = process(w, args) == end
    calls = [c for h in end["history"] for c in h["calls"]]
    if model.mode == "local-llm":
        checks["inference"] = (bool(calls) and not any(c.get("failed") for c in calls)
                               and source["assessment"]["model_verified"])
    return dict(strategy=strategy, mode=model.mode, checks=checks, session=source["id"], turns=end["turns"],
                waits=sum(1 for r in end["records"] if r["kind"]=="dispatch" and not r["data"]["active"]),
                model_calls=len(calls), input_tokens=sum(c["inputs"] for c in calls),
                output_tokens=sum(c["outputs"] for c in calls), parent_metrics=source["metrics"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--local-model", type=Path)
    args = parser.parse_args()
    model = Model.from_env(not args.local_model, args.local_model)
    args.out.mkdir(parents=True, exist_ok=False)
    reports = []
    for strategy in ("dynamic", "round-robin"):
        row = run(args.out / strategy, model, strategy)
        reports.append(row)
        print(row, flush=True)
    (args.out/"results.json").write_text(json.dumps(reports, indent=2), encoding="utf8")
    if not all(all(r["checks"].values()) for r in reports):
        raise SystemExit("对照未通过，请查看 results.json。")


if __name__ == "__main__":
    main()
