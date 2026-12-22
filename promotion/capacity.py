"""Use the lower of the catalog and explicit counts; never inflate stock."""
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
