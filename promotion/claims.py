"""Conservative parsing of supported, declarative group-chat clauses."""
import re
from decimal import Decimal

# Match the entire clause. In particular, never take the tail of "不能卖" as "卖".
SPLIT = re.compile(r"([，,；;。！？!?\n])")
HEAD = re.compile(r"^(?:商品\s*)?([a-zA-Z])(?![a-zA-Z0-9_])\s*")
STOCK = re.compile(r"(?:可售|有|库存(?:为|是|有)?)\s*([0-9]{1,12})\s*件")
LIMIT = re.compile(r"(?:活动)?(?:建议|可以|可)?(?:卖|销售|限量(?:为|提到)?)\s*([0-9]{1,12})\s*件")
MARGIN = re.compile(r"(?:单件)?利润(?:为|是)?\s*(-?[0-9]{1,10}(?:\.[0-9]{1,2})?)\s*元")
BUSINESS = re.compile(r"库存|限量|可售|销售|利润|卖|[0-9]\s*[元件]")


def parse_message(text, catalog, region):
    claims, unclear = [], []
    subjects = set()
    parts = SPLIT.split(text) + [""]
    for raw, stop in zip(parts[::2], parts[1::2]):
        clause = raw.strip()
        if clause:
            result = parse_clause(clause, stop, subjects, catalog, region)
            if isinstance(result, dict):
                claims.append(result)
                subjects.add(result["sku"])
            elif result:
                unclear.append({"text": clause, "reason": result})
                subjects.clear()
        if stop not in ("，", ",") or not clause or not BUSINESS.search(clause):
            subjects.clear()
    return claims, unclear


def parse_clause(clause, stop, subjects, catalog, region):
    if not BUSINESS.search(clause):
        return None
    if stop in ("?", "？"):
        return "疑问句未作为事实采纳"
    for area in catalog.regions:
        if clause.startswith(area):
            if area != region:
                return "地区与当前活动不一致"
            clause = clause[len(area):].strip()
            break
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
        if not limit or len(subjects) != 1:
            return "请明确对应的商品编号"
        sku = next(iter(subjects))
    if margin:
        return dict(sku=sku, metric="margin", claimed=int(Decimal(margin[1]) * 100))
    return dict(sku=sku, metric="stock" if stock else "quantity", claimed=int((stock or limit)[1]))
