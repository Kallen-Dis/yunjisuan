"""Conservative checks for the Chinese claims used by the three agents."""
from decimal import Decimal
import re

from .agents import verification_note
from .stock_alerts import publication


class UnverifiedSummary(ValueError):
    pass


class CitationMismatch(ValueError):
    pass


def fallback_note(summary, call):
    reason = "本回合模型请求或校验失败"
    if call.get("error") == "CitationMismatch":
        reason = "模型引用未覆盖所述结果"
    elif call.get("per_resolution") and call.get("error") == "UnverifiedSummary":
        reason = "模型未按编号准确说明全部核查结果"
    return f"{summary}（{reason}，使用规则说明。）"


# Only fold full-width ASCII and the mathematical minus. NFKC turns
# superscripts such as 2¹ into a different ordinary amount (21).
_WIDTH = {i: i - 0xFEE0 for i in range(0xFF01, 0xFF5F)}
_WIDTH[ord("−")] = ord("-")


def normal_width(text):
    return text.translate(_WIDTH)


def compact(text):
    text = normal_width(text)
    if any(c.isdecimal() and not c.isascii() for c in text):
        return ""
    if re.search(r"\d\s+\d", text):
        return ""
    return re.sub(r"\s+", "", text).strip("。.!")


NUMBER = r"[+-]?\d+(?:\.\d+)?"
STOCK = r"(?:可售(?:库存|量|数量)?|库存)"
PROFIT = r"(?:(?:单件|每件)?利润|每件可赚)"
JOIN = r"(?:、|,|和|及|与)"
# Catalogs use a single letter or a letter followed by five digits.
SKU = r"[A-Z](?:[0-9]{5})?"
ITEMS = rf"{SKU}(?:{JOIN}{SKU})+"


def expand_lists(sentence, stock):
    """Expand a parallel list to individual facts. Keep any following clauses."""
    metric, unit, number = (STOCK, "件", r"\d+") if stock else (PROFIT, "元", NUMBER)
    prefix = rf"(?:商品)?({ITEMS})(?:的)?(?:{metric}分别|分别{metric})(?:为|是|:)?"
    values = rf"((?:{number}{unit}?{JOIN})+{number}{unit})"
    match = re.fullmatch(prefix + values + r"(?:,(.*))?", sentence)
    if not match:
        return None
    skus = re.split(JOIN, match[1])
    amounts = re.split(JOIN, match[2])
    if len(skus) != len(amounts) or len(set(skus)) != len(skus):
        return None
    label = "可售" if stock else "利润"
    facts = [sku + label + value.removesuffix(unit) + unit for sku, value in zip(skus, amounts)]
    suffix = match[3]
    if suffix is not None:
        if not stock and suffix in ("均达标", "均不达标"):
            facts = [fact + "," + suffix[1:] for fact in facts]
        elif not suffix or not re.match(r"(?:商品)?[A-Z]", suffix):
            return None
        else:
            facts.append(suffix)
    return ",".join(facts)


def check_stock(text, output, covered=None):
    area = re.escape(output["region"])
    text = text.removeprefix("库存与履约助手").removeprefix("确认了")
    text = re.sub(rf"^(?:在|区域)?{area}(?:地区)?[,]?", "", text)
    text = re.sub(r"^(?:以下产品的可售数量|的库存情况|可售商品总量|可售物品的数量|库存情况)?(?:为)?[:。]", "", text)
    rows = output["rows"]
    numbered = any(len(k) > 1 for k in rows)
    stock_id = SKU if numbered else r"[A-Z]"
    for sentence in re.split("[;。]", text):
        if "分别" in sentence:
            sentence = expand_lists(sentence, True)
            if sentence is None:
                return False
        for part in re.split("[,、]", sentence):
            # "P00043201件" could be either an ID followed by a quantity
            # or a quantity for P. Require a metric after a numbered ID.
            if numbered and re.fullmatch(r"(?:商品)?[A-Z][0-9]{5,}件", part):
                return False
            part = re.sub(rf"^库存待核实的是({SKU})$", r"\1库存待核实", part)
            match = re.fullmatch(
                rf"(?:商品)?({stock_id})的?(?:(?:库存)?(?:待核实|尚未核实|有待核实|仍待核实|尚待核实)|(?:{STOCK}(?:为|是|:)?)?(\d+)件)", part)
            if not match or match[1] not in rows:
                return False
            count = int(match[2]) if match[2] else None
            if rows[match[1]]["available"] != count:
                return False
            if covered is not None:
                covered.add(match[1])
    return True


