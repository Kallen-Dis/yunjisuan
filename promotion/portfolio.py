"""Bounded multi-product promotion. All amounts are integer cents."""

import re
from dataclasses import dataclass, asdict, replace
from itertools import combinations

from .agents import Agents
from . import allocation_terms
from .allocation_check import inspect_allocation
from .data import Constraints, same_value
from .trace import Trace
from .model import response_text

# Save one version per turn so recorded decisions can be replayed exactly.
PREFERENCE_VERSION = 59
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


def backup_limits(req, *, version=PREFERENCE_VERSION):
    """Use the very same tests as confirmation for count and spending limits."""
    if not req.preference:
        return None
    def allowed(size, spend):
        return not assortment_warning(req.preference, dict(units=range(size), spend=spend),
                                      budget=req.budget, version=version)
    sizes = [n for n in range(1, req.slots + 1) if allowed(n, 0)]
    if not sizes:
        return (), -1
    extra = allocation_terms.parse(_hard_aliases(req.preference, version)) if version >= 51 else None
    ceiling = req.budget - (extra.reserve if extra else 0)
    if not allowed(sizes[0], ceiling):
        ceiling = ceiling - 1 if allowed(sizes[0], 1) else 0
    note = _hard_aliases(req.preference, version) if version >= 29 else req.preference
    restrictions = voucher_rules(note, version=version) if version >= 28 else set()
    if extra and (extra.caps or extra.required or extra.equal):
        return sizes, ceiling, restrictions, extra
    if len(sizes) != req.slots or ceiling != req.budget or restrictions:
        return sizes, ceiling, restrictions
    return None


def exact_spend(req, rows, group, maximum, other):
    """Return the greatest feasible quantity and any forced allocation to B."""
    if "B" not in group or not req.extra:
        return (maximum, None) if maximum * req.coupon == req.budget else (0, None)
    # For a fixed number of B, the remaining budget buys only ordinary units.
    # With positive base coupons the smallest feasible B maximizes total units.
    for b in range(1, min(maximum, rows["B"]["free"]) + 1):
        rest = req.budget - b * (req.coupon + req.extra)
        if rest < 0:
            break
        if req.coupon:
            n, remainder = divmod(rest, req.coupon)
        else:
            n, remainder = min(maximum - b, other), rest
        if not remainder and len(group) - 1 <= n <= other and b + n <= maximum:
            return b + n, b
    return 0, None


