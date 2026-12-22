"""Conservative, whole-sentence grammar for warehouse messages."""

import re
import unicodedata

DIGITS = "零一二三四五六七八九"
NUM = r"(?:[0-9]{1,9}|[零一二三四五六七八九十百千万两]{1,12})"
PATTERN = re.compile(
    rf"(?:(华东|华南)(?:仓库|仓)?[：:,]?)?(?:仓库说|仓库反馈|仓库确认|仓库报|库房说|库房反馈)?"
    rf"(?:商品)?([A-E])(?:的)?(?:库存还剩|还剩下|还剩|剩下|还有|库存剩|剩余可售|剩余|库存有|现有|库存是|有|库存|可售)({NUM})件"
    rf"(?:[,，;；](?:活动)?(?:先|就)?(?:按|打算卖|准备卖|计划卖|可以卖|可卖|计划上架|限量|卖)({NUM})件(?:卖|上架|开卖)?(?:吧)?)?[。.!！]?"
)


def cn(s):
    if s.isascii():
        return int(s)
    s = s.replace("两", "二")
    if s == "零":
        return 0
    # Reject ambiguous readings such as 一百二 or 五千三.
    m = re.fullmatch(
        r"([一二三四五六七八九]千)?(零?[一二三四五六七八九]百)?(零?[一二三四五六七八九]?十)?(零?[一二三四五六七八九])?",
        s,
    )
    if not m:
        return None
    value = 0
    last = None
    for scale, part in zip((1000, 100, 10, 1), m.groups()):
        if not part:
            continue
        gap = last is not None and last > 10 * scale
        if part.startswith("零") != gap or (
            last and part.endswith("十") and part.lstrip("零") == "十"
        ):
            return None
        digit = part.lstrip("零")[0]
        value += (1 if digit == "十" else DIGITS.index(digit)) * scale
        last = scale
    return value


def warehouse_match(text):
    normalized = unicodedata.normalize("NFKC", text.strip())
    # Never turn two separate numbers into a new value.
    if re.search(r"(?<=[0-9零一二三四五六七八九十百千万两])[ \t]+(?=[0-9零一二三四五六七八九十百千万两])", normalized):
        return None
    return PATTERN.fullmatch(re.sub(r"[ \t]+", "", normalized))


def warehouse(text, catalog, region):
    m = warehouse_match(text)
    if not m:
        return []
    area, sku, stock, amount = m.groups()
    if area and area != region or sku not in catalog.products:
        return []
    n = cn(stock)
    if n is None or amount and not cn(amount):
        return []
    items = [dict(sku=sku, metric="stock", claimed=n)]
    if amount:
        items.append(dict(sku=sku, metric="quantity", claimed=cn(amount)))
    return items
