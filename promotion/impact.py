"""Explain the latest completed change from recorded inputs, without new agent calls."""
import argparse
from itertools import combinations
import json
from pathlib import Path

from .audit import audit, require


FIELDS = ("region", "quantity", "coupon", "min_margin")


def inputs(index, plan):
    out = plan["data"]["output"]
    sources = index[out["judgments"]["selection"]]["refs"]
    stock, prices = (index[key]["data"]["output"]["rows"] for key in sources[:2])
    return out, stock, prices


def compare(index, previous, current):
    old, old_stock, old_prices = inputs(index, previous)
    new, new_stock, new_prices = inputs(index, current)
    before, after = old["constraints"], new["constraints"]
    changed = [k for k in FIELDS if before[k] != after[k]]
    priority = index["rules"]["data"]["value"]["priority"]
    # The catalog is fixed within a session. Recover each item's gross margin
    # and list price from the previous pricing artifact, not from the new winner.
    def simulate(fields):
        c = {k: after[k] if k in fields else before[k] for k in FIELDS}
        stock = new_stock if "region" in fields else old_stock
        delta = c["coupon"] - before["coupon"]
        for sku in priority:
            available, price = stock[sku]["available"], old_prices[sku]
            if (available is not None and available >= c["quantity"]
                    and price["pay_price"] - delta > 0 and price["margin"] - delta >= c["min_margin"]):
                return sku
        return None

    cases, minimal = [], []
    for n in range(len(changed) + 1):
        for group in combinations(changed, n):
            winner = simulate(group)
            cases.append(dict(fields=list(group), sku=winner))
            if (old["sku"] != new["sku"] and winner == new["sku"]
                    and not any(set(m).issubset(group) for m in minimal)):
                minimal.append(list(group))
    require(cases[0]["sku"] == old["sku"] and cases[-1]["sku"] == new["sku"],
            current["id"], "条件对照与实际选品不一致")
    previous_checks = old["judgments"].get("correction")
    comparisons = []
    # A past statement is a historical reference only. Never change its status
    # or turn it into an instruction under different conditions.
    for ref in index[previous_checks]["refs"] if previous_checks else ():
        item = index[ref]["data"]
        margin = item["metric"] == "margin"
        if ("coupon" if margin else "region") not in changed:
            continue
        row = (new_prices if margin else new_stock)[item["sku"]]
        comparisons.append(dict(resolution=ref, proof=row["fact_id"], sku=item["sku"],
                                metric=item["metric"], claimed=item["claimed"], was=item["verified"],
                                now=row["margin" if margin else "available"]))
    details = []
    for sku in dict.fromkeys([old["sku"], new["sku"]]):
        if sku is None:
            continue
        price, stock = new_prices[sku], new_stock[sku]
        details.append(dict(sku=sku, available=stock["available"], margin=price["margin"],
                            pay_price=price["pay_price"], stock=stock["fact_id"], price=price["fact_id"]))
    result = dict(previous=previous["id"], current=current["id"], before=before, after=after,
                  changed=changed, cases=cases, minimal=minimal, comparisons=comparisons, details=details)
    from .stock_alerts import bounded_offer
    from .brief import plan_limits
    for row, output, stock in ((previous, old, old_stock), (current, new, new_stock)):
        caps = plan_limits(index, row["id"], stock)
        if caps:
            prior = (r for r in index.values() if r["seq"] < row["seq"])
            offer = bounded_offer(output, prior, output["constraints"]["region"])
            result.setdefault("stock_checks", {})[row["id"]] = dict(
                limits=caps, alternative=offer.get("alternative"))
    return result


def latest_change(records):
    """Return no comparison when the current budget did not yield a fresh plan."""
    plans = []
    ready = False
    for row in records:
        data = row["data"]
        if row["kind"] == "invalidation" and data["role"] == "planner":
            ready = False
        if row["kind"] == "artifact" and data["role"] == "planner":
            ready = True
            plans.append(row)
    if not ready:
        return None
    for previous, current in reversed(list(zip(plans, plans[1:]))):
        if previous["data"]["output"]["constraints"] != current["data"]["output"]["constraints"]:
            return compare({r["id"]: r for r in records}, previous, current)
    return None


def main():
    parser = argparse.ArgumentParser(description="复核最后一次条件变化前后选品及最小变更组合")
    parser.add_argument("trace", type=Path)
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.trace.read_text(encoding="utf-8-sig").splitlines()]
    audit(rows)
    print(json.dumps(latest_change(rows), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
