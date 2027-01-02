"""Current stock observations, without changing the earlier replay grammars."""
import re

_SKU = r"(?:商品[ \t]*)?[A-Za-zＡ-Ｚａ-ｚ](?:[0-9０-９]{5})?(?![A-Za-z0-9_])"
_COUNT = r"(?:今天|今日)?(?:刚刚|刚|已|重新|再次|最新)?(?:盘点|清点|盘库|复点)(?:结果显示|后发现|发现|显示|完成|完毕|完|后|结果|确认)?"
_AREA = r"(?:华东|华南)(?:仓库|仓)?"
_ITEM = re.compile(
    rf"(^|[。；;！!\n，,：:])([ \t]*(?:{_AREA}[ \t]*)?{_SKU}[ \t]*(?:的[ \t]*)?)"
    rf"{_COUNT}[ \t]*[，,：:][ \t]*(?=(?:可售|仅剩|只剩|剩|还剩|只有|库存|现货|有|仅有))")
_HEADER = re.compile(
    rf"(^|[。；;！!\n])([ \t]*(?:{_AREA}|仓库)?)[ \t]*{_COUNT}[ \t]*[，,：:]?[ \t]*"
    rf"(?={_SKU}[ \t]*(?:的[ \t]*)?(?:可售|仅剩|只剩|剩|还剩|只有|库存|现货|有|仅有))")
_CANCEL = re.compile(
    r"(?:请)?(?:(?:先)?(?:别|不要|暂不|不再)(?:使用|采用|采信|用|采纳|按)"
    r"(?:上面|上述|这个|这条|该|刚才的|前面这条|这一)(?:数字|数据|数|消息|信息|说法|记录)(?:了|计算)?"
    r"|(?:请)?(?:先)?(?:别|不要|暂不)(?:使用|采用|采信|采纳)"
    r"|(?:请)?(?:先)?(?:忽略|取消|作废)(?:刚才的|这条|这个|上述|该|这次)(?:数字|数据|数|消息|信息|说法|记录|盘点结果)"
    r"|(?:撤回|作废|收回)(?:刚才的|这条|上条|上一条|这次)(?:消息|信息|说法|数据|盘点结果|数字)"
    r"|(?:这个|该|这条)(?:数字|数|数据|消息|信息)(?:有误|不对|错了|不准确|不可靠|作废|是误报|不算))")
_CURRENT = re.compile(
    r"(?:(?:最新|当前|现在|目前|实际)(?:的)?(?:可售库存|可售量|可售|库存|现货|余量)"
    r"|(?:可售库存|可售量|可售|库存|现货|余量)(?:最新|当前|现在|目前|实际|现(?=为|有)))"
    r"(?:为|是|有|仅有|只有|[:：])?(\d{1,12})件(?:了)?")


def prepare(text):
    # Only retract the immediately preceding numeric statement, never a different SKU.
    parts = re.split(r"([，,；;。！？!?\n])", text)
    for i in range(2, len(parts), 2):
        if not withdrawn(parts[i].strip()) or parts[i-1] in "?!？！":
            continue
        if i+1 < len(parts) and parts[i+1] in "?？":
            continue
        if not re.search(r"(?:件|元)(?:了)?\s*$", parts[i-2]):
            continue
        parts[i-1] = "，"
        if (i+2 < len(parts) and parts[i+1] in "，," and
                re.match(r"\s*(?:实际(?:是|为)|改为|正确(?:是|为)|应为|更正为)", parts[i+2])):
            parts[i] = "刚才说错了"
    text = "".join(parts)
    def header(m):
        area = m[2].strip().removesuffix("仓库")
        return m[1] + (area + "：" if area else "") + "盘点后 "
    # A list under one explicit count heading can include more than one SKU.
    # Carry it only over immediately adjacent inventory rows of the same sentence.
    rows = re.split(r"([，,])", text)
    active = False
    for j in range(0, len(rows), 2):
        row = rows[j].strip()
        if re.fullmatch(rf"(?:{_AREA}|仓库)?[ \t]*{_COUNT}", row):
            active = True
        elif active and re.fullmatch(
                rf"{_SKU}\s*(?:的\s*)?(?:可售库存|库存|现货|可售量|可售|只有|只剩|还剩|仅剩)"
                r"\s*(?:是|为|有)?\s*\d{1,12}\s*件[。！!]?", row):
            if j >= 2 and not re.fullmatch(rf"(?:{_AREA}|仓库)?[ \t]*{_COUNT}", rows[j-2].strip()):
                rows[j] = re.sub(rf"^(\s*{_SKU})\s*(?:的\s*)?", r"\1盘点", rows[j])
        else:
            active = False
    text = _HEADER.sub(header, "".join(rows))
    return _ITEM.sub(r"\1\2盘点", text)


def withdrawn(clause):
    return bool(_CANCEL.fullmatch(clause))


def observation(clause, original):
    if re.search(r"(?<=\d)\s+(?=\d)", clause):
        return original(clause)
    raw = re.sub(r"\s+", "", clause)
    raw = re.sub(r"件(?:库存|现货)$", "件", raw)
    raw = re.sub(r"^(?:今天|今日)?(?:刚刚|刚|已|重新|再次)?(?:盘点|清点|盘库)(?:后发现|发现|完|后|结果显示)", "盘点", raw)
    match = _CURRENT.fullmatch(raw.removeprefix("盘点"))
    if match:
        return int(match[1])
    raw = raw.replace("降为", "降至").replace("下降至", "降至").replace("下降为","降至")
    raw = re.sub(r"^(可售库存|可售量|库存|可售|余量)已经", r"\1已", raw)
    if raw.startswith("盘点"):
        sub = raw.removeprefix("盘点")
        ans = original(sub)
        if ans is not None:
            return ans
    return original(raw)


# Only explicit warehouse updates at a clause boundary introduce an observation.
_FEEDBACK = re.compile(
    rf"(^|[。；;！!\n])[ \t]*(华东|华南)(?:仓库|仓)[ \t]*"
    rf"(?:刚刚核过|刚核过|核对后发现|盘点后反馈|最新反馈|反馈|发来消息|库存更新|更新库存|刚刚确认)"
    rf"[ \t]*[，,：:][ \t]*({_SKU}[ \t]*(?:的[ \t]*)?)"
    rf"(?=现在|目前|当前|实际|可售|仅剩|只剩|剩|还剩|只有|库存|现货|有|仅有)")


def normalize_feedback(text):
    def header(m):
        # A dated or hypothetical statement is never made current by this rule.
        prefix = f"{m[1]}{m[2]}仓：{m[3]}"
        if re.match(r"有[ \t]*\d{1,12}[ \t]*件", m.string[m.end():]):
            return prefix+"现在库存"
        if re.match(r"(?:库存|可售库存|现货|可售量|可售)[ \t]*(?:为|是|有)?[ \t]*\d{1,12}[ \t]*件",
                    m.string[m.end():]):
            return prefix+"现在"
        return prefix
    return _FEEDBACK.sub(header, text)

# Version 17 keeps the original utterance in the input record. Only explicit
# warehouse reports and a qualifier on the immediately preceding amount change.
_SPOKEN_HEADER = re.compile(
    rf"(^|[。；;！!\n])[ \t]*(?:刚刚?问了[ \t]*(华东|华南)仓(?:库)?|"
    rf"(华东|华南)仓(?:库)?[ \t]*(?:刚刚?|已经|已)?(?:查了一下|查过|确认|回复|说|核实过|核对过|盘过))"
    rf"[ \t]*[，,：:][ \t]*(?={_SKU})")
_RETRACT = re.compile(
    r"(?:(?:请)?(?:先|暂时)?(?:别|不要|不用|暂不)(?:再)?(?:按|用)(?:这个|那个|这条|刚才的|上面这条)"
    r"(?:数值|数字|数据|数|结果|库存)(?:来)?(?:计算|算了?|分配|安排)?)")
_TENTATIVE = re.compile(
    r"(?:(?:具体|实际|准确|这个)?(?:数量|库存|件数|数字|数据|数值|消息|数)?"
    r"(?:还|仍|尚)?(?:待|有待|需要|需|没|没有|未|未经)(?:再|进一步)?(?:确认|核实|核对|查证)|"
    r"是不是|对吗|应该(?:是)?吧|我(?:也)?不(?:太|敢)?确定|可能记错了|我还得再查一下|只是估计|只是预估)")
_CORRECT = re.compile(r"(?:我|刚才|我刚才)?(?:说|报|记|写|打)错了")
_REPLACE = re.compile(r"(?:实际(?:为|是)|应为|应该是|正确(?:的)?(?:为|是)|是|改为|更正为)[ \t]*(\d{1,12})[ \t]*件")


_RECHECK = r"(?:重新盘点|再次盘点|盘点|清点|盘库|复点|复核)"
_QUANTITY = r"(?:[0-9０-９]{1,12}|[零一二三四五六七八九十百千万两]{1,12})"
_CANCEL_COUNT = re.compile(
    r"(?:请)?(?:先|暂时)?(?:别用|不要用|不用|不采用|不采信|不采纳|作废|撤回|忽略|"
    r"(?:库存|数量|件数|数字|库存数字|复点结果)(?:有误|不对|不准|有疑问))")


# An explicit saleable balance qualifies a physical count. Keep both values
# for the audit and do not reinterpret a proposed sale limit as inventory.
_BALANCE = re.compile(
    rf"(?:(?:实际|目前|当前|现在|现有|目前实际|现在实际)\s*)?"
    rf"(?:(?:可售库存|可售数量|可售量|可售|能卖的|可卖的)(?:为|是|有|只有|只剩下?|仅有|仅剩)?"
    rf"|(?:库存|现货)?(?:只剩下?|仅剩|只有|仅有|还剩下?)|(?:只能卖|只能出售|只可售))"
    rf"\s*({_QUANTITY})\s*件(?:能卖|可以卖|可卖|可售|了)?")
_DOUBT = re.compile(
    rf"(?:不过|但是|但|可是)?(?P<item>{_SKU})?(?:的)?"
    r"(?:这个|该|这次|本次)?(?:盘点结果|复点结果|结果|数据|库存|可售量|数量|数字|件数|数值)?"
    r"(?:还|仍|尚|暂时|目前)?(?:好像|可能|似乎|也许)?"
    r"(?:不太(?:确定|准(?:确)?|可靠|对)|不(?:准确|对|属实|可靠)|有(?:误|问题|偏差|疑问)|"
    r"(?:没(?:有)?|未)(?:确认|核实|核对|复核|复点)(?:过|是否(?:准确|正确|属实))?|"
    r"没(?:有)?把握|不确定|说不准|不一定(?:准(?:确)?|对)|待确认|需要再确认)")


_FOLLOWUP = re.compile(
    rf"^(?:不过|但是|但|可是)?\s*(?:其中)?\s*(?:(?P<area>{_AREA})\s*)?(?:(?P<item>{_SKU})\s*(?:的)?\s*)?(?:其中)?\s*")


# A warehouse can report a physical total and its saleable subset in one
# sentence. Only the subset is a claim about saleable inventory. The raw
# message (including the physical total) remains in the event for replay.
_PHYSICAL = re.compile(
    rf"(?P<area>{_AREA})?\s*(?P<item>{_SKU})\s*(?:的)?\s*"
    rf"(?P<counted>(?:库存)?(?:已|刚刚?)?{_RECHECK}(?:后|确认|完|结果)?)?\s*"
    rf"(?P<label>实际库存|总库存|库存总数|库存|实有|现货|总计|一共|共计|共|共有|只剩下?|仅剩|只有|还剩)?"
    rf"\s*(?:为|有|是|到|达)?\s*(?P<total>{_QUANTITY})\s*件(?:了)?")
_SALE = r"(?:可售|可卖|能卖|可以卖|可销售|能销售|可以销售|可出售|可以出售|可供销售|可用|能用于活动|可用于活动)"
_SALEABLE_END = re.compile(
    rf"(?:实际|其中)?(?:还)?(?:只|仅)?(?:有)?\s*({_QUANTITY})\s*件\s*(?:是)?{_SALE}(?:的)?")
_SALEABLE_START = re.compile(
    rf"(?:扣除预留后|扣掉预留后)?(?:实际|目前|当前|现在)?(?:只|仅)?{_SALE}(?:量|件数|数量|库存|的)?\s*"
    rf"(?:为|是|只有|仅有|仅|有|只剩|仅剩)?\s*({_QUANTITY})\s*件")
_COUNT_INTRO = re.compile(rf"(?:{_AREA}|仓库)?\s*{_COUNT}")


_RESERVE = re.compile(
    rf"(?:其中|另外|另有|另)?(?:已|已经)?(?:预留|锁定|占用)\s*({_QUANTITY})\s*件")
_RESERVE_END = re.compile(
    rf"(?:其中|另有|另)?\s*({_QUANTITY})\s*件(?:已|已经)?(?:预留|锁定|占用|不可售)")


def subset_clauses(text):
    # Only "其中" binds a subset across a sentence boundary. An independent
    # report from another warehouse must retain its original scope.
    text = re.sub(r"(?<=件)[（(]\s*(其中[^()（）！？?!\n]+)[）)]", r"，\1", text)
    text = re.sub(r"(?<=件)(?:\s*[。；;]\s*|\s*)(?=其中)", "，", text)
    text = re.sub(r"(?<=件)、(?=(?:预留|已预留|可售|实际可售))", "，", text)
    return re.split(r"([，,。；;！？!?\n])", text)


def saleable_subset(fields):
    from .speech import cn

    def number(word):
        return cn(word.translate(str.maketrans("０１２３４５６７８９", "0123456789")))

    for i in range(2, len(fields), 2):
        if fields[i-1] not in "，," or (i+1 < len(fields) and fields[i+1] in "?!？！"):
            continue
        total = _PHYSICAL.fullmatch(fields[i-2].strip())
        if not total:
            continue
        intro = i >= 4 and fields[i-3] in "，," and _COUNT_INTRO.fullmatch(fields[i-4].strip())
        if not (total["counted"] or total["label"] or intro):
            continue
        suffix = fields[i].strip()
        reserve = _RESERVE.fullmatch(suffix) or _RESERVE_END.fullmatch(suffix)
        if reserve:
            if (i+2 >= len(fields) or fields[i+1] not in "，," or
                    (i+3 < len(fields) and fields[i+3] in "?!？！")):
                fields[i] = "库存待确认"
                continue
            suffix = fields[i+2].strip()
        head = _FOLLOWUP.match(suffix)
        if reserve and (head["area"] or head["item"]):
            fields[i] = "库存待确认"
            continue
        if head["area"] and head["area"] != total["area"]:
            continue
        if head["item"]:
            def sku(label):
                return label.removeprefix("商品").strip().upper()
            if sku(head["item"]) != sku(total["item"]):
                continue
        tail = suffix[head.end():]
        if re.search(_RECHECK, tail):
            continue
        sale = _SALEABLE_END.fullmatch(tail) or _SALEABLE_START.fullmatch(tail)
        amount = sale or _BALANCE.fullmatch(tail)
        if not amount:
            # An unresolved saleable subset cannot confirm the physical total.
            if reserve or ("件" in tail and (re.search(_SALE, tail) or suffix.startswith("其中"))
                           and not re.search(r"限量|建议|计划", tail)):
                fields[i] = "库存待确认"
            continue
        # A second independent inventory report remains a dispute. Do not
        # turn an unrelated proposed quantity into a new count.
        if not sale and not re.search(r"其中|可售|能卖|可以卖|可卖|只能卖|出售|可供销售|只剩|仅剩|只有|仅有", suffix):
            continue
        if (not reserve and i+2 < len(fields) and fields[i+1] in "，," and
                not (i+3 < len(fields) and fields[i+3] in "?!？！")):
            next_part = fields[i+2].strip()
            reserve = _RESERVE.fullmatch(next_part) or _RESERVE_END.fullmatch(next_part)
        physical, free = number(total["total"]), number(amount[1])
        held = number(reserve[1]) if reserve else 0
        if free is None or physical is None or held is None or free + held > physical:
            fields[i] = "库存待确认"
            continue
        lead = (total["area"] or "") + total["item"]
        if total["counted"]:
            fields[i-2] = f"{lead}复点可售{free}件"
        else:
            fields[i-2] = f"{lead}只剩{free}件"
        fields[i-1] = fields[i] = ""
        if reserve:
            fields[i+1] = fields[i+2] = ""


# A count heading can govern several rows. Expand only a contiguous list of
# explicit SKU quantities. Stop at a different warehouse, a new sentence,
# an unrecognised clause, or a blank line.
_COUNT_TITLE = re.compile(
    rf"(^|[。；;！!\n])([ \t]*)({_AREA})?[ \t]*{_COUNT}(?:如下)?[ \t]*"
    r"(?:[，,：:][ \t]*(?:\r?\n[ \t]*)?|\r?\n[ \t]*)")
_COUNT_ROW = re.compile(
    rf"({_SKU})[ \t]*(?:的[ \t]*)?"
    rf"(?:库存|可售量|可售库存|可售|现货|只剩下?|还剩下?|仅剩|只有|有)"
    rf"[ \t]*(?:为|是|有)?[ \t]*({_QUANTITY})[ \t]*件[ \t]*"
    r"(?=[，,、。！!；;？?\r\n和及]|(?:吗|么|吧)[？?。！!]?|$)")
_ROW_BREAK = re.compile(r"(?:[，,、；;和及][ \t]*(?:\r?\n)?|\r?\n)[ \t]*")


_ROW_DETAIL = re.compile(r"[,，、][ \t]*([^，,、。；;！!？?\r\n]+)")
_NAMED_LIMIT = re.compile(
    rf"(^|[，,；;。\n])[ \t]*({_SKU})[ \t]*(?:的)?(?:库存|数量|可售量)?[ \t]*"
    rf"以[ \t]*{_QUANTITY}[ \t]*件为准(?=[，,；;。！!\n]|$)")
_CONTRAST = re.compile(
    rf"(^|[，,；;。\n：:])([ \t]*(?:{_AREA})?[ \t]*{_SKU}[ \t]*(?:的)?"
    rf"(?:重新|再次|已|刚)?{_RECHECK}(?:后|完|确认)?(?:库存|可售量|可售)?"
    rf"[ \t]*(?:为|是|有|到)?[ \t]*)({_QUANTITY})[ \t]*件[，,][ \t]*"
    rf"不是[ \t]*({_QUANTITY})[ \t]*件[ \t]*[，,]?[ \t]*(?:而是|是|实际是|应该是)"
    rf"[ \t]*({_QUANTITY})[ \t]*件(?=[，,；;。！!？?\n吗么吧]|$)")


def list_details(text, pos):
    """Keep a row's saleable figure and reserve with that row for validation."""
    parts = []
    for _ in range(2):
        detail = _ROW_DETAIL.match(text, pos)
        if not detail:
            break
        clause = detail[1].strip()
        particle = clause.endswith(("吗", "么", "吧"))
        if particle:
            clause = clause[:-1].rstrip()
        tail = clause.removeprefix("其中").strip()
        if not any(rx.fullmatch(tail) for rx in
                   (_BALANCE, _SALEABLE_START, _SALEABLE_END, _RESERVE, _RESERVE_END)):
            break
        parts.append("，" + clause)
        pos = detail.end() - int(particle)
    return "".join(parts), pos


_PENDING = re.compile(
    rf"(?P<sku>{_SKU})(?:的)?(?:可售库存|库存(?:数量|件数)?|可售量|可售数量|余量)"
    r"(?:还|尚|仍|仍然|暂时|目前)?(?:未|没有|没|未经|待|有待|无法|不能|未能|需要|需)"
    r"(?:再|重新|进一步)?(?:核实|确认|核对|复核|复点|查清)(?:过)?"
    r"|(?P<uncertain>" + _SKU + r")(?:的)?(?:库存|可售量|可售数量)(?:仍|还|暂时)?(?:不确定|有疑问|不明确)")


_STOCK_HEAD = re.compile(
    rf"({_SKU})(?:的)?(?:重新)?(?:复点|盘点|清点|库存|可售库存|只剩|还剩|可售量|可售|现货)"
    r"(?:后)?(?:库存|可售数量|可售|数量)?(?:有|为|是|剩)?[0-9零一二三四五六七八九十百千万两]{1,12}件(?:了)?")
_UNSAFE_TAIL = re.compile(
    r"(?:先别用|别用|不要用|暂时不用|先不用|作废|撤回|"
    r"其中[0-9]+件(?:已|被|已被)?(?:锁定|预留|占用|冻结)|"
    r"实际上可售(?:只有|仅有|为)?[0-9]+件)")


_DETAIL_HEAD = re.compile(
    rf"({_SKU})(?:的)?(?:{_COUNT})?(?:经核实|确认|核实后|经确认|实际|目前|当前|现有)?"
    r"(?:可售库存|可售数量|可售量|可售|库存数量|库存|现货|只剩|还剩|剩余|仅剩|余量|有)?"
    r"(?:只有|仅有|为|是|有|[:：])?[0-9零一二三四五六七八九十百千万两]{1,12}件(?:了)?")
_HELD = re.compile(
    r"(?:有)?(?:已经|已被|被|已)?(?:锁定|预留|占用|冻结)(?:了)?[0-9]+件"
    r"|(?:有)?[0-9]+件(?:已经|已被|被|已)?(?:锁定|预留|占用|冻结)(?:了)?")
_METRIC = re.compile(
    rf"^({_SKU})(?:的)?(?:实际|当前|目前|最终)?"
    r"(?:可售库存|可售件数|可售数量|可售量|可售|库存数量|库存件数|库存|现货|余量|数量|件数)")


def _pending_detail(part):
    # Normalize the metric only, leaving the uncertainty and question intact.
    return _PENDING.fullmatch(_METRIC.sub(r"\1库存", part))


# Normalize only a named, completed recount with an explicit stock metric.
# Keep the quantity intact for the normal number, scope and qualifier checks.
_RESULT = re.compile(
    rf"(^|[，,。；;！!\n、])([ \t]*(?:{_AREA}[ \t]*[：:]?[ \t]*)?)"
    rf"(?:({_SKU})[ \t]*(?:的)?(?:库存)?[ \t]*{_COUNT}|{_COUNT}[ \t]*[，,：:]?[ \t]*({_SKU})(?:的)?)"
    rf"[ \t]*[，,：:]?[ \t]*(?:确认|核实)?(?:实际|目前|当前|现在)?"
    rf"(?:可售数量|可售件数|可售库存|可售量|可售|可卖|可销售|能卖|库存|现货)"
    rf"[ \t]*(?:已)?(?:恢复至|恢复到|恢复为|为|是|有|[:：])?[ \t]*({_QUANTITY})[ \t]*件(?:了)?"
    r"(?=[ \t]*(?:$|[，,。；;！!\n、]))")


# Only normalize an explicit, adjacent unavailable subtotal. Keep the raw
# message for audit. The normal subset checks still require an explicit
# saleable figure and validate it against the physical count.
_RESTRICTED = r"(?:不能卖|不能售卖|不能出售|卖不了|不能用|不可用|无法使用|不能用于活动|不能参加活动|不能销售|无法销售|不可出售|不可销售|无法售卖|待发货|待发出|下单|残次品|次品|不合格品)"
_UNAVAILABLE = (
    rf"(?:{_RESTRICTED}|"
    r"(?:预留|锁定|占用|冻结|损坏|破损|报损|坏了|售出|卖出|卖掉|出库|不可售|无法出售|"
    r"在途|待质检|待检|未到货|没到货|未入库|安全库存|不合格))"
)
_SUBTOTAL = re.compile(
    rf"(?:其中|其余|另外|另)?(?:包含|包括|含有|含|现有|已有|有)?"
    rf"(?:(?:刚刚|刚才|刚|已经|已|又|还|新|暂时|暂|目前|被|其他订单|其它订单|订单){{0,4}}"
    rf"{_UNAVAILABLE}(?:了)?(?P<after>{_QUANTITY})件|"
    rf"(?P<before>{_QUANTITY})件(?:已经|已|还|被|其他订单|其它订单|订单|是|为|属于|暂时|暂|已被){{0,4}}{_UNAVAILABLE}(?:了)?)"
)
_STALE_COUNT = re.compile(
    r"(?:这|该)?(?:只是|仅是|是|属于)?(?:昨天|昨日|前天|上周|上月|之前|上次|过期|旧)(?:的)?"
    r"(?:库存|数据|数字|记录|结果|复点结果|盘点结果|数量)"
    r"|(?:这|该)?(?:只是|仅是|是|属于)?(?:预计|估计|预估|预测|估算|计划)(?:的)?(?:数量|值|数|库存|数据)"
)


_DEDUCTED = re.compile(
    rf"(?:已经|已)?(?:扣除|扣掉|扣减)(?:(?P<n>{_QUANTITY})件)?"
    r"(?:预留|锁定|冻结|占用|安全库存)(?:量|库存)?(?:后)?")
_CHANGED = re.compile(r"^(?:后来|之后|随后|刚才|刚刚|接着|此后|盘点后|复点后|现在)(?:又|再|新)?")
_UNCERTAIN_SALE = re.compile(
    r"(?:实际|最终|目前|当前)?(?:可售|可卖|能卖)(?:库存|数量|总数|件数|数|量)?"
    r"(?:还|暂时|尚|仍)?(?:未|没|没有|无法|待|还需|需要)(?:核实|确认|确定|核对|复核|查证)")


