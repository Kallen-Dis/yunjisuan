"""Use the lower of the catalog and explicit counts; never inflate stock."""
from .stock_alerts import replaces_prior

from .portfolio import GOALS, maximum, solve, verify, recovery_paths, constrained_recovery


def sources(records):
    return [dict(event=r["id"], reports=r["data"]["stock_reports"],
                 claims=r["data"]["claims"])
            for r in records if r["kind"] == "event" and r["data"].get("stock_reports")]


def observations(events, region, stock):
    active = {}
    for row in events:
        for report in row["reports"]:
            k, count = report["sku"], report["count"]
            if report["region"] != region or k not in stock or stock[k]["available"] is None:
                continue
            snapshot = stock[k]["available"]
            if replaces_prior(report, row["claims"], snapshot):
                active.pop(k, None)
            if count < snapshot and (k not in active or count < active[k]["count"]):
                active[k] = dict(count=count, event=row["event"])
    return active


def apply_limits(q, stock, events):
    caps = {}
    for k, row in observations(events, q.region, stock).items():
        held = q.hold if k == q.held_sku else 0
        caps[k] = dict(**row, snapshot=stock[k]["available"], held=held,
                       free=max(0, row["count"] - held))
    return caps


def limited_rows(rows, caps):
    return {k: dict(row, free=caps[k]["free"]) if k in caps else row
            for k, row in rows.items()}


def verify_limits(plan, caps):
    for k, cap in caps.items():
        if plan["units"].get(k, 0) > cap["free"]:
            raise ValueError(f"商品 {k} 按盘点结果最多可分配 {cap['free']} 件，请重新核查组合。")


def describe(caps):
    return "".join(
        f"商品 {k} 账面可售 {c['snapshot']} 件，盘点反馈为 {c['count']} 件，"
        + (f"扣除额外预留的 {c['held']} 件后，" if c["held"] else "")
        + f"本次最多分配 {c['free']} 件。"
        for k, c in caps.items())


def distinct_offers(options):
    return len({tuple(sorted(plan["units"].items())) for plan in options.values()}) > 1


def reconsider(m, previous):
    """Reprice every objective on the same restricted rows, without automatic approval."""
    q = m.req
    m.rows = limited_rows({k: dict(**m.stock[k], **m.prices[k]) for k in m.cat.priority}, m.caps)
    m.rows = m.confirmed_rows(m.rows)
    options = {}
    for goal in GOALS:
        plan = solve(q, m.rows, goal)
        if plan:
            verify(m.cat, q, plan)
            verify_limits(plan, m.caps)
            options[goal] = plan
    from .portfolio import revised_offers
    revised = revised_offers(m.cat, q, m.rows, options, version=m.review_version)
    m.revised = bool(revised)
    if revised:
        options = revised
        for plan in options.values():
            verify_limits(plan, m.caps)
    m.options = options
    recovery = None if options else constrained_recovery(m.cat, q, m.rows, version=m.review_version)
    m.paths = [] if options else recovery["paths"] if recovery else recovery_paths(m.cat, q, m.rows)
    target = options.get(m.goal)
    # A unique allocation had no chosen objective. More stock can create
    # a second allocation even when the old one is still feasible.
    reopened = m.recheck_unique and m.issue == "unique" and distinct_offers(options)
    if previous and target == previous and not reopened:
        return "原分配仍满足各项约束。"
    m.selected = None
    m.goal = None
    m.issue = "stock_review" if options else "blocked"
    if reopened:
        return "库存变化后，三种目标的分配不再相同。请先选择经营目标，再确认分配。"
    if not options:
        if recovery and recovery["clarify"]:
            return "表单条件已不足以完成目标，请先核实附加要求。"
        n = recovery["maximum"] if recovery else maximum(q, m.rows)
        return f"按当前条件最多可供 {n} 件，距目标还差 {q.quantity-n} 件，暂不能确认组合。"
    if previous:
        gaps = [f"商品 {k} 原分配 {previous['units'][k]} 件，超出 {previous['units'][k]-c['free']} 件。"
                for k, c in m.caps.items() if previous["units"].get(k, 0) > c["free"]]
        why = "".join(gaps) or "可用库存发生变化，已重新计算备选方案。"
    else:
        why = "已重新计算备选方案。"
    return why + "请重新选择组合，再确认分配。"


def _snapshot(catalog, region):
    stock = {}
    for k in catalog.priority:
        row = catalog.stock.get((k, region))
        if row is not None:
            stock[k] = dict(available=max(0, row["on_hand"]-row["reserved"]-row["safety"]))
    return stock


def active_counts(records, catalog, region):
    events = sources(records)
    return observations(events, region, _snapshot(catalog, region)) if events else {}


def annotate(view, catalog, *, linked=None):
    if view.get("kind") != "chat":
        return
    limits = active_counts(view["records"], catalog, view["constraints"]["region"])
    from .stock_alerts import pending_limits, archived_bounds
    bounds = archived_bounds(view["records"], view["constraints"]["region"]) if linked is None else linked
    for sku, cap in bounds.items():
        if cap.get("pending"):
            limits.pop(sku, None)
        else:
            limits[sku] = cap
    # A later decrease must not invalidate the earlier verified recount.
    stock = _snapshot(catalog, view["constraints"]["region"])
    for sku in pending_limits(view["records"], view["constraints"]["region"], stock):
        limits.pop(sku, None)
    view.pop("stock_limits", None)
    if limits:
        view["stock_limits"] = limits
        review = view.get("review")
        if review:
            output = view.get("output") or {}
            selected = output.get("sku")
            if selected in limits:
                cap = limits[selected]["count"]
                spare = cap - output["quantity"]
                remainder = f"比活动限量多 {spare} 件" if spare else "刚好满足活动限量"
                review["summary"] = (f"商品 {selected} 账面可售 {output['available']} 件，"
                                     f"本次按盘点结果最多可售 {cap} 件，{remainder}。"
                                     f"单件利润为 {output['margin'] / 100:.2f} 元，符合最低利润要求。")
            for group in review.get("conflicts", []):
                sku = group["sku"]
                if group["metric"] == "stock" and sku in limits:
                    group["summary"] = (f"商品 {sku} 的历次库存反馈不同。账面可售 {group['verified']} 件，"
                                        f"本次可用上限为 {limits[sku]['count']} 件。")
            for field in ("options", "extra_options"):
                if field in review:
                    review[field] = [tip for tip in review[field]
                                     if tip["sku"] not in limits
                                     or tip["quantity"] <= limits[tip["sku"]]["count"]]
