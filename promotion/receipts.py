"""Resolve current warehouse quantities before a stock observation can be used."""
import re

from .count_language import _COUNT_AREA, _REPORT_NAME, _QUANTITY
from .speech import cn


# One clause owns its quantity. A change of area clears the inherited product.
_NUMBER = re.compile(rf"(?P<n>{_QUANTITY})件")
_HISTORY = re.compile(
    r"过去|原先|原来|上一[轮次回天]|上次|此前|之前|先前|原本|原有|以为|昨日|昨天|"
    r"旧(?:记录|数据|数|库存|单)|[账帐]面|毛库存|总库存|未扣|没扣|误报|旧值|上周")
_SOURCE = re.compile(r"复点|盘点|清点|实盘|盘库|重新核实|仓库(?:反馈|确认|通知|复核)")
_NOW = re.compile(r"这[轮次]|本[轮次]|现(?:在|为)|当前|目前|最新|实际|最终|更新|修正")
_SELLABLE = re.compile(r"可售|可以卖|可卖|能卖|能发|可以发|只够发|最多只能发|可供")
_SKIP = re.compile(
    r"如果|假[如设]|要是|举例|例如|假定|比如|模拟|[?？吗呢]|能否|是否|听说|传闻|据说|"
    r"可能|估计|预计|明天|到货|在途|计划|预测|撤回|撤销|取消|作废|待核|尚未|未确认|"
    r"未核实|还没|不确定|不要按|疑似|据称|建议|样例|示例|限量|价格|利润|预算|预留|活动|"
    r"满减|金额|优惠|追加|发券|分配|售出|出库|已卖|退货|坏损|报损|订单|已售|卖掉|"
    r"调往|调拨|调出|转出|安排|约有|预计|大约|至少|不足|最多(?!只能发)|不超过|锁定了|已锁|(?:扣除|扣掉|扣减)|[元￥%]|[0-9] +[0-9]|[.．][0-9]|[-负]")
# Consume the whole statement, not just the digit following an inventory word.
_LABEL = re.compile(
    r"商品|货品|产品|款|仓库(?!存)|仓|库房|反馈|说明|报数|收到|显示|报告|库存|现货|件数|"
    r"可售|可卖|可供|可以卖|能够卖|能卖|能发|可以发|只够发|可发|只能发|发出|数量|余量|"
    r"盘点|复点|实盘|清点|盘库|核实|复核|确认|核对|结果|更新|更正|修正|调整|改成|改为|"
    r"截至|今天|刚刚|刚|已经|重新|再次|经|过|后|完毕|完成|完|本轮|这轮|这次|本次|当前|"
    r"现在|现为|目前|最新|实际|最后|最终|确实|最多|仅剩|只有|只剩|还剩|剩余|剩下|剩|"
    r"仅有|共计|合计|为|是|有|共|已|量|数|值|仅|的|出|还|只|[：:]")
_SIGNOFF = re.compile(r"(?:可售量|库存|件数|数量)?请?以(?:此|这个|本次|最新)(?:数量|数字|记录|数据|件数)?为准")


# Treat the completion of a physical count as a boundary, not as a second
# quantity. Only join it to an explicit saleable quantity in the same clause.
_COMPLETED = re.compile(
    r"(复点|清点|盘点|实盘|盘库)(?:已(?:经)?)?"
    r"(?:(?:完成|完毕|结束|完)(?:之|以|过)?后?|(?:之|以|过)?后)"
    r"([，,]?)\s*(?:剩余|现有)?(?=(?:可售|可卖|可供|能卖|能发)(?:量|数)?(?:为|是)?"
    rf"{_QUANTITY}件)")


def completed_count(text):
    return _COMPLETED.sub(r"\1后\2", text)


def read_receipt(text, region, width):
    """Return current counts, unresolvable SKUs, and evidence of physical count.

    Ordinary claims, transfers and transactions stay with the original parsers.
    A historical figure cannot validate or overwrite a later current count.
    """
    raw = completed_count(text.translate(width))
    if not ("件" in raw and _NUMBER.search(raw)) or _SKIP.search(raw):
        return {}, set(), set(), set()
    raw = re.sub(r"(?<![A-Za-z0-9])([A-Ea-e])\s+(?=[0-9]+件)", r"\1:", raw)
    raw = re.sub(r"[ \t]+", "", raw)
    if not (_SOURCE.search(raw) or _COUNT_AREA.search(raw)):
        return {}, set(), set(), set()
    area, item = region, None
    rows, pending, sources = {}, set(), set()
    source = False
    previous = set()
    qualified = set()
    for part in re.split(r"[,，;；。!！\n]+", raw):
        if not part:
            continue
        areas = set(_COUNT_AREA.findall(part))
        names = _REPORT_NAME.findall(part)
        if len(areas) > 1 or len(names) > 1:
            return {}, set(), set(), set()
        if areas and area not in areas:
            area, item, source = next(iter(areas)), None, False
        if names:
            item = names[0].upper()
        if area != region:
            continue
        if _SIGNOFF.fullmatch(part):
            qualified.add(item)
            continue
        values = list(_NUMBER.finditer(part))
        if _HISTORY.search(part):
            if len(values) > 1 or _NOW.search(part) and not re.search("请勿|不要|别再", part):
                return {}, set(), set(), set()
            if item and not re.search(r"调拨|退货|售出|已售|出库", part):
                previous.add(item)
            continue
        if _SOURCE.search(part):
            source = True
        rest = _COUNT_AREA.sub("", _REPORT_NAME.sub("", _NUMBER.sub("", part)))
        if _LABEL.sub("", rest) or len(values) > 1:
            return {}, set(), set(), set()
        if not values:
            continue
        if not item:
            return {}, set(), set(), set()
        sellable = bool(_SELLABLE.search(part))
        if not (sellable or source or "库存" in part):
            return {}, set(), set(), set()
        n = cn(values[0]["n"])
        if n is None or not 0 <= n <= 999999999:
            pending.add(item)
            continue
        if source:
            sources.add(item)
        current = bool(_NOW.search(part))
        if current or sellable:
            qualified.add(item)
        rows.setdefault(item, []).append((n, current, sellable))
    result, revisions = {}, set()
    for sku, facts in rows.items():
        # Prefer an explicitly updated sellable amount over a physical total.
        latest = {n for n, now, sale in facts if now}
        distinct = {n for n, _, _ in facts}
        if len(distinct) == 1 and (sku in qualified or sku in previous):
            result[sku] = distinct.pop()
        elif len(latest) == 1 and (any(sale for _, now, sale in facts if now) or sku in sources):
            result[sku] = next(iter(latest))
        elif len(distinct) > 1:
            pending.add(sku)
        if sku in previous or (len(facts) > 1 and latest):
            revisions.add(sku)
    return result, pending, sources, revisions
