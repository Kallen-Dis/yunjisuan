from dataclasses import asdict

from .agents import Agents, Artifact, ROLE_NAMES
from .data import read_json, require_integer
from .trace import Trace


def import_standalone(path, role, agents, constraints):
    data = read_json(path)
    output = data["output"]
    if data["role"] != role:
        raise ValueError(f"{path} 不是 {ROLE_NAMES[role]}的结果。")
    if role == "inventory" and output["region"] != constraints.region:
        raise ValueError("独立策划的输入库存区域不匹配。")
    if role == "pricing" and (output["coupon"], output["min_margin"]) != (constraints.coupon, constraints.min_margin):
        raise ValueError("独立策划的输入券额或利润下限不匹配。")
    imported_rows = {}
    for sku, row in output["rows"].items():
        agents.catalog.validate_skus([sku])
        if role == "inventory":
            if row["available"] is not None:
                require_integer("可售量", row["available"])
            status = "pending" if row["available"] is None else "verified"
        else:
            price, coupon, cost, fee = row["formula"]
            for amount in (price, coupon, cost, fee):
                require_integer("金额", amount)
            if (coupon != constraints.coupon or row["pay_price"] != price - coupon
                or row["margin"] != price - coupon - cost - fee
                or row["eligible"] != (row["pay_price"] > 0 and row["margin"] >= constraints.min_margin)):
                raise ValueError(f"商品 {sku} 的导入利润产物不一致。")
            status = "verified"
        evidence = agents.trace.add("evidence", {
            "source": str(path), "locator": f"output.rows.{sku}", "value": row, "source_kind": "supplied_artifact",
        })
        fact_id = agents.fact("supplied_" + role, row, [evidence], status)
        imported_rows[sku] = {**row, "fact_id": fact_id}
    imported = {**output, "rows": imported_rows}
    artifact = agents.trace.add("artifact", {"role": role, "output": imported, "imported": True},
                                [row["fact_id"] for row in imported_rows.values()])
    return Artifact(artifact, imported)


def run_independent(catalog, model, role, constraints, skus=(), inventory_path=None, pricing_path=None):
    trace = Trace()
    agents = Agents(catalog, trace, model)
    event = trace.add("event", {"type": "independent", "source": "user", "constraints": asdict(constraints)})
    fields = {field: trace.add("constraint", {"field": field, "value": value, "version": 1}, [event])
              for field, value in asdict(constraints).items()}
    dispatch = trace.add("dispatch", {"role": role, "action": "independent"}, [event])
    if role == "planner":
        if not inventory_path or not pricing_path:
            raise ValueError("独立策划需要 --inventory 和 --pricing 两份输入。")
        if skus:
            raise ValueError("独立策划从两份输入读取完整商品范围。")
        inventory = import_standalone(inventory_path, "inventory", agents, constraints)
        pricing = import_standalone(pricing_path, "pricing", agents, constraints)
        result = agents.planner(constraints, fields, inventory, pricing, [], dispatch)
    else:
        if inventory_path or pricing_path:
            raise ValueError("--inventory 和 --pricing 用于独立策划。")
        selected = catalog.validate_skus([sku.upper() for sku in skus]) if skus else catalog.priority
        result = getattr(agents, role)(constraints, fields, selected, dispatch)
    return result, trace
