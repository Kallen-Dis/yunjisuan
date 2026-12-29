"""Check the price assumptions accompanying a reported unit margin."""
import re

from .speech import cn


_SKU = re.compile(r"(?<![A-Za-z0-9])([a-zA-Z](?:\d{5})?)(?![a-zA-Z0-9])")
_VALUE = r"(?:[0-9]{1,12}(?:\.[0-9]{1,2})?|[零一二三四五六七八九十百千万两]{1,12})"
_LABELS = {
    "price": "销售单价|商品售价|销售价|标价|原价|售价|单价|销售价格|价格",
    "cost": "采购成本|进货价|进价|成本价|成本",
    "fee": "单件费用|每件费用|履约费|费用",
    "pay": "券后价|折后价|实付价格|实付价|实付|到手价",
    "discount": "优惠金额|优惠额|优惠(?!券)|每件减",
}
_FIELDS = re.compile("|".join(f"(?P<{k}>{v})" for k, v in _LABELS.items()))
_AMOUNT = re.compile(rf"(?:为|是|按|[:：])?({_VALUE})(?:元|块钱?|圆)?(?![\d.])")
_DIFFERENT_RULE = re.compile(
    rf"满{_VALUE}元?(?:立|再)?减|(?:打|按)?{_VALUE}折|第二件半价|买{_VALUE}送"
    r"|(?:未|没有?|不)(?:计入?|包含|含|算|扣除?|减去)(?:了)?(?:成本|费用|运费|配送费|优惠券|券额?)"
    r"|(?:额外|再|另|多|追加|叠加|新增)(?:每件|再|行)?(?:减|优惠|补贴|收取?|扣除?|支付|花|加收)"
    rf"|加收|(?:运费|配送费|手续费|佣金|税费|补贴)(?:每件|另算|为|是|增加|上涨|降低|{_VALUE})")
_QUALIFIER = re.compile(
    rf"(?:商品)?(?:[a-zA-Z](?:\d{{5}})?)?的?(?:{_FIELDS.pattern}){_AMOUNT.pattern}(?:/件|每件)?")
_UPDATE = re.compile(rf"(?:目前|现在|改为|改成|改到|调到|现为|涨到|降到)(?:为|是)?{_VALUE}元")


def _different_basis(clause, product, discount):
    if _DIFFERENT_RULE.search(clause):
        return True
    for field in _FIELDS.finditer(clause):
        tail = clause[field.end():]
        if tail in ("不变", "保持不变", "没变", "未变", "不调整", "照旧", "维持原值"):
            continue
        amount = _AMOUNT.match(tail)
        if not amount:
            # No amount is safe only when the ordinary catalog basis is explicit.
            # Unknown or revised inputs cannot support a verified margin.
            if not tail and re.search(r"(?:已扣除|已减去|已计入|已包含|已含|沿用原|按当前)$",
                                      clause[:field.start()]):
                continue
            return True
        whole, _, fraction = amount[1].partition(".")
        major = cn(whole)
        if major is None or tail[amount.end():] not in ('', '/件', '每件', '不变', '时', '后'):
            return True
        key = field.lastgroup
        if key == "pay":
            expected = product["price"] - discount if discount is not None else None
        elif key == "discount":
            expected = discount
        else:
            expected = product[key]
        if major * 100 + int(fraction.ljust(2, "0")) != expected:
            return True
    return False


def check_price_basis(text, claims, unclear, catalog, coupon, width):
    """A margin only verifies against the same catalog and campaign terms."""
    margins = {c["sku"] for c in claims if c["metric"] == "margin"}
    if not margins:
        return claims, unclear
    held = set()
    covered = set()
    # A product carries over consecutive price fields, never a new sentence.
    scope = set()
    price_field = False
    for part in re.split(r"[,，]|([。;；!！?？\n])", text):
        if not part:
            continue
        clause = re.sub(r"\s+", "", part.translate(width))
        named = {s.upper() for s in _SKU.findall(clause)} & catalog.products.keys()
        # An amount-only correction revises the preceding field. Following
        # a margin it belongs to the claim parser, not to the cost basis.
        changed = price_field and _UPDATE.match(clause)
        price_field = bool(_FIELDS.search(clause))
        if not (price_field or _DIFFERENT_RULE.search(clause) or changed):
            scope = named if "利润" in clause else set()
            continue
        scope = named or scope or margins
        if scope <= margins and _QUALIFIER.fullmatch(clause):
            covered.add(part.strip())
        for sku in margins & scope:
            discount = coupon(sku) if callable(coupon) else coupon
            if changed or _different_basis(clause, catalog.products[sku], discount):
                held.add(sku)
                covered.add(part.strip())
    kept = [c for c in claims if c["metric"] != "margin" or c["sku"] not in held]
    notes = [u for u in unclear if not (u["text"] in covered and u["reason"] == "请用肯定陈述写明商品、指标和数值")]
    if not held:
        return kept, notes
    names = "、".join(sorted(held))
    notes.append(dict(text=text, reason=f"商品 {names} 的利润计算条件与当前活动不一致或尚未明确，暂不采纳。请核对售价、成本、费用和优惠方式"))
    return kept, notes
