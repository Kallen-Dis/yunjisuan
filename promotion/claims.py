"""Conservative parsing of supported, declarative group-chat clauses."""
import re
from decimal import Decimal

# Match the entire clause. In particular, never take the tail of "不能卖" as "卖".
SPLIT = re.compile(r"([，,；;。！？!?\n])")
HEAD = re.compile(r"^(?:商品\s*)?([a-zA-Z])(?![a-zA-Z0-9_])\s*(?:的\s*)?[:：]?\s*")
STOCK = re.compile(r"(?:有|(?:可售库存|可售量|库存|可售)\s*(?:为|是|有|[:：])?)\s*([0-9]{1,12})\s*件")
LIMIT = re.compile(r"(?:活动)?(?:建议|可以|可)?(?:卖|销售|限量(?:为|是|提到|[:：])?)\s*([0-9]{1,12})\s*件")
MARGIN = re.compile(r"(?:单件|每件)?利润\s*(?:为|是|[:：])?\s*(-?[0-9]{1,10}(?:\.[0-9]{1,2})?)\s*元")
BUSINESS = re.compile(r"库存|限量|可售|销售|利润|卖|[0-9]\s*[元件]")


def area_prefix(clause, area):
    """Strip only a complete location prefix, keeping other qualifiers for rejection."""
    prefix = rf"{re.escape(area)}(?:地区|区域|区)?\s*(?:的\s*)?[:：]?\s*"
    if clause.startswith(area):
        return re.sub("^" + prefix, "", clause)
    head = HEAD.match(clause)
    if head:
        tail = clause[head.end():].removeprefix("在")
        if tail.startswith(area):
            return head[1] + re.sub("^" + prefix, "", tail)
    return clause


def parse_message(text, catalog, region):
    """Keep the area through a coordinated list; never infer across messages."""
    claims, unclear = [], []
    subjects = set()
    parts = SPLIT.split(text) + [""]
    area = region
    section = region
    line_start = True
    # Unavailable areas must not silently fall back to the current warehouse.
    areas = sorted(set(catalog.regions) | {"华北", "华中", "东北", "西南", "西北"}, key=len, reverse=True)
    for raw, stop in zip(parts[::2], parts[1::2]):
        original = clause = raw.strip()
        mentioned = [a for a in areas if a in clause]
        if mentioned:
            next_area = mentioned[0] if len(mentioned) == 1 else None
            if area != next_area:
                subjects.clear()
            area = next_area
            if area:
                clause = area_prefix(clause, area)
        # A region-only line labels the following rows up to a blank line
        # or the next heading. A regular sentence still has local scope.
        if line_start and stop == "\n":
            if not original:
                section = region
            elif mentioned and (not clause or (len(mentioned) > 1 and original.endswith((":", "：")))):
                section = area
        line_start = stop == "\n"
        if BUSINESS.search(clause):
            if area != region:
                result = ("地区与当前活动不一致" if mentioned and area else
                          f"沿用上文{area}，与当前活动地区不一致" if area else "请明确单一活动地区")
            else:
                result = parse_clause(clause, stop, subjects, catalog)
            if isinstance(result, dict):
                claims.append(result)
                subjects.add(result["sku"])
            else:
                unclear.append({"text": original, "reason": result})
                subjects.clear()
        else:
            head = HEAD.fullmatch(clause)
            if head and head[1].upper() in catalog.products:
                subjects.add(head[1].upper())
            else:
                subjects.clear()
        if stop not in ("，", ","):
            subjects.clear()
        if stop in ("。", "！", "!", "？", "?", "\n"):
            area = section
    return claims, unclear


def parse_clause(clause, stop, subjects, catalog):
    if stop in ("?", "？"):
        return "疑问句未作为事实采纳"
    head = HEAD.match(clause)
    sku = None
    if head:
        sku = head[1].upper()
        if sku not in catalog.products:
            return "未找到对应商品"
        clause = clause[head.end():]
    stock = STOCK.fullmatch(clause)
    limit = LIMIT.fullmatch(clause)
    margin = MARGIN.fullmatch(clause)
    if limit and int(limit[1]) == 0:
        return "限量必须大于零"
    if not (stock or limit or margin):
        return "请用肯定陈述写明商品、指标和数值"
    if not sku:
        if len(subjects) != 1:
            return "请明确对应的商品编号"
        sku = next(iter(subjects))
    if margin:
        return dict(sku=sku, metric="margin", claimed=int(Decimal(margin[1]) * 100))
    return dict(sku=sku, metric="stock" if stock else "quantity", claimed=int((stock or limit)[1]))