def constrained_backup(req, rows, limits, *, version=PREFERENCE_VERSION, goal="profit"):
    """Maximize supply, then apply the requested ranking under the original limits."""
    if goal not in GOALS:
        raise ValueError("未知的组合排序目标。")
    if goal == "balance":
        # Spending the whole budget can rule out intermediate quantities.
        # Instead, find the maximum once and search the *peak*, which is
        # monotone even with exact spending and a fixed number of SKUs.
        best = constrained_backup(req, rows, limits, version=version)
        if not best:
            return None
        lo, hi = 1, best["peak"]
        while lo < hi:
            peak = (lo + hi) // 2
            clipped = {k: dict(row, free=min(row["free"] or 0, peak)) for k, row in rows.items()}
            trial = constrained_backup(req, clipped, limits, version=version)
            if trial and trial["quantity"] == best["quantity"]:
                best, hi = trial, trial["peak"]
            else:
                lo = peak + 1
        return best
    # Only B carries an extra charge. Reserve one unit per required SKU
    # and allocate the remaining units at the chosen price or profit priority.
    saving = goal == "saving"
    sizes, budget = limits[:2]
    restrictions = limits[2] if len(limits) > 2 else set()
    rules = limits[3] if len(limits) > 3 else None
    if rules:
        rows = rules.restrict(rows)
    if "base" in restrictions and req.coupon:
        return None
    live = [k for k, row in rows.items() if row["eligible"] and row["free"]
            and not (k == "B" and req.extra and "extra" in restrictions)]
    best = rank = None
    for size in sizes:
        for group in combinations(live, size):
            if rules and not rules.required.issubset(group):
                continue
            if _voucher_conflict(req, group, restrictions):
                continue
            base = size * req.coupon + (req.extra if "B" in group else 0)
            if base > budget or size > req.quantity:
                continue
            other = sum(rows[k]["free"] for k in group if k != "B")
            units = min(req.quantity, other + (rows["B"]["free"] if "B" in group else 0))
            if req.coupon:
                units = min(units, size + (budget - base) // req.coupon)
            if "B" in group and req.coupon + req.extra:
                units = min(units, other + max(0, budget - other * req.coupon) // (req.coupon + req.extra))
            fixed = None
            if "full" in restrictions:
                if budget != req.budget:
                    continue
                units, fixed = exact_spend(req, rows, group, units, other)
            if rules and rules.equal:
                per_item = min(units // size, *(rows[k]["free"] for k in group))
                if base:
                    per_item = min(per_item, budget // base)
                if "full" in restrictions and per_item * base != budget:
                    continue
                units = per_item * size
            if units < size:
                continue
            take = dict.fromkeys(group, 1)
            if rules and rules.equal:
                take = dict.fromkeys(group, units // size)
            elif fixed:
                take["B"] = fixed
            left = units - sum(take.values())
            for k in sorted(group, key=lambda k: (rows[k]["coupon"] if saving else 0,
                                                   -rows[k]["margin"], rows[k]["coupon"])):
                if k == "B" and fixed:
                    continue
                cap = rows[k]["free"]
                if k == "B" and req.extra:
                    cap = min(cap, (budget - units * req.coupon) // req.extra)
                add = min(left, cap - 1)
                take[k] += add
                left -= add
            plan = offer(take, rows)
            if left or assortment_warning(req.preference, plan, budget=req.budget, version=version):
                raise ValueError("替代分配未满足原活动条件。")
            score = (units, -plan["spend"] if saving else 0, plan["profit"], -plan["spend"], -size)
            if best is None or score > rank:
                best, rank = plan, score
    return best


def constrained_recovery(cat, req, rows, *, version=PREFERENCE_VERSION):
    """Apply the same hard terms to smaller orders and to changed budgets."""
    if version < 36 or not req.preference:
        return None
    if preference_guard(req.preference, version=version) == "terms":
        return dict(maximum=maximum(req, rows), alternative=None, paths=[], clarify=True)
    # A limit may first bind when adding a slot or increasing a zero budget.
    broad = replace(req, slots=len(rows), budget=10**11)
    if backup_limits(broad, version=version) is None:
        return None
    limits = backup_limits(req, version=version) or (range(1, req.slots + 1), req.budget)
    reduced = constrained_backup(req, rows, limits, version=version)
    if reduced:
        verify(cat, replace(req, quantity=reduced["quantity"]), reduced)
        if assortment_warning(req.preference, reduced, terms=req, budget=req.budget, version=version):
            raise ValueError("缩量方案不符合活动限制。")

    # For each set of items the charge rises only with the number of B units.
    # A requirement to spend the entire budget can force that number upwards.
    rules = allocation_terms.parse(_hard_aliases(req.preference, version)) if version >= 51 else None
    if rules:
        rows = rules.restrict(rows)
    live = [k for k, r in rows.items() if r["eligible"] and r["free"]]
    full = "full" in voucher_rules(_hard_aliases(req.preference, version), version=version)
    base = req.quantity * req.coupon
    best = {}
    for size in range(1, min(req.quantity, len(live)) + 1):
        for group in combinations(live, size):
            if sum(rows[k]["free"] for k in group) < req.quantity:
                continue
            take = dict.fromkeys(group, 1)
            if rules and rules.equal:
                if size != rules.equal or req.quantity % size or min(rows[k]["free"] for k in group) < req.quantity // size:
                    continue
                take = dict.fromkeys(group, req.quantity // size)
            if "B" in group and req.extra and not (rules and rules.equal):
                b = max(1, req.quantity - sum(rows[k]["free"] for k in group if k != "B"))
                if full:
                    b = max(b, (req.budget - base + req.extra - 1) // req.extra)
                if b > min(rows["B"]["free"], req.quantity - size + 1):
                    continue
                take["B"] = b
            left = req.quantity - sum(take.values())
            for k in sorted(group, key=lambda k: -rows[k]["margin"]):
                if k == "B" and req.extra:
                    continue
                add = min(left, rows[k]["free"] - 1)
                take[k] += add
                left -= add
            plan = offer(take, rows)
            slots = max(size, req.slots)
            # Leaving a positive balance needs one cent beyond the bill.
            reserve = rules.reserve if rules else 0
            for budget in sorted({max(req.budget, plan["spend"] + delta) for delta in (reserve, max(1, reserve))}):
                proposed = replace(req, slots=slots, budget=budget)
                if budget > broad.budget or assortment_warning(
                        req.preference, plan, terms=proposed, budget=budget, version=version):
                    continue
                rank = (budget, plan["spend"], -plan["profit"])
                if slots not in best or rank < best[slots][0]:
                    verify(cat, proposed, plan)
                    best[slots] = rank, dict(slots=slots, increase=budget-req.budget, plan=plan)
                break
    paths = []
    for slots in sorted(best):
        path = best[slots][1]
        if not paths or path["increase"] < paths[-1]["increase"]:
            paths.append(path)
    return dict(maximum=reduced["quantity"] if reduced else 0, alternative=reduced,
                paths=paths, clarify=False)


def check_other_allocations(cat, req, rows, *, version=PREFERENCE_VERSION):
    """Test full-volume feasibility only. Never authorize the witness as a ranked offer."""
    limits = backup_limits(req, version=version)
    active = _hard_aliases(req.preference, version) if version >= 44 else req.preference
    if not limits or preference_guard(req.preference, version=version) == "terms" or re.search(
            r"[?？]|吗|能否|是否|举例|例如|假设|如果|假如|撤回|取消|不强求|不要求|作废|请问", active):
        return None
    trial = constrained_backup(req, rows, limits, version=version)
    if not trial or trial["quantity"] != req.quantity or assortment_warning(
            req.preference, trial, budget=req.budget, terms=req, version=version):
        return None
    verify(cat, req, trial)
    if any(n > (rows[k]["free"] or 0) for k, n in trial["units"].items()):
        raise ValueError("试算超出核实后的可供量。")
    return trial


def revised_offers(cat, req, rows, options, *, version):
    """Only replace a fully rejected set. Keep the user's original constraints."""
    if version < 53 or not options or not req.preference:
        return None
    # A feasible allocation under a vetoed goal cannot satisfy the request.
    # Re-solve only when every goal the user still permits fails a hard bound.
    blocked = excluded_rankings(req.preference, version) if version >= 55 else set()
    remaining = [plan for goal, plan in options.items() if goal not in blocked]
    if not remaining or not all(assortment_warning(
            req.preference, plan, terms=req, budget=req.budget, version=version) for plan in remaining):
        return None
    first = check_other_allocations(cat, req, rows, version=version)
    if not first:
        return None
    limits = backup_limits(req, version=version)
    revised = {"profit": first}
    for goal in ("balance", "saving"):
        plan = constrained_backup(req, rows, limits, version=version, goal=goal)
        if (not plan or plan["quantity"] != req.quantity or
                assortment_warning(req.preference, plan, terms=req, budget=req.budget, version=version)):
            return None
        verify(cat, req, plan)
        revised[goal] = plan
    return revised


REVISED_NOTE = ("原来的三种分配都不满足附加要求。已按全部限制重新计算，"
                "请核对各款件数、券费和预计利润，选择方案后再确认。")


def revised_example(req, options, version):
    """Keep the displayed example consistent with the still selectable goals."""
    if version >= 55 and (excluded := excluded_rankings(req.preference, version)):
        goal = next(key for key in options if key not in excluded)
        allowed = "、".join(GOALS[key] for key in options if key not in excluded)
        text = f"已按附加条件重新分配，可选目标为{allowed}。请核对件数、券费和预计利润后再确认。"
        return options[goal], text
    return options["profit"], REVISED_NOTE


def allocation_note(req, trial):
    text = "三种常规分配都不符合附加要求，暂不能确认。"
    if not trial:
        return text + "请核对最多上架款数、各款可用数量和用券要求。"
    units = "、".join(f"{k} {n} 件" for k, n in sorted(trial["units"].items()))
    text += (f"另按款数和用券要求试算，{units}，共 {req.quantity} 件，"
             f"券费 {trial['spend']/100:.2f} 元，预计总利润 {trial['profit']/100:.2f} 元。")
    if len(trial["units"]) == 1 and req.slots > 1:
        return text + "如只上一款，请将最多上架款数改为 1 后重新计算。"
    return text + "此分配仅供核对，未选为活动方案。"


def outage_review(cat, req, rows, selected, *, enforce=True, version=PREFERENCE_VERSION, goal="profit"):
    """Try each single outage separately, including tied allocations."""
    if goal not in GOALS:
        raise ValueError("未知的组合排序目标。")
    cases = []
    limits = backup_limits(req, version=version) if enforce else None
    for sku, loss in selected["units"].items():
        reduced = dict(rows)
        reduced[sku] = dict(rows[sku], free=0)
        if limits is not None:
            fallback = constrained_backup(req, reduced, limits, version=version, goal=goal)
            cap = fallback["quantity"] if fallback else 0
        else:
            cap = maximum(req, reduced)
            fallback = solve(replace(req, quantity=cap), reduced, goal) if cap else None
        if cap:
            target = replace(req, quantity=cap)
            if not fallback or sku in fallback["units"]:
                raise ValueError("断供商品未正确排除。")
            verify(cat, target, fallback)
            if any(n > (reduced[k]["free"] or 0) for k, n in fallback["units"].items()):
                raise ValueError("替代分配超过已核实的可售量。")
            if enforce and req.preference and assortment_warning(
                    req.preference, fallback, version=version, terms=req, budget=req.budget):
                raise ValueError("替代分配未满足原活动条件。")
        cases.append(dict(sku=sku, loss=loss, capacity_without=cap, backup=fallback))
    return sorted(cases, key=lambda c: (c["capacity_without"], -c["loss"], c["sku"]))


# Only infer a choice when the entire utterance fits the vocabulary for
# preference requests. Otherwise the user can still choose any offer by hand.
_PREFERENCE_WORDS = re.compile(
    r"希望|想要|愿意|决定|确定|确认|采用|选择|选定|同意|执行|安排|分配|优先级|优先|方案|目标|要求|偏好|考虑|注重|重视|关心|看重|第一位|为主"
    r"|这次|本次|这一轮|这回|这批|这场|这单|本轮|此次|活动|促销|计划|我们|帮我|按照|尽可能|尽量|最大化|最小化|最大|最小"
    r"|利润|收益|净利|盈利|回报|毛利|结余|进账|净剩|挣头|赚头|能力|收入|增收|提高|提升|增加|做高|为先"
    r"|支出|成本|费用|发券|券费|补贴|优惠券|优惠|投入|开支|开销|花销|节省|节约|压缩|控制|降低|减少|缩减|掏腰包"
    r"|不要集中|不要过于集中|不希望|不想|避免|不要太集中|不要都|不依赖|不集中|过度|过于|依赖|集中|单品|断货|缺货|风险|压力"
    r"|配货|均衡|均匀|分散|分摊|均摊|平均|摊开|平摊|匀着|压货|铺开|铺货|分货|货源|供货|商品|主力|某一款|一款|单款|一个|临时"
    r"|一点|一些|差不多|比较|能够|出去|就好|可以|尽力|分到|落在|押在|只靠|为准|几款|订单|放在|分给|尽量少|卖出|更多|有更多"
    r"|[请我想让帮就按选以把给用为是来这轮主先做在对到的都能要太些各每款种个更再点只了吧最越好高低大小多少券省减降压花费钱留掏付挣赚得总净卖货怕，。、！!,]"
)


# An inverse objective has no matching offer. Never silently reverse it.
_GAIN = r"(?:总|净|单件|预计)?(?:利润|收益|毛利|净利|盈利|回报|结余|进账)"
_COST = r"(?:总|发券|折扣|优惠券)?(?:成本|费用|券费|补贴|开销|支出|开支|花销|花费|投入)"
_REVERSE = re.compile(
    rf"(?:最小化?|最低|最少|压低|降低|减少|缩减|压缩|少){_GAIN}"
    rf"|{_GAIN}(?:要|再|更|尽量|尽可能|优先|降到|为)?(?:最[小低少]|越[小低少]|低|少|降低|减少|缩减)"
    rf"|(?:最大化?|最高|最多|提高|提升|增加|增大|多花){_COST}"
    rf"|{_COST}(?:要|再|更|尽量|尽可能|优先|为)?(?:最[大高多]|越[大高多]|高|大|多|提高|提升|增加)"
)


def average_supply(text):
    return bool(re.search(r"平均(?:铺货|供货|配货)", re.sub(r"\s+", "", text)))


def undecided_preference(text):
    """Withhold automatic selection for retractions, questions and undecided goals."""
    q = re.sub(r"\s+", "", text)
    if _REVERSE.search(q):
        return True
    if re.fullmatch(r"(?:折扣投入能少则少|(?:不要|避免|不想|不希望)(?:过于|太)?集中在(?:一款|一个)商品上)[。！!]?", q):
        return False
    words = re.sub(r"能省下?多少(?:券费|费用|钱)?就省多少", "优先省钱", q)
    if re.search(r"多少|(?<!主)要是|先考虑一下|多高|多低|多大|几款[钱货]", words) or _PREFERENCE_WORDS.sub("", words):
        return True
    return bool(re.search(
        r"撤回|撤销|取消|作废|收回|不算|无效|说错|写错|口误|打错|算了|先等等|暂缓|待定"
        r"|(?:还|尚)?没(?:有)?(?:定|决定|确定|确认|同意|想好)|未(?:定|确定|确认|同意)|不确定|不一定"
        r"|也许|或许|假如|假设|如果|能否|是否|可否|要不要|谁说|请问|吗|[么呢][。！!]*$"
        r"|可不可以|行不行|好不好|是不是|能不能|为什么|请解释|有何|举例|只是例子|打个比方"
        r"|(?:不|别|勿|暂缓)(?:再|要|是|必|用|想|去|打算|愿意)?(?:按|选|看|管|采纳|接受|同意|认可|执行|排序|优先|重要|需要|要求|作为|采信|算数)"
        r"|(?:不|别|勿)(?:把|将|以)?(?:总|净)?(?:利润|省钱|分散|均摊|省券|收益|节省|赚钱|多赚|省补贴)"
        r"|(?:利润|券费|成本|省钱|均摊|分散|收益|赚钱)(?:都|就|暂时|先|也)?不(?:放|优先|用|要|是|必|做|管|重要|作|考虑)"
        r"|先别|并非|暂不|不再|暂时不|[？?]", q))


# Both model votes must be consistent with the direction of the request.
# An unimplemented objective is not permission to recommend its inverse.
_LOWER = r"(?:少|小|低|降|最低|最少|最小|降低|减少|压低|缩减)"
_HIGHER = r"(?:多|大|高|最高|最多|最大|增加|提高|提升|做高)"
_LINK = r"(?:得|到|再|更|要|能|越|优先|尽量|尽可能|稍微|一些|一点|变得|变|是|为|放到|放在|希望|想要|想|好|最|做|请|可以|让|有|，|,){0,6}"
_EARNINGS = rf"(?:{_GAIN}|收入|净剩|赚头|挣头|[挣赚](?:到|的)?钱?)"
_EXPENSES = rf"(?:{_COST}|掏腰包|花钱|花销|开支)"
_SPREAD = r"(?:分散|均匀|均摊|分摊|均衡|平均分配)"
_BURDEN = r"(?:单款|单品|供货|单款供货|单品供货)?(?:风险|压力|依赖|集中)"
_WRONG_WAY = re.compile(
    rf"{_SPREAD}{_LINK}{_LOWER}|{_LOWER}(?:一点|点|些|一些)?{_SPREAD}"
    rf"|{_BURDEN}{_LINK}{_HIGHER}|{_HIGHER}(?:一点|点|些|一些)?{_BURDEN}"
    rf"|{_EARNINGS}{_LINK}{_LOWER}|{_LOWER}(?:一点|点|些|一些)?{_EARNINGS}"
    rf"|{_EXPENSES}{_LINK}{_HIGHER}|{_HIGHER}(?:一点|点|些|一些)?{_EXPENSES}"
    rf"|多(?:花|掏|付|用|发)(?:一点|点|些|一些)?(?:钱|券|补贴|优惠券|开支|费用)"
    r"|(?:多压货|压货(?:越|尽量|尽可能)?多)")
_ADVISORY = {
    "profit": re.compile(rf"{_HIGHER}(?:一点|些|点)?{_EARNINGS}|{_EARNINGS}{_LINK}{_HIGHER}"),
    "saving": re.compile(rf"少(?:掏|付|花)|{_EXPENSES}{_LINK}{_LOWER}|{_LOWER}{_EXPENSES}"),
    "balance": re.compile(r"匀着|摊开|铺开|分货.*(?:均|差不多)|少压货|压货.*少"),
}


def stated_ranking(text):
    """Normalize only complete rankings. Preserve questions and added conditions."""
    q = re.sub(r"\s+", "", text).rstrip("。！!")
    q = re.sub(r"^(?:(?:本|这|此)(?:次|轮|场|单)(?:活动|促销)?|这批订单的?)?", "", q)
    q = re.sub(r"^(?:请|我希望|希望|我想)?(?:尽量|优先|先)?(?:选择|选|挑|考虑)?", "", q)
    gain = r"(?:预计)?(?:活动)?(?:总)?(?:利润|收益)"
    spend = r"(?:券费|(?:发券|优惠券|用券)的?(?:费用|成本|开销|开支|支出))(?:总额)?"
    if re.fullmatch(rf"(?:以{gain}为准|保持{gain}优先|{gain}第一|(?:提高|提升|最大化){gain}"
                    rf"|(?:争取)?{gain}最大化|按{gain}从高到低排(?:序)?)", q):
        return "利润优先"
    if re.fullmatch(rf"(?:把{spend}降下来|{spend}能省则省|按{spend}从低到高排(?:序)?)", q):
        return "券费最低"
    if re.fullmatch(r"(?:降低|减少)对(?:单个|单款|某款)商品的依赖|(?:压低|降低)单款供货峰值"
                    r"|(?:不要|别)都压在同一款(?:商品)?上"
                    r"|让?(?:每款|各款|几款)(?:商品)?(?:分担供货压力|均衡搭配|"
                    r"(?:供货压力|分到的(?:数量|件数))(?:接近|差不多)(?:一点)?)", q):
        return "分散供货"
    # A direction only applies to the metric it immediately qualifies.
    ranked = re.sub(r"的?(?:方案|组合|那个)$|的$", "", q)
    if re.fullmatch(rf"{gain}(?:最高|最多)|最赚钱", ranked):
        return "利润优先"
    if re.fullmatch(rf"{spend}(?:最低|最少|最小)|花钱最少", ranked):
        return "券费最低"
    if re.fullmatch(r"(?:供货|分布|分配)最(?:均衡|均匀|分散)", ranked):
        return "分散供货"
    return None


def campaign_goal(q):
    """Normalize the campaign scope without erasing per-order restrictions."""
    q = re.sub(r"^(?:这场|这回|这轮|此次|这一轮)(?=(?:请|就|我|希望|优先|按|想))", "本次", q)
    q = re.sub(r"^(这场|这回|这轮|本轮|本次|此次|这一轮|这次)(?:活动|促销)(?=(?:请|就|我|希望|优先|按|想))", "本次", q)
    q = re.sub(r"^((?:请)?(?:按(?:照)?)?)这批订单(?:的)?"
               r"(?=(?:请|就|我|希望|优先|按|想|总利润|发券|券费|均衡|分散))", r"\1", q)
    # Quantities can be spread across products. Money cannot.
    if re.fullmatch(r"(?:(?:这次|本次|本轮|这单))?(?:我希望|希望|请)?(?:让|把)?"
                    r"(?:各款|每款|各个|每个)(?:商品)?(?:承担|分到|分配到)?的?(?:供货)?(?:数量|件数)"
                    r"(?:尽量|尽可能)(?:均匀|平均|均衡|差不多|接近)[。！!]?", q):
        return "分散供货"
    return q


def preference_terms(text, version=PREFERENCE_VERSION):
    if version >= 40:
        # A campaign-wide target can qualify the metric as well as the verb.
        # Only normalize a complete ranking, never a target plus a condition.
        scope = r"(?:整场|整个|全场|这场|本场|本次|此次|这次|本轮)(?:活动|促销)的?"
        plain = re.sub(r"\s+", "", text).rstrip("。！!")
        if re.search(scope, plain):
            plain = re.sub(scope, "", plain, count=1)
            plain = re.sub(r"^(?:我想要?|想要?|希望|请|我希望)?(?:尽可能|尽量|优先)?", "", plain)
            if goal := stated_ranking(plain):
                return goal
            if re.fullmatch(r"(?:总)?(?:利润|收益)越高越好", plain):
                return "利润优先"
            if re.fullmatch(r"(?:降低|减少|压低|最小化)(?:总)?(?:券费|(?:发券|用券|优惠券)的?(?:成本|费用|支出))", plain):
                return "券费最低"
    if version >= 25 and re.fullmatch(
            r"(?:请|希望|我想)?(?:优先|尽量)?(?:按(?:照)?)?"
            r"(?:(?:压低|降低|减少)单款(?:供货)?峰值|单款(?:供货)?峰值最[低小])"
            r"(?:来分|分配|的方案)?[。！!]?", re.sub(r"\s+", "", text)):
        return "分散供货"
    if version >= 21 and (goal := stated_ranking(text)):
        return goal
    q = re.sub(r"\s+", "", text).replace("净利润", "利润").replace("花费", "开支")
    if version >= 19:
        # Remove only a leading campaign scope. Per-order costs and limits
        # remain in the text and still go through the ordinary checks.
        q = re.sub(r"^((?:请)?(?:按(?:照)?)?)这批订单的?", r"\1", q)
        scope = r"(?:(?:这次|本次|本轮|这轮|这一轮|这场|这回|此次)(?:活动|促销)?)?(?:请|我希望|希望)?"
        if re.fullmatch(scope + r"(?:希望|想要)?花最少的?钱[。！!]?", q):
            return "券费最低"
        if re.fullmatch(scope + r"(?:(?:尽量|尽可能)让各款(?:商品)?分到的(?:件数|数量)接近"
                        r"|不要把货都压在一款(?:商品)?上)[。！!]?", q):
            return "分散供货"
        q = re.sub("^" + scope + r"在(?:当前|现有|原有)条件下[，,]?", "", q)
        if re.fullmatch(scope + r"(?:优先|尽量|尽可能)?(?:先?保证(?:总)?利润最高|追求更高的?(?:总)?利润)[。！!]?", q):
            return "利润优先"
        if re.fullmatch(scope + r"(?:尽量|尽可能)?(?:避免|不要|不希望)(?:太|过度|过于)?"
                        r"(?:集中在|依赖)(?:某一款商品|单品|单款商品|一款商品)上?[。！!]?", q):
            return "分散供货"
    if version >= 18:
        q = campaign_goal(q)
    if version >= 17:
        # Only a complete instruction to use an identified offer can end in
        # “分配”. Splitting profit or coupon money remains out of scope.
        ranked = re.fullmatch(
            r"(?:(?:这次|本次|本轮|这单|这一轮)(?:活动)?)?(?:请|请帮我|就|我想|我希望)?按(?:照)?"
            r"((?:预计)?(?:总)?利润最高|最高(?:总)?利润|(?:发券费用|发券成本|券费)最低|最低券费)"
            r"(?:的?方案|的)?(?:来)?分(?:配|货)?(?:一下)?[。！!]?", q)
        if ranked:
            return "利润优先" if "利润" in ranked[1] else "券费最低"
    if version >= 16:
        q = re.sub(r"(?<=按)预计(?=(?:总)?利润最高)", "", q)
    if version >= 12:
        q = re.sub(r"^只要能(?=.+就(?:行|可以|好)[。！!]?$)", "只要", q)
        q = q.replace("多挣钱", "多赚钱").replace("放在首位", "放在第一位").replace("那款方案", "方案")
        q = re.sub(r"^(?:请)?给我一个(?=.+方案[。！!]?$)", "给我", q)
    if version >= 11:
        q = re.sub(r"^只要(.+?)就(?:行|可以|好)[。！!]?$", r"\1", q)
        if re.fullmatch(r"(?:请|希望)?(?:供货|商品|货源)?别(?:太|过于)?集中在(?:某)?(?:一个|一款)(?:商品)?上[。！!]?", q):
            return "分散供货"
        if re.fullmatch(r"(?:请|希望|先)?(?:把)?(?:这批)?货分散供应[。！!]?", q):
            return "分散供货"
    if version >= 7:
        q = re.sub(r"^优先(?=避免集中在一款商品上[。！!]?$)", "", q)
        q = re.sub(r"(?:优惠券|发券)的?(?:成本|费用|开销|开支|投入|支出)", "券费", q)
        # Maximizing savings is equivalent to minimizing spend only against
        # the same reference. Normalize complete expressions, never fragments.
        if re.fullmatch(
            r"(?:这次|本次)?(?:我想|请|希望)?(?:尽量|尽可能|优先|能)?(?:节省|节约|省下)"
            r"(?:更多(?:的)?(?:券费|钱)"
            r"|的(?:券费|钱)(?:越多越好|最多|要更多))(?:的方案)?[。！!]?", q
        ):
            return "节省券费"
    if version >= 4:
        # Use the exact name displayed by the solver, including its direction.
        if re.fullmatch(r"(?:请|希望)?(?:优先|选择|选)?单款峰值最低(?:的方案|方案)?[。！!]?", q):
            return "分散供货"
    q = re.sub(r"^(?:这次|本次)?(?:希望|尽量|请)?(?=(?:不要|避免|不希望|不想)(?:太|过于)?集中在(?:一个|一款)商品上[。！!]?$)", "", q)
    return re.sub(r"控制(?=(?:单款|单品)供货压力)", "降低", q)


def unclear_priority(q):
    """Reject inversions across intervening words, not just adjacent keywords."""
    earnings = re.search(rf"{_EARNINGS}|增收", q)
    expense = re.search(rf"{_EXPENSES}|省钱|节省|节约|补贴|发券|少[花用付掏]", q)
    spread = re.search(rf"{_SPREAD}|匀着|摊开|铺开|平摊|平均(?:铺货|分货|配货|供货)", q)
    risk = re.search(r"集中|依赖|只靠|押在|断货|缺货|供货压力|单[款品](?:风险|压力)", q)
    if sum(map(bool, (earnings, expense, spread or risk))) > 1:
        return True
    # Avoiding a shortage or concentration is itself a supported objective.
    # Avoiding an objective, or avoiding a reduction in risk, is not.
    if re.search(r"避免|怕", q):
        if not risk or spread or re.search(r"降|减|压低|控制|小|低|少|不|避免.*避免", q):
            return True
    if earnings and re.search(r"减|降|少|低|小|压缩|控制|压到|压在", q):
        return True
    cost_words = re.sub(r"能省下?多少(?:券费|费用|钱)?就省多少|多(?=节省|节约|省)", "", q)
    if expense and re.search(r"多|大|高|增|提升", cost_words):
        return True
    if spread and not risk and re.search(r"减|降|少|低|小|压缩|压到", q):
        return True
    if risk and re.search(r"高|增|大|多|提升", q):
        return True
    return False


# The optimizer only ranks total profit, coupon spend and peak SKU volume.
# A matching model label is insufficient if a different measure is named.
_COUPON_EXPENSE = re.compile(
    r"(?:发券|优惠券|用券|折扣|优惠|补贴|券费|券)(?:的)?(?:总)?(?:成本|费用|开销|花销|开支|支出|投入|花费|费|钱)"
)
_FINANCIAL_TERMS = re.compile(
    r"利润|收益|毛利|净利|盈利|回报|结余|净剩|挣头|赚头|挣|赚|省钱|节约|节省|"
    r"少(?:花|付|掏)|掏腰包|补贴|券费|支出|开销|花销|开支|投入|成本|费用|收入|进账|增收"
)


def outside_objectives(q):
    """Only accept financial goals whose object matches a computed measure."""
    # Cost of goods, logistics, revenue and order-level returns need other
    # data or another ranking. Do not silently substitute a coupon calculation.
    if re.search(r"收入|增收|进账", q):
        return True
    if not _FINANCIAL_TERMS.search(q):
        return False
    # Account for each expense separately: naming a supported expense in a
    # second clause must not legitimize an unrelated one in the first clause.
    rest = _COUPON_EXPENSE.sub("", q)
    if re.search(r"成本|费用", rest):
        return True
    # A simple campaign-level preference ("少花钱") is supported, but the
    # system cannot optimize individual products, orders or fulfilment costs.
    rest = re.sub(r"这批货|分配方案", "", rest)
    return bool(re.search(
        r"订单|商品|单品|每款|各款|一款|供货|铺货|配货|分货|货源|断货|缺货|压力|风险|"
        r"发货|货款|货的|货费|卖出|卖货|临时|主力", rest
    ))


def unsupported_measure(q):
    """Match the quantity being optimized, not just the requested direction."""
    # Only units can be spread. Neither profit nor coupon payments are
    # distributed independently across products or customers.
    financial = re.search(rf"{_EARNINGS}|{_EXPENSES}|钱|券|补贴|优惠|开销|节约|节省", q)
    if financial:
        if re.search(r"平均|差不多|均[衡匀摊]|分[摊散给到]|平摊|摊开|匀着|铺开|分配(?!方案)", q):
            return True
        if re.search(r"(?:每|各|单|某一)(?:一)?(?:款|个商品)|单品|都给|均分|平分|给(?:几|一)款", q):
            return True
    # The order volume is fixed. Fewer coupons, lower spend and more units
    # sold are different requests, even when expressed in one sentence.
    if re.search(r"(?:多|少|多点|少点|更多|更少)卖|卖(?:出|得)?(?:更|越|尽量)?[多少]|订单(?:要|再|更|越|尽量|尽可能)*[多少]|[多少](?:一些|点|些)?订单", q):
        return True
    if re.search(r"(?:[多少][发用]|增加|减少|缩减|提升|降低)(?:一点|点|些|一些)?(?:发|优惠)?券(?!费|成本|支出|开支|投入|开销|补贴|的钱|的费用)", q):
        return True
    return False


def pending_choice(q):
    """A comparison, a deferred decision or a question cannot select an offer."""
    q = re.sub(r"[\s，。、！!,]", "", q)
    if re.search(r"再(?:决定|确定|确认|选|考虑)|都可以|都能接受|[对是]吧|是.*吧$", q):
        return True
    if re.search(r"(?:想|先|请|帮我)(?:确定|确认)(?!选|采用|执行|按)", q):
        return True
    # “比较利润” asks for comparison, while “利润比较高” expresses a preference.
    for match in re.finditer("比较", q):
        left, right = q[:match.start()], q[match.end():]
        if not re.search(r"(?:利润|收益|毛利|净利|盈利|回报|券费|费用|成本|补贴|开支|支出|供货|分货|分配|货源|"
                         r"选|选择|选定|希望|给我|采用|按|要|让)$", left):
            return True
        if not re.match(r"(?:[高低大小多少]|均衡|均匀|分散|省钱)(?:$|的|一?[点些]|就好|为主)", right):
            return True
    return False


def unranked_request(q):
    """Keep coupon count, saving direction and product scope separate."""
    q = re.sub(r"[\s，。、！!,]", "", q)
    # General concern about a shortage can guide the outage review. A
    # request to optimize a designated product needs a SKU and a separate goal.
    if "主力" in q and not re.fullmatch(
        r"(?:这次|本次)?(?:我|我们)?(?:最)?怕主力(?:单品|商品)(?:临时)?(?:断货|缺货)", q
    ):
        return True
    # 降低发券成本 and 少发券 are different objectives. Strip only known
    # monetary expressions so an unrelated clause cannot mask a count.
    rest = _COUPON_EXPENSE.sub("", q)
    rest = re.sub(r"发券(?:要|想|尽量|尽可能)?少(?:花|掏|付)(?:一点|点|些)?钱|少花(?:一点|点|些)?钱发券", "", rest)
    if "发券" in rest:
        return True
    # Saving less is the opposite of spending less.
    if re.search(r"(?:少|减少|降低|压低|缩减)(?:一点|点|一些|些)?(?:节省|节约|省)|"
                 r"(?:节省|节约|省下|省钱|省的).*(?:少|低|小|减少|缩减)", q):
        return not re.fullmatch(r"能省下?多少(?:券费|费用|钱)?就省多少", q)
    if re.search(r"集中|依赖|只靠|押在", q):
        protected = re.sub(r"(?:避免|不要|不想|不希望|怕|减少|降低|分散对|不)(?:订单都|过于|太|过度|都|对(?:某一款|单款|单品)的)?"
                           r"(?:集中|依赖|只靠|押在)", "", q)
        if re.search(r"集中|依赖|只靠|押在", protected) and (
                re.search(r"过于|过度|太集中", protected) or re.search(_SPREAD, q)):
            return True
    return False


def unsupported_direction(q):
    # The solver can minimize expenditure, but has no count of coupons.
    # Require every coupon reference to name a monetary measure.
    monetary = _COUPON_EXPENSE.sub("", q)
    monetary = re.sub(r"券(?:费|的?钱|的?补贴)|少花(?:一点|点|些)?钱发券|发券(?:要|想|尽量|尽可能)?少(?:花|掏|付)(?:一点|点|些)?钱", "", monetary)
    if "券" in monetary:
        return True
    # “集中风险” alone gives no direction. Never translate a request to
    # concentrate the allocation into an instruction to spread it.
    if "集中" in q and re.search(r"风险|压力|断货|缺货", q):
        rest = re.sub(r"(?:降低|减少|控制|避免|分散|不要|不希望|不想|担心|怕|不)"
                      r"(?:订单|商品|供货|货源|分货|风险|压力)?(?:都|过于|过度|太)?集中", "", q)
        return "集中" in rest
    return False


def assortment_constraint(text):
    """Slot limits are separate from ranking by profit, spend or peak load."""
    q = re.sub(r"[\s，、。！!,]", "", text)
    # Avoiding dependence on one SKU is compatible with spreading the load.
    q = re.sub(r"(?:不希望|不想|不要|避免|别|不能|不|怕)(?:都|过度|过于|太)?"
               r"(?:只靠|只用|只选|依赖)(?:单品|单款|一款|一个)(?:商品)?", "", q)
    return bool(re.search(
        r"(?:只|仅|就|最多|限)(?:靠|依赖|选定|选用|选择|选|用|给|要|安排|采用|考虑|做|分给|上架|上|售|卖|推|保留|限)?"
        r"(?:单款|单品|[一1１](?:款|种|个商品|个品种|个品类))"
        r"|(?:仅限|只能|只可|仅可|最多)(?:上架|选择|选|用|做|卖|采用|安排|保留)?(?:单款|单品|[一1１][款种])"
        r"|(?:单款|单品|[一1１][款种])(?:商品)?(?:就好|就行|即可|为限)"
        r"|(?:不|别|勿)(?:要)?(?:选|用|上架)?多款"
        r"|(?:上架|只选|只用|选用|只卖|只要|选择|限|至少|最多|保留|不得超过|用满|恰好|限定)"
        r"(?:[0-9０-９]+|[一二两三四五六七八九十]+)(?:个)?(?:款|种|商品)"
        r"|(?:多|少)(?:选择|选用|选|用|安排|给|分给|采用)(?:一点|一些|点|些)?(?:几款|商品|款)"
        r"|(?:选择|选用|选|用|安排|给|分给|采用)(?:更|最|尽量|尽可能)?[多少](?:一点|一些|些|点)?的?(?:几款|款|商品)"
        r"|(?:商品|款数)(?:要|尽量|尽可能|越|更|最)+[多少]", q))


def requires_coverage(text):
    """A peak limit is neither full catalog coverage nor a per-SKU minimum."""
    q = re.sub(r"\s+", "", text)
    product = r"(?:(?:每|所有|全部|全)(?:一)?(?:个|款|种|件)?(?:商品|单品|产品|货品|SKU)|每一?款|每一?种|全款商品)"
    return bool(re.search(
        rf"(?:分给|分到|分配给|分摊到|铺到|覆盖|包括|包含|选上|用上|上架|卖到){product}"
        rf"|{product}(?:都|也|均|一定|至少|各|必须|要|需|得|能|有|分|给|卖|选|上架|参加|参与|用)"
        r"|(?:所有|全部|每一?款|各款|[一二三四五六七八九十0-9０-９]款)(?:商品)?(?:都|均|全部)(?:要|能|需要|必须)?(?:分到|有|参加|参与|上架|选|用|卖|给)"
        r"|(?:都给|全给|全部给|全部分给|都分给|都分到|全都给)(?:单品|单款|一款)"
        r"|(?:每款|每种|每个商品|各款)(?:商品)?(?:最少|至少|不少于)", q, re.I))


# The preference field ranks offers. A condition outside the form cannot
# become true merely because someone clicks an offer or the goals coincide.
_AMOUNT = r"(?:\d+(?:\.\d+)?|[零〇一二两三四五六七八九十百千万半]+)"
_EXTRA_TERMS = re.compile(
    rf"{_AMOUNT}(?:件|元|块|成|折|%|张|个点|小时|天内)"
    rf"|[<>≤≥≦≧=]{{1,2}}{_AMOUNT}|{_AMOUNT}[:∶/比]{_AMOUNT}|[一二三四五六七八九]{{2}}开"
    rf"|(?:至少|至多|上限|下限|封顶|保底|不得少于|不能超|不超|预留|留足|库存|预算|限量|券额)(?:是|为|在|约|到)?{_AMOUNT}(?![款种])"
    rf"|(?:每一?[款种件]|各款|单款|单品|预算|券费|限售|利润底线|至少|至多|限额|留出|保留|预留).{{0,7}}(?:\d+|[两二三四五六七八九十百千万]+)(?!\d|[款种])"
    r"|(?:前|后|最后)[一两二三四五1-5]款|快递|次日达|当日达|现货|包邮|免邮|发货|送达|到货|配送|自提|同城|跨仓|仓库|[省市区]仓|[\u4e00-\u9fff]{2}仓(?:发|出|供|配|$)"
    r"|(?:从|由|在).{2,6}(?:发出|出货|发$)|(?:第[一二三四五1-5]|最后一)款"
    r"|(?:不许|禁止|不能|不准|不要|不)(?:上架|售卖|参与|参加)|指定商品|禁售|限购"
)


def asks_for_choice(q):
    # Short questions often omit the question mark. “就选…吧” is an
    # instruction, while “可以选…” still needs the user's decision.
    q = re.sub(r"^(?:(?:请问|我们|我|这轮|本轮|这次|本次|这场|活动|那|你们|你))+", "", q)
    return bool(re.search(r"^(?:能(?!够|省)|可以)"
                          r"|(?<!就)(?<!都)可以吧?$|(?:行|好)吧$", q))


# An amount or an extra sales condition is never an optimization goal.
# Strip the slot expressions handled separately, without hiding a second limit.
def extra_sales_terms(q):
    rest = re.sub(r"(?:[一二两三四五六七八九十]|\d+)(?:个)?(?:款|种)(?!颜色|规格|尺码)", "", q)
    if re.search(r"\d|[零〇两二三四五六七八九十百千半]|万(?!一)|[壹贰叁肆伍陆柒捌玖拾佰仟]", rest):
        return True
    return bool(re.search(
        r"发票|自提|预售|货到付款|送礼|满额|人群|限学生|限会员|限老人|满减|满赠|满返|买赠|限时|限量|限地区|运费|邮费|包配送|发往|送往|送到|同日达|隔日达|周末|工作日"
        r"|只(?:允许|能|可)?(?:卖|发|售|推|供应|给|面向|提供给)(?!商品$|单[款品]|$)"
        r"|[颜花]色|色款|尺码|规格|会员专享|仅限(?:新|老|会员|本地)|不叠加|不可叠加|必须叠加"
        r"|(?:保留|留出|预留|留足|留够).{0,6}(?:箱|套|份|单|货|库存)|按.{0,6}(?:比例|权重|占比)", rest))


def campaign_constraint(q):
    """Eligibility, fulfilment and participation rules are not ranking goals."""
    return re.search(
        r"先到先得|售完即止|预约|预付|分期|核销|赠券|赠品|赠送|加赠|限时抢购|不可转让"
        r"|(?:仅限|只限|限于|限|仅供|只给|发给|仅对|只对|只支持|仅支持|只接受)"
        r"(?:首次|首单|新客|老客|自营|到店|线上|线下|门店|本地|指定|会员|平台|个人|企业)"
        r"|(?:每[种款]|全部商品|所有商品)(?:也|均|都)?(?:一定|必须|要|需要|得)(?:上架|参加|参与|供货|有货)", q)


def additional_requirement(q):
    """A qualification outside the ranking vocabulary must be resolved first."""
    if re.search(r"(?:另行|额外|另外|另)?(?:收取|(?<!增)加收|另收|扣取)|(?:凭码|凭证|到店)领取|限领"
                 r"|(?:服务|手续|包装|配送|仓储|安装|工本|保险)费|认证|签收|团购|售后|备货量", q):
        return True
    qualifier = re.search(r"必须|务必|须|需要|需提供|需支持|限于|仅限|只限|仅面向|仅对|只在|只做|仅在|只允许", q)
    if not qualifier:
        return False
    # Allow an emphatic ranking such as “必须优先提高利润”.
    rest = q[qualifier.end():]
    return bool(_PREFERENCE_WORDS.sub("", rest)) and not re.search(
        r"确认|同意|批准|审批|决定|比较|参考|查看|核实|讨论|解释|考虑|再说", rest)


# Choosing a ranking cannot acknowledge operational conditions that the
# solver does not model. This check applies even to a single feasible offer.
_TRANSACTION_TERM = re.compile(
    r"叠加|叠用|同享|兼享|同时使用|合并使用|组合使用|拆单|合单|拆包|分单|退货|退换|换货|退单"
    r"|支付|付款方式|刷卡|结算方式|扣税|含税|税[前后费率]|纳税|送货|送达|上门|收货|到货时间"
    r"|跨(?:区|省|市|仓)|调货|调拨|购买渠道|销售渠道|指定渠道|限定|限非|仅供本地|优先供应"
    r"|(?:限|仅|只|禁止|不得|不支持|允许|限制)(?:向|给|通过|面向)?(?:学生|顾客|客户|用户|会员|新人|新用户|注册|当地|本地|线下|线上)"
)


# The preference field ranks offers. Conditions about eligibility or validity
# still need resolution when a ranking is later selected manually.
_PARTICIPATION = re.compile(
    r"不参[加与]|不适用|仅适用|只适用|只对.+生效|除外|不享受|不提供|不发放|不得使用"
    r"|(?:仅|只|不得|禁止)(?:向|面向|发给|供给)|仅发放|仅售|限售|限购|限用"
    r"|有效期|有效时间|过期|作废时间|到期|延期|延长|预订|预定|限于|限当日"
    r"|(?:当天|当日|今天|本日|当晚|购买|下单|付款|结算)(?:才|方可|内|前|后)?(?:有效|可用|使用|用完|生效)"
    r"|(?:必须|只能|不能|不允许|禁止|允许|指定|限制).{0,8}(?:配送|发货|购买|领取|使用|参与|退回|兑换|抵扣)"
)


def possible_outcome(q):
    # “这次就能多赚” is a prediction. “希望这次就能多赚” is an instruction.
    if re.search(r"希望|决定|想要|优先|要求|请选|请按|尽量|尽可能|务必|必须|就选|确认选", q):
        return False
    return bool(re.search(r"(?:就|也|还|才|已经|都|便)(?:可以|能够?|可)(?=.+)", q)
                and not re.search(r"能省(?:下)?多少.*就省|能少则少|就好|就行", q))


def feasibility_only(q):
    """Keep a feasibility remark separate from a request to optimize."""
    if re.search(r"希望|期望|想要|要求|必须|务必|请按|请选|就选|决定|确认选|尽量|尽可能|优先|越.+越", q):
        return False
    return bool(re.search(
        r"(?:利润|收益|毛利|回报|成本|费用|券费|开销|支出|供货|分配|分货|铺货)"
        r"(?:还|也|就|都)?(?:能够?|可以)(?:达到|做到|实现)?(?:最|更|再|较|多|少|均|分散)", q)
        or re.search(r"(?:能|能够)省(?:下)?(?:些|点|一点|一些)?(?:成本|费用|补贴|开销)$", q))


def capability_question(q):
    """Do not convert a capability statement into the user's approval."""
    if re.search(r"想要|希望|决定|确定选|确认选|就选|尽量|尽可能|务必|必须|请按|请选", q):
        return False
    if re.search(r"能省(?:下)?(?:多少|一点|一些|几个|点|些|钱|券费)?(?:券费|钱|费用)?(?:就|则)", q):
        return False
    return bool(re.search(r"^(?:(?:我们|我|这[批场回单轮次]|这一轮|本[次轮]|此次|活动|促销|订单|商品|的))*"
                          r"(?:能|能够)省(?:下)?(?:一点|一些|点|些)?(?:钱|券费|开支|支出|费用)", q)
                or re.search(r"(?:能|能够|可以)(?:做到|实现|选|选到|达成|满足|办到|执行)(?:吧|了)?$", q))


def tentative_request(q):
    # Match the modal after any campaign description, not only at position 0.
    # “尽可能” or “请选…吧” can express a definite choice.
    q = q.replace("尽可能", "").replace("能省多少就省多少", "")
    return bool((re.search(r"(?:能|可以|能够).+吧$", q)
                 or re.match(r"^(?:我|我们|这[批场回单轮次]|这一轮|本[次轮]|此次|活动|促销|订单|商品)+(?:能(?!省)|可以)", q))
                and not re.search(r"请选|决定|确认选|就选|请按|希望|尽量", q))


def ranking_guard(q):
    """A metric alone gives no ordering. A feasibility question gives no consent."""
    # '能省多少就省多少' and '尽可能' express a direction, not a question.
    modal = re.sub(r"尽可能|能省下?多少(?:券费|费用|钱)?就省多少|(?:希望|想要|只要|要求)能", "", q)
    if not re.search(r"希望|想要|要求|期望|愿意|尽量|务必", q) and re.search(
            r"(?:利润|毛利|收益|成本|费用|开销|券费|支出|供货|分配|分货|优先|最高|最低|分散|均摊|均衡|方案)"
            r"(?:还|也|就|都)?(?:能|可以)(?:再|更|选|做到|按|先|提高|提升|低|高|少|多|降|省|分|均|做|给|用|$)", modal):
        return "review"
    if re.search(r"利润|收益|回报|毛利|净利|券费|开销|费用|成本|开支|花费|支出|补贴", q):
        if not re.search(r"优先|首位|第一|为先|为主|看重|重视|注重|选择|选定|追求|争取|最高|最低|最大|最小"
                         r"|[高低大小多少]|提升|提高|增加|增大|降低|压|削减|减少|节约|省|缩减|控制|多赚|做好|做高", q):
            return "figure"
    return None


def _requires_all_products(text):
    # “一款都不能少” refers to an entire set, never to exactly one slot.
    return bool(re.search(
        r"(?:一|1)(?:款|种|个)(?:商品|产品)?(?:都|也)不能(?:少|缺|漏)"
        r"|(?:每|任何)(?:一|1)(?:款|种|个商品)(?:商品|产品)?都(?:要|得|必须)(?:有|上架|参加|参与)",
        text))


def _size_mismatch(q, size, *, extended=False, version=PREFERENCE_VERSION):
    """Compare requested product counts with the actual number of allocated SKUs."""
    digits = r"(?:\d+|[零一两二三四五六七八九十])"
    negate = r"(?:不(?:得|能|要|可|允许|应该|应|可以)?|别)"
    if version >= 39:
        # Match the prohibition before the comparison. Searching for 超过 alone
        # in 禁止超过两款 reverses both the accepted and the rejected choices.
        negate = _COUNT_BAN + _COUNT_ACTION + "?"
    minimum = rf"至少|最少|最低|{negate}(?:少于|低于|小于)"
    maximum = rf"最多|至多|最高|{negate}(?:多于|高于|大于|超过|超出|超)"
    if version >= 39:
        minimum += rf"|{negate}少过"
        maximum += rf"|{negate}多过"
    above = rf"{negate}只|不止|超过|多于|大于|高于"
    below = rf"{negate}达到|不足|少于|小于|低于"
    exact = r"只允许|只能|仅限|仅|只|恰好|刚好|正好|必须|限定|凑齐|上满|用满|选满|上架|选用|使用|安排"
    verb = r"使用|选择|安排|上架|用到|采用|保留|上满|用满|选用|选|用|上|卖|做|是|有|要"
    unit = r"(?:个)?(?:款|种)(?!颜色|尺寸|规格|券|优惠|折扣|搭配|方案|组合|支付|配送)|个(?:商品|品种)"
    if extended:
        exact += r"|一定要|一定得|务必|恰好要|正好要"
        verb += r"|需要|得有|要有|应有"
    ending = r"及?以上|及?以下|以内|起步?|封顶|为限|都(?:要|得|必须)(?:有|上架|参加|参与)"
    if extended:
        ending += r"|缺一不可|一个都不能少|都不能少"
    pattern = (
        rf"(?:(?P<min>{minimum})|(?P<max>{maximum})(?:只能|只可|只允许|只)?"
        rf"|(?P<more>{above})|(?P<less>{below})"
        rf"|(?P<exclude>不能|不要|不得|别)(?=选择|上架|选用|选|用|卖)|(?P<exact>{exact}))?"
        rf"(?:得|可|能|要|允许)?(?:{verb})?"
        rf"(?:(?P<first>{digits})(?:款|种)?(?:至|到|或|-|~|～|—))?(?P<n>{digits})(?:{unit})"
        + (r"(?:不同的?|不同类型的?)?" if extended else "")
        + rf"(?:商品|产品)?(?P<end>{ending})?"
    )

    def number(raw):
        return int(raw) if raw.isdecimal() else "零一二三四五六七八九十".index(raw.replace("两", "二"))

    for match in re.finditer(pattern, q):
        n, suffix = number(match["n"]), match["end"]
        if match["first"]:
            start = number(match["first"])
            ok = size in (start, n) if "或" in match[0] else start <= size <= n
        elif match["min"] or suffix in ("以上", "及以上", "起", "起步"):
            ok = size >= n
        elif match["max"] or suffix in ("以内", "以下", "及以下", "封顶", "为限"):
            ok = size <= n
        elif match["more"]:
            ok = size > n
        elif match["less"]:
            ok = size < n
        elif match["exclude"]:
            ok = size != n
        elif match["exact"] or suffix:
            ok = size == n
        else:
            continue  # Avoid reading “集中在一款商品上” as an exact size.
        if not ok:
            return match.span()
    return None


def _spending_warning(text, plan, budget):
    """Compare hard payment instructions with the actual voucher bill, in cents."""
    for clause in re.split(r"[，,。；;！!]|但是|不过|但(?=不|要|必须)", text):
        if not clause or re.search(r"不要求|不强求|不必|无需|不需要|不是说|并非|并不是|假如|如果|假设|要是|[?？]|吗$", clause):
            continue
        hard = r"不能|不得|不准|不许|禁止|不允许|必须|务必|一分(?:钱)?(?:都|也)不"
        if re.search(r"尽量|尽可能|希望|最好|争取|能否|能不能", clause) and not re.search(hard, clause):
            continue
        if re.search(r"(?:不能|不得|不要|不允许|别|禁止)不(?:发|花|用|付)|(?:也可以|也行|都行|不行|可不可以|怎么办|会怎样)$", clause):
            continue
        spent = plan["spend"]
        if spent and re.search(
                r"(?:不能|不得|不准|不许|禁止|不允许|不要|别|不)(?:再)?(?:发放?|使用|投放|用)(?:任何)?(?:优惠)?券(?!费|上限|预算|成本|数量|也|都|可|的|不)"
                r"|(?:一分钱?|一毛钱?)(?:也|都)?(?:不能|不许|不准|不得|不允许|不)(?:花|出|付|补贴|贴|给)(?!多)"
                r"|(?:不能|不得|不准|不许|不允许|不要|别|不)(?:再)?(?:花|付|出|贴)(?:一分钱?|一毛钱?|任何(?:券费|补贴)|钱(?=$|发券|补贴|买券|贴补))"
                r"|(?:不能|不得|不准|不许|禁止|不允许)(?:有|产生|支付|花费|支出|花|给)(?:任何|一分|一点)?(?:券费|补贴)"
                r"|(?:不花|不出|不付|不用)(?:任何|一点|一分)?(?:券费|补贴)(?!预算)", clause):
            return (f"该方案需要 {spent/100:.2f} 元券费，与不支出券费的要求不符。"
                    "请核对通用券和追加券金额，或选择券费为零的方案。")
        if budget is not None and spent >= budget and re.search(
                r"(?:不能|不要|不得|不许|不允许|别)(?:把|将)?(?:全部|所有|券费|发券|活动|的)*预算(?:全部|全都|都|全)?(?:花光|用光|用完|花完|耗尽)"
                r"|预算(?:不能|不可|不许|别|不要|不得|不允许)(?:全部|全都|都|全)?(?:花光|用光|用完|花完|耗尽)"
                r"|预算(?:必须|一定要|要|得|需)(?:留|剩|余)(?:一点|点|一些|部分|下部分|下点|下一点)"
                r"|预算(?:务必|必须|一定|要|得|需|应|还)*(?:有结余|有剩余|留有余量|留有余额|留有结余|留有余地)"
                r"|(?:留出|留点|保留)(?:一些|一点|部分)?(?:券费)?预算", clause):
            return (f"该方案将用完 {budget/100:.2f} 元券费预算，无法保留余额。"
                    "请调整活动条件或选择有结余的方案。")
    return None


_COUNT_BAN = r"(?:严禁|禁止|不许|不准|不得|不能|不要|不可以|不可|不允许|不应该|不应|别|不)(?:再)?"
_COUNT_ACTION = r"(?:让|允许|安排|有|上架|选择|选取|选出|挑选|选用|使用|选|用|上|卖|挑|加入|推荐)"
_COUNT_REJECTION = (r"(?:(?:不|不能|无法|不可|不予|不可以)(?:接受|同意|通过|批准|允许|认可)|"
                    r"不行|不可以|不可行|不合格|不合适|不符合要求|不准|不能|不可|不许可)")


def _count_bound(clause, size):
    """Translate the entire bound, including the side on which it is negated."""
    prefix = r"(?:活动|本场活动|方案|组合)?(?:上架|参与)?(?:商品|产品)?(?:款数|种类|数量)?"
    suffix = r"(?:参加|参与|入选|上架|加入)?(?:本次|这次)?(?:促销)?(?:活动)?"
    action = _COUNT_ACTION + "?"
    head = prefix + _COUNT_BAN + action
    match = re.fullmatch(head + r"(超过|超出|超|多于|多过|高于|大于|少于|少过|低于|小于)"
                         + action + size + suffix, clause)
    if match:
        bound = "至少" if match[1] in ("少于", "少过", "低于", "小于") else "最多"
        return f"{bound}选{match[2]}款"
    match = (re.fullmatch(head + size + r"及?以(上|下)" + suffix, clause)
             or re.fullmatch(prefix + size + r"及?以(上|下)" + _COUNT_BAN + action, clause))
    if match:
        return ("少于" if match[2] == "上" else "超过") + match[1] + "款"
    match = re.fullmatch(prefix + r"(最多|至多|至少|最少)(?:可以|允许|可|需|需要|要|能|得)"
                         + action + size + suffix, clause)
    if match:
        return match[1] + "选" + match[2] + "款"
    match = re.fullmatch(head + size + r"(?:一起|同时|一同)(?:上架|卖|上|参加|参与)(?:活动)?", clause)
    if match:
        return f"少于{match[1]}款"


def _prohibition(clause, size):
    """Keep the scope of a negation before splitting compound preferences."""
    ban = r"(?:不能|不要|不许|不准|不得|不可|禁止|不允许|别|勿)"
    action = r"(?:上架|选择|选用|使用|选|用|卖|上|参加|参与)"
    together = r"(?:一起|同时|一同|一块儿?)"
    match = re.fullmatch(ban + rf"(?:再)?(?:只|仅)(?:能|允许)?{action}?" + size, clause)
    if match:
        return f"超过{match[1]}款"
    # A leading subject ("两款不能同时卖") may refer to two particular
    # products. Preserve the existing mutual-exclusion clarification.
    match = (re.fullmatch(ban + together + action + size, clause)
             or re.fullmatch(ban + size + together + action + r"(?:活动)?", clause))
    if match:
        return f"少于{match[1]}款"
    match = re.fullmatch(ban + action + size, clause)
    if match:
        return f"不能选{match[1]}款"


def _count_restriction(clause, size):
    """Resolve the whole comparison before interpreting a bare number."""
    head = r"(?:活动|本场活动|方案|组合)?(?:上架|入选|参与)?(?:商品|产品)?(?:款数|种类|数量|数)?"
    bound = re.fullmatch(head + r"(?:的)?(上限|下限)(?:为|是|设为|定为|:|=)?" + size, clause)
    if bound:
        return ("最多选" if bound[1] == "上限" else "至少选") + bound[2] + "款"
    symbolic = re.fullmatch(r"(?:上架|入选)?(?:商品|产品)?(?:款数|商品数|种类数|数量)"
                            r"(<=|>=|≤|≥|=|==|<|>)(\d+)(?:款|种)?", clause)
    if symbolic:
        names = {"<=": "最多选", "≤": "最多选", ">=": "至少选", "≥": "至少选",
                 "<": "少于", ">": "超过", "=": "只选", "==": "只选"}
        return names[symbolic[1]] + symbolic[2] + "款"
    # Negating a strict bound makes the boundary inclusive, and vice versa.
    end = (r"(?:参加|参与|入选|上架)?(?:就|都|也)?(?:是|一律)?"
           + _COUNT_REJECTION + r"(?:的|入选|上架|选|用|参加|参与|了)?")
    match = re.fullmatch(head + _COUNT_BAN + r"(?:一起|一同|同时)" + size
                         + r"(?:上架|入选|参加|参与|加入|卖)(?:活动)?", clause)
    if match:
        return f"少于{match[1]}款"
    head += _COUNT_ACTION + "?"
    comparisons = (
        ("超过|超出|多于|多过|高于|大于", "最多选"),
        ("不足|少于|少过|低于|小于", "至少选"),
        ("至少|不少于|不低于|达到", "少于"),
        ("至多|最多|不超过|不高于|不多于", "超过"),
    )
    for words, bound in comparisons:
        match = re.fullmatch(head + rf"(?:{words})" + _COUNT_ACTION + "?" + size + end, clause)
        if match:
            return bound + match[1] + "款"
    match = re.fullmatch(head + size + r"及?以(上|下)" + end, clause)
    if match:
        return ("少于" if match[2] == "上" else "超过") + match[1] + "款"
    match = re.fullmatch(head + size + end, clause)
    if match:
        return f"不能选{match[1]}款"


def _budget_relation(clause, budget, ban, version):
    if "预算" not in clause:
        return None
    budget = rf"(?:活动)?{budget}(?:总额)?"
    ban = rf"(?:{ban}|不可以|严禁)"
    cost = r"(?:实际)?(?:总)?(?:券费|发券成本|优惠券费用|券费支出)(?:总额)?"
    mandate = r"(?:一定要|必须|务必|需要|应当|要|需|须|应|得)"
    must = mandate + "?"
    if version >= 49:
        # A prohibition on a remainder requires equality, not a spending cap.
        if re.fullmatch(
                rf"{budget}{ban}(?:有|留有|留(?:下|出)?|剩下?)?(?:任何|一点|一分(?:钱)?)?(?:剩余|结余|余额)"
                rf"|{ban}(?:有|留有|留(?:下|出)?)(?:任何|一点|一分(?:钱)?)?(?:(?:剩余|多余)的?{budget}|{budget}(?:余额|结余))"
                rf"|(?:{ban}|不)留(?:下|出)?一分(?:钱)?(?:的)?{budget}"
                rf"|{budget}{mandate}(?:全部|全额|完全)(?:使用|支出|发放|投入)"
                rf"|(?:把|将)?(?:全部|所有)的?{budget}(?:全部)?(?:发完|用尽|用完|花完|花光|用光)", clause):
            return "必须用完预算"
    exact = r"(?:正好|刚好|恰好|刚刚好)"
    allowed = r"(?:可以|允许|可|也可以|也行|也没问题|也能接受)"
    if version >= 43:
        # Spending is already capped, so excluding equality leaves at
        # least one cent, whichever side names the budget first.
        same = r"(?:相等|一样多?|相同|一致|同)"
        unequal = rf"(?:{ban}|不应该?|{must}不)"
        for left, right in ((cost, budget), (budget, cost)):
            if re.fullmatch(
                    rf"(?:要求)?{left}(?:{must}≠|{unequal}(?:正好|刚好|恰好)?等于){right}|"
                    rf"(?:要求)?{left}(?:(?:和|与|跟){right}{unequal}|"
                    rf"{unequal}(?:和|与|跟){right}){same}", clause):
                return "预算不能用完"
        if re.fullmatch(rf"{budget}{must}比{cost}(?:多|高|大)|{cost}{must}比{budget}小", clause):
            return "预算不能用完"
    # Preserve the modal verb regardless of subject or word order.
    funds = rf"(?:(?:全部|所有|整笔)的?)?{budget}"
    spend = r"(?:(?:全部|都|全)?(?:用完|花完|用满|用光|花光|用尽|花尽|耗尽)|(?:全部|全|都)(?:用|花)掉)"
    exhaust = exact + "?" + spend
    for modal, meaning in (
            (allowed, "券费不超过预算"),
            (ban, "预算不能用完"),
            (mandate, "必须用完预算")):
        if re.fullmatch(rf"(?:{cost})?(?:{modal}(?:{exhaust}{funds}|(?:把|将)?{funds}{exhaust})|"
                        rf"{funds}{modal}{exhaust})", clause):
            return meaning
    if re.fullmatch(rf"(?:{cost})?(?:{exhaust}{funds}|(?:把|将)?{funds}{exhaust}){allowed}", clause):
        return "券费不超过预算"
    normal = r"(?:不超过|不高于|不多于|不大于|(?:低于|小于|少于)(?:或|或者)等于|<=|≤)"
    if re.fullmatch(
            rf"{cost}{must}(?:{normal}|{ban}(?:高于|多于|大于|超过)){budget}(?:上限)?|"
            rf"{budget}{must}(?:>=|≥|不低于|不少于|不小于|{ban}(?:低于|少于|小于)){cost}|"
            rf"{cost}(?:{allowed}{exact}?等于{budget}|{exact}?等于{budget}{allowed})", clause):
        return "券费不超过预算"
    # The form already enforces spend <= budget. An inclusive lower bound
    # therefore forces equality, even if a cheaper allocation is available.
    if re.fullmatch(rf"{cost}{must}(?:不低于|不少于|不小于|{ban}(?:低于|少于|小于)|>=|≥){budget}|"
                    rf"{budget}{must}(?:<=|≤|等于|=|==){cost}|"
                    rf"(?:{budget}(?:和|与){cost}|{cost}(?:和|与){budget}){must}(?:一样|相同|相等)", clause):
        return "必须用完预算"
    if re.fullmatch(
            rf"{cost}{must}(?:严格)?(?:低于|少于|小于|<|{ban}(?:达到|等于)){budget}(?:上限)?|"
            rf"{cost}{must}比{budget}(?:少|低)|"
            rf"{budget}{must}(?:严格)?(?:高于|多于|大于|>){cost}|"
            rf"{budget}{ban}(?:全部|全|都)(?:用|花)(?:掉)?|"
            rf"{budget}{must}有(?:剩余|结余|余额)", clause):
        return "预算不能用完"
    if re.fullmatch(
            rf"{cost}{must}{exact}?(?:等于|=|==){budget}(?:上限)?|"
            rf"(?:{cost})?(?:低于|小于|少于){budget}(?:就)?(?:不行|不允许|不可以|不接受)|"
            rf"(?:{cost})?(?:{budget}{exact}{spend}|{exact}{spend}{funds})|"
            rf"{cost}(?:{spend}{funds}|(?:把|将){funds}{spend})|"
            rf"{budget}{ban}(?:剩下?|留下?)(?:一|1)分(?:钱)?", clause):
        return "必须用完预算"


def _sales_count(clause):
    """Normalize a complete product-count instruction, not a mention of a count."""
    if not re.search(r"款|种|个商品", clause):
        return None
    size = r"([一二两三四五六七八九十0-9]+)(?:个?(?:款|种)(?:不同的?|不同类型的?)?(?:商品|产品)?|个商品)"
    # In “排除不到三款的方案” the exclusion reverses the comparison.
    excluded = re.fullmatch(
        r"(?:把|将)?(不到|少于|低于|超过|多于|高于)" + size
        + r"的(?:组合|方案)(?:全部|都)?(?:排除|剔除|不选|不要)", clause)
    if excluded:
        bound = "至少" if excluded[1] in ("不到", "少于", "低于") else "最多"
        return f"{bound}选{excluded[2]}款"

    action = (rf"(?:同时|一起|一共|总共)?(?:{_COUNT_ACTION}|卖出|售出|上架销售|销售|出售|开卖|售卖|"
              r"促销|上线|入选|参与|参加|采用|包含|包括|涵盖|搭配|覆盖|分配给|分给|分到|带上|放入|推出)")
    lower = r"至少|最少|不得少于|不能少于|不少于|不低于|不得低于|不能低于"
    upper = r"最多|至多|不得超过|不能超过|不超过|不多于|不得多于|不高于"
    exact = r"恰好|正好|刚好|只能|仅限|只允许|仅|只|必须|一定要"
    prefix = r"(?:本场活动|这场活动|本次促销|活动|组合|方案)?(?:一共|总共)?"
    # Preserve the entire bound on either side of the verb. Treating
    # “至少上架三款” as “上架三款” would incorrectly exclude four products.
    bound = rf"({lower}|{upper}|{exact})"
    before = rf"(?:必须|要求|需要|务必|要)?{bound}(?:需要|要|得|能|可|允许|只能|只)?{action}"
    after = rf"(?:必须|要求|需要|务必|要)?(?:{action})?{bound}"
    match = re.fullmatch(prefix + before + size, clause) or re.fullmatch(prefix + after + size, clause)
    if match:
        if re.fullmatch(lower, match[1]):
            op = "至少"
        elif re.fullmatch(upper, match[1]):
            op = "最多"
        else:
            op = "只"
        return f"{op}选{match[2]}款"


def _limit_clause(clause, version):
    """Normalize explicit instructions, not hypotheticals or soft preferences."""
    size = r"([一二两三四五六七八九十0-9]+)(?:个)?(?:款|种)(?:商品|产品)?"
    if version >= 41:
        # A common negation covers every item in the list. Reading the
        # second number alone would turn a prohibition into a permitted range.
        digit = r"[零一二两三四五0-5]"
        banned = re.fullmatch(
            _COUNT_BAN + _COUNT_ACTION + rf"((?:{digit}[款种]?(?:或[者是]?|和|与|及|、))+"
            rf"{digit}[款种])(?:商品|产品)?", clause)
        if banned:
            return ",".join(f"不能选{n}款" for n in re.findall(digit, banned[1]))
        interval = re.fullmatch(_COUNT_BAN + _COUNT_ACTION + rf"({digit})[款种]?(?:至|到|[-~])"
                                rf"({digit})[款种](?:商品|产品)?", clause)
        if interval:
            low, high = (int(x) if x.isdecimal() else "零一二三四五".index(x.replace("两", "二"))
                         for x in interval.groups())
            if low <= high:
                return ",".join(f"不能选{n}款" for n in range(low, high + 1))
        clause = re.sub(r"^限制(?=最多|至少|至多|最少)", "", clause)
    if version >= 45 and (limit := _sales_count(clause)):
        return limit
    if version >= 40 and (limit := _count_restriction(clause, size)):
        return limit
    if version >= 39 and (limit := _count_bound(clause, size)):
        return limit
    if version >= 38 and (limit := _prohibition(clause, size)):
        return limit
    head = r"(?:商品|产品)?(?:上架|参与|参加活动|选用|使用|活动)?(?:商品|产品)?(?:款数|种类|数量)?"
    if version >= 41:
        cap = re.fullmatch(head + r"(?:限|限于|最多|至多)(?:选|选择|让|有)?" + size
                           + r"(?:参加|参与|入选|加入|上架)(?:本次|这次|本场)?(?:促销)?(?:活动)?", clause)
        if cap:
            return f"最多选{cap[1]}款"
    if version >= 33:
        clause = re.sub(r"(?:只|仅)(?:准许?|许|可|允许|能|限)(?=上|选|用|使用|挑|卖|搭配|包含|放|推荐|安排|有|[0-9一二两三四五])",
                        "只能", clause)
        clause = re.sub(r"(只能|至多|最多|至少|最少)(?:上|卖|放|有|上架|安排|使用)?(?=[0-9一二两三四五]+(?:个)?(?:种|款))",
                        r"\1选", clause)
    if version >= 32:
        # Translate only explicit SKU limits. A ranking or a question alone
        # does not change how many products can be offered.
        bound = r"(最多|至多|不超过|不得超过|不能超过|不要超过|至少|最少|不少于|不得少于|只允许|只能|只|仅|必须)"
        action = r"(?:挑选?|选取|选出|包含|包括|涵盖|购买|买|搭配|选中|放入|加入|涉及|推荐|安排|上架|选择|选用|选|用)"
        ranking = r"(?:利润优先|成本优先|券费优先|优先考虑利润|总利润最高|利润最高|券费最低|尽量省钱)"
        if version >= 37:
            # In “最多只让两款参加”, 最多 is a ceiling, not an exact count.
            # Keep the negation attached to 超过/少于 even when 让 separates them.
            clause = re.sub(r"^(?:不能|不得|不允许|不要|不许|别)(?:再)?(?:让|允许|安排|有)"
                            r"(超过|多于|少于|低于)(?=[0-9一二两三四五])",
                            lambda m: "最多选" if m[1] in ("超过", "多于") else "至少选", clause)
            clause = re.sub(r"^(?:让|允许|安排)(最多|至多|至少|最少|不超过|不少于)", r"\1", clause)
            participation = re.fullmatch(
                rf"({ranking})?(?:本场活动|活动|方案|组合)?(?:一共|总共)?"
                + bound + r"(?:只|仅)?(?:能|可|允许|准许|准|许|要)?(?:安排|让|有|选)?"
                + size + r"(?:参加|参与|加入|上架|入选|参加促销|参与促销)(?:本次|这次|本场)?(?:促销)?(?:活动|方案|组合)?"
                + rf"({ranking})?", clause)
            if participation:
                before, constraint, count, after = participation.groups()
                clause = f"{before or ''}{constraint}选{count}款{after or ''}"
            else:
                clause = re.sub(r"^(最多|至多|至少|最少)(?:只|仅)?(?:允许|准许|可|能)?让(?=[0-9一二两三四五])",
                                r"\1选", clause)
        limit_match = re.fullmatch(
            rf"({ranking})?(?:组合(?:中|里)?|本场活动|活动|方案(?:中|里)?|商品)?(?:一共|总共)?" +
            bound + r"(?:只能|只可|只允许|可|能|只|允许)?" + action +
            r"([一二两三四五六七八九十0-9]+)(?:个)?(?:款|种)(?:不同的?|不同类型的?)?(?:商品|产品)?(?:即可|就行|就够了|就好)?" +
            rf"({ranking})?", clause)
        if limit_match:
            before, bound, count, after = limit_match.groups()
            if bound in ("至少", "最少", "不少于", "不得少于"):
                relation = "至少"
            elif bound in ("只允许", "只能", "只", "仅", "必须"):
                relation = "只"
            else:
                relation = "最多"
            return ",".join(part for part in (before, f"{relation}选{count}款", after) if part)
    limit = r"(?:最多|至多|最大|最高)" + head + r"(?:为|是|[:：])"
    fixed = re.fullmatch(limit + size, clause)
    if fixed:
        return f"最多选{fixed[1]}款"
    cap = re.fullmatch(head + r"(?:的)?(?:上限|限于|限|控制在|最多为|至多为)"
                       r"(?:为|是|只|选择|使用|选用|上架|选|用|上|到|[:：])?" + size + r"(?:以内|之内|为限)?", clause)
    if cap:
        return f"最多选{cap[1]}款"
    exact = re.fullmatch(r"(?:就选|就用|只选|只用|选定|限定为|固定为|只上|必须上|必须选|必须用)" + size
                         + r"(?:就行|即可|就够了)?", clause)
    exact = exact or re.fullmatch(r"(?:上架|选择|使用|安排|选|用|上)" + size + r"(?:就行|即可|就够了)", clause)
    if exact:
        return f"只选{exact[1]}款"
    if re.fullmatch(r"(?:必须|务必|严格|一定要)?" + size + r"(?:严格|必须|务必)?(?:平摊|均分|等分)", clause):
        return "严格均分"
    voucher = r"((?:额外|追加|通用)(?:优惠)?券|追加补贴|额外补贴)"
    disabled = re.fullmatch(r"(?:禁用|停用|禁止|关闭|不再使用)" + voucher, clause)
    disabled = disabled or re.fullmatch(voucher + r"(?:一律|全部)?(?:禁用|停用|关闭|不发|不使用|禁止使用)", clause)
    if disabled:
        return "不发通用券" if disabled[1].startswith("通用") else "不发追加券"
    budget = r"(?:券费|优惠券|发券)?预算"
    ban = r"(?:不能|不要|不可|不允许|不得|禁止|别|不许|不准)"
    if version >= 40 and (limit := _budget_relation(clause, budget, ban, version)):
        return limit
    if version >= 38:
        # Only qualitative reserves mean at least one cent. A stated amount
        # or percentage must never be weakened into a symbolic balance.
        reserve = r"(?:预留|保留|留出|留有|留下|剩下|留|剩)"
        part = r"(?:一点儿?|一些|一部分|部分|点儿?|些|少量)"
        must = r"(?:至少|一定要|务必|必须|应当|需要|要|需|得|还要){0,2}"
        balance = r"(?:余量|余额|结余|余地|剩余|余款|钱|空间|机动资金)"
        if version >= 43 and re.fullmatch(
                rf"(?:要求)?券费{must}(?:留有|有)(?:余额|结余|剩余|余量|盈余)", clause):
            return "预算不能用完"
        if re.fullmatch(
                rf"(?:给|为)?{budget}{must}(?:{reserve}(?:{part}{balance}?|{balance})|有{balance})|"
                rf"{must}{reserve}{part}(?:的)?{budget}(?:作为备用|备用|应急)?|"
                rf"券费{ban}(?:刚好|正好|恰好)?等于{budget}|"
                rf"{ban}(?:花掉|用掉|用完|花完)(?:全部|所有|整笔)的?{budget}", clause):
            return "预算不能用完"
    if re.fullmatch(ban + r"(?:再)?(?:追加|增加|额外发放?)(?:任何|额外的?)?(?:补贴|优惠券|券)", clause):
        return "不发追加券"
    spend = r"(?:(?:全部|都|全)?(?:用尽|花尽|耗尽|用光|花光|用完|花完|用满)|(?:全部|都|全)(?:花|用)(?:掉|了))"
    if version >= 37:
        # These adverbs qualify exhausting the budget, not the size of a reserve.
        exact = r"(?:刚刚好|刚好|恰好|正好|恰巧|刚巧)"
        clause = re.sub(rf"^({ban}){exact}(?=把|将)", r"\1", clause)
        spend = rf"{exact}?{spend}(?:了)?"
    if version >= 36:
        funds = rf"(?:{budget}|券费|钱)"
        if re.fullmatch(
                rf"{funds}{ban}(?:一分(?:钱)?(?:也|都)?不剩|{spend})|"
                rf"{ban}(?:把|将)?{funds}{spend}|{ban}{spend}{funds}|"
                rf"{funds}(?:至少)?(?:必须|务必|一定要|需要|要|得|需)?(?:至少)?"
                r"(?:预留|保留|留出|留|剩下|剩)(?:至少)?(?:一|1)分(?:钱)?", clause):
            return "预算不能用完"
    if re.fullmatch(budget + ban + spend + "|" + ban + spend + budget + "|" +
                    ban + "(?:把|将)" + budget + spend, clause):
        return "预算不能用完"
    if re.fullmatch(budget + r"(?:必须|务必|一定要|需要|要)" + spend, clause):
        return "必须用完预算"
    return None


_BASE_VOUCHER = r"(?:通用|基础)(?:优惠)?券"
_EXTRA_VOUCHER = r"(?:追加|额外|附加)(?:优惠)?券"
_VOUCHER_PAIR = (rf"(?:{_BASE_VOUCHER}[和与及、]{_EXTRA_VOUCHER}|"
                 rf"{_EXTRA_VOUCHER}[和与及、]{_BASE_VOUCHER}|双券|两种券)")
_VOUCHER_NAME = rf"(?:{_VOUCHER_PAIR}|{_BASE_VOUCHER}|{_EXTRA_VOUCHER}|(?:所有|全部)?(?:优惠)?券)"


def _voucher_types(name):
    if re.fullmatch(_EXTRA_VOUCHER, name):
        return {"extra"}
    if re.fullmatch(_BASE_VOUCHER, name):
        return {"base"}
    return {"base", "extra"}


def _stopped_subject(clause):
    """Only a definite stop for the whole named voucher affects the offer."""
    if "券" not in clause:
        return None
    clause = re.sub(r"^(?:本次活动|这次活动|本次|这次|本轮|全场|目前|现在|请|要求|必须)+", "", clause)
    clause = re.sub(r"(通用|基础|额外|追加|附加)(?=[和与及、](?:通用|基础|额外|追加|附加)(?:优惠)?券)",
                    r"\1券", clause)
    stop = r"(?:停发|停用|暂停(?:发放|使用)?|停止(?:发放|使用)|取消(?:发放|使用)?|作废|停)"
    exhausted = r"(?:发完|用完|领完|用光|发光|耗尽|没(?:有)?了)"
    state = r"(?:已经|已|现在|目前|本次|本轮|暂时|先)?"
    after = re.fullmatch(rf"({_VOUCHER_NAME})(?:都|均|全部)?{state}(?:{stop}|{exhausted})了?", clause)
    before = re.fullmatch(rf"{state}(?:{stop}|{exhausted}|没(?:有)?)了?({_VOUCHER_NAME})了?", clause)
    match = after or before
    return match[1] if match else None


def _skip_voucher_change(previous, following):
    if (re.match(r"^(?:如果|假如|假设|若|万一|要是|比如|例如|假定|仅当|当|请问|是否)", previous)
            or re.fullmatch(r"(?:是吗|对吗|行吗|可以吗|可行吗|能做到吗|真的吗)[?]*", following)):
        return True
    following = re.sub(r"^(?:不过|但是|但|现在|目前|现|刚才|后来|我)+", "", following)
    return bool(re.fullmatch(r"(?:已|已经)?(?:撤回(?:这(?:条|项|个)(?:限制|要求|说法))?|说错了)了?[。!]?", following))


def _voucher_ban(stopped):
    if not stopped:
        return ""
    if len(stopped) == 2:
        return "不发券"
    return "不发追加券" if "extra" in stopped else "不发通用券"


def _stopped_voucher(clause, previous, following):
    """Versions 42 and 43 considered only the immediately following restoration."""
    subject = _stopped_subject(clause)
    if not subject:
        return None
    if _skip_voucher_change(previous, following):
        return ""
    following = re.sub(r"^(?:不过|但是|但|现在|目前|现|刚才|后来|我)+", "", following)
    stopped = _voucher_types(subject)
    restored = re.fullmatch(rf"({_VOUCHER_NAME})?(?:已经|已|又|重新)?"
                            rf"(?:恢复(?:使用|发放)?|可以(?:使用|发放|用))了?({_VOUCHER_NAME})?[。!]?", following)
    if restored:
        stopped -= _voucher_types(restored[1] or restored[2] or subject)
    return _voucher_ban(stopped)


def _voucher_changes(text):
    """Apply successive status reports by voucher type. Keep independent bans and limits."""
    if "券" not in text:
        return text
    parts = re.split(r"([,。;!]|不过|但是|但|并且|而且|且)", text)
    stopped = set()
    previous = implicit = ""
    for i in range(0, len(parts), 2):
        if i and parts[i-1] in ("。", ";", "!", "不过", "但是", "但"):
            previous = ""
        if not parts[i]:
            continue
        clause = re.sub(r"^(?:请|本次活动|这次活动|本次|这次|务必|刚才|之后|随后|后来|最后|现在|目前|现)+", "", parts[i])
        clause = re.sub(r"(^|券)(?:已经|已)?(?:又|也|再次|再度|重新|再)"
                        r"(?=(?:已经|已)?(?:停|暂停|取消|作废))", r"\1", clause)
        subject = _stopped_subject(clause)
        if not subject and implicit and re.fullmatch(r"(?:已|已经)?(?:停发|停用|暂停发放|暂停使用|停)了?", clause):
            subject = implicit
        restore = re.fullmatch(rf"({_VOUCHER_NAME})?(?:都|均|也)?(?:已经|已|又|重新)?"
                               rf"(?:恢复(?:使用|发放)?|可以(?:使用|发放|用))了?({_VOUCHER_NAME})?", clause)
        if restore:
            subject = restore[1] or restore[2] or implicit
        if not subject:
            previous, implicit = parts[i], ""
            continue
        # An independent assertion after a completed conditional ranking is
        # not a consequence of the condition on that ranking.
        if re.search(r"(?:一样|相同|相等|持平).*(?:优先|选)", previous):
            previous = ""
        following = parts[i+2] if i+2 < len(parts) and parts[i+1] == "," else ""
        implicit = ""
        withdrawn = restore and re.fullmatch(r"撤回恢复(?:发放|使用)?(?:的)?要求", following)
        parts[i] = ""
        if withdrawn or _skip_voucher_change(previous, following):
            continue  # A single “如果” can govern multiple coordinated changes.
        previous, implicit = "", subject
        if restore:
            stopped.difference_update(_voucher_types(subject))
        else:
            stopped.update(_voucher_types(subject))
    # Translate the final status once for the existing allocation and backup checks.
    return ",".join(filter(None, ("".join(parts).strip(","), _voucher_ban(stopped))))


def _voucher_scope(clause):
    """Distinguish a ban on all vouchers from a ban on using two together."""
    clause = re.sub(r"^(?:请|要求|必须|一定要|务必|本次活动|这次活动|本次|这次|全场|一律)+", "", clause)
    clause = re.sub(r"(通用|追加|额外)(?=[和与及、](?:通用|追加|额外)(?:优惠)?券)", r"\1券", clause)
    extra = r"(?:额外|追加|附加)(?:优惠券|券|补贴|优惠)"
    base = r"(?:通用(?:优惠)?券|优惠券)"
    pair = rf"(?:{base}(?:和|与|及|、){extra}|{extra}(?:和|与|及|、){base}|(?:这)?[两二2](?:种|类|张)(?:优惠)?券|双券)"
    use = r"(?:使用|用|发放?|投放|享受|抵扣|提供|派发)"
    ban = r"(?:严禁|禁止|不能|不允许|不可|不可以|不许|不准|不得|不要|别|不)(?:再)?"
    if re.fullmatch(rf"{pair}(?:都|均)?{ban}(?:同时|一起|一同|叠加){use}", clause):
        return "通用券与追加券不可叠加"
    off = rf"(?:{ban}{use}|禁用|停用|取消|禁发|不需要|不要)"
    all_types = r"(?:任何(?:一(?:种|张|类)|形式)?|所有|全部|每种)的?(?:优惠)?券"
    if re.fullmatch(
            rf"(?:{off}|免发){all_types}|免发(?:优惠)?券|"
            rf"(?:{pair}|{all_types}|(?:优惠)?券)(?:均|一律|全部|全都|都)?{off}|"
            rf"(?:取消|停用|禁用|禁发|不要)(?:{pair}|(?:优惠)?券)|"
            rf"{ban}(?:有|给|提供)(?:任何(?:形式)?的?)?(?:优惠券|优惠|折扣)", clause):
        return "不发券"
    for name, rule in ((r"通用(?:优惠)?券", "不发通用券"), (extra, "不发追加券")):
        if re.fullmatch(rf"(?:取消|停用|禁发|禁用|不要|不需要|禁止)(?:任何)?{name}|"
                        rf"{name}(?:一律|全部|都|必须)?{off}", clause):
            return rule
    if re.fullmatch(
            r"(?:每款|各款|所有|全部|每件|单件)(?:商品|产品)?(?:收到|享受)?的?(?:每件|单件)?"
            r"(?:优惠券?(?:金额|额度|额)?|券额|补贴金额)(?:都|均)?(?:必须|要|应|须)?(?:保持|完全)?"
            r"(?:统一|一致|一样|相等|相同)", clause):
        return "各款每件优惠金额相同"


def _coupon_clause(clause, version):
    """Only complete directives about this campaign's two voucher types."""
    clause = re.sub(r"^(?:要求|必须|一定要|务必|请)+", "", clause)
    ban = r"(?:不能|不可以|不可|不要|不得|禁止|不允许|不许|不准|别|不)"
    base = r"通用(?:优惠)?券"
    extra = r"(?:额外|追加)(?:优惠券|券|补贴)"
    if version >= 49:
        if version >= 50:
            if re.fullmatch(r"(?:不|不用|无需)禁止(?:使用|发放?)(?:优惠)?券", clause):
                return "允许发券"
            clause = re.sub(r"^(?:(?:发券|用券|发放优惠券)时|活动期间|中(?=绝对|坚决|不能|不得|禁止|不发))", "", clause)
            clause = re.sub(r"(?:绝对|坚决)(?=不能|不得|禁止|不发)", "", clause)
            if re.fullmatch(r"禁发一切(?:优惠)?券", clause):
                return "不发券"
            clause = re.sub(r"^切勿(?=发|使用)", "禁止", clause)
            clause = re.sub(r"^(?:只|仅)有(?=(?:通用|基础|额外|追加)(?:优惠)?券$)", "只发", clause)
            if re.fullmatch(r"(?:优惠券|补贴)(?:一概|一律|全部|都|均)(?:不发放?|禁发|不得发放?)", clause):
                return "不发券"
            for kind, rule in ((base, "不发通用券"), (extra, "不发追加券")):
                if re.fullmatch(rf"{kind}(?:先|暂时)?{ban}(?:发放?|使用|用)"
                                rf"|{ban}(?:发放?|使用|用){kind}|不允许{kind}", clause):
                    return rule
        # “只发通用券” rules out extra vouchers, but does not rule out B
        # when the extra discount is zero. Check actual recipients later.
        scope = r"(?:(?:本次|这次|本场|这场|此次)?(?:活动|促销)|全场|本轮)?"
        subject = r"(?:(?:每款|每种|每件|所有|全部)(?:商品|产品)(?:均|都)?)?"
        only = r"(?:只|仅)(?:能|可|允许|准|限)?(?:发放?|使用|用|领(?:取)?|享受|保留)?"
        prohibit = rf"(?:严禁|{ban})"
        # B is the only SKU eligible for the extra voucher. A stacking
        # ban still permits the extra voucher on its own.
        target = r"(?:商品|产品)?[Bb]"
        directed = rf"(?:{target}{prohibit}|{prohibit}(?:给|让)?{target})"
        if re.fullmatch(scope + directed + rf"(?:再)?(?:发放?|使用|享受|用|领)?{extra}", clause):
            return "不发追加券"
        if re.fullmatch(scope + directed + r"(?:再)?叠加(?:用券|使用优惠券|优惠券|补贴)", clause):
            return "通用券与追加券不可叠加"
        exclusive = rf"(?:是唯一(?:允许|可用)的(?:优惠)?券|以外的?(?:优惠券)?(?:一律|都|均)?{prohibit}(?:使用)?)"
        for kind, rule in ((r"(?:基础|通用)(?:优惠)?券", "不发追加券"), (extra, "不发通用券")):
            if re.fullmatch(scope + subject + rf"(?:{only}{kind}|{kind}{exclusive})", clause):
                return rule
        subsidy = r"(?:任何(?:形式|类型|种类)?的?|所有的?)?(?:补贴|优惠券|券费支出)"
        if re.fullmatch(scope + rf"(?:{prohibit}(?:再)?(?:有|发放?|提供|使用|给|产生)?{subsidy}"
                        rf"|{subsidy}(?:全部|一律|都|均)?{prohibit}(?:发放|使用|提供)?)", clause):
            return "不发券"
    pair = rf"(?:{base}(?:和|与|及|、){extra}|{extra}(?:和|与|及|、){base})"
    if version >= 40:
        prohibit = rf"(?:严禁|不支持|{ban})"
        # Expand a shared noun only inside an explicit pair of voucher types.
        clause = re.sub(r"(通用|追加|额外)(?=[和与及或、](?:通用|追加|额外)(?:优惠)?券)", r"\1券", clause)
        off = r"(?:禁发|禁用|停用|停止发放|停止使用|禁止使用|禁止发放)"
        either = rf"(?:{base}或者?{extra}|{extra}或者?{base})"
        if re.fullmatch(rf"{off}(?:任何|全部|所有)?(?:优惠)?券|(?:优惠)?券(?:一律|全部|都)?{off}|"
                        rf"{prohibit}(?:使用|用|发放?){either}|"
                        rf"{pair}(?:一律|都|全部|均)(?:禁用|停用|不要|不用|不发|不使用|不发放)|"
                        rf"{prohibit}(?:使用|用|发放?){pair}|"
                        rf"{prohibit}(?:给|向)(?:任何|所有)(?:商品|产品)(?:发放?|使用)(?:优惠)?券|"
                        rf"{prohibit}有任何优惠", clause):
            return "不发券"
        if re.fullmatch(rf"(?:严禁|禁用|禁发)(?:再)?(?:加券|追加券|额外券)|"
                        rf"{prohibit}有(?:任何)?(?:附加|额外|追加)优惠", clause):
            return "不发追加券"
        use = r"(?:使用|用|发放?|享受)"
        if re.fullmatch(
                rf"{prohibit}(?:任何形式的?)?(?:券叠券|叠券(?:使用)?|叠加使用优惠券)|{pair}(?:必须)?互斥|"
                rf"(?:{prohibit}{pair}|{pair}{prohibit})(?:同时|一起)(?:生效|抵扣|使用|享受)|"
                rf"{prohibit}既{use}(?:{base}又{use}{extra}|{extra}又{use}{base})", clause):
            return "通用券与追加券不可叠加"
        clause = re.sub(r"^每种(?:商品|产品)", "每款商品", clause)
    if version >= 39:
        stop = rf"(?:严禁|不准|{ban})(?:再)?"
        issue = r"(?:发放?|派发|发给|发出|提供|投放|使用|用)"
        voucher = r"(?:优惠)?券"
        if re.fullmatch(rf"{stop}(?:{issue}(?:任何)?(?:额外|追加|附加)的?|"
                        rf"(?:额外|追加|另行|另外){issue}|加发|增发|多发){voucher}", clause):
            return "不发追加券"
        if re.fullmatch(rf"{stop}{issue}(?:任何)?(?:通用|基础){voucher}", clause):
            return "不发通用券"
        if re.fullmatch(rf"{stop}{issue}(?:任何)?{voucher}", clause):
            return "不发券"
    if version >= 36:
        # Complete prohibitions can refer to both coupons without saying “叠加”.
        if re.fullmatch(
                rf"(?:单件|单款|每件|每款|同一件|一件)?(?:商品)?{ban}(?:同时|一起)?"
                r"(?:使用|用|发放|发|享受|领取|抵扣)(?:这)?(?:双券|(?:两|2|二)(?:种|张|类)(?:优惠券|券|优惠|补贴))", clause):
            return "通用券与追加券不可叠加"
    if version >= 35:
        both = rf"(?:{pair}|(?:这)?两(?:张|种|类)(?:优惠)?券|双券)"
        together = r"(?:叠在一起|叠加在一起|叠加|叠着|一起|同时|合并|混合|合起来|一块儿?)"
        use = r"(?:使用|用|抵扣|发放|享受|核销)"
        if re.fullmatch(
                rf"(?:同一件商品|每件商品|同一款商品|每件|每款)?(?:"
                rf"(?:只|只能|只允许|仅|仅可|最多|至多|最多只能){use}(?:一|1)(?:张|种)(?:优惠)?券|"
                rf"{ban}(?:把|将)?{both}{together}{use}?|{both}{ban}{together}{use}?|"
                rf"{ban}{together}{use}{both}|{both}{ban}同用|"
                rf"(?:{base}{ban}(?:跟|与|和){extra}|{extra}{ban}(?:跟|与|和){base})(?:同用|{together}{use}?)"
                rf")", clause):
            return "通用券与追加券不可叠加"
    if re.fullmatch(
            rf"(?:{pair}|(?:两种|两张)?(?:优惠券|优惠|补贴|券))?{ban}"
            r"(?:叠券|券上加券|叠加(?:使用|发放|优惠券|优惠|补贴)?|叠用|同享|兼享)"
            rf"|{pair}{ban}(?:同时|一起|合并)(?:使用|用|发放?|享受)"
            rf"|{ban}(?:同时|一起|合并)(?:使用|用|发放?){pair}"
            rf"|{pair}(?:只能选一种|二选一)"
            r"|(?:所有商品|同一件商品|每件商品|每件|每款)?(?:只能|只允许|仅限)(?:享受|使用|用)(?:同)?一种(?:优惠|优惠券|券)", clause):
        return "通用券与追加券不可叠加"
    if re.fullmatch(
            r"(?:每款|各款|每件|所有|不同|全部)(?:商品)?(?:的)?(?:每件|单件)?(?:优惠金额|优惠额|优惠额度|优惠|券额|补贴金额)"
            r"(?:都|均)?(?:必须|要|应|须)?(?:保持|完全)?(?:一致|相同|一样|相等)"
            r"|全场统一优惠(?:金额)?", clause):
        return "各款每件优惠金额相同"
    return None


_FEASIBILITY_QUESTION = re.compile(r"(?:能做到|可行|可以|行|能行|能实现|能满足|能办到)吗[?？]*")


def _active_limits(text, version=PREFERENCE_VERSION):
    """Exclude expressly withdrawn limits without dropping neighbouring rules."""
    if version >= 45 and re.search(r"改为|改成|调整为", text):
        # Only a direct replacement of a complete count clause cancels it.
        # A budget edit or a second, independent bound leaves the first intact.
        parts = re.split(r"([,。;!]|但是|但|并且|而且|且)", text)
        change = re.compile(r"^(?:现在|现|最后|再|又)?(?:改为|改成|调整为)[:：]?")
        for i in range(2, len(parts), 2):
            revised = change.sub("", parts[i])
            if revised != parts[i] and _sales_count(revised) and _sales_count(parts[i-2]):
                parts[i-2], parts[i] = "", revised
        text = "".join(parts)
    if version >= 44:
        # An amendment starts a new directive. Keep it separate from the
        # withdrawal so a second amendment can supersede just that directive.
        text = re.sub(r"((?:撤回|取消|作废)(?:这(?:个|条|项)(?:要求|限制|条件))?)(?=改为|改成|调整为)", r"\1,", text)
        text = re.sub(r"(^|[,。;!]|但是|但|并且|而且|且)(?:现在|现|最后|再|又)?(?:改为|改成|调整为)[:：]?", r"\1", text)
    if version >= 40:
        text = re.sub(r"([,，])\s*(?:但是|但|不过|而且|并且|且)(?=(?:我)?(?:不强求|不做硬性要求|撤回|取消|作废))",
                      r"\1", text)
    clauses = re.split(r"([,，;；。!！]|并且|而且|且|但是|但)", text)
    for i in range(0, len(clauses), 2):
        part = re.sub(r"\s+", "", clauses[i])
        if not (re.search(r"款|种商品|券|预算|补贴|叠加", part)
                or version >= 41 and re.search(r"优惠|折扣|种产品|[一二两三四五0-5]种", part)
                or version >= 47 and part == "严格均分"
                or version >= 51 and re.search(r"[A-Ea-e]", part)):
            continue
        following = re.sub(r"\s+", "", clauses[i+2]) if i+2 < len(clauses) else ""
        if version >= 40:
            if re.fullmatch(r"(?:这|刚才|上面|上一|前面)(?:个|条|项)?(?:限制|条件|要求|说法)(?:撤回|取消|作废)(?:了)?", following):
                clauses[i] = clauses[i+2] = ""
                continue
            # A proposal followed by a feasibility question is not an order.
            if _FEASIBILITY_QUESTION.fullmatch(following):
                clauses[i] = ""
                continue
            if (re.fullmatch(r"(?:不必要求|不要求|不强求|无需|不必)(?:把)?(?:券费)?预算(?:必须|一定要)?(?:用完|花完|用光|花光)", part)
                    or re.fullmatch(r"(?:不必要求|不要求|不强求|无需|不必)(?:必须|一定要)?(?:用完|花完|用光|花光)(?:券费)?预算", part)
                    or re.fullmatch(r"(?:每件|每款|每种)(?:商品)?最多(?:使用|用)(?:一|1)种(?:额外|追加)券", part)):
                clauses[i] = ""
                continue
            if not re.search(r"预算|券|补贴|叠加", part) and re.search(r"[0-9一二两三四五六七八九十]+个?(?:款|种)", part) and (
                    re.match(r"^(?:请问|能否|是否|如果|假设|假如|不要求|我没有要求)", part)
                    or re.search(r"(?:[吗呢]|也可以|也行)[?？]*$|[?？]$", part)):
                clauses[i] = ""
                continue
        if re.fullmatch(r"(?:我)?(?:不强求|不做硬性要求|(?:撤回|取消|作废)(?:这|刚才|上面|上一|前面)?"
                        r"(?:个|条|项)?(?:限制|条件|要求|说法))", following):
            clauses[i] = clauses[i+2] = ""
        elif (re.fullmatch(r"(?:如果|假设|假如|请问|是否|能否|希望|最好|尽量|不要求|我没有要求)"
                           r"(?:最多|至少|只能|不超过|不少于)(?:选|上架|使用|卖)?"
                           r"[一二两三四五六七八九十0-9]+(?:款|种)(?:商品)?[吗呢？?]*", part)):
            clauses[i] = ""
    return "".join(clauses).strip(",，;；。!！ ") if "" in clauses[::2] else text


def _split_ranking(clause):
    """Keep the ranking and the adjoining business rule as separate clauses."""
    metric = r"(?:总?利润|净收益|券费|省钱|分散供货|节省券费|降低券费|提高利润)"
    goal = rf"(?:优先(?:考虑)?{metric}|{metric}(?:优先|为先|最高|最低|最大化|最小化))"
    join = r"(?:[、/+:,]|并要求|并且|而且|以及|且|并|同时|另外|还要|但)?"
    if not re.search(r"券|补贴|预算|促销|组合|[款种]|单品", clause):
        return clause
    clause = re.sub(rf"\(({goal})\)$", r",\1", clause)
    lead = re.fullmatch(rf"({goal}){join}[-•]?(.+)", clause)
    if lead:
        tail = lead[2]
        if tail.startswith("(") and tail.endswith(")"):
            tail = tail[1:-1]
        return lead[1] + "," + tail
    end = re.fullmatch(rf"(.+?){join}[-•]?({goal})", clause)
    return end[1] + "," + end[2] if end else clause


def _separate_requirements(text, version):
    """Keep each complete mandate intact before resolving edits and withdrawals."""
    # Normalization removes whitespace, including line breaks. A clause may
    # end directly before the next mandate. Do not split a pair of voucher
    # names or a list of quantities that share a single predicate.
    # A trailing negation qualifies the preceding quantity in “少于三款不允许”
    # and “上架超过两款不能接受”. Require a new action after a prohibition.
    start = (r"(?:必须|务必|只能|仅限|恰好|禁用|停发|"
             r"(?:不得|不允许|禁止|不许|不能|不可|不准)(?=再|发|使用|用|叠加|超过|少于|多于|上架|卖出)|"
             r"至少|最少|最多|至多|不超过|不少于|预算|券费|"
             r"(?:通用|追加|额外)券(?:和|与|及|必须|禁止|不得|不能))")
    end = (r"(?:[零一二两三四五六七八九十0-9]个?(?:款|种)(?:不同的?)?(?:商品|产品)?|"
           r"(?:禁止|禁用|停发|不得|不允许|不许|不能)(?:再)?(?:使用|发放?|用)?(?:通用|追加|额外|优惠)?券|"
           r"(?:不能|禁止|不得)叠加|(?:用完|花完|用光|花光)预算|有结余|留点余量)")
    if version >= 47:
        command = (r"(?:请|要求|需要|务必|要)?(?:选(?:择|出|用)?|挑选?|上架?|卖出?|安排|让|有)"
                   r"(?=[一二两三四五六七八九十0-9]+个?[款种])")
        spend = r"(?:用(?:足|尽)预算|预算不留余额|不能剩预算)"
        start = rf"(?:{start}|{command}|{spend})"
        end = rf"(?:{end}|{spend})"
    link = (r"(?:另外|此外|还有|接着|并且|而且|以及|并|且|同时|再?加上|外加|还|也)"
            r"(?:还|也)?(?:要求|需要|要|需|须|得)?")
    if version >= 50:
        clause_start = (rf"(?:{start}|(?:只|仅)(?:允许|能|可|用|发|有)|不发|禁止|严禁|不许|不得|"
                        r"不允许|不能|每款|要求|预算|补贴|禁发|切勿|本次活动|(?:追加|额外|通用|优惠|发|用)券)")
        link = rf"(?:{link}|前提是|条件(?:为|是)|注意|尤其是|但要|要求|还要)"
        # A line wrap inside a number, a voucher pair or a subject and
        # predicate is not a list separator. Keep these together.
        last = r"(?:(?<=[券贴款种额销余完加发品用放])|(?<=[完尽光余]预算))"
        text = re.sub(rf"{last} [-•]? *(?={clause_start})", "+", text).replace(" ", "")
    # A question, hypothetical or wish can govern the whole phrase. Splitting
    # it would turn the second half into an unconditional instruction.
    if not (re.search(r"款|种|券|预算|叠加|结余|余量", text)
            or version >= 50 and re.search(r"促销|组合|补贴", text)):
        return text
    parts = re.split(r"([,;。!])", text)
    hypothetical = False
    for i in range(0, len(parts), 2):
        clause = parts[i]
        following = parts[i+2] if i+2 < len(parts) else ""
        if i and parts[i-1] != ",":
            hypothetical = False
        if re.match(r"^(?:如果|假设|假如|要是|比如|例如|请问|能否|是否)", clause):
            hypothetical = True
        if (hypothetical or re.match(r"^(?:希望|尽量|最好|(?:我)?(?:没有要求|没要求|不要求|不强求))", clause)
                or re.search(r"[吗呢?]$", clause)
                or _FEASIBILITY_QUESTION.fullmatch(following)):
            continue
        if version >= 50:
            clause = _split_ranking(clause)
            # Keep paired names together when they share the predicate.
            clause = re.sub(r"((?:通用|追加|额外)(?:优惠)?券)、"
                            r"(?=(?:通用|追加|额外)(?:优惠)?券(?:不得同时|禁止同时|不能同时|不可叠加|不能叠加|均|都))",
                            r"\1和", clause)
            clause = re.sub(rf"{last}(?:[+/、]|以及|并且|并|且)(?={clause_start})", ",", clause)
            clause = re.sub(rf"(^|,){link}(?={clause_start})", r"\1", clause)
        else:
            clause = re.sub(rf"^{link}(?={start})", "", clause)
        if version >= 50:
            # “有结余预算” is a single noun phrase, not a second budget clause.
            clause = re.sub(r"有结余(?=(?:券费)?预算)", "有剩余", clause)
        parts[i] = re.sub(rf"({end})(?:和|与|{link}|、)?(?={start})", r"\1,", clause)
    return "".join(parts)


def _single_item_order(clause):
    """A single-item campaign restricts the allocation, not the number of slots."""
    lead = r"(?:(?:这|本)(?:次|场|轮))?(?:活动|促销|方案)?(?:请)?"
    one = r"(?:单品|(?:单一?|同?[一1])(?:款|种)(?:商品|产品|货品)?|(?:单一|同?[一1]个)(?:商品|产品))"
    many = r"(?:多|几)(?:[款种](?:商品|产品|货品|货)?|[个件](?:商品|产品|货品|货))"
    action = r"(?:采用|使用|安排|做|进行|用|选|是|卖|允许|接受)?"
    required = r"(?:必须要?|务必|要求|只(?:能|允许)?|仅(?:限|允许)?|一定要|需要)"
    banned = r"(?:禁止|严禁|不允许|不可以|不得|不能|不许|不要|不接受|不准)"
    share = r"(?:一起|共同|同时)?(?:分担|承担|分摊)(?:销量|供货压力)"
    return re.fullmatch(
        lead + rf"(?:{required}{action}{one}(?:促销活动|促销|活动|参加|供货|销售|上架|参与)?"
        rf"|{banned}{action}(?:组合(?:促销|销售|活动)?|多品促销|多商品组合促销)"
        rf"|{banned}(?:让|由|用)?{many}(?:{share}|(?:共同|同时|一起)?(?:供货|卖|销售|上架|促销|参加活动))"
        rf"|{required}?(?:让|由){one}(?:独自|单独)?承担(?:所有|全部)(?:销量|供货压力))", clause)


def _direct_orders(text, version):
    """Resolve whole commands before withdrawals and corrections change their scope."""
    if not (re.search(r"款|种|个商品|预算|余[额量]|结余|一分", text)
            or version >= 48 and re.search(r"单品|单一|组合|促销|销售|承担|分摊|分担", text)):
        return text
    if version >= 48:
        # A standalone wish or feasibility question must not later match
        # the literal count inside “只做单品” during the manual check.
        body = re.sub(r"^(?:我)?(?:希望|尽量|最好|如果|假如|假设|请问是否|是否|不再要求|没有要求|没要求|不要求)", "", text)
        body = re.sub(r"(?:,(?:能|可|可以)(?:完成|卖|配送|供应|卖出|供货)多少件|吗|呢)?[?。!]*$", "", body)
        if body != text.rstrip("。!") and _single_item_order(body):
            return "待确认"
    sentences = re.split(r"(?<=[。;!?])", text)
    for index, sentence in enumerate(sentences):
        # A request for a feasibility check can apply to all preceding clauses.
        if (_FEASIBILITY_QUESTION.search(sentence)
                or re.match(r"^(?:如果|假设|假如|要是|比如|例如|请问|能否|是否|(?:我)?(?:没有|没|不)要求)", sentence)):
            continue
        parts = re.split(r"([,。;!]|但是|但|并且|而且|且)", sentence)
        soft = False
        for i in range(0, len(parts), 2):
            clause = parts[i]
            if re.match(r"^(?:希望|尽量|最好|不强求)", clause):
                soft = bool(re.search(r"款|种|个商品|预算|余额|结余", clause))
            if soft and not re.match(r"^(?:请|要求|必须|务必|一定要|需要)", clause):
                continue
            # Keep the amendment marker so that only the replaced limit is removed.
            amendment = re.match(r"^(?:现在|现|最后|再|又)?(?:改为|改成|调整为|改(?=选))[:：]?", clause)
            target = clause[amendment.end():] if amendment else clause
            if amendment and re.fullmatch(r"[一二两三四五六七八九十0-9]+个?[款种](?:商品|产品)?", target):
                target = "选" + target
            order = _allocation_directive(target)
            if version >= 48:
                if _single_item_order(target):
                    order = "只选一款"
                elif cap := re.fullmatch(r"允许同时上架([一二两三四五六七八九十0-9]+)[款种](?:商品|产品)?", target):
                    order = f"最多{cap[1]}款"
            if order:
                parts[i] = ("改为" if amendment else "") + order
        sentences[index] = "".join(parts)
    return "".join(sentences)


def _allocation_directive(clause):
    """Recognize commands that do not contain an explicit comparison."""
    if re.search(r"款|种|个商品", clause):
        size = r"([一二两三四五六七八九十0-9]+)(?:个?(?:款|种)(?:不同的?|不同类型的?)?(?:商品|产品)?|个商品)"
        prefix = r"(?:本场活动|这场活动|本次促销|活动|组合|方案)?(?:一共|总共)?"
        # A direct instruction names an exact count even without 只能. Match
        # the whole clause so a question, range or lower bound cannot become
        # an exact quantity. Amendments use this same parser.
        lead = (r"(?:本次活动|这次活动|这次|本次|本场|这场)?" + prefix
                + r"(?:请|麻烦)?(?:帮我|给我)?")
        order = r"(?:必须要?|要求|需要|务必|一定要|要|须|保证|确保)"
        verb = r"(?:选择?|选出|挑选?|选用|上架?|安排|卖出?|售出|采用|推出|搭配|分配给)"
        ending = r"(?:参加|参与|加入|入选|上架|上)(?:本次|这次|本场)?(?:促销)?(?:活动)?"
        direct = re.fullmatch(
            lead + rf"(?:{order}?{verb}|{order}(?:有|让)?|让)" + size
            + rf"(?:{ending})?(?:即可|就行|就好)?", clause)
        direct = direct or re.fullmatch(lead + size + rf"(?:都(?:要|得)?{ending}|就行|即可)", clause)
        if direct:
            return f"只选{direct[1]}款"
    order = r"(?:必须|务必|要求|需要|一定要|要|请)?"
    count = r"[一二两三四五六七八九十0-9]+个?(?:款|种)(?:商品|产品)?"
    split = r"(?:平分|均分|等分|平均分配?)"
    if re.fullmatch(order + rf"(?:按?{count}(?:都)?{order}(?:{split}|一样多|等量)|"
                    rf"{split}给{count})", clause):
        return "严格均分"
    budget = r"(?:券费|优惠券)?预算"
    no = r"(?:不要|不得|不能|别|不允许|不准|不可|不)"
    if re.fullmatch(order + rf"(?:(?:把|将)?{budget}{order}(?:全部|都)?(?:用足|用尽|用掉)|"
                    rf"用足(?:全部|所有)?{budget}|{budget}{no}(?:留下?|剩下?|有)(?:余额|结余|剩余)|"
                    rf"{no}(?:留|剩)(?:下|余)?(?:{budget}|余额|结余)|"
                    rf"(?:{budget})?一分(?:钱)?(?:都|也)?{no}(?:留|剩))", clause):
        return "必须用完预算"


_NO_VOUCHER = re.compile(
    r"(?:绝对|绝|一定|千万|严格|坚决|务必|一律)?"
    r"(?:不得|不可以|不可|不允许|不要|不许|禁止|不能|不准|别|严禁)(?:再)?"
    r"(?:给(?:商品)?[Bb])?(?:使用|发放|发|用|叠加|给予)?"
    r"(?:额外|追加)(?:的)?(?:优惠券|券|补贴)")
_POSITIVE_BALANCE = re.compile(
    r"(?:券费(?:预算)?|用券预算|预算)(?:也|还)?(?:必须|务必|一定要|一定得|至少要?|得|要|需要|一定)?"
    r"(?:(?:留|留出|保留|预留|剩下?|剩余)(?:一点点?|一些|点|些)(?:钱|余额|余量|结余|预算)?"
    r"|(?:有|确保有|保有)?(?:结余|余额|剩余)|不能(?:清零|一分不剩))")
_RANK_LABELS = {
    "profit": r"(?:总|净)?利润(?:最高|最大化|优先)|最高(?:总)?利润",
    "saving": r"券费(?:最低|最少|优先)|最低券费|省钱优先|最省钱",
    "balance": r"分散供货|均衡供货|单款峰值最低|分散优先",
}


def _business_clause(part):
    """Normalize mandates only. Keep soft preferences and questions intact."""
    clause = re.sub(r"^(?:请|本次|这次|本场|这场|本轮|活动|促销|务必|也|还)+", "", part)
    if _NO_VOUCHER.fullmatch(clause):
        return "不发追加券"
    if _POSITIVE_BALANCE.fullmatch(clause) and re.search(r"留|剩|必须|一定|至少|需要|要|得|务必|不能", clause):
        # The smallest strictly positive balance in this ledger is one cent.
        return "预算必须有结余"
    return part


def _veto(part):
    part = re.sub(r"^(?:也|还|同时|并|再|另外|以及|并且|而且|但是|但)+", "", part)
    for name, label in _RANK_LABELS.items():
        option = rf"(?:这个|那个)?(?:{label})(?:的)?(?:那|这)?(?:个|一)?(?:方案|选项|组合)?"
        if (re.fullmatch(rf"(?:请|本次|这次|我)?(?:明确|绝对|务必)?(?:排除|放弃|不选|别选|不要选|不允许选|禁止选|不能选|不要用|不采用|不要采用|不考虑|别用|不允许用|禁止使用|不接受|不要)(?:择)?{option}", part)
                or re.fullmatch(rf"除(?:了)?{option}(?:以外|之外|外)(?:的)?(?:其他|其余)?(?:都|均)?(?:行|可以|可选|能选|可以选|可以接受)?", part)
                or re.fullmatch(rf"{option}(?:除外|不要选|不能选|不选|不要|排除|不考虑|不能用)", part)):
            return name
    return None


def _preference_parts(text):
    return re.split(r"[,，;；。！!、]|但是|但|并且|而且|且|同时|以及|(?=也不|也别|并不选)",
                    re.sub(r"\s+", "", text))


_OPTION_NAME = re.compile("|".join(
    f"(?P<{key}>{pattern})" for key, pattern in _RANK_LABELS.items()
))
_DISALLOW = re.compile(
    r"拒绝|严禁|禁止|排除|除去|剔除|避开|否决|淘汰|划掉|跳过|放弃|作废|免谈|"
    r"别(?:再)?(?:选|用|考虑|采用)|不(?:予|想|再|要|希望|允许|接受|考虑|会|准|能|可|行|选|采纳|同意|使用|用|参加)|"
    r"^除(?:了)?$|^(?:以|之)?外")
_RETRACT = re.compile(r"(?:撤回|作废|取消)(?:刚才|这|上一|前一)?(?:个|条|项)?(?:要求|限制|条件|说法)?")
_OPTION_WORD = re.compile(
    r"^(?:这|那)?(?:一)?(?:个|项|种|款)?(?:方案|选项|组合|目标|选择|排序|策略)?")
_FILLER = re.compile(r"^(?:我(?:们)?|请|本次|这次|本轮|只要|唯独|只|先|暂时|暂|也|还|并|把|将|就|再|都|均|一律|全部|明确|绝对|务必|另外|同时|以及|本场)+")


_COORDINATION = re.compile(
    r"(?:的)?(?:方案|选项|组合|目标|策略)?(?:、|和|或|与|及|以及|还有|或者|跟|外加)"
)
_RANK_CHANGE = re.compile(
    r"(?:而是|而要|而选|而用|改选|改用|换成|改为|只要|只选|只考虑|只接受|优先考虑)"
)


def _rank_parts(text):
    """Keep one predicate with its whole list, split a change of predicate."""
    text = re.sub(r"\s+", "", text)
    result = []
    for clause in re.split(r"[,，;；。！!]|但是|但|并且|而且|且|同时", text):
        names = list(_OPTION_NAME.finditer(clause))
        start = 0
        for left, right in zip(names, names[1:]):
            gap = clause[left.end():right.start()]
            if _COORDINATION.fullmatch(gap):
                continue
            split = re.search(r"(?:也|并|以及|还|都)?(?:不|别|拒绝|排除|放弃|禁止)", gap)
            change = _RANK_CHANGE.search(gap)
            if change or split:
                # "利润最高不要，改选分散" and "不选利润最高也不选分散"
                # have two predicates. Keep a trailing veto with the left item.
                offset = left.end() + (change or split).start()
                if not change and re.fullmatch(r"(?:不选|不要|不行|排除)(?:就选|选|要|用)", gap):
                    offset = left.end() + 2
                result.append(clause[start:offset])
                start = offset
        result.append(clause[start:])
    return result


# Normalize the target and predicate separately. Only use these substitutions
# in the exclusion pass. The original request still determines all SKU limits.
_RANK_LANGUAGE = {
    "利润最高": r"(?:总|净)?利润(?=排序|排名|降序)|(?:能)?赚(?:钱最多|最多(?:的)?钱)|最(?:能)?赚钱|(?:总|净)?利润(?:最大化?|为先|最优)|最高收益|收益最高|最挣钱|优先利润|多赚钱",
    "券费最低": r"最(?:节)?省(?:券费|补贴)|(?:优先)?节省券费|券费最省|最少券费|最省补贴|补贴最低|优先省钱|最?省钱(?:优先)?",
    "分散供货": r"均摊(?:供货压力)?|供货量分摊到各款|平均分配|均衡分配|分散(?:供货压力|供货|优先)?|单款(?:数量|上限)最低",
}
_REJECTION = r"排除|放弃|剔除|去掉|拿掉|舍弃|删去|删掉|删除|移除|移出|淘汰|划掉|跳过|略过|去除|拒绝|否决|禁止"
_RANK_BAN = re.compile(
    rf"{_REJECTION}|严禁|绝不|不准|不许|不可|不能|不接受|不允许|别|不想|不要|不选|不采用|不考虑|不用|"
    r"不打算选|不在考虑范围|算了|免了|禁选|不行")
_NO_BAN = re.compile(
    r"[?？吗]|假设|如果|要是|假如|能否|是否|并非|并不想|不必|无需|不强求|不是不|并不反对|"
    r"误以为|不要为了|不要为|要不要|不代表|不意味着|不需要|不应|"
    rf"(?:取消|撤销|撤回|别|不(?:要|再|用|想|能|可|允许|准|许)?)(?:再|去|把|将)?(?:{_REJECTION})|"
    rf"(?:不|别)(?:要|能|用|准|许|再)?(?:把|将).*(?:{_REJECTION})")

def _rank_language(text):
    import unicodedata
    text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))
    for name, pattern in _RANK_LANGUAGE.items():
        text = re.sub(pattern, name, text)
    return text


def _directive(text):
    # Prefixes can occur in either order on either side of the target list.
    return re.sub(r"^(?:希望|可以|直接|暂时|暂|就|先|还|也|再|既|并|都|均|请|本场|本次|我们|我|务必|一定|明确|坚决|"
                  r"(?:这|那)?[一两二三123]?(?:项|个|种|档)|方式|把|将|这个|那个|的|方案|选项|策略|那一项|这一项|排序|一律)+", "", text)


def _unclear_exclusion(text):
    # Unsupported veto targets must not become an unrestricted manual choice.
    parts = _rank_parts(_rank_language(text))
    for part, following in zip(parts, parts[1:] + [""]):
        if _NO_BAN.search(part) or _RETRACT.fullmatch(following):
            continue
        if (re.search(rf"{_REJECTION}|严禁|禁选|不选|不采用|不接受|禁止选择|别选", part)
                and re.search(r"选项|方案|排序|策略|目标|那一项|组合|利润|赚钱|省钱|供货|券费|均衡|收益", part)
                and not re.search(r"[A-Ea-e]|库存|件|元|预算|追加券|通用券", part)
                and not _rank_limits(part, expanded=True)[0]):
            return True
    return False


_RANK_ONLY = re.compile(
    r"(?:只|仅|仅仅|只能|只允许|仅允许|必须|务必|一定要|保证|一定|就要|唯一)(?:能|可|可以|允许)?"
    r"(?:要|使用|用|选(?:择|用)?|接受|保留|考虑|采用|确定|允许|支持|留下|留|限于?)?(?:的|的是|是)?")
_REST = r"(?:其余|其他|其它|剩下|余下|另外|另)(?:的)?(?:两|2|一|1)?(?:个|项|款|种)?(?:方案|选项|选择|组合|目标|策略)?"
_REST_BAN = re.compile(rf"(?:{_REST})?(?:都|均|全部|一概|一律|全都|统统)*(?:{_REJECTION}|不选|不接受|不要|不考虑|不采用|不允许|不行|不准选|不可选|别选)(?:择|掉)?")
_RANK_NOUN = r"(?:(?:的)?(?:这|那)?(?:一|两|二|[12])?(?:个|项|种|档|类|款)?(?:方案|选项|组合|选择|目标|策略|排序)?)"


def _relative_predicate(text):
    # A modifier cannot reverse which side of a set difference is rejected.
    return re.sub(r"麻烦|请|务必|直接|明确|一并|通通|全部|统统|一概|一律|坚决|暂时|本次|本场", "", text)


def _exclusive_scopes(parts):
    """Bind an exclusive operator to its target set before interpreting vetoes.

    A negative predicate on the complement excludes *other* goals. Never
    consume a quantity, product restriction, or a change of warehouse here.
    """
    blocked, consumed = set(), set()
    revision = re.compile(r"^(?:我|我们|现在|最后|还是|再|现|我又)*(?:改成|改为|调整为|换成|更正为|改(?=选))[:：]?")
    rescinded = re.compile(r"(?:我|我们|这次|本次|本场)?(?:不要求|不强求|(?:别|不用|不要|不必|不需要|不一定要|无需)(?:只|仅))(?:必须|一定|只)?(?:选|选择|接受|考虑|要)?")
    for i, part in enumerate(parts):
        suffix = parts[i+1] if i+1 < len(parts) else ""
        if _NO_BAN.search(part) or _RETRACT.fullmatch(suffix):
            continue
        names = list(_OPTION_NAME.finditer(part))
        if not names or any(not _COORDINATION.fullmatch(part[a.end():b.start()])
                            for a, b in zip(names, names[1:])):
            continue
        head = re.sub(r"^(?:我们|我|本场|这次|本次|这轮|请|就(?!要)|希望|要求|明确|务必请|活动|直接|也)+",
                      "", part[:names[0].start()])
        tail = re.sub("^" + _RANK_NOUN, "", part[names[-1].end():])
        if rescinded.fullmatch(head) and not tail:
            consumed.add(part)
            continue
        changed = revision.match(head)
        if changed:
            head = head[changed.end():]
        restricted_set = head.endswith("在") and bool(re.fullmatch(r"(?:中|里|之间)(?:选|选择|选一|任选一项)", tail))
        if restricted_set:
            head, tail = head[:-1], ""
        following = _relative_predicate(suffix)
        rest = bool((re.fullmatch(_REST + r".*", following) and _REST_BAN.fullmatch(following))
                    or re.fullmatch(rf"(?:不选|不接受|不要|排除|拒绝){_REST}(?:的)?", following))
        except_for = head in ("除", "除了", "除去") or tail.startswith(("之外", "以外", "外"))
        other = re.sub(r"^(?:之外|以外|外)(?:的)?(?:方案|组合|选项|目标|策略)?", "", tail)
        other = _relative_predicate(other)
        only = (_RANK_ONLY.fullmatch(head) and not tail) or (
            not head and re.fullmatch(r"(?:是|为)?唯一(?:允许|可选|接受|能选|可接受|考虑)(?:的)?(?:方案|选项|目标|选择|组合)?", tail))
        complement = except_for and head in ("", "除", "除了", "除去") and (
            (not other and rest) or _REST_BAN.fullmatch(other) or (not other and _REST_BAN.fullmatch(following)))
        if not (only or complement or (rest and head in ("", "要", "选", "选择", "保留") and not tail)):
            continue
        if rest and i+2 < len(parts) and _RETRACT.fullmatch(parts[i+2]):
            continue
        if changed:
            blocked.clear()
        blocked.update(set(GOALS) - {m.lastgroup for m in names})
        consumed.add(part)
        if rest or (complement and not other and _REST_BAN.fullmatch(following)):
            consumed.add(suffix)
    return blocked, consumed


def _rank_limits(text, *, expanded=False, exclusive=False):
    """Resolve polarity against the named option, never against the model vote."""
    if expanded and text:
        text = _rank_language(text)
    if not text or not _OPTION_NAME.search(text):
        return set(), set()
    parts = _rank_parts(text)
    blocked, consumed = _exclusive_scopes(parts) if exclusive else (set(), set())
    for part, following in zip(parts, parts[1:] + [""]):
        if not part or (exclusive and part in consumed) or _RETRACT.fullmatch(following):
            continue
        if re.search(r"[?？吗]|假设|假如|如果|是否|能否|并非|并不想|不必|不用排除|无需排除|不要排除|别排除|不排除|取消排除|撤回|不再排除|不是不|并不反对", part):
            continue
        if expanded and _NO_BAN.search(part):
            continue
        names = list(_OPTION_NAME.finditer(part))
        if not names:
            continue
        # Negative operators may precede or follow a coordinated list.
        head = _FILLER.sub("", part[:names[0].start()])
        tail = _FILLER.sub("", _OPTION_WORD.sub("", part[names[-1].end():].lstrip("的")))
        targets = {m.lastgroup for m in names}
        mandatory = re.fullmatch(r"(?:能|允许|可以)?(?:选|选择|接受|采用|保留|考虑|用)", head) and re.search(
            r"只(?:能|允许|可以)?(?:选|选择|接受|采用|保留|考虑|用)", part) and not tail
        # An unresolved instruction about the remaining options is never a
        # veto of the named option. Let the terms guard ask for clarification.
        if (exclusive and (head in ("除", "除了", "除去") or tail.startswith(("之外", "以外", "外")))
                and re.search(rf"{_REJECTION}|不选|不接受|不要|不考虑|禁止|不允许", tail + following)
                and not _OPTION_NAME.search(following)):
            continue
        object_head = re.sub(r"(?:该|那|这)?(?:一)?(?:个|项|种)?$", "", head)
        negative = _DISALLOW.match(object_head)
        trailing = _DISALLOW.match(tail)
        if expanded:
            negative = negative or _RANK_BAN.match(_directive(object_head))
            trailing = trailing or _RANK_BAN.match(_directive(tail))
        other_subject = r"券|补贴|库存|预算|商品|元|件|款|[A-Ea-e]"
        if not (mandatory or (negative and not re.search(other_subject, head))
                or (trailing and not re.search(other_subject, tail))
                or tail.startswith("除外") or _veto(part)):
            continue
        # Do not extend an exclusion to a second, positively requested option.
        if len(names) > 1 and any(
                not _COORDINATION.fullmatch(part[left.end():right.start()])
                for left, right in zip(names, names[1:])):
            continue
        blocked.update(set(GOALS) - targets if mandatory else targets)
        # Strip only a pure ranking instruction. Budget, SKU and quantity clauses
        # must remain subject to the independent allocation checks.
        if not re.search(r"[A-Ea-e0-9元件款]|预算|补贴|追加|必须|至少|至多|限额|库存|超过", head + tail):
            consumed.add(part)
            if re.fullmatch(r"(?:剩下|其余|其他|其它)(?:的)?(?:两|2)?(?:个|项|款|种)?(?:方案)?(?:都|均)?(?:可以|可选|行|能接受)", following):
                consumed.add(following)
    return blocked, consumed


def _strict_rank_parts(text):
    """Bind alternatives and their complement within one instruction.

    Operators apply to the whole named set. Keep the original clause for
    inventory, pricing and assortment checks; a click cannot erase them.
    """
    parts = _rank_parts(_rank_language(text))
    normalized = []
    for i, clause in enumerate(parts):
        if re.match(r"^(?:我|本次|这次)?(?:不要求|不必|无需|不用|不一定要|不强求)(?:只|仅)", clause):
            if not re.search(r"预算|补贴|件|款数|元|库存|参与|[A-Ea-e]", clause):
                normalized.append(clause.replace("只看", "只选").replace("仅看", "仅选"))
                continue
        if not _OPTION_NAME.search(clause) or _NO_BAN.search(clause):
            normalized.append(clause)
            continue
        following = parts[i + 1] if i + 1 < len(parts) else ""
        if _RETRACT.fullmatch(following):
            normalized.append(clause)
            continue
        # A denial of all other alternatives makes the named set exclusive.
        rest = re.fullmatch(rf"{_REST}(?:一律|全部|统统|都|均|一概)*"
                            r"(?:不予?考虑|不接受|不要|不选|不采用|一律排除|排除|拒绝)", following)
        # A change in predicate can occur without a comma. Only supersede
        # ranking language, never a quantity, bound or price in the same clause.
        revision = re.search(r"(?:改成|调整为|更正为|改为|换成|决定)(?=只|仅|必须|务必)", clause)
        if revision and _OPTION_NAME.search(clause[:revision.start()]):
            prior = clause[:revision.start()]
            if not re.search(r"[A-Ea-e0-9元件款]|预算|补贴|追加|库存|不|别|取消|撤回", prior):
                clause = "最终" + clause[revision.end():]
        first = _OPTION_NAME.search(clause)
        head, targets = clause[:first.start()], clause[first.start():]
        if not re.search("不|别|拒绝|撤回|取消|假定|例如|原本|原来|之前|起初|先前|上次", head):
            op = re.search(r"(?:只(?:能|许|允许|可以)?|仅(?:能|限于?|允许)?|唯一|必须|务必|一定要)"
                           r"(?:按照|按|看|认准|认|选定|选用|采用|考虑|接受|选取|选择|选|要|以|依据|允许|比较|用|保留|关注)*$", head)
            if op and op[0].startswith("只要") and re.search(r"就|即可|可以|也行", targets):
                op = None
            if op or (rest and not re.search("除|之外|以外", clause)):
                prefix = head[:op.start()] if op else head
                if not re.search(r"[A-Ea-e0-9元件款]|预算|补贴|追加|库存|超过|至少|至多", prefix):
                    clause = prefix + "只选" + targets
                    if rest:
                        parts[i + 1] = "其他方案不选"
        normalized.append(clause)
    return normalized


def _binding_goals(text):
    """Resolve hard goal sets from the original request, independent of the vote.

    Intersect simultaneous restrictions. A later decision replaces earlier
    goal choices only. Leave all other clauses for the existing SKU, quantity
    and money checks, including unsupported restrictions.
    """
    parts = _rank_parts(_rank_language(text))
    allowed = set(GOALS)
    consumed = set()
    uncertain = False
    for i, part in enumerate(parts):
        following = parts[i+1] if i+1 < len(parts) else ""
        if not part or _NO_BAN.search(part) or _RETRACT.fullmatch(following):
            continue
        names = list(_OPTION_NAME.finditer(part))
        if not names:
            continue
        before = part[:names[0].start()]
        after = part[names[-1].end():]
        if re.search(r"不|别|无需|撤|取消|假定|举例|原本|原来|之前|一开始|起初", before):
            continue
        # An operator on a group governs every listed member, even when
        # introduced by a preposition or followed by a choice cardinality.
        hard = re.search(r"(?:只(?:能|可以|允许)?|仅(?:限于?|允许|能)?|必须|务必|唯一允许|一定要)"
                         r"(?:可|允许|能|可以|想|希望|愿意)?(?:从|在)?(?:选(?:择|用)?|接受|考虑|保留|采用|用|要)?"
                         r"(?:从|在|的是|的|按)?$", before)
        suffix = re.fullmatch(r"(?:是|为|作为)?(?:必须优先|唯一(?:的)?(?:选项|目标|选择|方案)|"
                              r"(?:硬性|强制|必选|刚性)(?:的)?(?:目标|要求|条件|约束|选项)?)", after)
        if not hard and not suffix and not (
                len(names) >= 2 and re.fullmatch(r"(?:只能|仅能)?(?:二选一|三选一|选一个|选一项)", after)):
            continue
        prefix = before[:hard.start()] if hard else before
        if re.search(r"排除|除去|禁止|避免|取消|反对|不是|(?:要|为)了", prefix):
            continue
        tail = re.sub("^" + _RANK_NOUN, "", after)
        scope = re.fullmatch(r"(?:其中之一|中的一个|当中|之中|中|里面|里|之间|范围内)?(?:做)?(?:进行)?"
                             r"(?:任选|选择|选|二选一|2选1|选其一|任选其一|任选一项|选一个|挑一个)?"
                             r"(?:来|就行|即可|就可以了?|就好|吧|了|才行)?", tail)
        if not suffix and not scope and hard:
            # Explicit denials and complements belong to the polarity pass.
            if not re.search(r"之外|以外|不|除外|排除|拒绝|放弃", tail):
                uncertain = True
            continue
        if any(not _COORDINATION.fullmatch(part[a.end():b.start()])
               for a, b in zip(names, names[1:])):
            uncertain = True
            continue
        if re.search(r"最后|最终|现在|改为|改成|更正|换成|调整为|改选", prefix):
            allowed = set(GOALS)
            uncertain = False
        allowed.intersection_update(m.lastgroup for m in names)
        # Never consume anything but the directive itself.
        if not re.search(r"[A-Ea-e0-9元件款]|预算|优惠|追加|库存|超过|至少|至多", prefix):
            consumed.add(part)
            if ((re.fullmatch(_REST + r".*", following) and _REST_BAN.fullmatch(following))
                    or re.fullmatch(rf"(?:不选|不接受|不要|排除|拒绝){_REST}(?:的)?", following)):
                consumed.add(following)
    return set(GOALS) - allowed, consumed, uncertain


def _goal_limits(text, version):
    if version < 58:
        return _rank_limits(text, expanded=version >= 56, exclusive=version >= 57)
    original = _rank_parts(_rank_language(text))
    parts = _strict_rank_parts(text) if version >= 59 else original
    blocked, directives, pending = _binding_goals(",".join(parts) if version >= 59 else text)
    remaining = ",".join(p for p in parts if p not in directives)
    other, consumed = _rank_limits(remaining, expanded=True, exclusive=True)
    mapped = {raw for raw, part in zip(original, parts) if part in directives | consumed}
    return (set(GOALS) if pending else blocked | other), mapped


def excluded_rankings(text, version):
    """A manual click does not retract an explicit rejection of a candidate."""
    if version >= 55:
        return _goal_limits(text, version)[0]
    if version < 54 or not text or not re.search("排除|放弃|不|别|禁|除", text):
        return set()
    parts = _preference_parts(text)
    blocked = set()
    for part, following in zip(parts, parts[1:] + [""]):
        if re.fullmatch(r"(?:撤回|作废|取消)(?:刚才|这|上一|前一)?(?:个|条|项)?(?:要求|限制|条件|说法)?", following):
            continue
        if goal := _veto(part):
            blocked.add(goal)
    return blocked


def choice_warning(req, goal, plan, *, version=PREFERENCE_VERSION):
    if goal in excluded_rankings(req.preference, version):
        return f"经营偏好已排除“{GOALS[goal]}”。请改选其他方案，或先调整经营偏好。"
    return assortment_warning(req.preference, plan, version=version, terms=req, budget=req.budget)


def _hard_aliases(text, version):
    """Map whole directives only. Keep the submitted words in the request and log."""
    import unicodedata
    if version >= 43 and "预算" in text:
        # Keep the comparison intact before splitting on exclamation marks.
        text = re.sub(r"[!！]\s*[=＝]", "≠", text)
    if 39 <= version < 44:
        text = _active_limits(text, version)
    if version < 40 and re.search(r"撤回|作废|改口|说错|算了|改主意|取消(?:这|刚才|上述|上面|之前|前面|限制|要求)", text):
        return text
    # Browsers flatten pasted line breaks in single-line controls to spaces.
    compact = re.sub(r"\s+", " " if version >= 50 else "", unicodedata.normalize("NFKC", text))
    changed = False
    if version >= 55 and "件" in compact:
        from .speech import cn

        def amount(match):
            n = cn(match[1])
            return str(n) if n is not None else match[1]

        # Leave the submitted preference and model prompt intact. Only normalize
        # complete counts for the same SKU checks as Arabic digits.
        converted = re.sub(r"(?<![0-9万亿点负第])([一二三四五六七八九十百千零两]{1,12})(?=件)", amount, compact)
        changed = converted != compact
        compact = converted
    if version >= 54:
        parts = re.split(r"([,。;!]|但是|但|并且|而且|且|同时)", compact)
        for i in range(0, len(parts), 2):
            normalized = _business_clause(parts[i].replace(" ", ""))
            if version >= 58:
                normalized = re.sub(r"^(?:必须|务必)(?:用|选|使用|选择|选用)(?:商品)?([A-Ea-e])款?$",
                                    r"\1必须参加", normalized)
                normalized = re.sub(r"^(?:商品)?([A-Ea-e])款?(?:禁止|不得|不可|不能)参加$",
                                    r"不使用商品\1", normalized)
            if version >= 57:
                normalized = re.sub(r"^(?:不能|禁止|不可|不允许|不得)(?:再)?(?:使用|选用|用|选)(?:商品)?([A-Ea-e])款?$",
                                    r"不使用商品\1", normalized)
            if version >= 56:
                normalized = re.sub(r"^((?:商品)?[A-Ea-e]款?)也(?=最多|至多|不能超过|不超过)", r"\1", normalized)
            if normalized != parts[i].replace(" ", ""):
                changed = True
                parts[i] = normalized
        compact = "".join(parts)
    if version >= 51:
        direct = allocation_terms.normalize(compact.replace(" ", ""), extended=version >= 52, bounds=version >= 53)
        if direct != compact.replace(" ", ""):
            compact, changed = direct, True
    if version >= 46:
        separated = _separate_requirements(compact, version)
        changed = changed or separated != compact.replace(" ", "")
        compact = separated
    if version >= 40:
        # Simultaneous participation is part of the bound, not a separator.
        compact, joined = re.subn(
            rf"({_COUNT_BAN})同时(?=[一二两三四五六七八九十0-9]+个?(?:款|种))", r"\1一同", compact)
        # Separate coordinated requirements before testing complete clauses.
        # Keep “同时生效”, “不能同时上架两款” and voucher names joined by 、 intact.
        if version >= 41:
            compact, lists = re.subn(r"(?<=[款种])、(?=[零一二两三四五0-5][款种](?!优惠|券|补贴|折扣))",
                                     "和", compact)
            compact, pairs = re.subn(r"((?:通用|额外|追加)(?:优惠)?券?|优惠券)、"
                                     r"(?=(?:通用|额外|追加)(?:优惠)?券)", r"\1和", compact)
            changed = changed or bool(lists or pairs)
        subject = (r"(?:上架(?:商品|款数|超过|多于|少于|不足|最多|最少|至少)|"
                   r"商品(?:数|款数|种类)|款数|预算|券费|所有商品|每款商品|每种商品|"
                   r"通用券(?:与|和)|(?:不允许|严禁|禁用|禁止|不得|不许|不能|不可)|"
                   r"(?:至少|最多|少于|超过|只选|[一二两三四五六七八九十0-9]+款))")
        if version >= 41:
            subject = (rf"(?:{subject}|限(?:制)?(?:最多|至少|选|[一二两三四五0-9])|"
                       r"(?:不许|不要|禁发|取消|不准|不发|不再)(?!求)|"
                       r"(?:每件|每款|各款|单件|全场)|(?:这)?[两二2](?:种|类|张)(?:优惠)?券|"
                       r"双券|(?:通用|优惠|额外|追加)券(?=和|与|及|均|都|不得|不能|禁用|取消))")
        if version >= 42:
            subject = rf"(?:{subject}|停发|停用|暂停|(?:通用|追加|额外|优惠)券(?:已经|已|停|暂停|取消|用完|发完))"
        joiner = r"并且|而且|并|且|以及|还要|还需|同时|、"
        if version < 44:
            joiner += "|但是|但"
        compact, count = re.subn(rf"(?:{joiner})(?:要|需)?(?={subject})", ",", compact)
        changed = changed or bool(count or joined)
    if version >= 49 and re.search(r"券|补贴|预算", compact):
        # Separate a campaign prefix from a complete spending instruction.
        compact, count = re.subn(
            r"(^|[,。;!]|并且|而且|但|且)(?:同时)?(?:本轮|本场|这场|此次)(?:活动|促销)?(?=[^,。;!]*(?:券|补贴|预算))",
            r"\1", compact)
        compact, joined = re.subn(r"同时(?=(?:通用|追加|额外|基础)?(?:优惠)?券(?:一律|都|均|全部)?停[发用])",
                                  ",", compact)
        changed = changed or bool(count or joined)
    if version >= 47:
        orders = _direct_orders(compact, version)
        changed = changed or orders != compact
        compact = orders
    if version >= 44:
        # Resolve a withdrawal only after separating coordinated instructions.
        # Otherwise “最多两款并禁用优惠券，撤回这个要求” loses the count as well.
        if version >= 49:
            # Treat “一律停发” as a status change so a later restart can supersede it.
            compact = re.sub(r"(?<=券)一律(?=停发|停用|停止发放|暂停发放)", "全部", compact)
        active = _voucher_changes(_active_limits(compact, version))
        changed = changed or active != compact
        compact = active
    sentences = re.split(r"(?<=[。;!?])", compact)
    count = r"(?:两|[二三四五2-5])(?:种|款)(?:商品)?"
    ban = r"(?:不要|不得|不能|不许|不允许|禁止|别|不)(?:再)?"
    for index, sentence in enumerate(sentences):
        if version < 40 and re.search(r"取消|不再要求|解除限制|不强求|不做硬性要求|"
                     r"如果|假设|假如|要是|请问|能否|是否|比如|例如|[?]|[吗呢][。!]?$", sentence):
            continue
        simultaneous = "同时"
        if version >= 40:
            simultaneous += r"(?!使用|发|用|享受|核销|抵扣|上|选|卖|参加|参与|生效)"
            if version >= 45:
                simultaneous += r"(?!销售|售出|出售|开卖|售卖|促销|推出|入选|覆盖|包含|分配给)"
        elif version >= 38:
            simultaneous += r"(?!使用|发|用|享受|核销|抵扣|上|选|卖|参加|参与)"
        elif version >= 35:
            simultaneous += r"(?!使用|发|用|享受|核销|抵扣)"
        elif version == 34:
            simultaneous += r"(?!使用|发|用|享受)"
        separator = rf"([,。;!]|但是|并且|而且|且|{simultaneous}|但)"
        parts = re.split(separator, sentence)
        for i in range(0, len(parts), 2):
            clause = re.sub(r"^(?:请|本次活动|这次活动|本次|这次|务必)+", "", parts[i])
            # Only a complete directive such as 取消优惠券 can change a
            # voucher rule. 取消这个要求 still withdraws the previous clause.
            if 42 <= version < 44 and "券" in clause:
                previous = next((v for v in reversed(parts[:i:2]) if v), "")
                following = next((v for v in parts[i+2::2] if v), "")
                stopped = _stopped_voucher(clause, previous, following)
                if stopped is not None:
                    parts[i] = stopped
                    changed = True
                    continue
            if version >= 41 and (directive := _voucher_scope(clause)):
                parts[i] = directive
                changed = True
                continue
            if version >= 40 and re.search(
                    r"取消|撤回|作废|改口|说错|算了|改主意|不再要求|解除限制|不强求|不做硬性要求|"
                    r"如果|假设|假如|要是|请问|能否|是否|比如|例如|[?]|[吗呢]$", clause):
                continue
            if version >= 34 and (directive := _coupon_clause(clause, version)):
                parts[i] = directive
                changed = True
                continue
            if version >= 31:
                normalized = _limit_clause(clause, version)
                if normalized:
                    parts[i] = normalized
                    changed = True
                    continue
            if re.fullmatch(rf"(?:必须|一定要|严格)?(?:{count}(?:必须|一定要|严格)?(?:平分|平均分配)|"
                            rf"(?:平分|平均分(?:配)?|均分)给{count})", clause):
                parts[i] = "严格均分"
            elif re.fullmatch(rf"{ban}(?:给|有|发放?|使用|提供)(?:任何)?(?:额外|追加)的?补贴", clause):
                parts[i] = "不要追加补贴"
            elif re.fullmatch(rf"{ban}(?:给|发放?|提供)?(?:任何)?补贴|一分钱(?:优惠)?券(?:也|都)不发", clause):
                parts[i] = "不发券"
            elif re.fullmatch(rf"{ban}(?:动用|使用|花掉)(?:全部|所有)的?(?:券费)?预算", clause):
                parts[i] = "预算不能用完"
            else:
                continue
            changed = True
        if version >= 40 and changed:
            # Tests for budget, voucher type and count must see the same boundaries.
            sentences[index] = "".join("," if i % 2 and p not in ",。;!" else p
                                       for i, p in enumerate(parts))
        else:
            sentences[index] = "".join(parts)
    return "".join(sentences) if changed else text


def _voucher_clauses(text):
    import unicodedata
    text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))
    return re.split(r"[,。;!]|但是|不过|但(?=不|要|必须)|并且|而且|且|同时|也(?=不(?:能|要|发|用|使|得))", text)


def voucher_rules(text, *, version=PREFERENCE_VERSION):
    """Only explicit prohibitions apply. Do not turn a wish or question into a ban."""
    rules = set()
    for clause in _voucher_clauses(text):
        clause = re.sub(r"^(?:请|麻烦|务必|一定(?!要)|本次活动|这次活动|这场活动|本次|这次|本场)+|了$", "", clause)
        clause = clause.replace("优惠券预算", "券费预算")
        if re.search(r"希望|尽量|最好|能否|能不能|如果|假设|不要求|不必|不是|并非|是否|[？?]|吗$", clause):
            continue
        if version >= 34 and clause == "通用券与追加券不可叠加":
            rules.add("no_stack")
        if version >= 34 and clause == "各款每件优惠金额相同":
            rules.add("uniform")
        if re.fullmatch(
                    r"(?:请|一定要|要|需|必须|务必)?(?:把|将)?(?:券费)?预算(?:一定要|必须|务必|要|需)?(?:全部|都|全)?(?:花光|花完|用完|用满|用光|一分(?:钱)?不能剩)"
                    r"|(?:请|一定要|要|需|必须|务必)?(?:全部)?(?:用尽|用完|用满|用光|花光|花完)(?:全部|所有)?(?:券费)?预算", clause):
            rules.add("full")
        ban = r"(?:不能|不要|不得|禁止|不允许|不许|不准|别|不可|不)(?!不)(?:再)?"
        pair = r"(?:通用(?:优惠)?券(?:和|及|与|、)(?:额外|追加)(?:优惠)?券|(?:额外|追加)(?:优惠)?券(?:和|及|与|、)通用(?:优惠)?券)"
        action = r"(?:发放?|使用|用)"
        if re.fullmatch(rf"{ban}{action}{pair}|{pair}(?:都|均)?{ban}{action}", clause):
            rules.update(("base", "extra"))
        if re.fullmatch(
                r"(?:只能|仅可|只|仅)(?:允许)?(?:发放?|使用|用|保留)通用(?:优惠)?券"
                rf"|{ban}(?:(?:发放?|使用|用|叠加)(?:任何)?(?:额外|追加)的?(?:优惠)?券"
                r"|(?:额外|追加|加发|加)(?:发放?|使用|用)?(?:任何)?的?(?:优惠)?券"
                r"|额外补贴|追加补贴)"
                rf"|(?:额外|追加)(?:的)?(?:优惠)?券{ban}(?:发放?|用|使用|叠加)", clause):
            rules.add("extra")
        if re.fullmatch(rf"{ban}(?:发放?|使用|用)通用(?:优惠)?券|通用(?:优惠)?券{ban}(?:发放?|使用|用)", clause):
            rules.add("base")
    return rules


def _voucher_conflict(req, skus, rules):
    # B alone can receive the extra voucher. Test actual recipients, not
    # just whether the input form has a non-zero amount.
    if rules.isdisjoint(("uniform", "no_stack", "base", "extra")):
        return None
    if req.extra and "B" in skus:
        if "no_stack" in rules and req.coupon:
            return "商品 B 同时使用了通用券和追加券。请取消其中一种券，或选择不含商品 B 的方案。"
        if "uniform" in rules and len(skus) > 1:
            return "商品 B 每件比其他商品多用一张追加券。请取消追加券，或选择每件优惠金额相同的方案。"
        if "extra" in rules:
            return "商品 B 使用了追加券。请将追加券金额调为零，或选择不含商品 B 的组合。"
    if "base" in rules and req.coupon:
        return "该方案使用了通用券。请先将通用券金额调为零。"
    return None


def assortment_warning(text, plan, *, version=PREFERENCE_VERSION, budget=None, terms=None):
    """Check the actual allocation, independent of the maximum allowed slots."""
    import unicodedata
    q = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))
    if version >= 29:
        q = _hard_aliases(text if version >= 50 else q, version)
    if version >= 51:
        limits = allocation_terms.parse(q)
        if budget is None and terms is not None:
            budget = getattr(terms, "budget", None)
        if reason := limits.warning(plan["units"], plan.get("spend"), budget):
            return reason
        q = limits.remaining
    size = len(plan["units"])
    if version >= 26 and _requires_all_products(q):
        return None  # The terms guard requests clarification for every option.
    if version >= 28 and terms is not None:
        rules = voucher_rules(q, version=version)
        if problem := _voucher_conflict(terms, plan["units"], rules):
            return problem
        if "full" in rules and plan["spend"] != terms.budget:
            return (f"该方案券费为 {plan['spend']/100:.2f} 元，未用完 {terms.budget/100:.2f} 元预算。"
                    "请改选符合要求的方案，或调整券费条件。")
    if version >= 26 and "spend" in plan:
        warning = _spending_warning(balance_clause(q) if version >= 27 else q, plan, budget)
        if warning:
            return warning
    if version >= 26 and size == 1 and re.search(
            r"(?:不能|不得|禁止|不许|不允许)(?:把(?:所有|全部)?(?:销量|件数|数量|订单))?"
            r"(?:全部|都|全|只)(?:分给|给|分到|分配给|分配到|压在|放在|集中在)(?:同)?(?:一|1)(?:款|种)", q):
        return "该方案只分配给一款商品。请改选包含多款商品的方案，或调整组合条件。"
    original = q
    q = re.sub(r"((?:只|仅|只能|仅限|最多)(?:选择|选用|使用|采用|上架|选|用|要|卖|做)?)单(?:品|款)(?!利润|价格|成本|库存|限量|毛利)", r"\g<1>一款", q)
    if version >= 24:
        mismatch = _size_mismatch(q, size, extended=version >= 26, version=version)
        if not mismatch:
            return None
        start, end = mismatch
        return (f"该方案有 {size} 款商品，不符合“{original[start:end]}”的上架款数要求。"
                "请调整组合条件，或明确选择符合要求的方案。")
    # Reproduce the original interpretation of archived turns.
    limits = re.finditer(
        r"(?P<kind>至少|最少|不少于|不低于|最多|至多|不得超过|不超过|只能|仅限|仅|只|恰好|正好|必须|限定|"
        r"凑齐|上满|用满|选满|上架|选用|使用|安排|(?:不允许|不能|不要|不得|别)只)?"
        r"(?:使用|选择|安排|上架|用到|采用|保留|上满|用满|选用|选|用|上|卖|做|是|有|要)?"
        r"(?P<number>\d+|[一两二三四五六七八九十])(?:个)?(?:款|种)(?!颜色|尺寸|规格|券|优惠|折扣|搭配|方案|组合)(?P<each>都要有|都要上架|都要参加|都要参与)?", q)
    for match in limits:
        kind, number = match["kind"], match["number"]
        if not kind and not match["each"]:
            continue  # e.g. 避免集中在一款商品上
        n = int(number) if number.isdecimal() else "零一二三四五六七八九十".index(number.replace("两", "二"))
        if kind in ("至少", "最少", "不少于", "不低于"):
            ok = size >= n
        elif kind in ("最多", "至多", "不得超过", "不超过"):
            ok = size <= n
        elif kind and kind.endswith("只") and kind != "只":
            ok = size > n
        else:
            ok = size == n
        if not ok:
            return f"该方案有 {size} 款商品，不符合“{original[match.start():match.end()]}”的上架款数要求。请调整组合条件，或明确选择符合要求的方案。"
    return None


def sales_policy(q):
    """Eligibility, repeat orders and fulfilment require data outside the catalog."""
    return re.search(
        r"自营|临期|冷链|首购|限新|限老|新客专享|首单|资质|出库|发售日期|保质期"
        r"|(?:不能|不得|禁止|不许|不可|不允许)(?:缺少|漏掉|少了|遗漏)任(?:何|意)一款"
        r"|(?:限|只|仅|必须|不能|不许|不得|禁止|不可|不允许).{0,10}(?:重复|多次|再次)(?:下单|购买|领取|领券|使用)"
        r"|(?:每|同一|单个|一个|同个|单一|同一个|同名|同)[个位户名一]?(?:账号|账户|帐号|手机号|顾客|用户|客户|人|会员|地址)"
        r".{0,12}(?:只能|仅能|最多|限|下单|购买|领|用券|买|参加|参与)"
        r"|(?:每个商品|所有商品|全部商品)(?:都|均)(?:要|须|必须)?(?:上架|参加|参与|分到|有货)"
        r"|(?:单款|任何一款|每款|单品).{0,8}(?:过半|一半|比例|占比)", q)


def _requires_exact_distribution(text, *, version=PREFERENCE_VERSION):
    """Peak minimization does not impose full participation or exact equality."""
    import unicodedata
    text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))
    products = r"(?:(?:每一?|各)(?:款|种|个)|(?:全部|所有)(?=款|种|商品|产品|货品|单品|SKU)(?:款|种)?)(?:商品|产品|货品|单品|SKU)?"
    for sentence in re.split(r"[。!！;；]", text):
        # An aspirational spread still needs a deliberate manual choice.
        # A mandatory qualification in the same sentence takes precedence.
        soft = re.search(r"希望|尽量|尽可能|最好|力争|争取", sentence)
        for clause in re.split(r"[，,、]", sentence):
            if re.search(r"不要求|不用|无需|不必|不需要|不强求|不想|不希望|不要", clause):
                continue
            if soft and not re.search(r"必须|务必|严格|一定|不得|都不能|也不能|完全|一模一样|都得", clause):
                continue
            if version >= 33 and re.search(
                    rf"{products}(?:的)?(?:都|均)?(?:要|得|应|须|必须)?(?:平均|严格|完全)?"
                    r"(?:卖出?|售出|销售|分到|分得|分配到?|拿到|供货|上架)(?:的)?(?:件数|数量|份额)?"
                    r"(?:都|均)?(?:要|得|必须)?(?:完全|严格)?(?:相同|相等|一样|同样|一致|等量)", clause, re.I):
                return True
            if re.search(
                rf"(?:一款|一种商品|一个商品)(?:商品)?(?:也|都)(?:不(?:能|可|许|准)|别)(?:漏|少|缺)"
                rf"|{products}(?:全|都|均|全部)(?:得|要|需|须|必须|应)?(?:上架|入选|参加|参与|选中|分到|有份|上$|选$)"
                rf"|{products}(?:的)?(?:分配|分到|分得|分配到|拿到|供应|供货)?的?(?:件数|数量|份额)?"
                r"(?:都|均)?(?:要|得|应|须|必须)?(?:完全|严格|绝对)?(?:均分|等量|一样多|一样|相等|一致|相同)"
                r"|(?:严格|绝对|完全)(?:均分|等分|平均分配|平分|等量分配)", clause, re.I):
                return True
    return False


