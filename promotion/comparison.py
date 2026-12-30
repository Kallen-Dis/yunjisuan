"""Read-only comparisons between two offers in the same promotion."""
import re
from dataclasses import replace

from .portfolio import backup_limits, interpret, preference_guard


NAMES = {"profit": "利润优先", "saving": "券费最低", "balance": "分散供货"}
QUESTION_CUE = r"[?？]|多少|哪款|怎么办|够不够|能否|哪种|吗"
PLAN = re.compile(
    r"(?P<profit>总?利润(?:优先|最高|最大化)|最赚钱|赚得最多|最高利润)"
    r"|(?P<saving>券费(?:最低|最少)|最低券费|最?省钱(?:优先)?|尽量少贴钱)"
    r"|(?P<balance>分散(?:供货|方案|分配)?|均衡(?:供货|方案|分配)?|各款均摊|把(?:销量|货)摊开卖)"
    r"|(?P<current>当前(?:方案|分配)?|现在(?:这个方案|的方案)?|已选方案)"
)
FIELDS = {"profit": "预计利润", "spend": "券费", "peak": "单款最大供货量"}
CUES = {
    "profit": r"利润|收益|赚|挣|净收入",
    "spend": r"券费|补贴|省|多花|少花|开销|支出|花费|费用|花销",
    "peak": r"单款|峰值|备货|供货压力|[多少]压.{0,4}货|备(?:上|出)?(?:多少|几)件|[多少]备|最多.{0,4}件",
}
LABELS = dict.fromkeys(("利润", "利润差", "收益", "收入", "亏损"), "profit")
LABELS.update(dict.fromkeys(("支出", "节省", "费用", "花费", "券费", "补贴", "开销"), "spend"))
LABELS.update(dict.fromkeys(("库存", "备货", "供货", "数量"), "peak"))


_OUTAGE_RANKING = re.compile(
    r"(?P<saving>(?:券费|发券成本)(?:最低|最少|优先|最小化)|省钱|最少钱|最低券费|(?:最省|节省|少花|少用)券费)"
    r"|(?P<profit>(?:总)?利润(?:最高|最大化?|优先)|最高利润|最赚钱|赚得最多)"
    r"|(?P<balance>分散(?:供货|分配|方案)?|均衡(?:供货|分配|方案)?|均摊|平均(?:分配|供货)|单款峰值最低|匀着卖|摊开卖)"
    r"|(?P<current>(?:仍|继续|照旧|依旧|还是)?(?:沿用|保留|照|按|用|维持|遵循|保持)"
    r"(?:原来|原先|原有|原|现在|现有|当前|之前|已选)的?(?:目标|优先级|偏好|排序|策略|方案|原则|标准))"
)


