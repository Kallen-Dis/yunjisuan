"""Conservative parsing of supported, declarative group-chat clauses."""
import re
from decimal import Decimal

# Match the entire clause. In particular, never take the tail of "不能卖" as "卖".
SPLIT = re.compile(r"([，,；;。！？!?\n])")
HEAD = re.compile(r"^(?:商品\s*)?([a-zA-Z])(?![a-zA-Z0-9_])\s*(?:的\s*)?[:：]?\s*")
# Preserve the original grammar for single-letter snapshots and their archives.
NUMBERED_HEAD = re.compile(r"^(?:商品\s*)?([a-zA-Z](?:[0-9]{5})?)(?![a-zA-Z0-9_])\s*(?:的\s*)?[:：]?\s*")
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


# A qualifier may repeat the metric, e.g. “P00043有201件，库存待核实”.
# Only the new catalog grammar changes, so historical SIM-001 logs still replay.
NUMBERED_SUBJECT = (
    r"(?:以上|上述|这些|该|此)?"
    r"(?:库存|可售量|限量|数量|利润|消息|数据|数值|信息|说法|数字)?"
    r"(?:均|都|全部)?"
)
NUMBERED_QUALIFIER = re.compile(
    NUMBERED_SUBJECT + r"(?:实际|目前|暂时?|尚|还|仍)?"
    r"(?:(?:未(?:经)?|没(?:有)?|有?待)(?:核实|确认)|不确定|仅供参考)"
)
NUMBERED_QUESTION = re.compile(
    NUMBERED_SUBJECT + rf"(?:{TAG.pattern}|是否(?:属实|正确|准确|已确认|已核实|可靠|为真))"
)


# The parser version is part of new session traces. Older logs are validated
# with exactly the clause boundaries and qualifier rules used when recorded.
CLAIM_POLICY = 79
# A report status describes its section. A warehouse heading changes location
# only. An explicit confirmation or a blank line ends a pending section.
HEDGED = re.compile(
    r"(?:但(?:是)?|不过)?(?:以下|下列|下面|以上|上述|这些|该|此|这批)?"
    r"(?:库存|数据|信息|数字|结果|数量|消息|内容)?(?:均|都|全部)?"
    r"(?:(?:尚|还|仍)?未(?:得到|完成|经过)(?:核实|确认|查证)|"
    r"待定|存疑|有待查证|仅供估算|未经证实|听说|据说|传闻|听说的|待复核|尚待复核|仅为估计)"
)
PENDING_REASON = "消息注明尚未核实，未作为事实采纳"
NOTICE = re.compile(
    r"(?:但(?:是)?|不过)?(?:以下|下列|下面|以上|上述|这些|该|此|这批)?"
    r"(?:商品)?(?:库存|可售量|限量|数量|利润|消息|数据|数值|信息|说法|数字|内容|结果|报价)?"
    r"(?:均|都|全部)?(?:实际|目前|现在|暂时?)?(?:尚|还|仍)?"
    r"(?:(?:未(?:经)?|没(?:有)?|有?待|需(?:要)?|在)(?:核实|核对|确认|查证)(?:中)?|"
    r"(?:核实|核对|确认)中|不确定|仅供参考|以系统为准)"
)


CONFIRMED = re.compile(r"(?:以下|下列|上述|这些)?(?:库存|消息|数据|信息|数字|结果)?(?:均|都)?已(?:确认|核实|核对)")


# Conditional examples and explicit corrections never constitute fresh facts.
TENTATIVE = re.compile(
    r"(?:但(?:是)?|不过)?(?:以下|下列|下面|以上|上述|这些|这批)?"
    r"(?:商品)?(?:库存|数据|信息|数量|报价|数字|结果|说法|内容|消息)?"
    r"(?:都|均|全部)?(?:仅|只)?(?:为|是|属)?"
    r"(?:假设|假如|假定|示例|举例|预计|估计|若|如果|例如|比如|要是|倘若|推测|猜测|估算值?|预估值?|预测值?|暂估值?|"
    r"有误|作废|不准确|不属实|待更正|已过期|不可信|未经核验|有待核验|未核验|不要采信|请勿采信)"
)
CONDITIONAL = re.compile(r"^(?:如果|假设|假如|假定|比如|例如|举例|要是|若是?|倘若|据说|听说|传闻|预计|估计)")
END_NOTE = re.compile(r"(?:^|(?<=[。！？!?\n；;，,]))[ \t]*(?:以上|上述|这些|前述|上面|前面)[^。！？!?\n，,；;：:]{0,22}(?=[。！？!?\n；;]|$)")


def confirmed(label, policy):
    return CONFIRMED.fullmatch(label) or (policy >= 4 and re.fullmatch(
        r"(?:以下|下列|这些)?(?:库存|消息|数据|信息|数字|结果)?(?:都|均)?"
        r"(?:已经(?:确认|核实|核对)|(?:确认|核实|核对)完毕)", label))


def notice(label, policy):
    if policy >= 7:
        from .qualifiers import QUALIFIER
        if QUALIFIER.fullmatch(label):
            return True
    if policy >= 6:
        from .spoken import HOLD
        if HOLD.fullmatch(label):
            return True
    if policy >= 4:
        label = re.sub(r"^(?:以上|上述|这些|前述|上面|前面)(?:的|[两一二三四五六七八九十0-9]+条)?", "以上", label)
        label = label.replace("库存数据", "数据")
    return (NOTICE.fullmatch(label) or (policy >= 3 and HEDGED.fullmatch(label))
            or (policy >= 4 and TENTATIVE.fullmatch(label)))


