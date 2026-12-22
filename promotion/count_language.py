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