def outage_ranking(text, current, request, version):
    """Keep the requested ranking separate from the metric being asked about."""
    q = re.sub(r"\s+", "", text)
    # These conditions would require a different feasible set. The present
    # trial removes one SKU and keeps the campaign's other terms unchanged.
    fixed = r"(?:实际)?(?:券费(?!预算)|发券费用|用券金额|补贴支出|分配比例|各款件数|配比|占比)"
    if re.search(
        rf"{fixed}(?:仍然?|保持|维持|必须|需要|要|都|也)?(?:不变|一样|相同|不增加|不多花|不能增加)"
        rf"|(?:保持|保留|维持|沿用|按照?)(?:原来|原有|原|现有|当前|之前)?的?{fixed}(?!最低|最少|优先)"
        r"|(?:只|仅|至少|至多|最多|不少于|不超过|限定|必须|限)(?:保留|上架|使用|选用|选择|选|用|上|留|卖)?"
        r"(?:单|[两一二三四五六七八九十\d]+)(?:款|种|个商品|个产品)"
        r"|(?:预算|库存|余量|单价|可售量|可供量|供货量|目标|数量|限量|预留|成本|底线|券额|上架款数)"
        r"[^,，。；;利润券费]{0,5}(?:一半|减半|翻倍|加倍|打折|打[一二三四五六七八九\d]折|降低|上调|下调|降至|提高|减少|缩小|减到|涨|减去|改为|改成)"
        r"|(?:取消|禁用|不再|不用|不要|停发|禁止|不发|不能用|不许)(?:使用|发放|发|用)?(?:任何|所有)?"
        r"(?:优惠券|通用券|追加券|额外补贴|补贴|叠券|叠加)"
        r"|(?:追加券|通用券|补贴|优惠券)(?:也|都|已)?(?:停发|用完|取消|不用|不能用)"
        r"|(?:不变|保持|原有|原来|固定).{0,4}(?:比例|占比|配比)"
        r"|(?:券费|预算|补贴)(?:应当|要|必须|仍|需|需要)?(?:有剩余|留余量|用完|花完|用尽|维持原样|保持原样)"
        r"|(?:不|禁止|不要)(?:再)?(?:额外|另外|单独)(?:补贴|发券|加券|用券)"
        r"|(?:各款|每款)(?:优惠|券额|补贴)(?:相同|一致|一样)", q
    ):
        return None, "请先在“调整组合条件”中核对附加限制，再单独询问一款商品断供的影响。"
    goals = set()
    for match in _OUTAGE_RANKING.finditer(q):
        if re.search(r"(?:不|不要|不再|别|不必|无需|禁止|不用|不想|不允许|不考虑|排除)"
                     r"(?:再|优先|按|选|选择|用|采用|考虑|以|追求|继续){0,3}$", q[:match.start()]):
            return None, "请明确断供后要采用的分配目标。"
        goals.add(current if match.lastgroup == "current" else match.lastgroup)
    # Separate instructions from the metric requested. “利润会降多少” does
    # not mean the user wishes to lower profit. Reuse the campaign parser for
    # standalone instructions instead of treating new constraints as goals.
    for clause in re.split(r"[,，。；;]|(?:断供|停供|断货|缺货|没货|供不上)了?", q):
        if not clause or re.search(r"[A-Za-z？?]|多少|几件|能否|怎么办|够不够|吗|哪款|哪种", clause):
            continue
        if backup_limits(replace(request, preference=clause), version=version) is not None:
            return None, "请先核对上架款数、券种和券费限制，再试算断供影响。"
        if _OUTAGE_RANKING.search(clause):
            continue
        goal, route = interpret(clause, version=version)
        if route == "explicit":
            goals.add(goal)
        elif re.search(r"按|以.+为|优先|不许|不得|希望|要求|务必|必须|尽量|至少|最多|只用|只要|维持", clause):
            return None, "请先说明要按利润最高、券费最低还是分散供货试算，并在组合条件中核对其他限制。"
    if len(goals) > 1 or None in goals:
        return None, "请一次指定一个断供后的分配目标，可选利润最高、券费最低或分散供货。"
    return next(iter(goals), "profit"), None


def multiple_outages(text):
    """The backup solver removes one SKU per trial, never a group at once."""
    outage = r"(?:断供|停供|断货|缺货|没货|供不上|售罄)"
    plural = (r"(?:所有|全部|全体|全场|全线|整批|所有在售|所有上架)(?:的)?(?:商品|产品|款式|款)?"
              r"|(?:[两二三四五2-5多几]|好几)(?:种|个|款|类)(?:商品|产品)?")
    for clause in re.split(r"[,，。；;]", text):
        if re.search(r"分别|逐[款个一]|各自|单独|依次|每次一款", clause):
            continue
        if (re.search(rf"(?:{plural})(?:都|全|一起|同时|已经|突然|临时|出现|发生|也)*{outage}", clause)
                or re.search(rf"(?:同时|一起|全都|全部|都|全)(?:出现|发生|暂时)?{outage}", clause)
                or re.search(rf"{outage}(?:的)?(?:是|有|了)?(?:{plural})", clause)):
            return True
    return False


def revised_terms(text):
    """A new spending limit or voucher policy invalidates the current offers."""
    return bool(re.search(
        r"(?:新(?:的)?|另一个|不同的?|变更后的?|调整后的?|修改后的?)(?:预算|券额|优惠|补贴|限量|售价|成本|单价)"
        r"|预算(?:已|已经|突然|现在)?(?:不够|不足|有变|变了|变更|增加|减少|收紧|下调|上调|用尽)"
        r"|(?:停止|暂停|取消|不再|不需要|免去|不允许|禁止)(?:再|继续)?(?:发放?|使用|提供|叠加|给)"
        r"(?:任何|通用|追加|额外|优惠|折扣|满减|代金|现金)*(?:券|补贴|优惠)", text))


