"""Resolve competing checks against the actual quantities in the last offer."""
from dataclasses import replace
from . import capacity
from .portfolio import maximum, solve, price_review, stock_review, verify


def shortfall(meeting, reports, order):
    if not reports or not meeting.selected:
        return {}
    caps = capacity.apply_limits(meeting.req, meeting.stock, meeting.observations)
    units = meeting.selected["units"]
    gaps = {k: units[k] - c["free"] for k, c in caps.items()
            if units.get(k, 0) > c["free"]}
    if gaps and order is not None:
        order.update(first="inventory", reason="shortfall", excess=gaps)
    return gaps


def propose(meeting, caps, gaps, refs):
    q = meeting.req
    rows = capacity.limited_rows(
        {k: dict(**meeting.stock[k], **meeting.prices[k]) for k in meeting.cat.priority}, caps)
    rows = meeting.confirmed_rows(rows)
    # An inventory-only allocation tries to spread the load. The pricing
    # reviewer checks subsidies and margins independently from source rows.
    physical = {k: dict(row, eligible=True, margin=0, coupon=0) for k, row in rows.items()}
    unpriced = replace(q, coupon=0, extra=0, budget=0)
    candidate = solve(unpriced, physical, "balance")
    n = q.quantity if candidate else maximum(unpriced, physical)
    allocations = candidate["units"] if candidate else {}
    if candidate:
        if stock_review(meeting.cat, q, allocations):
            raise ValueError("替代分配未通过库存复核。")
        capacity.verify_limits(candidate, caps)
    reason = "、".join(f"商品 {k} 缺 {gap} 件" for k, gap in sorted(gaps.items()))
    if candidate:
        units = "、".join(f"{k} {v} 件" for k, v in sorted(allocations.items()))
        note = f"原方案中，{reason}。为分散库存压力，建议分配 {units}。请定价核算券费和利润。"
    else:
        note = f"原方案中，{reason}。按现有库存和活动位最多能供 {n} 件，未达到 {q.quantity} 件的目标。"
    offer = dict(stage="stock_offer", units=allocations, capacity=n, gaps=gaps, limits=caps)
    ref = meeting.say("inventory", note, offer, refs)
    return ref, offer, rows


def evaluate(meeting, proposal, refs):
    source, offer, rows = proposal
    q = meeting.req
    issues, cost, net = price_review(meeting.cat, q, offer["units"])
    possible = bool(offer["units"])
    plan = solve(q, rows, "profit")
    if plan:
        verify(meeting.cat, q, plan)
        capacity.verify_limits(plan, offer["limits"])
    if not possible:
        msg = "库存不足，调整券费也无法补齐缺口。"
    elif issues:
        reasons = []
        for sku in sorted(offer["units"]):
            item = meeting.cat.products[sku]
            price = item["price"] - q.discount(sku)
            margin = price - item["cost"] - item["fee"]
            if price <= 0:
                reasons.append(f"商品 {sku} 的券后价为 {price/100:.2f} 元，必须大于零")
            if margin < q.floor:
                reasons.append(f"商品 {sku} 的单件利润为 {margin/100:.2f} 元，低于 {q.floor/100:.2f} 元的底线")
        if cost > q.budget:
            reasons.append(f"券费为 {cost/100:.2f} 元，超出预算 {(cost-q.budget)/100:.2f} 元")
        issues = reasons or issues
        msg = "库存建议未通过定价复核。" + "。".join(issues) + "。"
    else:
        msg = f"库存建议符合预算和利润底线，券费 {cost/100:.2f} 元，预计利润 {net/100:.2f} 元。"
    if not plan and possible:
        msg += "当前条件下没有可行的替代方案。"
    if plan and issues:
        units = "、".join(f"{k} {v} 件" for k, v in sorted(plan["units"].items()))
        msg += (f"另一种可行分配为 {units}，券费 {plan['spend']/100:.2f} 元，"
                f"预计利润 {plan['profit']/100:.2f} 元。")
    elif plan and not issues:
        change = plan["profit"] - net
        diff = plan["spend"] - cost
        fee = ("券费不变" if not diff else f"券费{'增加' if diff > 0 else '减少'} {abs(diff)/100:.2f} 元")
        if change:
            msg += f"若优先考虑利润，预计多获 {change/100:.2f} 元，{fee}。"
        else:
            msg += "该分配已达到最高预计利润。" + (f"同等利润下，另一种分配的{fee}。" if diff else "")
    result = dict(stage="price_review", source=source, accepted=possible and not issues,
                  issues=issues, cost=cost if possible else None,
                  profit=net if possible else None, alternative=plan)
    return meeting.say("pricing", msg, result, [source, *refs]), result