def balance_clause(text):
    return re.sub(
        r"(^|[，,。；;！!])(?:(?:券费)?预算(?:必须|务必|要|需|须)(?:保留|留有|留|有)(?:一点|部分|一些)?(?:余额|结余|余量|剩余)"
        r"|(?:不能|不准|禁止|不得|别|不要)(?:用完|耗尽|花光|花完|用光)(?:全部|所有)?(?:券费)?预算)(?=$|[，,。；;！!])",
        r"\1预算不能用完", text)


def _budget_terms(text):
    # Only a whole clause with no amount is equivalent to a positive balance.
    # Keep unrelated conditions and explicit amounts for the general guard.
    return re.sub(
        r"(^|[，,。；;！!])(?:(?:券费)?预算(?:必须|务必)有(?:结余|剩余)"
        r"|(?:必须|务必)留出部分(?:券费)?预算)(?=$|[，,。；;！!])",
        r"\1预算不能用完", text)


def _unresolved_voucher_ban(clause, version):
    """Never let a ranking authorize an unparsed prohibition on issuing vouchers."""
    if not re.search(r"(?:追加|额外|通用|基础|优惠)券|补贴", clause):
        return False
    if re.search(r"也可以|也行|都行|并非|不是|不再禁止|不想|不优先|能不能|可不可以|"
                 r"(?:不|不用|无需)禁止|不能不|不得不", clause):
        return False
    ban = r"(?:禁发|禁用|切勿|严禁|禁止|不得|不许|不可|不能|不准|不允许|不要|不发)"
    item = r"(?:(?:追加|额外|通用|基础)(?:优惠)?券|优惠券|补贴)"
    action = r"(?:发放?|使用|提供|给|领用?|叠加|用(?!完|光|尽))"
    if not re.search(rf"{ban}(?:.{{0,8}}{action}.{{0,8}}|发放?|放|再|任何)?{item}(?:了|的)?$"
                     rf"|{item}.{{0,6}}{ban}(?:再)?{action}$", clause):
        return False
    return not voucher_rules(clause, version=version)