def _check_breakdowns(parts, transactions):
    from .speech import cn

    def value(word):
        return cn(word.translate(str.maketrans("０１２３４５６７８９", "0123456789")))

    for i in range(0, len(parts), 2):
        total = _PHYSICAL.fullmatch(parts[i].strip())
        if not total or not (total["counted"] or total["label"]):
            continue
        gross = value(total["total"])
        deductions = []
        available = []
        unsafe = False
        net_marker = False
        end = i
        for j in range(i+2, len(parts), 2):
            if parts[j-1] not in "，," or (j+1 < len(parts) and parts[j+1] in "？?"):
                break
            detail = re.sub(r"\s+", "", parts[j])
            sale = _SALEABLE_START.fullmatch(detail) or _SALEABLE_END.fullmatch(detail)
            held = _SUBTOTAL.fullmatch(detail)
            deducted = _DEDUCTED.fullmatch(detail)
            if deducted:
                # Check that the stated deduction fits the total without
                # subtracting it a second time from the net amount.
                if j+2 >= len(parts) or parts[j+1] not in "，,":
                    break
                net = _SALEABLE_START.fullmatch(parts[j+2].strip())
                if not net or (j+3 < len(parts) and parts[j+3] in "？?"):
                    break
                net_marker = True
                deductions.append(value(deducted["n"]) if deducted["n"] else 0)
            elif sale:
                if re.search(r"\d\s+\d", parts[j]):
                    unsafe = True
                available.append(value(sale[1]))
            elif held:
                deductions.append(value(held["before"] or held["after"]))
                # A later transaction invalidates an earlier saleable quantity.
                if available and j in transactions:
                    unsafe = True
            elif (re.match(rf"^(?:其中|另有|另外有)(?:有)?{_QUANTITY}件", detail)
                  or (re.search(_RESTRICTED, detail) and "件" in detail and not re.search(_SKU, detail)
                      and not re.search(r"假如|如果|计划|预计|昨天|吗|是否", detail))):
                # An unidentified subtotal cannot establish how many units are sellable.
                unsafe = True
            elif _STALE_COUNT.fullmatch(detail) or _RETRACTION.fullmatch(detail) or detail == "库存待确认":
                unsafe = True
            else:
                break
            end = j
        if end == i or (not deductions and not unsafe and len(available) < 2):
            continue
        if (unsafe or gross is None or None in deductions or None in available
                or len(set(available)) > 1 or (available and available[0] + sum(deductions) > gross)):
            parts[i+2] = "库存待确认"
            for j in range(i+3, end+1):
                parts[j] = ""
        elif available and (len(deductions) > 1 or len(available) > 1 or net_marker):
            # Never derive a saleable count from the gross amount alone.
            parts[i+2] = f"实际可售{available[0]}件"
            for j in range(i+3, end+1):
                parts[j] = ""


_NAMED_CHANGE = re.compile(
    rf"(?P<area>(?:{_AREA}\s*[：:]?\s*)?)(?P<sku>{_SKU})\s*(?:的)?(?P<detail>.+)")
_RETRACTION = re.compile(
    r"(?:这次|本次|上次|刚才)?(?:库存信息|库存|盘点结果|盘点|复点结果|复点|可售数量)"
    r"(?:已经|已|暂时)?(?:有误|不准|不准确|错误|作废|失效|取消|报错了|还没核对完|尚未核对完|未核对完)")
_CHANGE = re.compile(
    rf"(?:现在|刚刚|刚才|刚|随后|后来|之后|今天|今日)?(?:又|再|新增|新|已|已经|被|已被|其他订单|其它订单|订单|有){{0,4}}"
    rf"(?:(?:卖出|卖掉|卖了|售出|售罄|出库|冻结|锁定|占用|预留|损坏|破损|报损)(?:了)?(?P<n>{_QUANTITY})件"
    rf"|(?P<m>{_QUANTITY})件(?:已|已经|已被|被|其他订单|其它订单|订单){{0,3}}"
    rf"(?:{_RESTRICTED}|售出|卖出|卖掉|冻结|锁定|占用|预留|损坏|破损|坏了|报损|不可售)(?:了)?)")
_CURRENT_REPORT = re.compile(
    rf"(?:(?:现有|当前|目前|现在|最新|实际|剩余|现)(?:可售库存|可售数量|可售量|可售|可卖|库存)"
    rf"|可售库存|可售数量|库存[:：]|(?:复点|盘点|清点)后(?:只有|仅有|仅剩|只剩))"
    rf"(?:为|是|有|[:：])?({_QUANTITY})件(?:能卖|可卖|可售|能用)?")
_REMAINDER = re.compile(
    rf"(?:现在|目前|当前|现|实际|最新)?(?:只剩下?|还剩|可售库存|可售数量|可售|可卖|剩余)"
    rf"(?:为|是|有)?({_QUANTITY})件(?:了)?")
_RECHECKED = re.compile(
    rf"(?:再次|重新)?(?:复点|盘点|清点)(?:后|确认|完)?(?:商品)?(?P<sku>[A-Za-z](?:\d{{5}})?)?"
    rf"(?:实际|确认)?(?:可售库存|可售数量|可售|可卖|库存|只剩|还剩)?(?:为|是|有)?(?P<n>{_QUANTITY})件")


def _named_changes(parts):
    """Invalidate old counts on completed changes; never subtract a delta twice."""
    from .speech import cn
    digits = str.maketrans("０１２３４５６７８９", "0123456789")
    for i in range(0, len(parts), 2):
        if i+1 < len(parts) and parts[i+1] in "？?":
            continue
        if i >= 2 and parts[i-1] in "，,：:" and re.search(
                r"(?:假设|如果|假如|比如|例如|举例|举个例子|要是|倘若)\s*$", parts[i-2]):
            continue
        named = _NAMED_CHANGE.fullmatch(parts[i].strip())
        if not named or re.search(r"\d\s+\d", named["detail"]):
            continue
        prefix = named["area"] + named["sku"]
        note = re.sub(r"\s+", "", named["detail"]).translate(digits)
        if _RETRACTION.fullmatch(note) or _UNCERTAIN_SALE.fullmatch(note):
            parts[i] = prefix + "库存待确认"
            continue
        if i+2 < len(parts) and parts[i+1] in "，," and (gross := re.fullmatch(rf"有({_QUANTITY})件", note)):
            usable = re.fullmatch(rf"只有({_QUANTITY})件(?:能卖|可卖|能用|可用|可售)", parts[i+2].strip())
            if usable and not (i+3 < len(parts) and parts[i+3] in "？?"):
                total, free = cn(gross[1]), cn(usable[1].translate(digits))
                parts[i+2] = prefix + (f"实际可售{free}件" if total is not None and free is not None
                                       and free <= total else "库存待确认")
                parts[i] = parts[i+1] = ""
                continue
        current = _CURRENT_REPORT.fullmatch(note)
        if current:
            label = "复点" if note.startswith(("复点", "盘点", "清点")) else "实际可售"
            parts[i] = prefix + label + current[1] + "件"
            continue
        remainder = _REMAINDER.fullmatch(note)
        if remainder and note.startswith(("现可售", "现可卖")):
            parts[i] = prefix + "实际可售" + remainder[1] + "件"
            continue
        change = _CHANGE.fullmatch(note)
        if not change or note.startswith(("预留", "冻结", "锁定")):
            continue
        if cn(change["n"] or change["m"]) == 0:
            continue
        parts[i] = prefix + "库存待确认"
        if i+2 >= len(parts) or parts[i+1] not in "，," or (i+3 < len(parts) and parts[i+3] in "？?"):
            continue
        follow = parts[i+2]
        if re.search(r"\d\s+\d", follow):
            continue
        follow = re.sub(r"\s+", "", follow)
        sku = named["sku"].removeprefix("商品").strip().upper()
        repeated = _NAMED_CHANGE.fullmatch(follow)
        if repeated:
            if repeated["sku"].removeprefix("商品").upper() != sku:
                continue
            if repeated["area"] and repeated["area"][:2] != named["area"][:2]:
                continue
            follow = repeated["detail"]
        balance = _REMAINDER.fullmatch(follow)
        count = _RECHECKED.fullmatch(follow)
        if count and (not count["sku"] or count["sku"].upper() == sku):
            parts[i] = prefix + "复点" + count["n"] + "件"
        elif balance:
            parts[i] = prefix + "实际可售" + balance[1] + "件"
        else:
            continue
        # Keep the next detail adjacent to this new observation.
        parts[i+2] = parts[i]
        parts[i] = parts[i+1] = ""


_NEXT_ITEM = re.compile(
    rf"(?:{_AREA}\s*[:：]?\s*)?{_SKU}\s*的?(?:库存|可售|现有|剩余|当前|实际|只剩|还剩|{_COUNT})")
_JOIN = re.compile(r"([、；;。\n]|以及|和|及)")


_NET_REPORT = re.compile(
    rf"(?:剩余|还剩|余下|剩下)(?:({_QUANTITY})件(?:可售|能卖|可卖|可用)"
    rf"|(?:可售|可卖|可用)(?:库存|数量|量)?(?:为|有)?({_QUANTITY})件)")
_NET_DEDUCTION = re.compile(
    rf"(?:已|已经)?(?:扣除|扣掉|扣减)(?:预留|冻结|占用|安全库存|损坏|待发货)?"
    rf"({_QUANTITY})件(?:预留|冻结|占用|安全库存|损坏|待发货)?(?:后)?"
    rf"(?:(?:实际|确认|最终|剩余|剩下|还剩|仅剩|只有|余下)?"
    rf"(?:(?:可售|能卖|可卖|可用)(?:库存|数量|量)?(?:为|有)?({_QUANTITY})件"
    rf"|({_QUANTITY})件(?:可售|能卖|可卖|可用)))?")

def _join_observations(text):
    """Only attach immediate stock details to their own named observation."""
    def detail(s):
        s = re.sub(r"[ \t]", "", s)
        return (_SUBTOTAL.fullmatch(s) or _DEDUCTED.fullmatch(s)
                or _NET_REPORT.fullmatch(s) or _NET_DEDUCTION.fullmatch(s)
                or _SALEABLE_START.fullmatch(s.removeprefix("其中"))
                or _SALEABLE_END.fullmatch(s) or _UNCERTAIN_SALE.fullmatch(s) or _RETRACTION.fullmatch(s)
                or re.fullmatch(rf"其中{_QUANTITY}件[^，。；、？！A-Za-z]+", s))

    def brackets(m):
        inner = m[1] or m[2]
        items = re.split(r"[，,、；;\n]", inner)
        return "，" + "，".join(items) if all(detail(x) for x in items) else m[0]

    if not re.search(r"盘点|复点|清点|可售|库存|只剩|还剩", text):
        return text
    text = re.sub(r"(?<=件)[ \t]*(?:（([^（）]+)）|\(([^()]+)\))(?=\s*(?:$|[，,、。；;！!\n]|以及|和|及))",
                  brackets, text)
    def named(s):
        item = _NAMED_CHANGE.fullmatch(s)
        if not item:
            return False
        note = re.sub(r"[ \t]", "", item["detail"])
        return (_NEXT_ITEM.match(s) or _CHANGE.fullmatch(note)
                or _RETRACTION.fullmatch(note) or _UNCERTAIN_SALE.fullmatch(note))

    fields = _JOIN.split(text)
    linked = False
    for i in range(1, len(fields), 2):
        prev = re.split(r"[，,！!？?]", fields[i-1])[-1].strip()
        next_part = re.split(r"[，,！!？?]", fields[i+1])[0].strip()
        if not prev or not next_part or re.search(r"^[^，,]*[？?]", fields[i+1]):
            linked = False
            continue
        join = fields[i]
        if join in ("、", "和", "及", "以及") and named(next_part) and (
                prev.endswith("件") or detail(prev) or named(prev)):
            fields[i] = "，"
            linked = False
            continue
        linked = bool(detail(next_part) and (
            (prev.endswith("件") and (_NEXT_ITEM.match(prev) or _RESULT.fullmatch(prev)))
            or ((linked or re.search(r"复点|盘点|清点|库存|可售", fields[i-1])) and detail(prev))))
        if linked:
            fields[i] = "，"
    # Keep a pending subtotal on its own SKU. A trailing qualification
    # on a comma-separated group otherwise invalidates the previous SKU too.
    chunks = re.split(r"([，,。；;！？!?\n])", "".join(fields))
    for i in range(2, len(chunks)-2, 2):
        if chunks[i-1] not in "，," or chunks[i+1] not in "，,":
            continue
        current = _PHYSICAL.fullmatch(chunks[i].strip())
        if not current or not current["counted"] or not detail(chunks[i+2]):
            continue
        if (i+3 < len(chunks) and chunks[i+3] in "？?") or not (
                _PHYSICAL.fullmatch(chunks[i-2].strip()) or detail(chunks[i-2])):
            continue
        chunks[i-1] = "；"
    return "".join(chunks)


def explicit_result(text):
    # Normalize equivalent count phrases without changing questions or units.
    text = re.sub(r"((?:盘点|清点|复点|盘库|复核)(?:完毕|完成|完了|过了|完|过|后|结果|确认)?)"
                  r"[ \t]*[，,：:]?[ \t]*(?:目前|现在|当前|实际)?[ \t]*"
                  rf"(?:只剩下?|仅剩下?|还剩下?|尚有)(?=[ \t]*{_QUANTITY}[ \t]*件)", r"\1只有", text)
    text = _join_observations(text)
    def replace(m):
        if not re.search(r"实际|目前|当前|现在|恢复|可售数量|可售件数|可卖|可销售|能卖", m[0]):
            return m[0]
        return f"{m[1]}{m[2]}{m[3] or m[4]}复点{m[5]}件"
    # A gross count cannot clear a hold if part of it is not available.
    text = re.sub(r"(复点|盘点|清点|盘库)(?:过了|过|完了)(?=[ \t]*[，,：:])", r"\1后", text)
    parts = re.split(r"([，,；;。！？!?\n])", text)
    for i in range(2, len(parts), 2):
        if parts[i-1] not in "，," or (i+1 < len(parts) and parts[i+1] in "？?"):
            continue
        if re.search(r"\d[ \t]+\d", parts[i]):
            continue
        before = parts[i-2].strip()
        if not (_PHYSICAL.fullmatch(before) or _RESULT.fullmatch(before)
                or _SUBTOTAL.fullmatch(before) or _DEDUCTED.fullmatch(before)):
            continue
        note = re.sub(r"[ \t]+", "", parts[i])
        net = _NET_REPORT.fullmatch(note)
        deduction = _NET_DEDUCTION.fullmatch(note)
        if net:
            parts[i] = f"实际可售{net[1] or net[2]}件"
        elif deduction and (deduction[2] or deduction[3] or not _DEDUCTED.fullmatch(note)):
            parts[i] = f"预留{deduction[1]}件"
            if deduction[2] or deduction[3]:
                parts[i] += f"，实际可售{deduction[2] or deduction[3]}件"
    parts = re.split(r"([，,；;。！？!?\n])", "".join(parts))
    _named_changes(parts)
    transactions = set()
    for i in range(2, len(parts), 2):
        if parts[i-1] in "？?！!" or (i+1 < len(parts) and parts[i+1] in "？?"):
            continue
        head = re.sub(r"\s+", "", parts[i-2])
        if not re.search(r"件(?:了)?$", head) or not re.search(r"复点|清点|盘点|盘库|库存|可售|现货", head):
            continue
        note = re.sub(r"^(?:不过|但是|但|可是)", "", re.sub(r"\s+", "", parts[i]))
        note = note.translate(str.maketrans("０１２３４５６７８９", "0123456789"))
        later = _CHANGED.match(note)
        subtotal = _SUBTOTAL.fullmatch(note[later.end():] if later else note)
        if subtotal:
            from .speech import cn
            amount = cn(subtotal["before"] or subtotal["after"])
            if amount is None:
                parts[i] = "库存待确认"
            elif amount:
                if later or re.search(r"又|刚|新|卖出|卖掉|售出|出库", note):
                    transactions.add(i)
                parts[i] = f"预留{amount}件"
            elif i+2 < len(parts) and parts[i+1] in "，," and _SALEABLE_START.fullmatch(parts[i+2].strip()):
                parts[i] = "预留0件"
            else:
                parts[i] = "没有预留"
        elif _STALE_COUNT.fullmatch(note) or _UNCERTAIN_SALE.fullmatch(note) or _RETRACTION.fullmatch(note):
            parts[i] = "库存待确认"
        elif re.fullmatch(
                r"(?:其中|有|仍有|还有)?(?:一部分|部分|一些|若干件)(?:已|已经|暂时)?(?:不可售|无法销售|被预留|被锁定|损坏|破损|未到货)"
                r"|(?:待|还需|需要)(?:确认|核实)(?:可售|可卖|能卖)(?:库存|数量|量)?"
                r"|(?:暂时|目前|还|尚|仍|暂)?(?:无法|不能|没能|没有|没|未)(?:确认|核实)(?:是否)?(?:全部)?(?:可售|可卖|能卖)(?:数量|库存|量)?"
                r"|(?:实际|目前)?(?:实售|可售|可卖|能卖)(?:库存|数量|量)?(?:还|暂时|尚|仍)?(?:未|没|没有|无法|待)(?:核实|确认|确定)"
                r"|(?:还|尚|仍)?(?:未|没|没有)扣(?:除|减)?(?:已)?(?:[0-9]+件)?(?:安全库存|预留|锁定|占用|冻结)(?:库存|量|数量|[0-9]+件)?"
                r"|(?:其中)?(?:刚刚?|已经|刚才|已|又|还|有|包含|包括|含|新){0,4}(?:卖出|售出|损坏|破损|报损|缺货|出库|差|退货|不可售)(?:了)?[0-9]+件(?:没到货|未到货)?"
                r"|(?:其中)?(?:还有|有)?[0-9]+件(?:已|已经|还)?(?:卖出|售出|损坏|破损|报损|不可售|未到货|没到货|无法出售)", note):
            parts[i] = "库存待确认"
    for i in range(2, len(parts), 2):
        if parts[i-1] not in "，,":
            continue
        prior = parts[i-2].strip()
        if _SUBTOTAL.fullmatch(prior) or _PHYSICAL.fullmatch(prior) or _DEDUCTED.fullmatch(prior):
            parts[i] = re.sub(rf"^\s*(?:确认|实际|最终)可售\s*(?:为|是)?\s*({_QUANTITY})\s*件\s*$",
                              r"实际可售\1件", parts[i])
    _check_breakdowns(parts, transactions)
    text = "".join(parts)
    text = _RESULT.sub(replace, text)
    # An explicit future delivery cannot raise today's usable stock.
    return re.sub(r"(?<=件)([，,])[ \t]*(?:但|不过|但是)?"
                  r"(?:(?:还|尚)?(?:没|没有|未)(?:到货|入库|上架)|"
                  r"(?:预计|预估|要等到|要到)?(?:明天|明日|后天|下周|下个月|月底)"
                  r"(?:才|才能|才会|才可以|可以|能|会)?(?:到货|到|入库|上架|可售|开卖))"
                  r"(?=[ \t]*(?:$|[，,。；;！!\n]))", r"\1库存待确认", text)


_BOUND_LABEL = r"(?:重新|再次|刚刚|刚|已)?(?:盘点|复点|清点|盘库)(?:结果显示|后发现|显示|后|确认|结果)?"
_BOUND_VALUE = (rf"(?:可售库存|库存|可售量|可售|可用|现货|剩余)?"
                rf"(?:不足|少于|不到|低于|不超过|不高于|至多|最多(?:只有|有)?){_QUANTITY}件")
_BOUND_ITEM = rf"(?P<sku>{_SKU})(?:的)?"
_BOUND_ROW = re.compile(rf"{_BOUND_ITEM}{_BOUND_VALUE}")
_BOUND_COUNT = re.compile(rf"{_BOUND_ITEM}{_BOUND_LABEL}[，,:：]?{_BOUND_VALUE}")
_ZONE = re.compile(r"^(华东|华南|华北|华中|东北|西北|西南)(?:仓库|仓)?[，,:：]?")


def mixed_counts(text, *, with_pending=False):
    """Keep exact, bounded and unconfirmed rows under the same warehouse heading."""
    if not (with_pending and _PENDING.search(re.sub(r"\s+", "", text))) and not re.search(
            r"不足|少于|不到|低于|不超过|不高于|至多|最多", text):
        return text
    boundary = r"[，,。；;、!?！？\n]"
    if with_pending:
        boundary += rf"|[和及](?=[ \t]*{_SKU})"
    result, end = [], 0
    for title in _COUNT_TITLE.finditer(text):
        if title.start() < end:
            continue
        rows = []
        has_bound = False
        pos = title.end()
        while pos < len(text):
            stop = re.search(boundary, text[pos:])
            stop = pos + stop.start() if stop else len(text)
            row = text[pos:stop]
            question = text[stop:stop+1] in ("？", "?") or row.endswith(("吗", "么", "吧"))
            if row.endswith(("吗", "么", "吧")):
                row = row[:-1].rstrip()
            exact = _COUNT_ROW.fullmatch(row)
            label = re.match(_SKU, row)
            if not label or re.search(r"\d\s+\d", row):
                break
            compact = re.sub(r"\s+", "", row)
            pending = with_pending and _PENDING.fullmatch(compact)
            if not exact:
                if not pending and not _BOUND_ROW.fullmatch(compact):
                    break
                has_bound = True
            rows.append((title[3] or "") + label[0] + ("" if pending else "复点") +
                        row[label.end():].lstrip().removeprefix("的"))
            last = stop
            list_question = question
            if question:
                break
            sep = _ROW_BREAK.match(text, stop)
            if not sep:
                break
            pos = sep.end()
        if rows and has_bound:
            # A question mark at the end qualifies the whole contiguous list.
            joined = ("？".join(rows) + "？") if list_question else "，".join(rows)
            result.extend((text[end:title.start()], title[1], title[2], joined))
            end = last
    return "".join(result) + text[end:]


def bounded_notice(text, region):
    """A named count range is a pending check, never an exact stock figure."""
    from .claims import WIDTH
    result = set()
    text = mixed_counts(text.translate(WIDTH))
    for sentence in re.split(r"[。！!\n]", text):
        part = re.sub(r"\s+", "", sentence)
        if not part or re.search(r"^(?:如果|假如|假设|若|请问|假定|要是)", part):
            continue
        part = re.sub(rf"({_BOUND_LABEL})[，,:：](?={_BOUND_VALUE})", r"\1", part)
        rows = re.split(r"[，,；;、]", part)
        area = region
        for i, row in enumerate(rows):
            label = _ZONE.match(row)
            if label:
                area = label[1]
                row = row[label.end():]
            match = _BOUND_COUNT.fullmatch(row)
            if not match and (head := re.match(_BOUND_LABEL, row)):
                match = _BOUND_ROW.fullmatch(row[head.end():].lstrip("：:"))
            if not match or area != region:
                continue
            tail = rows[i+1] if i+1 < len(rows) else ""
            if _INVALID_COUNT.fullmatch(tail) or _CANCEL.fullmatch(tail):
                continue
            result.add(match["sku"].removeprefix("商品").upper())
    return result


def separate_transit(text, region=None, *, details=6):
    """Remove only details already resolved by the reported count."""
    if region is not None:
        text = partial_counts(text, region, separate_only=True, details=details)[0]
    return re.sub(
        r"(?<=件)([ \t]*[，,；;（(。][ \t]*)(?:另有|另外有)\s*[0-9一二三四五六七八九十百两]+\s*件\s*"
        r"(?:在途|在路上|运输途中)(?:库存|商品)?(?=\s*(?:$|[，,。；;）)！!\n]))", r"\1另有货物在途", text)


def pending_notices(text, region, reports=(), claims=()):
    """A conflict never resolves by picking the smaller of two disputed counts."""
    values = {}
    for row in reports:
        if row["region"] == region:
            values.setdefault(row["sku"], set()).add(row["count"])
    for row in claims:
        if row["metric"] == "stock" and row["sku"] in values:
            values[row["sku"]].add(row["claimed"])
    return (pending_items(explicit_result(text), region, extended=4) | bounded_notice(text, region)
            | {s for s in values if len(values[s]) > 1})


def pending_items(text, region, *, extended=False):
    """Collect only complete, named inventory assertions, preserving area and questions."""
    from .claims import WIDTH
    area = region
    fields = re.split(r"([，,；;。！？!?\n、])", text.translate(WIDTH))
    # A reconciled total, reservation and free amount form one observation.
    # Keep original clause positions for the warehouse and question checks.
    reconciled = fields.copy()
    if extended == 4 and re.search(r"预留|锁定|占用|不可售", text):
        saleable_subset(reconciled)
    previous = None
    found = set()
    for i in range(0, len(fields), 2):
        if i and fields[i-1] in "。！？!?":
            area = region
        part = re.sub(r"[ \t]+", "", fields[i])
        if extended == 4:
            part = re.sub(r"^(?:但是|不过|然而|但|另外|而)", "", part)
        label = re.match(r"(华东|华南|华中|华北|东北|西北|西南)(?:仓库|仓)?(?:复点|盘点|清点)?(?:结果|反馈)?[：:]?", part)
        if label:
            area = label[1]
            part = part[label.end():]
        part = re.sub(r"^(?:复点|盘点|清点)(?:结果)?[：:]", "", part)
        match = _PENDING.fullmatch(part)
        if extended == 4:
            match = match or _pending_detail(part)
        if extended:
            # A detached qualifier can refer only to the immediately preceding
            # named count in this warehouse, never across a question or sentence.
            if previous and not label and fields[i-1] in "，," and reconciled[i]:
                tail = part.removeprefix("实际")
                detail = re.sub(r"^(?:其中|目前|现在|当前)?(?:实际上|实际)?(?:的)?", "", part)
                unsafe = extended == 4 and (_pending_detail(previous + detail) or _HELD.fullmatch(detail))
                if unsafe or _PENDING.fullmatch(previous + tail) or _UNSAFE_TAIL.fullmatch(part):
                    if not (i+1 < len(fields) and fields[i+1] in "？?"):
                        found.add(previous)
            head = _STOCK_HEAD.fullmatch(part)
            if extended == 4 and not head and re.search(r"库存|复点|盘点|清点|盘库|可售|现货|余量|还剩|只剩|仅剩|剩余", part):
                head = _DETAIL_HEAD.fullmatch(part)
            previous = head[1].removeprefix("商品").upper() if head and area == region else None
            if not match:
                match = _PENDING.fullmatch(re.sub(rf"^({_SKU}(?:的)?)(数量|件数)", r"\1库存", part))
        if not match or area != region:
            continue
        end = i
        while end+1 < len(fields) and fields[end+1] == "、":
            end += 2
        if (end+1 < len(fields) and fields[end+1] in "？?") or fields[end].strip().endswith(("吗", "么", "吧")):
            continue
        sku = match["sku"] or match["uncertain"]
        found.add(sku.removeprefix("商品").upper())
    return found