def report_sections(text, policy):
    """A standalone backward qualifier scopes only its preceding paragraph."""
    if policy < 4:
        yield text, False
        return
    for paragraph in re.split(r"\n[ \t]*\n", text.replace("\r\n", "\n").replace("\r", "\n")):
        yield None, False  # A blank line starts a new inventory scope.
        start = 0
        footer = END_NOTE
        if policy >= 7:
            from .qualifiers import FOOTER
            footer = FOOTER
        for note in footer.finditer(paragraph):
            if note.start() > start and notice(re.sub(r"\s+", "", note[0]), policy):
                previous = paragraph[start:note.start()]
                if policy >= 7:
                    from .qualifiers import scope_start
                    boundary = scope_start(previous, re.sub(r"\s+", "", note[0]))
                    if boundary:
                        yield previous[:boundary].strip(), False
                        previous = previous[boundary:]
                yield previous.strip(), True
                start = note.end()
        if start < len(paragraph):
            yield paragraph[start:].lstrip("。！？!?；; \t\n"), False


def unknown_heading(heading, policy):
    """A named section outside the supported area grammar cannot inherit the default."""
    if not heading or not heading[0].rstrip().endswith((":", "：", "]", "】")):
        return False
    label = heading["label"].strip("【】[] ")
    remainder = heading.string[heading.end():].lstrip()
    if remainder and re.match(r"[-+0-9]", remainder):
        return False  # E.g. 建议限量：200件 is a metric, not a section.
    if not re.fullmatch(r"[\u3400-\u9fff]{2,16}", label):
        return False
    return not confirmed(label, policy) and not re.fullmatch(
        r"(?:以下|当前|已确认|已核实)?(?:商品)?(?:可售库存|库存|可售量|限量|可售|利润|单件利润|每件利润|数据|清单|信息|库存表|库存明细|库存清单)?",
        label,
    )


def _warehouse_label(label, policy):
    # A warehousing fee is a cost, not a change of warehouse.
    return "仓" in (label.replace("仓储费", "") if policy >= 54 else label)


def report_lines(text, areas, policy):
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
            warehouse = _warehouse_label(label, policy) and heading.end() < len(tail)
            state = label.strip("【】[] ")
            status = policy >= 3 and explicit and (
                confirmed(state, policy) or notice(state, policy))
            if (status or heading["prefix"] or warehouse or (policy >= 2 and unknown_heading(heading, policy))
                    or (explicit and (_warehouse_label(label, policy) or any(a in label for a in areas)))):
                yield line[start:boundary.end()]
                start = boundary.end()
        yield line[start:]


def split_headers(text, areas, policy):
    """Read consecutive explicit status/location labels in either order."""
    for line in report_lines(text, areas, policy):
        if policy >= 3:
            line = line.strip()
            while line:
                match = HEADING.match(line.translate(WIDTH))
                if not match or not match[0].rstrip().endswith((":", "：", "】", "]")):
                    break
                name = re.sub(r"\s+", "", match["label"]).strip("【】[]")
                if not (notice(name, policy) or confirmed(name, policy)
                        or any(a in name for a in areas) or _warehouse_label(name, policy) or match["prefix"]):
                    break
                rest = line[match.end():].strip()
                if not rest or re.match(r"[-+0-9０-９]", rest):
                    break
                yield line[:match.end()]
                line = rest
        yield line


def scoped_lines(text, areas, policy):
    for segment, annotated in report_sections(text, policy):
        if segment is None:
            yield "", False
        else:
            for line in split_headers(segment, areas, policy):
                yield line, annotated


def section_lines(text, areas, region, pattern, policy):
    """A heading applies to all pasted rows, including a first row on the same line."""
    section = region
    pending_section = False
    for line, annotated in scoped_lines(text, areas, policy):
        line = line.strip()
        if not line:
            section = region
            pending_section = False
            continue
        heading = HEADING.match(line.translate(WIDTH))
        if policy >= 12 and heading and heading["label"].endswith("商品"):
            # Keep 商品 with its SKU when a warehouse label runs into the item.
            matched = re.match(r"^(.{1,10}?仓(?:库)?)\s*(?=商品\s*[A-Za-z])", line.translate(WIDTH))
            if matched and any(matched[1] == a + suffix for a in areas for suffix in ("仓", "仓库")):
                line = line[:matched.end()] + "：" + line[matched.end():]
                heading = HEADING.match(line.translate(WIDTH))
        if heading:
            raw = heading["label"]
            label = re.sub(r"\s+", "", raw).strip("【】[]")
            label = ANNOTATION.sub("", label).rstrip("-—")
            names = [a for a in areas if a in label]
            inline = heading.end() < len(line) and not heading[0].rstrip().endswith((":", "：", "】", "]"))
            if policy >= 2 and notice(label, policy) and not inline:
                pending_section = True
                line = line[heading.end():].strip()
                if line:
                    yield line, section, True
                continue
            if policy >= 2 and confirmed(label, policy) and not inline:
                pending_section = False
                line = line[heading.end():].strip()
                if line:
                    yield line, section, annotated
                continue
            if inline and label in areas and not heading["prefix"]:
                # A bare inline area applies to this sentence, not the next row.
                yield line, section, pending_section or annotated
                continue
            if len(names) == 1 and re.fullmatch(
                    rf"{re.escape(names[0])}(?:{AREA_SUFFIX}|库)(?:的)?[-—]?(?:可售)?"
                    r"(?:库存(?:清单|情况|明细|表|如下)?)?", label):
                section = names[0]
                if policy < 3:
                    pending_section = False
                line = line[heading.end():].strip()
            elif (heading["prefix"] or _warehouse_label(label, policy) or len(names) > 1 or
                  (policy >= 2 and unknown_heading(heading, policy)) or
                  (names and ("库存" in label or "区域" in label or "地区" in label))):
                # A product assertion (e.g. A在华南仓库存120件) is not a heading.
                if policy >= 6:
                    from .spoken import units
                    raw = units(raw)
                if not re.search(r"[0-9]\s*[件元]", raw) and not re.match(r"(?:商品)?[a-zA-Z]在", raw) and not (
                        pattern is NUMBERED_HEAD and re.match(r"(?:商品)?[a-zA-Z][0-9]{5}在", raw)):
                    section = None
                    if policy < 3:
                        pending_section = False
                    line = line[heading.end():].strip()
        if line:
            yield line, section, pending_section or annotated


