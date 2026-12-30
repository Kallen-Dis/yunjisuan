"""Independent bounds for the current campaign (only B has an extra coupon).

Use raw warehouse and cost records, not the planner's rows or solver.
All prices, costs and bounds are integer cents.
"""
from itertools import combinations


def require(ok, reason):
    if not ok:
        raise ValueError("组合方案复核不一致，请重新核算。" + reason)


def inspect_allocation(cat, q, options, paths, *, counts=None, pending=(), recovery=None,
                       preference_version=None):
    counts = counts or {}
    capacity, margin = {}, {}
    for k in cat.priority:
        stock = cat.stock.get((k, q.region))
        if stock is None or k in pending:
            continue
        free = max(0, stock["on_hand"] - stock["safety"] - stock["reserved"])
        if k in counts:
            free = min(free, counts[k]["count"])
        if k == q.held_sku:
            free -= q.hold
        p = cat.products[k]
        net = p["price"] - q.coupon - (q.extra if k == "B" else 0)
        margin[k] = net - p["cost"] - p["fee"]
        if free > 0 and net > 0 and margin[k] >= q.floor:
            capacity[k] = free

    target = q.quantity
    base = target * q.coupon
    # For any target the least expensive mix uses as few B units as possible.
    others = sorted((v for k, v in capacity.items() if k != "B"), reverse=True)
    b = capacity.get("B", 0)

    def minimum_spend(slots):
        if sum(others[:slots]) >= target:
            return base
        need = target - sum(others[:slots-1])
        return base + need * q.extra if need <= b else None

    def affordable(units, budget, cost):
        return min(units, budget // cost) if cost else units

    direct = affordable(sum(others[:q.slots]), q.budget, q.coupon)
    regular = affordable(sum(others[:q.slots-1]), q.budget, q.coupon)
    with_b = regular + affordable(b, q.budget - regular * q.coupon, q.coupon + q.extra)
    maximum = min(target, max(direct, with_b))
    minimum = minimum_spend(q.slots)

    def check_plan(plan, slots, budget, quantity=target):
        units = plan["units"]
        require(0 < len(units) <= slots and
                all(type(n) is int and 0 < n <= capacity.get(k, 0) for k, n in units.items()),
                "商品可用量、款数或利润底线不符。")
        spend = quantity * q.coupon + units.get("B", 0) * q.extra
        require(sum(units.values()) == plan["quantity"] == quantity and
                spend == plan["spend"] <= budget and max(units.values()) == plan["peak"] and
                sum(margin[k] * n for k, n in units.items()) == plan["profit"],
                "分配件数、券费或预计利润不符。")

    result = dict(maximum=maximum, minimum_spend=minimum, base_spend=base,
                  capacity=capacity, pending=sorted(pending))
    if maximum < target:
        require(not options, "当前条件不足以完成目标。")
        if recovery is not None:
            require(paths == recovery["paths"] and recovery["maximum"] <= maximum,
                    "调整方案或可供上限不符。")
            if recovery["clarify"]:
                require(not paths and not recovery["alternative"], "请先核实附加条件。")
                return dict(result, clarify=True)
            smaller = recovery["alternative"]
            if smaller:
                check_plan(smaller, q.slots, q.budget, recovery["maximum"])
            else:
                require(recovery["maximum"] == 0, "未提供可行的缩量方案。")
            from .portfolio import PREFERENCE_VERSION, assortment_warning
            from dataclasses import replace
            if preference_version is None:
                preference_version = PREFERENCE_VERSION
            for p in paths:
                slots, budget = p["slots"], q.budget + p["increase"]
                check_plan(p["plan"], slots, budget)
                lower = minimum_spend(slots)
                require(q.slots <= slots <= len(cat.priority) and lower is not None
                        and lower <= p["plan"]["spend"] and not assortment_warning(
                            q.preference, p["plan"], terms=replace(q, budget=budget, slots=slots),
                            budget=budget, version=preference_version), "调整方案违反活动限制。")
            first = paths[0] if paths and paths[0]["slots"] == q.slots else None
            return dict(result, restricted=True, maximum=recovery["maximum"],
                        minimum_spend=first["plan"]["spend"] if first else None,
                        minimum_budget=q.budget + first["increase"] if first else None)
        # Check that no smaller change in slots or budget was overlooked.
        expected = []
        for slots in range(q.slots, len(cat.priority) + 1):
            cost = minimum_spend(slots)
            if cost is not None:
                increase = max(0, cost - q.budget)
                if not expected or increase < expected[-1][1]:
                    expected.append((slots, increase, cost))
        require(expected == [(p["slots"], p["increase"], p["plan"]["spend"]) for p in paths],
                "恢复原目标所需的款数或最低券费不符。")
        for p in paths:
            check_plan(p["plan"], p["slots"], q.budget + p["increase"])
        return result

    require(not paths and set(options) == {"profit", "saving", "balance"}, "缺少可行方案。")
    for plan in options.values():
        check_plan(plan, q.slots, q.budget)
    require(options["saving"]["spend"] == minimum, "还有券费更低的方案。")
    usable = capacity.copy()
    if q.extra and b:
        usable["B"] = min(b, (q.budget - base) // q.extra)
    peak = options["balance"]["peak"]
    require(sum(sorted((min(n, peak - 1) for n in usable.values()), reverse=True)[:q.slots])
            < target, "单款最高分配量仍可降低。")

    # An upper bound at unit margin t is t * target plus the entire surplus
    # above t. The tightest bound is attained at the last allocated margin.
    best = 0
    for group in combinations(usable, min(q.slots, len(usable))):
        if sum(usable[k] for k in group) >= target:
            bound = min(target * t + sum(usable[k] * max(0, margin[k] - t) for k in group)
                        for t in {margin[k] for k in group})
            best = max(best, bound)
    require(options["profit"]["profit"] == best, "还有预计利润更高的组合。")
    return dict(result, maximum_profit=best, minimum_peak=peak)
