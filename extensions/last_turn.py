"""Independent one-turn feasibility check on the fixed SIM-001 exercise."""
from copy import deepcopy
from itertools import product
from collections import Counter

from promotion.audit import replay_chat
from promotion.brief import session_review
from promotion.data import Catalog
from promotion.model import Model
from promotion.scenarios import update
from .factor import TrialSession, MODES, check

# Directly computed from SIM-001's product and warehouse table, in priority order.
GROSS = (4100, 5600, 5700, 3500)
STOCK = {"华东": (300, 210, 110, 250), "华南": (120, 150, 110, 130)}


def expected(area, quantity, coupon, floor, mode):
    """Enumerate every reachable quantity and coupon, independent of the planner."""
    def winner(q, c):
        for i, n in enumerate(STOCK[area]):
            if n >= q and GROSS[i] - c >= floor:
                return "ABCD"[i]
    if winner(quantity, coupon) or mode in ("round-robin", "rotation-history"):
        return set()
    # After the initial 20 yuan and a change to 35 yuan. Only the final
    # planner can run. The original reuse strategy requires the same floor.
    amounts = {coupon}
    if mode == "dynamic-history" or (mode == "reuse" and floor == 1500):
        amounts |= {a for a in (2000, 3500) if a <= coupon}
    best = set()
    largest = 0
    for c in sorted(amounts, reverse=True):
        for q in range(quantity, largest, -1):
            selected = winner(q, c)
            if selected:
                best.add((selected, q, c))
                largest = q
                break
    return best


def inspect(mode, area, quantity, coupon, floor):
    cat = Catalog()
    # Direct the first two updates to new amounts. Count dispatches explicitly.
    cap = 10 if mode in ("round-robin", "rotation-history") else 8 + int(area == "华南")
    s = TrialSession(cat, cat.defaults, Model(), mode, cap)
    s.start()
    s.apply_event(update(coupon=3500))
    s.apply_event(update(region=area, quantity=quantity, coupon=coupon, min_margin=floor))
    check(cap - s.turn == 1, "预算条件错误")
    before = deepcopy(s.trace.records)
    review = session_review(s, s.current_ids()["planner"])
    options = review["options"] + review.get("extra_options", [])
    actual, invalid = set(), set()
    for item in options:
        sku, q, c = item["sku"], item["quantity"], item["coupon"]
        change = dict(quantity=q, coupon=c)
        info = s.preview_update(change)
        check(not s.history or item["turns"] == info["turns"], "试算与调度不一致")
        if not info["fits"]:
            if item in review.get("extra_options", []):
                invalid.add((sku, q, c))
            continue
        check((sku, q, c) not in actual, "重复建议")
        actual.add((sku, q, c))
        branch = deepcopy(s)
        branch.apply_event(update(**change))
        final = branch.finish()
        replay_chat(branch.trace.records, branch.catalog, finished=True)
        check(branch.turn == cap and final["status"] == "ready" and
              (final["sku"], final["quantity"], final["coupon"], final["margin"])
              == (sku, q, c, item["margin"]), "实际执行与建议不一致")
    check(before == s.trace.records and not s.final_id, "试算改变了原会话")
    return expected(area, quantity, coupon, floor, mode), actual, invalid


def sweep(strict=True):
    stats = Counter()
    for params in product(MODES, STOCK, (110, 150, 200, 211, 301),
                          (3501, 4101, 5000), (1500, 2100, 2101, 2200, 3600, 3601)):
        wanted, found, invalid = inspect(*params)
        stats["cases"] += 1
        stats["different"] += int(wanted != found or bool(invalid))
        stats["missing"] += len(wanted - found)
        stats["unexpected"] += len(found - wanted)
        stats["over_budget_extra"] += len(invalid)
        stats["executed"] += len(found)
        if strict:
            check(wanted == found and not invalid, f"备选不符 {params} 预期 {wanted} 实际 {found} 超出预算 {invalid}")
    print(f"末回合共 {stats['cases']} 组，差异 {stats['different']} 组，漏列 {stats['missing']} 项，"
          f"额外列出超预算方案 {stats['over_budget_extra']} 项，其他多列 {stats['unexpected']} 项，"
          f"实际执行并回放 {stats['executed']} 项。")
    return stats


if __name__ == "__main__":
    sweep()
