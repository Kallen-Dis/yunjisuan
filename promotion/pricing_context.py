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


# Keep the historical vocabulary for replay. A fee component cannot be
# compared directly with the catalog's aggregate per-unit fee.
_CURRENT_LABELS = dict(
    _LABELS,
    price=rf"现价|卖价|零售价|定价(?=为|是|改|变|调|升|降|涨|[:：]|{_VALUE})|" + _LABELS["price"],
    cost="采购价|购入价|" + _LABELS["cost"],
)
_CURRENT_FIELDS = re.compile("|".join(f"(?P<{k}>{v})" for k, v in _CURRENT_LABELS.items()))
_CURRENT_QUALIFIER = re.compile(
    rf"(?:商品)?(?:[a-zA-Z](?:\d{{5}})?)?的?(?:{_CURRENT_FIELDS.pattern}){_AMOUNT.pattern}(?:/件|每件)?")
_COMPONENT = re.compile(
    r"佣金|税金|税款|税费|不计税|扣税|扣点|抽成|手续费|服务费|仓储费|包装费|物流费|运费|配送费|结算价|渠道费|平台费"
    r"|(?:降价|涨价|调价|改价|提价|折后只卖|券后只卖|折后只要|券后只要|现卖|现在卖)"
    rf"|(?:扣除?|扣掉|扣去|少收|少卖|多付|另付|另计|减去|减掉)(?:了|每件)?{_VALUE}(?:元|块|圆|%)")


def _unpriced_component(clause):
    if not _COMPONENT.search(clause):
        return False
    if re.fullmatch(r"(?:商品)?(?:[A-Za-z](?:\d{5})?)?的?(?:无需|不用|不必)(?:再|另|额外)?(?:付|承担|支付)"
                    r"(?:运费|佣金|手续费|配送费|税费|包装费|服务费)", clause):
        return False
    # Merely confirming the existing terms doesn't introduce another cost.
    if re.fullmatch(r"(?:商品)?(?:[A-Za-z](?:\d{5})?)?的?(?:运费|佣金|手续费|配送费|税费|包装费|服务费)"
                    r"(?:保持不变|没变|未变|不变|照旧)", clause):
        return False
    return bool(re.search(rf"{_VALUE}(?:元|块|圆|%)|\d|涨|升|改|调|新增|另|额外|承担|降|未知|待核|不含|未计|不计|加|扣|少收", clause))


def _different_basis(clause, product, discount, fields):
    if _DIFFERENT_RULE.search(clause):
        return True
    for field in fields.finditer(clause):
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


_OMITTED = re.compile(
    r"(?:不|未|没|没有)(?:再)?(?:考虑|抵扣|扣除|扣掉|扣减|计入|减掉|减去|算上|算入|算|含|包含|包括|计算|使用|发放?|用)?"
    r"(?:了|这张|本次的?)?(?:优惠券|通用券|券额|券费|券钱|券|优惠|"
    r"(?P<fee>佣金|手续费|服务费|税费?|平台扣点|抽成|物流费|运费|配送费|包装费))"
    r"|(?:用券|发券|抵扣优惠券)(?:之|以)前|(?:优惠券|券额|券费|券)(?:还)?(?:没|未)(?:扣|抵扣|算|用)")


# Policy 59 accepts both word orders, e.g. “还没减这次的券” and “佣金另算”.
# A missing fee matters even when this particular SKU receives no coupon.
_NEGATIVE = r"(?:还|尚|仍)?(?:没(?:有)?|未|不)"
_APPLY = r"(?:考虑|抵扣|扣除?|扣掉|扣减|减掉?|减去|算入|算上?|计入?|计算|包含|包括|含|用|使用|核算)"
_SEPARATE = r"(?:另外?|单独|分开|单)(?:行)?(?:计(?:算|入)?|算|扣除?|减去?)"
_THIS_TERM = (r"(?:(?:这次|此次|本次|本场|本轮|本期|当前|这张|这笔|该)(?:活动|促销)?的?)?"
              rf"(?:{_VALUE}(?:元|块钱?|圆)的?)?")


