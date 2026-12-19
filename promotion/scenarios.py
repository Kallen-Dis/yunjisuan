"""Predeclared interventions and expected business outcomes on SIM-001."""
from dataclasses import dataclass


def update(**values):
    return {"type": "update", "changes": values}


def message(text):
    return {"type": "message", "message": text}


@dataclass(frozen=True)
class Case:
    name: str
    events: tuple
    # One expected SKU per intervention. A dash means no eligible product.
    expected: str
    resolutions: tuple = ()
    budget: int = 15


UP, DOWN = update(coupon=3500), update(coupon=2000)
SOUTH, EAST = update(region="华南"), update(region="华东")
COLLISION = message("C 有 500 件，活动可以卖 200 件。")
REJECT_C = (("C", "stock", 500, 110, "rejected"), ("C", "quantity", 200, 110, "rejected"))
CASES = {
    "R01": Case("券额撤销", (UP, DOWN), "BA"),
    "R02": Case("地区切换后恢复", (SOUTH, EAST), "-A"),
    "R03": Case("跨区改券再同时恢复", (update(region="华南", coupon=3500),
                                    update(region="华东", coupon=2000)), "-A"),
    "R04": Case("跨商品同限量", (COLLISION,), "A", REJECT_C),
    "R05": Case("同券额但利润底线不同", (UP, update(coupon=2000, min_margin=2200)), "BB"),
    "R06": Case("库存缺失待核实", (message("E 有 999 件"), SOUTH), "A-",
                (("E", "stock", 999, None, "pending"),)),
    "R07": Case("纠偏后换区", (message("A 有 500 件"), SOUTH, EAST), "A-A",
                (("A", "stock", 500, 300, "rejected"),)),
    "R08": Case("真库存与错误限量共存", (message("A 有 300 件，活动可以卖 400 件。"),), "A",
                (("A", "stock", 300, 300, "verified"), ("A", "quantity", 400, 300, "rejected"))),
    "R09": Case("利润误报后改券", ({"type": "claim", "claims": [
        {"sku": "B", "metric": "margin", "claimed": 2100}]}, UP), "AB",
        (("B", "margin", 2100, 3600, "rejected"),)),
    "R10": Case("六回合内撤销改券", (UP, DOWN), "BA", budget=6),
    "R11": Case("无关信息与重复确认", (message("午饭吃什么"), DOWN), "AA"),
    "R12": Case("临界数量与恢复", (UP, update(quantity=211), update(quantity=210)), "B-B"),
}
MODEL_CASES = ("R01", "R03", "R04", "R05")
