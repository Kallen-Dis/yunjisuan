"""Bind a correction to an explicit SKU or an unambiguous pair before editing.

This step never looks up stock. The original message is retained by the caller;
the resulting clauses still go through region, uncertainty and evidence checks.
"""
import re
from unicodedata import normalize

from .revisions import _AMOUNT, _EDIT, metric, replace_amount
from .qualifiers import QUALIFIER

_NAME = r"(?:商品\s*)?[a-zA-ZＡ-Ｚａ-ｚ](?:[0-9０-９]{5})?(?![a-zA-ZＡ-Ｚａ-ｚ0-9０-９])"
_REF = rf"(?:前者|后者|前一(?:项|条|个)|后一(?:项|条|个)|第一(?:项|条|个)|第二(?:项|条|个)|{_NAME})"
_FIELD = r"(?:可售库存|库存|可售量|利润|单件利润|拟售数量|限量|活动限量|活动先放|先放)"
_CHANGE = r"(?:(?:再)?(?:更正|改|调整|修正|纠正|更新为|更新成)(?:一下)?(?:为|成|到|是)?|应该(?:为|是)|应[为是]|实际(?:上)?(?:为|是|有|只有|只剩)?|其实(?:是|有|只有)?|正确的是)"
_HEAD = re.compile(rf"^(?P<target>{_REF})\s*(?:的)?\s*(?P<field>{_FIELD})?")
_CHANGE_START = re.compile(rf"^{_CHANGE}[：: \t]*")
_VERB = re.compile(r"^(?:还是|仍为|仍是|还有|只有|只剩|有|为|是|[:：])\s*")
_AREA = re.compile(r"华东|华南|华北|华中|东南|西北|西南|东北|仓[库：:]")
_REFERENCE = re.compile(r"^(前|后|第一|第二)")
_COMMA = ("，", ",")


def key(label):
    return normalize("NFKC", label).strip().removeprefix("商品").strip().upper()


def read_edit(raw, introduced=False):
    """Parse a whole replacement. Ordinary standalone assertions are not edits."""
    if introduced:
        raw = raw.removeprefix("是").lstrip("：: ")
    marker = _CHANGE_START.match(raw)
    if marker:
        raw = raw[marker.end():]
    # Short form in a replacement only. Five-digit codes are product IDs.
    compact = re.fullmatch(r"(?:商品\s*)?([A-Za-zＡ-Ｚａ-ｚ])([0-9０-９]{1,4}件)", raw)
    if compact and (marker or introduced):
        return compact[1], "stock", compact[2]
    head = _HEAD.match(raw)
    label = head["target"] if head else ""
    field = head["field"] if head else ""
    if head:
        raw = raw[head.end():]
    field_match = re.match(_FIELD, raw)
    if not field and field_match:
        field = field_match[0]
        raw = raw[field_match.end():].lstrip()
    after = _CHANGE_START.match(raw)
    if after:
        raw = raw[after.end():]
    if not (introduced or marker or after or (_REFERENCE.match(label) and _VERB.match(raw))):
        return None
    raw = _VERB.sub("", raw)
    # A second verb can follow the correction cue ("A改为库存300件").
    if not field:
        field_match = re.match(_FIELD, raw)
        if field_match:
            field = field_match[0]
            raw = _VERB.sub("", raw[field_match.end():].lstrip())
    if not raw or not re.search(r"[0-9０-９零一二三四五六七八九十百千万两]\s*[件元]", raw):
        return None
    return label, metric(field) if field else None, raw


def candidates(rows, named=False):
    """Return the last coordinated assertions; do not search across warehouses."""
    start = len(rows)
    while start:
        idx = start - 1
        body, end = rows[idx]
        if idx < len(rows)-1 and end not in _COMMA:
            # Pasted lists may have one complete SKU per line or sentence.
            # Never carry an implicit subject or warehouse over this boundary.
            if (not named or end not in ("。", ";", "；", "\n") or _AREA.search(body)
                    or not _HEAD.match(body) or not _HEAD.match(rows[idx + 1][0])):
                break
        if not _AMOUNT.search(body):
            break
        start = idx
        if _AREA.search(body):
            break
    owner = None
    entries = []
    for i in range(start, len(rows)):
        body = rows[i][0]
        matches = list(re.finditer(_NAME, body))
        if len(matches) > 1:
            return []
        if matches:
            owner = key(matches[0][0])
        if not owner:
            return []
        entries.append((i, owner, metric(body)))
    return entries


def select(entries, label, field, amount):
    """A named field or unit may disambiguate, never resolve ties by recency."""
    pair = _REFERENCE.match(label)
    if pair:
        if len(entries) != 2:
            return entries
        entries = [entries[0 if pair[1] in ("前","第一") else 1]]
    elif label:
        entries = [e for e in entries if e[1] == key(label)]
    if field:
        return [e for e in entries if e[2] == field]
    unit = _AMOUNT.fullmatch(amount)
    if unit and len(entries) > 1:
        same_unit = [e for e in entries if (e[2] == "margin") == (unit["unit"] == "元")]
        if same_unit:
            return same_unit
    return entries