def area_prefix(clause, area, pattern, policy):
    """Strip only a complete location prefix, keeping other qualifiers for rejection."""
    prefix = rf"{re.escape(area)}{AREA_SUFFIX}\s*(?:的\s*)?[:：]?\s*"
    if clause.startswith(area):
        return re.sub("^" + prefix, "", clause)
    head = pattern.match(clause)
    if head:
        tail = clause[head.end():].removeprefix("在")
        if tail.startswith(area):
            # In "华东仓库存" the second word is 库存. Do not consume its 库.
            if pattern is NUMBERED_HEAD or policy >= 2:
                prefix = prefix.replace("仓库|仓", "仓库(?!存)|仓")
            return head[1] + re.sub("^" + prefix, "", tail)
    return clause



# A suggested limit calls for a feasibility check. Only the separate
# conditions action can change the agreed campaign quantity.
_LIMIT_ITEM = r"(?:商品\s*)?[A-Za-zＡ-Ｚａ-ｚ](?:[0-9０-９]{5})?"
_LIMIT_PROPOSAL = re.compile(
    rf"(?P<start>^|[，,。；;\n])[ \t]*(?:(?P<first>{_LIMIT_ITEM})\s*)?"
    rf"(?:建议|提议)(?:把|将)?\s*(?:(?P<second>{_LIMIT_ITEM})\s*的?\s*)?"
    r"(?:本次)?(?:活动)?限量\s*(?:提高到|上调至|提高至|增加到|调整为|调整到|改为|下调至|降低到|降至|设为|为)?"
    r"\s*(?P<qty>[0-9０-９]{1,12})\s*件(?=[ \t]*(?:$|[，,。；;！？!?\n]))"
)


def normalize_proposals(text):
    def canonical(m):
        if m["first"] and m["second"]:
            return m[0]
        sku = m["first"] or m["second"] or ""
        return m["start"] + sku + "建议限量" + m["qty"] + "件"
    return _LIMIT_PROPOSAL.sub(canonical, text)


_CHANGE = re.compile(
    r"(?:(?:建议|提议)(?:把|将)?\s*(?:(?:商品\s*)?(?P<sku>[A-Za-z](?:[0-9]{5})?)\s*的?\s*)?"
    r"(?:本次)?(?:活动)?(?:限量|限售量)|(?:本次)?(?:活动)?(?:限量|限售量)\s*(?:建议|提议)?)\s*"
    r"(?:(?:从|由)\s*(?P<base>[0-9]{1,12})\s*件\s*)?"
    r"(?:(?P<up>提高到|提高至|提到|上调到|上调至|增加到|增加至|增至)"
    r"|(?P<down>下调至|下调到|降低到|降至|降到|减少到|减至)"
    r"|(?P<adjust>调到|调至|调整为|调整到|调整至|改为|改到|设为)"
    r"|(?P<delta>增加|减少|上调|下调))\s*(?P<number>[0-9]{1,12})\s*件"
)


_EXTRA_SALES = re.compile(
    r"(?:建议|提议)(?:让|把|将)?\s*(?:(?:商品\s*)?([A-Za-z](?:[0-9]{5})?)\s*)?"
    r"(?:本次活动|本次|这次)?(?:再)?(多|少)(?:卖|售出|销售)\s*([0-9]{1,12})\s*件"
)
_REMAINING = re.compile(r"(?:现在|目前|当前)?(?:还可售|还能卖|还可以卖|还可销售)\s*([0-9]{1,12})\s*件")


def proposal_terms(clause):
    """Normalize only complete proposals; keep hedges, negations and ranges intact."""
    extra = _EXTRA_SALES.fullmatch(clause)
    if extra:
        item, direction, count = extra.groups()
        op = "增加" if direction == "多" else "减少"
        return f"建议{item or ''}限量{op}{count}件"
    remaining = _REMAINING.fullmatch(clause)
    if remaining:
        return f"可售{remaining[1]}件"
    # Anchoring the verb to the final number keeps increases separate from targets.
    clause = re.sub(r"(?:改成|调成|调整成|设成|改至|改为|变更为|变为|改到)\s*(?=[0-9]{1,12}\s*件$)",
                    "改为", clause)
    return re.sub(r"(?:再)?(提高|调高|增加|上调|减少|降低|调低|下调)\s*(?=[0-9]{1,12}\s*件$)",
                  lambda m: "增加" if m[1] in ("提高", "调高", "增加", "上调") else "减少", clause)


