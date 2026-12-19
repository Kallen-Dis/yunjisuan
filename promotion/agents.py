from dataclasses import asdict, dataclass


ROLES = ("inventory", "pricing", "planner")
ROLE_NAMES = {"inventory": "库存与履约", "pricing": "定价与利润", "planner": "活动策划"}
ROLE_FIELDS = {
    "inventory": {"region"},
    "pricing": {"coupon", "min_margin"},
    "planner": {"region", "quantity", "coupon", "min_margin"},
}


@dataclass
class Artifact:
    id: str
    output: dict


def apply_floor(pay_price, margin, formula, minimum):
    """Screen fixed unit economics against the current profit requirement."""
    price, coupon, _, _ = formula
    ceiling = min(price - 1, margin + coupon - minimum)
    return dict(max_coupon=ceiling if ceiling >= 0 else None,
                eligible=pay_price > 0 and margin >= minimum)


class Agents:
    def __init__(self, catalog, trace, model):
        self.catalog = catalog
        self.trace = trace
        self.model = model
        self.rules_ref = catalog.source(trace, "rules", catalog.rules)

    def fact(self, judgment, value, refs, status="verified"):
        return self.trace.add("judgment", {"judgment": judgment, "value": value, "status": status}, refs)

    def deliver(self, role, output, refs):
        explanation = rule_summary(output)
        refs = list(dict.fromkeys(refs))
        evidence = [ref for ref in refs if self.trace.index[ref]["kind"] != "dispatch"]
        context = {"verified_summary": explanation, "evidence_ids": evidence}
        annotation = self.model.describe(self.trace, ROLE_NAMES[role], context, explanation, evidence, output=output)
        artifact_id = self.trace.add("artifact", {"role": role, "output": output}, refs)
        self.trace.add("message", {"speaker": role, **annotation}, [artifact_id, *annotation["evidence_ids"]])
        return Artifact(artifact_id, output)

    def inventory_row(self, sku, region, region_ref):
        row = self.catalog.stock.get((sku, region))
        if row is None:
            source = self.catalog.source(self.trace, f"missing:{sku}:{region}",
                                         {"sku": sku, "region": region, "found": False})
            fact_id = self.fact("available_stock", None, [source, region_ref], "pending")
            return {"available": None, "warehouse": None, "fact_id": fact_id}
        source = self.catalog.source(self.trace, f"stock:{sku}:{region}", row)
        available = max(0, row["on_hand"] - row["reserved"] - row["safety"])
        fact_id = self.fact("available_stock", available, [source, region_ref])
        return {"available": available, "warehouse": row["warehouse"], "fact_id": fact_id}

    def inventory(self, constraints, fields, skus, dispatch):
        rows = {sku: self.inventory_row(sku, constraints.region, fields["region"]) for sku in skus}
        output = {"region": constraints.region, "rows": rows}
        return self.deliver("inventory", output, [dispatch, *(row["fact_id"] for row in rows.values())])

    def pricing_row(self, sku, constraints, fields):
        row = self.catalog.products[sku]
        source = self.catalog.source(self.trace, f"product:{sku}", row)
        pay_price = row["price"] - constraints.coupon
        margin = pay_price - row["cost"] - row["fee"]
        formula = [row["price"], constraints.coupon, row["cost"], row["fee"]]
        result = dict(pay_price=pay_price, margin=margin, formula=formula,
                      **apply_floor(pay_price, margin, formula, constraints.min_margin))
        fact_id = self.fact("unit_economics", result, [source, fields["coupon"], fields["min_margin"]])
        return {**result, "fact_id": fact_id}

    def pricing(self, constraints, fields, skus, dispatch):
        rows = {sku: self.pricing_row(sku, constraints, fields) for sku in skus}
        output = {"coupon": constraints.coupon, "min_margin": constraints.min_margin, "rows": rows}
        return self.deliver("pricing", output, [dispatch, *(row["fact_id"] for row in rows.values())])

    def planner(self, constraints, fields, inventory, pricing, corrections, dispatch):
        stock = inventory.output["rows"]
        prices = pricing.output["rows"]
        if (inventory.output["region"], pricing.output["coupon"], pricing.output["min_margin"]) != (
            constraints.region, constraints.coupon, constraints.min_margin
        ):
            raise ValueError("上游产物对应的区域、券额或利润底线与当前条件不一致。")
        candidates = []
        for sku in self.catalog.priority:
            if sku not in stock or sku not in prices:
                raise ValueError(f"策划输入缺少商品 {sku} 的上游产物。")
            available = stock[sku]["available"]
            margin = prices[sku]["margin"]
            reasons = []
            if available is None:
                reasons.append("stock_pending")
            elif available < constraints.quantity:
                reasons.append("insufficient_stock")
            if not prices[sku]["eligible"]:
                reasons.append("pricing_ineligible")
            candidates.append({"sku": sku, "available": available, "margin": margin, "reasons": reasons})
        chosen = next((row for row in candidates if not row["reasons"]), None)
        pending = [row["sku"] for row in candidates if row["available"] is None]
        known_stock = max((row["available"] for row in candidates if row["available"] is not None), default=None)
        eligible_alternatives = [
            row for row in candidates if row["available"] and "pricing_ineligible" not in row["reasons"]
        ]
        alternative = max(eligible_alternatives, key=lambda row: row["available"], default=None)
        inputs = [inventory.id, pricing.id, self.rules_ref, *fields.values(), *corrections]
        judgments = {}
        if chosen:
            sku = chosen["sku"]
            judgments["stock"] = stock[sku]["fact_id"]
            judgments["margin"] = prices[sku]["fact_id"]
            output = {"status": "ready", "sku": sku, "quantity": constraints.quantity,
                      "available": chosen["available"], "coupon": constraints.coupon,
                      "pay_price": prices[sku]["pay_price"], "margin": chosen["margin"], "pending_skus": pending}
        else:
            judgments["stock"] = self.fact("known_stock_limit", {"max": known_stock, "pending": pending},
                                           [row["fact_id"] for row in stock.values()])
            judgments["margin"] = self.fact("pricing_screen", "verified",
                                            [row["fact_id"] for row in prices.values()])
            output = {"status": "blocked", "sku": None, "reason": "no_eligible_product",
                      "max_known_available": known_stock, "pending_skus": pending, "alternative": None}
            if alternative:
                output["alternative"] = {"sku": alternative["sku"], "quantity": alternative["available"],
                                         "requires_approval": True}
        judgments["selection"] = self.fact("promotion_decision", output.copy(), inputs)
        if corrections:
            judgments["correction"] = self.fact("claim_handling", "reviewed", corrections)
        # Inventory verifies capacity only. Reassess suggested limits on every
        # planner pass, including after a price or quantity update.
        reviews = []
        for ref in corrections:
            claim = self.trace.index[ref]["data"]
            if claim["metric"] != "quantity" or claim["status"] != "verified":
                continue
            sku = claim["sku"]
            if not prices[sku]["eligible"]:
                status = "price_blocked"
            elif claim["claimed"] != constraints.quantity:
                status = "different_limit"
            elif output["sku"] != sku:
                status = "lower_priority"
            else:
                status = "matches_plan"
            reviews.append(dict(resolution=ref, sku=sku, quantity=claim["claimed"], status=status,
                                margin=prices[sku]["margin"]))
        if reviews:
            output["limit_reviews"] = reviews
        output.update({"judgments": judgments, "candidates": candidates, "constraints": asdict(constraints)})
        return self.deliver("planner", output, [dispatch, *inputs, *judgments.values()])

    def verify(self, role, claims, constraints, fields, dispatch):
        conclusions = []
        results = []
        refs = [dispatch]
        for claim in claims:
            sku = claim["sku"]
            metric = claim["metric"]
            row = (self.inventory_row(sku, constraints.region, fields["region"])
                   if role == "inventory" else self.pricing_row(sku, constraints, fields))
            verified = row["available"] if role == "inventory" else row["margin"]
            status = "pending" if verified is None else (
                "verified" if claim["claimed"] == verified or
                (metric == "quantity" and claim["claimed"] <= verified) else "rejected"
            )
            result = {**claim, "verified": verified, "status": status, "proof": row["fact_id"]}
            conclusion_id = self.trace.add("resolution", result, [claim["event"], row["fact_id"], dispatch])
            refs.append(conclusion_id)
            conclusions.append(conclusion_id)
            results.append({"id": conclusion_id, **result})
        return self.deliver(role, {"resolutions": results}, refs), conclusions


