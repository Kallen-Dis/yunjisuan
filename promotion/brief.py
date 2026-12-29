"""Read-only decision explanations derived from the selected plan's own evidence."""


def yuan(cents):
    whole, fraction = divmod(abs(cents), 100)
    sign = "-" if cents < 0 else ""
    return f"{sign}{whole}.{fraction:02}".rstrip("0").rstrip(".") + "元"


def disagreements(index, out, stock, prices):
    """Compare only claims the planner retained under the current conditions."""
    correction = out["judgments"].get("correction")
    if not correction:
        return []
    groups = {}
    for ref in index[correction]["refs"]:
        check = index[ref]["data"]
        # Two suggested caps may both be feasible. The planner reviews these separately.
        if check["metric"] in ("stock", "margin"):
            key = check["sku"], check["metric"]
            groups.setdefault(key, {}).setdefault(check["claimed"], []).append(ref)
    items = []
    for (sku, metric), versions in groups.items():
        if len(versions) < 2:
            continue
        is_stock = metric == "stock"
        row = (stock if is_stock else prices)[sku]
        actual = row["available" if is_stock else "margin"]
        label = "可售量" if is_stock else "单件利润"
        unit = (lambda n: f"{n}件") if is_stock else yuan
        claims = [dict(value=v, refs=refs, label=unit(v)) for v, refs in versions.items()]
        if actual is None:
            result = "缺少当前地区的库存记录，各说法均暂缓采纳。"
        elif actual in versions:
            result = f"依据当前资料确认{unit(actual)}，其余说法不采纳。"
        else:
            result = f"当前资料显示{unit(actual)}，各说法均不采纳。"
        items.append(dict(sku=sku, metric=metric, claims=claims, verified=actual,
                          fact=row["fact_id"], summary=f"{sku}的{label}有不同说法。{result}"))
    return items


def plan_limits(index, plan_id, stock):
    from .stock_alerts import offer_limits
    plan = index[plan_id]
    prior = (r for r in index.values() if r["seq"] < plan["seq"])
    return offer_limits(prior, plan["data"]["output"]["constraints"]["region"], stock)


def reductions(order, stock, prices, quantity, coupon, allowed=None, limits=None):
    options = []
    # Each SKU admits a rectangle of (positive quantity, nonnegative coupon).
    # Keep its largest feasible corner within the requested terms. Equal
    # corners go to the first eligible SKU in the original priority order.
    corners = {}
    limits = limits or {}
    earlier_caps = []
    for sku in order:
        n, cap = stock[sku]["available"], prices[sku]["max_coupon"]
        if sku in limits and cap is not None:
            n = limits[sku]["count"]
            earlier_caps.append((stock[sku]["available"], cap, n))
        if n and cap is not None:
            amount = min(coupon, cap)
            if allowed is not None:
                amount = max((v for v in allowed if v <= amount), default=None)
                if amount is None:
                    continue
            count = min(quantity, n)
            if any(ceiling >= amount and bound < count <= recorded
                   for recorded, ceiling, bound in earlier_caps):
                continue
            corners.setdefault((count, amount), sku)
    best_coupon = -1
    for n, amount in sorted(corners, reverse=True):
        if amount <= best_coupon:
            continue
        best_coupon = amount
        sku = corners[n, amount]
        margin = prices[sku]["margin"] + coupon - amount
        options.append(dict(sku=sku, quantity=n, coupon=amount, margin=margin,
                            cut_quantity=quantity - n, cut_coupon=coupon - amount))
    return options


def session_review(session, plan_id, *, linked=None):
    """Keep business tradeoffs and identify extra choices possible in the last turn."""
    index = session.trace.index
    review = explain(index, plan_id, linked=linked)
    if (not review or not review["options"] or session.final_id
            or session.current_ids().get("planner") != plan_id):
        return review
    c = session.constraints
    extra = []
    if session.history and session.max_turns - session.turn == 1:
        # A cheaper coupon can become the best feasible choice when there is
        # no turn for pricing. Recompute from all SKUs before applying dominance.
        inventory, pricing, rules = index[review["selection"]]["refs"][:3]
        stock, prices = (index[i]["data"]["output"]["rows"] for i in (inventory, pricing))
        # Re-screen only when the chosen policy allows a different floor.
        allowed = (set(session.history.prices_by_coupon) if session.history.revisit
                   else session.history.coupons_at_floor(c.min_margin))
        allowed.add(c.coupon)
        order = index[rules]["data"]["value"]["priority"]
        one_turn = reductions(order, stock, prices, c.quantity, c.coupon, allowed,
                              {**plan_limits(index, plan_id, stock), **(linked or {})})
        extra = [o for o in one_turn if o not in review["options"]
                 and session.preview_update({"coupon": o["coupon"], "quantity": o["quantity"]})["fits"]]
        if extra:
            review["extra_options"] = extra
    for option in review["options"] + extra:
        estimate = session.preview_update({k: option[k] for k in ("quantity", "coupon")})
        option["turns"] = estimate["turns"]
        if "pricing" in estimate["reused"]:
            option["pricing_source"] = estimate["reused"]["pricing"]["source"]
            if estimate["reused"]["pricing"]["rescreen"]:
                option["rescreen"] = True
    return review