def price_verdict(part, row, minimum):
    if part in ("达标", "不达标", "符合要求", "不符合要求"):
        return row["eligible"] == (part in ("达标", "符合要求"))
    match = re.fullmatch(rf"(高于|低于|达到|等于|刚好达到|恰好达到)(?:({NUMBER})元的?)?(?:利润底线|最低单件利润|最低利润要求)", part)
    if not match or (match[2] and Decimal(match[2]) != Decimal(minimum) / 100):
        return False
    delta = row["margin"] - minimum
    return {"高于": delta > 0, "低于": delta < 0, "达到": delta >= 0, "等于": delta == 0,
            "刚好达到": delta == 0, "恰好达到": delta == 0}[match[1]]


def check_prices(text, output, covered=None, *, mentioned=None):
    text = text.removeprefix("优惠券打折后,")
    rows = output["rows"]
    for sentence in re.split("[;。]", text):
        coupon = re.match(rf"^(?:使用|用)({NUMBER})元优惠券后,", sentence)
        if coupon:
            if Decimal(coupon[1]) != Decimal(output["coupon"]) / 100:
                return False
            sentence = sentence[coupon.end():]
        if "分别" in sentence:
            sentence = expand_lists(sentence, False)
            if sentence is None:
                return False
        # A compact price row is unambiguous only with both a yuan amount and verdict.
        sentence = re.sub(rf"^({SKU}):({NUMBER}元,(?:不)?达标)$", r"\1利润\2", sentence)
        last = None
        for part in sentence.split(","):
            match = re.fullmatch(
                rf"(优惠券|券额|最低(?:单件)?利润|利润底线|(?:商品)?({SKU})的?{PROFIT})(?:为|是|:)?({NUMBER})元", part)
            if not match:
                if last is None or not price_verdict(part, rows[last], output["min_margin"]):
                    return False
                if covered is not None:
                    covered.add(last)
                last = None
                continue
            last = None
            if match[2]:
                last = match[2]
                if last not in rows:
                    return False
                if mentioned is not None:
                    mentioned.add(last)
                expected = rows[last]["margin"]
            else:
                expected = output["coupon" if match[1] in ("优惠券", "券额") else "min_margin"]
            if Decimal(match[3]) != Decimal(expected) / 100:
                return False
    return True


def check_plan(text, output, covered=None, *, history=()):
    if output["status"] == "blocked":
        reason = r"(?:没有证据充分且满足全部条件的商品|(?:没有|无)符合条件的商品)"
        stop = r"(?:暂时|暂)?(?:不可|不能|无法|不可以)"
        verdict = rf"(?:活动{stop}发布|{stop}发布活动|活动暂不具备发布条件)"
        return bool(re.fullmatch(rf"(?:当前|目前)?(?:{reason}(?:,(?:因此|所以)?{verdict})?|{verdict})", text))
    # An option label must name the chosen SKU and precede a quantity.
    text = re.sub(rf"^({SKU})选项:(?=(?:活动)?限量)", r"\1,", text)
    # "商品 C 的限量为 87 件，单件利润 18.53 元" can omit the separator.
    # Split only a complete sentence; the checks below still verify every field.
    tight = re.fullmatch(
        rf"((?:选择|选用)?(?:商品)?{SKU})的?"
        rf"((?:活动)?限量(?:为|是|:)?[0-9]+件[,;。](?:单件|每件)利润(?:为|是|:)?{NUMBER}元)",
        text,
    )
    if tight:
        text = tight[1] + "," + tight[2]
    # Parentheses may introduce details, but never discard the text within.
    if "(" in text or ")" in text:
        if not re.fullmatch(r"[^()]+\([^()]+\)[^()]*", text):
            return False
        text = text.replace("(", ",").replace(")", "")
    text = re.sub(rf"^限量(\d+)件的(?:商品)?({SKU})(?:的)?(?=(?:单件|每件)?利润)", r"限量\1件,\2,", text)
    selected = False
    for part in re.split("[,;。]", text):
        if re.fullmatch(rf"(?:本次活动)?(?:建议|推荐)?(?:选择|选用|选)?(?:商品)?{re.escape(output['sku'])}", part):
            if selected:
                return False
            selected = True
            continue
        count = re.fullmatch(r"(?:活动)?限量(?:为|是|:)?(\d+)件", part)
        margin = re.fullmatch(rf"{PROFIT}(?:为|是|:)?({NUMBER})元", part)
        if count and int(count[1]) == output["quantity"]:
            if covered is not None:
                covered.add("限量")
            continue
        if margin and Decimal(margin[1]) == Decimal(output["margin"]) / 100:
            if covered is not None:
                covered.add("单件利润")
            continue
        if not re.fullmatch(r"(?:活动)?可以?发布", part):
            return False
        # A stock alert can suspend release without changing the catalog candidate.
        if history and "constraints" in output:
            c = output["constraints"]
            if publication(output, history, c["region"], c["quantity"]).get("stock_conflict"):
                return False
    return selected


