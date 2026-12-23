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


def pending_notices(text, region, reports=(), claims=()):
    """A conflict never resolves by picking the smaller of two disputed counts."""
    values = {}
    for row in reports:
        if row["region"] == region:
            values.setdefault(row["sku"], set()).add(row["count"])
    for row in claims:
        if row["metric"] == "stock" and row["sku"] in values:
            values[row["sku"]].add(row["claimed"])
    return pending_items(explicit_result(text), region, extended=4) | {s for s in values if len(values[s]) > 1}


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


def scope_recount(text):
    """Resolve a warehouse heading and qualify only the count it describes."""
    text = re.sub(rf"(^|[。；;！!\n])([ \t]*{_AREA})[ \t]*[，,][ \t]*"
                  rf"(?={_SKU}\s*(?:的\s*)?(?:库存\s*)?{_RECHECK})", r"\1\2：", text)
    fields = re.split(r"([，,。；;！？!?\n])", text)
    for i in range(2, len(fields), 2):
        if fields[i-1] in "?!？！" or (i+1 < len(fields) and fields[i+1] in "?!？！"):
            continue
        previous = fields[i-2].strip()
        if not re.search(r"件(?:了)?$", previous):
            continue
        note = re.sub(r"\s+", "", fields[i])
        note = re.sub(r"^(?:不过|但是|但|可是)", "", note)
        # A named qualification of another product cannot retract this count.
        named = re.match(r"^(?:商品)?([A-Za-z](?:\d{5})?)(?![A-Za-z0-9])(?:的)?", note)
        if named:
            if not re.search(rf"(?<![A-Z0-9]){named[1].upper()}(?![A-Z0-9])", previous.upper()):
                continue
            note = note[named.end():]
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
