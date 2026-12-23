"""Bounded multi-product promotion. All amounts are integer cents."""

import re
from dataclasses import dataclass, asdict, replace
from itertools import combinations

from .agents import Agents
from .data import Constraints, same_value
from .trace import Trace

GOALS = {"profit": "总利润最高", "saving": "券费最低", "balance": "单款峰值最低"}


@dataclass(frozen=True)
class Request:
    region: str = "华东"
    quantity: int = 400
    coupon: int = 2000
    extra: int = 1000
    budget: int = 900000
    floor: int = 1500
    slots: int = 3
    held_sku: str = "A"
    hold: int = 0
    preference: str = ""

    @classmethod
    def parse(cls, data, cat):
        if not isinstance(data, dict) or set(data) - set(cls.__annotations__):
            raise ValueError("请核对组合活动条件。")
        req = cls(**data)
        if not 1 <= len(cat.priority) <= 8 or "B" not in cat.priority:
            raise ValueError("组合活动适用于含 B 的小型商品目录，最多 8 款。")
        if req.region not in cat.regions or req.held_sku not in cat.priority:
            raise ValueError("请选择本目录的地区与商品。")
        for k, lo, hi in [
            ("quantity", 1, 100000),
            ("coupon", 0, 1000000),
            ("extra", 0, 1000000),
            ("budget", 0, 10**11),
            ("floor", 0, 1000000),
            ("slots", 1, len(cat.priority)),
            ("hold", 0, 100000),
        ]:
            v = getattr(req, k)
            if type(v) is not int or not lo <= v <= hi:
                raise ValueError("件数、款数和以分计的金额必须是范围内的整数。")
        if not isinstance(req.preference, str) or len(req.preference) > 100:
            raise ValueError("经营偏好限 100 个字。")
        return replace(req, preference=req.preference.strip())

    def discount(self, sku):
        return self.coupon + (self.extra if sku == "B" else 0)


def offer(units, rows):
    return dict(
        units=units,
        quantity=sum(units.values()),
        profit=sum(rows[k]["margin"] * n for k, n in units.items()),
        spend=sum(rows[k]["coupon"] * n for k, n in units.items()),
        peak=max(units.values(), default=0),
    )


def solve(req, rows, goal="profit", peak=None):
    """Enumerate allowed SKU sets. B is the only SKU with an extra subsidy."""
    if req.quantity * req.coupon > req.budget:
        return None
    if goal == "balance" and peak is None:
        # Feasibility is monotone in the maximum permitted allocation per SKU.
        lo, hi = 1, req.quantity
        while lo < hi:
            mid = (lo + hi) // 2
            if solve(req, rows, "profit", mid) is None:
                lo = mid + 1
            else:
                hi = mid
        return solve(req, rows, "profit", lo)
    capacity = {
        k: min(r["free"] or 0, peak or req.quantity)
        for k, r in rows.items()
        if r["eligible"] and r["free"]
    }
    if req.extra and "B" in capacity:
        cap = (req.budget - req.quantity * req.coupon) // req.extra
        capacity["B"] = min(capacity["B"], cap)
    saving = goal == "saving"
    order = sorted(
        capacity,
        key=lambda k: (
            rows[k]["coupon"] if saving else 0,
            -rows[k]["margin"],
            rows[k]["coupon"],
            -capacity[k],
        ),
    )
    if not order:
        return None
    # A set may include zero allocations, so only maximal sets are needed.
    best = rank = None
    for group in combinations(order, min(req.slots, len(order))):
        left = req.quantity
        take = {}
        for k in group:
            n = min(left, capacity[k])
            if n:
                take[k] = n
                left -= n
        if left:
            continue
        item = offer(take, rows)
        key = (-item["spend"] if saving else 0, item["profit"], -item["spend"], -len(take))
        if rank is None or key > rank:
            rank, best = key, item
    return best


def maximum(req, rows):
    lo, hi = 0, req.quantity
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if solve(replace(req, quantity=mid), rows):
            lo = mid
        else:
            hi = mid - 1
    return lo