def change_request(clause, sku, subjects, catalog, quantity):
    """A suggestion can request a check but never sets the campaign quantity."""
    m = _CHANGE.fullmatch(clause)
    if not m:
        return None
    if m["sku"] and sku:
        return "建议中出现了多个商品，请分别说明"
    sku = sku or (m["sku"] or "").upper()
    if not sku and len(subjects) == 1:
        sku = next(iter(subjects))
    if sku not in catalog.products:
        return "请明确对应的商品编号"
    target = int(m["number"])
    if m["base"] or m["delta"]:
        if quantity is None:
            return "请明确调整后的限量"
        if m["base"] and int(m["base"]) != quantity:
            return f"当前限量为 {quantity} 件，与建议中的起始数量不符，请确认"
        if m["delta"]:
            if not target:
                return "调整幅度须大于零"
            sign = 1 if m["delta"] in ("增加", "上调") else -1
            target = quantity + target * sign
        if (m["up"] and target <= quantity) or (m["down"] and target >= quantity):
            return "调整方向与起止数量不符，请确认"
    if target < 1 or target >= 10**12:
        return "请提供有效的正整数限量"
    return dict(sku=sku, metric="quantity", claimed=target)


def _coupon_context(q, number):
    """Bind an explicit change to its destination, never the previous face value."""
    unit = r"(?:元|块钱?|圆)"
    label = r"(?:优惠|通用|满减)?券(?:面额|面值|面金额|面|额|金额)?"
    change = r"(?:改|调整|调|换|提高|降低|提|降|升|加|减|变)(?:为|成|到|至)"
    transition = re.compile(
        rf"(?:把|将)?{label}(?:从|由){number}{unit}?{change}({number}){unit}?(?![.\d])"
        rf"(?=(?:以|之)?后|时|的情况下|[,，。;；]|$)")
    q = transition.sub(r"券额为\g<1>元", q)
    # A bare number is a face value only with an explicit coupon label and a boundary.
    shorthand = re.compile(
        rf"{label}(?:{change}|为|是|[:：])?({number}){unit}?(?=(?:以|之)?后|时|的情况下|[,，。;；]|$)")
    q = shorthand.sub(r"券额为\g<1>元", q)
    if re.search(rf"{label}(?:从|由){number}|{label}{change}|券前|满{number}{unit}?减{number}", q):
        return q, True
    return q, False


def _check_coupon(text, claims, unclear, coupon, *, policy):
    """A statement about a different discount is not evidence under today's terms."""
    explain = policy >= 48
    from .speech import cn
    q = re.sub(r"\s+", "", text.translate(WIDTH))
    if "券" not in q or not any(c["metric"] == "margin" for c in claims):
        return claims, unclear
    number = r"(?:\d{1,12}(?:\.\d{1,2})?|[零一二三四五六七八九十百千万两]{1,12})"
    contextual = policy >= 49
    q, ambiguous = _coupon_context(q, number) if contextual else (q, False)
    amount = re.compile(
        rf"(?<![\d.])({number})(?:元|块钱?|圆)?(?:的)?(?:优惠|通用|满减)?券"
        rf"|(?:优惠|通用|追加|满减)?券(?:面额|面值|面|额|金额)?(?:改为|调整为|调整到|改成|调到|调为|调成|提高到|为|是|用|发|[:：])?({number})(?:元|块钱?|圆)(?![\d.])")
    amounts = {None} if ambiguous else set()
    for match in amount.finditer(q):
        raw = match[1] or match[2]
        whole, _, decimal = raw.partition(".")
        integer = cn(whole)
        amounts.add(None if integer is None else integer * 100 + int(decimal.ljust(2, "0")))
    if re.search(r"不(?:使用|发|用)(?:优惠|通用)?券|无券|未用券", q):
        amounts.add(0)
    if not amounts and not re.search(r"改券|调券|发券前|用券前|换券|券额变化|另一张券", q):
        return claims, unclear
    kept, held = [], []
    for claim in claims:
        sku = claim["sku"]
        basis = coupon(sku) if callable(coupon) else coupon
        if claim["metric"] == "margin" and (basis is None or amounts != {basis}
                or re.search(r"追加券|叠加|额外补贴|改券前|换券前|发券前|用券前", q)):
            held.append(sku)
        else:
            kept.append(claim)
    if explain:
        # A complete coupon qualifier supplies context, not an independent claim.
        def qualifier(part):
            plain = re.sub(r"\s+", "", part["text"].translate(WIDTH))
            if contextual:
                plain, _ = _coupon_context(plain, number)
            return (part["reason"] == "请用肯定陈述写明商品、指标和数值"
                    and amount.search(plain)
                    and re.fullmatch(r"(?:在|按)?(?:发放?|使用|用|按|采用)?@(?:时|后|的情况下)?",
                                     amount.sub("@", plain)))
        unclear = [part for part in unclear if not qualifier(part)]
    if held:
        names = "、".join(dict.fromkeys(held))
        reason = f"商品 {names} 的利润说法涉及不同或不明确的券额，暂不采纳。请核对活动条件后再确认利润"
        if not explain:
            unclear = [part for part in unclear if "券" not in part["text"] or part["text"] == text]
        elif not callable(coupon) and coupon is not None and len(amounts) == 1 and None not in amounts and coupon not in amounts:
            stated = next(iter(amounts))
            reason = (f"消息按 {stated/100:.2f} 元券计算，当前活动使用 {coupon/100:.2f} 元券。"
                      f"券额不同，商品 {names} 的利润暂不采纳")
        unclear.append(dict(text=text, reason=reason))
    return kept, unclear