def check_resolution(text, row, *, single=True):
    if text == compact(verification_note(row)) or (single and text == compact(verification_note(row, detailed=False))):
        return True
    if row["verified"] is None:
        return False
    metric = row["metric"]
    sku = re.escape(row["sku"])
    claim = {"stock": "(?:声称可售|主张可售量)", "quantity": "建议限量", "margin": "(?:声称利润|主张利润)"}[metric]
    actual = "(?:实际利润|核实利润)" if metric == "margin" else "(?:实际可售|核实可售量)"
    scale, unit = (100, "元") if metric == "margin" else (1, "件")
    verdict = "主张不成立|拒绝该主张" if row["status"] == "rejected" else (
        "库存足够" if metric == "quantity" else "主张成立|通过数据核实")
    pattern = rf"{sku}{claim}为?({NUMBER}){unit},{actual}为?({NUMBER}){unit},(?:{verdict})(?:\({re.escape(row['proof'])}\))?"
    match = re.fullmatch(pattern, text)
    return bool(match and Decimal(match[1]) == Decimal(row["claimed"]) / scale
                and Decimal(match[2]) == Decimal(row["verified"]) / scale)


def matches_stock_rows(parts, output):
    """Bind each inventory statement to one ordered row, including absent stock."""
    rows = output["rows"]
    if len(parts) != len(rows):
        return False
    for i, (part, (sku, row)) in enumerate(zip(parts, rows.items())):
        if not isinstance(part, str):
            return False
        text = compact(part)
        if not text or (i == 0 and output["region"] not in text):
            return False
        covered = set()
        if ";" in text or "。" in text or not check_stock(text, {**output, "rows": {sku: row}}, covered):
            return False
        if covered != {sku}:
            return False
    return True


def matches_price_rows(parts, output):
    """Each evidence ID must describe its own SKU, amount and verdict."""
    rows = output["rows"]
    if len(parts) != len(rows):
        return False
    for part, (sku, row) in zip(parts, rows.items()):
        if not isinstance(part, str):
            return False
        text = compact(part)
        covered = set()
        if (not text or ";" in text or "。" in text
                or not check_prices(text, {**output, "rows": {sku: row}}, covered) or covered != {sku}):
            return False
    return True


def matches_resolutions(parts, rows):
    """Check each explanation against its own resolution, including conflicting amounts."""
    return bool(rows) and len(parts) == len(rows) and all(
        isinstance(text, str) and check_resolution(compact(text), row, single=False)
        for text, row in zip(parts, rows)
    )


def check_summary(summary, output, *, history=()):
    """Only accept supported phrasing. Unknown claims get the verified explanation."""
    text = compact(summary)
    if not text:
        return False
    if re.fullmatch(r"已(?:检查|核对)(?:当前|本轮)产物", text):
        return True  # Neutral acknowledgement with no business claim.
    if "resolutions" in output:
        if not output["resolutions"]:
            return False
        # A claimed quantity is not necessarily a verified quantity.
        role = "定价与利润" if output["resolutions"][0]["metric"] == "margin" else "库存与履约"
        text = text.removeprefix(role + "助手:")
        return all(any(check_resolution(part, row, single=len(output["resolutions"]) == 1)
                       for row in output["resolutions"])
                   for part in re.split("[;。]", text))
    if "status" in output:
        return check_plan(text, output, history=history)
    if "region" in output:
        return check_stock(text, output)
    return check_prices(text, output)