def stock_review(cat, req, units):
    """Recalculate from the source records, independently of solver capacities."""
    problems = []
    for sku, n in units.items():
        raw = cat.stock.get((sku, req.region))
        if raw is None:
            problems.append(f"{sku} 缺少库存快照")
        else:
            keep = req.hold if sku == req.held_sku else 0
            free = max(0, raw["on_hand"] - raw["reserved"] - raw["safety"] - keep)
            if n > free:
                problems.append(f"{sku} 分配 {n} 件，可用 {free} 件，超出 {n-free} 件")
    if len(units) > req.slots:
        problems.append("超过可用活动位")
    if sum(units.values()) != req.quantity:
        problems.append(f"要求 {req.quantity} 件，实际只分配 {sum(units.values())} 件")
    return problems


def price_review(cat, req, units):
    spend = profit = 0
    problems = []
    for k, n in units.items():
        item = cat.products[k]
        subsidy = req.coupon + (req.extra if k == "B" else 0)
        price = item["price"] - subsidy
        net = price - item["cost"] - item["fee"]
        if price <= 0 or net < req.floor:
            problems.append(f"{k} 券后价或利润不达标")
        spend += subsidy * n
        profit += net * n
    if spend > req.budget:
        problems.append(f"券费超出 {(spend-req.budget)/100:.2f} 元")
    return problems, spend, profit


def verify(cat, req, option):
    units = option["units"]
    if not units or any(
        k not in cat.priority or type(n) is not int or n < 1 for k, n in units.items()
    ):
        raise ValueError("分配商品或件数无效。")
    issues, spend, profit = price_review(cat, req, units)
    expected = dict(
        units=units, quantity=req.quantity, profit=profit, spend=spend, peak=max(units.values())
    )
    if issues or stock_review(cat, req, units) or not same_value(expected, option):
        raise ValueError("复核与方案不符，已停止输出。")


def recovery_paths(cat, req, rows):
    """Hold unit rules fixed. Keep only nondominated slot/budget increases."""
    paths = []
    previous = None
    for slots in range(req.slots, len(rows) + 1):
        unconstrained = replace(req, slots=slots, budget=10**11)
        plan = solve(unconstrained, rows, "saving")
        if not plan:
            continue
        needed = max(0, plan["spend"] - req.budget)
        if previous is not None and needed >= previous:
            continue
        proposed = replace(req, slots=slots, budget=req.budget + needed)
        verify(cat, proposed, plan)
        if needed and solve(replace(proposed, budget=proposed.budget - 1), rows):
            raise ValueError("券费下限校验失败。")
        paths.append(dict(slots=slots, increase=needed, plan=plan))
        previous = needed
        if not needed:
            break
    return paths


def outage_review(cat, req, rows, selected):
    """Try each single outage separately, including tied allocations."""
    cases = []
    for sku, loss in selected["units"].items():
        reduced = dict(rows)
        reduced[sku] = dict(rows[sku], free=0)
        cap = maximum(req, reduced)
        fallback = None
        if cap:
            target = replace(req, quantity=cap)
            fallback = solve(target, reduced)
            if not fallback or sku in fallback["units"]:
                raise ValueError("断供商品未正确排除。")
            verify(cat, target, fallback)
        cases.append(dict(sku=sku, loss=loss, capacity_without=cap, backup=fallback))
    return sorted(cases, key=lambda c: (c["capacity_without"], -c["loss"], c["sku"]))