def _receipt_review(text, catalog, region, quantity, reports, coupon):
    """Reconcile original evidence with the bounds the planner would receive."""
    from .count_language import bound_receipt, unsupported_count
    found = []
    claims, unclear = parse_message(text, catalog, region, policy=77,
                                    quantity=quantity, reports=found, coupon=coupon)
    accepted = {r["sku"] for r in found}
    projected, pending = bound_receipt(text, region)
    if projected == text:
        # A separate sentence about pricing or another product must not
        # erase a local receipt. Preserve every unrelated sentence verbatim.
        parts = re.split(r"([。；;!\n！])", text)
        for i in range(0, len(parts), 2):
            if region in parts[i]:
                replacement, hold = bound_receipt(parts[i], region)
                pending.update(hold)
                if replacement != parts[i]:
                    parts[i] = replacement.rstrip("。")
        projected = "".join(parts)
    if projected != text:
        verified = []
        revised, notes = parse_message(projected, catalog, region, policy=77,
                                       quantity=quantity, reports=verified, coupon=coupon)
        added = {r["sku"] for r in verified} - accepted
        # Never replace an existing net count or silently lose a second claim.
        if added and all(r in verified for r in found) and all(c in revised for c in claims):
            claims, unclear, found = revised, notes, verified
        else:
            pending.update(added)
    # A direct declaration of saleable quantity is a ceiling only. Unlike
    # a verified recount it cannot release an earlier hold or increase stock.
    if not found and claims:
        raw = re.sub(r"\s+", "", text.translate(WIDTH))
        parts = [v for v in re.split(r"[,，;；。！!]", raw) if v]
        area = re.escape(region) if len(parts) == 1 else r"华东|华南"
        header = rf"(?:(?:{area})仓?)" + ("?" if len(parts) == 1 else "")
        fact = (header + r"(?:商品)?[A-Za-z](?:\d{5})?(?:的)?"
                r"(?:实际|当前|现在)?可售(?:量|库存|数量)?(?:为|是|有)?"
                r"[0-9零一二三四五六七八九十百千万两]{1,12}件")
        if parts and all(re.fullmatch(fact, part) for part in parts):
            found.extend(dict(sku=c["sku"], region=region, count=c["claimed"], recount=False)
                         for c in claims if c["metric"] == "stock")
    if not found:
        pending.update(unsupported_count(text, region))
    for sku in sorted(pending & set(catalog.priority)):
        unclear.append(dict(text=text, reason=f"商品 {sku} 的盘点数量需重新核对", pending_sku=sku))
    if reports is not None:
        reports.extend(found)
    return claims, unclear


def _current_receipt(text, catalog, region, quantity, reports, coupon):
    """Reconcile the input against the effective limits before storing evidence."""
    from .receipts import completed_count, read_receipt
    found = []
    claims, unclear = _receipt_review(text, catalog, region, quantity, found, coupon)
    counts, pending, counted, revisions = read_receipt(text, region, WIDTH)
    if counts and not pending and not found and completed_count(text) != text:
        # A completed count is eligible only if the warehouse and SKU were
        # resolved and the ordinary parser agrees on every quantity.
        checked = []
        normalized = _receipt_review(completed_count(text), catalog, region, quantity, checked, coupon)
        if checked and {r["sku"]: r["count"] for r in checked} == counts and not normalized[1]:
            claims, unclear = normalized
            found = checked
    # Only a scoped correction may replace a complete earlier interpretation.
    # Otherwise keep the earlier transaction and contradictory-count evidence.
    if (not revisions and (found or not unclear or any(x.get("pending_sku") for x in unclear))
            or any(c["metric"] != "stock" for c in claims)):
        if reports is not None:
            reports.extend(found)
        return claims, unclear
    if revisions:
        replace = revisions & (counts.keys() | pending) & set(catalog.priority)
        found = [r for r in found if r["sku"] not in replace]
        claims = [c for c in claims if c["sku"] not in replace]
    known = set(catalog.priority)
    pending &= known
    for sku, n in counts.items():
        if sku not in known or any(r["sku"] == sku for r in found):
            continue
        if any(c["metric"] == "stock" and c["sku"] == sku and c["claimed"] != n for c in claims):
            pending.add(sku)
            continue
        # Only a physical recount may release an existing hold. A simple
        # declaration is an upper bound, never a new source of stock.
        entry = dict(sku=sku, region=region, count=n, recount=sku in counted)
        if entry["recount"]:
            entry["verified"] = True
        found.append(entry)
        if not any(c["metric"] == "stock" and c["sku"] == sku for c in claims):
            claims.append(dict(sku=sku, metric="stock", claimed=n))
    if counts and set(counts) <= known and not pending:
        unclear = [x for x in unclear if "地区" in x["reason"] and "不一致" in x["reason"]]
    for sku in sorted(pending):
        found = [r for r in found if r["sku"] != sku]
        claims = [c for c in claims if c["sku"] != sku or c["metric"] != "stock"]
        if not any(x.get("pending_sku") == sku for x in unclear):
            unclear.append(dict(text=text, reason=f"商品 {sku} 的可售数不一致，请复点确认", pending_sku=sku))
    if reports is not None:
        reports.extend(found)
    return claims, unclear