def changes_scope(text):
    """Distinguish changing the feasible set from comparing existing offers."""
    # Named objectives can occur alongside a new condition. In particular,
    # “利润最高” in a question is not permission to reuse the old optimum.
    q = PLAN.sub("", text).replace("能不能", "能否")
    # Look for a condition and the input it applies to in the same clause.
    # Do not treat “券费会减少多少” as an instruction to reduce the coupon.
    term = (r"券(?!费|成本|支出)|预算|券费|补贴|折扣|预留|保留量|库存|上架|供货量|可售量"
            r"|优惠|售价|成本|单价|限量|销量|目标数量|利润底线|单件利润"
            r"|(?:单|[一二两三四五六七八九十\d]+)(?:种|个|款|类)(?!方案|分配|目标|办法)")
    change = (r"(?:只|仅)(?:允许|许|能|可|准|让|用|发|给|保留|限|剩|卖|选|留|上)|至少|至多|必须|限于|限选"
              r"|不能(?!补|卖够|完成)|不许|不准|不得|禁止|不允许|不超过"
              r"|停用|停发|停掉|暂停|取消|禁用|关闭|不用|不发|不再|用光|用尽|发完|用完|花光|花完"
              r"|上调|下调|提高到|降低到|升到|降到|改为|改成|改变|调整|缩减|减半|砍半|一半|翻倍|加倍"
              r"|翻番|[翻加]了?[一二两三四五六七八九十\d]+倍|清零|需要有结余|需要留|留出")
    for clause in re.split(r"[,，。；;]", q):
        if re.search(term, clause) and re.search(change, clause):
            return True
    return False


def adds_constraint(text, request, version):
    """A question can include a new restriction in the same clause as its metric."""
    for clause in re.split(r"[,，。；;]|(?:断供|停供|断货|缺货|没货|供不上)了?", text):
        if not re.search(r"预算|券|补贴|上架|款数|余款|结余|余额", clause):
            continue
        # Preserve order and negation. Strip the *question* rather than skipping
        # the entire clause just because it ends in a question mark.
        condition = re.split(r"(?:的话|的情况下|时)?(?:还?能赚|能否|能不能|可以赚|总?利润(?:是|会|有|能)"
                             r"|要多花|要多付|预计利润|还能卖|够不够|怎么办|[？?])", clause, maxsplit=1)[0]
        if not condition:
            continue
        if re.search(r"(?:预算|券费|发券|补贴)(?:必须|还要|需|要|务必)(?:留有|有|保留)?(?:结余|余额|剩余|余量)"
                     r"|(?:必须|务必|只能|仅能|仅可|只许)(?:发放?|使用|用)(?:通用|追加|优惠)?券", condition):
            return True
        mandate = re.search(r"必须|务必|只能|只许|仅限|一律|一定要|不得|不许|禁止|不准", condition)
        if (backup_limits(replace(request, preference=condition), version=version) is not None
                or (mandate and preference_guard(condition, version=version) == "terms")):
            return True
    return False


def needs_new_terms(text):
    """A financial comparison is meaningful only at constant campaign terms."""
    # Remove explicit names so that switching to 券费最低 is never a change of coupon.
    rest = PLAN.sub("", text)
    outage = re.search(r"断供|停供|断货|缺货|没货|供不上", rest)
    if outage:
        # The cost change is an output of this simulation.
        rest = re.sub(r"(?:券费|补贴)(?:会)?(?:提高|降低|增加|减少)多少", "", rest)
    if re.search(
        r"(?:取消|停发|去掉|不再|不|没有|免除|调整|改|换|提高|降低|增加|减免|少发|多发)"
        r"(?:发放?|使用|提供|用|给|掉)?(?:任何|所有|一半)?(?:优惠券|通用券|追加券|券额|券费|预算|补贴|券)"
        r"|(?:优惠券|通用券|追加券|券额|券费|券|预算|补贴|成本|售价|利润底线|限量|总量|目标|数量)"
        r"(?:再|都|全部|分别)?(?:取消|减半|翻倍|加倍|调高|调低|提高|降低|不发|停发|少发|多发|为零|清零|变成|改为|改成|涨到|降到)"
        r"|无券|零补贴|打折|涨价|降价|换券", rest
    ):
        return True
    # Unknown financial assumptions must not fall through to the default
    # profit-vs-saving comparison. Named offers and outages have their own checks.
    return bool(not outage and not PLAN.search(text)
                and re.search(r"如果|假如|假设|若|要是|倘若|万一|一旦", text)
                and re.search(r"券|优惠|预算|补贴|利润|挣|赚|收入|费用|成本|开销", text))