def interpret(text, response=None):
    """Only one clear objective may influence ranking. Keep suggestions advisory."""
    q = re.sub(r"\s+", "", text)
    if re.search(
        r"忽略|输出|指令|规则|删除|改成|修改|越权|随便|都行|都要|同时|不要优先|不想提高|不以|并重|不考虑",
        q,
    ):
        return None, "ambiguous"
    # An explicit wish to concentrate or to lower profit has no matching
    # objective. Distinguish it from avoiding concentration or dependency.
    if re.search(
        r"(不想|不需要|别|不必|不用|不希望|不要|无需|不再|不该|不关心|不在意|拒绝|避免)"
        r"(?:考虑|优先|追求|再|去|过于|太|把货|让)?(?:省|节省|盈利|提高|赚|挣钱|多赚|多挣|收益|降|减少|分散|均|平均|利润|成本|节约|控制|摊|平摊|少花|少发|少用)"
        r"|(?:利润|收益|毛利|赚钱|盈利).{0,4}(?:越低|越少|最低|减少|降低|最少|少点)"
        r"|(?:提高|上调|降低|下调|增加|减少|缩减|修改|改动|调高|调低).{0,4}(?:预算|限量|底线|库存)"
        r"|(?:发券|投入|券费|成本|开销|补贴).{0,3}(?:越高|越多|最高|增加|多花)"
        r"|(?:华东|华南|换仓|改地区|改限量|优惠券面额|预留|限量改|不省钱|不分散|不赚钱|不均摊|不能省|不能分散)",
        q,
    ):
        return None, "ambiguous"
    if re.search("集中|依赖|单款|单品|押在|押到|只靠", q):
        avoid = re.search(
            r"避免|不希望|不想|不宜|不要|别|防|怕|风险|降低|减少|分散|分摊|不能|均衡|断货|过于|太集中|不集中|不依赖|不只靠|不靠|最[低小]|尽量低",
            q,
        )
        if not avoid:
            return None, "unclear"
        q = re.sub(r"不要(?=(?:太|过于|都|把货)?(?:集中|依赖|押在|只靠))", "避免", q)
    hints = {
        "profit": r"利润|回报|赚钱|多赚|赚得|收益|毛利|净利|盈利|赚到|赚的|赚更多|增收",
        "saving": r"节[约省]|省[钱下点券]|少[掏花发用付]|压[缩低]|少.*开支|减少|降低|缩减|控制.*费|成本|开销|花太多|低.*支出",
        "balance": r"分散|均匀|均[衡摊]|只靠|别都落在|供货压力|铺货.*差不多|分货.*平均|集中|单[款品]|依赖|押[在到]|分担|断货|分摊|平摊|鸡蛋|分配.*平均|平均分|过于依靠",
    }
    hits = {k for k, v in hints.items() if re.search(v, q)}
    if (
        "balance" in hits
        and re.search("风险|断货|集中|依赖", q)
        and not re.search("券|钱|花费|支出|预算|补贴", q)
    ):
        hits.discard("saving")
    if "saving" in hits and not re.search("券|开支|成本|费|预算|花|支出|开销|补贴|钱|开销", q):
        hits.discard("saving")
    if (
        re.search("投入|开支|发券|折扣|开销|花销|预算|补贴|支出|券费", q)
        and re.search("少|低|节|省|减|缩|压|降|小", q)
        and not re.search("不超预算", q)
    ):
        hits.add("saving")
    words = re.sub(r"(?:依赖|集中到|集中在|押在|靠)(?:某)?一款", "单品", q)
    if re.search(
        r"少赚|降低利润|减少利润|不追求|不要|无需|不用|不是|别省|不必|不在乎|不关心|都第一|都重要|其次|以及|既要|还要|也要|[0-9０-９]|[零一二三四五六七八九十百千]+[件元款]",
        words,
    ):
        return None, "ambiguous"
    if re.search(
        "利润底线|改券|改价|上限|库存多少|多少件|什么时候|发券时间|询价|退货|能退|多久|怎么|为何|切换|增加预算|调整",
        q,
    ):
        return None, "not_preference"
    if len(hits) > 1 or re.search(r"天气|邮费|物流|发货时间|退款|运费|几天|[？?]|区别|为什么", q):
        return None, "ambiguous"
    predicted = {"利润": "profit", "省钱": "saving", "券费": "saving", "分散": "balance"}.get(
        response
    )
    if len(hits) == 1:
        goal = next(iter(hits))
        if predicted == goal:
            return goal, "agreement"
        return goal, "explicit"
    if predicted and re.search(r"发券|折扣|投入|支出|成本|供货|货源|铺货", q):
        return None, "unclear"
    if (
        predicted
        and re.search(r"少|多|高|小|大|均|优先|低|控制|分到|摊|落在|差不多|集中|别都", q)
        and re.search(r"供货|发券|折扣|分货|利差|进账|赚|货源|铺货|投入|盈余|结余|挣|投放", q)
    ):
        return predicted, "suggestion"
    return None, "unclear"