def preference_guard(text, *, version=PREFERENCE_VERSION):
    """Distinguish requests for figures and extra conditions from a ranking."""
    hypothetical = version >= 50 and re.match(
        r"^(?:如果|假设|假如|要是|举例|比如|例如|请问|能否|是否)[^。；;!！]*[?？吗呢]$", text.strip())
    import unicodedata
    if version >= 56:
        # A negated veto grants no preference. Ignore only a whole instruction
        # about a named goal, keeping other conditions on either side intact.
        def negated_veto(clause):
            named = _rank_language(clause)
            match = _OPTION_NAME.match(named)
            if not match:
                return False
            action = _directive(_OPTION_WORD.sub("", named[match.end():].lstrip("的")))
            return re.fullmatch(rf"(?:不需要|不用|不要|无需|不必)(?:{_REJECTION})", action)

        if _NO_BAN.search(text) and re.search(_REJECTION, text):
            text = ",".join(c for c in re.split(r"[,，;；。]", text) if not negated_veto(c))
        # Budget normalization can split a goal such as 券费最低 from its
        # trailing veto. Bind goals first, remove only pure directives.
        blocked, instructions = _goal_limits(text, version)
        if version >= 58 and blocked == set(GOALS):
            return "terms"
        if instructions:
            text = ",".join(p for p in _rank_parts(_rank_language(text)) if p and p not in instructions)
    if version >= 29:
        text = _hard_aliases(text, version)
    if version >= 57 and any(
            _OPTION_NAME.search(part) and not _NO_BAN.search(part)
            and re.search(r"之外|以外|其余|其他|另两", part)
            and re.search(rf"{_REJECTION}|不选|不接受|不要|不考虑|不允许", part)
            for part in _rank_parts(_rank_language(text))):
        return "terms"
    if version >= 56 and _unclear_exclusion(text):
        return "terms"
    if version == 55:
        _, instructions = _rank_limits(text)
        if instructions:
            text = ",".join(p for p in _rank_parts(text) if p and p not in instructions)
    elif version == 54 and excluded_rankings(text, version):
        # Explicit exclusions are checked against each proposed goal below.
        # Keep every other clause subject to the usual clarification guard.
        text = ",".join(p for p in _preference_parts(text) if p and not _veto(p))
    if version >= 51:
        text = allocation_terms.parse(text).remaining
        if not text:
            return None
    if version >= 37:
        # An unmatched participation or expenditure mandate must be clarified.
        # A manual choice can resolve a ranking, never a remaining restriction.
        clauses = re.split(r"[,，。;；!！]|并且|而且|且|但", re.sub(r"\s+", "", text))
        for clause, following in zip(clauses, clauses[1:] + [""]):
            if re.fullmatch(r"(?:我)?(?:不强求|不做硬性要求|(?:撤回|取消|作废)(?:这|刚才|上面|上一|前面)?"
                            r"(?:个|条|项)?(?:限制|条件|要求|说法)?)", following):
                continue
            if re.search(r"如果|假设|假如|举例|比如|例如|请问|能否|是否|[?？]|[吗呢]$|取消|撤回|作废|"
                         r"不要求|没有要求|没要求|不强求|不用限制|不限制|不必|无需|不需要|尽量|最好|希望|可以不", clause):
                continue
            if version >= 50 and not hypothetical and _unresolved_voucher_ban(clause, version):
                return "terms"
            if version >= 41:
                # A partly understood prohibition cannot be resolved by
                # clicking a ranking. Recognized restrictions are already
                # normalized and will be checked against the actual units.
                if re.search(_COUNT_BAN + _COUNT_ACTION + r"[一二两三四五0-9]+[款种]?"
                             r"(?:到|至|或|和|与|及|[-~])[一二两三四五0-9]+[款种]", clause):
                    return "terms"
                if (not voucher_rules(clause, version=version)
                        and not re.search(r"也可以|也行|都行|并非|不是|不再禁止|不想|不优先", clause)
                        and re.search(r"不得|不许|不准|不能|不可以|不允许|禁止|严禁|不要|不给", clause)
                        and re.search(r"任何.{0,8}(?:折扣|优惠|券)|每种券|全部券|每张券|额外优惠|追加优惠", clause)):
                    return "terms"
            if version >= 40:
                # Unrecognized negations must not be mistaken for the positive
                # comparison contained inside them when a plan is chosen.
                if re.search(r"[0-9一二两三四五六七八九十]+个?(?:款|种)(?:商品|产品)?"
                             r"(?:就|都|也|是|一律|实在|绝对|真的|肯定|完全|我){0,3}"
                             rf"(?:{_COUNT_REJECTION}|太多|太少|不够)(?:的|了)?$", clause):
                    return "terms"
                if (re.search(r"禁|不得|不允许|不能|不准|不许|不可|不要", clause)
                        and re.search(r"叠券|叠用|券叠券|双券|券.{0,5}互斥", clause)):
                    return "terms"
                if (re.search(r"低于|小于|少于|高于|大于|多于|[<>＜＞≥≤]|必须等于|正好|恰好|刚好", clause)
                        and "预算" in clause
                        and not re.search(r"(?:不|不得|不能|不应|不允许|不许)(?:高于|多于|大于)", clause)):
                    return "terms"
                if ("预算" in clause and re.search(r"务必|必须|一定要|需要|要把|要将|券费要", clause)
                        and re.search(r"(?:用|花|耗)(?:完|光|尽|满)", clause)
                        and "full" not in voucher_rules(clause, version=version)):
                    return "terms"
            if version >= 38 and "预算" in clause and re.search(
                    r"预留|保留|留出|留有|留[个点一几些部]|留得|余额|余量|有剩余|剩下|有结余", clause):
                # Never resolve an unparsed reserve by choosing a ranking.
                if not re.search(r"不用留|不必留|无需留|不留|不需要留|不用预留", clause):
                    return "terms"
            if re.search(r"最多|至多|至少|最少|不超过|不得超过|只让|只允许|只准|只能|必须|"
                         r"(?:不能|不得|别|不许|不要|不允许).{0,6}(?:让|超过|少于|多于|低于)", clause) and re.search(
                    r"[一二两三四五六七八九十0-9]+个?(?:款|种)(?:商品|产品)?(?:参与|参加|入选|加入)", clause):
                return "terms"
            if "预算不能用完" not in clause and re.search(r"预算|券费", clause) and re.search(
                    r"不能|不准|不要|不许|不得|不可|不允许|别|禁止", clause) and re.search(
                    r"(?:耗|花|用|支出|使用)(?:得)?(?:光|完|尽|满)|一分(?:钱)?(?:也|都)?不剩", clause):
                return "terms"
    if version >= 30:
        # Count and positive-balance checks use the actual allocation. Leave
        # compound requests with any other condition for clarification.
        words = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))
        if re.fullmatch(r"(?:必须|最多|至少)(?:上架|使用|选用|选择|选|用)[1-5一二两三四五]款(?:商品)?"
                        r"(?:(?:且|并且|,)(?:券费)?预算必须有(?:结余|剩余))?[。!]?", words):
            return None
    if version >= 28:
        # These complete clauses are checked against the actual allocation.
        # Keep all other clauses for the generic unsupported-terms check.
        if voucher_rules(text, version=version):
            text = "，".join(c for c in _voucher_clauses(text) if not voucher_rules(c, version=version))
        # A minimized peak does not guarantee equal shares.
        for clause in re.split(r"[，,。；;！!]", re.sub(r"\s+", "", text)):
            if re.search(r"[?？]|吗$|能否|尽量|希望|不必|不用|无需|不要求|不需要|不要|不许|不能|不得|禁止|别|不想", clause):
                continue
            if re.fullmatch(
                    r"(?:两|[二三四五2-5])(?:种|款)(?:商品)?(?:的)?(?:数量|件数|分配量)?(?:必须|一定要|要)?(?:一样多|相同|相等|均分)", clause):
                return "terms"
    if version >= 27 and "预算" in text:
        text = balance_clause(re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)))
    if version >= 26 and ("必须" in text or "务必" in text):
        text = _budget_terms(re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)))
    q = re.sub(r"[\s，。、！!,；;]", "", unicodedata.normalize("NFKC", text))
    if not q:
        return None
    if version >= 26 and _requires_all_products(q):
        return "terms"
    if version >= 25 and _requires_exact_distribution(text, version=version):
        return "terms"
    if version >= 35:
        # Never interpret a ranking as permission to ignore an unresolved
        # prohibition. Do not infer stacking from a request to save coupons.
        for clause in re.split(r"[，,。;；!！]", text):
            if version >= 36 and re.fullmatch(r"(?:请)?不用叠券", clause):
                return "terms"
            if (re.search(r"禁止|不准|不得|不能|不许|不允许|不可|不要|不做|不搞|不支持|别", clause)
                    and re.search(r"折上折|双重优惠|重复优惠|叠在|叠着|叠加|共用|同用|同享|混用|兼享", clause)
                    and not re.search(r"取消|不再禁止|不是不能|不必禁止|不要求|无需禁止", clause)):
                return "terms"
    if version >= 34 and re.search(
            r"(?:只|仅|限定|限)(?:允许|能|可)?(?:发货|送货|配送|送|寄送|寄|运|发(?:到|往|至|给))(?:到|往|至|给)?[一-龥]{2,}"
            r"|(?:优惠力度|优惠比例|折扣力度|折扣率)(?:都|均)?(?:必须|要|应|须)?(?:保持)?(?:一致|相同|一样)"
            r"|(?:以外|之外|外地|外省|省外|市外)(?:一律)?不(?:发|送|寄|配送)"
            r"|(?:不能|不得|不许|禁止|不允许|不可)分开(?:下单|发货|配送)", q):
        return "terms"
    if version >= 33:
        # The form supports an overall SKU count, not per-product exclusions
        # or per-customer coupon histories. Do not infer a SKU from a nickname.
        item = r"(?:鼠标|扩展坞|音箱|支架|硬盘盒)"
        restriction = r"(?:不要|不能|不得|禁止|不许|不准|别|不选|不放|不用|不卖|不上|排除|去掉|剔除|只要|仅选|只选|只用|必须|务必)"
        if (re.search(rf"{restriction}.{{0,10}}{item}|{item}(?:这款)?(?:先)?(?:{restriction}|不参加|不参与)", q)
                or re.search(r"(?:不能|不要|不得|禁止|不准|不许|不可|不允许)(?:重复|多次|再次)(?:发放?|用|领|叠加)(?:优惠)?券", q)):
            return "terms"
    if version >= 24 and re.search(
            r"(?:一|每|同一)(?:个|位|名)?(?:人|户|账号|账户|用户|顾客|客户|会员)(?:仅限|只能|限|仅准|只准)?(?:下|领|买)?(?:一|1)(?:单|次|张|券|件|份)"
            r"|(?:不能|不得|不许|禁止|不允许|不可)(?:重复|多次|再次)(?:享受|享有|使用|参加|参与|下单|购买|领取)"
            r"|(?:限制|限|控制|限定)(?:单人|每人|单个用户|每个用户|每个账号|每个账户)(?:下单|购买|领券|用券|领取)(?:次数|数量|额度|金额)"
            r"|(?:单人|每人|每个账号|每个账户)(?:下单|购买|领券|用券|领取)(?:次数|数量|额度|金额)(?:限制|上限|不超过)", q):
        return "terms"
    if version >= 22 and sales_policy(q):
        return "terms"
    # A later “考虑利润” cannot cancel an earlier eligibility requirement.
    if version >= 21:
        clauses = re.split(r"[，,。;；！!、]|(?=优先考虑|先考虑)", unicodedata.normalize("NFKC", text))
        if len(clauses) > 1 and any(additional_requirement(re.sub(r"\s+", "", c)) for c in clauses):
            return "terms"
    if version >= 21 and re.search(
            r"(?:新|老|首次|新注册)(?:用户|顾客|客户|会员)(?:才能|才可|参加|参与|可用|专享|限定)"
            r"|退货|退换|偏远地区|(?:不能|不得|禁止|不允许)(?:寄|邮寄|发往|发到|发至|发$)"
            r"|(?:只|仅)(?:在|向).{1,10}(?:发售|销售|出售|卖|发货)"
            r"|(?:销量|销售额|成交量|订单量)(?:至少|必须|要|需)?(?:翻|增加|增长|达到|超过|不少于)"
            r"|(?:每个商品|各款|每款|每种商品)(?:都|均)(?:要|得|必须|需要)?(?:上架|参加|参与|有货)"
            r"|(?:让|保证|确保)(?:每个商品|各款|每款)(?:都|均)分到"
            r"|(?:每个商品|各款|每款)(?:都|均)(?:要|得|必须|需要)分到", q):
        return "terms"
    if version >= 21 and stated_ranking(text):
        return None
    # Neither mutual exclusion nor a required bundle is a ranking criterion.
    if version >= 20 and re.search(
            r"(?:不能|不可|禁止|不得|不准|不允许|不要|必须|只能|务必)(?:再)?"
            r"(?:(?:同时|一起|共同|一同|搭配)(?:上架|参加|参与|销售|出售|卖|发货|售卖|出货|入选|促销)"
            r"|混卖|混售|搭售|捆绑(?:卖|销售)?|混搭|成套卖|成套销售)"
            r"|(?:要求|必须|需要|商品|款式|品类)互斥", q):
        return "terms"
    if version >= 18 and _PARTICIPATION.search(q):
        return "terms"
    if version >= 16 and _TRANSACTION_TERM.search(q):
        return "terms"
    if version >= 15 and additional_requirement(q):
        return "terms"
    if version >= 14 and campaign_constraint(q):
        return "terms"
    if version >= 13 and extra_sales_terms(q):
        return "terms"
    if version >= 12 and _EXTRA_TERMS.search(q):
        return "terms"
    if re.search(r"(?<![a-zA-Z])[a-zA-Z](?![a-zA-Z])|(?<![a-zA-Z])[A-E]{2,5}(?![a-zA-Z])|华东|华南|华北|华中|西南|东北|西北|"
                 r"(?:各|每个|分|两个|每)仓|(?:仓库|地区|区域)限定|(?:仅|只|必须)(?:在|发往|发|送往|送到|配送到).{1,6}(?:仓|区|省|市|发货|配送)|[各每]仓|"
                 r"(?:每单|每人|每款|每种|每件|每个商品|单款|单品).{0,5}(?:至少|最多|不少于|不超过|限购|上限|下限|必须)|"
                 r"(?:至少|不得超过|超过|低于|不少于|不高于|预算|限量|预留|保留|券费|券额|单价|库存|利润)"
                 r"(?:为|是|剩|只剩|最多|至少)?[0-9零一二三四五六七八九十百千万两]+(?:[.][0-9]+)?(?:件|元|块|成|%|折)|"
                 r"(?:各占|占比|按比例|对半分|按库存比例|各一半|占一半|各半|指定比例|退款率|库存占用比例|分仓|每家门店|每个门店|按销量比例)", q, re.I):
        return "terms"
    if re.search(r"(?:先|暂时|暂|还|暂且)?(?:别|勿|不|不要|不能|不许|不准)(?:直接|马上|自行|替我|自动|着急)?"
                 r"(?:确定|提交|发布|选定|执行|确认|决定采用|替我决定|下单|通过)|"
                 r"待审批|等.{0,12}(?:批准|同意|确认|拍板|再定|再选|再决定|再提交)|"
                 r"(?<!优)先看|给我参考|仅供参考|只看|没说|没表态|前提是|除非|如果|[?？]", q):
        return "review"
    # “给我总利润” asks for a figure, while “给我利润最高的方案” chooses one.
    figure = r"(?:预计|活动|单件|总|净|毛)?(?:利润|收益|回报|成本|券费|开支|开销|费用|投入|花费|补贴|支出)"
    period = r"(?:(?:这|本)(?:次|一?轮|场|批|单)(?:活动)?的?|活动的?)?"
    if version >= 18 and possible_outcome(q):
        return "review"
    if version >= 16 and feasibility_only(q):
        return "review"
    if version >= 15 and capability_question(q):
        return "review"
    if version >= 14 and tentative_request(q):
        return "review"
    if version >= 13:
        guard = ranking_guard(q)
        if guard:
            return guard
    if version >= 12:
        if asks_for_choice(q):
            return "review"
        if re.fullmatch(rf"(?:请|麻烦)?(?:我|我们)?(?:想要|要|想|需要)?{period}{figure}[吧呢]?", q):
            return "figure"
    if (re.search(figure, q) and re.search(r"给我|告诉我|展示|列出|报下|查下|先要|让我看", q)
            and not re.search(r"优先|高|低|少|多|大|小|节省|节约|赚|提升|控制|增加|减少|提高|降低|最大化|最小化|为主|为先", q)):
        return "figure"
    if re.fullmatch(rf"(?:先)?(?:请|我想|麻烦|帮我)?(?:先)?(?:给我|告诉我|展示|列出|看下|报下|查下|看看|把)"
                    rf"{period}(?:发券的?)?{figure}(?:(?:先)?给我|是多少|是|是多少元)?[吧呢]?", q) or re.fullmatch(
            rf"{period}(?:发券的?)?{figure}(?:先给我|给我|是|为|呢|多少|是多少)", q):
        return "figure"
    return None