def verification_note(row, *, detailed=True):
    sku, metric, claimed, verified = (row[key] for key in ("sku", "metric", "claimed", "verified"))
    if verified is None:
        if not detailed:
            return f"{sku} 缺少可核实资料，主张暂缓采纳"
        label = "建议限量" if metric == "quantity" else "主张可售量"
        return f"{sku} {label} {claimed} 件，缺少库存记录，暂缓采纳（{row['proof']}）"
    if metric == "margin":
        detail = f"{sku} 主张利润 {claimed / 100:.2f} 元，核实为 {verified / 100:.2f} 元"
    else:
        label = "建议限量" if metric == "quantity" else "主张可售量"
        detail = f"{sku} {label} {claimed} 件，核实可售量为 {verified} 件"
    if metric == "quantity" and row["status"] == "verified":
        return f"{detail}，库存足够，是否采用由策划核查（{row['proof']}）"
    status = "拒绝该主张" if row["status"] == "rejected" else "通过数据核实"
    return f"{detail}，{status}（{row['proof']}）"


def rule_summary(output):
    """Canonical description of the structured result, independent of any model."""
    if "resolutions" in output:
        results = output["resolutions"]
        return "；".join(verification_note(r, detailed=len(results) > 1) for r in results)
    if "status" in output:
        if output["status"] == "blocked":
            return "当前没有证据充分且满足全部条件的商品，活动不可发布。"
        return (f"选择 {output['sku']}，活动限量 {output['quantity']} 件，"
                f"单件利润 {output['margin'] / 100:.2f} 元。")
    if "region" in output:
        return f"区域 {output['region']}。" + "；".join(
            f"{sku} 可售 {row['available']} 件" if row["available"] is not None else f"{sku} 库存待核实"
            for sku, row in output["rows"].items()
        )
    return (f"优惠券 {output['coupon'] / 100:.2f} 元，最低单件利润 {output['min_margin'] / 100:.2f} 元。"
            + "；".join(f"{sku} 单件利润 {row['margin'] / 100:.2f} 元，" + ("达标" if row["eligible"] else "不达标")
                       for sku, row in output["rows"].items()))
