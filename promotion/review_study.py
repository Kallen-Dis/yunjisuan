"""Reproducible, offline stress tests. Never label synthetic messages as model calls."""
from itertools import product
from .data import Catalog
from .claims import parse_message
from .engine import Session
from .model import Model
from .audit import audit


def schedule(cat):
    """Vary selected product, affected role, other product, input order and turn budget."""
    for (coupon, target), role, other, reverse, budget in product(
            [(2000, "A"), (3500, "B")], ("inventory", "pricing"), "ABCDE", (False, True), (4, 6)):
        if other == target:
            continue
        stock, price = (target, other) if role == "inventory" else (other, target)
        statements = [stock + "库存999件", price + "利润999元"]
        if reverse:
            statements.reverse()
        text = "，".join(statements)
        s = Session(cat, cat.defaults.update(dict(coupon=coupon), cat.regions), Model(), "dynamic", budget)
        s.start()
        assert s.artifacts["planner"].output["sku"] == target
        event = dict(type="message", message=text)
        preview = s.preview_message(event)
        s.apply_event(event)
        f = s.finish()
        audit(s.trace.records, cat)
        actions = [r["data"] for r in s.trace.records if r["kind"] == "dispatch"][3:]
        assert preview["steps"][:budget-3] == [dict(role=r["role"], action=r["action"]) for r in actions]
        checked = [r["data"] for r in s.trace.records if r["kind"] == "resolution"]
        if budget == 4:
            assert f["status"] == "blocked" and len(f["unverified_claims"]) == len(checked) == 1
        else:
            assert f["sku"] == target and f["quantity"] == 200 and len(checked) == 2
        assert all(r["status"] == ("pending" if r["sku"] == "E" and r["metric"] == "stock"
                                  else "rejected") for r in checked)
        yield dict(coupon=coupon, selected=target, text=text, budget=budget,
                   expected_first=role, actual_first=actions[0]["role"],
                   first_on_target=checked[0]["sku"] == target, result=f["status"])


def messages(cat):
    """Expected outputs fixed independently of the parsing grammar."""
    def capture(t, region="华东"):
        return [(c["sku"], c["metric"], c["claimed"]) for c in parse_message(t, cat, region)[0]]

    for prefix, sku, verb, amount, sale in product(
            ["仓库刚确认，", "库房反馈：", "华东仓库已核实，", ""], "ABCDE",
            ["还有", "库存还剩", "的可售数量为", "库存还有"],
            [("500", "400"), ("五百", "四百"), ("５００", "４００")],
            ["活动先放{}件", "先按{}件卖吧", "建议上架{}件"]):
        t = prefix + sku + verb + amount[0] + "件，" + sale.format(amount[1])
        expected = [(sku, "stock", 500), (sku, "quantity", 400)]
        yield "report", t, capture(t) == expected
    for sku, note, suffix in product("ABCDE", [
            "仓库没有确认，", "如果，", "举个例子，", "据说，", "可能，", "有人说，",
            "不要按这个算，", "华南仓库刚确认，", "尚未核实，", "假如，"], ["还有五百件", "有500件"]):
        t = note + sku + suffix + "，活动先放400件"
        yield "uncertain", t, not capture(t)
    for sku, suffix in product("ABCDE", ["，只是猜的", "，消息有误", "，情况属实吗？",
                                           "，待核实", "，这条消息不对", "，请勿采信"]):
        t = sku + "有500件，活动先放400件" + suffix
        yield "uncertain", t, not capture(t)
    for sku, (region, n) in product("ABCDE", [("华东",210),("华南",150)]):
        t = f"华东{sku}能卖二百一十件，华南{sku}只能卖一百五十件"
        yield "areas", t+" / "+region, capture(t, region) == [(sku, "quantity", n)]


def main():
    cat = Catalog()
    data = list(schedule(cat))
    messages_seen = list(messages(cat))
    for b in [4, 6]:
        subset = [r for r in data if r["budget"] == b]
        print("总回合上限", b, "先核当前选品", sum(r["first_on_target"] for r in subset),
              "/", len(subset), "安全暂停" if b == 4 else "完整复核后定稿")
    for category in ["report","uncertain","areas"]:
        rows = [r for r in messages_seen if r[0] == category]
        print(category, sum(ok for _, _, ok in rows), "/", len(rows))
    assert all(r["first_on_target"] for r in data)
    assert all(ok for _, _, ok in messages_seen)


if __name__ == "__main__":
    main()
