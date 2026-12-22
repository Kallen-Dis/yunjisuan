"""Use the lower of the catalog and explicit counts; never inflate stock."""
from .portfolio import GOALS, maximum, solve, verify, recovery_paths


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
            if report.get("supersedes") and report["recount"] and count <= snapshot:
                active.pop(k, None)
            if (report["recount"] and count == snapshot
                    and all(c["claimed"] == count for c in row["claims"]
                            if c["sku"] == k and c["metric"] == "stock")):
                active.pop(k, None)
            elif count < snapshot and (k not in active or count < active[k]["count"]):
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


def reconsider(m, previous):
    """Reprice every objective on the same restricted rows, without automatic approval."""
    q = m.req
    m.rows = limited_rows({k: dict(**m.stock[k], **m.prices[k]) for k in m.cat.priority}, m.caps)
    options = {}
    for goal in GOALS:
        plan = solve(q, m.rows, goal)
        if plan:
            verify(m.cat, q, plan)
            verify_limits(plan, m.caps)
            options[goal] = plan
    m.options = options
    m.paths = [] if options else recovery_paths(m.cat, q, m.rows)
    target = options.get(m.goal)
    if previous and target == previous:
        return "原分配仍满足各项约束。"
    m.selected = None
    m.goal = None
    m.issue = "stock_review" if options else "blocked"
    if not options:
        n = maximum(q, m.rows)
        return f"按当前条件最多可供 {n} 件，距目标还差 {q.quantity-n} 件，暂不能确认组合。"
    if previous:
        gaps = [f"商品 {k} 原分配 {previous['units'][k]} 件，超出 {previous['units'][k]-c['free']} 件。"
                for k, c in m.caps.items() if previous["units"].get(k, 0) > c["free"]]
        why = "".join(gaps) or "可用库存发生变化，已重新计算备选方案。"
    else:
        why = "已重新计算备选方案。"
    return why + "请重新选择组合，再确认分配。"


def active_counts(records, catalog, region):
    events = sources(records)
    if not events:
        return {}
    stock = {}
    for k in catalog.priority:
        row = catalog.stock.get((k, region))
        if row is not None:
            stock[k] = dict(available=max(0, row["on_hand"]-row["reserved"]-row["safety"]))
    return observations(events, region, stock)


def annotate(view, catalog):
    if view.get("kind") != "chat":
        return
    limits = active_counts(view["records"], catalog, view["constraints"]["region"])
    view.pop("stock_limits", None)
    if limits:
        view["stock_limits"] = limits
        review = view.get("review")
        if review:
            for field in ("options", "extra_options"):
                if field in review:
                    review[field] = [tip for tip in review[field]
                                     if tip["sku"] not in limits
                                     or tip["quantity"] <= limits[tip["sku"]]["count"]]


def explain_limit(review, sku, role, text, result):
    if role not in ("stock", "plan"):
        return
    info = active_counts(review.records.values(), review.catalog, review.c.region).get(sku)
    if not info:
        return
    n = info["count"]
    row = review.candidates[sku]
    amount = review.c.quantity
    label = (f"商品 {sku} 在{review.c.region}仓账面可售 {row['available']} 件。"
             f"根据盘点反馈，本次可用上限为 {n} 件。")
    if role == "stock":
        target = 2 * amount if "翻倍" in text else amount
        gap = n - target
        comparison = f"还差 {-gap} 件" if gap < 0 else f"还剩 {gap} 件" if gap else "刚好够用"
        result["text"] = label + f"活动需要 {target} 件，{comparison}。提高限量前仍需重新核查。"
    else:
        result["text"] = result["text"].replace(f"可售{row['available']}件，要求", f"账面可售{row['available']}件，活动要求")
        result["text"] += f"\n盘点反馈仍有效，实际分配上限为 {n} 件。"
    result["refs"] = list(dict.fromkeys([*result["refs"], info["event"]]))
