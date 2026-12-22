"""Policy 8. Resolve local corrections without crossing message boundaries.

Only the working copy is normalised. The event still stores the entire input.
All corrected numbers pass the same SKU, area, uncertainty and evidence checks.
"""
import re

_BREAK = re.compile(r"([，,。!！?？;；\n])")
_SCOPE = (
    r"(?P<scope>(?:以上|上述|上面|前述|这些|以下|下列|下面)?"
    r"(?:这?[一二三四五六七八九十两1-9][条项句]|前者|后者|前一条|后一条|这条|上条)?"
    r"(?:的)?(?:单件利润|利润|库存|拟售数量|限量)?)"
)
_TOPIC = r"(?:相关|这条|这个|该|此|本条)?(?:数据|消息|信息|说法|内容|数字|数值|情况|结论|结果|报价|数量|材料|记录|传言)?"
_ADVERBS = r"(?:目前|实际|现在|暂时|尚且|暂|尚|还|仍然|仍|均|全都|都|也|并|完全|暂时还){0,3}"
_VERIFY = r"(?:核实|确认|查证|核对|核查|证实|验证|确定|复核|判断|保证)"
_UNKNOWN = re.compile(
    rf"(?:但(?:是)?|不过|注意|只是|可惜)?{_SCOPE}{_TOPIC}{_ADVERBS}(?:"
    rf"(?:原始|具体|确切|准确|可靠|信息|消息|数据)?(?:来源|出处|信源|消息源|渠道){_ADVERBS}"
    rf"(?:不明(?:确|朗)?|不详|不清楚?|不确定|不可靠|存疑|不可信|未知|有疑问|有问题|难以确认|未{_VERIFY}|无法{_VERIFY}|没{_VERIFY}|待{_VERIFY})|"
    rf"(?:无|没有|没|找不到|缺少|缺乏|未提供|未找到|未见)(?:可靠|明确|确切|可信|有效|足够|充分|权威|相关)?(?:的)?"
    r"(?:数据来源|消息来源|来源|出处|凭证|证据|依据|记录|证明|凭据|佐证)|"
    rf"(?:无法|没法|不能|难以|未能|没能|没办法|没有办法|来不及|不方便|不敢|未曾|无从)(?:进一步|马上|完全|再次|独立|直接)?{_VERIFY}(?:清楚|真伪|真假|真实性|准确性|是否属实)?|"
    r"(?:真实性|准确性|可信度|可靠性|真伪|真假)(?:不明|存疑|有待核实|待确认|无法确认|不确定|有疑问)|"
    r"(?:不一定|未必|不太|可能不|不完全|不怎么|恐怕不|不见得)(?:是)?(?:真(?:的)?|属实|准确|对(?:的)?|准|可靠|正确|可信|无误)|"
    r"(?:不排除|可能|或许|疑似|恐怕|也许)(?:有误|有问题|不实|有偏差|是错的|有错误|弄错了|搞错了|是假的)|"
    rf"(?:请|麻烦)?(?:还是|仍然|还)?(?:得|需|需要|要|有待|等|待)(?:再|进一步|重新)?{_VERIFY}(?:一下|后再说)?|"
    r"(?:来自|出自|源自)(?:未经核实|未确认|未经证实|不明|不可靠|未知|不确定)的?(?:来源|渠道|消息源|信源)|"
    r"仅供参考|请勿采信|不要采信|尚无定论|有待查证|未经证实|尚未核实|未核实|未确认|待核实)"
    r"(?:的|了|呢|啊|哦)?"
)
_ONLY = re.compile(
    r"(?:这两项|以上两项|两项|两者|这两条|上述两条)?(?:当中|中)?(?:只有|仅有|仅|只)"
    r"(前者|后者|库存|利润|单件利润|限量)(?:经过|已经|已|得到|被|才)?(?:确认|核实|验证|证实)(?:了|过)?"
)
# Keep quantities as written, including Chinese numerals. Never merge spaced digits.
_VALUE = r"(?:[0-9０-９]{1,12}(?:[.．][0-9０-９]{1,2})?|[零一二三四五六七八九十百千万两]{1,12})"
_AMOUNT = re.compile(rf"(?P<amount>[-－]?{_VALUE})[ \t]*(?P<unit>[件元])(?:吧)?$")
_EDIT = re.compile(
    r"(?:不好意思|抱歉|对不起)?(?:我|我们)?(?:上面|前面|刚刚|刚才|之前|方才)?(?:我|我们)?(?:的)?"
    r"(?:(?:数值|数字|数据|数量|这条|那条)?(?:看|读|报|写|说|填|记|算|输|发|打|弄|搞|抄|听|录入|输入|理解|标|报数)(?:错|反)(?:了|啦)?|"
    r"有误|不对|错了|说反了|撤回|作废|(?:再|重新)?(?:纠正|更正|修正)(?:一下)?)"
)
_LEAD = re.compile(
    r"^(?:(?:再|重新)?(?:更正|修正|纠正|改)(?:一下)?(?:为|成|是|到)?|"
    r"(?:实际(?:上)?|其实|准确的|正确的|正确值|实际值|正确数值|准确数值|应该|应当|应)(?:为|是|有|只有|只剩)?)"
    r"[：: \t]*"
)
_SKU = re.compile(r"(?:商品\s*)?([a-zA-ZＡ-Ｚａ-ｚ](?:[0-9０-９]{5})?)(?![a-zA-ZＡ-Ｚａ-ｚ0-9０-９])")
_FIELD = re.compile(r"(?:库存|可售量|可售库存|限量|拟售数量|单件利润|利润|有|只剩|仅剩|只有|还剩)(?:为|是|有|[:：])?")
_QUALIFIED = re.compile(r"(.+?[件元])[（(]([^（）()]{1,45})[）)]$")


