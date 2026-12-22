"""Policy 7. Full clauses only: normalise availability, uncertainty and attribution."""
import re

# A numeric statement about remaining units is distinct from a proposed sale limit.
_FREE = re.compile(
    r"(?:目前|现在|当前|实际|眼下|目前实际|现在实际)?"
    r"(?:(?:可售|可用|剩余)?库存|可售量|可用量|可售数量|现货|可用|可售)?"
    r"(?:目前|现在|实际|当前)?"
    r"(?:只剩下?|仅剩下?|还剩下?|还有|剩下|仅有|只有|还只剩|还只有|只剩余|就剩下?|仅余|剩余|仅剩余|只余|还余|剩|为|是|有)"
    r"\s*([0-9]{1,12})\s*件"
)
_POINT = r"(?:这|那|刚才(?:的)?|以上|上述|上面|前面|前述|此前|上边|前边|刚刚(?:的)?|以上的|上述的|以下|下面|下列)?"
_COUNT = r"(?:这|那|上|前)?(?:[一二三四五六七八九十两0-9]+|几)?(?:个|条|项|组|处|种|点|句|段)?"
_SUBJECT = r"(?:的)?(?:所有|全部|这些|两项|两条)?(?:相关|实际|库存|商品)?(?:消息|数据|数字|数值|信息|说法|内容|结果|数量|判断|结论|传言|情况|描述|报价|主张|记录|陈述|指标|假设)?"
_ADVERB = r"(?:目前|现在|暂时|其实|实际|暂|还|尚|仍|都|均|全|全部|也|都还|并){0,3}"
_UNCHECKED = (
    r"(?:(?:(?:未|不曾|没(?:有)?)(?:经过?|得到|获得|完成|通过|被|能)?|尚待|待|有待|需要?|亟待)"
    r"(?:(?:仓库|仓管|库房|现场|人工|系统|业务|本人|主管|负责人|有关人员)(?:的)?)?"
    r"(?:正式|最终|再次|进一步|独立|实际|完全|真实|明确)?"
    r"(?:核验|审核|检查|核实|验证|证实|核查|确认|核对|查证|复核|认证|确定|落实)|"
    r"不确定|不可靠|不准确|尚存疑问|有待商榷|存疑|没有依据|缺少依据|没有凭据|已过期|作废|不属实|说错了|记错了|发错了|报错了|不是真的|说错|记错|报错|"
    r"请勿采信|不要采信|不能采信|不要采用|不要按此执行|仅供参考|请忽略|不作数)"
)
_SPECULATIVE = (
    r"(?:只|仅|纯|完全)?(?:是|为|属|属于)?(?:一个|一种|一些)?(?:随口|随便|瞎|我(?:个人)?的|个人的?|初步|临时|粗略)?"
    r"(?:假设|假定|设想|假想|举例|例子|示例|猜测|猜想|猜的|推测|传言|传闻|道听途说|听说的|估计|估算|预估|预测|模拟|虚构|测试数据|假数据|假设值)(?:的|而已)?"
)
QUALIFIER = re.compile(
    rf"(?:但(?:是)?|不过|注意|说明|提醒)?(?:前者|后者|利润|单件利润|限量|拟售数量)?{_POINT}{_COUNT}{_SUBJECT}{_ADVERB}"
    rf"(?:{_UNCHECKED}|{_SPECULATIVE})(?:啊|哦|呢|的|罢了)?"
)
RUMOUR = re.compile(
    r"^(?:(?:同事|朋友|同学|有人|别人)(?:说|讲|提到)|听(?:说|(?:同事|同学|朋友|别人|人|业务|仓库|仓管|店员|他们|他|她|小道消息)(?:说|讲|提到))|"
    r"据(?:说|传|传闻)|据(?:同事|店员|仓管|朋友)说|有人(?:说|提到|猜测)|听到消息说|"
    r"假设|假如|假定|假想|如果|比方说|举例来说|猜测|据估计|好像|也许|可能|或许|似乎|未经证实)"
)
# Explicit backward scope can span lines, but must stop at a new paragraph.
FOOTER = re.compile(
    r"(?:^|(?<=[。！？!?\n；;，,]))[ \t]*(?:以上|上述|这些|前述|上面|前面|刚才|刚刚|这[一二三四五六七八九十两0-9几]+[项条个句]|"
    r"(?<![，,])(?:前者|后者)|上一[条项句]|上条|这条|这项|这句|[两二三四五六七八九十2-9]+[项条个句])[^。！？!?\n，,；;：:]{0,42}(?=[。！？!?\n；;，,]|$)"
)


def availability(body):
    matched = _FREE.fullmatch(body)
    if matched and not body.startswith(("为", "是")):
        return "库存" + matched[1] + "件"
    return body


