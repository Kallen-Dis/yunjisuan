"""Keep current stock warnings separate from the immutable inventory snapshot."""
import re


# Only complete, affirmative observations qualify. Numbers in ranges,
# forecasts, questions or sales proposals are not stock observations.
_COUNT = r"\d{1,12}"
_MOVE = re.compile(
    rf"(?:可售库存|库存|可售量|可售|余量)(?:(?:从|由)({_COUNT})件)?"
    rf"(?:已|刚刚|刚|现在|目前)?(下降到|降到|降至|减至|减少到|跌至|下调至|升至|升到|增至|增加到|改成|改为|更新为|调整为|变成|变为)"
    rf"({_COUNT})件(?:了)?"
)
_REMAIN = re.compile(
    rf"(?:最新|当前|现在|目前|实际|刚刚|刚)?(?:可售库存|库存|可售量|可售|现货)?"
    rf"(?:目前|当前|现在|实际|已经|已)?(?:只剩下|仅剩下|只剩|仅剩|只有|仅有|只余|仅余|只可售|只够卖|只剩下可售|只剩可售|还剩下|剩下|还剩|剩余|剩)"
    rf"({_COUNT})件(?:了|可售)?"
)
_CHECKED = re.compile(
    rf"(?:经|刚刚|刚|重新|再次|最新)?(?:盘点|盘库|清点|复点|复核)(?:完|后|结果|确认|更正)?"
    rf"(?:可售库存|库存|可售量|现货|可售)?(?:已|现)?(?:更正为|只有|只剩|仅剩|还剩|为|是|剩余|有|[:：])?({_COUNT})件(?:了)?"
)
_LABEL = re.compile(
    r"(^|[。；;！!\n])([ \t]*)(华东|华南)(?:仓库|仓)?(?:刚刚|刚|已|重新|再次|最新)?"
    r"(?:完成盘点|盘点完毕|盘点完成|盘点完|盘点后|盘点结果|盘点|清点完|盘库完|复点后)"
    r"[，,：:]\s*(?=(?:商品\s*)?[a-zA-ZＡ-Ｚａ-ｚ])"
)


def count_headers(text):
    # A report intro belongs to its sentence, not to the next warehouse.
    text = _LABEL.sub(r"\1\2\3仓：盘点后 ", text)
    item = r"((?:商品[ \t]*)?[A-Za-zＡ-Ｚａ-ｚ](?:[0-9０-９]{5})?)"
    intro = r"(?:刚刚|刚|已|重新|再次|最新)?(?:盘点完|盘点后|盘点结果|清点完|复点后)"
    text = re.sub(r"(^|[。；;：\n])\s*" + intro + r"[，,：: \t]*" + item +
                  r"\s*(?:的)?\s*(?=(?:可售库存|可售量|可售|库存|现货|只有|只剩|仅剩|还剩|有))", r"\1\2盘点", text)
    text = text.replace("仓：盘点后 ", "仓：")
    return re.sub(item + r"[ \t]*" + intro + r"[，,：:]", r"\1盘点", text)


def observation(clause):
    if re.search(r"(?<=\d)\s+(?=\d)", clause):
        return "件数中的数字被空格隔开，请核对后再发送"
    raw = re.sub(r"\s+", "", clause)
    if raw.startswith("盘点") and re.search(r"从|由", raw):
        raw = raw[2:]
    raw = re.sub(r"^(可售库存|库存|可售量|可售|余量)(?:已|已经)(?=从|由)", r"\1", raw)
    raw = raw.replace("降到了", "降到").replace("减少到了", "减少到")
    m = _MOVE.fullmatch(raw.removeprefix("盘点"))
    if m:
        start, direction, end = m.groups()
        if start:
            change = int(end) - int(start)
            if ((direction.startswith(("降", "下", "减", "跌")) and change >= 0)
                    or (direction.startswith(("升", "增")) and change <= 0)):
                return "库存变化方向和两次数量不一致，请核对盘点结果"
        return int(end)
    m = _REMAIN.fullmatch(raw) or _CHECKED.fullmatch(raw)
    return int(m[1]) if m else None


def publication(plan, records, region, quantity):
    """Check the candidate without replacing, editing or inflating recorded stock."""
    if not plan or plan.get("status") != "ready":
        return plan
    sku = plan["sku"]
    open_reports = []
    for row in records:
        if row["kind"] != "event":
            continue
        data = row["data"]
        for report in data.get("stock_reports", []):
            if (report["region"], report["sku"]) != (region, sku):
                continue
            count = report["count"]
            if (count == plan["available"] and report["recount"]
                    and all(x["claimed"] == count for x in data["claims"]
                            if x["metric"] == "stock" and x["sku"] == sku)):
                open_reports.clear()
            elif count < plan["available"]:
                open_reports.append(dict(event=row["id"], count=count))
    if not open_reports or min(r["count"] for r in open_reports) >= quantity:
        return plan
    return dict(status="blocked", sku=None, reason="stock_conflict",
                judgments=plan["judgments"], pending_skus=plan.get("pending_skus", []),
                stock_conflict=dict(sku=sku, region=region, requested=quantity,
                                    snapshot=plan["available"], reports=open_reports))


def held_candidates(records):
    """Evaluate each draft only against reports already present at that turn."""
    alerts = []
    held = {}
    for row in records:
        data = row["data"]
        if row["kind"] == "event" and data.get("stock_reports"):
            alerts.append(row)
        if alerts and row["kind"] == "artifact" and data.get("role") == "planner":
            plan = data["output"]
            c = plan["constraints"]
            candidate = publication(plan, alerts, c["region"], c["quantity"])
            if candidate.get("stock_conflict"):
                held[row["id"]] = candidate["stock_conflict"]
    return held
