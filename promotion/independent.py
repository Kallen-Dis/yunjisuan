from dataclasses import asdict

from .agents import Agents, Artifact, ROLE_NAMES
from .audit import inventory, pricing
from .data import read_json, same_value
from .trace import Trace


def checked_rows(data, role, catalog, constraints):
    label = ROLE_NAMES[role]
    if not isinstance(data, dict) or data.get("role") != role or not isinstance(data.get("output"), dict):
        raise ValueError(f"需要{label}产物，请检查 role 和 output。")
    output = data["output"]
    fields = ("region",) if role == "inventory" else ("coupon", "min_margin")
    for key in fields:
        if not same_value(output.get(key), getattr(constraints, key)):
            raise ValueError(f"{label}产物的 {key} 与当前条件不匹配。")
    rows = output.get("rows")
    if not isinstance(rows, dict):
        raise ValueError(f"{label}产物缺少有效的 rows。")
    catalog.validate_skus(rows)
    ids = set()
    for sku in catalog.priority:
        row = rows.get(sku)
        if not isinstance(row, dict):
            raise ValueError(f"{label}产物缺少商品 {sku} 的有效记录。")
        fact = row.get("fact_id")
        if not isinstance(fact, str) or not fact.strip() or fact in ids:
            raise ValueError(f"{label}商品 {sku} 的 fact_id 缺失或重复。")
        ids.add(fact)
        if role == "inventory":
            available, warehouse = inventory(catalog, sku, constraints)
            expected = dict(available=available, warehouse=warehouse)
        else:
            expected = pricing(catalog, sku, constraints)
        wrong = [k for k, v in expected.items() if k not in row or not same_value(row[k], v)]
        if wrong:
            raise ValueError(f"{label}商品 {sku} 的 {'、'.join(wrong)} 与 {catalog.dataset} 复算结果不符。")
    return rows


def import_standalone(path, role, agents, constraints, fields):
    data = read_json(path)
    catalog = agents.catalog
    rows = checked_rows(data, role, catalog, constraints)
    imported_rows = {}
    for sku, row in rows.items():
        status = "verified"
        if role == "inventory":
            area = constraints.region
            raw = catalog.stock.get((sku, area))
            source = f"stock:{sku}:{area}"
            if raw is None:
                source, status = f"missing:{sku}:{area}", "pending"
                raw = dict(sku=sku, region=area, found=False)
            inputs = [fields["region"]]
        else:
            source, raw = f"product:{sku}", catalog.products[sku]
            inputs = [fields["coupon"], fields["min_margin"]]
        original = catalog.source(agents.trace, source, raw)
        evidence = agents.trace.add("evidence", {
            "source": str(path), "locator": f"output.rows.{sku}", "value": row, "source_kind": "supplied_artifact",
        })
        fact_id = agents.fact("supplied_" + role, row, [original, evidence, *inputs], status)
        imported_rows[sku] = {**row, "fact_id": fact_id}
    imported = {**data["output"], "rows": imported_rows}
    artifact = agents.trace.add("artifact", {"role": role, "output": imported, "imported": True},
                                [row["fact_id"] for row in imported_rows.values()])
    return Artifact(artifact, imported)


def run_independent(catalog, model, role, constraints, skus=(), inventory_path=None, pricing_path=None):
    constraints.validate(catalog.regions)
    if role not in ROLE_NAMES:
        raise ValueError("未知智能体角色。")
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
        inventory = import_standalone(inventory_path, "inventory", agents, constraints, fields)
        pricing = import_standalone(pricing_path, "pricing", agents, constraints, fields)
        result = agents.planner(constraints, fields, inventory, pricing, [], dispatch)
    else:
        if inventory_path or pricing_path:
            raise ValueError("--inventory 和 --pricing 用于独立策划。")
        selected = catalog.validate_skus([sku.upper() for sku in skus]) if skus else catalog.priority
        result = getattr(agents, role)(constraints, fields, selected, dispatch)
    return result, trace