def qualifier(fragment):
    """Translate a fully specified warning into the existing scope grammar."""
    compact = re.sub(r"\s+", "", fragment)
    compact = re.sub(r"[（(](?:仅供参考|待核实|未经证实|请勿采信)[）)]$", "", compact)
    compact = re.sub(r"^(库存|利润|限量)(?:和|与|及)(库存|利润|限量)(?=都|均|尚|未|暂|待)", "", compact)
    only = _ONLY.fullmatch(compact)
    if only:
        opposite = {"前者": "后者", "后者": "前者", "库存": "利润", "利润": "库存",
                    "单件利润": "库存", "限量": "库存"}
        return opposite[only[1]] + "未核实"
    match = _UNKNOWN.fullmatch(compact)
    if match:
        scope = match["scope"].replace("前一条", "前者").replace("后一条", "后者")
        return scope + "未核实"
    return fragment


def replace_amount(original, replacement):
    """Require the same product, field and unit. No implicit warehouse changes."""
    old = _AMOUNT.search(original)
    new = _AMOUNT.search(replacement)
    if not old or not new or old["unit"] != new["unit"] or replacement.endswith("吧"):
        return None
    subject = replacement[:new.start()].strip()
    sku = _SKU.match(subject)
    if sku:
        if not any(x[1].upper() == sku[1].upper() for x in _SKU.finditer(original)):
            return None
        subject = subject[sku.end():].strip()
    if old["unit"] == "件" and any(re.search(r"[.．\-－]", x["amount"]) for x in (old,new)):
        return None
    # Never keep a leading digit from an overlong, split or decimal source.
    if re.search(r"[0-9０-９零一二三四五六七八九十百千万两.．+\-－]\s*$", original[:old.start()]):
        return None
    if new.start() and replacement[new.start()-1].isdigit():
        return None
    if subject:
        if not _FIELD.fullmatch(subject):
            return None
        if ("利润" in subject) != (old["unit"] == "元"):
            return None
        if subject.startswith(("限量", "拟售")) != bool(_SALE.search(original)):
            return None
    return original[:old.start()] + new[0]