def parse_message(text, catalog, region, *, policy=CLAIM_POLICY, quantity=None, reports=None, coupon=None):
    """Keep the area through a coordinated list; never infer across messages."""
    if policy >= 79:
        return _current_receipt(text, catalog, region, quantity, reports, coupon)
    if policy >= 78:
        return _receipt_review(text, catalog, region, quantity, reports, coupon)
    if policy >= 14:
        from .stock_alerts import count_headers
        source_text = text
        if policy >= 75:
            from .count_language import current_report
            text, series_pending = current_report(text, region, scoped=policy >= 76, grouped=policy >= 77)
        elif policy >= 74:
            from .count_language import report_words
            text = report_words(text)
        count_source = text
        if policy >= 37:
            from .count_language import remaining_stock
            text = remaining_stock(text, batch=policy >= 38)
        if policy >= 28:
            from .count_language import partial_counts
            text, _ = partial_counts(text, region, scoped=policy >= 29, chains=policy >= 30, details=max(0, policy - 30))
        if policy >= 26:
            from .count_language import qualify_stock_status
            text = qualify_stock_status(text, conditional=policy >= 27, separate_questions=policy >= 46)
        if policy >= 25:
            from .count_language import mixed_counts
            text = mixed_counts(text)
        if policy >= 24:
            from .count_language import explicit_result
            text = explicit_result(text)
        if policy >= 22:
            from .count_language import count_lists, count_sections, count_corrections
            if policy >= 23:
                text = count_sections(text)
            text = count_lists(text, detailed=policy >= 23)
            if policy >= 23:
                text = count_corrections(text)
        if policy >= 20:
            from .count_language import recount_context
            text = recount_context(text, subset=policy >= 21)
        if policy >= 19:
            from .count_language import scope_recount
            text = scope_recount(text, qualify=policy >= 25, distinguish_limit=policy >= 35)
        if policy >= 18:
            from .count_language import normalize_recount
            text = normalize_recount(text)
        if policy >= 17:
            from .count_language import spoken_feedback
            text = spoken_feedback(text)
        if policy >= 16:
            from .count_language import normalize_feedback
            text = normalize_feedback(text)
        if policy >= 15:
            from .count_language import prepare
            text = prepare(text)
        text = count_headers(text)
        rewritten_header = text != source_text
    if policy >= 5:
        from .speech import warehouse
        grounded = warehouse(text, catalog, region)
        if grounded:
            if policy >= 14 and reports is not None and re.search(r"还剩|剩下|剩余|库存剩", text):
                reports.append(dict(sku=grounded[0]["sku"], region=region,
                                    count=grounded[0]["claimed"], recount=False))
            return grounded, []
    if policy >= 6:
        from .spoken import report
        text = report(text)
    if policy >= 11:
        text = normalize_proposals(text)
    if policy >= 10:
        from .references import clarify_stock
        text = clarify_stock(text)
    if policy >= 8:
        from .revisions import normalize
        text = normalize(text, resolve=policy >= 9, region=region)
    if policy >= 7:
        from .qualifiers import attach_qualifiers
        text = attach_qualifiers(text)
    claims, unclear = [], []
    areas = sorted(set(catalog.regions) | {"华北", "华中", "东北", "西南", "西北"}, key=len, reverse=True)
    pattern = NUMBERED_HEAD if any(re.fullmatch(r"[A-Z][0-9]{5}", k) for k in catalog.products) else HEAD
    for line, section, pending in section_lines(text, areas, region, pattern, policy):
        parse_line(line, section, areas, catalog, region, claims, unclear, pattern, policy, pending, quantity, reports)
    if policy >= 18 and reports:
        from .count_language import qualify_recounts
        qualify_recounts(source_text, reports, unclear)
        if policy >= 20 and unclear:
            from .count_language import conflicting_stock
            for entry in reports:
                if entry["recount"] and conflicting_stock(entry, unclear):
                    entry["recount"] = False
                    entry.pop("verified", None)
    if policy >= 14 and rewritten_header:
        for item in unclear:
            if item["text"] not in source_text:
                item["text"] = source_text.strip()
    if policy >= 17 and not claims and re.search(r"(?:还能卖|还可以卖)\s*\d+\s*件", source_text):
        for item in unclear:
            if item["reason"] == "请明确单一活动地区":
                item["reason"] = "请说明这个件数是仓库的可售库存，还是本次活动的限量"
    if policy >= 75 and series_pending:
        claims = [c for c in claims if c.get("sku") not in series_pending]
        if reports is not None:
            reports[:] = [r for r in reports if r.get("sku") not in series_pending]
        unclear = [dict(text=source_text, reason="请逐款确认可售件数，商品与数量无法一一对应")]
    if policy >= 47:
        if policy >= 48 and "件" in source_text:
            from .count_language import _recount_tail
            _, affected = _recount_tail(count_source, region, regional=policy >= 50, net=policy >= 51,
                                         continued=policy >= 52, movements=policy >= 73)
            if affected:
                names = "、".join(sorted(affected))
                unclear = [part for part in unclear if not (
                    part["text"] == source_text.strip()
                    and part["reason"] == "无法确认可售数量，请区分已盘点的库存和预计到货量")]
                unclear.append(dict(text=source_text, reason=(
                    f"商品 {names} 的盘点数与补充信息不一致。请重新核对{region}仓当前可售件数")))
        claims, unclear = _check_coupon(source_text, claims, unclear, coupon, policy=policy)
        if policy >= 53 and claims:
            from .pricing_context import check_price_basis
            return check_price_basis(source_text, claims, unclear, catalog, coupon, WIDTH, policy=policy)
    return claims, unclear


