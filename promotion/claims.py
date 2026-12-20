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


AREA_SUFFIX = r"(?:地区|区域|区)?\s*(?:仓库|仓)?"
# Only strip explicit labels and harmless report annotations. Unknown warehouse
# names, multiple areas and unrecognised qualifications require clarification.
HEADING = re.compile(
    r"^(?P<prefix>(?:当前|活动)?(?:地区|区域)\s*[:：]?\s*)?"
    r"(?P<label>(?:[^:：;；。\n（(]|[（(][^）)\n]*[）)])+?)(?:[:：]\s*|(?<=[】\]])\s*|"
    r"(?<=仓)\s*(?=(?:商品)?[a-zA-Z])|(?<=仓库)(?=(?:商品)?[a-zA-Z])|"
    r"[,，\s]+(?=(?:商品)?[a-zA-Z])|$)"
)
ANNOTATION = re.compile(
    r"(?:[（(](?:今日|今天|已核实|件|单位[:：]?件|第[一二三四五六七八九十0-9]+批)[）)]"
    r"|(?:[0-9]{4}[年./-])?[0-9]{1,2}[月./-][0-9]{1,2}日?)$"
)


# Preserve the original message for replay. Translate only the full-width
# forms of letters, digits and decimal signs used by the supported grammar.
WIDTH = {n + 0xFEE0: n for n in range(33, 127) if chr(n).isalnum() or chr(n) in ".-"}
TAG = re.compile(r"(?:是?真的|对|是|正确|准确|确定|属实|没错|可以|合理)(?:吗|么|吧)|对不对|是不是(?:真的)?")
UNCERTAIN = re.compile(r"(?:暂时?|尚|还)?(?:未|没(?:有)?)(?:核实|确认)|(?:暂时?)?不确定|待(?:核实|确认)")


def report_lines(text, areas):
    """An explicit new heading may start after a sentence on the same line."""
    for line in text.splitlines():
        start = 0
        for boundary in re.finditer(r"[，,；;。！？!?]\s*", line):
            if line[boundary.start()] in "，," and not re.search(r"[件元]\s*$", line[start:boundary.start()]):
                continue  # Do not split a joint heading such as 华东，华南.
            tail = line[boundary.end():]
            heading = HEADING.match(tail.translate(WIDTH))
            if not heading:
                continue
            label = heading["label"]
            explicit = heading[0].rstrip().endswith((":", "：", "】", "]"))
            # An SKU with a colon (B库存：150件) continues the current area.
            warehouse = "仓" in label and heading.end() < len(tail)
            if heading["prefix"] or warehouse or (explicit and ("仓" in label or any(a in label for a in areas))):
                yield line[start:boundary.end()]
                start = boundary.end()
        yield line[start:]


def section_lines(text, areas, region):
    """A heading applies to all pasted rows, including a first row on the same line."""
    section = region
    for line in report_lines(text, areas):
        line = line.strip()
        if not line:
            section = region
            continue
        heading = HEADING.match(line.translate(WIDTH))
        if heading:
            raw = heading["label"]
            label = re.sub(r"\s+", "", raw).strip("【】[]")
            label = ANNOTATION.sub("", label).rstrip("-—")
            names = [a for a in areas if a in label]
            inline = heading.end() < len(line) and not heading[0].rstrip().endswith((":", "：", "】", "]"))
            if inline and label in areas and not heading["prefix"]:
                # A bare inline area applies to this sentence, not the next row.
                yield line, section
                continue
            if len(names) == 1 and re.fullmatch(
                    rf"{re.escape(names[0])}(?:{AREA_SUFFIX}|库)(?:的)?[-—]?(?:可售)?"
                    r"(?:库存(?:清单|情况|明细|表|如下)?)?", label):
                section = names[0]
                line = line[heading.end():].strip()
            elif (heading["prefix"] or "仓" in label or len(names) > 1 or
                  (names and ("库存" in label or "区域" in label or "地区" in label))):
                # A product assertion (e.g. A在华南仓库存120件) is not a heading.
                if not re.search(r"[0-9]\s*[件元]", raw) and not re.match(r"(?:商品)?[a-zA-Z]在", raw):
                    section = None
                    line = line[heading.end():].strip()
        if line:
            yield line, section


def area_prefix(clause, area):
    """Strip only a complete location prefix, keeping other qualifiers for rejection."""
    prefix = rf"{re.escape(area)}{AREA_SUFFIX}\s*(?:的\s*)?[:：]?\s*"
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
    areas = sorted(set(catalog.regions) | {"华北", "华中", "东北", "西南", "西北"}, key=len, reverse=True)
    for line, section in section_lines(text, areas, region):
        parse_line(line, section, areas, catalog, region, claims, unclear)
    return claims, unclear


def parse_line(line, section, areas, catalog, region, claims, unclear):
    subjects = set()
    parts = SPLIT.split(line) + [""]
    area = section
    # A detached confirmation question qualifies its comma-linked statement.
    # Do not carry it across a semicolon, sentence boundary or warehouse title.
    group_start = 0
    qualified = {}
    for i in range(0, len(parts) - 1, 2):
        ending = parts[i + 1]
        tail = re.sub(r"\s+", "", parts[i])
        if i > group_start and (TAG.fullmatch(tail) or UNCERTAIN.fullmatch(tail)):
            reason = "疑问句未作为事实采纳" if TAG.fullmatch(tail) else "消息注明尚未核实，未作为事实采纳"
            qualified.update(dict.fromkeys(range(group_start, i, 2), reason))
            group_start = i + 2
        if ending not in ("，", ","):
            group_start = i + 2
    for i in range(0, len(parts) - 1, 2):
        original, stop = parts[i].strip(), parts[i + 1]
        clause = original.translate(WIDTH)
        mentioned = [a for a in areas if a in clause]
        if mentioned:
            next_area = mentioned[0] if len(mentioned) == 1 else None
            if area != next_area:
                subjects.clear()
            area = next_area
            if area:
                clause = area_prefix(clause, area)
        if BUSINESS.search(clause):
            if area != region:
                result = ("地区与当前活动不一致" if mentioned and area else
                          f"沿用上文{area}，与当前活动地区不一致" if area else "请明确单一活动地区")
            elif i in qualified:
                result = qualified[i]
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