def uncited_results(summary, output, citations):
    """A valid reference to another item cannot support a reported result."""
    cited = set(citations)
    if "rows" in output:
        mentioned = set()
        if "region" in output:
            check_stock(compact(summary), output, mentioned)
        else:
            # A profit figure needs support even without an eligibility verdict.
            check_prices(compact(summary), output, mentioned=mentioned)
        return [row["fact_id"] for sku, row in output["rows"].items()
                if sku in mentioned and row["fact_id"] not in cited]
    if "resolutions" in output:
        skipped = set(missing_results(summary, output))
        return [row["id"] for row in output["resolutions"]
                if row["id"] not in skipped and row["id"] not in cited]
    return []  # Planner citations are restricted to the selection judgment.


def missing_results(summary, output):
    """Measure completeness separately, after check_summary has validated the claims."""
    text, covered = compact(summary), set()
    if "rows" in output:
        check = check_stock if "region" in output else check_prices
        check(text, output, covered)
        return [sku for sku in output["rows"] if sku not in covered]
    if "resolutions" in output:
        parts = re.split("[;。]", text.removeprefix("库存与履约助手:").removeprefix("定价与利润助手:"))
        return [row["id"] for row in output["resolutions"]
                if not any(check_resolution(part, row, single=len(output["resolutions"]) == 1) for part in parts)]
    if not check_plan(text, output, covered):
        return ["选品结论"]
    if output["status"] == "blocked":
        return []
    return [label for label in ("限量", "单件利润") if label not in covered]


def matches_evidence_order(call, output, ids, text):
    """Recheck row-to-citation bindings when reopening a saved explanation."""
    if call.get("summary_ref"):
        return ids == [call["summary_ref"]] and output.get("judgments", {}).get("selection") == ids[0]
    if call.get("per_resolution"):
        rows = output.get("resolutions", [])
        return ids == [r["id"] for r in rows] and matches_resolutions(text.split("；"), rows)
    if call.get("per_price") or call.get("numbered_stock") or call.get("per_stock"):
        rows = output.get("rows", {})
        if ids != [r["fact_id"] for r in rows.values()]:
            return False
        if call.get("per_price"):
            return "coupon" in output and matches_price_rows(text.split("；"), output)
        if call.get("per_stock"):
            return len(rows) == 1 and "region" in output and output["region"] in text
        return "region" in output and matches_stock_rows(text.split("；"), output)
    return True


def assess_explanations(records, mode):
    """Grade actual messages, independently of older success flags and cached gap lists."""
    if mode == "offline":
        return dict(complete_model_calls=None, incomplete_model_calls=None, model_verified=None)
    index = {r["id"]: r for r in records}
    calls = [r for r in records if r["kind"] == "model_call"]
    actions = [r for r in records if r["kind"] == "dispatch" and r["data"]["action"] != "no_work"]
    complete = incomplete = 0
    usage = True
    for record in calls:
        call = record["data"]
        if call["status"] != "ok":
            continue
        usage &= all(type(call.get(k)) is int and call[k] > 0 for k in ("input_tokens", "output_tokens"))
        # Model calls are followed by the actual product and its attributed message.
        pair = records[record["seq"]:record["seq"] + 2]
        if [r["kind"] for r in pair] != ["artifact", "message"]:
            incomplete += 1
            continue
        product, message = pair
        note = message["data"]
        out = product["data"]["output"]
        text, ids = note.get("text"), note.get("evidence_ids")
        selection = out.get("judgments", {}).get("selection")
        if (note["origin"] == "llm" and note["speaker"] == product["data"]["role"]
                and isinstance(text, str) and isinstance(ids, list) and all(isinstance(i, str) for i in ids)
                and len(ids) == len(set(ids))
                and message["refs"] == [product["id"], *ids] and ids
                and all(i in index and i in product["refs"] and i in record["refs"] for i in ids)
                and (not selection or selection in ids)
                and matches_evidence_order(call, out, ids, text)
                and check_summary(text, out, history=records[:record["seq"]] if selection else ())
                and not missing_results(text, out)
                and not uncited_results(text, out, ids)):
            complete += 1
        else:
            incomplete += 1
    return dict(complete_model_calls=complete, incomplete_model_calls=incomplete,
                model_verified=bool(calls) and complete == len(calls) == len(actions) and usage)