def parse_line(line, section, areas, catalog, region, claims, unclear, pattern, policy, pending, quantity=None, reports=None):
    subjects = set()
    parts = SPLIT.split(line) + [""]
    area = section
    # A detached confirmation question qualifies its comma-linked statement.
    # Do not carry it across a semicolon, sentence boundary or warehouse title.
    group_start = 0
    qualified = {}
    detached = set()
    keep_subject = set()
    extended = policy >= 2 or pattern is NUMBERED_HEAD
    prefix = False
    for i in range(0, len(parts) - 1, 2):
        ending = parts[i + 1]
        tail = re.sub(r"\s+", "", parts[i])
        uncertain = UNCERTAIN.fullmatch(tail) or (
            extended and NUMBERED_QUALIFIER.fullmatch(tail)) or (policy >= 2 and NOTICE.fullmatch(tail))
        if policy >= 15 and i > group_start:
            from .count_language import withdrawn
            if withdrawn(tail) and ending not in ("?", "？"):
                # A singular retraction applies to the preceding claim only.
                qualified[i-2] = "用户已撤回该数值，未将其用于分配"
                detached.add(i)
                group_start = i + 2
                continue
        if policy >= 3 and notice(tail, policy):
            uncertain = True
        if policy >= 6 and re.match(r"^(?:有人说|据传|举个例子|打个比方|可能|不要按|例如|仅举例|假定|未经确认|尚未核实|仓库(?:还没|没有|未|尚未)(?:确认|核实))", tail):
            prefix = True
        if policy >= 7:
            from .qualifiers import RUMOUR
            if RUMOUR.match(tail) and not uncertain:
                prefix = True
        if policy >= 4 and CONDITIONAL.match(tail) and not uncertain:
            prefix = True
        question = TAG.fullmatch(tail) or (
            extended and NUMBERED_QUESTION.fullmatch(tail))
        if policy >= 6:
            from .spoken import CHECK
            question = question or CHECK.fullmatch(tail)
        ahead = tail.startswith(("以下", "下列", "下面"))
        if policy >= 2 and uncertain and (ahead or i == group_start) and ending in ("，", ","):
            group_start = i
            prefix = True
            detached.add(i)
        elif i > group_start and (question or uncertain):
            reason = "疑问句未作为事实采纳" if question else "消息注明尚未核实，未作为事实采纳"
            linked = range(group_start, i, 2)
            if policy >= 7 and uncertain and not question:
                from .qualifiers import scoped_indexes
                targeted = scoped_indexes(tail, parts, linked)
                if len(targeted) == 1 and len(linked) > 1:
                    keep_subject.update(targeted)
                linked = targeted
            qualified.update(dict.fromkeys(linked, reason))
            # "库存待核实" describes the preceding claims, not another stock claim.
            if extended and any(BUSINESS.search(parts[j].translate(WIDTH)) for j in linked):
                detached.add(i)
            group_start = i + 2
        if prefix:
            qualified[i] = PENDING_REASON
        if ending not in ("，", ","):
            group_start = i + 2
            prefix = False
    for i in range(0, len(parts) - 1, 2):
        original, stop = parts[i].strip(), parts[i + 1]
        clause = "" if i in detached else original.translate(WIDTH)
        mentioned = [a for a in areas if a in clause]
        if mentioned:
            next_area = mentioned[0] if len(mentioned) == 1 else None
            if area != next_area:
                subjects.clear()
            area = next_area
            if area:
                clause = area_prefix(clause, area, pattern, policy)
        if policy >= 6:
            from .spoken import units
            clause = units(clause)
        ambiguous = policy >= 7 and re.search(r"[零一二三四五六七八九十百千万两]\s*[件元]", clause)
        if BUSINESS.search(clause) or ambiguous:
            if pending:
                result = PENDING_REASON
            elif area != region:
                result = ("地区与当前活动不一致" if mentioned and area else
                          f"沿用上文{area}，与当前活动地区不一致" if area else "请明确单一活动地区")
            elif i in qualified:
                result = qualified[i]
            elif ambiguous:
                result = "中文数量不明确，请用阿拉伯数字写明件数或金额"
            else:
                result = parse_clause(clause, stop, subjects, catalog, pattern, policy, quantity,
                                      reports=reports, region=region)
            if isinstance(result, dict):
                claims.append(result)
                subjects.add(result["sku"])
            else:
                if policy >= 8 and original.endswith("（待澄清）"):
                    original = original.removesuffix("（待澄清）")
                    result = PENDING_REASON
                if policy >= 8 and original.endswith("（已撤回）"):
                    original = original.removesuffix("（已撤回）")
                    result = "原值已撤回，更正内容不明确，请补充商品、指标和数值"
                unclear.append({"text": original, "reason": result})
                # A recanted stock figure does not erase an explicit SKU for the
                # independently asserted margin. Never inherit across regions.
                if i in keep_subject and not pending and area == region:
                    anchor = parse_clause(clause, stop, subjects, catalog, pattern, policy, quantity)
                    if isinstance(anchor, dict):
                        subjects.add(anchor["sku"])
                    else:
                        subjects.clear()
                else:
                    subjects.clear()
        else:
            head = pattern.fullmatch(clause)
            if head and head[1].upper() in catalog.products:
                subjects.add(head[1].upper())
            else:
                subjects.clear()
        if stop not in ("，", ","):
            subjects.clear()
        if stop in ("。", "！", "!", "？", "?", "\n"):
            area = section


