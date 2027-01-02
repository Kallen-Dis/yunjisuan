"""Target selection tests. Compare the full list of facts and deferred clauses."""
from collections import Counter
from itertools import permutations, product

from .claims import CLAIM_POLICY, parse_message
from .data import Catalog


def cases():
    for first, second in permutations("ABCDE", 2):
        prefix = f"{first}库存500件，{second}库存210件，"
        for cue, verb in product(("更正一下", "刚才说错了", "我看错了"), ("有", "是", "的库存为")):
            yield "明确商品", prefix + f"{cue}，{first}{verb}300件。", [
                (first, "stock", 300), (second, "stock", 210)], 0
        for order, n in (("前者",0), ("后者",1)):
            expected = [(first,"stock",500), (second,"stock",210)]
            expected[n] = ((first,second)[n],"stock",300)
            yield "指代", prefix + order + "改为300件。", expected, 0
        yield "连续修订", prefix + "前者应为300件，后者应为200件。", [
            (first,"stock",300), (second,"stock",200)], 0
        yield "对象不明", prefix + "更正一下，实际是300件。", [], 2
        yield "无改口", prefix[:-1] + "。", [(first,"stock",500), (second,"stock",210)], 0
        for sep in ("。", "、", "；", "\n"):
            yield "分隔符", f"{first}库存500件{sep}{second}库存210件。更正一下，{first}有300件。", [
                (first,"stock",300), (second,"stock",210)], 0
        yield "异地补报", prefix + f"更正一下，华南仓{first}有300件。", [
            (first,"stock",500), (second,"stock",210)], 1
        yield "同仓更正", prefix + f"更正一下，华东仓{first}有300件。", [
            (first,"stock",300), (second,"stock",210)], 0
        yield "简写", prefix + f"更正为{first}300件，{second}178件。", [
            (first,"stock",300), (second,"stock",178)], 0
        yield "旧句式", prefix + first + "更正为300件。", [(first,"stock",300), (second,"stock",210)], 0
    for first, second in permutations("ABC", 2):
        prefix = f"{first}库存500件，{second}利润20元，"
        yield "不同指标", prefix + f"刚才看错了，{second}利润21.05元。", [
            (first,"stock",500), (second,"margin",2105)], 0
        yield "不同指标", prefix + "更正一下，库存300件。", [
            (first,"stock",300), (second,"margin",2000)], 0
        yield "异地", "华南仓：" + prefix + f"更正一下，{first}有300件。", [], 2
        yield "存疑", prefix + f"更正一下，{first}有300件，以上消息来源不明。", [], 2


def main():
    cat = Catalog()
    tally = Counter()
    seen = set()
    errors = []
    for label, text, expected, pending in cases():
        if text in seen:
            raise ValueError(text)
        seen.add(text)
        tally[label, "all"] += 1
        for policy in (8, CLAIM_POLICY):
            claims, held = parse_message(text, cat, "华东", policy=policy)
            got = [(f["sku"],f["metric"],f["claimed"]) for f in claims]
            if got == expected and len(held) == pending:
                tally[label,policy] += 1
            elif policy == CLAIM_POLICY:
                errors.append((text,got,len(held)))
    for label, kind in tally:
        if kind == "all":
            print(label, tally[label,8], tally[label,CLAIM_POLICY], tally[label,"all"])
    print("合计", sum(v for (k,i),v in tally.items() if i==8), len(seen)-len(errors), len(seen))
    if errors:
        for item in errors[:4]:
            print(item)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