def count_sections(text):
    """Split only at explicit warehouse headings, never at an unnamed quantity."""
    def detail(match):
        # Parentheses can carry an explicit saleable figure, not a forecast or a target.
        clause = match[1].strip()
        if clause.startswith("其中") or any(rx.fullmatch(clause) for rx in
                (_SALEABLE_START, _SALEABLE_END, _RESERVE, _RESERVE_END)):
            return "，" + clause
        return match[0]

    text = re.sub(r"(?<=件)[ \t]*[（(]\s*([^()（）！？?!\n]+)[）)]", detail, text)

    def boundary(match):
        previous = re.split(r"[。！？!?]|\n\s*\n", text[:match.start()])[-1]
        # A named qualification may occur between warehouse lists.
        if (previous.rstrip().endswith("件")
                or (_COUNT_TITLE.search(previous) and
                    (re.search(rf"{_SALE}(?:的)?\s*$", previous) or
                     re.search(r"核实|确认|有误|撤回|不确定", previous)))):
            return "；"
        return match[0]

    return re.sub(rf"[，,][ \t]*(?={_AREA}[ \t]*{_COUNT}(?:如下)?[，,：:])", boundary, text)


def count_corrections(text):
    if not re.search(_RECHECK, text):
        return text
    # A reference to the wrong old number cannot establish a replacement.
    def correct(m):
        if m[3] != m[4]:
            return m[1] + m[2] + m[3] + "件，库存待确认"
        return m[1] + m[2] + m[5] + "件"
    text = _CONTRAST.sub(correct, text)
    text = _NAMED_LIMIT.sub(r"\1\2库存待确认", text)
    # A question about the saleable subset cannot verify its physical total.
    text = re.sub(rf"(^|[。；;！!\n])({_AREA})[：:，,]\s*(?={_SKU}\s*(?:的)?{_RECHECK})",
                  r"\1\2", text)
    fields = re.split(r"([，,。；;！？!?\n])", text)
    for i in range(2, len(fields), 2):
        if fields[i-1] not in "，," or not re.search(r"件\s*$", fields[i-2]):
            continue
        detail = fields[i].strip()
        if not ((i+1 < len(fields) and fields[i+1] in "？?") or detail.endswith(("吗", "么", "吧"))):
            continue
        if (re.search(_SALE, detail) or detail.startswith("其中")) and not re.search(_SKU, detail):
            fields[i-1] = "？"
    return "".join(fields)


_INLINE_TITLE = re.compile(
    rf"(^|[。；;！!\n])([ \t]*)(?:({_AREA})[ \t]*)?{_COUNT}(?:确认)?(?:如下)?"
    rf"[ \t]*(?:[，,：:][ \t]*)?(?={_SKU})")


def inline_count_lists(text):
    """Give adjacent stock rows the same scope with or without a heading colon."""
    def heading(match):
        end = match.end()
        for index in range(2):
            row = _COUNT_ROW.match(text, end) or _BOUND_ROW.match(text, end) or _PENDING.match(text, end)
            if not row:
                return match[0]
            if not index:
                end = re.compile(r"[ \t]*").match(text, row.end()).end()
                _, end = list_details(text, end)
                sep = _ROW_BREAK.match(text, end)
                if not sep:
                    return match[0]
                end = sep.end()
        return match[1] + match[2] + (match[3] or "") + "复点："
    return _INLINE_TITLE.sub(heading, text)


def count_lists(text, *, detailed=False):
    expanded, end = [], 0
    for title in _COUNT_TITLE.finditer(text):
        if title.start() < end:
            continue
        row = _COUNT_ROW.match(text, title.end())
        items = []
        while row:
            items.append(row[1] + "复点为" + row[2] + "件")
            stop = row.end()
            if detailed:
                detail, stop = list_details(text, stop)
                if detail:
                    # Check each row before joining the list. An impossible subtotal
                    # must qualify only this SKU, not every preceding observation.
                    parts = subset_clauses(items[-1] + detail)
                    saleable_subset(parts)
                    if "库存待确认" in parts:
                        detail = "，" + row[1] + "库存待确认"
                    items[-1] += detail
            sep = _ROW_BREAK.match(text, stop)
            row = _COUNT_ROW.match(text, sep.end()) if sep else None
        if not items or (not detailed and len(items) < 2):
            continue
        question = re.match(r"(?:吗|么|吧)[？?]?|[？?]", text[stop:])
        rows = "，".join(items)
        if question:
            rows = "？".join(items) + "？"
            if detailed:
                rows = rows.replace("，", "？")
            stop += question.end()
        expanded.extend((text[end:title.start()], title[1], title[2],
                         (title[3] or "") + ("" if detailed or not title[3] else "："), rows))
        end = stop
    return "".join(expanded) + text[end:]


def recount_context(text, *, subset=False):
    """Only operate on adjoining clauses, leaving other warehouses and proposals alone."""
    if not re.search(_RECHECK, text):
        if subset and re.search(r"可售|可卖|能卖|可以卖|出售|可供销售", text):
            parts = subset_clauses(text)
            saleable_subset(parts)
            return "".join(parts)
        return text
    text = re.sub(rf"(^|[，,。；;！!\n：:])([ \t]*(?:{_AREA})?[ \t]*(?:{_SKU}\s*(?:的)?)?[ \t]*)"
                  rf"(?:刚刚?|已经|已)?(?:重新|再次)?(?:复点|复核|盘点|清点|盘库)"
                  rf"(?:过|完毕|完成|完)?(?:后)?(?:确认|结果显示|结果)?"
                  rf"(?=\s*(?:到|为|可售|库存|只剩|只有|剩余|有|现货|[，,：:]|{_QUANTITY}))",
                  r"\1\2复点", text)
    if subset:
        text = _ITEM.sub(r"\1\2复点", text)
    fields = subset_clauses(text) if subset else re.split(r"([，,。；;！？!?\n])", text)
    if subset:
        saleable_subset(fields)
        fields = re.split(r"([，,。；;！？!?\n])", "".join(fields))
    for i in range(2, len(fields), 2):
        if fields[i-1] in "?!？！" or (i+1 < len(fields) and fields[i+1] in "?!？！"):
            continue
        if not re.search(r"件(?:了)?\s*$", fields[i-2]):
            continue
        clause = fields[i].strip()
        doubt = _DOUBT.fullmatch(re.sub(r"\s+", "", clause))
        if doubt:
            fields[i] = (doubt["item"] or "") + "库存待确认"
            continue
        if fields[i-1] not in "，,":
            continue
        prefix = _FOLLOWUP.match(clause)
        item = prefix["item"] or ""
        area = prefix["area"] or ""
        if area and not item:
            continue
        balance = clause[prefix.end():]
        if item:
            sku = item.removeprefix("商品").strip().upper()
            if not re.search(rf"(?<![A-Z0-9_]){sku}(?![A-Z0-9_])", fields[i-2].upper()):
                # A different product needs its own evidence of an actual count.
                if _BALANCE.fullmatch(balance):
                    fields[i] = area + item + balance
                continue
        item = area + item
        match = _BALANCE.fullmatch(balance)
        if match:
            fields[i] = item + "只有" + match[1] + "件可售"
        elif ("件" in balance and re.match(
                r"^(?:目前|实际|现在|当前|现有)?(?:可售|只有|只剩|仅剩|仅有|只能卖|库存只|库存仅)", balance)):
            fields[i] = item + "库存待确认"
    return "".join(fields)


def conflicting_stock(entry, unclear):
    """An unresolved quantity for this stock must not authorize a larger sale."""
    for issue in unclear:
        if "地区" in issue["reason"] or "疑问句" in issue["reason"]:
            continue
        clause = re.sub(r"\s+", "", issue["text"]).upper()
        if not re.search(r"库存|可售|只剩|仅剩|还剩|只[有能]|余量", clause):
            continue
        if not re.search(r"[0-9零一二三四五六七八九十百千万两]\s*件", clause):
            continue
        if re.search(r"限量|限售|预计到货|在途|利润", clause):
            continue
        named = re.findall(r"(?<![A-Z0-9_])[A-Z](?:[0-9]{5})?(?![A-Z0-9_])", clause)
        if not named or entry["sku"] in named:
            return True
    return False


# Only qualify the adjacent count. Do not retract an unrelated SKU, an
# older report, or a question about a separate decision.
_INVALID_COUNT = re.compile(
    r"(?:(?:这个|这项|该|这条|此条|该条|此|本次|这次|上述|刚才的)(?:的)?)?"
    r"(?:盘点结果|复点结果|盘点数据|复点数据|数字|数据|结果|数量|数|数值|口径|消息|记录)?"
    r"(?:目前|暂时|暂|已经|已|先|还|尚|仍)?(?:先|被)?(?:确认)?"
    r"(?:无效|作废|撤回|撤销|收回|有误|不准|不可信|不可靠|不能以此为准|不作为依据|不要用|别用|不要采用|不采用|不采纳|不要采纳|"
    r"(?:不要|别|不)按(?:这个|这条|该|此)(?:数量|数字|数|数据|结果)?(?:算|计算|执行))"
    r"(?:了)?")
_PROVISIONAL_COUNT = re.compile(
    r"(?:这(?:个数|个数字|个结果|条数据)?|该数据|数字|数据|数量|仓管|仓库|结果|盘点结果|复点结果|今天的|今日的)?"
    r"(?:目前|现在|暂时|暂|还|尚|仍|稍后|先|正在)?"
    r"(?:(?:等|待|要等|等到)(?:仓库|仓管|主管|负责人|我|我们)?(?:再)?(?:核对|核实|复核|确认)(?:完)?(?:以后|后|之后)?再(?:确认|决定|使用|采用|用|更新|执行|发布|说)|"
    r"暂定|暂估|(?:只是)?初步(?:结果|数据|数字)|只是估算值|"
    r"(?:还|仍|尚)?(?:在|正在|等待|待|等|等到|需要|还需|还要|有待|未|没|没有|不|不予|不能)"
    r"(?:我|我们|仓管|仓库|负责人|主管|人工)?(?:再|最后|最终)?(?:复查|复核|核实|核对|确认)"
    r"(?:完|过|后|后再(?:用|算|采用|使用|执行|发布)|再说|再用|一下)?|"
    r"(?:在|正在|没|未|需要|需|再)(?:复查|核对|核实|复核|确认)(?:完|完成|过)?|不代表最终数量|"
    r"(?:复查|核对|核实|复核|确认)(?:之后|后)(?:才|再)(?:用|算|生效|采用|使用|执行|发布|恢复)|"
    r"(?:还|先|暂时|暂)?(?:不能|不可|无法|不宜|不应)(?:用|采用|使用|采纳|采信|生效|作为依据))")


_HOLD_COUNT = re.compile(
    r"(?:请)?(?:先|暂时|暂|还|尚|仍)?(?:别|不要|勿|不)(?:改(?:动|库存)?|更新(?:库存)?|采用|采信|使用|用|解除暂停|恢复(?:发布)?|"
    r"按(?:这个|该|此)(?:数据|数量|数字|数)?(?:来|算|执行|发布)|用(?:这个|该|此)(?:结果|数字|数|数据))"
    r"|(?:这个数|该结果|数据|数量|结果|这里)?(?:暂|尚|还)?(?:未生效|不生效|未审核|复核中|有笔误|不确定是不是这个数)"
    r"|(?:我|请|仓库|仓管)?(?:还|先|需|仍需|稍后)?(?:再)?(?:确认|核实|核对|复核)(?:一下|后再用)"
    r"|(?:还|尚)?(?:没来得及|没能|未能)(?:确认|核实|核对)"
    r"|(?:这条|这个数)?(?:先|暂时)?(?:撤回|不采用|不采信|作废)")


_NOTE_ITEM = r"(?:商品)?[A-Za-z](?:\d{5})?(?![A-Za-z0-9])"
_NOTE_FIELD = r"(?:复点结果|盘点结果|盘点数据|复点数据|可售库存|库存|可售量|数量|数字|数据|件数|结果|数)"
_NOTICE_SUBJECT = re.compile(
    rf"(?:(?:只有|仅有|仅|只针对)?(?P<items>{_NOTE_ITEM}(?:[和与、及]{_NOTE_ITEM})*)"
    rf"(?:最新|这次|刚报)?(?:的)?{_NOTE_FIELD}?"
    r"|(?P<group>这组|这批|上述|以上|这?(?:两|二|三|四|五|[2-5])(?:个|条|项|组|款))"
    rf"{_NOTE_FIELD}?)(?:都|也|均|全部)?")
_NOTE_ORDER = re.compile(
    rf"(?:请)?(?:仅|只|暂时|先)?(撤回|作废|撤销|暂缓采用|别用|不要用)({_NOTE_ITEM})(?:的)?{_NOTE_FIELD}?")
# Match only a whole qualification, never an unrelated price, limit or old value.
_REVIEW_PENDING = re.compile(
    rf"(?:(?:本次|这次|这条|此|该|实际|这个|目前|现在)?{_NOTE_FIELD}?)"
    r"(?:仓管|仓库|主管|负责人|库存组|我)?(?:还|仍|尚|先|暂时|暂)?"
    r"(?:(?:得|需|须|要|待|等|等待|要等|需要|正在|在|再|还没|未)(?:仓库|仓管|主管|负责人)?"
    r"(?:再)?(?:核对|核实|确认|复核|复点|盘点|签字|回复|问问仓库|审批)(?:完|一次|一下)?"
    rf"(?:这个|这条|该)?{_NOTE_FIELD}?"
    r"(?:之后|后|以后)?(?:再|才)?(?:决定|定|用|执行|生效|有效|更新库存|更新|确认)?"
    r"|(?:其实|仅|只)?(?:是)?(?:预估|估算|估计|预测)(?:值|数)?"
    r"|(?:请)?(?:暂缓|推迟|别|不要|勿|不能|不可|停止|不)(?:按这个数|按此)?"
    r"(?:录入|登记|入账|采信|采纳|采用|参考|更新|调整|发布|提交|使用|确认|执行|写入|改|用|算)"
    rf"(?:这个|这条|该)?{_NOTE_FIELD}?"
    r"|(?:可能|疑似)(?:报错|有误|不准)(?:了)?"
    r"|(?:确认|核实|复核)(?:后才有效|之前暂不更新)|不作数|还是用原数)")


def _count_note(note):
    """Keep explicit subjects intact when stripping conversational prefixes."""
    note = re.sub(r"^(?:不过|但是|但|可是|然而)", "", re.sub(r"\s+", "", note))
    return re.sub(r"^(?:仓管|仓库|主管|负责人)(?:说|表示|反馈|回复|通知)", "", note)


# A number under review cannot lift a previous stock restriction. Only
# normalize whole clauses about the current count, not an old record or a price.
_CURRENT_FIELD = (r"(?:这条|这个|这组|这批|本次|这次|当前|该条|该|此条|此|这|本)?(?:的)?"
                  r"(?:盘点结果|复点结果|盘点数据|复点数据|库存数据|库存|报数|数据|消息|"
                  r"信息|结果|数量|件数|数字|数值|数|记录|可售量|可售库存|报告|反馈)?")
_UNSETTLED = re.compile(
    rf"(?:以上|上述|以下|下面|下列|这些)?(?:[两二三四五2-5](?:个|项|条|款))?{_CURRENT_FIELD}(?:均|都|全部)?"
    r"(?:目前|现在|仍然|仍|暂时|暂|还|尚|先)?"
    r"(?:(?:已|已经)?(?:失效|过期|过时|不适用|待更新|不算数|不作数)(?:了)?"
    r"|(?:仍|还|尚)?(?:正在|在|待|等待|需要|要等|有待|没完成|未完成|重新|再次)?(?:仓库|仓管|主管|负责人|人工)?"
    r"(?:复核|核对|确认|核实|审核|核验|审批|核查|复查|复点|盘点)(?:中|阶段|当中|尚未完成|未完成|没结束|没完成|未结束)"
    r"|(?:仅|只)?(?:是|为|供|用于|是用于)?(?:一个)?(?:假设|假定|模拟|测试|示例|演示|举例|举个例子|例子|暂估|估计|预估|试算|估算|临时|暂定)(?:用|值)?"
    rf"(?:的)?{_CURRENT_FIELD}"
    r"|(?:尚|还|仍)?(?:未|没有|没)(?:生效|审核|通过审核|确认完|核实完|复核完)"
    r"|(?:请)?(?:先|暂时)?(?:勿|别|不要)当真"
    r"|(?:等|等到|待)(?:仓库|仓管|主管|负责人|我)?(?:通知|回复)(?:后)?(?:再|才)(?:用|生效|算|采用|更新|执行|发货|发布)"
    r"|(?:还|尚|暂)?(?:不是|并非)(?:实数|实际值|最终值)"
    rf"(?:的)?{_CURRENT_FIELD}"
    r"|(?:还|尚|暂)?(?:不是|并非|不算|非|不代表)(?:最终|正式|实际|确定|确认)(?:的)?"
    rf"{_CURRENT_FIELD}"
    rf"|(?:请)?(?:暂时|暂|先)?(?:忽略|无视|不用|不要用|别用|不采用|别采用|不采信|作废){_CURRENT_FIELD}"
    rf"|(?:请)?(?:先|暂时|暂)?(?:别|不要|勿|不能|不可|不)(?:按|根据|用|依据){_CURRENT_FIELD}"
    r"(?:来)?(?:发货|发券|放行|恢复|恢复发布|解除暂停|发布|更新库存|计算|调整库存|执行|处理|出货))"
)


# A recount can only replace the current limit if it applies now. Separate
# conditions on stock from remarks about an old record, a price or a campaign.
_DEFERRED = re.compile(
    r"^(?:若|如果|假如|假设|只有|除非|前提|条件是|取决于|要看|万一|得等|要等|要是|等到|等你|须等|需等)"
    r"|(?:明[早天日晚]|后[天日]|下周|下月|未来|稍后|以后|之后|到货|入库|签字|签收|批准|补货|送到|到仓)"
    r".*(?:才|再|预计|预估|预测|计划|生效|为准|算数|才能|有效|可用|前提|假设|以后|之后|的话)"
    r"|(?:预计|预期|预测|假设|理想情况|举例|仅供参考|演示用|例子|示例|模拟|暂估|暂定|待定|预报)"
    r"|(?:没|未|不|待|等|需|暂缓|尚待|没有|未经).{0,10}(?:签字|签收|批准|审批|确认|复核|核实|核准|生效|有效|入库|到货)"
    r"|(?:已被|已经被|已)(?:撤销|撤回|作废)"
    r"|(?:我|请|先|现)?(?:撤回|收回|撤销|忽略)(?:刚才|刚刚|上报|刚报|这次|本次|当前|这个|这条)"
    r"|(?<!不)(?<!未)(?<!没)(?<!不包)(?:还在路上|还在途中|还在运输|含有?在途|含有?未到|含有?未入库|(?:未|还没|尚未|要|需|没有)(?:扣|减)(?:除|去|掉)?)"
    r"|(?:不|别|勿|暂缓|禁止|严禁)(?:要|能|可|得|允许|可以)?(?:直接|再|立即|马上|现在)?"
    r"(?:录入|登记|写入|更新|采纳|发布|发货|使用|采用|提交|解锁|恢复|放行|计入|用于)"
    r"|以.{0,12}(?:实盘|复点|盘点|核实|确认|通知|复核).{0,6}为准"
    r"|(?:才|再)(?:能|可以)?(?:算数|作数|有效|生效|采用|发布|使用|录入|发货|更新)"
)
_OTHER_FIELD = re.compile(
    r"以下|下面|下列|前者|后者|前一|后一|前两|后两|第一|第二|历史|华[东南中北]|西南|西北|东北|"
    r"上次|上一|上周|昨天的|昨日的|之前的|此前的|原先的|原来的|旧(?:的|数|记|报|库)|"
    r"利润|单价|价格|优惠|券费|限量|活动方案|预算|发货日期|运费|成本|销售额|配送时间"
)


def deferred_count(note):
    if re.fullmatch(r"(?:这是|该数是|这是指|这是指的)?(?:昨天|昨日|上周|上月|去年的?)的?(?:库存|可售量|盘点结果|记录|数据|数量)", note):
        return True
    if not note or _OTHER_FIELD.search(note) or _NOTE_ORDER.fullmatch(note):
        return False
    if re.fullmatch(r"(?:计划|预计|安排)(?:明天|后天|下周|明日|今天|今晚)(?:发货|配送|发布促销活动|开始活动)", note):
        return False
    if not _NOTICE_SUBJECT.match(note) and re.search(r"[A-Za-z]", note):
        return False
    if re.search(r"已(?:经)?(?:确认|核实|生效|到货|收货|入库|签字|批准|复核无误)$", note):
        return False
    return bool(_DEFERRED.search(note))


# A second quantity in the same recount can describe a subset, not another
# available amount. An estimate/withdrawal is ignored; a current encumbrance
# requires an actual net count before this item can be used again.
_UNAVAILABLE_PART = re.compile(
    r"在途|一半未到|一半还没到|在路上|运输途中|(?:尚|还|仍)?(?:未|没|没有)(?:到仓|到货|到库|入库|送到)"
    r"|(?:明天|后天|下周|之后|稍后)(?:才|再)?(?:入库|到仓|到货)|预售|待检|待退|待修"
    r"|预订|预定|已订|预占|报损|破损|损坏|坏的|坏了|残次|不合格|待质检|质检中|质检未|质检不|未通过质检|有瑕疵|瑕疵品"
    r"|(?:[未先需还要得没]|没有)(?:扣|减)(?:掉|除|去)?"
    r"|(?:已经|已|被|将|要|需)(?:卖出|售出|发走|出库|发出|发货)|(?:不(?:可|能)|无法|不能再|暂不|不允许)(?:售|卖|销售|出售|出库|发货)"
    r"|已被(?:预留|锁定|冻结)|(?:锁定|预留|冻结|占用|安全库存)")
_MOCK_PART = re.compile(
    r"^(?:若|假如|如果|假定|假设|万一|前提是|只有(?=.*(?:才能|才可|才有))|这是?假设|这只是|假想)"
    r"|(?:只是|仅为|仅是|这是|属于|用来|仅供|仅用于).*(?:测试|示例|假设|推测|举例|模拟)"
    r"|(?:我|刚才|这个数|报的|数字|件)(?:我)?(?:说错|报错|填错|写错|有误|不算|不准确)"
    r"|有误差|不能按这个数|不够准确")


# A qualification on the count is different from a separate observation.
# Reject stale figures, but suspend a current count whose usable share is unknown.
_STALE_RECOUNT = re.compile(
    r"^(?:是|这(?:是|个数是|个数字是)?|只是|这是我|这是系统里的|是我|我)?"
    r"(?:(?:昨[日天]|前天|上个?月|上个?星期|上周|去年)(?:统计|清点|复点|盘点|核实)?的?(?:库存|数字|结果|数据|记录|数)?"
    r"|库存表显示的是这个数|理论值|计划值|估出来的|旧数|看错了?|(?:加上|算上|包含)明天(?:的)?(?:到货|补货)(?:后)?的数)$"
    r"|^(?:这次|统计时|复点时|盘点时|这次统计时)?(?:重复|多|反复)(?:算|计|统计|记|报)(?:了|入)?[0-9一二三四五六七八九十百两]+件$"
    r"|^(?:我)?把(?:商品)?[A-E](?:和|跟)(?:商品)?[A-E](?:记|看|报|弄)反了?$", re.I)
_OPEN_RECOUNT = re.compile(
    r"^(?:这批(?:货|商品)?|这一批(?:货|商品)?|现在|目前|仓库|数量|库存|仓管)?"
    r"(?:(?:还|仍|正)?在(?:清点|盘点|复点|核对|核实|海关|清关|验收|等仓管签字)(?:中)?"
    r"|(?:稍后|晚点|稍晚|明天)(?:再)?(?:确认|核对|盘点|复点)"
    r"|(?:刚刚|刚|已经|已)?(?:全部|都)?(?:售罄|锁住了|冻结了|卖完了|被订走了))$")
_SUBSET_NOTE = re.compile(
    r"^(?:其中|里面|里边|含有?|包含|包括|内含|还有|尚有)(?:还)?(?:有)?"
    r"(?:[0-9零一二三四五六七八九十百千万两]+件|一半|一部分|部分)(.+)$")
_RESTRICTION = re.compile(
    r"不参[加与]|不用于|客户已付款|已经?付款|待付款|留给|留作|留做|样品|展示用|"
    r"分配给|已分配|未解冻|退货|待验收|没(?:有)?通过验收|未通过验收|尚未上架|还没上架|"
    r"供应商那里|寄存|只供|限供|仅供|不能发给|不能供给|海关|清关|待发货|已下单")
_CONFIRMED_SUBSET = re.compile(
    r"(?:均|都)?(?:已|已经)?(?:通过(?:了)?(?:质检|检查|验收)|(?:质检|验收|检查)(?:合格|通过)"
    r"|可售|能卖|可卖|在库|到货|已入库|入库|上架|可发货|可以发货|能发货)$")