def preference_hint(kind, *, version=PREFERENCE_VERSION):
    if version >= 13 and kind == "terms":
        return "试算只采用表单中的条件。偏好里还有未计入的限制，请点“调整组合条件”核对。若无法满足，请结束讨论。"
    if version >= 12 and kind == "terms":
        return "当前方案未计入额外限制。请点“调整组合条件”修改相应字段和偏好。无法满足限制时，请结束讨论。"
    if kind == "terms":
        return ("当前分配未计入偏好中的额外条件。请点“调整组合条件”，"
                "将地区、预算等填入对应栏，再修改偏好。如果仍有条件无法设置，请结束讨论。")
    if kind == "figure":
        return "下方列出了各方案的预计总利润和券费。查看金额不会选定方案。"
    return "已保留候选方案，请核对条件后再选择。"


def direction_conflict(text, *, version=PREFERENCE_VERSION):
    q = re.sub(r"\s+", "", text)
    if version >= 11 and preference_guard(q, version=version):
        return True
    if version >= 10 and requires_coverage(q):
        return True
    if version >= 9 and assortment_constraint(q):
        return True
    if version >= 8 and unsupported_direction(q):
        return True
    if version >= 7 and unranked_request(q):
        return True
    if version >= 6 and pending_choice(q):
        return True
    if version >= 5 and outside_objectives(q):
        return True
    if version >= 4 and unsupported_measure(q):
        return True
    if version >= 3 and unclear_priority(q):
        return True
    # The same sentence can mix a colloquial wish with a formal objective.
    # A second priority cannot disappear just because one label is explicit.
    domains = (
        rf"{_EARNINGS}|增收",
        rf"{_EXPENSES}|省钱|节约|少(?:掏|付|花)|发券|补贴|开销",
        r"匀着|摊开|铺开|压货|分散|集中|分摊|均摊|均衡|均匀|平均(?:铺货|分配|供货)|供货压力",
    )
    if sum(bool(re.search(pattern, q)) for pattern in domains) > 1:
        return True
    if _WRONG_WAY.search(q):
        return True
    # Avoiding concentration is a positive request for balanced supply.
    q = re.sub(r"不(?:希望|想|要)(?:让)?(?:分货|供货|货源)?(?:太|过于)?(?:集中|依赖|只靠|押在)", "避免集中", q)
    return bool(re.search(r"不希望|不想|不愿|不打算|不追求|不要求|并非", q))


