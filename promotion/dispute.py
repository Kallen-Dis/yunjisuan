"""Quarantine incompatible observations per region and SKU before computing limits."""
import re
from .claims import WIDTH
from .count_language import _FEEDBACK, _SKU, pending_items, explicit_result
from .speech import cn

_COUNT = re.compile(rf"({_SKU})(?:的)?(?:库存|可售库存|现货|可售量|可售|有)(?:有|是|为)?"
                    r"([0-9零一二三四五六七八九十百千万两]{1,12})件(?:了)?")
def continued(text,region,claims,reports):
    # An explicit warehouse heading covers consecutive stock clauses only.
    # Never lift an unparsed number into a decision.
    active = False
    known = {(c["sku"],c["claimed"]) for c in claims if c["metric"]=="stock"}
    used = {(r["sku"],r["count"]) for r in reports}
    parts = re.split(r"([，,。！？!?；;\n])", text.translate(WIDTH))
    compact = lambda s: re.sub(r"\s+","",s)
    for i in range(0,len(parts),2):
        if not i or parts[i-1] not in "，,":
            active = False
            continue
        header = re.sub(r"(仓库|仓)(回复|盘点|复点|清点|刚查过)\s*$",r"\1反馈",parts[i-2])
        head = _FEEDBACK.match(header+parts[i-1]+parts[i])
        if head:
            active = head[2]==region
            continue
        m = _COUNT.fullmatch(compact(parts[i]))
        if not m or (i+1<len(parts) and parts[i+1] in "？?"):
            active = False
        elif active:
            key = (compact(m[1]).removeprefix("商品").upper(),cn(m[2]))
            if key in known and key not in used:
                reports.append(dict(sku=key[0],count=key[1],region=region,recount=False))
                used.add(key)


_NAMED = re.compile(
    r"(?:刚才说的|刚报的|刚才的)?(?:商品)?([A-Za-z](?:\d{5})?)(?:的)?"
    r"(?:可售库存|库存|可售量|件数|数量|余量)?(?:还|尚|仍|暂时)?"
    r"(未核实|没核实|未经核实|待核实|没确认|待确认|未确认|不确定|有疑问|"
    r"先别用|别用|不要用|撤回|先不用|不对|有误|报错了|作废)")
_WAIT = {"未核实","没核实","未经核实","待核实","没确认","待确认","未确认","不确定","有疑问"}