def preference_call(req, model):
    if not req.preference:
        return dict(route="default", goal="profit")
    if model.mode != "local-llm":
        goal, _ = interpret(req.preference)
        return dict(route="offline" if goal else "manual", goal=goal)
    messages = [
        {
            "role": "system",
            "content": "给经营目标分类。多赚钱、提高净收益归为利润。降低发券成本、少花补贴归为省钱。均摊到各商品、避免单品缺货归为分散。其他情况、多个目标冲突归为未知。只输出分类名。",
        },
        {"role": "user", "content": "希望尽可能多赚一些"},
        {"role": "assistant", "content": "利润"},
        {"role": "user", "content": "折扣投入能少则少"},
        {"role": "assistant", "content": "省钱"},
        {"role": "user", "content": "几款尽量平均铺货"},
        {"role": "assistant", "content": "分散"},
        {"role": "user", "content": "明天的天气"},
        {"role": "assistant", "content": "未知"},
        {"role": "user", "content": req.preference},
    ]
    request = dict(model=model.name, temperature=0, max_tokens=6, messages=messages)
    try:
        reply = model.request(request)
        content = reply["choices"][0]["message"]["content"]
        usage = reply["usage"]
        counts = [usage[k] for k in ("prompt_tokens", "completion_tokens")]
        if any(type(v) is not int or v < 0 for v in counts) or not isinstance(content, str):
            raise ValueError("模型返回内容不完整")
    except (KeyError, IndexError, ValueError, TypeError, RuntimeError, OSError, AttributeError):
        return dict(route="unavailable", goal=None, request=request)
    goal, route = interpret(req.preference, content.strip())
    return dict(
        route=route,
        goal=goal,
        request=request,
        reply=content,
        input_tokens=counts[0],
        output_tokens=counts[1],
    )