# A destination inside a subset note does not change the source warehouse.
# Accept a release only when the complete remark is affirmative.
_PART_DETAIL = re.compile(
    r"^(?P<scope>其中|这里面|这当中|里面|里边|含有?|包含|包括|内含|还有|尚有|有)?"
    r"(?:还?有)?(?:库存)?(?:[0-9零一二三四五六七八九十百千万两]+(?:件|箱|套|包|台|盒|份)|一半|一部分|部分)"
    r"(?P<detail>.+)$")
_RELEASE = re.compile(
    r"(?:目前|现在)?(?:均|都|全部)?(?:已经|已)?(?:"
    r"(?:通过了?|完成并通过)(?:复检|复验|质检|验收|检验|检测|检查)"
    r"|(?:送检|质检|验收|检验|检测|检查|复检|复验)(?:结果)?(?:已经|已)?(?:合格|通过|达标)"
    r"|已?解除(?:冻结|锁定))$")
_PART_HOLD = re.compile(
    r"锁单|锁货|送检|补检|复检|复验|待验|质检|检查中|验收中|二次确认|待确认|确认中|待核对"
    r"|调往|调拨|调出|转给|划给|发往|送往|已发给|配送给|分给|给线下|给其他|给门店|给客户"
    r"|线下渠道|内购|只留|留给|留作|预订|已订|已售|已卖|已发|预留|借出|售后|备件|展示|可发货|能发货|可以发货|不能发|不可发|未入库")


_SUPPLY_SCOPE = re.compile(
    r"(只供|限供|仅供|只发给|只能发给|不能发给|不卖给|不发给|不供应|限售于)(华东|华南)(?:仓|地区)?")


# An area named after a counted subset is a restriction on that subset.
# Match the whole clause so that an unresolved extra condition stays on hold.
_PART_AREA = re.compile(
    r"(?P<rule>专供|专门供给|只供给?|仅供给?|限供|只(?:能|可)?发(?:给|往)?|仅发(?:给|往)?|"
    r"(?:仅|只)(?:限于?|能在|可在|在|面向)|限于|限售于?|"
    r"不(?:能|可)?(?:供给?|供应|发给?|发往|卖给|在)|禁止(?:发给|在|供应))"
    r"(?P<zone>华东|华南)(?:仓库?|地区|区域|区|市场)?(?:的)?"
    r"(?:销售|出售|售卖|使用|供货|自提|发货|客户|门店|订单)?$")


def _part_status(note, area, details):
    match = _PART_DETAIL.fullmatch(note)
    if not match or re.search(r"[a-zA-Z]", note):
        return None
    detail = match["detail"]
    # A completed packaging or labelling step does not reserve stock.
    # Match the whole note: "已贴标但不能发货" must still be reviewed.
    if details >= 4 and re.fullmatch(
            r"(?:均|都|全部)?(?:已(?:经)?(?:完成)?(?:包装|打包|贴标|贴标签|封装|装箱|上架)(?:完毕|完成|好)?"
            r"|也是(?:现货|可售库存)|是新到的货|和其他商品放在一起)", detail):
        return "separate"
    if _RELEASE.fullmatch(detail):
        return "separate"
    if details >= 3 and re.search(r"已(?:经)?(?:另行|另外)(?:分配|售出|预留|安排|售卖)", detail):
        return "pending"
    if re.search(r"已(?:经)?(?:扣|减|剔除)|不含|不包括|不包含|未计入|不计入|另有|另外", detail):
        return None
    if details >= 3:
        if re.fullmatch(r"(?:均|都|全部)?(?:已|已经)入库", detail):
            return "separate"
        rule = _PART_AREA.fullmatch(detail)
        if rule:
            excluded = rule["rule"].startswith(("不", "禁止"))
            return "pending" if (area == rule["zone"]) == excluded else "separate"
        if re.search(r"华东|华南|华北|华中|东北|西南|西北|被锁定|锁定中|已冻结|已留作|要留给|不对外销售", detail):
            return "pending"
    if details >= 2:
        scope = _SUPPLY_SCOPE.fullmatch(detail)
        if scope:
            return "pending" if (area == scope[2]) == scope[1].startswith("不") else "separate"
        if (_RESTRICTION.search(detail) or re.search(
                r"赠品|赠送|样机|试用装|留样|展品|借出|返厂|召回|封存|已报废|调走|待处理|待复核|暂扣|扣留", detail)):
            return "pending"
    if _SUPPLY_SCOPE.fullmatch(detail):
        return None
    if _PART_HOLD.search(detail) or _UNAVAILABLE_PART.search(detail):
        return "pending"
    # An unlabelled subset immediately following a count is still part
    # of it. Unknown uses are not evidence that the units are available.
    if (details >= 3 and note[:match.start("detail")].endswith("件")
            and not (_OTHER_FIELD.search(detail) or re.search(r"[a-zA-Z]", detail)
                     or _CONFIRMED_SUBSET.fullmatch(detail)
                     or re.search(r"不在.+内|不算在|未包含|未算入", detail))):
        return "pending"
    if match["scope"] and re.search(r"华东|华南", detail):
        return "pending"
    return None


# A quantity after a hold verb can be an outstanding restriction, not a
# second saleable count. Do not subtract it: the reported net may include it.
_HOLD_QUANTITY = re.compile(
    r"(?:其中|这里面|里面|这批|还要|还需|需要|需|应|要)?(?:另行|另|再|先|已(?:经)?|仍)?"
    r"(?:暂时|暂)?(?:扣留|扣押|封存|暂扣|扣|留出|留下|留|预留|锁定|冻结|占用|锁单|调走|划出|隔离)"
    r"(?:了|其中的)?(?P<n>[0-9一二三四五六七八九十百千万两零]+)件"
    r"(?:库存|商品|货物|货品)?(?:不(?:可售|能发货|参加活动)|待(?:检|核实|确认|复核)|供.+|给.+|用于.+)?$")


_LOT_UNAVAILABLE = re.compile(
    r"(?:剩下的|这些货|这批货|这批|货物|库存|现货)?(?:目前|现在|当前|现|刚刚|刚)?"
    r"(?:已经|已|暂时|暂)?(?:全部|全都|全数|均|都|全)?(?:已经|已|都)?(?:被)?"
    r"(?:锁定|冻结|锁住|锁库|占用|预订|预定|预留|订走|发出|售出|售罄|卖完|"
    r"不可售|无法销售|不能销售|不能卖|不能发货|没有可售库存|无可售库存|不参与活动)(?:了)?(?:给|用于|供)?(?:其他订单|其它订单|其他客户|线下门店|门店|线下|其他活动)?"
    r"|(?:实际|现在|目前|当前)(?:没有|无)可售(?:库存|数量|商品)")


def _qualification(note, area, *, details=False):
    """Classify remarks about this observation only, not other SKUs or prices."""
    if details >= 8:
        # The whole lot can be physically present but unavailable. Leave it
        # pending until a net saleable count is given, never infer a new count.
        if _LOT_UNAVAILABLE.fullmatch(note) or (details >= 9 and _UNAVAILABLE.fullmatch(
                re.sub(r"^(?:全部库存|所有库存|库存|现货|这批货|这批库存)", "", note))):
            return "pending"
        if re.fullmatch(
                r"(?:刚刚|刚才|后来|随后|再次|重新)?(?:核对|复查|复核)?(?:后)?(?:发现|确认)?"
                r"(?:这条|这个|这次|本次|刚才的)?(?:数据|结果|数量|数字|报数|记录|盘点结果|库存数据)"
                r"(?:是|有|存在)?(?:错误|误|问题|偏差|错的|错了|不准确|不正确|不对|作废)", note):
            # Discard this observation only. A prior confirmed count still stands.
            return "discard"
    if details >= 6:
        if re.fullmatch(
                r"(?:已经|已)(?:扣除|扣掉|扣减|扣|剔除|减去)(?:了)?"
                r"[0-9零一二三四五六七八九十百千万两]+件"
                r"(?:(?:冻结|暂扣|预留|锁定|占用|在途|损坏|待检|损耗|安全)(?:的)?(?:库存|商品|货物|量)?)?", note):
            return "separate"
        held = _HOLD_QUANTITY.fullmatch(note)
        if held and held["n"].strip("0零"):
            return "pending"
    if details >= 4 and re.fullmatch(
            r"(?:请)?(?:先|暂时|暂)?(?:不要|别|勿)(?:采用|采纳|使用)(?:这(?:个数|条记录|个结果))?"
            r"|(?:待|仍待|还要|需要)(?:重新|再次)(?:盘点|清点|复点|核对|核实)|(?:还|另|仍)有疑问", note):
        return "discard"
    if _STALE_RECOUNT.fullmatch(note):
        return "discard"
    if _OPEN_RECOUNT.fullmatch(note):
        return "pending" if re.search(r"海关|清关|售罄|锁住|冻结|卖完|订走", note) else "discard"
    if details:
        if _SALEABLE_END.fullmatch(note) or _SALEABLE_START.fullmatch(note.removeprefix("其中")):
            return "subtotal"
        status = _part_status(note, area, details)
        if status:
            return status
    subset = _SUBSET_NOTE.fullmatch(note)
    if details and re.fullmatch(r"(?:另有|另外有)[0-9一二三四五六七八九十百两]+件(?:还在|正在)?(?:送检|复检|待检|待验收)", note):
        return "separate"
    if re.fullmatch(r"(?:另有|另外有)[0-9一二三四五六七八九十百两]+件(?:留给门店|留给线下门店|已分配给其他订单)", note):
        return "separate"
    if re.search(r"已经?扣|已经?减|已经?剔除|不含|不包括|不包含|未计入|不计入|另有|另外", note):
        return None
    if subset:
        detail = subset[1]
        scope = _SUPPLY_SCOPE.fullmatch(detail)
        if scope:
            excluded = scope[1].startswith("不")
            return "pending" if (area == scope[2]) == excluded else "separate"
        if re.fullmatch(r"(?:均|都)?(?:已|已经)?(?:通过了?(?:验收|质检)|(?:验收|质检)(?:合格|通过))", detail):
            return "separate"
    if subset and _RESTRICTION.search(subset[1]) and not re.search(r"[a-zA-Z]", note):
        return "pending"
    if _OTHER_FIELD.search(note) or re.search(r"[a-zA-Z]", note):
        return None
    if subset and not _CONFIRMED_SUBSET.fullmatch(subset[1]):
        # Unknown counted subsets cannot be assumed usable. Preserve explicit
        # arithmetic and quantities already excluded from the reported count.
        if not re.search(r"已(?:经)?(?:扣|减|剔除)|未计入|不计入|不在.+内|不含|不包括|可售|能卖|可卖", note):
            return "pending"
    if re.match(r"^(?:这(?:批|个数)|其中|有|含|包括|包含|还有|里面)", note) and _RESTRICTION.search(note):
        return "pending"
    return None


# A count can be followed by several independent qualifications. A confirmation
# of one deduction does not clear a later restriction on the same stock.
_SETTLED_DETAIL = re.compile(
    r"(?:已|已经)?(?:复核|核实|确认|核对)(?:过了?|无误)?"
    r"|(?:已|已经|先)?(?:扣除|扣掉|扣|减去|减掉|剔除)(?:了)?(?:[0-9零一二三四五六七八九十百两]+件)?"
    r"(?:预留|冻结|锁定|安全库存|在途|损坏|待检)(?:量|库存|的商品|品)?"
    r"|(?:不含|未计入|不计入|不包括|不包含|另有|另外有)(?:[0-9零一二三四五六七八九十百两]+件)?"
    r"(?:在途|预留|冻结|锁定|损坏|待检|未入库|未到货|尚未入库)(?:的)?(?:库存|商品|货物|品|量)?")
_DOUBLE_COUNT = re.compile(
    r"(?:累计|合计|总计|统计时|这次|其中|有|这里)?(?:有)?"
    r"(?:[0-9零一二三四五六七八九十百两]+件(?:被)?(?:重复计入|重复计算|算了两次|算了两遍|多算了)"
    r"|(?:重复计入|重复计算|多算|重复算)(?:了)?[0-9零一二三四五六七八九十百两]+件)(?:了)?")


_DEDUCTION_DUE = re.compile(
    r"^(?:另(?:外)?)?(?:还|仍|尚|再)?(?:须|需|需要|得|要|应|应该|必须|未|未曾|没|没有)"
    r"(?:再|另行|另外|先|继续)?(?:扣减|扣除|扣掉|扣|减去|减掉|剔除|预留|留出|减)"
    r"(?=.+(?:件|安全库存|冻结|锁定|预留)|安全库存|预留量)")


def _join_count_notes(text, region, *, details=4):
    """Shorten only confirmed intervening notes, keeping the raw event for audit."""
    from .claims import WIDTH

    def compact(value):
        return _count_note(value.translate(WIDTH))

    def expand(match):
        notes = re.split(r"[，,；;]", match[1])
        if len(notes) > 1 and _SETTLED_DETAIL.fullmatch(compact(notes[0])):
            return "，" + "，".join(notes)
        return match[0]

    text = re.sub(r"(?<=件)\s*[（(]([^()（）\n]+)[）)]", expand, text)
    # A sentence break followed by a line break still introduces one note.
    text = re.sub(r"(?<=件)([。；;！!])\s+(?=其中|里面|但|不过|还|尚|仍|另外)", r"\1", text)
    # A contrast can carry its own outstanding deduction without a comma.
    text = re.sub(r"(?<=[\u4e00-\u9fff])(?=(?:但是|不过|但)(?:还|尚|仍|其中|有|须|需|未|没))", "，", text)
    fields = re.split(r"([，,。；;！？!?：:\n])", text)
    area = region
    start = None
    for i in range(0, len(fields), 2):
        q = compact(fields[i])
        zone = _ZONE.match(q)
        if zone:
            area = zone[1]
        # A follow-up sentence can still qualify the last count. Stop on a
        # new subject, question or intervening text unrelated to that count.
        if not i or fields[i-1] not in "，,；;。！!\n" or zone:
            start = None
            continue
        if start is None:
            if not re.search(r"件(?:了)?\s*$", fields[i-2]):
                continue
            start = i
        if not q:
            continue
        state = _qualification(q, area, details=details)
        if (i+1 < len(fields) and fields[i+1] in "？?") or q.endswith(("吗", "呢", "么")):
            start = None
            continue
        if details >= 6 and re.fullmatch(
                r"(?:(?:截至|截止|到)(?:现在|目前|今天|今日|本周|周[一二三四五六日天])(?:为止)?|据仓库反馈|按最新盘点)", q):
            continue
        if _SETTLED_DETAIL.fullmatch(q) or state == "separate":
            if state == "separate" and i > start:
                fields[start:i] = [""] * (i - start)
            continue
        if (i > start and not re.search(r"[A-Za-z]", q)
                and (state or _UNAVAILABLE_PART.search(q) or _MOCK_PART.search(q)
                     or _DEDUCTION_DUE.match(q) or _DOUBLE_COUNT.fullmatch(q) or deferred_count(q)
                     or _RETRACT.fullmatch(q) or _CANCEL.fullmatch(q))):
            fields[start:i] = [""] * (i - start)
        start = None
    return "".join(fields)


_COUNT_LEFT = re.compile(
    rf"(^|[。；;！!\n，,：:])([ \t]*(?:{_AREA}[ \t]*)?)"
    rf"(?:({_SKU})[ \t]*(?:的)?{_COUNT}|{_COUNT}[ \t]*[，,：:]?[ \t]*({_SKU}))"
    r"[ \t]*[，,：:]?[ \t]*(?:库存|可售库存|可售|现货)?[ \t]*(?:还有|仍有|尚有|还剩)"
    r"(?=[ \t]*[0-9０-９零〇一二两三四五六七八九十百千万]+[ \t]*件)"
)
_RECOUNT_LEFT = re.compile(
    rf"(^|[。；;！!\n，,：:])([ \t]*(?:{_AREA}[ \t]*)?"
    rf"(?:{_SKU}[ \t]*(?:的)?{_COUNT}|{_COUNT}[ \t]*[，,：:]?[ \t]*{_SKU})"
    r"[ \t]*[，,：:]?[ \t]*(?:库存|可售库存|可售|现货)?[ \t]*)(?:还有|仍有|尚有)"
    r"(?=[ \t]*[0-9０-９零〇一二两三四五六七八九十百千万]+[ \t]*件)"
)
_SOLD_OUT = re.compile(
    rf"((?:{_AREA})?{_SKU}(?:{_COUNT})?)(?:现在|当前|目前)?(?:已经|已|刚刚|刚)?"
    r"(?:全部|都)?(?:售罄|卖完|售完|没有库存|没货|无货)(?:了)?[。！!]?"
)


_EMPTY_ITEM = re.compile(
    rf"((?:{_AREA})?{_SKU}(?:{_COUNT})?)(?:的)?(?:现在|现|当前|目前)?(?:已经|已|刚刚|刚)?"
    r"(?:全部|都)?(?:售罄|卖完|售完|没有(?:可售)?库存|没货|无货|库存清零|"
    r"可售(?:库存|量|件数|数量)?(?:为|是|只剩|仅剩|还剩)?(?:零|0|０)(?:件)?)(?:了)?"
)
_COUNT_SENTENCE = re.compile(
    rf"(?:{_AREA})?(?:{_COUNT})?{_SKU}(?:的)?(?:{_COUNT})?"
    r"(?:可售库存|可售|库存|现货|还有|仍有|尚有|还剩|只剩|仅剩|剩余|剩|有)?(?:为|是)?"
    r"[0-9０-９零〇一二两三四五六七八九十百千万]+件"
)


_OTHER_ASSERTION = re.compile(
    rf"(?:{_SKU})(?:的)?(?:单件利润|利润|毛利|拟售数量|拟售|限量)(?:为|是)?"
    r"[0-9０-９]+(?:\.[0-9０-９]+)?(?:元|件)"
    r"|(?:请|麻烦)?(?:重新|再)?(?:分配|计算|核算|安排|调整|选品|规划|核对|重算)(?:一下|方案)?"
    r"|(?:按|还是|继续按)?(?:利润优先|总利润最高|券费最低|分散供货|优先省钱|省钱优先)"
)


def _empty_items(text):
    # Only complete lists of named stock assertions. A question or a qualifier
    # may refer to the whole list. Do not remove the region or sentence breaks.
    parts = re.split(r"([，,、。；;！!\n])", text)
    for i in range(0, len(parts), 2):
        item = re.sub(r"[ \t]", "", parts[i].strip())
        if not item:
            continue
        sold = _EMPTY_ITEM.fullmatch(item)
        if sold:
            parts[i] = sold[1] + "只剩0件"
        elif not (_COUNT_SENTENCE.fullmatch(item) or _OTHER_ASSERTION.fullmatch(item)):
            return text
    return "".join(parts)


def remaining_stock(text, *, batch=False):
    # A bare '有' can be a claim to check. Only an explicit recount is a correction.
    # Keep trailing qualifications for the same checks as any other recount.
    text = _RECOUNT_LEFT.sub(r"\1\2还剩", text)
    if re.search(_COUNT, text):
        text = re.sub(r"(?<=件)([，,。；;]?[ \t]*)(?:核实|确认|复核)(?:以|之)?后再(?:说|定|决定)(?=[。！!；;]|$)",
                      r"\1尚未核实", text)
    # An unqualified sell-out is zero saleable stock, not a new physical count.
    if batch:
        text = _empty_items(text)
    sold = _SOLD_OUT.fullmatch(re.sub(r"[ \t]", "", text.strip()))
    return sold[1] + "只剩0件" if sold else text


_STATUS_ITEMS = re.compile(
    rf"(?P<items>{_SKU}(?:(?:、|和|及|与|以及|跟|,|，){_SKU})*)"
    r"(?P<field>(?:的)?(?:(?:全部|所有|全部的|所有的)?(?:库存|可售库存|现货|可售量|可售数量|存货))?)"
    r"[:：]?(?P<state>.+)"
)
_UNAVAILABLE = re.compile(
    r"(?:也|同样)?(?:实际|现在|现|目前|当前|今日|今天)?(?:也|同样)?"
    r"(?:均|都|全部|全都|已|已经|被|暂时|暂|全数|全|刚刚|刚){0,5}"
    r"(?:无货|没货|无库存|没库存|没有库存|没有可售库存|无可售库存|售罄|售完|卖光|卖完|"
    r"锁定|锁住|锁库|锁|冻结|封存|占用|预留|预订|预定|订走|不可售|不可用|无法供货|停止供货|停止销售|停售|下架|"
    r"无法销售|不能出售|不能销售|不能卖|不能发货|不再可售|清零|一件(?:都|也)?没有)"
    r"(?:了)?(?:给其他订单|给其他客户|给门店)?"
)
_ZERO_STOCK = re.compile(r"(?:也|同样)?(?:目前|当前|现)?(?:为|是|只剩|仅剩|剩余|还有|已降至)?(?:0+|零)(?:件)?")
_STATUS_AREA = re.compile(r"(华东|华南|华中|华北|东北|西南|西北)(?:区域|地区|区)?(?:仓库|仓)?[:：]?")
_STATUS_TITLE = re.compile(
    rf"(?:本仓|仓库)?(?:{_COUNT}(?:确认|结果)?|可售库存|库存)(?:如下)?[:：](?={_SKU}|\n|$)")
_STATUS_UNCERTAIN = re.compile(
    r"^(?:但|不过|请|先)?(?:以上|以上消息|上述消息|消息|数据|这条|这条消息|结果|本次)?"
    r"(?:均|都|全部)?(?:(?:并未|未|尚未|没有|还没|待|需要?)(?:确认|核实|复核|核对)|"
    r"(?:别|不要|暂不)(?:采用|使用|采信|按此)|不确定|仅供参考|存疑|可能|假设|预计|如果|作废|撤回|不对|有误)"
)


_OUT_OF_STOCK = re.compile(
    r"(?:也|同样)?(?:实际|现在|目前|当前|今日|今天)?(?:也|同样)?"
    r"(?:已|已经|刚|刚刚|均|都|全部|全都|暂时|暂|确认|确定){0,4}"
    r"(?:断货|断供|停供|缺货|售空|卖空|卖光|售光|没有货|没有现货|无现货|供不上|供不了货)(?:了)?"
)
# A factual clause can precede a question about its consequences. Never infer
# an outage from a question about the status itself or from a hypothetical.
_OUTAGE_QUESTION = re.compile(
    r"(?:那|那么|请问|接下来|现在|这种情况下|这样|我们|你们|咱们|你|我|请|活动|原方案|这次|接着|后面|还能不能|还|又|是否){0,8}"
    r"(?:(?:怎么|如何)(?:办|调整|分配|补|改|处理|替代|安排|凑|解决)|咋办|有办法|够卖|能否|能不能|可不可以|可以|够不够|够|能|要不要|"
    r"还差|差多少|有替代|影响|会影响|会少赚|利润会|券费会|还剩|用哪|换哪|选哪|拿哪|要换|要怎么|该怎么|有备选)"
)

# A confirmed outage remains a fact when the next clause asks how much
# revenue, coupon cost, or supply changes. A question about the report itself
# still qualifies the entire assertion.
_OUTAGE_IMPACT = re.compile(
    r"(?:(?:利润|收益|收入|券费|发券|用券|优惠券|支出|费用|成本|预算|补贴|销量|供货量|缺口)"
    r"|(?:剩余|其余|剩下的?)?库存(?:还)?(?:能|可以|够)|(?:会|将)?(?:受到|受|造成|产生)"
    r"|少赚|多花|少卖|亏|赚|损失|多付|还差|差几|缺几|剩下|卖出)"
    r"[^，,。？?]{0,18}(?:多少|多大|什么影响|几件|几元|怎么样|怎样|如何|够不够|能否|吗|呢|么)"
)
_OUTAGE_ACTION = re.compile(
    r"(?:那么|那|现在|后面|接下来|下一步|这种情况下|请问|我们|活动|原方案|这次|应该|需要|该|要){0,6}"
    r"(?:怎么|如何|怎样|咋)(?:办|做|处理|应对|补救|解决|调整|重新分配|安排|替换|换货|改选|改配)"
    r"(?:呢|好|才好|比较好|合适|更合适)?"
)
_OUTAGE_CHECK = re.compile(
    r"核实|核对|确认|确定|真假|属实|查证|消息|可靠|可信|作废|撤回|是否真|真的吗|说错|报错|假设|传闻|存疑"
)
_OUTAGE_UNCERTAIN = re.compile(
    r"^(?:但|不过|可是|这条|这个消息|消息|我|我们|仓库|仓管|目前|还|尚){0,5}"
    r"(?:不确定|存疑|(?:尚未|还没|没|未|没有|待)(?:核实|确认|证实|核对)|"
    r"(?:已|已经)?(?:撤回|作废|说错|报错)|不属实|不是真的|只是假设|仅为假设)"
)


_OUTAGE_TIME = re.compile(r"^(?:目前|现在|当前|今天|今日|刚刚|刚才|刚|已经确认|已确认|仓库确认){1,3}[:：]?")
_OUTAGE_MODIFIER = re.compile(r"^(?:突然|临时|刚刚|刚才|已经|已|目前|现在|暂时|刚|也){1,4}")


# These reports rule out the previous allocation, without proving an exact count.
_DEPLETED = re.compile(
    r"(?:已经|已|暂时|目前|现在|当前)?"
    r"(?:(?:都|全部|全都|全数|全)?(?:耗尽|用尽|用完|消耗完)|(?:全部|全数|都|全)(?:售出|卖出|卖掉)"
    r"|一件(?:也|都)?(?:没剩|不剩|没有))"
    r"(?:了)?"
)