_DISPUTED = re.compile(r"(?:刚才|刚刚|已经)?(?:核实|核对|确认)?(?:有误|不对|不准|不准确|错了|说错了|看错了|写错了|报错了)")


def correction_cue(raw):
    text = re.sub(r"\s+", "", raw)
    if _EDIT.fullmatch(text):
        return "", None
    head = _HEAD.match(text)
    if head and (_DISPUTED.fullmatch(text[head.end():]) or _EDIT.fullmatch(text[head.end():])):
        return head["target"], metric(head["field"]) if head["field"] else None
    return None


_WAREHOUSE = re.compile(r"^(华东|华南|华北|华中|西南|西北|东北|东南)(?:仓库|仓|区)?[：: ]*")


def resolve_edits(parts, region):
    # Separate two named edits introduced by a single correction marker.
    expanded = []
    for text, stop in parts:
        if "、" in text:
            group = [chunk.strip() for chunk in text.split("、")]
            edit = _CHANGE_START.match(text) or (expanded and correction_cue(expanded[-1][0]))
            if (edit and all(read_edit(chunk, True) for chunk in group)) or all(
                    _HEAD.match(chunk) and _AMOUNT.search(chunk) for chunk in group):
                expanded.extend((chunk, "，") for chunk in group[:-1])
                text = group[-1]
        expanded.append((text, stop))
    parts = expanded
    output = []
    last_edit = None
    i = 0
    while i < len(parts):
        raw, end = parts[i]
        i += 1
        previous = last_edit
        last_edit = None
        cue = correction_cue(raw)
        spec = read_edit(raw) if not cue else None
        if previous and not cue:
            head = _HEAD.match(raw)
            if not spec and re.fullmatch(r"(?:商品\s*)?[A-Za-zＡ-Ｚａ-ｚ][0-9０-９]{1,4}件", raw):
                spec = read_edit(raw, True)
            if head and not spec:
                # "更正，A有300件，B有178件" shares one cue.
                repeated = read_edit(raw, True)
                if repeated and repeated[0] and _AMOUNT.fullmatch(repeated[2]):
                    if select(candidates(output), *repeated):
                        spec = repeated
                elif QUALIFIER.fullmatch(raw[head.end():]) and key(head["target"]) != previous[0]:
                    raw = head["target"] + (head["field"] or "") + "未核实"
            elif spec and not spec[0] and not spec[1] and raw.startswith("再"):
                spec = previous[0], previous[1], spec[2]
            elif not spec and _AMOUNT.search(raw) and re.match(r"^(?:活动)?(?:先放|限量|拟售|卖|利润|单件利润)", raw):
                raw = previous[0] + raw
            elif not spec and QUALIFIER.fullmatch(raw) and not raw.startswith(("以上","上述","这些","这两")):
                pos = previous[2]
                source, sep = output[pos]
                output[pos] = source + "（待澄清）", sep
                output[-1] = output[-1][0], end
                continue
        if (not spec and not cue) or not output or output[-1][1] in ("?", "？", "!", "！"):
            output.append((raw, end))
            continue
        named = (spec and spec[0]) or (cue and cue[0])
        if cue and not named and i < len(parts):
            following_edit = read_edit(parts[i][0], True)
            named = following_edit and following_edit[0]
        entries = candidates(output, bool(named))
        if len({(name, field) for _, name, field in entries}) < 2:
            output.append((raw, end))
            continue
        detail = raw
        if cue:
            target, attribute = cue
            spec = target, attribute, ""
            if i < len(parts) and end not in ("?", "？"):
                following, stop = parts[i]
                replacement = read_edit(following, True)
                if replacement:
                    detail, end = following, stop
                    i += 1
                    name, kind, amount = replacement
                    if ((name and target and key(name) != key(target)) or
                            (kind and attribute and kind != attribute)):
                        # Conflicting references cannot license either change.
                        spec = "", None, ""
                    else:
                        spec = name or target, kind or attribute, amount
        label, field, value = spec
        if _AREA.search(value):
            # Do not replace a local observation with stock from another site.
            location = _WAREHOUSE.match(value)
            start = entries[0][0]
            current = _WAREHOUSE.match(output[start][0])
            if not current:
                for earlier, _ in reversed(output[:start]):
                    current = _WAREHOUSE.fullmatch(earlier)
                    if current or not earlier:
                        break
            active = current[1] if current else region
            local = read_edit(value[location.end():], True) if location else None
            if (not local or not local[0] or location[1] != active
                    or (label and key(label) != key(local[0]))):
                output.append((value, end))
                continue
            label, field, value = local
        hits = select(entries, label, field, value)
        if not hits:
            output.append((detail + "（待澄清）", end))
            continue
        for pos, sku, kind in hits:
            original, sep = output[pos]
            valid = (len(hits) == 1 and end not in ("?", "？")
                     and _AMOUNT.fullmatch(value) and (not field or field == kind))
            updated = replace_amount(original, value) if valid else None
            output[pos] = updated or original + "（待澄清）", sep
            if updated and end in _COMMA:
                last_edit = sku, kind, pos
        # A question about the first item must not turn the last item into a question.
        output[-1] = output[-1][0], "。" if end in ("?", "？") else end
    return output