def compatible_vote(text, goal):
    """Unknown direction or two different priorities require a manual choice."""
    q = re.sub(r"\s+", "", text)
    return {key for key, pattern in _ADVISORY.items() if pattern.search(q)} == {goal}


def merchant_suggestion(text, reply):
    """Validate a model vote on a single business wish, never on new terms."""
    # Recognize a complete direction, not just words such as 钱 or 货.
    # No amount, exception, question or second goal may be left over.
    prefix = r"(?:我|希望|想|要|能|让|请|帮我|尽量|尽可能|这次|本次|这场|活动|的|最好)*"
    gain = r"(?:净收益|利润|净利润|收益|盈余)"
    cost = r"(?:发券的?费用|发券的?开支|券费|补贴(?:负担|支出|开支)?)"
    changes = {
        "profit": rf"(?:拿到|留下|获得|带来|赚到)更多的?{gain}|多留(?:一点|一些|点)的?{gain}|"
                  rf"让?更多的?钱留在店里|{gain}(?:再|能|要)?高(?:一点|一些|些)",
        "saving": rf"少(?:垫|贴|掏|付)(?:一点|一些|点)?(?:券钱|补贴|钱|券费)|"
                  rf"把{cost}(?:压|降)下来|{cost}(?:再|能|要)?(?:小|低|少)(?:一点|一些|些)",
        "balance": r"几(?:款|个|种)(?:商品|产品|货)(?:一起|共同)(?:分担|承担|分摊)(?:销量|供货压力)|"
                   r"(?:减少|降低)对单(?:款|个|一)(?:商品|产品)的依赖",
    }
    vote = {"利润": "profit", "省钱": "saving", "分散": "balance", "均摊": "balance"}.get(reply.strip())
    if vote and re.fullmatch(rf"{prefix}(?:{changes[vote]})[。！!]?", re.sub(r"\s+", "", text)):
        return vote


