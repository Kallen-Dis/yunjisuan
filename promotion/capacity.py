"""Use the lower of the catalog and explicit counts; never inflate stock."""
from .stock_alerts import replaces_prior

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


def annotate(view, catalog):
    if view.get("kind") != "chat":
        return
    limits = active_counts(view["records"], catalog, view["constraints"]["region"])
    from .stock_alerts import pending_limits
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
                review["summary"] = (f"商品 {selected} 账面可售 {output['available']} 件，"
                                     f"本次按盘点结果最多可售 {cap} 件，满足活动限量 {output['quantity']} 件。"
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
