"""Read-only comparisons between two offers in the same promotion."""
import re
from dataclasses import replace

from .portfolio import backup_limits, interpret


NAMES = {"profit": "利润优先", "saving": "券费最低", "balance": "分散供货"}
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


def compare(session, tape, operands):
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
    if "peak" in fields and first != second:
        statement = f"两种方案的总量均为 {session.req.quantity} 件。" + statement
    session.last = session.say("planner", statement + "本次只做比较，当前方案未变。",
                               dict(reviewer=order[0], plans=keys, delta=delta), [d, *messages])
    return True