def qualify(text, region, claims, reports, unclear, open_cases, trace, source, prior, *, strict=False, scoped=False, bounded=False, partial=False):
    """An unresolved pair never supplies a numerical cap or overwrites another item."""
    continued(text,region,claims,reports)
    values = {}
    for report in reports:
        values.setdefault(report["sku"],set()).add(report["count"])
    skipped = {}
    for item in unclear:
        if "尚未核实" in item["reason"]:
            match = re.fullmatch(r"(?:商品)?([A-Za-z](?:\d{5})?)(?:的)?(?:还剩|只剩|库存|现货|可售|可售量|有)(?:为|是|有)?(\d{1,12})件",re.sub(r"\s+","",item["text"]))
            if match and match[1].upper() in prior:
                skipped.setdefault(match[1].upper(),set()).add(int(match[2]))
    named = {}
    area = region
    pieces = re.split(r"([，,；;。！？!?\n])",text.translate(WIDTH))
    for i in range(0,len(pieces),2):
        part = pieces[i]
        if i+1<len(pieces) and pieces[i+1] in "?!？！":
            continue
        part = re.sub(r"\s+","",part)
        label = re.match(r"(华东|华南|华中|华北|东北|西北|西南)(?:仓库|仓)?",part)
        if label:
            area = label[1]
            part = part[label.end():]
        match = _NAMED.fullmatch(part)
        if match and area == region and match[1].upper() in prior and match[2] in _WAIT and (
                match[1].upper() in skipped or re.search(r"库存|可售量|余量|件数|数量",part)):
            values.setdefault(match[1].upper(),skipped.get(match[1].upper(),set()))
        if match and area == region and match[1].upper() in values:
            named[match[1].upper()] = match[2]
    if scoped:
        from .count_language import separate_transit
        notice = separate_transit(text, region if partial >= 2 else None, details=max(0, partial - 3)) if partial and reports else text
        if scoped == 5:
            notice = explicit_result(notice)
        waiting = pending_items(notice, region, extended=min(scoped, 4) if scoped >= 3 else False)
        if bounded:
            from .count_language import bounded_notice
            waiting.update(bounded_notice(text, region))
        if partial:
            from .count_language import partial_counts
            waiting.update(partial_counts(text, region, scoped=partial >= 2, chains=partial >= 3, details=max(0, partial - 3))[1])
        if partial >= 17:
            from .count_language import unresolved_recounts
            waiting.update(unresolved_recounts(text, unclear, contextual=partial >= 18, region=region if partial >= 49 else None))
        if partial >= 46:
            from .count_language import transaction_followup, movement_words
            waiting.update(transaction_followup(movement_words(text) if partial >= 47 else text, region, trace.records[:-1]))
            if trace.records[-1]["kind"] == "source_stock":
                waiting.update(trace.records[-1]["data"]["updates"][0].get("movement_pending", []))
        for sku in sorted(waiting):
            if sku in prior:
                values.setdefault(sku, skipped.get(sku, set()))
                named[sku] = "待确认"
    for claim in claims:
        if claim["metric"]=="stock" and claim["sku"] in values:
            values[claim["sku"]].add(claim["claimed"])
    blocked = set()
    decisions = []
    for sku, counts in sorted(values.items()):
        old = open_cases.get((region,sku))
        reason = named.get(sku)
        conflict = len(counts)>1
        if not conflict and not reason and not old:
            continue
        status = "resolved"
        if reason:
            status = "pending" if reason in _WAIT else "withdrawn"
        elif conflict:
            status = "conflict"
        elif strict and old:
            # A report about another item or warehouse cannot clear this dispute.
            bound = prior.get(sku, {}).get("available")
            confirmed = [r for r in reports if r["region"] == region and r["sku"] == sku
                         and r["recount"] and r["count"] in counts]
            if not confirmed:
                status = "unverified"
            elif bound is None or confirmed[0]["count"] > bound:
                status = "outside_ledger"
            else:
                # Replace only this SKU's earlier cap, not the ledger or other items.
                confirmed[0]["supersedes"] = old["ref"]
        info = dict(sku=sku, region=region, counts=sorted(counts), status=status, source=source)
        refs = [source] + ([old["ref"]] if old else [])
        ref = trace.add("stock_dispute",info,refs)
        decisions.append(ref)
        if status=="resolved":
            open_cases.pop((region,sku))
            continue
        blocked.add(sku)
        if status=="withdrawn":
            note = f"商品 {sku} 的库存数字已撤回，不用于分配"
        else:
            if status in ("unverified","outside_ledger"):
                open_cases[(region,sku)] = dict(old,ref=ref)
                if status == "unverified":
                    note = f"这条消息没有给出{region}仓商品 {sku} 的复点结果，暂不采用新数量"
                elif bound is None:
                    note = f"{region}仓缺少商品 {sku} 的库存记录，无法核对本次盘点数量"
                else:
                    note = (f"{region}仓商品 {sku} 的盘点数量为 {max(counts)} 件，"
                            f"超过账面可售的 {bound} 件，请核对仓库和数量")
                unclear.append(dict(text=text,reason=note,ref=ref))
                continue
            open_cases[(region,sku)] = dict(**info,ref=ref)
            label = "、".join(str(n)+" 件" for n in sorted(counts))
            note = (f"{region}仓商品 {sku} 的库存记录互相矛盾（{label}），请提供复点结果" if conflict
                    else f"{region}仓商品 {sku} 的库存数量尚未核实")
        unclear.append(dict(text=text,reason=note,ref=ref))
    reports[:] = [r for r in reports if r["sku"] not in blocked]
    claims[:] = [c for c in claims if not (c["sku"] in blocked and c["metric"]=="stock")]
    return decisions