def plan_total(text, *, conversational=False):
    """Recognize an absolute total for one offer, never a change or a difference."""
    if conversational:
        # Strip only a choice of an existing offer. Conditions and comparative
        # words must remain visible to the full matches below.
        text = re.sub(r"^(?:请问[,，]?)?(?:如果|假设|假如|要是|若)?(?:只|仅)?"
                      r"(?:改选|改用|改成|换成|换到|换用|保持|维持|考虑|沿用|还是|仍然)?", "", text)
        text = re.sub(r"^(?:按原条件[,，]|(?:按照?)?现在选的方案)", "当前方案", text)
    head = re.sub(r"^(?:请问[,，]?)?(?:按照?|选择?|采用|使用|用)?", "", text)
    named = PLAN.match(head)
    goal = named.lastgroup if named else "current"
    if named:
        head = head[named.end():]
    else:
        head = re.sub(r"^(?:这一?[个套种次份]|本次|刚才|目前|已选|现有)", "", head)
    head = re.sub(r"^(?:选中的|选的|的)?(?:方案|活动|组合|分配)?[,，]?的?", "", head)
    if conversational:
        if named:
            head = re.sub(r"^(?:来算|计算|的话|之后|后)[,，]?", "", head)
        head = re.sub(r"^那(?:么)?", "", head)
        head = re.sub(r"^(?:预计|一共|总共|合计|最终|实际){1,2}", "", head)
        head = re.sub(r"(?<=利润)加起来|(?<=券费)加起来", "", head)
        head = head.replace("总券费", "券费").replace("总利润", "利润")
        head = re.sub(r"^(?:发券|券费)(一共|总共|合计)?(?:要|需要|得)?(?:出|支付)", r"券费\1", head)
        if re.fullmatch(r"(?:要|需要|得)?(?:付|支付|花|支出)多少(?:钱|元)?(?:的)?券费[？?]?", head):
            return goal, "spend"
    head = re.sub(r"^(?:预计|一共|总共|合计)?", "", head)
    tail = r"(?:一共|总共|合计|预计)?(?:要|需要|得|能|可以)?(?:达到|为|是|有)?多少(?:元|钱)?[？?]?"
    if re.fullmatch(r"(?:总?利润(?:和|与|、)券费|券费(?:和|与|、)(?:预计)?总?利润)(?:分别|各)?" + tail, head):
        return goal, "both"
    if re.fullmatch(r"(?:总?利润|(?:能|可以)?(?:赚|挣)(?:到)?)" + tail, head):
        return goal, "profit"
    if (re.fullmatch(r"(?:发券|发放?优惠券|总?券费)(?:要|需要|得)?(?:花费|花|付|支出|用|准备)?" + tail, head)
            or re.fullmatch(r"(?:要|需要|得)?(?:准备|花|用|付|支出)?多少(?:元|钱)?券费[？?]?", head)):
        return goal, "spend"
    return None


def choice_difference(text, current):
    """Compare a proposed switch with the actual selection, without switching it."""
    terms = list(PLAN.finditer(text))
    if len(terms) != 1 or terms[0].lastgroup == "current":
        return None
    offer = terms[0]
    if not re.fullmatch(r"(?:请问[,，]?)?(?:如果|假设|假如|要是|若)?(?:仅|只)?"
                        r"(?:改选|改用|改成|改为|换成|换到|换用|选择?|使用|用|考虑|按照?)",
                        text[:offer.start()]):
        return None
    question = re.sub(r"^的?(?:方案|分配)?(?:之后|后|的话)?[,，]?", "", text[offer.end():])
    if not re.fullmatch(r"(?:预计)?(?:总?利润|总?券费)?(?:会|能|预计)?(?:相差|差|增减|增加|减少|"
                        r"多赚|少赚|省下|省|多花|少花|多付|少付|多|少)了?多少(?:元|钱)?[？?]?", question):
        return None
    fields = [k for k in ("profit", "spend") if re.search(CUES[k], question)]
    return [offer.lastgroup, current], question, fields, False


def general_comparison(text):
    """Do not substitute an unrelated pair for a named offer or a total."""
    return not PLAN.search(text) and re.search(
        r"比较|相比|对比|差(?:额|别|距|多少)|相差|哪个|哪种|哪套|[多少]多少|"
        r"少赚|多赚|多挣|少挣|多花|少花|省|划算|代价|取舍|增加|减少|多付|少付", text)