_NO_SUPPLY = re.compile(
    r"(?:这款|的?货|仓库里|仓里|的库存)?(?:现在|目前|已经|暂时|刚刚|刚|已)?"
    r"(?:(?:连)?一件(?:也|都)(?:没有|没了|发不出(?:去|来)?|拿不出来|供不上|卖不了)"
    r"|没有一件(?:能|可以)(?:发货?|卖|供货)|(?:一点)?(?:存货|库存|现货|货)(?:也|都)没(?:有)?了"
    r"|(?:全|全部|都)?被(?:买空|买光|订光)|(?:全|全部|都)被订走|供不上货|(?:没法|无法)(?:再)?发货)(?:了)?"
)


def spoken_outage_question(text):
    """Recognize the condition, leaving the follow-up to the model."""
    query = re.fullmatch(
        r"(?:请问[,，]?)?(?:如果|假如|假设|万一|要是|若|倘若)(?:商品)?([A-Za-z])"
        r"([^，,。？！?!；;]{1,24})[,，]([\u4e00-\u9fff]{2,34}[？?]?)", text)
    if not query:
        return None
    sku, condition, tail = query.groups()
    # Keep established routes and their saved prompts for standard questions.
    if re.match(r"(?:临时|突然|暂时|现在|意外)?(?:断供|断货|停供|缺货|没货|供不上)", condition):
        return None
    if not any(p.fullmatch(condition) for p in (_NO_SUPPLY, _OUT_OF_STOCK, _UNAVAILABLE, _DEPLETED)):
        return None
    if (not re.search(r"凑|填上|缺口|顶|扛|补齐|补上|够|供货|按量|完成|承担|交付|差几件|分配|"
                      r"倒贴|多贴|多搭|到手|赚|挣|花|钱|利润|券费|补贴|支出|开销|收益|落袋", tail)
            or re.search(r"退货|运费|快递|到货|几天|时间|客户|赔偿|成本|加价|涨价|打折|预算改|"
                         r"再发券|不发券|取消|换仓|追加|如果|假设|万一|销量|折扣|退款|降价|"
                         r"断供|卖光|缺货|没货|断货|售罄|停供|卖完|抢光|供不上|"
                         r"[一二两三四五六七八九十]款|改发|换券|停券|限额|佣金|税费|工资|"
                         r"再少|再减|翻倍|价格|明天|下周|到期|发票|包装费|配送费", tail)):
        return None
    return sku.upper(), tail


def _status_sentences(text, region, titles):
    boundary = r"(?<=[。；;！!？?\n])"
    if not titles:
        for sentence in re.split(boundary, text):
            yield sentence, None
        return
    # Apply the same paragraph disclaimers and pending headings as stock
    # claims. A warehouse heading survives punctuation in the following rows.
    from .claims import confirmed, notice, report_sections
    for paragraph, withdrawn in report_sections(text, 65):
        if paragraph is None:
            section, pending = region, False
            continue
        for line in paragraph.splitlines():
            label, colon, rest = line.partition("：")
            if colon and notice(label, 65):
                pending = True
            elif colon and confirmed(label, 65):
                pending, line = False, rest
            where = _STATUS_AREA.match(line)
            if where and (where[0].endswith("：") or _STATUS_TITLE.match(line, where.end())):
                section = where[1]
            if not pending and not withdrawn:
                for sentence in re.split(boundary, line):
                    yield sentence, section


def _status_holds(text, region, *, extended=False, modifiers=False, depletion=False, effects=False,
                  titles=False, actions=False, spoken=False):
    """Exclude named unavailable stock without inventing a physical count."""
    from .claims import WIDTH, notice
    # Preserve existing numerical reports. The fallback handles named status
    # statements that have no piece count, including coordinated SKU lists.
    text = remaining_stock(text, batch=True).translate(WIDTH)
    if titles:
        compact = re.sub(r"[ \t]", "", text).replace(":", "：")
        titles = bool(_STATUS_TITLE.search(compact))
        if titles:
            text = compact.replace("仓库存：", "仓：库存：")
    result = set()
    area = region
    for sentence, section in _status_sentences(text, region, titles):
        if section:
            area = section
        sentence = re.sub(r"\s+", "", sentence)
        if not sentence:
            continue
        if extended and re.match(r"(?:请问|那么|现在|那|我们|先|再)*(?:如果|假如|假设|万一|要是|假定|据说|听说)", sentence):
            area = region
            continue
        if effects and re.match(r"^(?:我|我们|有人)?(?:有人说|据传|传闻|传言|听说|据说|举例|比如|例如|假使|若)", sentence):
            area = region
            continue
        if depletion:
            # A question about tomorrow's replenishment does not cancel today's outage.
            for comma in re.finditer("[，,]", sentence):
                if _asks_about_effect(sentence[comma.end():]):
                    sentence = sentence[:comma.start()] + "。"
                    break
        if sentence.endswith(("?", "？")):
            parts = re.split("[，,]", sentence[:-1])
            if effects and len(parts) > 2 and re.fullmatch(r"(?:请|麻烦)?(?:帮我|给我)?(?:算算|算一下|看看|看一下)", parts[-1]):
                parts.pop()
            if modifiers:
                parts[-1] = re.sub(r"^(?:所以|现在|那么|接下来|接着){1,3}", "", parts[-1])
            if (not extended or len(parts) < 2
                    or not (_OUTAGE_QUESTION.match(parts[-1]) or effects and _OUTAGE_IMPACT.search(parts[-1])
                    or spoken and re.fullmatch(r"(?:该换哪款|需要换成别的吗|要换别的吗|还有替代品吗|"
                                               r"(?:其余|其他|剩下的?|余下的?|别的)(?:几款|款|商品|货)?"
                                               r"(?:还能|能|可以)?(?:顶上|补齐|顶得住|凑够|扛下来|够不够)吗?)", parts[-1])
                            or actions and _OUTAGE_ACTION.fullmatch(parts[-1]))
                    or effects and _OUTAGE_CHECK.search(parts[-1])
                    or re.search(r"核实|确认|真假|属实|查证|消息|可靠|作废|撤回|是否真", parts[-1])
                    or re.search(r"如果|假如|假设|万一|要是|可能|听说|据说", sentence)):
                area = region
                continue
            sentence = "，".join(parts[:-1]) + "。"
        items = re.split(r"(?<![A-Za-z])[,，]|[,，](?!商品|[A-Za-z])", sentence.rstrip("。；;！!"))
        # A final qualification can apply to every SKU in the list.
        uncertain = bool(_STATUS_UNCERTAIN.match(items[-1]) or titles and notice(items[-1], 65))
        for i, item in enumerate(items):
            if modifiers:
                item = _OUTAGE_TIME.sub("", item)
            where = _STATUS_AREA.match(item)
            if where:
                area = where[1]
                item = item[where.end():]
            if spoken:
                item = re.sub(r"^(?:仓库(?:刚刚|刚)?(?:说|通知|反馈)|发来消息)[:：]?", "", item)
                local = re.fullmatch(rf"({_SKU})在({_AREA})(.+)", item)
                if local and not where:
                    area, item = local[2][:2], local[1] + local[3]
            if uncertain or area != region or not item:
                continue
            if titles and not item.endswith("件"):
                # Keep counts like “复点：B库存0件” with the numeric parser.
                # A status like “复点：B已售罄” only suspends this SKU.
                title = _STATUS_TITLE.match(item)
                if title:
                    item = item[title.end():]
            if modifiers:
                item = _OUTAGE_TIME.sub("", item)
                if effects and where:
                    item = re.sub(r"^(?:确认|核实|反馈|报告)[:：]?", "", item)
                if item.startswith("确认") and item.endswith("了"):
                    item = item[2:]
            if depletion:
                item = re.sub(r"^(?:仓库)?(?:复点|盘点|清点)(?:发现|确认|后)", "", item)
            match = _STATUS_ITEMS.fullmatch(item)
            if not match:
                continue
            state = match["state"]
            if titles and not re.fullmatch(_SKU, match["items"]):
                state = re.sub(r"^(?:同时|一起)", "", state)
            if modifiers:
                state = _OUTAGE_MODIFIER.sub("", state)
            zero = match["field"] not in ("", "的") and _ZERO_STOCK.fullmatch(state)
            following = items[i + 1] if i + 1 < len(items) else ""
            if effects and _OUTAGE_UNCERTAIN.match(following):
                continue
            depleted = depletion and (
                _DEPLETED.fullmatch(state)
                or (spoken and _NO_SUPPLY.fullmatch(state))
                or (effects and match["field"] not in ("", "的") and state in ("没有了", "没了"))
                or ("库存" in match["field"] and state in ("不足", "已不足", "不够", "不够了")
                    and re.fullmatch(r"(?:已|暂时)?(?:无法|不能)(?:供货|参与|参加)(?:本次|这次)?(?:活动|促销)?", following))
            )
            if depletion and _DISCLAIMER.match(re.sub(r"^(?:之前|我|仓库|这些|实际库存|仍)+", "", following)):
                continue
            if not (zero or depleted or _UNAVAILABLE.fullmatch(state) or (extended and _OUT_OF_STOCK.fullmatch(state))):
                continue
            if i + 1 < len(items) and _STATUS_UNCERTAIN.match(items[i + 1]):
                continue
            result.update(k.removeprefix("商品").upper() for k in re.findall(_SKU, match["items"]))
        if sentence.endswith(("。", "！", "!")):
            area = region
    return result



# Keep exact counts, bounds and hypothetical statements distinct. An upper
# bound cannot establish the actual stock or resolve an earlier dispute.
_COUNT_SOURCE = r"(?:(?:本仓|仓库|仓管|仓库人员)(?:确认|反馈|核实|核对|报告)|(?:刚刚|刚|重新|已|再次)?(?:盘点|复点|清点|盘库|复核)(?:后|完|确认|结果显示|显示|发现|完毕)?)"
_SALE_REPORT = re.compile(
    rf"(?P<before>{_COUNT_SOURCE})?(?:商品)?(?P<sku>[a-zA-Z](?:\d{{5}})?)(?:的)?"
    rf"(?P<after>{_COUNT_SOURCE})?(?:目前|现在|当前)?"
    r"(?P<limit>最多|至多|不到|不足|不超过|少于|低于|不满|小于|不高于|约|大约|至少|不少于|超过|多于|仅有|只有|仅剩|只剩|仅|只)?"
    r"(?P<metric>可售库存|可售数量|可售量|可售件数|可售|能卖|可卖|现有|库存|现货)?"
    r"(?:已|已经)?(?:降至|降到|降为|变为|变成|减至|减少到|剩下|调整为|为|是|有)?"
    r"(?P<bound>最多|至多|不到|不足|不超过|少于|低于|不满|小于|不高于|约|大约|至少|不少于|超过|多于|仅有|只有|仅剩|只剩|仅|只)?"
    rf"(?:为|有)?(?P<count>{_QUANTITY})件(?P<tail>可售|可卖|能卖|左右|上下|以内|以下|以上)?(?:了)?"
)


_NON_CURRENT = re.compile(
    r"^(?:如果|假如|假定|假设|假使|万一|若是|要是|预计|预测|明天|此前|先前|昨日|昨天|原计划|不是说|并非|并不是)"
)
_DISCLAIMER = re.compile(
    r"^(?:这条消息|这条数据|这条|这个数字|这次|消息|数据|数字|以上|上述|刚才|刚刚|我刚才|数量|库存)*"
    r"(?:仅为假设|只是假设|是假设|已?撤回|已?作废|说错了?|报错了?|写错了?|尚?未(?:确认|核实)|待核实|不属实|不是真的|还没确认|是否属实|是真的吗)"
)


def _usable_recounts(text, region):
    """A warehouse's usable total need not be available for sale."""
    if "可用" not in text:
        return set()
    from .claims import WIDTH
    waiting = set()
    area = region
    for sentence in re.split(r"(?<=[。；;！!？?\n])", text.translate(WIDTH)):
        sentence = re.sub(r"[ \t]", "", sentence)
        if not sentence:
            continue
        clauses = re.split("[，,、]", sentence.rstrip("。；;！!\n"))
        uncertain = (sentence.endswith(("?", "？")) or
                     any(_NON_CURRENT.match(c) or _DISCLAIMER.match(c) or _STATUS_UNCERTAIN.match(c)
                         or _WITHDRAWN_TAIL.fullmatch(c) for c in clauses))
        header = ""
        for clause in clauses:
            where = _STATUS_AREA.match(clause)
            if where:
                area, header = where[1], ""
                clause = clause[where.end():]
            if uncertain or area != region:
                continue
            if re.fullmatch(rf"{_COUNT_SOURCE}|{_SKU}{_COUNT_SOURCE}", clause):
                header = clause
                continue
            raw, header = header + clause, ""
            if "可用" not in raw:
                continue
            # Reuse the count grammar only to locate the SKU. Do not rewrite the
            # claim, record a count, or allow this message to clear a dispute.
            measurement = re.sub(r"(?:后确认|实际|确认)?可用", "可售", raw)
            match = _SALE_REPORT.fullmatch(measurement)
            if match and (match["before"] or match["after"]):
                waiting.add(match["sku"].upper())
        if sentence.endswith(("。", "！", "!", "？", "?", "\n")):
            area = region
    return waiting


def sale_reports(text, region, *, contextual=False):
    from .claims import WIDTH
    # Join a separated subject only when one named product immediately
    # follows the recount verb and the next clause states its own availability.
    text = re.sub(
        rf"(^|[。；;！!\n])([ \t]*(?:{_AREA})?[ \t]*)(?:仓库|仓管)?(?:刚刚|刚|已|重新)?"
        rf"(?:盘点|复点|清点|盘库)(?:了|完|过)?[ \t]*({_SKU})[ \t]*[，,：:][ \t]*"
        r"(?:目前|现在|当前)?(?=(?:仅|只|最多|至多|不足|不超过|约)?可售)",
        r"\1\2\3复点后", text)
    parts = re.split(r"([，,；;。！？!?\n])", text)
    area, header, holds = region, "", set()
    for i in range(0, len(parts), 2):
        if i and parts[i-1] in "。！？!?\n":
            area = region
        raw = re.sub(r"[ \t]", "", parts[i].translate(WIDTH))
        prefix = re.match(r"(华东|华南|华中|华北|东北|西北|西南)(?:仓库|仓)?[：:]?", raw)
        if prefix:
            area = prefix[1]
            raw = raw[prefix.end():]
            header = ""
        previous, header = header, ""
        if area != region or (i+1 < len(parts) and parts[i+1] in "？?"):
            continue
        if re.fullmatch(_COUNT_SOURCE, raw) and i+1 < len(parts) and parts[i+1] in ",，":
            header = raw
            continue
        if contextual:
            # A question about C must not suppress a stock alert on B.
            prior = parts[i-2].strip() if i and parts[i-1] in "，," else ""
            following = parts[i+2].strip() if i+2 < len(parts) and parts[i+1] in "，," else ""
            if _NON_CURRENT.match(prior) or _DISCLAIMER.match(following):
                continue
        match = _SALE_REPORT.fullmatch(raw)
        if not match or not (match["metric"] or match["tail"] in ("能卖", "可售", "可卖")):
            continue
        source = match["before"] or match["after"] or previous
        sku = match["sku"].upper()
        if not source and not (match["metric"] or "").startswith("可售"):
            continue
        # Lower bounds alone cannot contradict the current allocation.
        if (match["bound"] or match["limit"]) in ("至少", "不少于", "超过", "多于") or match["tail"] == "以上":
            continue
        if (any(word and word not in ("仅有","只有","只剩","仅剩","仅","只")
                for word in (match["limit"], match["bound"])) or
                match["tail"] in ("左右","上下","以下","以内","以上")):
            # Do not turn a question, a forecast or a retracted number into a hold.
            if contextual or not re.search(r"假如|假设|如果|若|预计|预测|撤回|作废|[?？]|是否", text):
                holds.add(sku)
            continue
        if not source:
            continue
        # Reuse the usual parser, including its regional, tentative and
        # multi-clause checks. A warehouse message alone is not a recount.
        if match["metric"] in ("库存", "现货") and not (match["tail"] or match["limit"] or match["bound"]):
            continue
        if not (source.startswith(("仓库", "仓管", "本仓")) or match["limit"] or match["bound"] or match["tail"]
                or re.search("降|减至|减少到|变为|变成|调整为|现有|数量|件数", raw)):
            continue
        if source == previous:
            parts[i] = sku + "可售" + match["count"] + "件"
        else:
            intro = "复点后可售" if re.search("盘点|复点|复核|盘库|清点", source) else "只剩"
            parts[i] = (prefix[0] if prefix else "") + sku + intro + match["count"] + "件"
    return "".join(parts), holds


def unresolved_recounts(text, unclear, *, contextual=False, region=None):
    """Quarantine, never infer, a named recount the parser could not use."""
    from .claims import WIDTH
    if not unclear:
        return set()
    waiting = {row["pending_sku"] for row in unclear if row.get("pending_sku")}
    def items(raw):
        return {s.upper() for s in re.findall(r"(?<![A-Za-z0-9])([a-zA-Z](?:\d{5})?)(?![A-Za-z0-9])",
                                              raw.translate(WIDTH))}
    # A current physical inventory update can be unresolved even when the
    # original parser failed to bind its warehouse or product. Only hold SKUs
    # in this warehouse. Never treat examples or ordinary questions as counts.
    if region and unclear:
        raw = re.sub(r"\s+", "", text.translate(WIDTH))
        local = not re.search("华东|华南", raw) or set(re.findall("华东|华南", raw)) == {region}
        current = re.search(r"复点|盘点|实盘|盘库|清点|盘了|点过|刚核对|重新核实", raw)
        if (local and current and re.search(r"可售|可卖|库存|剩余|只剩|还剩", raw)
                and re.search(_QUANTITY + "件", raw)
                and not re.search(r"假设|假如|如果|要是|是否|吗|例如|举例|预计|可能|昨天|明天|到货|"
                                  r"模拟|听说|作废|撤回|取消|不属实|尚未|未确认|未核实|[?？]", raw)):
            for row in unclear:
                # Qualifiers and retractions have their own per-SKU handlers.
                if row["reason"] not in ("请明确单一活动地区", "请说明这次盘点对应的商品"):
                    continue
                if not re.search(r"可售|可卖|库存|剩余|只剩|还剩", row["text"]):
                    continue
                names = items(row["text"])
                if not names and len(items(raw)) == 1:
                    names = items(raw)
                waiting.update(names)
    if not re.search(r"复点|盘点|盘库|清点|仓库确认|仓库核实|仓库反馈", text):
        return waiting
    for row in unclear:
        part = row["text"]
        if contextual and (_NON_CURRENT.match(part.strip()) or _DISCLAIMER.match(part.strip())):
            continue
        if (not row["reason"].startswith("无法确认可售数量") or not re.search(r"可售|库存", part)
                or not re.search(_QUANTITY + r"\s*件", part)
                or re.search(r"不少于|至少|以上|不低于|超过了|预计|明天|昨日|昨天|到货|假如|如果|假设|撤回|作废|尚未核实|未确认|[？?]", part)):
            continue
        named = items(part) or items(text)
        if len(named) == 1:
            waiting.update(named)
    return waiting


# A trailing action question or a delivery schedule cannot qualify an earlier
# recount. Match the whole clause: never discard another SKU, a number, a
# correction or a condition such as "明天补货后才能卖".
_RESTOCK_DATE = (
    r"(?:供应商|仓库|厂家)?(?:预计|估计|计划|最早|要到)?"
    r"(?:明天|明日|后天|今晚|下周|(?:下|本)?(?:周|星期)[一二三四五六日天])"
    r"(?:上午|下午|晚上)?(?:才会|才能|才可以|才|会|能|可以)?(?:再)?"
)
_RESTOCK_TIME = re.compile(_RESTOCK_DATE + r"补货")
_RESTOCK_PLAN = re.compile(
    _RESTOCK_DATE + rf"(?:恢复(?:供货|供应|发货|销售|正常)?|(?:补货|到货|到仓|入库)(?:{_QUANTITY}件)?)"
)
_ACTION_QUESTION = re.compile(
    r"(?:请问|那么|那|这次|现在|接下来|活动|这|我们|原方案|是否|还有|还|应该|是不是){0,6}"
    r"(?:需要|需不需要|应该|要不要|要|得|必须|该|可以|可不可以|能否|能不能|能|如何|怎么|会|会不会|一定得)?"
    r"(?:暂停|停止|提交|发布|继续|重新分配|重新计算|调整|换方案|换商品|改成哪(?:个|款)商品|"
    r"怎么办|影响(?:提交|发布|利润|活动)|别的选择)"
    r"(?:提交|发布|促销|活动|当前方案|方案|销售|一下|好)?(?:吗|呢|么)?"
)


_SUPPLY_QUESTION = re.compile(
    rf"(?:那么|现在|请问|那|这|还|的|活动|本次|原|方案|库存|数量|限量|{_QUANTITY}件){{0,6}}"
    rf"(?:够不够|够不够用|够用|够|足够|是否足够|能否满足|还能不能卖|能不能卖|能卖|还(?:可以|能)卖|还能提交|能否提交|能提交)"
    rf"(?:{_QUANTITY}件|用|提交|活动限量|活动要求)?(?:吗|呢|么)?")


def _separate_delivery(text, region):
    """Keep today's shortage separate from a dated delivery, including in lists."""
    if not re.search(r"恢复|补货|到货|到仓|入库", text):
        return text
    parts = re.split(r"([，,。；;！!？?\n])", text)
    changed = False
    for i in range(2, len(parts), 2):
        if parts[i-1] not in "，," or (i+1 < len(parts) and parts[i+1] in "？?"):
            continue
        schedule = re.sub(r"\s+", "", parts[i])
        if not _RESTOCK_PLAN.fullmatch(schedule):
            continue
        now = re.sub(r"\s+", "", parts[i-2])
        # "复点205件，预计明天到货" might describe the same shipment.
        # Only separate the schedule from an explicit shortage or outage.
        shortage = re.search(r"只剩|仅剩|还剩|剩余|只有|仅有", now)
        if shortage or (re.search(_COUNT, now) and _COUNT_SENTENCE.fullmatch(now)):
            context = now if i == 2 or re.search(_SKU, now) else parts[i-4] + now
            if re.search(_COUNT, context) and re.search(r"到货|入库|到仓", schedule):
                continue
        elif not (_EMPTY_ITEM.fullmatch(now) or _status_holds(
                now, region, extended=True, modifiers=True, depletion=True, effects=True)):
            continue
        parts[i-1] = parts[i] = ""
        changed = True
    return remaining_stock("".join(parts), batch=True) if changed else text


def _stock_prefix(text, region, *, supply=False):
    """Isolate facts for the stock parser only. The original message stays on record."""
    body = text.rstrip("。；;！!？? \t\r\n")
    parts = re.split(r"([，,。；;！!\n])", body)
    if len(parts) < 3:
        return text
    last = re.sub(r"\s+", "", parts[-1])
    if (_ACTION_QUESTION.fullmatch(last) or supply and _SUPPLY_QUESTION.fullmatch(last)) and (
            text.rstrip().endswith(("？", "?")) or last.endswith(("吗", "呢", "么"))):
        parts = parts[:-2]
    if len(parts) >= 3 and _RESTOCK_TIME.fullmatch(re.sub(r"\s+", "", parts[-1])):
        parts = parts[:-2]
    prefix = "".join(parts)
    if prefix == body:
        return text
    normalized = remaining_stock(prefix, batch=True)
    if (normalized != prefix or re.search(r"库存|复点|盘点|可售|余量|剩", prefix)
            or _status_holds(prefix, region, extended=True, modifiers=True, depletion=True)):
        return normalized
    return text


_COUNT_CHANGE = re.compile(
    rf"(?:后来|接着|之后|随后|后面|复点后|盘点后|刚才|刚刚|刚|又|还|已|已经|新|其中|有|被|订单|其他订单|另外|新增|再|多){{0,8}}"
    rf"(?:(?:售出|售|卖出(?:去)?|卖掉|卖|订走|预订|出库|锁单|锁定|锁|占用|预留|扣掉|扣减|冻结|下单|发走|报损)(?:了)?"
    rf"(?P<after>{_QUANTITY})件|(?P<before>{_QUANTITY})件"
    rf"(?:又|刚|已|已经|被|其他订单|订单|刚刚)*(?:卖出(?:去)?|卖掉|售出|预订|订走|出库|锁单|锁定|占用|预留|冻结|下单|报损)(?:了)?)")
_WITHDRAWN_TAIL = re.compile(
    r"(?:我|我们)?(?:这次|刚才|本次|刚刚|上面|之前|前面|这个|该)?(?:的)?(?:盘点|复点|清点|库存|可售|报|数|点|计算|算)?"
    r"(?:的)?(?:数据|结果|件数|数值|数字|数量|数|记录|信息)?"
    r"(?:有误|不对|不准确|不准|作废|无效|算错|报错|记错|点错|数错|错|错了|有问题|不可信|不算数|错误)(?:了)?")
_RECOUNT_AREA = re.compile(
    r"(?:这|那|指|说|这是指|这个|这批|刚才|上述|上面|这里|前面|该|数据|数量|库存|复点|盘点|说的|指的|报的|的|其实|是|来自|属于)*"
    r"(华东|华南|华北|华中|东北|西南|西北)(?:仓库|仓)?(?:的)?(?:数据|数量|库存|结果|记录|数字|盘点结果|复点结果)?")
_AFTER_COUNT = re.compile(
    rf"(?P<subject>[^、，,。；;！!？?\n（）()]{{1,65}}?)(?P<qty>{_QUANTITY})\s*件(?:了)?\s*"
    r"(?=[，,。；;（(]\s*(?P<tail>[^，,。；;！!？?\n（）()]+)(?=[，,。；;！!）)\n]|$))")


