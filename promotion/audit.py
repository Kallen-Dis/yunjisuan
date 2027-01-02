"""Recalculate decisions from raw SIM catalog data, never from model annotations."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path

from .agents import ROLE_NAMES, rule_summary, verification_note
from .claims import CLAIM_POLICY, parse_message
from .grounding import (check_summary, fallback_note, matches_stock_rows, matches_price_rows, matches_resolutions,
                        missing_results, uncited_results)
from .data import Catalog, Constraints, same_value, unique_fields
from .model import LOCAL_REPLY_LIMIT
from .reuse import ROTATION, WITH_HISTORY, snapshot

# Reference dependencies are deliberately independent of scheduler configuration.
DEPENDENCIES = {"inventory": {"region"}, "pricing": {"coupon", "min_margin"},
                "planner": {"region", "quantity", "coupon", "min_margin"}}


class AuditError(ValueError):
    pass


def require(condition, record, reason):
    if not condition:
        raise AuditError(f"{record}: {reason}")


def inventory(catalog, sku, c):
    row = catalog.stock.get((sku, c.region))
    if row is None:
        return None, None
    return max(0, row["on_hand"] - (row["reserved"] + row["safety"])), row["warehouse"]


def pricing(catalog, sku, c):
    p = catalog.products[sku]
    gross = p["price"] - p["cost"] - p["fee"]
    ceiling = min(p["price"] - 1, gross - c.min_margin)
    return dict(pay_price=p["price"] - c.coupon, margin=gross - c.coupon,
                max_coupon=None if ceiling < 0 else ceiling, eligible=c.coupon <= ceiling,
                formula=[p["price"], c.coupon, p["cost"], p["fee"]])


def decision(catalog, c):
    """Independent reference: ranked feasibility, then largest viable alternative."""
    stock = {s: inventory(catalog, s, c)[0] for s in catalog.priority}
    prices = {s: pricing(catalog, s, c) for s in catalog.priority}
    pending = [s for s, n in stock.items() if n is None]
    usable = [s for s in stock if stock[s] and prices[s]["eligible"]]
    for sku in usable:
        if stock[sku] >= c.quantity:
            return dict(status="ready", sku=sku, quantity=c.quantity, available=stock[sku],
                        coupon=c.coupon, pay_price=prices[sku]["pay_price"],
                        margin=prices[sku]["margin"], pending_skus=pending)
    alt = max(usable, key=stock.get, default=None)
    return dict(status="blocked", sku=None, reason="no_eligible_product",
                max_known_available=max((n for n in stock.values() if n is not None), default=None),
                pending_skus=pending, alternative=None if not alt else
                dict(sku=alt, quantity=stock[alt], requires_approval=True))


def check_lineage(index):
    """Account for every judgment via a validated product or a resolved claim."""
    used = set()
    for row in index.values():
        data = row["data"]
        if row["kind"] == "resolution" and "metric" in data:
            used.add(data["proof"])
        if row["kind"] != "artifact":
            continue
        out = data["output"]
        if data["role"] == "planner":
            used.update(out["judgments"].values())
        elif "rows" in out:
            used.update(item["fact_id"] for item in out["rows"].values())
    actual = {k for k, r in index.items() if r["kind"] == "judgment"}
    require(used == actual, "judgment", "存在未归属的判断或判断类型不符")
    used_sources = {"rules"}
    for key in used:
        fact = index[key]
        name = fact["data"]["judgment"]
        if name in ("available_stock", "unit_economics", "supplied_inventory", "supplied_pricing"):
            used_sources.update(fact["refs"][:2 if name.startswith("supplied_") else 1])
    sources = {k for k, r in index.items() if r["kind"] == "evidence"}
    require(sources == used_sources, "evidence", "原始资料的类型或关联范围不符")


def check_rows(catalog, c, fields, role, record, index, *, selected=None):
    rid = record["id"]
    output = record["data"]["output"]
    require(set(output["rows"]) == set(catalog.priority if selected is None else selected), rid, "商品集合不完整")
    required = ["region"] if role == "inventory" else ["coupon", "min_margin"]
    for field in required:
        require(same_value(output[field], getattr(c, field)), rid, "上游条件过期")
    require(set(output) == {"rows", *required} and
            record["refs"][1:] == [row["fact_id"] for row in output["rows"].values()],
            rid, "上游字段或逐项引用与产物不符")
    for sku, row in output["rows"].items():
        fid = row["fact_id"]
        require(fid in record["refs"], rid, "产物没有引用对应事实")
        fact = index[fid]
        state = "verified"
        if role == "inventory":
            value, warehouse = inventory(catalog, sku, c)
            source = f"stock:{sku}:{c.region}"
            if value is None:
                state, source = "pending", f"missing:{sku}:{c.region}"
            name = "available_stock"
            expected = dict(available=value, warehouse=warehouse)
        else:
            value = expected = pricing(catalog, sku, c)
            source, name = f"product:{sku}", "unit_economics"
        require(same_value(row, dict(expected, fact_id=fid)), rid, f"{sku} 计算值不一致")
        require(fact["kind"] == "judgment" and same_value(fact["data"], dict(
            judgment=name, value=value, status=state)), fid, "事实值或核实状态错误")
        require(fact["refs"] == [source, *(fields[k] for k in required)], fid, "来源或约束版本过期")


def check_plan(catalog, c, fields, record, index, active, resolutions):
    rid = record["id"]
    out = record["data"]["output"]
    expected = decision(catalog, c)
    ids = out["judgments"]
    inputs = [active["inventory"], active["pricing"], "rules", *fields.values(), *resolutions]
    require(out["constraints"] == asdict(c), rid, "策划条件过期")
    require(all(out.get(k) == v and k in out for k, v in expected.items()), rid, "决策与独立复算不符")
    require(set(inputs + list(ids.values())) <= set(record["refs"]), rid, "策划产物缺少引用")
    require(set(ids) == {"selection", "stock", "margin"} | ({"correction"} if resolutions else set()),
            rid, "缺少判断或沿用已失效的纠偏")
    selection = index[ids["selection"]]
    require(selection["refs"] == inputs and same_value(selection["data"], dict(
        judgment="promotion_decision", value=expected, status="verified")), rid, "选品依据或结论错误")
    if resolutions:
        fix = index[ids["correction"]]
        require(fix["refs"] == list(resolutions) and fix["data"] == dict(
            judgment="claim_handling", value="reviewed", status="verified"), rid, "纠偏证据不完整")
    candidates = []
    for sku in catalog.priority:
        n, _ = inventory(catalog, sku, c)
        price = pricing(catalog, sku, c)
        reasons = ["stock_pending"] if n is None else ["insufficient_stock"] if n < c.quantity else []
        if not price["eligible"]:
            reasons.append("pricing_ineligible")
        candidates.append(dict(sku=sku, available=n, margin=price["margin"], reasons=reasons))
    require(out["candidates"] == candidates, rid, "候选商品或淘汰原因不符")
    reviews = []
    for ref in resolutions:
        claim = index[ref]["data"]
        if claim["metric"] == "margin":
            fresh = index[active["pricing"]]["data"]["output"]["rows"][claim["sku"]]
            require(claim["verified"] == fresh["margin"], rid, "利润主张核实值与当前定价不符")
        if claim["metric"] != "quantity" or claim["status"] != "verified":
            continue
        sku = claim["sku"]
        price = pricing(catalog, sku, c)
        status = "matches_plan" if sku == expected["sku"] else "lower_priority"
        if claim["claimed"] != c.quantity:
            status = "different_limit"
        if not price["eligible"]:
            status = "price_blocked"
        reviews.append(dict(resolution=ref, sku=sku, quantity=claim["claimed"],
                            status=status, margin=price["margin"]))
    require(out.get("limit_reviews", []) == reviews, rid, "库存核实与策划判断不一致")
    full = dict(expected, judgments=ids, candidates=candidates, constraints=asdict(c))
    if reviews:
        full["limit_reviews"] = reviews
    require(same_value(out, full), rid, "策划字段或类型不一致")
    for item, role in (("stock", "inventory"), ("margin", "pricing")):
        rows = index[active[role]]["data"]["output"]["rows"]
        if expected["sku"]:
            require(ids[item] == rows[expected["sku"]]["fact_id"], rid, "不同商品或版本的判断混用")
        else:
            fact = index[ids[item]]
            name, value = "pricing_screen", "verified"
            if item == "stock":
                name = "known_stock_limit"
                value = {"max": expected["max_known_available"], "pending": expected["pending_skus"]}
            require(fact["refs"] == [r["fact_id"] for r in rows.values()] and
                    same_value(fact["data"], dict(judgment=name, value=value, status="verified")), rid, "阻塞依据不完整")


def check_evidence(record, catalog):
    rid, data, refs = record["id"], record["data"], record["refs"]
    if rid == "rules":
        raw = catalog.rules
    elif rid.startswith("product:"):
        raw = catalog.products[rid.split(":")[1]]
    else:
        tag, sku, area = rid.split(":")
        raw = catalog.stock.get((sku, area))
        require(tag == ("missing" if raw is None else "stock"), rid, "缺失标记错误")
        if raw is None:
            raw = dict(sku=sku, region=area, found=False)
    require(not refs, rid, "原始记录不应有上游引用")
    require(same_value(data, dict(source=catalog.path.name, locator=rid, json_pointer=catalog.pointers.get(rid),
                                  snapshot=catalog.dataset, value=raw)), rid, "原始资料不一致")


def check_dispatch(record, session, event, active, claims, turns, expected_dispatch, proposal):
    rid, data, refs = record["id"], record["data"], record["refs"]
    require(expected_dispatch is None, rid, "前次调度未结束")
    ready = {}
    for role in ("inventory", "pricing"):
        if any((item["metric"] == "margin") == (role == "pricing") for _, item in claims):
            ready[role] = "verify"
    for role in ("inventory", "pricing"):
        if role not in active:
            ready.setdefault(role, "produce")
    if not ready and "planner" not in active:
        ready["planner"] = "produce"
    require(ready and data["ready_actions"] == ready, rid, "候选动作不符")
    order = None
    if session["strategy"] in ROTATION:
        chosen = ("inventory", "pricing", "planner")[turns % 3]
        why = "fixed_rotation"
    else:
        if (session.get("check_order") == 2 or "check_priority" in data) and list(ready.values()).count("verify") == 2:
            from .triage import priority
            plan = proposal["data"]["output"]
            target = plan.get("sku") or (plan.get("alternative") or {}).get("sku")
            order = priority([item for _, item in claims], ([target] if target else [], proposal["id"]))
        chosen = order["first"] if order else next(iter(ready))
        why = "unverified_claim" if ready[chosen] == "verify" else "missing_or_stale_artifact"
    require(same_value(data.get("check_priority"), order), rid, "复核的优先依据不符")
    require(data["role"] == chosen and data["action"] == ready.get(chosen, "no_work")
            and data["strategy"] == session["strategy"] and data["reason"] == why
            and refs == [event, *active.values()], rid, "调度决策或来源不符")
    turns += 1
    require(type(data["turn"]) is int and data["turn"] == turns <= session["max_turns"] and data["valid_artifacts"] == active,
            rid, "调度回合或有效产物不符")
    return turns, rid


def check_dispatch_result(record, index, expected_dispatch):
    rid, data, refs = record["id"], record["data"], record["refs"]
    require(expected_dispatch and refs and refs[0] == expected_dispatch, rid, "调度结果缺少关联")
    dispatch = index[expected_dispatch]["data"]
    require(data["role"] == dispatch["role"], rid, "调度角色不一致")
    if dispatch["action"] == "no_work":
        require(data["status"] == "no_work" and len(refs) == 1, rid, "空转记录不符")
    else:
        artifact = index[data["artifact_id"]]
        require(data["status"] == "completed" and refs == [expected_dispatch, artifact["id"]]
                and artifact["kind"] == "artifact" and artifact["data"]["role"] == data["role"]
                and expected_dispatch in artifact["refs"], rid, "调度没有对应的产物")


def check_resolution(record, index, catalog, c, fields, claims, resolutions):
    rid, data, refs = record["id"], record["data"], record["refs"]
    metric, sku, amount = data["metric"], data["sku"], data["claimed"]
    role = "pricing" if metric == "margin" else "inventory"
    item = (data["event"], dict(metric=metric, sku=sku, claimed=amount))
    require(item in claims and data["event"] in refs, rid, "主张来源缺失")
    claims.remove(item)
    value = (pricing(catalog, sku, c)["margin"] if role == "pricing"
             else inventory(catalog, sku, c)[0])
    correct = amount == value or (metric == "quantity" and value is not None and amount <= value)
    status = "pending" if value is None else ("verified" if correct else "rejected")
    proof = index[data["proof"]]
    if role == "pricing":
        sources = [f"product:{sku}", fields["coupon"], fields["min_margin"]]
        fact = pricing(catalog, sku, c)
    else:
        tag = "missing" if value is None else "stock"
        sources, fact = [f"{tag}:{sku}:{c.region}", fields["region"]], value
    require(type(amount) is int and same_value(data["verified"], value) and data["status"] == status
            and proof["kind"] == "judgment"
            and proof["data"]["judgment"] == ("unit_economics" if role == "pricing" else "available_stock")
            and proof["refs"] == sources and same_value(proof["data"]["value"], fact)
            and proof["data"]["status"] == ("pending" if value is None else "verified"),
            rid, "纠偏结果或证据不符")
    resolutions[rid] = role


def check_reuse(record, index, session, catalog, c, fields, event, version, originals, active):
    rid, data, refs = record["id"], record["data"], record["refs"]
    role = data["role"]
    values = {k: getattr(c, k) for k in sorted(DEPENDENCIES[role])}
    require(session["strategy"] in WITH_HISTORY and role not in active
            and data["from"] in originals and data["snapshot"] == snapshot(catalog)
            and data["inputs"] == values and data["version"] == version
            and refs == [event, data["from"], *(fields[k] for k in values)], rid, "历史复用条件错误")
    origin = index[data["from"]]["data"]
    require(origin["role"] == role, rid, "历史产物角色不符")
    if data.get("operation") == "rescreen":
        changes = index[event]["data"].get("changes", {})
        require(role == "pricing" and ("coupon" in changes or "min_margin" in changes)
                and (session["strategy"] != "reuse" or "coupon" not in changes)
                and origin["output"]["coupon"] == c.coupon
                and origin["output"]["min_margin"] != c.min_margin,
                rid, "利润筛选未使用同券额的定价依据")
    else:
        require("operation" not in data and all(origin["output"][k] == v for k, v in values.items()),
                rid, "历史来源与当前约束不符")


def claims_for_review(claims):
    return [dict(claim, event=event) for event, claim in claims]


def check_rule_note(note, output, rid, failure=None):
    """Compare the displayed words with the independently checked artifact."""
    expected = rule_summary(output)
    if failure is not None:
        expected = fallback_note(expected, failure)
    if note["text"] != expected and "resolutions" in output:
        # Older archives used a shorter pending notice and a generic capacity verdict.
        legacy = "；".join(verification_note(r, detailed=False) for r in output["resolutions"])
        legacy = legacy.replace("库存足够，是否采用由策划核查", "通过数据核实")
        expected = fallback_note(legacy, failure) if failure is not None else legacy
    require(not note["evidence_ids"] and note["text"] == expected, rid, "规则说明与核查产物不符")


def check_turn(records, session, dispatch, *, history=()):
    """Tie calls and messages to a single dispatch, not just an aggregate count."""
    rid = dispatch["id"]
    data = dispatch["data"]
    actions = [r for r in records if r["kind"] in {"model_call", "message", "artifact"}]
    if data["action"] == "no_work":
        require(not actions, rid, "空转回合不应产生模型调用或产物")
        return
    offline = session["model_mode"] == "offline"
    expected = ["artifact", "message"] if offline else ["model_call", "artifact", "message"]
    require([r["kind"] for r in actions] == expected, rid, "单回合调用、产物或发言缺失或重复")
    product, message = actions[-2:]
    if data["action"] == "verify":
        resolved = [r["id"] for r in records if r["kind"] == "resolution"]
        require(resolved and product["refs"] == [rid, *resolved], rid, "复核产物未逐项收录本回合处置记录")
    note = message["data"]
    require(message["refs"][0] == product["id"] and note["speaker"] == data["role"],
            rid, "发言未绑定本回合产物")
    if offline:
        require(note["origin"] == "offline", rid, "离线发言来源错误")
        check_rule_note(note, product["data"]["output"], rid)
        return
    call = actions[0]["data"]
    require(call["role"] == ROLE_NAMES[data["role"]] and call["model"] == session["model_name"]
            and actions[0]["refs"] == product["refs"][1:], rid, "模型调用角色或依据与产物不符")
    require((call["status"], note["origin"]) in (("ok", "llm"), ("failed", "fallback")),
            rid, "模型调用状态与发言来源不符")
    if "summary_ref" in call:
        require(data["role"] == "planner"
                and call["summary_ref"] == product["data"]["output"]["judgments"]["selection"]
                and (note["evidence_ids"] == [call["summary_ref"]] if call["status"] == "ok"
                     else not note["evidence_ids"]), rid, "策划说明未引用本次选品判断")
    output = product["data"]["output"]
    if "reply_limit" in call:
        size = len(output.get("resolutions", []))
        require(session["model_mode"] == "local-llm" and call.get("per_resolution") is True
                and size >= 3 and same_value(call["reply_limit"], min(384, size * 48)),
                rid, "多项核查的生成上限与记录不符")
    if session["model_mode"] == "local-llm" and call.get("output_tokens") is not None:
        require(type(call["output_tokens"]) is int
                and call["output_tokens"] <= call.get("reply_limit", LOCAL_REPLY_LIMIT),
                rid, "本地模型输出用量与生成上限不符")
    if call["status"] == "failed":
        require(all(k in call and (call[k] is None or (type(call[k]) is int and call[k] >= 0))
                    for k in ("input_tokens", "output_tokens")), rid, "失败调用的用量记录不符")
        check_rule_note(note, output, rid, call)
    if "citation_error" in call or call.get("error") == "CitationMismatch":
        issue = call.get("citation_error")
        require(call["status"] == "failed" and call.get("error") == "CitationMismatch"
                and not note["evidence_ids"] and isinstance(issue, dict)
                and isinstance(issue.get("summary"), str) and check_summary(issue["summary"], output)
                and isinstance(issue.get("supplied"), list) and issue["supplied"]
                and all(ref in actions[0]["refs"] for ref in issue["supplied"]),
                rid, "引用异常记录不完整")
        missing = uncited_results(issue["summary"], output, issue["supplied"])
        require(missing and issue.get("missing") == missing, rid, "缺少的引用与模型原文不符")
    if call["status"] == "ok":
        if call.get("per_resolution"):
            checks = output.get("resolutions", [])
            require(checks and note["evidence_ids"] == [r["id"] for r in checks]
                    and matches_resolutions(note["text"].split("；"), checks), rid, "核查编号与对应说明不符")
        if call.get("numbered_stock"):
            require(data["role"] == "inventory" and "region" in output
                    and note["evidence_ids"] == [row["fact_id"] for row in output["rows"].values()]
                    and matches_stock_rows(note["text"].split("；"), output), rid, "库存说明和逐项依据不符")
        if call.get("per_stock"):
            require(data["role"] == "inventory" and output["region"] in note["text"] and len(output["rows"]) == 1
                    and note["evidence_ids"] == [row["fact_id"] for row in output["rows"].values()]
                    and check_summary(note["text"], output) and not missing_results(note["text"], output),
                    rid, "库存编号与商品说明不符")
        if call.get("per_price"):
            require(data["role"] == "pricing" and "rows" in output
                    and note["evidence_ids"] == [row["fact_id"] for row in output["rows"].values()]
                    and matches_price_rows(note["text"].split("；"), output), rid, "定价编号与对应说明不符")
        if "checked_summary" in call:
            require(call["checked_summary"] is True and check_summary(note["text"], output, history=history),
                    rid, "模型说明与本回合产物不符")
        require(not uncited_results(note["text"], output, note["evidence_ids"]), rid, "模型引用未覆盖所述结果")
        if "missing_results" in call:
            actual = missing_results(note["text"], output)
            require(call.get("checked_summary") and call["missing_results"] == actual,
                    rid, "模型说明遗漏项与原文不符")
        counts = (call["input_tokens"], call["output_tokens"])
        require(note["evidence_ids"] and all(n is None or (type(n) is int and n > 0) for n in counts)
                and call.get("usage_incomplete", False) is (None in counts),
                rid, "成功调用缺少引用或用量标记不符")


def audit(records, catalog=None):
    return replay_chat(records, catalog, finished=True)["plans"]


def replay_chat(records, catalog, *, finished):
    """Replay a saved checkpoint without inventing a final record for an open chat."""
    catalog = catalog or Catalog()
    index, active, fields, resolutions = {}, {}, {}, {}
    originals, plans = set(), []
    claims = []
    version = turns = 0
    c = event = None
    pending_fields = set()
    expected_dispatch = None
    session = final = None
    invalidated = {}
    pending_reuse = None
    explanation = None
    withheld = []
    draft = None
    for seq, record in enumerate(records, 1):
        rid, kind, data, refs = (record[k] for k in ("id", "kind", "data", "refs"))
        if rid == "rules" or rid.startswith(("stock:", "product:", "missing:")):
            require(kind == "evidence", rid, "原始资料必须为证据记录")
        require(kind in {"event", "session", "checkpoint", "invalidation", "constraint", "evidence",
                         "dispatch", "dispatch_result", "reuse", "artifact", "message", "model_call",
                         "resolution", "judgment", "joint_stock", "joint_limits", "final"}, rid, "未知记录类型")
        require(seq <= 2 or version > 0, rid, "缺少初始事件")
        require(final is None and same_value(record["seq"], seq) and rid not in index, rid, "日志顺序或编号错误")
        require(len(refs) == len(set(refs)) and all(i in index for i in refs), rid, "引用断裂或指向未来")
        index[rid] = record
        if explanation is not None and kind != "invalidation":
            require(kind == "resolution" and data == explanation and refs == [event], rid,
                    "缺失待澄清记录或原文不符")
            if index[event]["data"].get("decision_notes"):
                for item in explanation["clauses"]:
                    withheld.append(dict(event=event, resolution=rid, text=item["text"], reason=item["reason"]))
            explanation = None
        elif kind == "resolution" and "metric" not in data:
            raise AuditError(f"{rid}: 待澄清记录没有来源")
        if kind in ("message", "model_call"):
            require(expected_dispatch is not None, rid, "调度外的模型调用或发言")
        if kind != "constraint":
            require(not pending_fields, rid, "变更后的条件记录不完整")
        if kind not in ("invalidation", "constraint"):
            require(not invalidated, rid, "缺少产物失效记录")
        if kind == "event":
            require("stock_reports" not in data or data["type"] == "message", rid, "盘点记录来源错误")
            notice = data.get("text", "")
            if "separate_transit" in data:
                from .count_language import separate_transit
                require(data["type"] == "message" and data.get("stock_reports") and
                        any(same_value(data["separate_transit"], v) for v in (1, 2, 4, 5, 6, 7, 9)) and
                        separate_transit(notice, c.region if data["separate_transit"] >= 2 else None, details=max(0, data["separate_transit"] - 3)) != notice,
                        rid, "另计在途数量与复点记录不一致")
                notice = separate_transit(notice, c.region if data["separate_transit"] >= 2 else None, details=max(0, data["separate_transit"] - 3))
            if "partial_control" in data:
                require("pending_stock" in data and any(same_value(data["partial_control"], v) for v in (1, 2, 3, 4, 5, 6, 7, 9, 11, 12, 14, 15, 17, 18, 19, 20, 23, 24, 25, 28, 31, 34, 36, 37, 38, 39, 40, 46, 47, 48, 49, 50, 51, 52)), rid, "未核实的部分库存缺少来源")
            if "pending_stock" in data:
                from .count_language import pending_notices
                require(data["type"] == "message", rid, "待核实库存来源错误")
                pending_items_here = pending_notices(notice, c.region,
                    data.get("stock_reports", []), data["claims"]) & set(catalog.priority)
                if data.get("partial_control"):
                    from .count_language import partial_counts
                    extra = partial_counts(data["text"], c.region, scoped=data["partial_control"] >= 2,
                                           chains=data["partial_control"] >= 3, details=max(0, data["partial_control"] - 3))[1] & set(catalog.priority)
                    if data["partial_control"] >= 17:
                        from .count_language import unresolved_recounts
                        _, skipped = parse_message(data["text"], catalog, c.region, policy=data["partial_control"]+27, quantity=c.quantity)
                        extra.update(unresolved_recounts(data["text"], skipped, contextual=data["partial_control"] >= 18,
                                                    region=c.region if data["partial_control"] >= 49 else None) & set(catalog.priority))
                    if data["partial_control"] >= 46:
                        from .count_language import transaction_followup, movement_words
                        note = movement_words(data["text"]) if data["partial_control"] >= 47 else data["text"]
                        extra.update(transaction_followup(note, c.region, records[:seq-1]))
                    require(extra - pending_items_here, rid, "部分库存与消息不符")
                    pending_items_here.update(extra)
                require(pending_items_here and same_value(data["pending_stock"],
                        dict(region=c.region, skus=sorted(pending_items_here))), rid, "待核实商品与原文不一致")
            if data["type"] in {"initial", "update"}:
                require(data["source"] == "user", rid, "正式条件来源错误")
            require(not expected_dispatch and not pending_reuse and
                    (data["type"] == "initial" or draft is not None), rid, "干预时机错误")
            event = rid
            if data["type"] == "message":
                policy = data.get("claim_policy", 1)
                require(type(policy) is int and 1 <= policy <= CLAIM_POLICY, rid, "未知的群聊解析版本")
                reports = []
                parsed, unclear = parse_message(data["text"], catalog, c.region, policy=policy,
                                                quantity=c.quantity, reports=reports, coupon=c.coupon)
                require(same_value(data.get("stock_reports"), reports or None)
                        and ("stock_reports" in data) == bool(reports), rid, "盘点记录与消息不一致")
                if policy >= 3 and not reports:
                    require(all((parsed, unclear) != parse_message(data["text"], catalog, c.region, policy=earlier, quantity=c.quantity, coupon=c.coupon)
                                for earlier in range(1, policy)), rid, "群聊解析版本与记录不符")
                require(same_value(parsed, data["claims"]), rid, "主张与群聊原文不符")
                if "decision_notes" in data:
                    require(unclear and same_value(data["decision_notes"], 1), rid, "待澄清事项版本错误")
                if unclear:
                    explanation = dict(status="pending", reason="clarification_required", clauses=unclear)
                elif not parsed:
                    explanation = dict(status="pending", reason="no_supported_claim")
            if data["type"] == "initial":
                require(version == 0 and seq == 2 and "rules" in index, rid, "初始事件重复")
                c = Constraints(**data["constraints"]).validate(catalog.regions)
                version = 1
                pending_fields = set(data["constraints"])
            elif data["type"] == "update":
                changes = data["changes"]
                retained = data.get("retained_margins", [])
                if "retained_margins" in data:
                    require(session["strategy"] in WITH_HISTORY and data["source"] == "user"
                            and "approved_plan" not in data and "min_margin" in changes
                            and "coupon" not in changes and retained and refs == retained
                            and retained == [i for i, role in resolutions.items() if role == "pricing"],
                            rid, "利润金额核查不适用于当前条件")
                elif "approved_plan" in data or refs:
                    previous = active.get("planner")
                    require(previous and data.get("approved_plan") == previous and refs == [previous]
                            and data["source"] == "user", rid, "确认记录未引用当前方案")
                    from .stock_alerts import bounded_offer
                    alt = bounded_offer(index[previous]["data"]["output"], index.values(), c.region).get("alternative")
                    require(alt and alt["requires_approval"] and changes == {"quantity": alt["quantity"]},
                            rid, "确认的数量与备选不符")
                c = c.update(changes, catalog.regions)
                version += bool(changes)
                pending_fields = set(changes)
                for role, keys in DEPENDENCIES.items():
                    if keys.intersection(changes) and role in active:
                        invalidated[role] = active.pop(role)
                resolutions = {i: role for i, role in resolutions.items()
                               if i in retained or not DEPENDENCIES[role].intersection(changes)}
            elif data["type"] in ("claim", "message", "confirm"):
                incoming = data["claims"]
                require(data["source"] == "group_chat" and (data["type"] != "confirm" or not incoming),
                        rid, "群聊来源或确认内容错误")
                require(isinstance(incoming, list) and all(
                    isinstance(q, dict) and set(q) == {"sku", "metric", "claimed"}
                    and q["sku"] in catalog.products and q["metric"] in ("margin", "stock", "quantity")
                    and type(q["claimed"]) is int
                    and (q["metric"] == "margin" or q["claimed"] >= int(q["metric"] == "quantity"))
                    for q in incoming), rid, "主张的商品、指标或数值不符")
                pending = incoming
                needs_basis = (data["type"] == "message" and policy >= 12 and
                               (parsed, unclear) != parse_message(data["text"], catalog, c.region, policy=policy, coupon=c.coupon))
                check_refs = refs
                if needs_basis:
                    require(data.get("quantity_basis") == fields["quantity"] and
                            refs[:1] == [fields["quantity"]], rid, "限量建议未引用当前生效的限量")
                    check_refs = refs[1:]
                else:
                    require("quantity_basis" not in data, rid, "多余的限量依据")
                if "prior_checks" in data or check_refs:
                    links = data.get("prior_checks")
                    require(session["strategy"] in WITH_HISTORY and isinstance(links, list)
                            and len(links) == len(incoming) and check_refs
                            and check_refs == list(dict.fromkeys(x for x in links if x is not None)),
                            rid, "重复主张与核查记录未逐项对应")
                    pending = []
                    for claim, ref in zip(incoming, links):
                        if ref is None:
                            pending.append(claim)
                            continue
                        require(ref in resolutions, rid, "重复主张沿用了失效的核查记录")
                        source = index[ref]["data"]
                        require(claim == {k: source[k] for k in ("sku", "metric", "claimed")},
                                rid, "重复主张的商品、指标或数值不一致")
                if "repeat_of" in data:
                    # Rebuild the complete mapping independently, before removing any positions.
                    seen, expected, pending = {}, [], []
                    for pos, claim in enumerate(incoming, 1):
                        if "prior_checks" in data and data["prior_checks"][pos - 1] is not None:
                            continue
                        key = (claim["sku"], claim["metric"], claim["claimed"])
                        if key in seen:
                            expected.append([pos, seen[key]])
                        else:
                            seen[key] = pos
                            pending.append(claim)
                    require(session["strategy"] in WITH_HISTORY and expected and same_value(data["repeat_of"], expected),
                            rid, "同一消息的重复主张位置或内容不符")
                if pending and "planner" in active:
                    invalidated["planner"] = active.pop("planner")
                claims.extend((rid, claim) for claim in pending)
            else:
                raise AuditError(f"{rid}: 未知事件类型")
            require(same_value(version, data["version"]), rid, "事件版本错误")
        elif kind == "invalidation":
            stale = invalidated.pop(data["role"], None)
            require(stale and stale == data["stale_id"] and refs == [event, stale], rid, "失效对象不符")
        elif kind == "checkpoint":
            require(draft is None and not expected_dispatch and data["name"] == "draft_ready"
                    and data["artifact_ids"] == active and set(active) == set(DEPENDENCIES)
                    and set(refs) == set(active.values()),
                    rid, "初稿检查点不符")
            draft = active.copy()
        elif kind == "session":
            require("check_order" not in data or same_value(data["check_order"], 2), rid, "不支持的复核优先级版本")
            require(session is None and not turns and refs == [event] and data["dataset"] == catalog.dataset
                    and type(data["max_turns"]) is int and data["max_turns"] >= 3
                    and data["strategy"] in ("round-robin", "dynamic", *WITH_HISTORY), rid, "数据集或策略不匹配")
            session = data
        elif kind == "constraint":
            field = data["field"]
            require(field in pending_fields, rid, "条件未变更或重复")
            require(same_value(data["value"], getattr(c, field)) and same_value(data["version"], version)
                    and refs == [event], rid, "条件来源错误")
            pending_fields.remove(field)
            fields[field] = rid
        elif kind == "evidence":
            check_evidence(record, catalog)
        elif kind == "dispatch":
            require(session and data["phase"] == ("after_intervention" if draft else "initial"),
                    rid, "调度阶段与初稿检查点不符")
            turns, expected_dispatch = check_dispatch(
                record, session, event, active, claims, turns, expected_dispatch, index[plans[-1]] if plans else None)
        elif kind == "dispatch_result":
            check_dispatch_result(record, index, expected_dispatch)
            dispatch = index[expected_dispatch]
            check_turn(records[dispatch["seq"]:seq-1], session, dispatch,
                       history=records[:dispatch["seq"]] if dispatch["data"]["role"] == "planner" else ())
            expected_dispatch = None
        elif kind == "resolution" and "metric" in data:
            require(expected_dispatch and refs == [data["event"], data["proof"], expected_dispatch]
                    and index[expected_dispatch]["data"]["action"] == "verify"
                    and index[expected_dispatch]["data"]["role"] ==
                    ("pricing" if data["metric"] == "margin" else "inventory"), rid, "主张未经复核调度")
            check_resolution(record, index, catalog, c, fields, claims, resolutions)
        elif kind == "reuse":
            require(not pending_reuse and not expected_dispatch, rid, "重复复用或未完成调度")
            pending_reuse = rid
            check_reuse(record, index, session, catalog, c, fields, event, version, originals, active)
        elif kind == "artifact" and "resolutions" in data["output"]:
            require(expected_dispatch and refs[0] == expected_dispatch
                    and index[expected_dispatch]["data"]["action"] == "verify", rid, "无复核调度")
            require(len(refs) > 1 and all(i in resolutions and index[i]["refs"][-1] == expected_dispatch
                                          for i in refs[1:]) and same_value(data["output"]["resolutions"], [
                dict(index[i]["data"], id=i) for i in refs[1:]
            ]), rid, "复核产物与处置记录不符")
        elif kind == "artifact":
            role = data["role"]
            require(refs and refs[0] == (pending_reuse or expected_dispatch), rid, "产物没有对应调度")
            pending_reuse = None
            if role == "planner":
                require(not claims, rid, "主张未复核即生成方案")
                check_plan(catalog, c, fields, record, index, active, resolutions)
                plans.append(rid)
            else:
                check_rows(catalog, c, fields, role, record, index)
                if index[refs[0]]["kind"] == "dispatch":
                    originals.add(rid)
                else:
                    require(index[refs[0]]["kind"] == "reuse" and index[refs[0]]["data"]["role"] == role,
                            rid, "历史复用来源不明")
            active[role] = rid
        elif kind == "message":
            require(refs and index[refs[0]]["kind"] == "artifact"
                    and data["speaker"] == index[refs[0]]["data"]["role"]
                    and refs[1:] == data["evidence_ids"]
                    and set(refs[1:]) <= set(index[refs[0]]["refs"]), rid, "发言引用与产物不符")
        elif kind == "joint_limits":
            from .stock_alerts import additional_limits, publication
            plan = index[active["planner"]]["data"]["output"] if "planner" in active else {}
            limits = data.get("limits")
            require(finished and seq == len(records) - 1 and records[-1]["kind"] == "final"
                    and plan and refs == [active["planner"]] and set(data) == {"region", "limits"}
                    and data["region"] == c.region and isinstance(limits, dict) and limits,
                    rid, "组合盘点依据不完整")
            stock = {row["sku"]: row for row in plan["candidates"]}
            for sku, item in limits.items():
                require(isinstance(item, dict) and set(item) == {"count", "ref"}
                        and isinstance(item["ref"], str) and item["ref"]
                        and (item["count"] is None or type(item["count"]) is int and item["count"] >= 0),
                        rid, "组合盘点数量或来源错误")
            require(same_value(additional_limits(records, c.region, stock, limits), limits),
                    rid, "组合盘点不能放宽单品库存限制")
            if plan["sku"] in limits:
                count = limits[plan["sku"]]["count"]
                require(count is not None and count >= c.quantity, rid, "组合盘点不足以支持单品发布")
            require(not publication(plan, records[:seq-1], c.region, c.quantity).get("stock_conflict"),
                    rid, "不得覆盖单品库存冲突")
        elif kind == "joint_stock":
            plan = index[active["planner"]]["data"]["output"] if "planner" in active else {}
            count = data.get("count")
            require(finished and seq == len(records) - 1 and records[-1]["kind"] == "final"
                    and plan.get("status") == "ready" and refs == [active["planner"]]
                    and set(data) == {"sku", "region", "count", "ref"}
                    and data["region"] == c.region and data["sku"] == plan["sku"]
                    and isinstance(data["ref"], str) and data["ref"]
                    and (count is None or type(count) is int and 0 <= count < c.quantity),
                    rid, "组合库存与单品方案不符")
        elif kind == "final":
            require(expected_dispatch is None and not pending_reuse, rid, "调度尚未结束")
            final = data
            from .stock_alerts import publication
            plan = publication(index[active["planner"]]["data"]["output"] if "planner" in active else None,
                               records, c.region, c.quantity)
            alerts = (plan or {}).get("stock_conflict", {}).get("reports", [])
            extra = {"unadopted": withheld} if withheld else {}
            require(draft and draft == final["draft_artifact_ids"], rid, "初稿引用错误")
            linked = [records[-2]["id"]] if records[-2]["kind"] == "joint_limits" else []
            require(final["artifact_ids"] == active and final["constraint_version"] == version
                    and set(refs) == {event, *active.values(), *linked, *(n["resolution"] for n in withheld), *(n["event"] for n in alerts)}, rid, "终稿来源错误")
            if "planner" in active:
                expected_reason = plan.get("reason", "constraints_evaluated")
                require(same_value(final, dict(plan, artifact_ids=active, draft_artifact_ids=draft,
                                               constraint_version=version, finish_reason=expected_reason, **extra)),
                        rid, "终稿与策划不符")
            else:
                stopped = dict(status="blocked", sku=None, reason="turn_budget_exhausted", judgments={},
                               artifact_ids=active, draft_artifact_ids=draft, constraint_version=version,
                               finish_reason="turn_budget_exhausted", **extra)
                if claims:
                    stopped["unverified_claims"] = claims_for_review(claims)
                require(turns == session["max_turns"] and same_value(final, stopped),
                        rid, "预算耗尽后终稿含过期内容或未核实主张不符")
    require(session is not None and (final is not None) == finished, "EOF", "缺少会话或终稿状态不符")
    require(draft and not (pending_fields or invalidated or expected_dispatch or pending_reuse or explanation),
            "EOF", "会话记录未写完")
    require("planner" in active or turns == session["max_turns"], "EOF", "策划记录不完整")
    check_lineage(index)
    from .stock_alerts import publication
    return dict(plans=plans, session=session, constraints=asdict(c), artifact_ids=active,
                draft_artifact_ids=draft, active_checks=list(resolutions), pending=claims_for_review(claims),
                output=final if finished else publication(
                    index[active["planner"]]["data"]["output"] if "planner" in active else None,
                    records, c.region, c.quantity))


def main():
    parser = argparse.ArgumentParser(description="复核群聊日志的结构化业务判断")
    parser.add_argument("trace", type=Path)
    args = parser.parse_args()
    try:
        with args.trace.open(encoding="utf-8-sig") as stream:
            plans = audit([json.loads(line, object_pairs_hook=unique_fields) for line in stream])
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError) as exc:
        parser.error(str(exc))
    print(f"结构化判断核验通过，策划产物 {len(plans)} 份：{', '.join(plans)}")


if __name__ == "__main__":
    main()