def explain(index, plan_id, *, linked=None):
    if not plan_id:
        return None
    out = index[plan_id]["data"]["output"]
    selection = out["judgments"]["selection"]
    inventory, pricing, rules = index[selection]["refs"][:3]
    stock, prices = (index[key]["data"]["output"]["rows"] for key in (inventory, pricing))
    order = index[rules]["data"]["value"]["priority"]
    c = out["constraints"]
    quantity, coupon, floor = c["quantity"], c["coupon"], c["min_margin"]
    limits = plan_limits(index, plan_id, stock)
    if linked:
        limits.update(linked)
    details, options = [], []
    for sku in order:
        n, price = stock[sku]["available"], prices[sku]
        margin = price["margin"]
        reasons = []
        if n is None or limits.get(sku, {}).get("pending"):
            reasons.append("库存待核实")
        elif sku in limits and limits[sku]["count"] < quantity:
            bound = limits[sku]["count"]
            reasons.append(f"账面可售 {n} 件，盘点上限 {bound} 件，缺 {quantity - bound} 件")
        elif n < quantity:
            reasons.append(f"可售{n}件，缺{quantity - n}件")
        if price["pay_price"] <= 0:
            reasons.append("券后价不大于零")
        if margin < floor:
            reasons.append(f"单件利润为 {yuan(margin)}，比最低要求 {yuan(floor)} 少 {yuan(floor - margin)}")
        excluded = bool(reasons)
        if not reasons:
            reasons.append("按优先级入选" if sku == out["sku"] else "符合条件，优先级靠后")
        details.append(dict(sku=sku, excluded=excluded, reason="，".join(reasons),
                            stock=stock[sku]["fact_id"], pricing=price["fact_id"]))

    if out["sku"]:
        sku = out["sku"]
        spare = out["available"] - quantity
        delta = out["margin"] - floor
        line = (f"商品 {sku} 可售 {out['available']} 件，" + (f"比活动限量多 {spare} 件" if spare else "刚好满足限量")
                + "。单件利润为 " + yuan(out["margin"]) + "，"
                + (f"比最低要求 {yuan(floor)} 高 {yuan(delta)}" if delta else "刚好达标") + "。")
        earlier = details[:order.index(sku)]
        if earlier:
            line += "优先级更高的" + "、".join(row["sku"] for row in earlier) + "未通过筛选。"
        else:
            line += "该商品优先级最高。"
    else:
        options = reductions(order, stock, prices, quantity, coupon, limits=limits)
        line = f"{c['region']}当前没有已核实的商品能同时满足{quantity}件、{yuan(coupon)}券和{yuan(floor)}利润底线。"
        if not options:
            line += "在当前地区和利润底线下，仅调整限量和券额无法得到可发布方案。"
    review = dict(plan=plan_id, selection=selection, summary=line, details=details, options=options)
    if linked:
        review["limits"] = limits
    conflicts = disagreements(index, out, stock, prices)
    if conflicts:
        review["conflicts"] = conflicts
    return review


def print_explanation(review):
    if not review:
        return
    print("[选品依据]", review["summary"])
    for group in review.get("conflicts", []):
        print("[分歧核对]", group["summary"], "依据", group["fact"])
        for claim in group["claims"]:
            print(" ", claim["label"], "、".join(claim["refs"]))
    for row in review["details"]:
        if row["excluded"]:
            print(f"  {row['sku']} {row['reason']}（{row['stock']}、{row['pricing']}）")
    for option in review.get("extra_options", []) + review["options"]:
        cost = f"需{option['turns']}回合，" if "turns" in option else ""
        print(f"[试算，{cost}未采用] {option['sku']} 限量{option['quantity']}件，"
              f"券额{yuan(option['coupon'])}，单件利润{yuan(option['margin'])}。")