# A number described as a total for several warehouses cannot release a
# regional stock hold. An independently stated second total has its own scope.
_MULTI_WAREHOUSE = re.compile(
    r"(?:华东|华南)(?:仓库|仓|地区|区)?(?:与|和|及|加上?|、|[+＋&/]|以及)?(?:华东|华南)(?:仓库|仓|地区|区)?"
    r"|(?:两|二|2|三|3|多个|所有|全部|全|各|不同|多|跨)(?:个|座|地的?)?仓(?:库)?"
    r"|(?:全国|两地|双仓|两区|跨区|多地)(?=合计|总计|汇总|合并|总数|总库存|库存|的总|一共|加在一起)")


def _aggregate_scope(note, qty, sku, region):
    from .speech import cn
    if re.search(r"并非|不是|不含|不包括|不算|不计|不包含|没算|如果|假如|假设|预计|计划|比如|例如", note):
        return False
    prefix = re.sub(r"^(?:这(?:个|批|次)?|上述|上面|刚才|说的|指的|数字|数量|数据|库存|件数|结果|其实|指|是|为|的|算的|按)+", "", note)
    prefix = re.sub(rf"^(?:商品)?{re.escape(sku)}(?:的)?", "", prefix, flags=re.I)
    other = "华南" if region == "华东" else "华东"
    if re.match(rf"(?:其中)?(?:(?:已|还)?(?:含有?|包括|包含|算上|加上)(?:了)?(?:来自)?{other}"
                rf"|{other}(?:地区|仓库|仓)?(?:的库存)?(?:占|在内|也算在内))", prefix):
        return True
    match = _MULTI_WAREHOUSE.match(prefix)
    if not match:
        return False
    rest = prefix[match.end():]
    if re.search(r"[A-Za-z]|另有|另计|还有|分别还有|分别另有", rest):
        return False
    total = re.search(rf"({_QUANTITY})件", rest)
    if total and cn(total[1]) != cn(qty) and not re.search(r"分别|其中|包含|各有|占", rest):
        return False
    return True


_ACCOUNTED = re.compile(
    rf"(?:其中|这里面|这批|这个数|数量|余量|以上)?(?:已|已经)(?:扣除|扣掉|减去|扣减|扣去|减掉|剔除)(?:了)?"
    rf"(?:(?:刚才|刚刚|刚|已|已经)?(?:售出|卖出|卖掉|出库|预留|冻结|锁定|占用|报损)(?:的)?{_QUANTITY}件"
    rf"|{_QUANTITY}件(?:已|已经)?(?:售出|卖出|卖掉|出库|预留|冻结|锁定|占用|报损))(?:的)?(?:货物|商品|库存)?")
_ACCOUNTED_CLAUSE = re.compile(
    r"(?<=件)(?:了)?\s*[，,。；;]\s*(?P<note>[^，,。；;！!？?\n]{1,55})(?=[，,。；;！!\n]|$)")


def _net_count_context(text):
    """Skip settled deductions only within a stock report, retaining later changes."""
    from .claims import WIDTH
    parts, start = [], 0
    for match in _ACCOUNTED_CLAUSE.finditer(text):
        note = re.sub(r"\s+", "", match["note"].translate(WIDTH))
        if not _ACCOUNTED.fullmatch(note):
            continue
        head = re.split(r"[，,。；;！!？?\n]", text[max(start, match.start()-75):match.start()])[-1]
        if start == match.start() or re.search(r"盘点|复点|清点|可售|库存|只剩|剩余|还剩|盘库", head):
            parts.append(text[start:match.start()])
            start = match.end()
    return "".join(parts) + text[start:]


_STOCK_CONTINUATION = re.compile(
    r"[，,。；;]\s*(?P<tail>[^，,。；;！!？?\n（）()]+)(?=[，,。；;！!）)\n]|$)")


# A later transaction can invalidate a correct recount. Keep historical
# transcripts on the original grammar and never subtract from an ambiguous base.
_MOVEMENT = re.compile(
    rf"(?:后来|接着|之后|随后|后面|复点后|盘点后|刚才|刚刚|刚|又|还|已|已经|新|其中|有|被|订单|其他订单|另外|新增|再|多|现|现在|目前|现已|今天|这批){{0,10}}"
    rf"(?:(?:成交|售出|已售|已卖|卖出|卖掉|卖|订走|预订|出库|锁单|锁定|锁|占用|预留|扣减|冻结|下单|发走|发货|报损)(?:了)?"
    rf"(?P<after>{_QUANTITY})件|(?P<before>{_QUANTITY})件"
    rf"(?:又|刚|已|已经|被|其他订单|订单|刚刚)*(?:成交|卖出(?:去)?|卖掉|卖了|已卖|售出|已售|预订|订走|出库|锁单|锁定|占用|预留|冻结|下单|发货|报损)(?:了)?)"
    r"(?:库存|商品|货)?")
_STOCK_EFFECT = re.compile(
    r"已售|已卖|售出|成交|卖了|卖出|卖掉|订走|预订|预定|出库|锁单|锁定|占用|冻结|下单|发走|已发货|报损|扣减|扣掉|"
    r"(?:只能|只让|只允许|最多能|最多可|仅能)(?:再)?(?:发|卖|售|供|上架)|(?:目前|现在|当前)的实际可售量")
_OTHER_CONTEXT = re.compile(
    r"[A-Za-z]|华东|华南|华北|华中|东北|西南|西北|别的|其他商品|假如|如果|假设|预计|计划|"
    r"昨日|昨天|明天|下周|是否|吗|尚未|没有|并未|未发生|没卖|扣除|扣完|扣去|已扣|已减去|之前|此前")


def _movement(note, sku, enabled):
    exact = _COUNT_CHANGE.fullmatch(note)
    if exact or not enabled:
        return exact
    return _MOVEMENT.fullmatch(re.sub(rf"^(?:商品)?{re.escape(sku)}", "", note, flags=re.I))


def _unresolved_movement(note, sku):
    note = re.sub(rf"^(?:商品)?{re.escape(sku)}", "", note, flags=re.I)
    return (not _OTHER_CONTEXT.search(note) and _STOCK_EFFECT.search(note)
            and (re.search(rf"{_QUANTITY}件", note) or re.search(r"刚|随后|又|新增", note)))


def transaction_followup(text, region, history):
    """A separate transaction updates no balance until the warehouse confirms it."""
    from .claims import WIDTH
    from .speech import cn
    text = re.sub(r"\s+", "", text.translate(WIDTH)).rstrip("。！!")
    match = re.fullmatch(r"(?:(华东|华南)(?:仓库|仓)?)?(?:商品)?([A-Ea-e])?(.+)", text)
    if not match or (match[1] and match[1] != region):
        return set()
    action = _MOVEMENT.fullmatch(match[3])
    if not action or not cn(action["before"] or action["after"]):
        return set()
    if not re.search(r"刚|已|又|新增|了|被|成交|售出|卖出|卖掉|订走|出库|报损", match[3]):
        return set()
    if match[2]:
        return {match[2].upper()}
    # Resolve an omitted SKU only from the immediately preceding stock report.
    for record in reversed(history):
        kind, data = record["kind"], record["data"]
        if kind == "event":
            prior = data.get("stock_reports", [])
        elif kind == "input":
            if data.get("kind") != "message":
                break
            prior = [{"sku": k, "region": region} for k in re.findall(
                r"(?<![A-Za-z])([A-E])(?![A-Za-z])", data["value"].translate(WIDTH).upper())]
            if not re.search(r"复点|盘点|库存|可售|只剩", data["value"]) or any(
                    name != region for name in re.findall(r"华东|华南", data["value"])):
                break
        else:
            continue
        if len(prior) == 1 and prior[0]["region"] == region:
            return {prior[0]["sku"]}
        break
    return set()


def _later_stock_change(text, note, end, region, qty, sku, movements):
    """Follow a balance through confirmations, but never through a new subject."""
    from .claims import WIDTH
    while True:
        if (_movement(note, sku, movements) or _WITHDRAWN_TAIL.fullmatch(note)
                or (movements and _unresolved_movement(note, sku))
                or _aggregate_scope(note, qty, sku, region)):
            return note, end
        label = _RECOUNT_AREA.fullmatch(note)
        if label:
            if label[1] != region:
                return None
        elif not re.fullmatch(rf"已(?:经)?(?:扣除|减去|扣掉)(?:了)?{_QUANTITY}件", note):
            if re.search(r"[A-Za-z0-9]|件|仓|华东|华南|区域|地区|其他|别的|另外的|商品|订单|门店|线下|线上|平台|"
                         r"预计|计划|假设|假如|如果|昨天|昨日|是否|明天|下周|听说|据说|"
                         r"核实中|还没|未|尚|有误|不准|撤|作废|失效|不对|不确定|无法|"
                         r"利润|价格|优惠|券|限量|活动|预算|需求", note):
                return None
        follow = _STOCK_CONTINUATION.match(text, end)
        if not follow:
            return None
        note = re.sub(r"^(?:不过|但是|但|可是|然而)", "", re.sub(r"\s+", "", follow["tail"].translate(WIDTH)))
        end = follow.end("tail")


def _recount_tail(text, region, *, regional=False, net=False, continued=False, movements=False):
    """Bind a follow-up to one stock count. Never compute a new balance from a sale."""
    from .claims import WIDTH
    from .speech import cn
    if net:
        text = _net_count_context(text)
    waiting = set()

    def scope(match):
        tail_end = match.end("tail")
        head = re.sub(r"\s+", "", match["subject"].translate(WIDTH))
        skus = re.findall(r"(?<![A-Za-z0-9])([A-Za-z](?:\d{5})?)(?![A-Za-z0-9])", head)
        if (len(skus) != 1 or not re.search(r"盘点|复点|清点|可售|库存|只剩|剩余|还剩|盘库", head)
                or re.search(r"预计|计划|假设|假如|如果|昨天|昨日|是否|明天|下周|听说|据说|限量", head)):
            return None
        sku = skus[0].upper()
        note = re.sub(r"^(?:不过|但是|但|可是|然而)", "", re.sub(r"\s+", "", match["tail"].translate(WIDTH)))
        earlier = re.split(r"[。！？!?]", text[:match.start()])[-1]
        areas = re.findall(r"华东|华南|华北|华中|东北|西南|西北", earlier + head)
        area = areas[-1] if areas else region
        label = _RECOUNT_AREA.fullmatch(note)
        if label:
            if label[1] != region or area != region:
                return (f"{label[1]}仓商品{sku}库存{match['qty']}件" if not areas else "仓库归属待核实"), tail_end
            if not continued:
                return None
        if area != region:
            return None
        if continued:
            later = _later_stock_change(text, note, tail_end, region, match["qty"].translate(WIDTH), sku, movements)
            if later:
                note, tail_end = later
        aggregate = regional and _aggregate_scope(note, match["qty"].translate(WIDTH), sku, region)
        change = _movement(note, sku, movements)
        if change:
            # Preserve the existing itemised breakdown and warehouse scope.
            if (tail_end == match.end("tail") and _SUBTOTAL.fullmatch(note)
                    and not re.search(r"又|刚|卖|售出|出库|下单", note)):
                return None
            amount = cn(change["before"] or change["after"])
            if amount == 0:
                return None
            # Keep a separately stated, consistent final net count. If the figures
            # conflict, require a fresh check instead of accepting the first one.
            after = re.match(r"[，,；;。]\s*([^，,。；;！!？?\n]+)(?=[，,。；;！!\n]|$)", text[tail_end:])
            net = _REMAINDER.fullmatch(re.sub(r"\s+", "", after[1].translate(WIDTH))) if after else None
            initial = cn(match["qty"].translate(WIDTH))
            if net and amount is not None and initial is not None and cn(net[1]) == initial - amount:
                stop = tail_end + after.end()
                follow = _STOCK_CONTINUATION.match(text, stop) if movements else None
                if not follow or not _later_stock_change(
                        text, re.sub(r"\s+", "", follow["tail"].translate(WIDTH)),
                        follow.end("tail"), area, net[1], sku, movements):
                    return f"{area}仓商品{sku}复点后可售{net[1]}件", stop
        elif not aggregate and not (movements and _unresolved_movement(note, sku)) and not ((_WITHDRAWN_TAIL.fullmatch(note) and not _INVALID_COUNT.fullmatch(note)
                   and not _CANCEL.fullmatch(note))
                  or re.fullmatch(r"(?:还|另)?有?[0-9一二两三四五六七八九十百千]+件(?:还|尚)?(?:没|未|没有)(?:扣除|扣减|扣掉|扣去|扣)", note)
                  or re.fullmatch(
                r"(?:还|尚|仍)?(?:没|未|没有|需|需要|要|待)(?:再)?(?:扣除|扣减|扣掉|扣去|扣)"
                r"(?:已|被|订单|其他|已锁|锁定|冻结|占用|预留|售出|卖出|在途|报损|安全库存|量|的|件|[0-9一二两三四五六七八九十百千])+", note)):
            return None
        waiting.add(sku)
        # Keep a warehouse heading attached to the remaining products.
        header = re.match(r"^(?:(?:华东|华南)(?:仓库|仓)?)?(?:盘点|复点|清点)(?:后|结果)?[:：]", head)
        if header and re.match(r"[，,]\s*(?:商品)?[a-zA-ZＡ-Ｚａ-ｚ]", text[tail_end:]):
            return f"{header[0]}{sku}未核实。{header[0]}", tail_end + 1
        return f"{area}仓商品{sku}库存待核实", tail_end

    # Peek at the next clause. It can itself start an unrelated recount.
    chunks, end = [], 0
    for match in _AFTER_COUNT.finditer(text):
        if match.start() < end:
            continue
        replacement = scope(match)
        if replacement:
            value, stop = replacement
            chunks.extend((text[end:match.start()], value))
            end = stop
    return "".join(chunks) + text[end:], waiting


_COUNT_TIME = r"(?:今天|今日|刚才|刚刚|刚|最新|本次|这次)?"
_COUNT_ACTION = r"(?:重新|再次)?(?:实盘|盘点|清点|复点|盘库)(?:完毕|完成|完|结果|确认)?(?:后)?"
_COUNT_LEAD = re.compile(rf"(?P<area>{_AREA})?(?:仓库)?{_COUNT_TIME}{_COUNT_ACTION}")
_COUNT_ITEM = re.compile(
    rf"(?P<area>{_AREA})?(?P<sku>{_SKU})(?:的)?"
    rf"(?P<checked>(?:仓库|库存)?{_COUNT_TIME}{_COUNT_ACTION})?"
    rf"(?P<label>账面库存|账面|总库存|实际库存|现货|实际可售|可售库存|可售量|"
    rf"(?:库存|可售)?(?:只剩下?|剩余|还剩下?|仅剩|只有|还有|剩)|库存|可售|有)?"
    rf"(?:为|是|有|:|：)?(?P<n>{_QUANTITY})件(?:了)?")
_DEDUCTION_NOTE = re.compile(
    rf"(?:其中)?(?:扣除|扣掉|减去|减掉|扣减|剔除)(?:了)?"
    rf"(?:(?:已经|已|刚刚|刚|被|订单|刚刚被|其他订单){{0,3}}"
    rf"(?:锁定|预留|冻结|占用|售出|卖出|报损)的?({_QUANTITY})件|"
    rf"({_QUANTITY})件(?:已|已经|被|其他订单|订单){{0,3}}(?:(?:锁定|预留|冻结|占用|售出|卖出|报损)(?:的库存|库存|量)?)?)"
    r"(?:后|之后)?")
_NET_NOTE = re.compile(
    rf"(?P<area>{_AREA})?(?P<sku>{_SKU})?(?:的)?(?:实际|最终|现在|目前|当前|净)?"
    rf"(?:可售库存|可售量|可售数量|可售|可卖|只剩下?|还剩|剩余|只能发|能卖)"
    rf"(?:为|是|有|只有|只剩|还剩|只剩下|仅剩)?(?P<n>{_QUANTITY})件(?:了)?")


def _count_fields(line):
    """A comma at either side of a deduction is optional."""
    from .claims import WIDTH
    parts = []
    fields = []
    for raw in re.split(r"[，,]", line):
        field = re.sub(r"[ \t]", "", raw.translate(WIDTH))
        item = _COUNT_ITEM.match(field)
        end = item.end() if item else 0
        note = _DEDUCTION_NOTE.match(field, end)
        if note and (note.end() == len(field) or _NET_NOTE.fullmatch(field[note.end():])):
            pieces = [piece for piece in (field[:end], note[0], field[note.end():]) if piece]
            if len(pieces) > 1:
                parts.extend(pieces)
                fields.extend(pieces)
                continue
        parts.append(raw)
        fields.append(field)
    return parts, fields


def bind_count_context(text, region):
    """Bind a current warehouse report to an adjacent deduction and stated balance."""
    from .speech import cn
    if "件" not in text or not re.search(r"盘点|复点|清点|实盘|盘库|锁定|预留|冻结|占用|扣除|减去|减掉|扣掉|扣减|剔除|报损", text):
        return text, set()
    waiting = set()
    lines = re.split(r"([。！!？?\n])", text)
    for pos in range(0, len(lines), 2):
        line = lines[pos]
        if (pos + 1 < len(lines) and lines[pos+1] in "？?" or
                re.search(r"如果|假设|假如|万一|举例|比如|例如|预计|预测|计划|明天|上周|昨天|昨日|之前|上次|"
                          r"说错|作废|撤回|不属实|未确认|不确定|待核实|未核实|是否|吗$|呢$|(?<=\d)\s+\d", line.strip())):
            continue
        if "；" in line or ";" in line:
            clauses = re.split(r"([；;])", line)
            for j in range(0, len(clauses), 2):
                clauses[j], more = bind_count_context(clauses[j], region)
                waiting.update(more)
            lines[pos] = "".join(clauses)
            continue
        parts, fields = _count_fields(line)
        changed = False
        for i, part in enumerate(fields):
            item = _COUNT_ITEM.fullmatch(part)
            if not item or not parts[i]:
                continue
            lead = _COUNT_LEAD.fullmatch(fields[0]) if i == 1 else None
            area = item["area"] or (lead and lead["area"]) or ""
            if area and area[:2] != region or lead and lead["area"] and lead["area"][:2] != region:
                continue
            if not area and any(re.search(r"华东|华南|华北|华中|西南|西北|东北|仓库", x) for x in fields[:i] if not _COUNT_LEAD.fullmatch(x)):
                continue
            checked = bool(lead or item["checked"])
            if not checked and not item["label"]:
                continue
            sku = item["sku"].removeprefix("商品").upper()
            qty = item["n"]
            next_part = fields[i+1] if i+1 < len(fields) else ""
            deduction = _DEDUCTION_NOTE.fullmatch(next_part)
            if deduction:
                balance = _NET_NOTE.fullmatch(fields[i+2]) if i+2 < len(fields) else None
                if balance and ((balance["area"] and balance["area"][:2] != region)
                                or (balance["sku"] and balance["sku"].removeprefix("商品").upper() != sku)):
                    balance = None
                amount = deduction[1] or deduction[2]
                gross, delta, net = cn(qty), cn(amount), cn(balance["n"]) if balance else None
                if balance and None not in (gross, delta, net) and net + delta == gross:
                    qty = balance["n"]
                else:
                    waiting.add(sku)
                    qty = None
                parts[i+1] = ""
                if balance:
                    parts[i+2] = ""
            elif lead:
                # Preserve a shared header for all the products and any saleable subset.
                parts[0] = (area[:2] + "仓" if area else "仓库") + "盘点"
                parts[i] = sku + ("库存" if "库存" in part else "可售") + qty + "件"
                changed = True
                continue
            elif not (item["checked"] and re.search(r"实盘|仓库|刚|今天|今日|本次|这次|最新|完|只剩|还有|还剩|仅剩", part)):
                continue
            if lead:
                parts[0] = ""
            label = "复点后可售" if checked else "实际可售"
            parts[i] = area + sku + (f"{label}{qty}件" if qty else "库存待核实")
            changed = True
        if changed:
            lines[pos] = "，".join(p for p in parts if p)
    return "".join(lines), waiting


_CONFIRM = r"(?:(?:已经|经|已|现)?确认)?"
_CONFIRMED_COUNT = re.compile(
    rf"(?:(?P<area>{_AREA})(?:的)?)?"
    rf"(?:{_COUNT}[，,：:]?{_CONFIRM}(?P<after>{_SKU})(?:的)?{_CONFIRM}"
    rf"|(?P<before>{_SKU})(?:的)?{_COUNT}[，,：:]?{_CONFIRM})"
    rf"(?:当前|实际)?(?:可售库存|可售量|可售)(?:为|是|有)?(?P<count>{_QUANTITY})件[。！!]?"
)


def confirmed_count(text):
    """Attach the warehouse and count to a single, explicit recount result."""
    # Never delete intervening qualifiers, other claims, questions or quantities.
    # A list or a correction belongs to the regular contextual parser.
    if "确认" not in text or "可售" not in text or "\n" in text.strip():
        return text
    m = _CONFIRMED_COUNT.fullmatch(re.sub(r"[ \t]+", "", text.strip()))
    if not m:
        return text
    return f"{m['area'] or ''}{m['before'] or m['after']}复点确认可售{m['count']}件"


def movement_words(text):
    """Expand short past-tense movements before checking their quantity and scope."""
    return re.sub(rf"(?<=又)(?:出了?|发了)(?=\s*{_QUANTITY}\s*件)", "出库了", text)


def report_words(text):
    """Accept whole warehouse statements, keeping original text in the event."""
    from .speech import cn
    from .claims import WIDTH
    text = movement_words(text)
    if not re.search(r"盘点|清点|复点|盘完|仓|实盘", text):
        return text
    compact = re.sub(r"[ \t]+", "", text.translate(WIDTH)).strip().rstrip("。！!")
    compact = re.sub(rf"^(?:{_COUNT}|刚盘完)[，,：:]({_AREA})", r"\1复点，", compact)
    compact = re.sub(r"^(?:刚刚?|刚才)?收到仓库(?:通知|消息|反馈)[，,：:]", "仓库反馈，", compact)
    compact = re.sub(r"[，,。；;](?:请|麻烦)?(?:重新分配|重算一下|重算|调整方案|别再卖超了|请核对)$", "", compact)
    sku = r"(?:商品)?([A-Ea-e])(?:这款|款)?"
    scoped = re.fullmatch(rf"({_AREA})(?:刚刚?|已)?(?:确认|核实|反馈)[，,：:]?({sku}(?:只剩|还剩|可售)"
                          rf"{_QUANTITY}件(?:[，,]先(?:按)?{_QUANTITY}件卖吧|[，,]先卖{_QUANTITY}件吧)?)", compact)
    if scoped:
        return scoped[1] + scoped[2]
    head = r"(?P<area>华东|华南)?(?:仓库|仓)?(?:仓管|仓库)?(?:刚刚|刚)?(?:反馈|核实|确认|说)?"
    # Only explicit itemised totals may use the subtotal validator.
    total = re.fullmatch(head + rf"(?:{_COUNT}[，,：:]?)?{sku}库存(?:为|有)?({_QUANTITY})件"
                         rf"[，,]已锁(?:定)?({_QUANTITY})件[，,]实际可售(?:为)?({_QUANTITY})件", compact)
    if total:
        area, name, gross, locked, net = total.groups()
        return (f"{area or ''}商品{name}库存{gross}件，扣除已锁定的{locked}件后，实际可售{net}件")
    # A book count, expected delivery or prior day is never the latest saleable figure.
    lead = re.fullmatch(rf"(?:仓管|仓库)(?:刚|已)?(?:核实|确认|反馈)[，,]({_AREA}){sku}可售({_QUANTITY})件"
                        rf"[，,]另有{_QUANTITY}件(?:下周|明天|明日|预计明天)入库", compact)
    if lead:
        return f"{lead[1]}商品{lead[2]}只剩{lead[3]}件"
    corrected = re.fullmatch(head + rf"[，,]?(?:{_COUNT}[，,]?)?{sku}(?:剩|还剩|只剩|可售)"
                             rf"({_QUANTITY})件[，,]?不是{_QUANTITY}件", compact)
    if corrected:
        return f"{corrected['area'] or ''}商品{corrected[2]}只剩{corrected[3]}件"
    changed = re.fullmatch(head + rf"[，,]?(?:{_COUNT}[，,：:]?)?{sku}(?:(?:账面有|昨天有|昨日有){_QUANTITY}件[，,](?:实盘|今天清点|今天盘点)只有"
                           rf"|可售(?:数量|量)?从{_QUANTITY}件(?:下调|减少|降|调整)到)({_QUANTITY})件", compact)
    if changed:
        area, name, available = changed.groups()
        return f"{area or ''}商品{name}只剩{available}件"
    # Require a named product on every row. A question, a different warehouse
    # or a qualified quantity falls through to the regular parser unchanged.
    header = re.match(head + rf"(?P<title>{_COUNT}|刚盘完)?[，,：:]?(?P<metric>可售)?", compact)
    if not header or not (header["title"] or header["area"] or "仓库" in header[0]):
        return text
    rows = re.split(r"[，,。；;、和及\n]", compact[header.end():])
    fields = []
    for row in rows:
        m = re.fullmatch(sku + rf"(?:刚盘完)?(?:的)?(可售量|可售库存|可售|现货|还剩|只剩|仅剩|只有|剩)?"
                         rf"(?:为|是|有)?({_QUANTITY})件", row)
        if not m or not (m[2] or header["metric"]) or cn(m[3]) is None:
            return text
        fields.append((m[1].upper(), cn(m[3])))
    if len(fields) < 2 or len(dict(fields)) != len(fields):
        return text
    area = (header["area"] + "仓") if header["area"] else ""
    label = "复点后可售" if header["title"] else "只剩"
    return "；".join(f"{area}商品{k}{label}{n}件" for k, n in fields)


