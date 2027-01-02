"""Carry messages into a combination without trusting a raw stock number."""
import re

from .claims import WIDTH
from .count_language import explicit_result, bounded_notice
from .dispute import qualify, _NAMED, pending_items


def sources(records, *, scoped=False):
    """Keep the warehouse at message time, even when a later event changes it."""
    area = None
    result = []
    outside = {ref for r in records if r["kind"] == "resolution"
               for part in r["data"].get("clauses", [])
               if "地区不一致" in part.get("reason", "")
               for ref in r["refs"]}
    for r in records:
        if r["kind"] != "event":
            continue
        event = r["data"]
        area = event.get("changes", {}).get("region", event.get("constraints", {}).get("region", area))
        if event.get("type") != "message":
            continue
        text = event["text"]
        reports = event.get("stock_reports", [])
        explicit = {row["region"] for row in reports}
        region = next(iter(explicit)) if len(explicit)==1 else area
        notice = explicit_result(text) if scoped == 5 else text
        if scoped and (event.get("partial_control") or event.get("separate_transit")):
            result.append(dict(event=r["id"], text=text, region=region, reports=reports,
                               claims=event.get("claims", []), bounded=True, partial=max(event.get("partial_control", 1), event.get("separate_transit", 1))))
            if event.get("partial_control", 0) >= 46:
                result[-1]["movement_pending"] = event["pending_stock"]["skus"]
            continue
        # Old records did not mark range-only reports as pending.
        if scoped and event.get("pending_stock") and bounded_notice(text, region):
            result.append(dict(event=r["id"], text=text, region=region, reports=reports, claims=event.get("claims", []) if reports else [], bounded=True))
            continue
        if not reports and not (scoped and pending_items(notice, region, extended=min(scoped, 4) if scoped >= 3 else False)):
            compact = re.sub(r"[ \t]+", "", text.translate(WIDTH))
            if r["id"] in outside and re.search(r"库存|盘点|复点|可售|还剩|只剩",compact):
                result.append(dict(event=r["id"],text=text,region=area,reports=[],claims=[],ignored=True))
                continue
            if not re.search("库存|可售量|余量|件数|数量",compact) or not any(_NAMED.fullmatch(re.sub(r"^(?:华东|华南)(?:仓库|仓)?", "", part))
                       for part in re.split(r"[,，。;；\n]",compact)):
                continue
        if region is not None:
            result.append(dict(event=r["id"], text=text, region=region,
                               reports=reports, claims=event.get("claims", [])))
    return result


def receive(m, rows, refs):
    # Never modify the original transcript or the saved replay inputs.
    notes = []
    for row in rows:
        region = row["region"]
        stock = {}
        for sku in m.cat.priority:
            record = m.cat.stock.get((sku,region))
            stock[sku] = dict(available=None if record is None else
                              max(0,record["on_hand"]-record["reserved"]-record["safety"]))
        raw = m.trace.add("source_stock", dict(session=m.parent["session"], updates=[row]), refs)
        if row.get("ignored"):
            notes.append(f"单品会话中的消息不属于当时选择的{region}仓，未用于调整库存。")
            refs = [raw]
            continue
        reports = [dict(r) for r in row["reports"]]
        claims = list(row["claims"])
        unclear = []
        if row.get("partial", 0) >= 17:
            from .claims import parse_message
            _, unclear = parse_message(row["text"], m.cat, region, policy=row["partial"]+27)
        start = len(m.trace.records)
        decisions = qualify(row["text"], region, claims, reports, unclear, m.open_cases,
                            m.trace, raw, stock, strict=True, bounded=row.get("bounded", False), partial=row.get("partial", False), scoped=m.parent.get("confirmed_only", 0) if m.parent.get("confirmed_only", 0) >= 2 else False)
        if reports:
            m.observations.append(dict(event=row["event"], reports=reports, claims=claims))
        for issue in unclear:
            notes.append(issue["reason"]+"。")
        for decision in m.trace.records[start:]:
            data = decision["data"]
            if data["status"]=="resolved":
                notes.append(f'{region}仓商品 {data["sku"]} 的库存争议已根据复点记录解除。')
        refs = [raw, *decisions]
    return refs, "".join(notes)