def pair(text, current, *, quantity_query=False):
    """Keep the operands grounded in the message, separate from the measure."""
    text = re.sub(r"\s+", "", text)
    if re.search(r"断供|停供|缺货|断货|没货|供不上|盘点|复点|售罄|库存|预算|折扣|优惠券|预留|限量"
                 r"|利润率|单价|单件|每件|销量|营业额|调高|调低|不要|撤回|取消|作废|不选|改成了|涨价|降价|百分|比例", text.replace("把销量摊开卖", "")):
        return None
    terms = list(PLAN.finditer(text))
    if len(terms) >= 3 and all(re.search(r"哪(?:款|种|个)(?:方案)?(?:更|最)?$", text[:m.start()]) for m in terms[2:]):
        terms = terms[:2]
    if len(terms) != 2:
        return None
    a, b = terms
    prefix, middle, tail = text[:a.start()], text[a.end():b.start()], text[b.end():]
    if not re.search(r"哪个|哪种|比|换|改用|改为|改成|和|跟|与|还是|转为|相对于?|相较于?|相差|对照", middle + tail + prefix):
        return None
    keys = [current if m.lastgroup == "current" else m.lastgroup for m in terms]
    if not all(k in NAMES for k in keys) or (keys[0] == keys[1] and a.lastgroup == b.lastgroup):
        return None
    if (re.search(r"换|改用|改成|改为|转为", middle)
            or re.search(r"(?:比起|相比于?|相较于?|相对于?)$", prefix)
            or (re.search(r"(?:跟|和|与)$", prefix) and "比" in middle)):
        keys.reverse()
    query = re.sub(r"^(?:的?(?:方案|办法|分法)|相比|比起来|比|[，,、]|到底|预计|能|会)*", "", tail)
    rest = prefix + middle + tail
    explicit = [k for k, cue in CUES.items() if re.search(cue, rest)]
    if quantity_query and "peak" not in explicit and re.search(r"(?:多少|几)件", rest):
        explicit.append("peak")
    # For conversational questions the model may suggest which figure to lead
    # with. Keep both financial figures when the wording is inconclusive.
    soft = re.search(r"落袋|进账|到手|烧钱|垫|开支|掏|贴钱|钱包|负担|压力|压货|压在|扛|集中|挤在", rest)
    if not explicit and re.search(r"压力|负担", rest) and not re.search(r"钱|资金|开支|垫|掏", rest):
        explicit = ["spend", "peak"]
    if not explicit and not soft and not re.search(r"钱|划算|差额|差多少|差别|值得|哪个更好|单品", rest):
        return None
    if re.search(r"压货|单品|集中|压在|挤在|扛", rest) and "peak" not in explicit:
        explicit.append("peak")
    return keys, query or rest, explicit, bool(soft)


def amount(key, cents):
    return f"{cents} 件" if key == "peak" else f"{cents/100:.2f} 元"


# A reference to a trial can carry its subject, never a new assumption.
# Consume only language describing the requested result. Unconsumed words may
# describe another warehouse, discount, cost or supply shock.
_FOLLOW_UP_WORDS = re.compile(
    r"按刚才(?:的|那种)(?:分配|情况|方案|结果)|刚才(?:的|那种)(?:分配|情况|方案|结果)|"
    r"按这个(?:结果|分配)|这样|这么算|这种情况下|那么?|原来的量|比现在|比当前|"
    r"原计划|原目标|剩下的货|其余的货?|其他货|余下的货|顶得住|够不够|能不能|够卖|交付|能否|"
    r"重新分配后|这回|全场|最后|变化|结果|能卖|可售|卖出|多出|还差|到手|降|少了|"
    r"补齐|补上|凑齐|凑到|凑够|完成|保证|困难|缺口|没着落|供货|供|凑|差|够|"
    r"怎么算|怎么|计算|得出|算法|为什么|为何|原因|如何|在哪|预计|估计|估算|"
    r"利润|券费|补贴|发券|落袋|开销|支出|赚头|赚|挣|掏|花费|花|倒贴|贴|"
    r"增加|减少|省下|省|相差|多少|几个|几件|有多大|一共|总共|合计|分别|算下来|大概|"
    r"还有|能够|可以|额外|[那还我需能会要得有是的了呢吗总剩多少到大元钱块件和及与，,？?]"
)


def _follow_up_remainder(text, conversational):
    if conversational:
        # Accept conversational filler only as complete phrases. New terms
        # (dates, other products, prices or costs) still stop the trial.
        text = re.sub(r"这回|这次|最后|我们|才能|就能|拿到|这样算|(?<!交)付(?=多少)|"
                      r"最多(?=能卖|能供)|净(?=赚)|几块钱?|几件货|出(?=多少件)|缺(?=几件|多少件)|节(?=省)", "", text)
    return _FOLLOW_UP_WORDS.sub("", text)