_SERIES_SEP = r"(?:、|[,，]|和|及|与)"
_SERIES_SKU = r"(?:商品)?(?:[A-Ea-e]|[Pp]\d{5})(?:款)?"
_SERIES = re.compile(
    r"(?:(?:今天|今日|现在|目前|刚才|刚刚|最新|本次|此次)[，,：:]?){0,2}"
    rf"(?:(?P<area>华东|华南)(?:仓库|仓)?)?(?:仓库|仓管)?"
    rf"[，,：:]?(?P<count>{_COUNT}|实盘|确认|反馈)?[，,：:]?"
    rf"(?P<items>{_SERIES_SKU}(?:{_SERIES_SEP}{_SERIES_SKU})+)"
    rf"(?:[两二三四五2345]款)?(?:的)?(?P<metric>可售库存|可售数量|可售量|可售|库存|只剩|还剩|剩余)?"
    rf"(?:分别|依次)(?:为|是|有|各)?"
    rf"(?P<tail>.+)")
_SERIES_NUMBER = re.compile(
    rf"(?:可售数量|可售量|可售库存|可售|库存|只剩|还剩|剩余)?(?:为|是|有)?({_QUANTITY})(?:件)?")


def paired_report(text, region):
    """A single scoped list binds by position. Never use a partial zip."""
    from .claims import WIDTH
    from .speech import cn
    if not re.search(r"分别|依次", text):
        return text, set()
    q = re.sub(r"[ \t]+", "", text.translate(WIDTH)).strip().rstrip("。！!")
    if re.search(r"[?？]|假设|假如|如果|可能|预计|例如|听说|撤回|作废|举例|明天|昨天", q):
        return text, set()
    m = _SERIES.fullmatch(q)
    if not m or (m["area"] and m["area"] != region):
        return text, set()
    if not (m["count"] or m["metric"] or re.search(r"可售|只剩|还剩|库存", m["tail"])):
        return text, set()
    items = re.findall(r"[A-Ea-e]|[Pp]\d{5}", m["items"].upper())
    names = set(items)
    values = []
    tail = re.sub(r"[，,](?:请)?(?:按现有库存)?(?:重新分配|重算|重算一下)$", "", m["tail"])
    if not ("件" in tail or m["count"] or m["metric"]):
        return text, set()
    # Consume exactly one number per item before considering any trailing clause.
    for index, _ in enumerate(items):
        if index:
            sep = re.match(_SERIES_SEP, tail)
            if not sep:
                return text, names
            tail = tail[sep.end():]
        number = _SERIES_NUMBER.match(tail)
        value = cn(number[1]) if number else None
        if value is None:
            return text, names
        values.append(value)
        tail = tail[number.end():]
    if len(names) != len(items):
        return text, names
    scope = (m["area"] + "仓") if m["area"] else ""
    fields = [f"{scope}商品{k}复点后可售{v}件" for k, v in zip(items, values)]
    if tail:
        if not re.match(r"[，,；;。]", tail):
            return text, names
        extra = tail[1:]
        if re.fullmatch(r"(?:请)?(?:按这个来|按此执行|以上都是最新数字|(?:计算|核实)?能否满足\d+件)", extra):
            pass
        elif re.fullmatch(rf"(?:华东|华南)?(?:仓库|仓)?{_SERIES_SKU}(?:可售|只剩|仅剩|还剩){_QUANTITY}件", extra):
            # A separately reported product must not overwrite one of the pairs.
            key = re.search(r"[A-Ea-e]|[Pp]\d{5}", extra)[0].upper()
            local = not re.match(r"华东|华南", extra) or extra.startswith(region)
            if key in names and local:
                return text, names
            if local:
                fields.append(re.sub(r"仅剩", "只剩", extra))
        else:
            # More figures, a qualification or an unbound movement make the
            # vector unsafe. Keep all implicated local SKUs out until clarified.
            if not re.match(r"华东|华南", extra) or extra.startswith(region):
                names.update(re.findall(r"[A-E]|P\d{5}", extra.upper()))
            return text, names
    return "；".join(fields), set()


def settled_report(text):
    """Strip a fully accounted movement, not later sales or an unresolved balance."""
    if not re.search(r"扣|减|剔除", text):
        return text
    # Normalize past sale verbs inside a completed deduction only.
    def settled(match):
        note = re.sub(r"\s+", "", match["note"])
        note = re.sub(r"^(?:该数字|这个数字|上述数量|这个数量|该数量|该数|该余量|此数|该可售量)", "这个数", note)
        note = re.sub(r"(刚刚|刚才|刚|已|已经)?(?:卖|售|发)(?:掉|出|了)?(?=的?\d|的)", r"\1售出", note)
        if _ACCOUNTED.fullmatch(note):
            return "，" + note
        return match[0]
    return _net_count_context(_ACCOUNTED_CLAUSE.sub(settled, text))


_LIST_JOIN = r"(?:、|[,，]|和|及|与|跟|以及|还有|/)"
_LIST_ITEMS = rf"{_SERIES_SKU}(?:{_LIST_JOIN}{_SERIES_SKU})+"
_REPORT_TIME = r"(?:现在|当前|目前|现有|实际|最新|刚才|刚刚|今日|今天)"
_LOCAL_REPORT = re.compile(
    rf"(?P<header>[^。！？;；?!A-Za-z0-9]{{0,50}}?)"
    rf"(?P<items>{_LIST_ITEMS})(?P<metric>[^。；;!?！？]{{0,24}}?)(?P<series>分别|依次)(?P<tail>.+)"
)
_REPORT_HEADER = re.compile(
    rf"{_COUNT}|{_REPORT_TIME}|实盘|已核实|核实|已确认|确认|反馈|华东|华南|仓库|仓管|仓|按|根据|的|如下|[，,:：]"
)
_STOCK_METRIC = r"可售件数|可售库存|可售数量|可售量|可售|库存|只剩|还剩|剩余|剩下|可卖"


def scoped_report(text, region):
    """Bind a whole list to one warehouse before interpreting individual clauses."""
    from .claims import WIDTH
    q = re.sub(r"[ \t]+", "", text.translate(WIDTH)).strip().rstrip("。！!")
    if re.search(r"假如|假设|如果|模拟|举例|例如|昨天|昨日|预计|可能|明天|撤回|作废|听说", q):
        return text, set()
    series = _LOCAL_REPORT.fullmatch(q) if "分别" in q or "依次" in q else None
    if series:
        header = series["header"] or ""
        areas = set(re.findall("华东|华南", header))
        if areas and region not in areas:
            return text, set()
        # An action question after a fact does not qualify the count itself.
        tail = re.sub(r"[，,。](?:请问)?(?:现在|原方案|活动)?(?:还能|能否|是否可以)(?:继续|提交|发布|满足|分配)(?:活动|方案|[0-9]+件)?吗?[？?]?$", "", series["tail"])
        metric = re.sub(_REPORT_TIME, "", series["metric"]).strip("的")
        stock = re.search(_STOCK_METRIC, metric + tail)
        if not stock and not re.search(_COUNT + "|实盘", header):
            return text, set()
        if re.search(r"[?？]|是否|吗$|能否", metric + tail):
            return text, set()
        names = set(re.findall(r"[A-E]|P\d{5}", series["items"].upper()))
        # Keep uncertain headings out of the facts. Only hold a local physical
        # count, never a price vector, comparison, hypothetical or quotation.
        if _REPORT_HEADER.sub("", header):
            if (re.search(_COUNT + "|实盘|已核实", header) and stock
                    and not re.search(r"未|否|不|问|预计|已过期|之前|比如|例子|那天|过去|曾经|上周|建议|计划|要是|错|误", header)):
                return text, names
            return text, set()
        if (len(areas) > 1 or re.search(r"元|利润|限量|预算|单价", metric + tail)
                or not re.fullmatch(rf"(?:[两二三四五2345]款)?的?(?:{_STOCK_METRIC})?", metric)):
            return (text, names) if stock else (text, set())
        area = region + "仓" if areas else ""
        tail = re.sub(r"^(?:为|是)?(?:现在|目前|实际)?(?:可卖|剩下)", "可售", tail)
        items = re.sub(_LIST_JOIN, "、", series["items"])
        tail = re.sub(r"(?<=件)(?:跟|以及|/)(?=可售|还剩|只剩|[0-9一二三四五六七八九十百零两])", "、", tail)
        normalized = area + "复点，" + items + "分别" + tail
        parsed, pending = paired_report(normalized, region)
        return (text, pending or names) if pending or parsed == normalized else (parsed, set())

    # Only promote complete, explicitly counted rows, never ordinary chat claims.
    if re.search(r"[?？]|是否|吗$|未确认|未经确认|尚未|不确定", q):
        return text, set()
    head = re.match(rf"(?P<area>华东|华南)?(?:仓库|仓)?(?:确认{_COUNT}|{_COUNT}|实盘|已核实|确认)[，,：:]?", q)
    if head and (not head["area"] or head["area"] == region):
        segment = re.sub(r"[，,](?:请)?(?:重新分配|重新计算|重算)$", "", q[head.end():])
        fields = re.split(r"[，,。；;]", segment)
        rows = {}
        for field in fields:
            row = re.fullmatch(rf"(?:商品)?([A-Ea-e])(?:款)?(?:复点后|盘点后)?"
                               rf"(?:(?:{_STOCK_METRIC}|只有|还有)(?:为|是)?({_QUANTITY})件|(缺货|售罄))", field)
            if not row or row[1].upper() in rows:
                break
            rows[row[1].upper()] = row[2] or "0"
        else:
            if rows and re.search(_COUNT + "|实盘", q) and (
                    len(rows) > 1 or re.search(r"确认复点|已核实", head[0])):
                return "；".join(f"{region}仓商品{k}复点后可售{v}件" for k,v in rows.items()), set()

    # A completed deduction may precede or follow the movement it qualifies.
    def accounted(m):
        note = m["note"]
        after = re.fullmatch(r"(?:其中)?(.+?)(?:已|已经)(?:扣除|扣掉|减去|扣减)了?", note)
        before = re.fullmatch(r"(?:这是|这里是)?(?:扣除|扣掉|减去|扣减)(.+?)后(?:的)?(?:数字|数量|余量)", note)
        if after or before:
            canonical = "已经扣除" + (after or before)[1]
            if _ACCOUNTED.fullmatch(canonical):
                return "，" + canonical
        return m[0]
    normalized = _ACCOUNTED_CLAUSE.sub(accounted, q)
    if normalized != q:
        return settled_report(normalized), set()
    return text, set()


_GROUP_COUNT_HEADER = rf"{_COUNT}|刚刚?盘完|盘完|实盘|复核完|(?:已|刚刚?)?核实(?:后|过)?"
_GROUP_STOCK = re.compile(
    rf"(?P<header>[^。！？;；?!A-Za-z0-9]{{0,50}}?)(?P<items>{_LIST_ITEMS})"
    rf"(?P<predicate>[^。；;!?！？]{{0,32}}?)(?P<number>{_QUANTITY})件(?P<tail>.*)")
_EACH = r"各自|每款|每种|各|均|都"
_GROUP_WORDS = re.compile(
    rf"{_GROUP_COUNT_HEADER}|{_REPORT_TIME}|只剩下|还剩下|仅剩下|{_STOCK_METRIC}|各自|每款|每种|各|均|都|"
    r"只剩下?|仅剩|剩|只有|还有|现有|有|是|为|的|可供|相同|一样|[，,:：]")


def group_report(text, region):
    """An equal count belongs to every listed SKU. A sum belongs to none."""
    from .claims import WIDTH
    from .speech import cn
    q = re.sub(r"[ \t]+", "", text.translate(WIDTH)).strip().rstrip("。！!")
    if re.search(r"假如|假设|如果|要是|例如|举例|模拟|比如|预计|听说|明天|昨天|上周|撤回|作废|误报|可能|计划|假定", q):
        return text, set()
    q = re.sub(r"[，,。](?:请问)?(?:现在|原方案|活动)?(?:还能|能否|是否可以)(?:继续|发布|提交|重算)(?:活动|方案)?吗?[?？]?$", "", q)
    if re.search(r"[?？]|是否|吗$|能否", q):
        return text, set()
    areas = set(re.findall("华东|华南", q))
    if areas and areas != {region}:
        return text, set()
    group = _GROUP_STOCK.fullmatch(q)
    if group and not re.search("分别|依次", group["predicate"]):
        header, pred = group["header"], group["predicate"]
        specific = re.search(_GROUP_COUNT_HEADER, header + pred)
        metric = re.search(_STOCK_METRIC + r"|剩|可供", pred)
        warehouse = re.search("仓|库房", header)
        if not (metric or ((specific or warehouse) and re.search(_EACH, pred))) or re.search(r"金额|价格|单价|限量|利润|售出|发货|出库|已卖|拟售|准备|目标|预计|分配|上架", header + pred):
            return text, set()
        if _REPORT_HEADER.sub("", re.sub(_GROUP_COUNT_HEADER, "", header)):
            return text, set()
        items = re.findall(r"[A-E]|P\d{5}", group["items"].upper())
        each = re.search(_EACH, pred)
        if not (each or specific or re.search(r"合计|总共|共计|一共", pred)):
            return text, set()
        n = cn(group["number"])
        tail = re.sub(r"^[，,](?:请)?(?:按现有库存)?(?:重新分配|重新计算|重算|重算一下)$", "", group["tail"])
        if (not each or n is None or len(set(items)) != len(items) or _GROUP_WORDS.sub("", pred)
                or not (specific or areas or warehouse or metric)):
            return text, set(items)
        if tail:
            return text, set(items) | set(re.findall(r"[A-E]|P\d{5}", tail.upper()))
        return "；".join(f"{region}仓商品{k}复点后可售{n}件" for k in items), set()

    # Keep one verified warehouse header across successive complete rows.
    head = re.match(rf"(?:{_REPORT_TIME})?(?:华东|华南)?(?:仓库|仓)?(?:{_GROUP_COUNT_HEADER})[，,：:]?", q)
    if head:
        rows = re.split(r"[，,；;。]", q[head.end():])
        counts = {}
        for row in rows:
            entry = re.fullmatch(rf"(?:商品)?([A-Ea-e]|[Pp]\d{{5}})(?:款)?(?:{_REPORT_TIME})?"
                                 rf"(?:只剩下|还剩下|{_STOCK_METRIC}|仅剩|剩)(?:为|是)?({_QUANTITY})件", row)
            if not entry or entry[1].upper() in counts:
                break
            counts[entry[1].upper()] = entry[2]
        else:
            if len(counts) > 1:
                return "；".join(f"{region}仓商品{k}复点后可售{v}件" for k, v in counts.items()), set()
    # A book figure contradicted by an actual count is not a usable ceiling.
    # Keep the named products pending until the sellable amount is clear.
    if not re.search(r"撤销|演示|过去|之前|计划|举个|原来|作废|未盘点|到货", q):
        issues = set()
        for row in re.split("[，,。；;]", q):
            conflict = re.search(r"账面", row) and re.search(r"实际(?:只有|只剩|仅剩|剩)|实盘只有", q)
            unresolved = (re.search(_GROUP_COUNT_HEADER, q) and
                          (re.search(r"(?:最多|仅|只)(?:可以|能|可)?卖", row)
                           or (re.search(r"盘完|刚盘", row) and re.search(r"锁定|冻结|暂不能卖|不可售", q))))
            if (conflict or unresolved) and re.search(_QUANTITY + "件", row):
                issues.update(re.findall(r"(?<![A-Z])(?:[A-E]|P\d{5})(?![A-Z])", row.upper()))
        if issues:
            return text, issues
    return text, set()


_RECEIPT_SOURCE = re.compile(
    r"复点|盘点|盘库|实盘|清点|盘完|复核|核实|确认(?=可售)|(?<=仓)确认|(?<=仓库)确认|(?<=刚)确认|已确认|库存更新|最新可售|仓库通知|仓库反馈")
_COUNT_AREA = re.compile(r"华东|华南|华北|华中|东北|西北|西南")
_REPORT_NAME = re.compile(r"(?<![A-Za-z0-9])(?:[A-Ea-e]|[A-Za-z]\d{5})(?![A-Za-z0-9])")
_COUNT_EXAMPLE = re.compile(
    r"[?？吗呢]|是否|能否|如果|假如|假设|要是|比如|示例|模拟|举例|例如|预计|预估|听说|"
    r"明[天日]|昨[天日]|上次|此前|可能|计划|据说|传闻|怀疑|作废|撤回|取消|待|"
    r"还没|没有|尚未|未|不|错误|说错|更正|改为|改成|请|需要|准备|建议|将要|打算|再去|重新查")
_AVAILABLE = re.compile(
    rf"(?:实际|目前|当前|现在|最新|仍然|最终)?(?:可售(?:库存|量|数量)?|可卖|能卖|只能卖|可以卖|"
    rf"还剩|只剩|剩余|库存)(?:仅有|只有|仅剩|仅|是|有|为|共|:)?(?P<count>{_QUANTITY})件")
_COUNT_WORD = re.compile(
    r"仓库|仓|经|由|以上|过|原有|数字|值|刚才|商品|款|今天|今日|刚刚|刚|最新|现在|已经|已|重新|本次|这次|再次|"
    r"实际|最终|当前|目前|后|完毕|完成|完|这是|这个数字|该数字|这个数|是|为|显示|结果|"
    r"通知|反馈|报告|数量|数据|的|据|[()：:]")


def bound_receipt(text, region):
    """Bind source, warehouse, SKU and sellable count before processing claims.

    A receipt can name its source after the figure. Only project a complete
    stock statement; never drop unrelated prices, movements or conditions.
    Leave coordinated lists and transaction accounting to their own parsers.
    """
    from .claims import WIDTH
    from .speech import cn
    raw = re.sub(r"[ \t]+", "", text.translate(WIDTH).replace("（", "(").replace("）", ")"))
    raw = re.sub(r"[,，]请按(?:此|这个|该)(?:数|数量|件数)?(?:安排|计算|处理|分配)[。！!]*$", "", raw)
    if not _RECEIPT_SOURCE.search(raw) or _COUNT_EXAMPLE.search(raw):
        return text, set()
    raw = re.sub(rf"(?:仅有|只有|有)?({_QUANTITY})件(?:可以卖|可售|可卖)", r"可售\1件", raw)
    raw = re.sub(rf"({_QUANTITY})件(?:里面|之中|中|里)(?:只有|仅有)?可售", r"\1件里可售", raw)
    parts = [p for p in re.split(r"[,，;；。\n!！]+", raw) if p]
    rows, area, item = [], region, None
    missing, totals = set(), {}
    for part in parts:
        areas = _COUNT_AREA.findall(part)
        names = _REPORT_NAME.findall(part)
        if len(set(areas)) > 1 or len(names) > 1:
            return text, set()
        if areas:
            if area != areas[0]:
                item = None
            area = areas[0]
        if names:
            item = names[0].upper()
        value = _AVAILABLE.search(part)
        rest = _AVAILABLE.sub("", part, count=1)
        rest = _RECEIPT_SOURCE.sub("", _REPORT_NAME.sub("", _COUNT_AREA.sub("", rest)))
        # A physical total is not the number available to the promotion.
        total = re.search(rf"(?:共|合计|原有)?({_QUANTITY})件(?:里|中|里面|之中)", rest)
        if total and item:
            totals[area, item] = cn(total[1])
            rest = rest[:total.start()] + rest[total.end():]
        if _COUNT_WORD.sub("", rest):
            return text, set()
        if value:
            if not item:
                return text, set()
            rows.append((area, item, cn(value["count"])))
            item = None
    if not rows or any(n is None for _, _, n in rows):
        return text, set()
    local = {}
    for area, sku, n in rows:
        if area != region:
            continue
        total = totals.get((area, sku), n)
        if (n is None or total is None or n > total or n > 999999999
                or local.setdefault(sku, n) != n):
            missing.add(sku)
    if not local or missing:
        return text, missing
    # Do not extend a trailing annotation across an unrelated report.
    if (len(rows) > 1 and not _RECEIPT_SOURCE.search(parts[0])
            and not all(_RECEIPT_SOURCE.search(p) for p in parts if _AVAILABLE.search(p))):
        return text, set()
    if len(rows) > 1 and len(local) > 1:
        return text, set()
    # Preserve non-local evidence for the normal region check.
    return "。".join(f"{area}仓商品{sku}复点后可售{n}件" for area, sku, n in rows) + "。", set()


def unsupported_count(text, region):
    """No usable receipt. Hold only explicitly named local physical counts."""
    from .claims import WIDTH
    raw = re.sub(r"\s+", "", text.translate(WIDTH))
    if not _RECEIPT_SOURCE.search(raw) or _COUNT_EXAMPLE.search(raw):
        return set()
    if re.search(r"预计|到货|在途|账面|原来|原有|曾经|理论|重复|举例|按计划|以为|已作废|预测|推测|估算|虚报|历史|库存表|活动|先放|分配|预留|扣除|锁定|已售|预扣|计划|限量|利润|价格|[元￥]", raw):
        return set()
    waiting = set()
    area = region
    for clause in re.split(r"[。;；\n]|[,，](?=(?:华东|华南|东北|西南|华北|华中|西北))", raw):
        locations = set(_COUNT_AREA.findall(clause))
        if len(locations) > 1:
            continue
        if locations:
            area = next(iter(locations))
        if area != region:
            continue
        # A warehouse total is an upper bound for the entire named group.
        # Without the split it cannot certify any one member's old allocation.
        group = _GROUP_STOCK.fullmatch(clause)
        if (group and re.search(r"合计|共计|总计|总共|一共|加起来|加在一起|共剩", group["predicate"])
                and not re.search(r"分别|售出|发出|卖出|已卖|出库|订单|目标|优惠|计划|发货", clause)):
            waiting.update(name.upper() for name in _REPORT_NAME.findall(group["items"]))
        if (_AVAILABLE.search(clause) or re.search(_QUANTITY + r"件可售", clause)):
            waiting.update(s.upper() for s in _REPORT_NAME.findall(clause))
    return waiting


def current_report(text, region, *, scoped=False, grouped=False):
    if grouped:
        text, pending = group_report(text, region)
        if pending:
            return text, pending
    if scoped:
        text, pending = scoped_report(text, region)
        if pending:
            return text, pending
    normalized, waiting = paired_report(settled_report(text), region)
    return report_words(normalized), waiting


