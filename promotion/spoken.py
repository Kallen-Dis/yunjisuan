"""Normalise explicit warehouse reports. Keep the existing region and uncertainty guards."""
import re
from .speech import cn

REPORT = re.compile(
    r"^([ \t]*(?:(?:华东|华南)(?:仓库|仓)?[，,:：]?)?)"
    r"(?:仓库|库房|仓管)(?:刚刚|刚|已经|已)?(?:确认|核实|反馈|报备|回复|说)"
    r"[，,：: \t]*(?=(?:商品)?[a-zA-ZＡ-Ｚａ-ｚ])", re.M)
COUNT = re.compile(r"(?<![0-9.零一二三四五六七八九十百千万两])([零一二三四五六七八九十百千万两]{1,12})(?=\s*[件元])")
PHRASE = re.compile(
    r"(?P<stock>库存还剩|库存还有|还剩下?|现有|还有|剩余可售|目前可售|库存剩余|库存剩|剩余|剩|可售数量[为是]?|可用库存[为是]?|库存为)"
    r"|(?P<sale>(?:活动)?(?:先|准备|计划|打算|建议)?(?:投放|放出|放|上架|上|开卖|只能卖|还能卖|能卖|可以卖|卖出|卖|限售))")
COUNTED = re.compile(r"(.+?)\s*([0-9]{1,12})\s*件(?:吧)?$")


def report(text):
    # A report label does not override an earlier section's location or uncertainty.
    return REPORT.sub(r"\1", text)


def units(clause):
    def convert(m):
        n = cn(m[1])
        return str(n) if n is not None else m[0]
    return COUNT.sub(convert, clause)


def predicate(body):
    proposed = re.fullmatch(r"(?:活动)?(?:先|就)?按\s*([0-9]{1,12})\s*件(?:卖|开卖|上架)(?:吧)?", body)
    if proposed:
        return "限量" + proposed[1] + "件"
    matched = COUNTED.fullmatch(body)
    if matched:
        tag = PHRASE.fullmatch(matched[1])
        if tag and not (tag["stock"] and body.endswith("吧")):
            return ("库存" if tag["stock"] else "限量") + matched[2] + "件"
    return body


def digits(text):
    """Accept one or two explicit and individually attributable quantities only."""
    rows = re.split(r"(?<=件)[ \t]*[，,；;]", text.strip(), maxsplit=1)
    result = []
    for row in rows:
        values = re.findall(r"(?:[0-9０-９]{1,12}|[零一二三四五六七八九十百千万两]{1,12})(?=[ \t]*件)", row)
        if len(values) != 1:
            return []
        result.append((row, values[0]))
    return result


# Whole-clause qualifiers. Never infer a fact from a retraction or a hypothetical.
HOLD = re.compile(
    r"(?:但(?:是)?|不过)?(?:有人说|有人提到|可能|不一定|据传|未经核查|尚未核查|"
    r"(?:仓库|仓管|库房)(?:尚未|还没|未|没有|没)(?:回复|核实|核对|确认)|"
    r"(?:如果|假如|假设)(?:下面|这些|以下)?(?:消息|数字|数据)?(?:是真的|属实)|"
    r"举个例子|举例说明|打个比方|(?:请)?(?:不要|别|不用)按(?:这个|这些|此|上述数据)(?:算|计算|执行)|"
    r"(?:这(?:条|个|些)?|上述|以上|前面|刚才的)?(?:消息|说法|数字|数据|数量|库存)?"
    r"(?:都|均|还)?(?:仅仅|只|仅)?(?:是|为)?"
    r"(?:猜的|猜测|推测|传言|传闻|假设|举例|估计|预估|未证实|不对|错了|错误|假的|有误|不可信|不能采信|不作数|已经作废|请忽略|作废))"
)
CHECK = re.compile(
    r"(?:这(?:些|个|条)?|以上|上述)?(?:情况|消息|数据|数字|说法|信息|数量)?"
    r"(?:都|真|真的)?(?:可信|属实|准确|可靠|没错|是真的|正确|没问题|可以确认)(?:吗|么|吧)"
)