_SUBJECT_EDIT = re.compile(
    rf"^(?P<sku>{_SKU.pattern})?[ \t]*(?P<field>库存|可售量|限量|利润|单件利润)?"
    r"(?:再)?(?:更正|修正|改)(?:为|成|到|是)[：: \t]*(?P<amount>.+)$"
)
_NEGATED = re.compile(
    rf"^(?P<lead>.*?)(?P<field>库存|限量|可售量|利润|单件利润)?不是[ \t]*(?P<old>{_VALUE}[件元])"
    r"(?:而是|是)?(?P<new>.*)$"
)
_AREA = re.compile("华东|华南|华北|东北|华中|西南|西北|仓库|仓：")
_SALE = re.compile("限量|先放|投放|卖|上架|拟售|限售")


def metric(text):
    if "利润" in text or text.endswith("元"):
        return "margin"
    if _SALE.search(text):
        return "quantity"
    return "stock"


def address(value, rows):
    """Find a unique labelled target within this group, with no warehouse jump."""
    match = _SKU.match(value)
    explicit = match[1].upper() if match else None
    prefix = value[match.end():] if match else value
    amount = _AMOUNT.search(prefix)
    field = prefix[:amount.start()].strip() if amount else ""
    kind = metric(field) if _FIELD.fullmatch(field) else None
    if not explicit and not kind:
        return len(rows)-1
    hits = []
    for pos in range(len(rows)-1, -1, -1):
        row, end = rows[pos]
        if pos < len(rows)-1 and end not in ("，", ","):
            break
        if explicit and not any(x[1].upper() == explicit for x in _SKU.finditer(row)):
            if _AREA.search(row):
                break
            continue
        if _AMOUNT.search(row) and (not kind or metric(row) == kind):
            hits.append(pos)
        if _AREA.search(row):
            break
    return hits[0] if len(hits) == 1 else None


def contrast(raw, stop, parts, i):
    """Handle 'A库存不是500件，而是300件' only when the units agree."""
    matched = _NEGATED.fullmatch(raw)
    if not matched:
        return None
    replacement = matched["new"]
    if not replacement and stop in ("，", ",") and i + 1 < len(parts):
        extra, last = parts[i+1]
        pair = re.fullmatch(r"(?:而是|是|应该是|实际是)(.+)", extra)
        if pair:
            replacement, stop, i = pair[1], last, i+1
    field = matched["field"] or ("有" if matched["old"].endswith("件") else "")
    if not field or not _AMOUNT.fullmatch(replacement) or replacement[-1] != matched["old"][-1]:
        return None
    return matched["lead"] + field + replacement, stop, i


def corrections(parts):
    """Fold only explicit edits. Preserve unrelated statements and stop at uncertainty."""
    result = []
    i = 0
    while i < len(parts):
        raw, stop = parts[i]
        pair = contrast(raw, stop, parts, i)
        if pair:
            raw, stop, i = pair
            result.append((raw, stop))
            i += 1
            continue
        edit = _EDIT.fullmatch(re.sub(r"\s+", "", raw))
        named = _SUBJECT_EDIT.fullmatch(raw)
        lead = _LEAD.match(raw) if re.search(r"[件元]", raw) else None
        if not result and lead and _SKU.match(raw[lead.end():]):
            raw = raw[lead.end():]
        if not result or not (edit or named or lead):
            result.append((raw, stop))
            i += 1
            continue
        previous, delim = result[-1]
        if not _AMOUNT.search(previous) or delim in ("?", "？", "!", "！"):
            result.append((raw, stop))
            i += 1
            continue

        if named:
            value = ((named["sku"] + " ") if named["sku"] else "") + (named["field"] or "") + named["amount"]
        else:
            value = raw[lead.end():] if lead else ""
        if edit and stop in ("，", ",", "。", ";", "；", "\n") and i+1 < len(parts):
            following, end = parts[i+1]
            marker = _LEAD.match(following)
            if marker or _AMOUNT.fullmatch(following) or (
                    _AMOUNT.search(following) and _FIELD.fullmatch(following[:_AMOUNT.search(following).start()])):
                value, stop = following[marker.end():] if marker else following, end
                i += 1

        pos = address(value, result)
        if pos is None and lead and not edit and lead[0] in ("实际", "其实", "实际上"):
            # "A有300件，实际利润21元" adds a metric, not a stock replacement.
            result.append((value, stop))
        elif pos is None and not edit:
            result.append((raw, stop))
        else:
            if pos is None:
                pos = len(result)-1
            original, separator = result[pos]
            new = replace_amount(original, value) if value and stop not in ("?", "？") else None
            # The untouched input remains in the event log for replay.
            result[pos] = (new or original + "（已撤回）"), separator
            result[-1] = result[-1][0], stop
        i += 1
    return result