# A numbered qualification should not erase unrelated facts earlier in the paragraph.
_NUMBERED = re.compile(
    r"^(?:以上|上述|前述|这些|上面|刚才|前面|这|上)?([1-9一二两三四五六七八九十])([条项个句])"
)
_NUMBERS = dict(zip("一二三四五六七八九十", range(1, 11)), 两=2)
_METRIC = re.compile(r"[0-9０-９零一二三四五六七八九十百千万两]\s*[件元]")


def scope_start(previous, note):
    numbered = _NUMBERED.match(note)
    if note.startswith(("前者", "后者")):
        hits = [m.start() for m in re.finditer(r"[^。！？!?\n；;，,]+", previous) if _METRIC.search(m[0])]
        return hits[-1] if note.startswith("后者") and len(hits) == 2 else 0
    one = note.startswith(("这条", "上条", "这项", "这句", "刚才说错", "刚才报错", "刚才记错"))
    if not (numbered or one):
        return 0
    n = 1
    if numbered:
        token = numbered[1]
        n = int(token) if token.isascii() else _NUMBERS[token]
    # A single retraction or a sentence count covers all linked clauses of that sentence.
    groups = r"[^。！？!?\n；;]+" if one or numbered[2] == "句" or n == 1 else r"[^。！？!?\n；;，,]+"
    starts = [m.start() for m in re.finditer(groups, previous) if _METRIC.search(m[0])]
    return starts[-n] if n <= len(starts) else 0


def scoped_indexes(label, parts, linked):
    """Resolve a local reference only when explicit units identify its target."""
    rows = [i for i in linked if _METRIC.search(parts[i])]
    if label.startswith(("前者", "后者")) and len(rows) == 2:
        return [rows[0 if label.startswith("前者") else -1]]
    if label.startswith(("利润", "单件利润", "库存", "限量", "拟售数量")):
        if label.startswith(("利润", "单件利润")):
            target = r"利润|毛利"
        elif label.startswith("库存"):
            # The proposed sale quantity relies on the same stock check.
            target = r"件\s*(?:吧)?$"
        else:
            target = r"限量|拟售|先放|上架"
        hit = [i for i in rows if re.search(target, parts[i])]
        if hit:
            return hit
    return linked


# Treat a standalone qualifier of the final sentence like its comma-linked form.
# Leave an independent pair of sentences to the paragraph scope logic.
_AFTER = re.compile(
    r"([。!！;；])([ \t]*(?:前者|后者|利润|单件利润|库存|限量|拟售数量|尚未|还未|未经|未核|未确认|未证实|仅供参考|仅是|只是|请勿采信|请忽略)[^。！？!?\n，,；;：:]{0,36})(?=[。！？!?\n；;]|$)"
)


_PLAIN_HEADER = re.compile(
    r"^([ \t]*)(?:当前|商品|可售)?库存(?:情况|清单|明细)?(?:如下)?[：:][ \t]*(?=(?:商品)?[A-Za-zＡ-Ｚａ-ｚ]|$)", re.M
)
_PAIR = re.compile(
    r"([。；;，,])[ \t]*(前者|后者)([^。！？!?\n，,；;]{1,24})[，,；;][ \t]*(前者|后者)([^。！？!?\n，,；;]{1,24})(?=[。！？!?\n；;]|$)"
)
_CERTAIN = re.compile(r"(?:已经?|刚刚?|已被|确认已|完成)(?:核实|确认|证实|核验|核对|验证|查证)(?:过|了)?")


def _pair_note(m):
    if m[2] == m[4] or "\n" in m[0]:
        return m[0]
    a, b = (re.sub(r"\s+", "", m[i]) for i in (3, 5))
    if QUALIFIER.fullmatch(a) and QUALIFIER.fullmatch(b):
        return m[1] + "这两项未核实"
    if QUALIFIER.fullmatch(a) and _CERTAIN.fullmatch(b):
        return m[1] + m[2] + a
    if QUALIFIER.fullmatch(b) and _CERTAIN.fullmatch(a):
        return m[1] + m[4] + b
    return m[0]


def attach_qualifiers(text):
    # Do not create a blank line: a generic caption must preserve the current warehouse.
    text = _PLAIN_HEADER.sub(lambda m: m[1] if m.end() < len(text) and text[m.end()] != "\n" else "清单：", text)
    text = _PAIR.sub(_pair_note, text)

    def join(m):
        label = re.sub(r"\s+", "", m[2])
        if QUALIFIER.fullmatch(label):
            previous = re.split(r"[。！？!?\n；;]", text[:m.start()])[-1]
            count = len(_METRIC.findall(previous))
            if count and (count == 2 or not label.startswith(("前者", "后者"))):
                return "，" + m[2]
        return m[0]
    return _AFTER.sub(join, text)