def interpret(text, response=None, *, version=PREFERENCE_VERSION):
    """Only one clear objective may influence ranking. Keep suggestions advisory."""
    q = re.sub(r"\s+", "", text)
    if version >= 2:
        q = preference_terms(q, version)
        if version >= 3:
            q = q.replace("缺货", "断货")
    if (version >= 1 and undecided_preference(q)) or (version >= 2 and direction_conflict(q, version=version)):
        return None, "ambiguous"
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
    if version >= 5 and re.search(r"控制(?:补贴|券费|(?:发券|优惠券|优惠)(?:的)?(?:支出|成本|开支|费用|投入))", q):
        hits.add("saving")
    if version >= 1 and average_supply(q):
        hits.add("balance")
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
        if version >= 2 and not compatible_vote(q, predicted):
            return None, "unclear"
        return predicted, "suggestion"
    return None, "unclear"


def unconfirmed_goal(text):
    """A common allocation can be previewed without approving an unclear goal."""
    q = preference_terms(text)
    if not q or re.fullmatch(r"(?:先不决定|无偏好|暂无偏好|都可以|都行|没有偏好|不限)[。！!]?", q):
        return False
    if assortment_constraint(q):
        return False  # The matching single-SKU case is checked in unique_decision.
    return not interpret(q)[0]