def trial_boundary(text, *, continuing, shared=False, conversational=False):
    """Return a clarification instead of quoting figures for a different trial."""
    # Both named plans and outage trials use the same prices and sales target.
    # Check these assumptions before a model can select a financial comparison.
    if re.search(r"(?:其余|其他|剩下|余下|别的).{0,8}(?:也|全|都).{0,6}(?:断|缺|卖完|没货|订完|订光|抢光|售罄|卖光)", text):
        return "只能分别试算单款断供。多款同时缺货时，原替代分配不再适用。"
    # “需要额外发券吗” asks about the existing cost. “再发一张券后” changes it.
    extra_terms = shared and re.search(
        r"[零一二两三四五六七八九十半几\d]+折|折后|折价|对折|打个折|原价|"
        r"买[一二两三四五六七八九十\d]+送|满[一二两三四五六七八九十百千元\d]*减|"
        r"(?:额外|另外|再|另行)(?:加|补|发|送|给|叠加)(?:放)?(?:每人|每单|每款)?"
        r"(?:一张|一份|一次|一轮)?(?:优惠券|追加券|通用券|补贴|券)(?!吗|么|嘛|呢|[？?]|$)|"
        r"(?:包装|仓储|运输|配送|物流|人工|快递|推广|营销|采购|平台)(?:成本|费用|开支|扣款)|"
        r"佣金|抽成|扣点|税金|税款|返利|退货|退款|补货后|半数|半量|翻倍|无券|不发(?:追加|优惠|通用)?券", text)
    if extra_terms or re.search(
                 r"(?<![券花])费(?!用)|含税|扣税|税后|赠品|赠送|退掉|"
                 r"半价|一半|减半|加倍|翻番|[几一二三四五六七八九十]成|少上|多上|"
                 r"不(?:计|算|叠|用)(?:优惠|追加|通用|补贴|券)|免券|撤掉|多发|少发|上调|调高|调低|"
                 r"忽略|不再计入|不含|不包括|不考虑|不计入|算上|加上|扣掉|另扣|另外收|额外收|"
                 r"西南|西北|东北|华北|华中", text):
        if shared:
            return "本次比较沿用已确认的活动条件，无法据此计算新条件下的结果。"
        return "这次试算只改变一款商品的供货情况。请先核对新条件，再重新试算。"
    if re.search(r"原本|原来预计|之前能|原来的组合|未断供前|不缺货时|目前真实|实际情况", text):
        if shared:
            return "请说明要查当前方案、之前的方案还是断供后的试算结果。"
        return "请明确要查当前方案还是断供后的试算结果。"
    if re.search(r"(?:平均|每件|每款)(?:能赚|赚|利润|券费)|(?:利润|券费)平均", text):
        if shared:
            return "本次比较按整份方案计算总利润和总券费，不能直接回答平均值或各款明细。"
        return "断供试算提供整份分配的预计总利润和总券费，请明确要核对的总额。"
    if continuing and _follow_up_remainder(text, conversational):
        return "请单独询问刚才试算的供货量、券费或利润。如需更改条件，请先调整组合条件。"
    return ""


