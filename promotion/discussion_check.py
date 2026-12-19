"""Paired, deterministic discussion probes. Quantities in pieces, money in cents."""
import argparse
from collections import Counter
import json
from pathlib import Path

from .data import Catalog
from .engine import Session
from .model import Model


# (text, expected complete list of resolutions, needs clarification)
CASES = {
    "D01": ("A 有300件，C 限量200件", [
        ("A", "stock", 300, 300, "verified"), ("C", "quantity", 200, 110, "rejected")], False),
    "D02": ("A 有300件，B 有210件，限量250件", [
        ("A", "stock", 300, 300, "verified"), ("B", "stock", 210, 210, "verified")], True),
    "D03": ("A 有300件，不能卖200件", [("A", "stock", 300, 300, "verified")], True),
    "D04": ("华南 A 有120件", [], True),
    "D05": ("A 有300件，B 单件利润为21元，C 限量200件", [
        ("A", "stock", 300, 300, "verified"), ("B", "margin", 2100, 3600, "rejected"),
        ("C", "quantity", 200, 110, "rejected")], False),
    "D06": ("B 单件利润36.01元", [("B", "margin", 3601, 3600, "rejected")], False),
    "D07": ("A 有300件，A 有500件", [
        ("A", "stock", 300, 300, "verified"), ("A", "stock", 500, 300, "rejected")], False),
    "D08": ("E 有999件", [("E", "stock", 999, None, "pending")], False),
    "D09": ("A 有500件，活动可以卖400件。", [
        ("A", "stock", 500, 300, "rejected"), ("A", "quantity", 400, 300, "rejected")], False),
    "D10": ("A 有300件，X 可以卖200件", [("A", "stock", 300, 300, "verified")], True),
    "D11": ("A 库存为300件，B 单件利润36元", [
        ("A", "stock", 300, 300, "verified"), ("B", "margin", 3600, 3600, "verified")], False),
    "D12": ("A 有300件，限量0件", [("A", "stock", 300, 300, "verified")], True),
}


def probe(key, strategy, model):
    text, expected, needs_review = CASES[key]
    catalog = Catalog()
    session = Session(catalog, catalog.defaults, model, strategy, 12)
    session.start()
    session.apply_event({"type": "message", "message": text})
    final = session.finish()
    records = session.trace.records
    decisions = [r["data"] for r in records if r["kind"] == "resolution"]
    actual = [tuple(d[k] for k in ("sku", "metric", "claimed", "verified", "status"))
              for d in decisions if "metric" in d]
    clarification = [d for d in decisions if d.get("reason") == "clarification_required"]
    passed = (Counter(actual) == Counter(expected) and bool(clarification) == needs_review
              and (final["sku"], final["quantity"], final["margin"]) == ("A", 200, 2100))
    result = dict(case=key, strategy=strategy, message=text, expected=expected, actual=actual,
                  needs_review=needs_review, clarification=clarification, passed=passed,
                  turns=session.turn, final=[final["sku"], final["quantity"], final["margin"]])
    return session, result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--local-model", type=Path)
    args = parser.parse_args()
    model = Model.from_env(not args.local_model, args.local_model)
    args.output.mkdir(parents=True, exist_ok=False)
    with (args.output / "checks.jsonl").open("x", encoding="utf-8") as f:
        for key in (["D05"] if args.local_model else CASES):
            for strategy in (["reuse"] if args.local_model else ["dynamic", "round-robin", "reuse"]):
                s, result = probe(key, strategy, model)
                if strategy == "reuse":
                    result["trace"] = s.trace.write(args.output).relative_to(args.output).as_posix()
                result.update(s.metrics())
                print(json.dumps(result, ensure_ascii=False), file=f)
                print(key, strategy, result["passed"], result["model_calls"], result["failed_model_calls"])


if __name__ == "__main__":
    main()