def partial_counts(text, region, *, scoped=True, separate_only=False, chains=True, details=6):
    """Return text for claim parsing and SKU-specific holds for this warehouse."""
    from .claims import WIDTH
    paired_holds = set()
    if details >= 45:
        text, paired_holds = current_report(text, region, scoped=details >= 46, grouped=details >= 47)
    elif details >= 44:
        text = report_words(text)
    waiting_context = set()
    list_holds = set()
    if details >= 36 and not separate_only:
        # An inline example covers the comma-separated items in this sentence.
        # Leave separate paragraph headings to the existing notice handling.
        text = re.sub(r"(?m)(^|[。！？!?；;])([ \t]*)(?:(?:以下|下面|下列)(?:仅|只)?(?:是|为))?"
                      r"(?:模拟|假设)(?:情况|情形|场景|案例)?[ \t]*[：:][ \t]*(?=\S)",
                      r"\1\2假设", text)
    if details >= 34 and not separate_only:
        text = _separate_delivery(text, region)
    if details >= 33 and not separate_only:
        text = confirmed_count(text)
    if details >= 28 and not separate_only:
        expanded = mixed_counts(inline_count_lists(text), with_pending=True)
        if expanded != text:
            list_holds = bounded_notice(expanded, region) | pending_items(expanded, region, extended=4)
            text = expanded
    if details >= 16 and not separate_only:
        text = _stock_prefix(text, region, supply=details >= 25)
    if details >= 25 and not separate_only:
        text, waiting_context = bind_count_context(text, region)
    follow_up = set()
    if details >= 17 and not separate_only:
        text, follow_up = _recount_tail(text, region, regional=details >= 20, net=details >= 21,
                                         continued=details >= 22, movements=details >= 43)
        # A separate hypothetical sale is not a correction to a firm count.
        text = re.sub(
            rf"((?:盘点|复点|清点)[^，,。；;？?\n]{{0,26}}{_QUANTITY}\s*件)[，,]\s*"
            rf"(?:(?:假如|如果|假设)(?:再)?(?:卖|售出|卖出)(?:了)?\s*{_QUANTITY}\s*件(?:呢)?[？?]?"
            rf"|还(?:可以|能)卖\s*{_QUANTITY}\s*件吗[？?]?)\s*$", r"\1", text)
    status_holds = (_status_holds(text, region, extended=details >= 11, modifiers=details >= 12,
                                  depletion=details >= 16, effects=details >= 33, titles=details >= 35,
                                  actions=details >= 36, spoken=details >= 37)
                    if details >= 9 and not separate_only else set())
    status_holds.update(follow_up, waiting_context, list_holds, paired_holds)
    if details >= 31 and not separate_only:
        status_holds.update(_usable_recounts(text, region))
    if "件" not in text:
        return text, status_holds
    if details >= 14 and not separate_only:
        text, waiting = sale_reports(text, region, contextual=details >= 15)
        status_holds.update(waiting)
    original = text
    if details >= 8 and not separate_only:
        # Both the claim parser and the independent stock hold must identify
        # the same SKU in e.g. "复点后 B 还有 205 件，已全部冻结".
        text = _COUNT_LEFT.sub(lambda m: m[1] + m[2] + (m[3] or m[4]) + "复点后还剩", text)
        # Do not split a subtotal such as "已扣除10件预留" or "其中5件冻结".
        text = re.sub(
            rf"(^|[，,。；;！!\n])([ \t]*(?:{_AREA})?[ \t]*{_SKU}[^，,。；;！？!?：:\n（）()件]*件)"
            r"([^，,。；;！？!?：:\n（）()]+)(?=[，,。；;！!\n]|$)",
            lambda m: m[1] + m[2] + "，" + m[3]
            if _LOT_UNAVAILABLE.fullmatch(_count_note(m[3])) else m[0], text)
    # Subset policies: 1 explicit, 2 unprefixed, 3 implicit uses and regions.
    if chains and details >= 3:
        # A second saleable figure must be checked against the first, even
        # when a subtotal uses another introduction or an expanded verb.
        text = re.sub(r"(?:这批里|在这之中|当中|这之中|在其中|之中|这当中|这里面)"
                      rf"(?=\s*(?:有\s*)?{_QUANTITY}\s*件)", "其中", text)
        text = re.sub(rf"((?:[，,。；;！!\n（(]|(?<=件))\s*(?:其中|有)?\s*{_QUANTITY}\s*件)\s*"
                      r"(?:均|都|全部)?(?:可|可以|能)(?:正常)?(?:出售|销售|售卖|卖|售)(?=\s*(?:[，,。；;！!\n）)]|$))",
                      r"\1可售", text)
    details = details if chains else 0
    if details:
        # “完成复检” alone need not mean the units passed.
        text = re.sub(r"(已(?:经)?完成(?:复检|复验|验收|质检))[，,]\s*(?:全部|均|都)?(?:可以|可|能)(?:正常)?(?:销售|出售|卖|售|发货)(?=[。；;！!\n]|$)",
                      lambda m: "已通过" + m[1][-2:], text)
    if chains and not separate_only:
        text = _join_count_notes(text, region, details=details)
    area = region
    pending = set()
    if scoped:
        text = re.sub(r"(?<=件)\s*[（(]\s*(?:已)?(?:核实|确认|核对|复核)无误\s*[）)]", "", text)
    confirmed = text != original
    # Split inline subset explanations only. Other parentheses may carry
    # a reconciled physical total handled by the normal stock parser.
    text = re.sub(r"(?:(?<=件)|(?<=件了)|(?<=已确认)|(?<=已核实))\s*[（(]([^()（）\n]+)[）)]",
                  lambda m: "，" + m[1] if (_MOCK_PART.search(m[1]) or _UNAVAILABLE_PART.search(m[1])
                                          or (scoped and not re.search(r"[，,；;]", m[1]) and _qualification(_count_note(m[1].translate(WIDTH)), region, details=details))) else m[0], text)
    text = re.sub(r"(?<=件)\s*(?=其中)", "，", text)
    fields = re.split(r"([，,。；;！？!?：:\n])", text)
    # Locate the SKU from a full observation, even when punctuation separates
    # the SKU, count action, metric and number. Don't bridge another subject.
    previous = None
    heading = None
    changed = confirmed
    for i in range(0, len(fields), 2):
        q = _count_note(fields[i].translate(WIDTH))
        current = _ZONE.match(q)
        if current:
            area = current[1]
            heading = fields[i] if re.fullmatch(r"华[东南]仓(?:库)?(?:盘点|复点|清点)(?:结果)?", q) else None
            q = q[current.end():]
            previous = None
        if not current and not previous and i >= 2 and re.search(r"件(?:了)?$", fields[i-2].strip()):
            start = i - 2
            joined = ""
            for pos in range(start, max(-1, start - 7), -2):
                prefix = re.sub(r"\s+", "", fields[pos].translate(WIDTH))
                joined = prefix + joined
                row = _ZONE.sub("", joined).removesuffix("了")
                match = _STOCK_HEAD.fullmatch(row) or _DETAIL_HEAD.fullmatch(row)
                if match:
                    previous = match[1].removeprefix("商品").upper()
                    break
                if pos == 0 or fields[pos-1] not in "，,：:" or "件" in prefix[:-2]:
                    break
        if previous and q in ("已确认", "已核实", "确认过了", "已核对", "确认无误"):
            continue
        # A new hypothetical question is not a qualification of a completed count.
        # Keep sibling notes about damage, retractions and deductions attached.
        if details >= 16 and previous and _new_hypothesis(fields, i):
            previous = None
        status = _qualification(q, area, details=details) if previous and scoped else None
        if status == 'subtotal':
            # A physical total can be broken down. Two different net amounts
            # cannot silently turn the larger of them into the usable stock.
            head = fields[i-2].translate(WIDTH).strip()
            if re.search(r"(?<!不)(?:可售|可卖|能卖)", head) and not _SUBTOTAL.fullmatch(head):
                from .speech import cn
                net = re.search(rf"({_QUANTITY})\s*件(?:了)?$", head)
                sub = _SALEABLE_END.fullmatch(q) or _SALEABLE_START.fullmatch(q.removeprefix("其中"))
                if not net or cn(net[1]) is None or cn(net[1]) != cn(sub[1]):
                    status = "pending"
        if previous and chains and _DEDUCTION_DUE.match(q) and not (_OTHER_FIELD.search(q) or re.search(r"[A-Za-z]", q)):
            status = "pending"
        if previous and chains and _DOUBLE_COUNT.fullmatch(q):
            status = "discard"
        if previous and q and (status or (not re.search(r"[A-Za-z]", q) and not _OTHER_FIELD.search(q))):
            if not (i+1 < len(fields) and fields[i+1] in "？?") and not q.endswith(("吗", "呢", "么")):
                # Fully excluded units do not reduce a stated net quantity twice.
                excluded = re.fullmatch(
                    r"(?:已|已经)?(?:不包含?|不包括|未计入|已剔除|不含|不计入)(?:上述|另外|另有)?"
                    r"(?:[0-9一二三四五六七八九十百两]+件)?(?:尚未入库|未入库|未到货|在途|待检|预留|冻结|锁定|损坏|残次)"
                    r"(?:的)?(?:部分|商品|货物|库存|品|量)?", q)
                if separate_only and status != "separate":
                    previous = None
                    continue
                if status == "separate" or excluded or re.fullmatch(r"(?:另有|另外有)[0-9一二三四五六七八九十百两]+件(?:在途|在路上|运输途中)(?:库存|商品)?", q):
                    changed = True
                    fields[i] = ""
                    previous = None
                    continue
                # Preserve named corrections and a separately stated saleable
                # balance. The parser below must bind these to their own SKU.
                if ((status != "pending" and q.startswith(("其中可售", "其中实际可售"))) or
                        (i+2 < len(fields) and (_CORRECT.fullmatch(q) or (scoped and q in ("我看错了", "是我看错了", "看错了"))) and ("件" in fields[i+2] or re.search(_SKU, fields[i+2])))):
                    continue
                mock = status == 'discard' or _MOCK_PART.search(q)
                part = re.search(r"^(?:其中|里面|含|包含|包括|有|这|内含|先减|先扣|还没|尚未|未|没有|需扣|要扣|需减|要减|还有|一半|[0-9一二三四五六七八九十百两])", q)
                part = part and _UNAVAILABLE_PART.search(q) and not re.search(
                    r"不含|不包含|不包括|未包含|已经?扣|已经?减|已经?剔除|不在.+内|不计入|不算在|另有|另外", q)
                part = part or status == 'pending'
                # A physical total with a named subtotal and an explicit net
                # quantity is verified by _check_breakdowns (including its arithmetic).
                if (part and _SUBTOTAL.fullmatch(q) and i+2 < len(fields) and fields[i+1] in "，,；;"
                        and (re.match(r"(?:实际|确认|最终|目前|剩余)?(?:可售|可卖|能卖)", fields[i+2].strip()) or _SUBTOTAL.fullmatch(fields[i+2].strip()))):
                    continue
                if (mock or part) and fields[i-1] not in ("？?" if chains else "？！?!"):
                    nxt = fields[i+2].strip() if i+2 < len(fields) else ""
                    if "件" not in q and re.fullmatch(r"(?:实际是|改为|更正为|现在是)\s*\d+\s*件", nxt):
                        continue  # leave explicit corrections to the replacement parser
                    if part and not mock and area == region:
                        pending.add(previous)
                    changed = True
                    fields[i] = previous + "未核实"
                    end = i-2
                    if _count_note(fields[end]) in ("已确认", "已核实", "确认过了", "已核对", "确认无误"):
                        fields[end] = fields[end+1] = ""
                        end -= 2
                    fields[end] = fields[end].rstrip().removesuffix("了")
                    fields[i-1] = "，"
                    # Keep the warehouse attached to the next independent item.
                    j = i + 2
                    while j < len(fields) and fields[j-1] in "，," and re.fullmatch(
                            r"(?:请)?(?:先|暂时)?(?:别用|不用|不要用|待核实|待确认|未确认)", fields[j].strip()):
                        j += 2
                    if (heading and j < len(fields) and fields[j-1] in "，,"
                            and _STOCK_HEAD.fullmatch(re.sub(r"\s+", "", fields[j]))):
                        fields[j-1] = "。"
                        fields[j] = heading + "：" + fields[j]
        if i and fields[i-1] in "。！？!?\n":
            heading = None
        head = _STOCK_HEAD.fullmatch(q) or _DETAIL_HEAD.fullmatch(q)
        previous = (head[1].removeprefix("商品").upper() if head else None)
    return ("".join(fields) if changed else original), pending | status_holds


def _asks_about_effect(text):
    """Recognize a new scenario, not a disclaimer about the preceding quantity."""
    tail = re.split(r"[。；;！!\n]", re.sub(r"[ \t]", "", text), maxsplit=1)[0]
    if re.search(r"撤回|作废|说错|报错|更正|纠正|核实|确认|核对|查证|属实|真假|是真的|算上|包含|包括|"
                 r"未到|没到|未入|待检|预订|预留|冻结|损坏|扣除|其中|才能|才有|不算|不对|应为|实际上", tail):
        return False
    tail = re.sub(r"^(?:那么|请问|那|接下来){1,3}", "", tail)
    scenario = re.match(r"^(?:如果|要是|假如|假设|万一|假使|若|明天|后天|下周|补货预计|预计补货)", tail)
    request = re.search(r"多少|怎么|如何|能不能|能否|够不够|能赚|能卖|会怎样|还差|差几件|"
                        r"改用|换成|换用|重新分配|重新安排|帮我算|帮我看|[吗呢？?]", tail)
    forecast = re.match(
        r"^(?:如果|要是|假如|假设|万一|若)(?:明天|后天|下周)?(?:能|可以|再次)?(?:补货|到货|补齐)"
        r"(?:后)?[，,](?:商品)?[A-Za-z]?(?:预计|可能|将|还|就)?(?:可售|能卖|可以卖)", tail)
    return bool(scenario and (request or forecast))


def _new_hypothesis(fields, i):
    return (i > 0 and fields[i-1] in "，,。；;！!\n"
            and _asks_about_effect("".join(fields[i:])))


def qualify_stock_status(text, *, conditional=False, separate_questions=False):
    """Pass pending counts through the existing SKU and region resolver."""
    if "件" not in text:
        return text
    if conditional:
        # A parenthesised condition has the same scope as a comma suffix.
        text = re.sub(r"(?<=件)\s*[（(]([^()（）\n]+)[）)]",
                      lambda m: "，" + m[1] if deferred_count(_count_note(m[1])) else m[0], text)
    fields = re.split(r"([，,。；;！？!?：:\n])", text)
    for i in range(0, len(fields), 2):
        note = _count_note(fields[i])
        if not note or (i > 0 and (_INVALID_COUNT.fullmatch(note) or _CANCEL.fullmatch(note))):
            continue  # Keep explicit withdrawals for the replacement parser.
        if separate_questions and _new_hypothesis(fields, i):
            continue
        target = _NOTICE_SUBJECT.match(note)
        deferred = conditional and "件" not in note and deferred_count(note)
        if deferred and note.startswith("这批还在"):
            target = None  # shipment in transit, not a group retraction
        if target and (_UNSETTLED.fullmatch(note[target.end():]) or deferred):
            fields[i] = note[:target.end()] + "未核实"
        elif _UNSETTLED.fullmatch(note) or deferred:
            if i+2 < len(fields) and fields[i+1] in "，," and re.fullmatch(
                rf"(?:实际(?:是|为)?|改为|更正为|应该是|正确的是|现在是){_QUANTITY}件",
                re.sub(r"\s+", "", fields[i+2])
            ):
                fields[i] = "别用这个数字"
            elif (i == 0 or fields[i-1] in "。；;\n：:" or
                  re.search(r"件(?:了)?\s*$", fields[i-2]) or
                  _count_note(fields[i-2]) in ("已确认", "确认", "确认过了", "已核对", "确认无误", "已核实")):
                fields[i] = "未核实"
    return "".join(fields)


def _pending_count(note):
    return any(rule.fullmatch(note) for rule in (_PROVISIONAL_COUNT, _HOLD_COUNT, _REVIEW_PENDING))


def _scoped_note(note):
    order = _NOTE_ORDER.fullmatch(note)
    if order:
        return order[2] + ("作废" if order[1] in ("作废", "撤回", "撤销") else "未核实")
    subject = _NOTICE_SUBJECT.match(note)
    if not subject:
        return None
    tail = note[subject.end():]
    invalid = _INVALID_COUNT.fullmatch(tail) or _CANCEL.fullmatch(tail)
    if not (invalid or _pending_count(tail)):
        return None
    targets = re.split("[和与、及]", subject["items"]) if subject["items"] else ["以上均"]
    return "，".join(target + ("作废" if invalid else "未核实") for target in targets)


def scope_recount(text, *, qualify=False, distinguish_limit=False):
    """Resolve a warehouse heading and qualify only the count it describes."""
    if qualify:
        # Equivalent spoken warehouse headings retain their explicit region.
        text = re.sub(r"^(华东|华南)仓(?:库)?刚盘完(?=[，,：:])", r"\1仓盘点", text)
        text = re.sub(r"^刚复核过(华东|华南)仓(?:库)?(?=[，,：:])", r"\1仓盘点", text)
        # A new, fully specified count after a qualifier starts a separate fact.
        text = re.sub(rf"(件(?:了)?[，,。；;！？!?\n][^，,。；;！？!?\n]{{1,32}}[？?]?)[，,]"
                      rf"(?=\s*{_AREA}\s*{_SKU}\s*(?:的\s*)?{_RECHECK})", r"\1。", text)
    text = re.sub(rf"(^|[。；;！!\n])([ \t]*{_AREA})[ \t]*[，,][ \t]*"
                  rf"(?={_SKU}\s*(?:的\s*)?(?:库存\s*)?{_RECHECK})", r"\1\2：", text)
    fields = re.split(r"([，,。；;！？!?\n])", text)
    for i in range(2, len(fields), 2):
        if fields[i-1] in "?!？！":
            continue
        if i+1 < len(fields) and fields[i+1] in "?!？！":
            if (qualify and re.search(r"件(?:了)?\s*$", fields[i-2]) and
                    re.fullmatch(r"(?:这(?:个数|个结果|条数据)|仓库|仓管|库存|数字|数据|数量)?"
                                 r"(?:已经|已|真的|是否|有没有)?(?:核实|确认|核对|复核|查清)"
                                 r"(?:过|无误|好)?(?:了)?(?:吗|么|没|没有)?", re.sub(r"\s+", "",fields[i]))):
                fields[i-1:i+2] = ["，", "消息还没确认", "。"]
            continue
        previous = fields[i-2].strip()
        if not re.search(r"件(?:了)?$", previous):
            continue
        note = re.sub(r"\s+", "", fields[i])
        note = re.sub(r"^(?:不过|但是|但|可是)", "", note)
        # A proposed sales limit is not a stock count. Keep a trailing
        # correction in the original sentence so it also applies to the
        # preceding inventory claim, and retain separately named SKUs.
        if distinguish_limit and re.search(
            r"限(?:售)?量|活动(?:先)?放|建议上架|先按.*卖|(?:计划|活动|建议)(?:可以|可|能)?(?:卖|销售)",
            re.sub(r"\s+", "", previous)
        ):
            continue
        if qualify:
            note = _count_note(fields[i])
            scoped = _scoped_note(note)
            if scoped:
                # Let the existing named/list resolver match the right prior rows.
                # Adjacent withdrawals must all be excluded, independent of order.
                end = i
                notes = [scoped]
                while end+2 < len(fields) and fields[end+1] in "，,":
                    if end+3 < len(fields) and fields[end+3] in "?!？！":
                        break
                    extra = _scoped_note(_count_note(fields[end+2]))
                    if not extra:
                        break
                    notes.append(extra)
                    end += 2
                combined = "，".join(notes)
                if "，" in combined:
                    combined = combined.replace("作废", "未核实")
                    fields[i+1:end+1] = [""] * (end-i)
                fields[i] = combined
                continue
        # A named qualification of another product cannot retract this count.
        named = re.match(r"^(?:商品)?([A-Za-z](?:\d{5})?)(?![A-Za-z0-9])(?:的)?", note)
        if named:
            if not re.search(rf"(?<![A-Z0-9]){named[1].upper()}(?![A-Z0-9])", previous.upper()):
                continue
            note = note[named.end():]
        if qualify:
            # A trailing correction can follow a neutral acknowledgement.
            if re.fullmatch(r"(?:已确认|确认|确认过了|已核对|确认无误|已核实)?", note) and i+2 < len(fields) and fields[i+1] in "，,":
                tail = _count_note(fields[i+2])
                if i+3 < len(fields) and fields[i+3] in "?!？！":
                    continue
                scoped = _scoped_note(tail)
                if scoped:
                    fields[i], fields[i+2] = scoped, ""
                    continue
                if _INVALID_COUNT.fullmatch(tail) or _pending_count(tail):
                    if i+3 < len(fields) and fields[i+3] in "，,":
                        fields[i+3] = "。"
                    fields[i+2] = ""
                    fields[i+1] = "。"
                    note = tail
            # Only explicit replacements can supply a new count for the same item.
            if (i+2 < len(fields) and fields[i+1] in "，," and
                    re.fullmatch(rf"\s*(?:实际(?:是|为)?|改为|更正为|应该是|正确的是|现在是)\s*{_QUANTITY}\s*件\s*", fields[i+2])
                    and (_INVALID_COUNT.fullmatch(note) or _CANCEL.fullmatch(note))):
                fields[i] = "别用这个数字"
                fields[i+2] = re.sub(r"^\s*(?:现在是|应该是|正确的是)", "实际是", fields[i+2])
                continue
            amount = re.match(rf"^(?:刚才报的|刚才的|刚报的|这次的|上述)?({_QUANTITY}件)", note)
            if amount and re.search(rf"(?<![0-9０-９零一二三四五六七八九十百千万两]){amount[1]}$", re.sub(r"\s+", "", previous)):
                note = note[amount.end():]
            invalid = _INVALID_COUNT.fullmatch(note)
            if invalid or _pending_count(note):
                fields[i] = "别用这个数" if invalid else "消息还没确认"
                if i+1 < len(fields) and fields[i+1] in "，,":
                    fields[i+1] = "。"
                continue
        if re.fullmatch(r"(?:刚刚?|现在)?(?:才)?(?:发现)?(?:数字|数量|库存|复点结果|数据)?"
                        r"(?:有误|不准确|不属实|与实际不符|先不算|不作数|暂不作数|先别采纳)", note):
            fields[i] = "别用这个数"
        elif re.fullmatch(r"(?:还|暂时|尚|仍)?(?:没把握|没有把握|未复点|没复点|未复核|未最终确认)"
                          r"|(?:这|这个|数量|库存)?(?:只是|是)?(?:预测值|预估值|估算值|估计值)"
                          rf"|(?:也)?(?:可能|大概|或许)(?:只有|只剩|剩下|是|为)?{_QUANTITY}件"
                          rf"|以{_QUANTITY}件为准", note):
            fields[i] = "消息还没确认"
    return "".join(fields)


def normalize_recount(text):
    """Accept an explicit recount, without guessing the item or joining digits."""
    from .speech import cn
    text = re.sub(rf"(?:可售库存|库存|可售量|可售)\s*(?:已)?(?={_RECHECK})", "", text)
    text = re.sub(rf"({_RECHECK}(?:后|结果|确认)?\s*)(?:剩下|剩余|剩|数量|件数)(?=\s*(?:为|是)?\s*{_QUANTITY}\s*件)",
                  r"\1可售", text)

    def replace(m):
        n = cn(m[2].translate(str.maketrans("０１２３４５６７８９", "0123456789")))
        return m[0] if n is None else m[1] + "为" + str(n)

    text = re.sub(rf"({_RECHECK}(?:结果|后|确认)?\s*(?:可售库存|库存|可售量|可售)?\s*)"
                  rf"(?:到了?|至|为|是)?\s*({_QUANTITY})(?=\s*件)", replace, text)
    # Keep the warehouse and the SKU together when the verb precedes the SKU.
    text = re.sub(rf"(^|[。；;！!\n])([ \t]*(?:{_AREA})?[ \t]*)复核(?=[后，,：:])", r"\1\2复点", text)
    text = re.sub(rf"({_COUNT}[，,：:]\s*{_SKU}\s*)(?:剩下|剩余|剩|是|为)(?=\s*{_QUANTITY}\s*件)",
                  r"\1可售", text)
    text = re.sub(rf"({_COUNT}[，,：:]\s*{_SKU})[ \t]+(?={_QUANTITY}\s*件)", r"\1可售", text)
    parts = re.split(r"([，,。；;！？!?\n])", text)
    for i in range(2, len(parts), 2):
        if parts[i-1] in "?!？！" or (i+1 < len(parts) and parts[i+1] in "?!？！"):
            continue
        if not re.search(r"件(?:了)?\s*$", parts[i-2]):
            continue
        part = re.sub(r"\s+", "", parts[i])
        named = re.fullmatch(r"(?:商品)?([A-Za-z](?:\d{5})?)(?:的)?(?:本次|这次)?"
                             r"(?:复点结果|复点|库存|余量|数量|件数|可售量)?"
                             r"(?:先)?(?:别用|不要用|不用|作废|撤回|有误|不对)", part)
        if named and re.search(rf"(?<![A-Z0-9]){named[1].upper()}(?![A-Z0-9])",
                               parts[i-2].upper()) and re.search(_RECHECK, parts[i-2]):
            parts[i] = "别用这个数"
        elif _CANCEL_COUNT.fullmatch(part):
            parts[i] = "别用这个数"
        elif re.fullmatch(r"(?:还是|可能是|也可能是|另一个说法是)\d+件|据说是这样|只是听说|还不确定", part):
            parts[i] = "消息还没确认"
    return "".join(parts)


def qualify_recounts(text, reports, unclear):
    """Don't let an ambiguous or withdrawn count lift a previous restriction."""
    for entry in reports:
        if not entry["recount"]:
            continue
        sku = re.escape(entry["sku"])
        named = rf"(?:商品)?{sku}(?![A-Z0-9])(?:的)?(?:本次|这次)?(?:复点结果|复点|库存|余量|数量|件数|可售量)?"
        cancel = named + r"(?:尚|仍|还|暂时|先)?(?:作废|撤回|有误|有疑问|不对|不确定|未核实|待确认|别用|不要用|不用)"
        if (re.search(rf"(?:^|[。；;，,！!\n]){cancel}(?=[。；;，,！!\n]|$)", re.sub(r"\s+", "", text).upper())
                or any(re.match(named + r"(?:又|现|仅|实际)?(?:库存|复点|可售|还剩|只剩|[为是]?-?\d+件|未|没|待)",
                                re.sub(r"\s+", "", u["text"]).upper()) for u in unclear
                       if not ("地区" in u["reason"] and "不一致" in u["reason"]))):
            entry["recount"] = False
        else:
            entry["verified"] = True


def spoken_feedback(text):
    text = _SPOKEN_HEADER.sub(lambda m: m[1]+(m[2] or m[3])+"仓反馈，", text)
    from .speech import cn
    def count(m):
        value = cn(m[2])
        return m[0] if value is None else m[1]+str(value)
    text = re.sub(rf"((?:华东|华南)仓(?:库)?(?:反馈|回复|说|库存更新)[，,：:]\s*{_SKU}"
                  r"\s*(?:的\s*)?(?:库存|可售|有|现货)\s*(?:为|是|有)?\s*)"
                  r"([零一二三四五六七八九十百千万两]{1,12})(?=\s*件)",count,text)
    fields = re.split(r"([。！？!?；;，,\n])", text)
    for j in range(2, len(fields), 2):
        if fields[j-1] in "?!？！" or (j+1<len(fields) and fields[j+1] in "?!？！"):
            continue
        if not re.search(r"(?:件|元)(?:了)?\s*$", fields[j-2]):
            continue
        qualifier = re.sub(r"^(?:不过|但是|但)\s*", "", fields[j].strip())
        if _RETRACT.fullmatch(qualifier):
            fields[j] = "别用这个数"
        elif _TENTATIVE.fullmatch(qualifier) and re.search(r"件(?:了)?\s*$", fields[j-2]):
            fields[j-1], fields[j] = "，", "消息还没确认"
        elif (_CORRECT.fullmatch(qualifier) and j+2<len(fields) and fields[j+1] in "，,"
              and fields[j-1] in "，," and re.search(r"件(?:了)?\s*$",fields[j-2])
              and (j+3>=len(fields) or fields[j+3] not in "?!？！")):
            corrected = _REPLACE.fullmatch(fields[j+2].strip())
            if corrected and j+4<len(fields) and (_TENTATIVE.fullmatch(fields[j+4].strip())
                                                    or _RETRACT.fullmatch(fields[j+4].strip())):
                fields[j], fields[j+1], fields[j+2] = "别用这个数", "", ""
            elif corrected:
                fields[j], fields[j+1], fields[j+2] = "实际上是"+corrected[1]+"件", "", ""
    return "".join(fields)
