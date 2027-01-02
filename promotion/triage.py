"""Choose between simultaneous checks using only the last proposal and incoming claims."""


def focus(records):
    for r in reversed(records):
        if r["kind"] == "artifact" and r["data"]["role"] == "planner":
            plan = r["data"]["output"]
            sku = plan.get("sku") or (plan.get("alternative") or {}).get("sku")
            return ([sku] if sku else []), r["id"]
    return [], None


def priority(claims, target):
    # No stock or price lookup here. Repeating a rumour never raises its priority.
    buckets = {"inventory": set(), "pricing": set()}
    for c in claims:
        role = "pricing" if c["metric"] == "margin" else "inventory"
        buckets[role].add((c["sku"], c["metric"]))
    if not all(buckets.values()):
        return None
    skus, ref = target
    def key(role):
        pairs = buckets[role]
        return sum(sku in skus for sku, _ in pairs), len(pairs)
    a, b = key("inventory"), key("pricing")
    return dict(reference=ref, products=sorted(skus), inventory=list(a), pricing=list(b),
                reason="affected" if a[0] != b[0] else "coverage" if a[1] != b[1] else "tie",
                first="pricing" if b > a else "inventory")