def _missing_term(term):
    return re.compile(rf"{_NEGATIVE}{_APPLY}了?{_THIS_TERM}(?:{term})"
                      rf"|{_NEGATIVE}(?:把|将){_THIS_TERM}(?:{term}){_APPLY}"
                      rf"|(?:{term})(?:部分)?(?:{_NEGATIVE}{_APPLY}|{_SEPARATE})")


_COUPON_MISSING = _missing_term(r"优惠券|通用券|满减券|券额|券费|券钱|券|优惠")
_FEE_MISSING = _missing_term(
    r"(?:平台的?|商家的?)?(?:佣金|手续费|服务费|税费?|扣点|抽成|物流费|运费|配送费|包装费|仓储费|平台费|渠道费)")
_SUBJECT = r"(?:商品)?(?:[a-zA-Z](?:\d{5})?)?的?"
_COUPON_APPLIED = re.compile(
    rf"{_SUBJECT}(?:已(?:经)?)?(?:扣除?|扣掉|减去|减掉)了?{_VALUE}(?:元|块钱?|圆)的?(?:优惠|通用)?券")
_COUPON_QUOTE = re.compile(
    rf"{_SUBJECT}(?:优惠|通用)?券(?:的)?(?:面额|面值|金额|额度)?"
    rf"(?:按|减了?|已?扣除?了?|为|是)(?P<amount>{_VALUE})(?:元|块钱?|圆)(?:抵扣|扣除?|减)?")
_COUPON_UNCLEAR = re.compile(
    r"(?:优惠|通用)?券(?:的)?(?:面额|面值|金额|额度)?(?:并?不是|并?非|不为)"
    r"|\d+\.\d{3,}(?:元|块钱?|圆)的?(?:优惠|通用)?券"
    r"|券[^,，。；;]{0,8}\d+\.\d{3,}(?:元|块钱?|圆)")
_PRICE_CORRECTION = re.compile(
    rf"(?:更正为?|纠正为?|修正为?|实际(?:是|为|应为|应是|按)|应该是|应为){_VALUE}(?:元|块钱?|圆)")
_SALE = re.compile(
    rf"(?P<item>(?:商品)?(?:[a-zA-Z](?:\d{{5}})?)?的?)"
    rf"(?:按(?:每件)?(?P<before>{_VALUE})(?:元|块钱?|圆)(?:每件|一件)?(?:出售|卖出?|销售)"
    rf"|(?:每件|一件)?卖出?(?P<after>{_VALUE})(?:元|块钱?|圆)(?:每件|一件)?)的?")


# Policy 64. A face value stated as “券按35算” is a price assumption,
# not a request to edit the coupon. Allow omitted units only after that label.
_COUPON_LABEL = r"(?:优惠|通用|单品)?券(?:的)?(?:额|面额|面值|金额|额度)?"
_COUPON_BASIS = re.compile(
    rf"{_SUBJECT}(?:{_COUPON_LABEL}(?:按照?|以)|(?:按照?|以){_COUPON_LABEL})"
    rf"(?:每件)?(?P<amount>{_VALUE})(?:元|块钱?|圆)?"
    r"(?:(?:计算|核算|算)(?:出来)?|计|抵扣|扣除?|减)?的?")
_GROUP = re.compile(
    r"(?:(?:以上|上述|前面|所有|全部|两者|这?[两二三四五]款)(?:商品|产品)?的?(?:利润)?(?:均|都)?|均|都)")
_NET_PRICE = re.compile(
    rf"^(?P<item>{_SUBJECT})(?:(?:券后|折后|用券后)(?:每件)?"
    rf"(?:价格|售价|单价|卖出?了?(?={_VALUE}(?:元|块|圆))|实付|支付|到手价?|成交价)"
    rf"|(?:每件)?(?:实际支付|成交价|实收|到手价?)(?=(?:是|为|[:：])?{_VALUE}(?:元|块|圆)))")
_SOLD = re.compile(rf"^(?P<item>{_SUBJECT})(?:每件)?卖出?了(?={_VALUE}(?:元|块|圆))")