# Stock corrections in complete sentences. Work on a copy of the current
# message only. Recorded messages retain the original text and policy.
_SITE = r"(?P<site>华东|华南|华北|华中|东北|西北|西南|东南)(?:仓库|仓|区)?[：:]?"
_ITEM = rf"(?:{_SITE})?(?P<item>{_NAME})(?:的)?"
_STOCK = r"(?:可售库存|库存|可售量)"
_UNITS = r"[0-9０-９]{1,12}件"
_SOURCE = re.compile(rf"{_ITEM}(?:{_STOCK}(?:为|是|有|[:：])?|有|只剩)(?P<qty>{_UNITS})")
_FROM_TO = re.compile(rf"{_ITEM}{_STOCK}(?:从|由)(?P<old>{_UNITS})(?:更正|纠正|修正|改)(?:为|成)(?P<new>{_UNITS})")
_DENIAL = re.compile(rf"{_ITEM}(?:{_STOCK})?不是(?P<old>{_UNITS})(?:(?:而是|是)(?P<new>{_UNITS}))?")
_NEW_AMOUNT = re.compile(rf"(?:而是|应该是|应为|实际是|实际为|是)(?P<new>{_UNITS})")
_MISSTATED = re.compile(rf"(?:刚才|刚刚|之前)(?:我把|我)?{_ITEM}(?:{_STOCK})?(?:说|报|填|写|看|记)错了")
_UNCHANGED = re.compile(rf"{_ITEM}{_STOCK}(?:仍为|仍是|还是|依然是)(?P<qty>{_UNITS})")
_SCOPED = re.compile(rf"(?:更正(?:一下)?[：:]?)?{_SITE}(?P<item>{_NAME})(?:的)?(?:{_STOCK})?(?:有|为|是|应为|应该是|改为|更正为)?(?P<qty>{_UNITS})")


def clarify_stock(text):
    """Bind a correction only to matching stock, SKU, warehouse and old value."""
    from .revisions import _BREAK
    tokens = _BREAK.split(text) + [""]
    rows = []
    # Save the original fragments so that a qualifier or a question cannot
    # be dropped just because it contains a complete-looking number.
    i = 0
    while i < len(tokens) - 1:
        raw, stop = tokens[i:i+2]
        i += 2
        body = raw.strip().replace(" ", "").replace("\t", "")
        unchanged = _UNCHANGED.fullmatch(body)
        if unchanged:
            raw = (unchanged["site"] or "") + unchanged["item"] + "库存" + unchanged["qty"]
        mark = _FROM_TO.fullmatch(body) or _DENIAL.fullmatch(body) or _MISSTATED.fullmatch(body)
        cue = bool(rows and _EDIT.fullmatch(rows[-1][0].strip()) and rows[-1][1] in _COMMA)
        if not mark and (cue or body.startswith("更正")):
            mark = _SCOPED.fullmatch(body)
        if not mark or stop in ("?", "？"):
            rows.append((raw, stop))
            continue
        new = mark.groupdict().get("new") or mark.groupdict().get("qty")
        if not new and stop in _COMMA and i < len(tokens)-1:
            extra = _NEW_AMOUNT.fullmatch(tokens[i].strip().replace(" ", ""))
            if extra and tokens[i+1] not in ("?", "？"):
                new, stop = extra["new"], tokens[i+1]
                i += 2
        if not new:
            rows.append((raw, stop))
            continue

        item = key(mark["item"])
        site = mark["site"]
        old = mark.groupdict().get("old")
        label = (site + "仓" if site else "") + item + "库存"
        matches = []
        for j in range(len(rows)-1-int(cue), -1, -1):
            source, sep = rows[j]
            if sep in ("?", "？", "!", "！"):
                break
            fact = _SOURCE.fullmatch(source.strip().replace(" ", "").replace("\t", ""))
            if not fact:
                break
            if key(fact["item"]) == item and fact["site"] == site:
                matches.append((j, fact["qty"]))
            if not site and fact["site"]:
                break
        if not matches and mark.re is _SCOPED and cue:
            # Leave an implicit warehouse to the existing section resolver.
            rows.append((raw, stop))
            continue
        if cue:
            rows.pop()
        if matches:
            if len(matches) == 1 and (not old or old == matches[0][1]):
                j = matches[0][0]
                if not site and i < len(tokens)-1 and stop in _COMMA and not _DENIAL.fullmatch(
                        tokens[i].strip().replace(" ", "")):
                    # Keep the correction next to a following qualifier. The
                    # scope resolver needs to know which SKU was just edited.
                    rows.append((label + "更正为" + new, stop))
                    continue
                rows[j] = (label + new, rows[j][1])
            else:
                for j, _ in matches:
                    rows[j] = (rows[j][0] + "（待澄清）", rows[j][1])
            rows[-1] = rows[-1][0], stop
        else:
            rows.append((label + new, stop))
    return "".join(part + end for part, end in rows)
