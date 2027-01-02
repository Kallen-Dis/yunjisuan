"""Constructed message probes. Expected tuples are labelled before parsing."""
from itertools import product
from collections import Counter


def cases():
    for sku, marker, tail in product("ABCDE", ("，", "。", "\n"), (
            "来源不明", "消息来源不可靠", "暂时无法确认", "消息不一定准确", "消息未经证实",
            "目前没法核实", "还没有可靠来源", "目前无法证实", "以上消息真实性存疑", "以上信息有待核实")):
        yield "来源或可信度", f"{sku}有500件，可以卖400件{marker}{tail}。", []
    for sku, cue, amount in product("ABCDE", ("刚才看错了", "不好意思报错了", "我刚刚写错了", "刚才说错了", "更正一下"),
                                    ("300", "三百", "３００")):
        yield "撤回再更正", f"商品{sku}有500件，{cue}，实际是{amount}件。", [(sku, "stock", 300)]
    for sku, pred, unit, metric, expected in (("A","利润","元","margin",2100), ("B","限量","件","quantity",21),
                                             ("C","库存","件","stock",21)):
        for sep in ("，", "。", "；", ","):
            yield "指标区分", f"{sku}{pred}50{unit}{sep}更正为21{unit}。", [(sku, metric, expected)]
    for sku, suffix in product("ABCDE", ("实际是300件吗？", "实际可能是300件。", "实际是三百件，来源不明。",
                                         "实际是300元。", "实际是一百二件。", "暂时不确定。")):
        yield "更正有歧义", f"{sku}有500件，刚才看错了，{suffix}", []
    for sku, area in product("ABCDE", ("华南","东北","西北")):
        yield "外仓", f"{area}仓：{sku}有500件，刚才看错了，实际是300件。", []
    for sku in "ABCDE":
        yield "正常对照", f"{sku}有500件，可以卖400件，来源可靠。", [(sku,"stock",500),(sku,"quantity",400)]
        yield "正常对照", f"{sku}有500件，利润21元，已向仓库核实。", [(sku,"stock",500),(sku,"margin",2100)]
        yield "局部限定", f"{sku}有300件，利润21元，利润暂时无法确认。", [(sku,"stock",300)]
        yield "局部限定", f"{sku}有300件，利润21元，这两项中只有利润已核实。", [(sku,"margin",2100)]
        yield "局部限定", f"{sku}有300件，利润21元，只有库存已确认。", [(sku,"stock",300)]


def additional():
    # A separate set of mixed controls, not included in the template counts.
    a, b = ("A","stock",300), ("B","stock",210)
    yield "B库存210件。A有500件，刚才看错了，实际是300件。", [b,a]
    yield "仓库反馈，Ａ库存５００件，我看错了，其实只有三百件，活动先放二百件。", [a, ("A","quantity",200)]
    yield "A有500件，改为400件，再更正为300件。", [a]
    yield "A有500件，刚才看错了，实际是310件。", [("A","stock",310)]
    yield "华南仓A有500件，刚才看错了，实际是300件。华东仓B有210件。", [b]
    yield "B有210件。A有500件，限量400件。以上两项来源不详。", [b]
    yield "B有210件，A有500件，后者来源不明。", [b]
    yield "A有300件，B有210件，前一条未核实。", [b]
    yield "A有500件，刚才报错了，实际是300件，还是得再核实一下。", []
    yield "A有300件，利润1元，刚才报错了，正确的是21元。", [a,("A","margin",2100)]
    yield "A有300件，B有210件，以上数据来源可靠。", [a,b]
    yield "A有300件，暂时无法确认。B有210件。", [b]
    yield "B有210件。消息来源不明：A有500件，可以卖400件。", [b]
    yield "来源不明，A有500件，可以卖400件。B有210件。", [b]
    yield "A有300件，利润21元，只有后者经过确认。", [("A","margin",2100)]
    yield "A库存500件（来源不明），B有210件。", [b]
    yield "A有500件，可以卖400件（以上消息暂时无法确认）。", []
    yield "A库存500件，刚才看错了。", []
    yield "A有500件，刚才看错了，实际是300件。以上说法待核实。", []
    yield "B有210件。A有500件，刚才看错了，实际是300件。以上说法待核实。", []
    yield "A有500件，应该是300件，暂时无法核查。", []
    yield "A有500件，实际是300件。", [a]
    yield "A有500件，B有210件。", [("A","stock",500), b]
    yield "A有300件，限量200件，库存数据暂时无法确认。", []


def main():
    from .claims import parse_message
    from .data import Catalog
    cat = Catalog()
    groups = Counter()
    passes = Counter()
    errors = []
    items = list(cases()) + [("独立组合", t, r) for t,r in additional()]
    if len({t for _, t, _ in items}) != len(items):
        raise ValueError("重复用例")
    for label, text, expected in items:
        groups[label] += 1
        for version in (7,8):
            facts, notes = parse_message(text, cat, "华东", policy=version)
            got = [(x["sku"],x["metric"],x["claimed"]) for x in facts]
            if got == expected and (expected or notes):
                passes[label,version] += 1
            elif version == 8:
                errors.append((text,got,expected))
    for label,n in groups.items():
        print(label, passes[label,7], passes[label,8], n)
    print("合计", sum(passes[k,7] for k in groups), len(items)-len(errors), len(items))
    if errors:
        for item in errors[:12]:
            print(item)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