def check_price_basis(text, claims, unclear, catalog, coupon, width, *, policy):
    """A margin only verifies against the same catalog and campaign terms."""
    margins = {c["sku"] for c in claims if c["metric"] == "margin"}
    if not margins:
        return claims, unclear
    fields = _CURRENT_FIELDS if policy >= 54 else _FIELDS
    qualifier = _CURRENT_QUALIFIER if policy >= 54 else _QUALIFIER
    held = set()
    covered = set()
    # A product carries over consecutive price fields, never a new sentence.
    scope = set()
    group = set()
    price_field = False
    for part in re.split(r"[,，]|([。;；!！?？\n])", text):
        if not part:
            continue
        clause = re.sub(r"\s+", "", part.translate(width))
        named = {s.upper() for s in _SKU.findall(clause)} & catalog.products.keys()
        if policy >= 64:
            if part in "。;；!！?？\n":
                group.clear()
            # “以上都没扣券” qualifies the preceding margins as a group.
            # An explicit SKU still limits the check to that product.
            plural = not named and _GROUP.match(clause)
            if plural:
                scope = group.copy() or margins
                clause = clause[plural.end():]
            elif "利润" in clause:
                group.update(named & margins)
            clause = _NET_PRICE.sub(r"\g<item>券后价", clause)
            clause = _SOLD.sub(r"\g<item>售价", clause)
        if policy >= 59:
            # The amount of an explicitly applied coupon was already checked
            # per SKU in _check_coupon. Don't treat it as a second charge.
            quote = _COUPON_QUOTE.fullmatch(clause)
            if policy >= 64 and not quote:
                quote = _COUPON_BASIS.fullmatch(clause)
            if quote or _COUPON_APPLIED.fullmatch(clause):
                scope = named or scope or margins
                price_field = True
                if quote:
                    whole, _, cents = quote["amount"].partition(".")
                    value = cn(whole)
                    for sku in margins & scope:
                        discount = coupon(sku) if callable(coupon) else coupon
                        if value is None or value * 100 + int(cents.ljust(2, "0")) != discount:
                            held.add(sku)
                covered.add(part.strip())
                continue
            sale = _SALE.fullmatch(clause)
            if sale:
                clause = sale["item"] + "售价" + (sale["before"] or sale["after"]) + "元"
        # An amount-only correction revises the preceding field. Following
        # a margin it belongs to the claim parser, not to the cost basis.
        changed = price_field and (_UPDATE.match(clause) or policy >= 59 and _PRICE_CORRECTION.match(clause))
        component = (policy >= 54 and _unpriced_component(clause)
                     or policy >= 59 and bool(_FEE_MISSING.search(clause) or _COUPON_UNCLEAR.search(clause)))
        excluded_coupon = policy >= 59 and bool(_COUPON_MISSING.search(clause))
        omissions = list(_OMITTED.finditer(clause)) if policy >= 57 else []
        price_field = component or excluded_coupon or bool(omissions) or bool(fields.search(clause))
        if not (price_field or _DIFFERENT_RULE.search(clause) or changed):
            scope = named if "利润" in clause else set()
            continue
        scope = named or scope or margins
        if scope <= margins and qualifier.fullmatch(clause):
            covered.add(part.strip())
        for sku in margins & scope:
            discount = coupon(sku) if callable(coupon) else coupon
            if excluded_coupon and discount == 0 and _COUPON_MISSING.fullmatch(clause):
                continue
            if (changed or component or (excluded_coupon and discount != 0)
                    or any(m["fee"] or discount != 0 for m in omissions)
                    or _different_basis(clause, catalog.products[sku], discount, fields)):
                held.add(sku)
                covered.add(part.strip())
    kept = [c for c in claims if c["metric"] != "margin" or c["sku"] not in held]
    notes = [u for u in unclear if not (u["text"] in covered and u["reason"] == "请用肯定陈述写明商品、指标和数值")]
    if not held:
        return kept, notes
    names = "、".join(sorted(held))
    notes.append(dict(text=text, reason=f"商品 {names} 的利润计算条件与当前活动不一致或尚未明确，暂不采纳。请核对售价、成本、费用和优惠方式"))
    return kept, notes