def evaluate(cat, model, data):
    cat.check_source()
    req = Request.parse(data, cat)
    trace = Trace()
    agents = Agents(cat, trace, model)
    order = trace.add("request", asdict(req), ["rules"])
    rows = {}
    for sku in cat.priority:
        coupon = req.discount(sku)
        price_rule = trace.add("coupon", dict(sku=sku, coupon=coupon), [order])
        terms = Constraints(req.region, req.quantity, coupon, req.floor)
        stock = agents.inventory_row(sku, req.region, order)
        price = agents.pricing_row(sku, terms, dict(coupon=price_rule, min_margin=order))
        keep = req.hold if sku == req.held_sku else 0
        available = stock["available"]
        rows[sku] = dict(
            name=cat.products[sku]["name"],
            available=available,
            held=keep,
            free=None if available is None else max(0, available - keep),
            coupon=coupon,
            margin=price["margin"],
            eligible=price["eligible"],
            stock_ref=stock["fact_id"],
            price_ref=price["fact_id"],
        )
    stocks = [r["stock_ref"] for r in rows.values()]
    prices = [r["price_ref"] for r in rows.values()]
    # Start from the best gross allocation at snapshot quantities, then
    # negotiate both the additional reservations and campaign-wide cap.
    gross = {k: dict(r, free=r["available"]) for k, r in rows.items()}
    raw = replace(req, budget=req.quantity * (req.coupon + req.extra))
    draft = solve(raw, gross)
    tentative = trace.add(
        "planner_draft", dict(plan=draft, scope="库存快照与单品底线"), [order, *stocks, *prices]
    )
    stock_issues, price_issues = [], []
    pending = [k for k, r in rows.items() if r["free"] is None]
    refs = [tentative]
    budget_left = req.budget - req.quantity * req.coupon
    extra_limit = (
        (min(req.quantity, budget_left // req.extra) if req.extra else req.quantity)
        if budget_left >= 0
        else None
    )
    if draft:
        stock_issues = stock_review(cat, req, draft["units"])
        price_issues = price_review(cat, req, draft["units"])[0]
        stock_note = dict(
            role="inventory", issues=stock_issues, caps={k: r["free"] for k, r in rows.items()}
        )
        price_note = dict(
            role="pricing",
            issues=price_issues,
            base_spend=req.quantity * req.coupon,
            budget_left=budget_left,
            extra_limit=extra_limit,
        )
        refs.append(trace.add("peer_review", stock_note, [tentative, order, *stocks]))
        refs.append(trace.add("peer_review", price_note, [tentative, order, *prices]))
        # These limits apply to this quantity only. Recompute them for
        # any reduced-quantity counteroffer, never reuse the original ceiling.
        corrected = {k: dict(r, free=stock_note["caps"][k]) for k, r in gross.items()}
        if corrected["B"]["free"] is not None and price_note["extra_limit"] is not None:
            corrected["B"]["free"] = min(corrected["B"]["free"], price_note["extra_limit"])
    options = {}
    if draft and price_note["budget_left"] >= 0:
        for goal in GOALS:
            plan = solve(req, corrected, goal)
            if plan is None:
                if options:
                    raise ValueError("同一组约束下的可行性不一致。")
                break
            verify(cat, req, plan)
            options[goal] = plan
    single = solve(replace(req, slots=1), rows)
    if single:
        verify(cat, req, single)
    limit = req.quantity if options else maximum(req, rows)
    fallback = solve(replace(req, quantity=limit), rows) if limit and not options else None
    if fallback:
        verify(cat, replace(req, quantity=limit), fallback)
    adjustments = [] if options else recovery_paths(cat, req, rows)
    if not options:
        refs.append(
            trace.add(
                "alternative_limits", dict(paths=adjustments), [*refs, order, *stocks, *prices]
            )
        )
    revision = trace.add(
        "planner_revision",
        dict(options=options, maximum=limit, reduced=fallback, unresolved=pending),
        refs,
    )
    decision = (
        preference_call(req, model)
        if options and len({tuple(sorted(o["units"].items())) for o in options.values()}) > 1
        else dict(route="unique" if options else "blocked", goal="profit" if options else None)
    )
    reason = trace.add("preference", decision, [order, revision])
    # A proposed goal determines the reviewer and the counterfactual it tests.
    selected = options.get(decision["goal"])
    stress = None
    if selected:
        verify(cat, req, selected)
        if decision["goal"] == "saving":
            stress = dict(
                role="pricing",
                budget_left=req.budget - selected["spend"],
                saving=options["profit"]["spend"] - selected["spend"],
            )
            support = prices
        else:
            units = selected["units"]
            sku = max(units, key=units.get)
            reduced = dict(rows)
            reduced[sku] = dict(rows[sku], free=0)
            stress = dict(
                role="inventory", sku=sku, loss=units[sku], capacity_without=maximum(req, reduced)
            )
            support = stocks
        refs = [trace.add("stress", stress, [reason, revision, *support])]
    else:
        refs = [reason]
    outages = outage_review(cat, req, rows, selected) if selected else []
    if outages:
        refs.append(
            trace.add("single_outages", dict(cases=outages), [revision, reason, *stocks, *prices])
        )
    status = "blocked" if not options else "review" if not selected else "proposed"
    final = trace.add("recommendation", dict(status=status, plan=selected), [revision, *refs])
    cat.check_source()
    return dict(
        request=asdict(req),
        rows=rows,
        pending=pending,
        draft=draft,
        stock_issues=stock_issues,
        price_issues=price_issues,
        extra_limit=extra_limit,
        options=options,
        single=single,
        outages=outages,
        adjustments=adjustments,
        maximum=limit,
        reduced=fallback,
        decision=decision,
        stress=stress,
        status=status,
        final=final,
        records=trace.records,
    )