def parse_clause(clause, stop, subjects, catalog, pattern=HEAD, policy=1, quantity=None, *, reports=None, region=None):
    if stop in ("?", "？"):
        return "疑问句未作为事实采纳"
    head = pattern.match(clause)
    sku = None
    if head:
        sku = head[1].upper()
        if sku not in catalog.products:
            return "未找到对应商品"
        clause = clause[head.end():]
    if policy >= 14:
        from .stock_alerts import observation
        if policy >= 15:
            from .count_language import observation as read_count
            observed = read_count(clause, observation)
        else:
            observed = observation(clause)
        if isinstance(observed, str):
            return observed
        if observed is not None:
            if not sku and len(subjects) == 1:
                sku = next(iter(subjects))
            if not sku:
                return "请说明这次盘点对应的商品"
            if reports is not None:
                reports.append(dict(sku=sku, region=region, count=observed,
                                    recount=bool(re.search(r"盘点|盘库|清点|复点|复核", clause))))
            return dict(sku=sku, metric="stock", claimed=observed)
        # A polite suggestion is still a proposal, never an accepted constraint.
        if re.search(r"限量|限售量|(?:多|少)卖", clause):
            clause = re.sub(r"(?<=件)\s*(?:吧|试试|试一下|好了)$", "", clause)
            clause = re.sub(r"^(?:请|麻烦)?(?:把|将)(?=\s*(?:商品\s*)?[A-Za-z])", "建议把", clause)
            clause = re.sub(r"((?:商品\s*)?[A-Za-z](?:[0-9]{5})?\s*)调整限量为", r"\1限量改为", clause)
            clause = re.sub(r"多加(?=\s*\d+\s*件$)", "增加", clause)
    if policy >= 13:
        clause = proposal_terms(clause)
    if policy >= 12:
        proposal = change_request(clause, sku, subjects, catalog, quantity)
        if proposal is not None:
            return proposal
    if policy >= 6:
        from .spoken import predicate
        clause = predicate(clause)
    if policy >= 7:
        from .qualifiers import availability
        clause = availability(clause)
    stock = STOCK.fullmatch(clause)
    limit = LIMIT.fullmatch(clause)
    if policy >= 40 and "元" in clause:
        # Accept an exact per-unit amount only. Do not convert bounds, totals,
        # negative questions or estimated losses into a signed profit.
        gain = re.fullmatch(
            r"(?:(?:单件|每件)?利润(?:为|是|只有|仅有|只剩|仅剩|正好为|恰好是)?"
            r"|(?:每件|单件)(?:能赚|可赚|净赚|赚))\s*([+负−-]?)\s*([0-9]{1,10}(?:\.[0-9]{1,2})?)\s*元", clause)
        loss = re.fullmatch(
            r"(?:每件|单件|每卖出[一1]件)(?:要|就)?(?:亏损|亏|赔)\s*([0-9]{1,10}(?:\.[0-9]{1,2})?)\s*元", clause)
        if gain:
            sign = "-" if gain[1] in ("负", "−", "-") else ""
            clause = f"单件利润{sign}{gain[2]}元"
        elif loss:
            clause = f"单件利润-{loss[1]}元"
    margin = MARGIN.fullmatch(clause)
    if limit and int(limit[1]) == 0:
        return "限量必须大于零"
    if not (stock or limit or margin):
        if policy >= 14 and "限量" in clause:
            if re.search(r"别|不要|暂不|不建议|取消", clause):
                return "这条消息没有提出确定的新限量，活动条件保持不变"
            return "暂时无法确定建议的限量，请用明确的件数说明，例如“商品 B 限售量改为 210 件”"
        if policy >= 14 and re.search(r"库存|可售|盘点|只剩|仅剩", clause):
            return "无法确认可售数量，请区分已盘点的库存和预计到货量"
        if policy >= 13 and "限量" in clause:
            return "请注明商品和调整后的限量，例如“商品 B 的限量改为 210 件”"
        return "请用肯定陈述写明商品、指标和数值"
    if not sku:
        if len(subjects) != 1:
            return "请明确对应的商品编号"
        sku = next(iter(subjects))
    if margin:
        return dict(sku=sku, metric="margin", claimed=int(Decimal(margin[1]) * 100))
    return dict(sku=sku, metric="stock" if stock else "quantity", claimed=int((stock or limit)[1]))