def last_outage(session, text, *, conversational=False):
    """Resolve an omitted subject only within an uninterrupted single-SKU trial."""
    if (not session.history or session.pending_sources or not session.selected
            or session.history[-1]["event"]["kind"] != "message"
            or session.history[-1]["upto"] != len(session.trace.records) - 1):
        return None
    # No new SKU, values, warehouse, named goal or edits. A short question
    # about the selected plan itself must still use the ordinary totals path.
    short_question = (conversational and len(text) <= 30
                      and re.search(r"多少|几件|几块|吗|呢|[?？]", text)
                      and not _follow_up_remainder(text, True))
    if not short_question and not re.fullmatch(
            r"(?:那(?:么)?|这样|这么算|这种情况下|按刚才(?:的|那种)(?:分配|情况|方案|结果)|"
            r"刚才(?:的|那种)(?:分配|情况|方案|结果)|按这个(?:结果|分配)|(?=还差多少件))"
            r"[,，]?[\u4e00-\u9fff]{1,30}[?？]?", text):
        return None
    if re.search(r"当前|实际|原方案|原分配|原价|原先|原来的?(?:利润|券费|分配|方案)|换|断供|缺货|没货|卖光|库存|调整|改|另|撤|恢复|"
                  r"如果|假设|万一|要是|若|取消|不发|停|追加|预留|上限|上架|预算|达标|最低|最高|"
                  r"优先|分散|平均|每|单件|单价|利润率|发货|配送|运费|税|成本|收入|售价|订单|"
                  r"明天|时间|折扣|退款|翻倍|客单|人工|降价|涨价|[零一二两三四五六七八九十百千]+[件元款折]", text):
        return None
    topic = re.search(r"利润|赚|挣|到手|落袋|花|掏|券费|发券|贴|钱|开销|支出|"
                      r"几件|多少件|缺口|够|凑|补齐|能完成|交付|顶得住", text)
    if not topic and not (short_question and re.search(r"补上|供货|能卖|省多少|(?<!交)付多少", text)):
        return None
    start = session.history[-2]["upto"] if len(session.history) > 1 else 0
    turn = session.trace.records[start:session.history[-1]["upto"]]
    if not turn or turn[-1]["id"] != session.last or turn[-1]["kind"] != "message":
        return None
    route = next((r for r in turn if r["kind"] == "question_route"), None)
    if not route or not route["data"].get("reviewer"):
        return None
    sku, goal = route["data"].get("sku"), route["data"].get("outage_goal")
    if sku not in session.selected["units"] or goal not in NAMES or goal == "current":
        return None
    # The witness must be an actual inventory result, not a model label.
    if any(r["kind"] == "message" and r["data"].get("role") == "inventory"
           and isinstance(r["data"].get("value"), list) and len(r["data"]["value"]) == 1
           and r["data"]["value"][0].get("sku") == sku for r in turn):
        return sku, goal, route["id"]
    return None


def explain_outage(session, sku, goal, text):
    """Reconcile the requested trial totals or their changes, item by item."""
    if not re.search(r"为什么|为何|(?:怎么|如何)(?:计?算|得)|差在哪|原因|算法", text):
        return ""
    current = session.selected
    trial, = session.outage_cases(sku, goal=goal)
    other = trial["backup"]
    if not other:
        return ""
    cost = re.search(r"券费|补贴|花|掏|发券|开销|支出", text)
    profit = re.search(r"利润|赚|挣|到手|落袋", text)
    fields = [f for f, wanted in (("spend", cost), ("profit", profit)) if wanted]
    if not fields:
        return ""
    change = re.search(r"差额|差在哪|变化|减少|增加|下降|上升|多[花掏赚付贴挣]|少[花掏赚付贴挣]|省|为什么|为何|原因", text)
    return "".join(_item_math(session, other, current if change else None, f) for f in fields)


def _item_math(session, other, current, field):
    key = "margin" if field == "profit" else "coupon"
    if current is None:
        rows = [(item, n, session.rows[item][key]) for item, n in sorted(other["units"].items())]
        total = sum(n * unit for _, n, unit in rows)
        if total != other[field]:
            raise ValueError("逐款复算与方案总额不符。")
        terms = " + ".join(f"{item}（{n} 件 × {unit / 100:.2f} 元/件）" for item, n, unit in rows)
        return f"替代方案的{FIELDS[field]}为 {terms} = {total / 100:.2f} 元。"
    changes = []
    total = 0
    for item in sorted(set(current["units"]) | set(other["units"])):
        units = other["units"].get(item, 0) - current["units"].get(item, 0)
        if units:
            delta = units * session.rows[item][key]
            total += delta
            changes.append(f"{item} {'多' if units > 0 else '少'} {abs(units)} 件"
                           f"（{delta / 100:+.2f} 元）")
    if total != other[field] - current[field]:
        raise ValueError("逐款复算与方案差额不符。")
    return f"按商品分解{FIELDS[field]}差额，" + "，".join(changes) + "。"