def targeted_notes(rows):
    """Resolve a product-specific note or a pair of standalone sentences."""
    group = {}
    owner = None
    for i, (text, stop) in enumerate(rows):
        if _AREA.search(text) or re.search(r"华中|西南|西北|东北|华北", text):
            group.clear()
            owner = None
        stripped = re.sub(r"^(?:其中|但|不过|(?:华东|华南|华北|华中|西北|东北|西南)(?:仓库|仓)?[：:]?)\s*", "", text)
        head = _SKU.match(stripped)
        if i and text in ("前者未核实", "后者未核实") and i >= 2:
            if all(end in ("。", "；", ";", "\n") and _AMOUNT.search(value)
                   for value, end in rows[i-2:i]):
                pos = i-2 if text.startswith("前者") else i-1
                old, mark = rows[pos]
                rows[pos] = old + "（待澄清）", mark
                rows[i] = "", stop
        if head:
            sku = head[1].upper()
            rest = stripped[head.end():].lstrip("的 ")
            label = qualifier(rest)
            if label in ("未核实", "库存未核实", "利润未核实", "单件利润未核实", "限量未核实") and sku in group:
                for pos in group[sku]:
                    old, mark = rows[pos]
                    if (label == "未核实" or metric(old) == metric(label) or
                            (label == "库存未核实" and metric(old) == "quantity")):
                        rows[pos] = old + "（待澄清）", mark
                rows[i] = "", stop
            owner = sku
        if owner and _AMOUNT.search(text):
            group.setdefault(owner, []).append(i)
        if stop not in ("，", ","):
            owner = None
            if not text or text.endswith(("：", ":")):
                group.clear()
    return rows


def normalize(text, *, resolve=False, region=None):
    def prepare(block):
        tokens = _BREAK.split(block) + [""]
        parts = []
        for j in range(0, len(tokens)-1, 2):
            raw, stop = tokens[j].strip(), tokens[j+1]
            if not raw:
                parts.append((raw, stop))
                continue
            inline = _QUALIFIED.fullmatch(raw)
            if inline and qualifier(inline[2]) != inline[2]:
                parts.append((inline[1], "，"))
                raw = inline[2]
            if _ONLY.fullmatch(raw) and "库存" in raw and len(parts) >= 2:
                left, right = [metric(p[0]) for p in parts[-2:]]
                if {left, right} == {"quantity", "stock"}:
                    raw = ("后者" if left == "stock" else "前者") + "未核实"
            # Preserve heading boundaries for pasted warehouse reports.
            head, sep, body = re.match(r"^([^：:]*)([：:]?)(.*)$", raw).groups()
            if sep and qualifier(head) != head:
                raw = qualifier(head) + sep + body
            else:
                raw = qualifier(raw)
            if (parts and parts[-1][1] == "\n" and raw.endswith("未核实")
                    and stop not in ("，", ",") and _AMOUNT.search(parts[-1][0])):
                parts[-1] = parts[-1][0], "，"
            parts.append((raw, stop))
        if resolve:
            from .references import resolve_edits
            parts = resolve_edits(parts, region)
        return "".join(value + stop for value, stop in targeted_notes(corrections(parts)))
    return "\n\n".join(prepare(block) for block in re.split(r"\n[ \t]*\n", text.replace("\r\n", "\n").replace("\r", "\n")))