def check_allocation(req, options, decision, *, version):
    """A goal, even a manually selected one, cannot waive a hard condition."""
    choice = options.get(decision["goal"])
    if version >= 26 and choice:
        warning = choice_warning(req, decision["goal"], choice, version=version)
        if warning:
            return dict(decision, goal=None, route="ambiguous", constraint=warning)
    return decision


def unique_decision(req, options, *, version=PREFERENCE_VERSION):
    """Equal rankings do not prove that an unmodelled slot request was met."""
    if not options:
        return dict(route="blocked", goal=None)
    if version >= 22 and assortment_warning(
            req.preference, options["profit"], version=version, budget=getattr(req, "budget", None), terms=req):
        return dict(route="ambiguous", goal=None)
    if version >= 14 and "比较" in req.preference and pending_choice(req.preference):
        return dict(route="ambiguous", goal=None)
    if version >= 11 and preference_guard(req.preference, version=version):
        return dict(route='ambiguous', goal=None)
    # Balancing the quantities of the selected SKUs is not a requirement
    # to list the entire catalogue. Apply the same full-sentence test here.
    ranking = stated_ranking(req.preference) if version >= 21 else None
    if version >= 10 and requires_coverage(ranking or req.preference):
        return dict(route="ambiguous", goal=None)
    if version >= 9 and assortment_constraint(req.preference):
        single = re.fullmatch(
            r"(?:请|我想|我希望|我)?(?:只|仅|就|最多)(?:选|要|用|上架|选择|做)?"
            r"(?:单款|单品|[一1１][款种])(?:商品)?[。！!]?", re.sub(r"\s+", "", req.preference)
        )
        if not single or len(options["profit"]["units"]) != 1:
            return dict(route="ambiguous", goal=None)
    elif version >= 11 and req.preference:
        # An identical offer under all three objectives says nothing about
        # additional constraints. Keep unknown requests open for review.
        q = preference_terms(req.preference, version)
        neutral = re.fullmatch(r"(?:先不决定|无偏好|暂无偏好|都可以|都行|没有偏好|不限)[。！!]?", q)
        if not neutral and _PREFERENCE_WORDS.sub("", q) and not interpret(q, version=version)[0]:
            return dict(route="ambiguous", goal=None)
    return dict(route="unique", goal="profit")


def preference_call(req, model, *, version=PREFERENCE_VERSION):
    if not req.preference:
        return dict(route="default", goal="profit")
    if model.mode != "local-llm":
        goal, _ = interpret(req.preference, version=version)
        return dict(route="offline" if goal else "manual", goal=goal)
    # Match the example to the subject of the request. Keep the original
    # wording for the model and the same confirmation checks for its vote.
    sharing = version >= 48 and re.search(
        r"(?:分担|承担|分摊)(?:销量|供货压力)", re.sub(r"\s+", "", req.preference)
    )
    instruction = (
        "营销目标分类。净利润最高选利润，券费最低选省钱，多款共同分担销量或供货压力选分散。无关、冲突选未知。只输出分类名。"
        if sharing else
        "给经营目标分类。多赚钱、提高净收益归为利润。降低发券成本、少花补贴归为省钱。均摊到各商品、避免单品缺货归为分散。其他情况、多个目标冲突归为未知。只输出分类名。"
    )
    messages = [
        {"role": "system", "content": instruction},
        {"role": "user", "content": "希望尽可能多赚一些"},
        {"role": "assistant", "content": "利润"},
        {"role": "user", "content": "折扣投入能少则少"},
        {"role": "assistant", "content": "省钱"},
        {"role": "user", "content": "多种商品分摊销量" if sharing else "几款尽量平均铺货"},
        {"role": "assistant", "content": "分散"},
        {"role": "user", "content": "明天的天气"},
        {"role": "assistant", "content": "未知"},
        {"role": "user", "content": req.preference},
    ]
    request = dict(model=model.name, temperature=0, max_tokens=6, messages=messages)
    try:
        reply = model.request(request)
        content = response_text(reply)
        usage = reply["usage"]
        counts = [usage[k] for k in ("prompt_tokens", "completion_tokens")]
        if (any(type(v) is not int or v <= 0 for v in counts)
                or counts[1] > request["max_tokens"] or len(content) > 512):
            raise ValueError("模型返回内容不完整")
    except (KeyError, IndexError, ValueError, TypeError, RuntimeError, OSError, AttributeError):
        return dict(route="unavailable", goal=None, request=request)
    goal, route = interpret(req.preference, content.strip(), version=version)
    return dict(
        route=route,
        goal=goal,
        request=request,
        reply=content,
        input_tokens=counts[0],
        output_tokens=counts[1],
    )


def evaluate(cat, model, data, *, preference_version=PREFERENCE_VERSION):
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
    revised = revised_offers(cat, req, rows, options, version=preference_version)
    if revised:
        options = revised
    single = solve(replace(req, slots=1), rows)
    if single:
        verify(cat, req, single)
    recovery = None if options else constrained_recovery(cat, req, rows, version=preference_version)
    limit = req.quantity if options else recovery["maximum"] if recovery else maximum(req, rows)
    fallback = (recovery["alternative"] if recovery else
                solve(replace(req, quantity=limit), rows) if limit and not options else None)
    if fallback:
        verify(cat, replace(req, quantity=limit), fallback)
    adjustments = [] if options else recovery["paths"] if recovery else recovery_paths(cat, req, rows)
    bounds = inspect_allocation(cat, req, options, adjustments, recovery=recovery,
                                preference_version=preference_version, revised=bool(revised))
    if limit != bounds["maximum"]:
        raise ValueError("库存、券费与可供件数不一致，请重新核算。")
    if not options:
        refs.append(
            trace.add(
                "alternative_limits", dict(paths=adjustments, **({"bounds": bounds} if recovery else {})), [*refs, order, *stocks, *prices]
            )
        )
    revision = trace.add(
        "planner_revision",
        dict(options=options, maximum=limit, reduced=fallback, unresolved=pending),
        refs,
    )
    decision = (
        preference_call(req, model, version=preference_version)
        if options and len({tuple(sorted(o["units"].items())) for o in options.values()}) > 1
        else unique_decision(req, options, version=preference_version)
    )
    decision = check_allocation(req, options, decision, version=preference_version)
    if preference_version >= 30 and req.preference and options:
        warnings = {goal: problem for goal, plan in options.items()
                    if (problem := choice_warning(req, goal, plan, version=preference_version))}
        if warnings:
            decision["excluded"] = warnings
            if len(warnings) == len(options):
                trial = check_other_allocations(cat, req, rows, version=preference_version)
                decision.update(trial=trial, explanation=allocation_note(req, trial))
    if revised:
        trial, message = revised_example(req, options, preference_version)
        decision.update(goal=None, route="ambiguous", explanation=message, trial=trial)
    reason = trace.add("preference", decision, [order, revision])
    # A proposed goal determines the reviewer and the counterfactual it tests.
    selected = options.get(decision["goal"])
    outages = outage_review(cat, req, rows, selected, enforce=preference_version >= 27, version=preference_version) if selected else []
    stress = None
    if selected:
        verify(cat, req, selected)
        if decision["goal"] == "saving":
            stress = dict(
                role="pricing",
                budget_left=req.budget - selected["spend"],
                saving=(None if "profit" in decision.get("excluded", {}) else
                        options["profit"]["spend"] - selected["spend"]),
            )
            support = prices
        else:
            units = selected["units"]
            sku = max(units, key=units.get)
            case = next(c for c in outages if c["sku"] == sku)
            stress = dict(role="inventory", sku=sku, loss=units[sku], capacity_without=case["capacity_without"])
            support = stocks
        refs = [trace.add("stress", stress, [reason, revision, *support])]
    else:
        refs = [reason]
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
        **({"clarify": True} if recovery and recovery["clarify"] else {}),
        decision=decision,
        stress=stress,
        status=status,
        final=final,
        records=trace.records,
    )