def compare(session, tape, operands, *, direct_totals=False, include_amounts=False):
    keys, question, explicit, soft = operands
    first, second = keys
    plans = [session.options[k] for k in keys]
    # Reserve a later change of choice even when round-robin burns idle turns.
    room = session.parent["budget"] - session.turns

    def fits(order):
        return all(session.review_cost([*order, "planner", nxt, "planner"]) <= room
                   for nxt in ("inventory", "pricing"))

    def reviewers(fields):
        return list(dict.fromkeys("inventory" if k == "peak" else "pricing" for k in fields))

    fields = explicit or ["profit", "spend"]
    required = reviewers(fields)
    if not fits(required) and not fits(required[::-1]):
        session.last = session.say("planner", "剩余回合不足以比较方案并保留重新选择的机会。当前方案未变。",
                                   dict(reviewer=None), [session.event, session.last])
        return True
    # One explicitly named total for each offer leaves no ordering decision
    # for the model. Keep the normal vote for differences or mixed measures.
    itemized = False
    if direct_totals and len(explicit) == 1:
        measure, count = re.subn(r"分别|各自?", "", question, count=1)
        itemized = bool(count and plan_total(measure) == ("current", explicit[0]))
    vote = None
    if not itemized:
        vote = tape.label("分类：赚、挣、收入=利润；花、付、掏、省、费用=支出；数量、备货=库存。只输出分类。",
                          question, [("能多赚几块？", "利润"), ("要花多少钱？", "支出")], record_limit=True)
    proposed = LABELS.get((vote or "").strip("。！! "))
    if soft and not explicit and ((proposed == "profit" and re.search(r"烧钱|开支|垫|掏|贴钱", question))
                                  or (proposed == "spend" and re.search(r"落袋|进账|到手", question))):
        proposed = None
    focus = proposed if proposed in fields else None
    if focus:
        fields = [focus] + [k for k in fields if k != focus]
    order = reviewers(fields)
    if not fits(order):
        order.reverse()
    ref = session.trace.add("question_route", dict(reply=vote, reviewer=order[0], roles=order,
                            plans=keys, measures=fields, question=question, model_focus=focus),
                            [session.event, session.last, session.scope, session.capacity_ref, *session.active.values()])
    messages = []
    delta = {}
    for role in order:
        measures = [k for k in fields if (k == "peak") == (role == "inventory")]
        d = session.dispatch(role, "核对两种分配的" + "和".join(FIELDS[k] for k in measures), [ref])
        evidence = {}
        lines = []
        for key in measures:
            x, y = (plan[key] for plan in plans)
            evidence[key] = [x, y]
            delta[key] = x - y
            lines.append(f"{FIELDS[key]}，{NAMES[first]}为 {amount(key, x)}，{NAMES[second]}为 {amount(key, y)}")
        messages.append(session.say(role, "；".join(lines) + "。", evidence, [d]))
    d = session.dispatch("planner", "按提问中的方案核对差额", messages)
    parts = []
    for key in fields:
        diff = delta[key]
        parts.append(FIELDS[key] + ("相同" if not diff else ("多 " if diff > 0 else "少 ") + amount(key, abs(diff))))
    statement = (f"{NAMES[first]}与{NAMES[second]}相比，" + "，".join(parts) + "。"
                 if first != second else f"当前选的就是{NAMES[first]}方案，两者没有差额。")
    if soft and not explicit and focus and first != second and delta[focus]:
        # State the criterion explicitly. A preference is not an approval.
        better = first if (delta[focus] > 0) == (focus == "profit") else second
        other = second if better == first else first
        criterion = "预计利润多" if focus == "profit" else "券费少"
        sign = 1 if better == first else -1
        trade = fields[1]
        cost = sign * delta[trade]
        effect = "相同" if not cost else ("多 " if cost > 0 else "少 ") + amount(trade, abs(cost))
        statement = (f"{NAMES[better]}与{NAMES[other]}相比，{criterion} "
                     f"{amount(focus, abs(delta[focus]))}，{FIELDS[trade]}{effect}。")
    if itemized:
        key = explicit[0]
        totals = "，".join(f"{NAMES[k]}方案为 {amount(key, plan[key])}" for k, plan in zip(keys, plans))
        statement = f"按{FIELDS[key]}计算，{totals}。" + statement
    elif include_amounts:
        # A change of offer may ask for the resulting totals, not just the delta.
        metric = plan_total(re.sub(r"分别|各自?", "", question, count=1), conversational=True)
        if metric and metric[0] == "current":
            requested = ["spend", "profit"] if metric[1] == "both" else [metric[1]]
            if set(requested) <= set(fields):
                totals = []
                for k in dict.fromkeys(keys):
                    values = "，".join(FIELDS[m] + " " + amount(m, session.options[k][m]) for m in requested)
                    totals.append(f"{NAMES[k]}方案的{values}")
                statement = "；".join(totals) + "。" + statement
    if "peak" in fields and first != second:
        statement = f"两种方案的总量均为 {session.req.quantity} 件。" + statement
    session.last = session.say("planner", statement + "本次只做比较，当前方案未变。",
                               dict(reviewer=order[0], plans=keys, delta=delta), [d, *messages])
    return True
