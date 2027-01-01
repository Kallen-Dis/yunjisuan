"""Stateful campaign negotiation linked to the exact single-item chat snapshot."""

from dataclasses import asdict, replace
from pathlib import Path
import json, re, os
from . import capacity, comparison, coordination
from .agents import Agents, ROLES
from .allocation_check import inspect_allocation
from .data import Constraints, same_value, read_json, staging_directory
from .claims import CLAIM_POLICY, parse_message
from .trace import Trace
from .model import response_text
from .portfolio import (
    GOALS,
    PREFERENCE_VERSION,
    choice_warning,
    check_allocation,
    Request,
    solve,
    maximum,
    verify,
    stock_review,
    price_review,
    recovery_paths,
    constrained_recovery,
    outage_review,
    backup_limits,
    check_other_allocations,
    revised_offers,
    revised_example,
    allocation_note,
    preference_call,
    merchant_suggestion,
    average_supply,
    compatible_vote,
    direction_conflict,
    pending_choice,
    unranked_request,
    unsupported_direction,
    assortment_constraint,
    requires_coverage,
    unique_decision,
    unconfirmed_goal,
    preference_guard,
    preference_hint,
    outside_objectives,
    preference_terms,
    undecided_preference,
)
from .speech import cn, warehouse, warehouse_match


def money(n):
    return f"{n/100:.2f}元"


def amounts(plan):
    return "、".join(f"{k} {v}件" for k, v in sorted(plan["units"].items()))


def permitted_choices(options, warnings, *, explain):
    labels = {"profit": "利润最高", "saving": "券费最低", "balance": "分散供货"}
    available = [labels[key] for key, reason in zip(options, warnings) if not reason]
    if len(available) == 1:
        text = f"三个候选方案中，只有“{available[0]}”符合附加要求。请核对分配件数后选择。"
    else:
        text = "符合附加要求的候选方案有“" + "”和“".join(available) + "”。请从中选择。"
    if not explain:
        return text
    reasons = [reason.split("。")[0] for reason in warnings if reason]
    if len(reasons) == 1:
        return f"有一个方案未通过核对。{reasons[0]}。" + text
    if len(set(reasons)) == 1:
        return f"有两个方案未通过核对。{reasons[0]}。" + text
    return text


def require(ok, why):
    if not ok:
        raise ValueError(why)


def unclear_stock_goal(text):
    return re.search(r"少压货|压货.{0,3}少|货别压太多", text)


class ReplyTape:
    """Permit a replay only for the same model input. Never infer on read."""

    def __init__(self, model, saved=None, *, stock_control=2):
        self.stock_control = stock_control
        self.model = model
        self.saved = saved
        self.log = []
        self.mode = saved["mode"] if saved is not None else model.mode
        self.name = saved["name"] if saved is not None else getattr(model, "name", "offline")
        self.prior = ()
        self.reused = 0
        if saved is not None:
            require(isinstance(saved["calls"], list), "模型调用记录格式无效")
            for call in saved["calls"]:
                self.check_call(call)

    @staticmethod
    def check_call(call):
        """Check the accounting independently of the business decision."""
        require(isinstance(call, dict) and isinstance(call.get("request"), dict), "模型请求记录无效")
        limit = call["request"].get("max_tokens")
        a, b = call.get("inputs"), call.get("outputs")
        require(all(type(n) is int for n in (limit, a, b)) and limit > 0, "模型用量格式无效")
        fields = {"request", "inputs", "outputs"}
        if call.get("failed") is True:
            fields.add("failed")
            if call.get("truncated") is True:
                fields.add("truncated")
                require(a > 0 and b == limit, "截断记录无效")
            elif call.get("discarded") is True:
                fields.add("discarded")
                require(a > 0 and 0 <= b <= limit, "未采纳的模型回复用量无效")
            else:
                require(a == b == 0, "失败请求的用量状态无效")
        else:
            fields.add("reply")
            text = call.get("reply")
            require(a > 0 and 0 < b <= limit and isinstance(text, str) and text.strip()
                    and len(text) <= 512, "模型原答或用量无效")
        require(set(call) == fields, "模型记录字段不符")

    def request(self, payload, *, record_limit=False):
        # Only the previous preference classification in this meeting is eligible.
        # Compare the entire request, including model, examples and output limit.
        if self.reused < len(self.prior) and same_value(self.prior[self.reused]["request"], payload):
            rec = self.prior[self.reused]
            self.reused += 1
            return self.response(rec)
        self.prior = ()
        if self.saved is None:
            metered = False
            try:
                reply = self.model.request(payload)
                usage = reply["usage"]
                a, b = usage["prompt_tokens"], usage["completion_tokens"]
                metered = (type(a) is int and a > 0 and type(b) is int and 0 <= b <= payload["max_tokens"])
                choices = reply.get("choices")
                if (isinstance(choices, list) and len(choices) == 1
                        and isinstance(choices[0], dict) and choices[0].get("finish_reason") == "length"
                        and all(type(i) is int and i > 0 for i in (a, b)) and b == payload.get("max_tokens")):
                    # The incomplete text is never used as a vote, even if it starts with a valid role.
                    rec = dict(request=payload, failed=True, truncated=True, inputs=a, outputs=b)
                else:
                    text = response_text(reply)
                    require(
                        len(text) <= 512 and metered and b > 0,
                        "模型返回无效",
                    )
                    rec = dict(request=payload, reply=text, inputs=a, outputs=b)
            except (
                KeyError,
                IndexError,
                RuntimeError,
                ValueError,
                TypeError,
                OSError,
                AttributeError,
            ):
                rec = (dict(request=payload, failed=True, discarded=True, inputs=a, outputs=b)
                       if metered else dict(request=payload, failed=True, inputs=0, outputs=0))
        else:
            rec = self.saved["calls"][len(self.log)]
            require(same_value(rec["request"], payload), "模型请求与原输入不符")
        self.log.append(rec)
        return self.response(rec)

    @staticmethod
    def response(rec):
        if rec.get("failed"):
            raise RuntimeError("模型不可用")
        return dict(
            choices=[dict(message=dict(content=rec["reply"]))],
            usage=dict(prompt_tokens=rec["inputs"], completion_tokens=rec["outputs"]),
        )

    def label(self, system, text, examples, *, record_limit=False):
        if self.mode != "local-llm":
            return None
        messages = [dict(role="system", content=system)]
        for q, a in examples:
            messages.extend([dict(role="user", content=q), dict(role="assistant", content=a)])
        messages.append(dict(role="user", content=text))
        try:
            return self.request(
                dict(model=self.name, temperature=0, max_tokens=10, messages=messages), record_limit=record_limit
            )["choices"][0]["message"]["content"].strip()
        except RuntimeError:
            return None


from . import stock_bridge


class Meeting:
    def __init__(self, cat, parent):
        self.cat = cat
        self.trace = Trace()
        self.parent = parent
        self.turns = 0
        self.active = {}
        self.history = []
        self.preference_source = None
        self.strict_review = True
        self.review_version = PREFERENCE_VERSION
        self.revised = False
        self.req = None
        self.last = None
        self.selected = None
        self.recheck_unique = True
        self.reported_maximum = None
        self.closed = False
        self.cursor = 0
        self.stock = self.prices = None
        self.explicit = None
        self.origin = self.trace.add("origin", parent)
        self.scope = self.origin
        self.observations = list(parent.get("stock_sources", []))
        self.caps = {}
        self.capacity_ref = self.origin
        self.pending_sources = []
        self.open_cases = {}
        self.linked_review = parent.get("dispute_version") == 3
        if self.linked_review and self.observations:
            rows, self.observations = self.observations, []
            refs, note = stock_bridge.receive(self,rows,[self.origin])
            self.last = self.capacity_ref = self.trace.add(
                "stock_import",dict(text=note, source=parent["session"]),refs)

    def unresolved(self):
        if not self.req:
            return {}
        return {sku:item for (area,sku),item in sorted(self.open_cases.items()) if area==self.req.region}

    def excluded(self):
        # Earlier archives retained disputed items as unconfirmable previews.
        return set(self.unresolved()) if self.parent.get("confirmed_only") else set()

    def describe_limits(self, caps):
        excluded = self.excluded()
        text = capacity.describe({k: c for k, c in caps.items() if k not in excluded})
        if excluded:
            text += "商品 " + "、".join(sorted(excluded)) + " 的库存待核实，暂不参与分配。"
        return text

    def confirmed_rows(self, rows):
        excluded = self.excluded()
        return {k: dict(row, free=0) if k in excluded else row for k, row in rows.items()}

    def question_stock_ready(self, policy):
        pending = set(self.unresolved())
        if not pending:
            return True
        # Older messages rejected every question during a dispute. New comparisons
        # may use confirmed stock only, including in the outage solver's input.
        if policy < 59 or not pending <= self.excluded():
            return False
        if any(self.rows.get(k, {}).get("free") != 0 for k in pending):
            return False
        return all(pending.isdisjoint(plan["units"])
                   for plan in (self.selected, *self.options.values()))

    def dispatch(self, role, why, refs):
        # The baseline visits the same three roles, including idle visits.
        while True:
            actual = ROLES[self.cursor % 3] if self.parent["strategy"] == "round-robin" else role
            self.turns += 1
            require(
                self.turns <= self.parent["budget"],
                "剩余回合不足，本次操作未保存。请核对当前状态，必要时新建会话。",
            )
            self.cursor += 1
            active = actual == role
            key = self.trace.add(
                "dispatch",
                dict(
                    role=actual,
                    turn=self.turns,
                    action=why if active else "等待",
                    requested=role,
                    active=active,
                ),
                [self.event, *refs],
            )
            if active:
                return key

    @property
    def plain(self):
        return self.parent.get("review_policy", 0) >= 17

    def say(self, role, words, value, refs):
        if self.plain:
            words = re.sub(r"(?<=[0-9])(?=[件元款])", " ", words)
        return self.trace.add("message", dict(role=role, text=words, value=value), refs)

    def resources(self, tape, delta):
        q = self.req
        agents = Agents(self.cat, self.trace, tape)
        if self.stock is None or delta & {"region", "hold", "held_sku"}:
            d = self.dispatch("inventory", "复核仓库与预留", [self.scope])
            self.stock = {}
            for k in self.cat.priority:
                s = agents.inventory_row(k, q.region, self.event)
                keep = q.hold if q.held_sku == k else 0
                n = s["available"]
                self.stock[k] = dict(
                    available=n,
                    free=None if n is None else max(0, n - keep),
                    stock_ref=s["fact_id"],
                )
            values = "、".join(
                k + ("待核实" if r["free"] is None else str(r["free"]) + "件")
                for k, r in self.stock.items()
            )
            if self.plain:
                values = "、".join(f"{k} {r['free']} 件" for k,r in self.stock.items() if r["free"] is not None)
                missing = "、".join(k for k,r in self.stock.items() if r["free"] is None)
                summary = f"{q.region}仓扣除预留后，各款可用数量为 {values}。" if values else f"{q.region}仓暂无可核实的库存。"
                if missing:
                    summary += f"商品 {missing} 的库存待核实。"
            self.active["inventory"] = self.say(
                "inventory",
                (summary if self.plain
                 else q.region + "扣除预留后，" + values + "。"),
                self.stock,
                [d, *[r["stock_ref"] for r in self.stock.values()]],
            )
        if self.prices is None or delta & {"coupon", "floor", "extra"}:
            d = self.dispatch("pricing", "核算每件利润", [self.scope])
            self.prices = {}
            for k in self.cat.priority:
                coupon = q.discount(k)
                field = self.trace.add("voucher", dict(sku=k, coupon=coupon), [self.event])
                row = agents.pricing_row(
                    k,
                    Constraints(q.region, q.quantity, coupon, q.floor),
                    dict(coupon=field, min_margin=self.event),
                )
                self.prices[k] = dict(
                    margin=row["margin"],
                    coupon=coupon,
                    eligible=row["eligible"],
                    price_ref=row["fact_id"],
                )
            values = "、".join(
                k + money(r["margin"]) + ("" if r["eligible"] else "未达标")
                for k, r in self.prices.items()
            )
            if self.plain:
                values = "、".join(f"{k} {r['margin']/100:.2f} 元" + ("" if r["eligible"] else "（未达标）")
                                  for k,r in self.prices.items())
            self.active["pricing"] = self.say(
                "pricing",
                (f"扣除优惠券、成本和费用后，各款单件利润为 {values}。" if self.plain
                 else "扣除券额、成本与费用后，" + values + "。"),
                self.prices,
                [d, *[r["price_ref"] for r in self.prices.values()]],
            )
        self.rows = {k: dict(**self.stock[k], **self.prices[k]) for k in self.cat.priority}

        self.caps = capacity.apply_limits(q, self.stock, self.observations)
        if self.caps:
            self.rows = capacity.limited_rows(self.rows, self.caps)
            self.capacity_ref = self.say("inventory", self.describe_limits(self.caps), self.caps,
                                         [self.active["inventory"], self.capacity_ref, self.scope])

    def negotiate(self, tape, delta, extra_refs, *, version=PREFERENCE_VERSION):
        q = self.req
        prev = self.selected
        self.resources(tape, delta)
        self.rows = self.confirmed_rows(self.rows)
        support = [*self.active.values(), *extra_refs]
        if self.excluded():
            support.extend(r["ref"] for r in self.unresolved().values())
        if self.parent.get("trace_version"):
            support.append("rules")
        if self.caps:
            support.append(self.capacity_ref)
        # Reconsider a previous offer first. A new quantity requires a fresh draft.
        d = self.dispatch("planner", "检查上一提案或起草组合", support)
        # Do not reintroduce a quantity already rejected by a warehouse count.
        counted = self.caps and self.parent.get("allocation_check")
        draft = (
            prev
            if prev and prev["quantity"] == q.quantity
            else solve(
                replace(q, budget=10**11),
                self.rows if counted else
                {k: dict(r, free=0 if k in self.excluded() else r["available"]) for k, r in self.rows.items()},
            )
        )
        text = (
            ("复查上次分配" if prev is draft and draft else "按快照拟分配") + amounts(draft) + "。"
            if draft
            else "按当前库存和利润条件无法凑足目标。"
        )
        if self.plain:
            if draft:
                if counted and prev is not draft:
                    text = "按盘点结果和预留量拟定分配方案，" + amounts(draft) + "。请核对券费。"
                else:
                    text = ("按新条件复查上次分配" if prev is draft else "先按账面库存拟定分配方案") + "，" + amounts(draft) + "。请核对预留量和券费。"
            else:
                text = "按当前库存、上架款数和利润底线，无法达到活动目标。"
        if self.excluded():
            text = "商品 " + "、".join(sorted(self.excluded())) + " 的库存待核实，本轮不参与分配。" + text
        review = [
            self.say("planner", text, draft, [d, *([self.last] if draft and prev is draft else [])])
        ]
        stock = stock_review(self.cat, q, draft["units"]) if draft else []
        price = price_review(self.cat, q, draft["units"])[0] if draft else []
        # A failed review really triggers a different role and a counteroffer.
        if draft:
            for k, c in self.caps.items():
                if draft["units"].get(k, 0) > c["free"]:
                    stock.append(f"商品 {k} 按盘点结果最多可分配 {c['free']} 件")
        opts = {}
        for role, issues, goal in [("inventory", stock, "balance"), ("pricing", price, "saving")]:
            if not issues:
                continue
            d = self.dispatch(role, "反对超限方案并提出替代", review)
            other = solve(q, self.rows, goal)
            if other:
                verify(self.cat, q, other)
                opts[goal] = other
            msg = (
                "，".join(issues)
                + "。"
                + (
                    "改为" + amounts(other) + "，券费" + money(other["spend"]) + "。"
                    if other
                    else "原目标下没有合规替代。"
                )
            )
            if self.plain:
                msg = "。".join(issues) + "。"
                msg += ("建议分配 " + amounts(other) + "，券费为 " + money(other["spend"]) + "。"
                        if other else "在当前条件下，没有能达到目标件数的替代方案。")
            peer = opts.get("balance") if role == "pricing" else None
            if peer and other:
                verify(self.cat, q, peer)
                savings = peer["spend"] - other["spend"]
                msg += "库存建议的分配也满足预算。" + (
                    "两案券费相同。"
                    if not savings
                    else "与库存建议相比可再节约" + money(savings) + "。"
                )
            review.append(
                self.say(role, msg, dict(issues=issues, alternative=other, peer=peer), [d])
            )
        for goal in GOALS:
            if goal not in opts:
                candidate = solve(q, self.rows, goal)
                if candidate:
                    verify(self.cat, q, candidate)
                    opts[goal] = candidate
        require(len(opts) in (0, 3), "三种目标的可行性不一致")
        revised = revised_offers(self.cat, q, self.confirmed_rows(self.rows), opts, version=version)
        self.revised = bool(revised)
        if revised:
            opts = revised
            self.explicit = None
        source = self.preference_source
        if "preference" in delta or not opts or self.explicit:
            source = self.preference_source = None
        if source and (tape.saved is None or "preference_source" in tape.saved):
            prior = self.history[source["turn"] - 1]
            if (tape.mode == prior["mode"] == "local-llm" and tape.name == prior["name"]
                    and prior.get("preference_control") == version):
                tape.prior = prior["calls"]
        decision = dict(route="blocked", goal=None)
        if opts and self.explicit:
            decision = dict(goal=self.explicit, route="manual")
        elif opts:
            decision = (
                preference_call(q, tape, version=version)
                if capacity.distinct_offers(opts)
                else unique_decision(q, opts, version=version)
            )
        # For an implicit business objective the model chooses the next reviewer.
        # No free-form generated plan may become an approved allocation.
        if (
            opts
            and decision["route"] in ("unclear", "suggestion")
            and re.fullmatch(
                r"[我想让尽量希望这次回批活动货商品几种的各个把给在到都能要太多些再点更一点了，。、]*"
                r"(?:挣头|赚头|进账|净剩|摊开|匀着|压货|铺开|少掏|开支|花销|掏腰包|留钱|垫钱)"
                r"[要大更多少高低点些一点好尽量越能就让钱着卖来出去，。、]*",
                q.preference,
            )
        ):
            if version >= 23:
                examples = [("收益再高些", "利润"), ("少用补贴", "省钱"), ("各款均摊", "分散")]
                if version >= 24 and re.search("铺开|摊开|匀着", q.preference):
                    examples.append(("让货量在几款之间铺开", "分散"))
                # The reviewer computes the amounts after routing. Offer totals
                # in the routing prompt distracted the model from the request.
                vote = tape.label(
                    "根据商家意图选复核项。多挣钱选利润，少花钱选省钱，分摊供货压力选分散。只回答利润、省钱、分散或未知。",
                    q.preference.replace("净剩", "净收益") if version >= 24 else q.preference,
                    examples,
                )
            else:
                summary = "；".join(
                    f"{GOALS[g]}：利润{money(o['profit'])}，用券{money(o['spend'])}，最多一款{o['peak']}件"
                    for g, o in opts.items()
                )
                vote = tape.label(
                    "依据商家的原话，决定再找谁复核。追求进账找定价核利润，想少掏钱找定价核券费，希望匀着卖找库存核断供风险。仅返回利润、省钱、分散或未知。",
                    summary + "。商家要求：" + q.preference,
                    [("想有更多收益", "利润"), ("控制开销", "省钱"), ("让各款平均承担", "分散")],
                )
            synonyms = {
                "均摊": "分散",
                "均衡": "分散",
                "匀着卖": "分散",
                "平均分配": "分散",
                "降低成本": "省钱",
                "收益": "利润",
            }
            if version >= 24:
                # Use a complete, unambiguous first answer if the second abstains.
                # Never extract a single keyword from an explanation or a mixed vote.
                synonyms.update({"赚钱": "利润", "多赚钱": "利润", "均摊到各商品": "分散"})
                if vote == "未知":
                    vote = decision.get("reply", "").strip()
            vote = synonyms.get(vote, vote)
            proposed = {"利润": "profit", "省钱": "saving", "分散": "balance"}.get(vote)
            if proposed and (version < 2 or compatible_vote(q.preference, proposed)):
                decision = dict(
                    goal=proposed,
                    route="suggestion",
                    label=vote,
                )
        # A declarative request to spread goods over several products differs
        # from a question asking how many products would be used.
        if (version >= 24 and decision["route"] in ("ambiguous", "unclear")
                and re.fullmatch(r"(?:希望|想让|请让|请把|希望把|希望让)(?:这|那)?几(?:种|款)(?:货|商品)"
                                 r"(?:都|尽量)?(?:摊开|匀着|铺开)卖[。！!]?", q.preference)
                and decision.get("reply", "").strip() in ("均摊到各商品", "均摊", "分散", "均衡", "平均分配")):
            decision = dict(goal="balance", route="suggestion", label="分散")
        if (version >= 24 and decision["route"] == "unclear"
                and decision.get("reply", "").strip() in ("利润", "提高净收益", "多赚钱", "赚钱")
                and re.fullmatch(r"(?:我|希望|想|让|这次|这批|本次|活动|的|商品|货)*"
                                 r"(?:净剩|赚头|挣头|进账)(?:再|能|要|更|尽量|多|高|大|一|点|些)+[。！!]?", q.preference)
                and compatible_vote(q.preference, "profit")):
            decision = dict(goal="profit", route="suggestion", label="利润")
        if version >= 45 and decision["route"] in ("ambiguous", "unclear"):
            # Use the existing vote, without another model request. Suggestions
            # have the same review budget and confirmation gate as above.
            suggestion = merchant_suggestion(q.preference, decision.get("reply", ""))
            if suggestion:
                decision.update(goal=suggestion, route="suggestion", label=decision["reply"].strip())
        if version >= 24 and decision["route"] == "suggestion":
            reviewer = "inventory" if decision["goal"] == "balance" else "pricing"
            # Leave enough turns for a deliberate selection after the suggestion.
            needed = self.review_cost([reviewer, "planner", reviewer, "planner"])
            if needed > self.parent["budget"] - self.turns or unclear_stock_goal(q.preference):
                decision = dict(route="unclear", goal=None)
        decision = check_allocation(q, opts, decision, version=version)
        if revised:
            decision.update(goal=None, route="ambiguous")
        if decision.get("constraint"):
            self.explicit = None
        if tape.reused:
            # This decision still runs against the freshly solved offers.
            # Keep the original usage on the source turn, never charge it twice.
            decision.pop("input_tokens", None)
            decision.pop("output_tokens", None)
            decision["source"] = source["objective"]
            review.append(source["objective"])
        proof = self.trace.add(
            "objective", dict(decision=decision, offers=opts), [self.event, *review]
        )
        if tape.log:
            self.preference_source = None
            if (not tape.reused and decision["route"] in ("agreement", "suggestion")
                    and all(not c.get("failed") for c in tape.log)):
                self.preference_source = dict(turn=len(self.history) + 1, objective=proof)
        self.goal = decision["goal"]
        self.options = opts
        self.issue = decision["route"]
        self.select([proof], bool(stock or price), tape, version=version)

    def excluded_goal(self, goals):
        if self.strict_review and self.req.preference:
            for goal in goals:
                warning = choice_warning(self.req, goal, self.options[goal], version=self.review_version)
                if warning:
                    return f"“{GOALS[goal]}”候选不满足活动要求。{warning}"
        return None

    def supply_summary(self, trials):
        # Rank shortages after replacement, never the size of the original lot.
        minimum = min(c["capacity_without"] for c in trials)
        if minimum == self.req.quantity:
            return f"逐款模拟断供，重新分配后均可完成 {minimum} 件，供货缺口均为 0 件。"
        names = "、".join(sorted(c["sku"] for c in trials if c["capacity_without"] == minimum))
        return (f"逐款模拟断供，商品 {names} 单独断供时供货缺口最大，"
                f"可供 {minimum} 件，距目标还差 {self.req.quantity - minimum} 件。")

    def select(self, refs, disputed, tape, *, version=PREFERENCE_VERSION):
        q = self.req
        choice = self.options.get(self.goal)
        trial = None
        self.selected = choice
        self.paths = []
        self.probe = None
        if choice:
            verify(self.cat, q, choice)
            if self.goal == "balance":
                d = self.dispatch("inventory", "逐款撤掉库存，检查替代分配", refs)
                simulations = outage_review(self.cat, q, self.rows, choice, enforce=self.strict_review,
                                             version=self.review_version)
                weak = simulations[0]
                self.probe = simulations
                msg = f"逐款断供时，最少仍可供应{weak['capacity_without']}件。对应停供商品为{weak['sku']}。"
                if self.parent.get("review_policy", 0) >= 57:
                    msg = self.supply_summary(simulations)
                elif self.plain:
                    msg = (f"逐一模拟单款商品断供，商品 {weak['sku']} 断供时影响最大。"
                           f"此时最多可供 {weak['capacity_without']} 件，活动目标为 {q.quantity} 件。")
                refs = [self.say("inventory", msg, simulations, [d])]
            elif warning := self.excluded_goal(("profit", "saving")):
                d = self.dispatch("pricing", "核对比较方案的适用条件", refs)
                refs = [self.say("pricing", warning, dict(excluded=warning), [d])]
            elif self.goal == "saving":
                d = self.dispatch("pricing", "与利润方案比较支出", refs)
                best = self.options["profit"]
                self.probe = dict(
                    saved=best["spend"] - choice["spend"], lost=best["profit"] - choice["profit"]
                )
                msg = f"与利润优先相比，节省券费{money(self.probe['saved'])}，预计利润减少{money(self.probe['lost'])}。"
                if self.plain:
                    saved, lost = self.probe["saved"], self.probe["lost"]
                    msg = ("两种方案的券费和预计利润均相同。" if not saved and not lost else
                           f"与利润最高的方案相比，券费减少 {money(saved)}，预计利润减少 {money(lost)}。")
                refs = [self.say("pricing", msg, self.probe, [d])]
            else:
                d = self.dispatch("pricing", "核算利润方案的机会成本", refs)
                cheap = self.options["saving"]
                self.probe = dict(
                    income=choice["profit"] - cheap["profit"], cost=choice["spend"] - cheap["spend"]
                )
                msg = f"相比最低券费组合，多用{money(self.probe['cost'])}券费，预计多获{money(self.probe['income'])}利润。"
                if self.plain:
                    cost, income = self.probe["cost"], self.probe["income"]
                    msg = ("两种方案的券费和预计利润均相同。" if not cost and not income else
                       f"与券费最低的方案相比，利润优先方案券费多支出 {money(cost)}，预计利润增加 {money(income)}。")
                refs = [self.say("pricing", msg, self.probe, [d])]
            text = (
                ("复核后改为" if disputed else "建议")
                + amounts(choice)
                + "，券费"
                + money(choice["spend"])
                + "，预计总利润"
                + money(choice["profit"])
                + "。"
            )
            if self.plain:
                prefix = "复核后的建议分配为 " if disputed else "建议分配 "
                text = (prefix + amounts(choice) + "，券费为 " + money(choice["spend"])
                        + "，预计总利润为 " + money(choice["profit"]) + "。")
            if (version >= 7 and "主力" in q.preference and self.goal == "balance"
                    and self.issue in ("offline", "agreement", "explicit")):
                text = "当前未指定主力商品，按各款分散供货评估断货影响。" + text
            if self.issue == "suggestion":
                text = "模型建议，需明确选择目标。" + text
        elif self.options:
            guard = preference_guard(q.preference, version=version) if version >= 11 else None
            warnings = [choice_warning(q, goal, plan, version=version)
                        for goal, plan in self.options.items()] if version >= 26 else []
            if self.revised:
                trial, text = revised_example(q, self.options, version)
            elif warnings and all(warnings):
                if version >= 30:
                    trial = check_other_allocations(self.cat, q, self.confirmed_rows(self.rows), version=version)
                    if trial:
                        capacity.verify_limits(trial, self.caps)
                    text = allocation_note(q, trial)
                elif assortment_constraint(q.preference):
                    text = "没有符合全部要求的方案。请核对最多上架款数和各款可售量。"
                    if "单品" in q.preference or "单款" in q.preference:
                        text += "只选一款时，请把最多上架款数设为 1。"
                else:
                    text = "现有方案都不满足要求，暂不能确认。请查看各方案的具体原因，调整组合条件。"
            elif guard:
                text = preference_hint(guard, version=version)
            elif version >= 52 and any(warnings):
                text = permitted_choices(self.options, warnings, explain=True)
            elif version >= 52 and backup_limits(q, version=version) is not None:
                text = "三种候选方案均符合已核对的分配限制。请比较件数、券费和预计利润后选择。"
            elif version >= 24 and unclear_stock_goal(q.preference):
                peak = self.options["balance"]["peak"]
                text = (f"若要少备货，请在“调整组合条件”中调低目标件数。若要维持 {q.quantity} 件，"
                        f"选择“分散供货”后，单款最多分配 {peak} 件。")
            elif (version >= 24 and self.issue == "unclear"
                  and compatible_vote(q.preference, "profit") and not direction_conflict(q.preference)):
                text = ("未能确定经营目标。如果想让扣除成本和券费后的预计总利润更高，"
                        "请选“利润最高”。")
            elif version >= 6 and pending_choice(q.preference):
                text = "下面列出三种目标对应的分配。确认分配前，请先选定经营目标。"
            elif version >= 10 and requires_coverage(q.preference):
                text = ("分散供货会尽量降低单款的最大供货量，不能保证每款都参加，也不能指定某款的最低件数。"
                        "请核对下方各款的件数，再选择方案。")
            elif version >= 30 and q.slots == 1 and assortment_constraint(q.preference):
                text = "最多上架款数已设为 1。请核对商品和件数，再选择方案。"
            elif version >= 9 and assortment_constraint(q.preference):
                text = "上架款数以活动条件为准。请核对最多上架款数，如需单品请设为 1。直接选择下方方案将按列出的商品和件数分配。"
            elif version >= 52 and unsupported_direction(preference_terms(q.preference, version)) and "券" in q.preference:
                text = ("系统按券费总额比较方案，无法按优惠券张数排序。请先选定经营目标。"
                        if re.search(r"张数|几张|多少张|少发.{0,3}张|券的?数量", q.preference)
                        else "请核对各方案的分配和券费，再选择经营目标。")
            elif version >= 8 and unsupported_direction(preference_terms(q.preference, version)):
                text = ("系统按券费总额比较方案，无法按优惠券张数排序。" if "券" in q.preference
                        else "分散供货会尽量降低单款供货量的峰值，不能按集中供货排序。")
                text += "请先选定经营目标。"
            elif ((version >= 7 and unranked_request(preference_terms(q.preference, version)))
                  or (version >= 5 and outside_objectives(preference_terms(q.preference, version)))):
                text = "可比较的目标为总利润最高、券费最低和分散供货。当前偏好无法直接对应，请先选定经营目标。"
            elif version >= 51 and any(warnings):
                text = permitted_choices(self.options, warnings, explain=False)
            else:
                text = "目标不明确或冲突，保留三个方案，请先选定经营目标。"
        else:
            d = self.dispatch("inventory", "核算能承诺的件数", refs)
            recovery = constrained_recovery(self.cat, q, self.rows, version=version)
            clarify = recovery and recovery["clarify"]
            n = recovery["maximum"] if recovery else maximum(q, self.rows)
            self.reported_maximum = n
            fallback = recovery["alternative"] if recovery else solve(replace(q, quantity=n), self.rows) if n else None
            if fallback:
                verify(self.cat, replace(q, quantity=n), fallback)
            i = self.say(
                "inventory",
                f"仅按表单条件估算，上限为 {n} 件。附加要求尚待核实。" if clarify else f"维持原条件最多可供{n}件。",
                dict(maximum=n, alternative=fallback),
                [d],
            )
            d = self.dispatch("pricing", "核算保留件数所需的最低券费", [i])
            self.paths = recovery["paths"] if recovery else recovery_paths(self.cat, q, self.rows)
            msg = "；".join(
                f"限{a['slots']}款，最低券费{money(a['plan']['spend'])}，需追加{money(a['increase'])}"
                for a in self.paths
            )
            refs = [
                self.say(
                    "pricing",
                    "请先明确附加要求，再核算调整方案。" if clarify else
                    msg + "。" if msg else "仅放宽预算和款数也无法达到目标。",
                    self.paths,
                    [d],
                )
            ]
            text = (f"活动需要 {q.quantity} 件，目前最多可供 {n} 件，还差 {q.quantity-n} 件。请调整活动条件后重新核算。"
                    if self.plain else f"暂停，缺{q.quantity-n}件。调整条件需用户确认。")
            if clarify:
                text = "表单条件已不足以完成目标。请先核实附加要求，再调整活动条件。"
        d = self.dispatch("planner", "汇总双方复核意见", refs)
        pending = [k for k, r in self.rows.items() if r["free"] is None]
        if pending:
            if self.plain:
                text += "商品 " + "、".join(pending) + " 的库存尚未核实，本次不参与分配。"
            else:
                text += "、".join(pending) + "库存待核实，未计入。"
        self.last = self.say(
            "planner",
            text,
            dict(choice=choice, pending=pending, goal=self.goal, **({"trial": trial} if trial else {})),
            [d, *self.active.values()],
        )
        self.pending = pending

    def reassess(self):
        """Keep a feasible choice, but never retain a stale opportunity cost."""
        text = capacity.reconsider(self, self.selected)
        if not self.parent.get("comparison_version"):
            return text
        if not self.selected:
            self.probe = None
            return text
        if self.goal == "balance":
            new = self.outage_cases(None)
            if self.probe != new:
                self.probe = new
                if self.parent.get("review_policy", 0) >= 57:
                    return text + self.supply_summary(new)
                text += (f"按新库存逐款模拟断供，商品 {new[0]['sku']} 停供时可供应的数量最少，"
                         f"为 {new[0]['capacity_without']} 件。")
            return text
        warning = self.excluded_goal(("profit", "saving"))
        if warning:
            self.probe = None
            return text + warning
        profit, saving = self.options["profit"], self.options["saving"]
        cost = profit["spend"] - saving["spend"]
        income = profit["profit"] - saving["profit"]
        new = dict(saved=cost, lost=income) if self.goal == "saving" else dict(cost=cost, income=income)
        if new != self.probe:
            self.probe = new
            text += (f"按新库存比较，利润最高的方案比券费最低的方案多用 {money(cost)}券费，"
                     f"预计多获 {money(income)}利润。")
        return text

    def review_cost(self, roles):
        # Count real visits, including idle turns in the baseline, without
        # dispatching anyone or consuming a model call.
        cursor = self.cursor
        for role in roles:
            if self.parent["strategy"] == "round-robin":
                cursor += (ROLES.index(role) - cursor) % len(ROLES)
            cursor += 1
        return cursor - self.cursor

    def hold_if_short(self, claims, reports, unclear, order):
        if not reports:
            return False
        caps = capacity.apply_limits(self.req, self.stock, self.observations)
        units = (self.selected or {}).get("units", {})
        excess = {k: units[k] - row["free"] for k, row in caps.items()
                  if units.get(k, 0) > row["free"]}
        # Even a non-binding decrease changes the available quantities and
        # outage estimates. Preserve it if a full review cannot be scheduled.
        tighter = any(row["free"] < self.caps.get(k, self.stock[k])["free"]
                      for k, row in caps.items())
        if not excess and not tighter and not any(
                o["units"].get(k, 0) > row["free"]
                for o in self.options.values() for k, row in caps.items()):
            return False
        roles = ["inventory"]
        if any(c["metric"] == "margin" for c in claims):
            roles.append("pricing")
            if order and order["first"] == "pricing":
                roles.reverse()
        need = self.review_cost(roles + ["planner"])
        left = self.parent["budget"] - self.turns
        full = len(self.history) >= 63
        if left >= need and not full:
            return False
        why = ("本次讨论已达到记录上限。" if full else
               f"完整核查需要 {need} 个回合，当前只剩 {left} 个。")
        if not excess and not full:
            # No active allocation is invalid, but stale alternatives must not
            # remain selectable. Apply the cap without inventing agent turns.
            self.caps = caps
            note = self.describe_limits(caps) + why + "本轮未完成角色复核。"
            note += self.reassess()
            self.last = self.capacity_ref = self.trace.add(
                "review_deferred", dict(text=note, claims=claims, reports=reports,
                                        unclear=unclear, limits=caps, offers=self.options,
                                        needed=need, remaining=left),
                [self.event, self.last, self.capacity_ref, *self.active.values()])
            return True
        if not excess:
            raise ValueError("记录已满，无法继续核查，请结束讨论后新建会话。")
        details = "".join(
            f"商品 {k} 原分配 {self.selected['units'][k]} 件，超出 {gap} 件。"
            for k, gap in excess.items())
        note = (self.describe_limits(caps) + details + why +
                "本次盘点尚未完成角色复核，原方案未获确认。请新建会话并重新核查库存。")
        self.caps = caps
        check = self.trace.add("review_limit", dict(
            text=note, claims=claims, reports=reports, unclear=unclear, limits=caps,
            previous=self.selected, excess=excess, needed=need, remaining=left,
            reason="history" if full else "turns", required_roles=roles + ["planner"]),
            [self.event, self.last, self.capacity_ref, *self.active.values()])
        self.options, self.paths, self.goal, self.selected = {}, [], None, None
        self.issue, self.closed = "review_limit", True
        self.last = self.trace.add("final", dict(
            approved=False, plan=None, pending=sorted(set(self.pending) | set(excess) | set(self.unresolved())),
            **({"stock_disputes":self.unresolved()} if self.unresolved() else {}),
            terms=asdict(self.req), unresolved=check),
            [check, self.event, *self.active.values(), *[r["ref"] for r in self.unresolved().values()]])
        return True

    def review_question(self, text, tape, policy):
        """A model may request a comparison. It cannot change terms or approve a plan."""
        target = None
        current_cost = False
        current_profit = False
        named_goal = None
        loss_limit = None
        compare_supply = False
        outage_goal = "profit"
        spoken = None
        previous = None
        if policy >= 42 and len(text) <= 100:
            # A named simulation is conditional and concerns a single SKU.
            # A loss threshold may be checked, never used as an input price.
            compact = re.sub(r"\s+", "", text)
            if policy >= 72:
                compact = re.sub(r"^(?:那(?:么)?[,，]?|我现在问)(?:现在|目前|当前)(?:选的|的)?方案的?"
                                 r"(?=(?:预计)?(?:总?利润|券费|能赚|赚))", "当前方案", compact)
            if policy >= 69:
                # Resolve an explicit return to the active plan before using any
                # previous trial. The input record still contains the user's text.
                compact = re.sub(
                    r"^那(?:么)?[,，]?按?(?:目前真实情况|实际情况|当前方案|已选方案|现在的方案)"
                    r"(?=的?(?:预计|总?利润|券费|能赚|赚))", "当前方案", compact)
            if policy >= 67:
                from .count_language import spoken_outage_question
                spoken = spoken_outage_question(compact)
                if policy >= 68 and not spoken and tape.mode == "local-llm":
                    previous = comparison.last_outage(self, compact, conversational=policy >= 72)
                    if previous:
                        spoken = (previous[0], compact)
                if spoken:
                    # "其余几款" refers to possible replacements, not more outages.
                    tail = re.sub(r"(?:其余|其他|剩下的?)几款", "余下商品", spoken[1])
                    if previous:
                        tail = re.sub(r"^按刚才(?:的|那种)(?:分配|情况|方案|结果)[,，]?", "", tail)
                    compact = f"如果{spoken[0]}断供，{tail}"
            query = comparison.QUESTION_CUE if policy >= 62 else r"[?？]|多少|能否|吗$"
            if policy >= 57 and self.selected and re.search(query, compact):
                # The three offers have identical terms. They cannot price a
                # different activity, even if the classifier votes for finance.
                if policy >= 65 and comparison.multiple_outages(compact):
                    self.last = self.say("planner", "当前只试算单款断供，无法据此推算多款同时断供的结果。"
                                         "请指定一款商品，或分别询问各款断供的影响。当前方案未变。",
                                         dict(reviewer=None), [self.event, self.last, self.scope])
                    return True
                if policy >= 67 and re.search(r"包邮|邮费|配送成本|快递成本|免邮|寄送费用", compact):
                    self.last = self.say("planner", "当前利润核算未单列运费，无法估算配送条件变化后的利润。"
                                         "当前方案未变。", dict(reviewer=None), [self.event, self.last, self.scope])
                    return True
                if ((policy >= 67 and comparison.revised_terms(compact)) or
                        (policy >= 65 and comparison.changes_scope(compact)) or
                        comparison.needs_new_terms(compact) or
                        (policy >= 64 and comparison.adds_constraint(compact, self.req, self.review_version))):
                    self.last = self.say("planner", "这需要按新条件重新计算。请在“调整组合条件”中修改相应数值，"
                                         "现有方案的差额不适用于这次假设。当前方案未变。",
                                         dict(reviewer=None), [self.event, self.last, self.scope])
                    return True
                if policy >= 62 and re.search(r"断供|停供|断货|缺货|没货|供不上", compact):
                    # Policies 62–63 used rule 42 for the question itself, even
                    # when an empty preference left no rule number in the log.
                    rule = 42 if policy in (62, 63) and not self.strict_review else self.review_version
                    outage_goal, reason = comparison.outage_ranking(compact, self.goal, self.req, rule)
                    if previous:
                        outage_goal = previous[1]
                    if reason:
                        self.last = self.say("planner", reason + "当前方案未变。",
                                             dict(reviewer=None), [self.event, self.last, self.scope])
                        return True
                if (re.search(r"如果|假如|假设|万一|若|要是", compact)
                        and re.search(r"断供|停供|断货|缺货|没货|供不上", compact)
                        and (len(set(re.findall("[A-Z]", compact.upper()))) > 1
                             or re.search(r"(?:[两二三四五2-5]|多|几)款|同时断|全部断", compact))):
                    self.last = self.say("planner", "当前只试算单款断供。请指定一款商品，或分别询问各款断供的影响。"
                                         "当前方案未变。", dict(reviewer=None), [self.event, self.last, self.scope])
                    return True
            if policy >= 57 and (self.selected or policy >= 60):
                scope = (r"(?:请问[,，]?)?按?(?:当前|这个|这次|本次|现在|已选)?(?:选的|的)?"
                         r"(?:方案|活动|分配)?[,，]?的?(?:预计|一共|总共)?")
                current_profit = bool(re.fullmatch(
                    scope + r"(?:总?利润(?:合计)?(?:为|是|有)?|(?:能|可以)?赚(?:到)?)多少(?:元|钱)?[？?]?", compact))
                current_cost = bool(re.fullmatch(
                    scope + r"(?:发券|发放?优惠券|总?券费)(?:一共|总共|合计)?(?:要|需要|得)?"
                    r"(?:花费|花|付|支出|用|为|是)?(?:了)?多少(?:元|钱)?[？?]?", compact))
                if policy >= 64 and not (current_profit or current_cost):
                    if re.fullmatch(r"(?:请问[,，]?)?按?(?:原来?|之前|这?两套|这?两种)的?方案的?(?:预计)?"
                                    r"(?:总?利润|券费|能赚)(?:能有|有|是|为|相差|差)?多少(?:元|钱)?[？?]?", compact):
                        self.last = self.say("planner", "请指明要核对的方案，可选利润优先、券费最低或分散供货。"
                                             "当前方案未变。", dict(reviewer=None), [self.event, self.last, self.scope])
                        return True
                    total = comparison.plan_total(compact, conversational=policy >= 71)
                    if policy >= 72 and not previous and re.fullmatch(
                            r"(?:当前|已选|现在的)方案的?(?:预计)?(?:总?利润|券费)呢[?？]?", compact):
                        total = ("current", "profit" if "利润" in compact else "spend")
                    if policy >= 68 and not previous and re.fullmatch(
                            r"(?:那(?:么)?|现在|当前|实际|目前)(?:呢|的)?(?:预计)?(?:总?利润|券费)"
                            r"(?:呢|有多少|是多少|多少)(?:钱|元)?[?？]?", compact):
                        total = ("current", "profit" if "利润" in compact else "spend")
                    if total:
                        subject, field = total
                        if subject != "current":
                            named_goal = subject
                        current_cost, current_profit = field in ("spend", "both"), field in ("profit", "both")
                if not self.selected and (current_profit or current_cost):
                    metric = "总利润和券费" if current_profit and current_cost else "总利润" if current_profit else "券费"
                    action = ("请先选择符合活动条件的方案。" if self.options
                              else "请先核对库存和活动条件。")
                    self.last = self.say("planner", f"尚未选定组合，暂时无法核算本次活动的{metric}。" + action,
                                         dict(reviewer=None), [self.event, self.last, self.scope])
                    return True
            if policy >= 56:
                # Match either order of the subject and condition. Never rewrite the logged input.
                if policy >= 64:
                    # The ranking has already been checked on the original text.
                    compact = re.sub(
                        r"^(请问[,，]?)?(?:还是|仍然?)?按(?:原来的)?(?:利润优先|利润最高|券费最低|分散供货)"
                        r"(?:的方式|方案|分配)?[,，](?=如果|假如|假设|万一|要是|若|倘若)", r"\1", compact)
                compact = re.sub(
                    r"^(请问[,，]?)?(商品)?([a-zA-Z])[,，]?(如果|假如|假设|万一|要是|若|倘若)",
                    r"\1\4\2\3", compact)
                if policy == 56:
                    current_cost = bool(re.fullmatch(
                        r"(?:请问[,，]?)?(?:当前|这个|这次|本次|现在|已选)?(?:方案|活动)?"
                        r"(?:发券|发优惠券|发放优惠券|券费)(?:一共|总共|合计)?"
                        r"(?:要|需要|得)?(?:花费|花|付|支出|用|是)?多少(?:元|钱)?[？?]?", compact))
                compare_supply = bool(re.fullmatch(
                    r"(?:请问[,，]?)?哪(?:个|种|款)(?:商品|产品)?(?:临时|突然)?"
                    r"(?:断供|停供|断货|缺货)(?:时|后)?(?:对供货|对销量|对件数)?的?影响最大[？?]?", compact))
            if policy >= 57:
                # A stated threshold is a question, not an alternative input
                # price. Retain the original question for the evidence trail.
                limit = re.fullmatch(
                    r"(.{1,23}(?:断供|断货|停供|缺货|没货|供不上)(?:了)?[,，]?)"
                    r"(?:预计)?(?:总)?利润(?:减少|损失|下降|降幅)(?:会|会不会|是否)?超过"
                    r"([0-9]{1,10}(?:\.[0-9]{1,2})?|[零一二三四五六七八九十百千两]+)元(?:吗|么)?[？?]?", compact)
                if limit:
                    major, _, fraction = limit[2].partition(".")
                    amount = cn(major)
                    if amount is not None:
                        loss_limit = amount * 100 + int(fraction.ljust(2, "0"))
                        compact = limit[1] + "利润会减少多少？"
            hypo = re.fullmatch(
                r"(?:请问[,，]?)?(?:如果|假如|假设|万一|要是|若|倘若)(?:商品)?([a-zA-Z])"
                r"(?:临时|突然|暂时|现在|意外)?(?:断供|断货|停供|缺货|没货|供不上)(?:了)?[,，]?"
                r"[^a-zA-Z0-9０-９。；;！!？?]+[？?]?", compact)
            # “能不能补齐” is a question, not an instruction forbidding a change.
            guarded = compact.replace("能不能", "能否") if policy >= 44 else compact
            if hypo and not re.search(r"备用金|反悔|撤回|不要|不能|改成|换成|调整到|假设.*假设|[零一二三四五六七八九十百千万]+[件元]", guarded):
                target = hypo[1].upper()
                if target not in self.cat.priority:
                    return False
            if loss_limit is not None and not target:
                return False
        if (len(self.history) >= 62 or not self.selected
                or not {"profit", "saving", "balance"} <= self.options.keys()
                or not self.question_stock_ready(policy)
                or len(text) > 100 or (not target and re.search(r"[A-Za-z0-9０-９]", text))
                or re.search(r"华东|华南|利润率|单价|单件|每件|毛利率|[二两三四五六七八九十百千]款|上限|修改|确认|提交|发布", text)
                or re.search(r"销售额|毛利率|利润率|总营收|返现|折扣率|税率|成本价|物流费|运费|利率|销量预测", text)
                or (loss_limit is None and not (policy >= 72 and (previous or current_cost or current_profit)
                                                and re.search(r"呢$|几件|几块", compact))
                    and not re.search(r"[？?]|多少|哪款|怎么办|够不够|能否|哪种|吗", text))):
            return False
        if policy >= 44 and re.search(r"运费|配送费|手续费|利息|税费|广告费|快递费|营业收入|毛利率|收益率|回报率|赔偿", text):
            return False
        if policy >= 69 and (policy >= 70 or target or re.match(r"那|这样|这么算|这种情况下|按刚才", compact)):
            warning = comparison.trial_boundary(
                spoken[1] if spoken else compact, continuing=bool(previous), shared=policy >= 70,
                conversational=policy >= 72)
            if warning:
                self.last = self.say("planner", warning + "当前方案未变。",
                                     dict(reviewer=None), [self.event, self.last, self.scope])
                return True
        if policy >= 43 and not target:
            operands = comparison.pair(text, self.goal, quantity_query=policy >= 57)
            if policy >= 71 and not operands:
                operands = comparison.choice_difference(compact, self.goal)
            if operands:
                warning = self.excluded_goal(operands[0])
                if warning:
                    self.last = self.say("planner", warning, dict(excluded=warning), [self.event, self.last, self.scope])
                    return True
                return comparison.compare(self, tape, operands, direct_totals=policy >= 64,
                                          include_amounts=policy >= 71)
        if tape.mode != "local-llm":
            return False
        finance = current_cost or current_profit or re.search(r"利润|券费|补贴|省钱|多赚|少赚|多花|少花|省下|少挣|多挣", text)
        supply = spoken or re.search(r"断供|断货|缺货|停供|没货|供不上", text)
        if (policy >= 71 and finance and not (supply or current_cost or current_profit)
                and not comparison.general_comparison(compact)):
            self.last = self.say("planner", "这句话不足以确定比较依据。请单独询问某个方案的总利润或券费，"
                                 "或写明要比较的两个方案。当前方案未变。",
                                 dict(reviewer=None), [self.event, self.last, self.scope])
            return True
        # Classify the actual follow-up separately: a supply shock can have
        # a financial question. Both roles must then use the same backup.
        follow_up = None
        # “交付多少件” asks about delivery, not payment. Preserve the original
        # message in the model request and in the trace.
        expense = r"赚|挣|到手的钱|落袋|掏|贴钱|再贴|多贴|垫|花销|开支|支出|收益|发券|多少钱|费用"
        expense += r"|(?<!交)付多少" if policy >= 72 else r"|付多少"
        if policy >= 44 and supply and not finance and re.search(expense, text):
            follow_up = re.split(r"(?:断供|断货|缺货|停供|没货|供不上)(?:了)?[，,]?", text, maxsplit=1)[-1] or text
            finance = True
        individual = policy >= 65 and re.search(r"(?:每款|各款|逐款)(?:商品)?(?:分别|单独)?(?:断供|停供|断货|缺货|没货|供不上)", text)
        if not (finance or supply) or (supply and not target and not compare_supply and not individual and not re.search(r"如果|假如|假设|万一|哪款|一旦|一款|某款|一种", text)):
            return False
        if target and target not in self.selected["units"]:
            note = f"当前方案没有分配商品 {target}，该商品单独断供不影响已选分配。"
            if policy >= 62 and outage_goal != self.goal:
                note += "如需按其他目标试算，请先选择对应方案。"
            self.last = self.say("planner", note,
                                 dict(unassigned=target), [self.event, self.last, self.scope])
            return True
        # Reserve enough turns for either explicit choice, also in round robin.
        roles = ("inventory", "pricing")
        mixed = bool(spoken or finance and supply)
        orders = (roles, roles[::-1]) if mixed else [(r,) for r in roles]
        needed = max(self.review_cost([*order, "planner", nxt, "planner"]) for order in orders for nxt in roles)
        if self.parent["budget"] - self.turns < needed:
            return False
        considered = (named_goal or self.goal,) if current_cost or current_profit else self.options
        if not supply and (warning := self.excluded_goal(considered)):
            self.last = self.say("planner", warning, dict(excluded=warning), [self.event, self.last, self.scope])
            return True
        both_totals = (previous and re.search("利润", text) and re.search("券费", text))
        if both_totals:
            # Both figures are explicit, so there is no unit to infer.
            vote = None
        elif spoken:
            follow_up = spoken[1]
            if previous:
                vote = tape.label(
                    ("按问题选择回答单位。货量选件，利润、费用、落袋选元。只输出件或元。"
                     if policy >= 72 and re.search(r"落袋|到手|赚头|净赚|挣", follow_up)
                     else "按问题选择回答单位。货量、能否供应选件，利润、费用选元。只输出件或元。"),
                    follow_up, [("多少收益？", "元"), ("货还够用吗？", "件")], record_limit=True)
            else:
                vote = tape.label(
                    "按问题需要的答案单位分类。如果问钱、利润或花销，只输出元；如果问货够不够、能否完成，只输出件。",
                    follow_up, [("这笔开销要多少？", "元"), ("还能卖够吗？", "件"),
                                ("咱们能剩几个钱？", "元"), ("别的货能补上吗？", "件")], record_limit=True)
            # A quantity vote cannot drop an explicit request for financial figures.
            finance = bool(finance or re.search(r"钱|到手|倒贴|多搭|开销|花费", follow_up))
            if previous and re.search(r"利润|券费|赚|挣|落袋|掏|花|贴|支出", follow_up):
                finance = True
            if policy >= 72 and previous and re.search(r"省多少|省下|开销", follow_up):
                finance = True
            mixed = finance or (vote or "").strip(" 。！!，,\n") == "元"
            quantity = r"缺口|多少件|几件|够卖|货够|补齐|交付"
            if policy >= 72:
                quantity += r"|够|凑|能完成|补上|供货|顶得住|能卖"
            if previous and not finance and re.search(quantity, follow_up):
                mixed = False
        elif follow_up:
            vote = tape.label(
                "判断商家问的是钱还是件数。费用、支出、收入、收益都属于财务，备货数量和能否供货属于库存。只回复财务或库存。",
                follow_up, [("能卖够吗？", "库存"), ("还能挣多少钱？", "财务"),
                            ("要多贴多少？", "财务"), ("其余商品够卖吗？", "库存")], record_limit=True)
        elif supply:
            vote = tape.label("把商家问题交给对应部门。券费、利润、补贴交给财务。断供、缺货、断货交给仓库。只回答财务或仓库。", text,
                              [("少花一点要少赚多少？", "财务"), ("如果有一款没货了怎么办？", "仓库")], record_limit=policy >= 42)
        else:
            vote = tape.label("你是分类员，请按问题选部门。利润、费用、省钱、补贴选财务。没货、停供、缺货选仓库。只能回复财务或仓库，不能解释。", text,
                              [("哪种方案开销最小？", "财务"), ("停供了怎么办？", "仓库"), ("节省开支影响利润吗？", "财务")], record_limit=policy >= 42)

        def reviewer(reply):
            label = (reply or "").strip(" 。！!，,\n")
            if spoken:
                if previous and label == "元" and not mixed:
                    return "inventory"
                return {"元": "pricing", "件": "inventory"}.get(label)
            if label in ("财务", "券费", "补贴") and finance:
                return "pricing"
            if label in ("仓库", "库存", "库管员") and supply:
                return "inventory"
            return None

        role = "pricing" if both_totals else reviewer(vote)
        check = None
        if not spoken and not role and (vote or (policy >= 42 and tape.log and tape.log[-1].get("truncated"))):
            # Retry only conflicting votes or a known length cutoff, never a service failure.
            check = tape.label("你负责问题分类。库存供应、断货、补货用「库存」。利润、支出、补贴用「财务」。只输出分类。", text,
                               [("少花补贴会少赚多少？", "财务"), ("一款缺货还能完成吗？", "库存"),
                                ("利润降多少？", "财务"), ("停供影响几件？", "库存")], record_limit=policy >= 42)
            role = reviewer(check)
        ref = self.trace.add("question_route", dict(reply=vote, second=check, reviewer=role,
                             **({"continued_from": previous[2]} if previous else {}),
                             **({"plans": [named_goal]} if named_goal else {}),
                             **({"outage_goal": outage_goal} if supply and policy >= 62 else {}),
                             **({"follow_up": follow_up} if follow_up else {}), **({"sku": target} if target else {})),
                             [self.event, self.last, self.scope, self.capacity_ref, *self.active.values(),
                              *([previous[2]] if previous else [])])
        if not role:
            self.last = self.say("planner", "未能确定要核对的内容。请分别询问方案费用或单款断供的影响。当前方案未变。",
                                 dict(reviewer=None), [ref])
            return True
        plan = self.options[named_goal] if named_goal else self.selected
        title = comparison.NAMES[named_goal] + "方案" if named_goal else "当前方案"
        allocation = title if named_goal else "当前分配"
        if mixed:
            msg, conclusion = self.review_outage_cost(role, ref, target, text if policy >= 42 else "",
                                                      follow_up=bool(follow_up), loss_limit=loss_limit,
                                                      goal=outage_goal, show_goal=policy >= 62)
            if policy >= 59:
                conclusion = conclusion.replace("比当前方案不变", "与当前方案相同")
            if previous:
                conclusion += comparison.explain_outage(self, target, outage_goal, text)
        elif role == "pricing" and current_profit and current_cost:
            d = self.dispatch(role, f"核对{allocation}的券费和预计总利润", [ref])
            profit = sum(n * self.rows[k]["margin"] for k, n in plan["units"].items())
            spend = plan["spend"]
            msg = self.say(role, f"{title}的券费为 {money(spend)}，预计总利润为 {money(profit)}。",
                           dict(profit=profit, spend=spend), [d])
            conclusion = (f"按{title}售出 {self.req.quantity} 件，券费为 {money(spend)}，"
                          f"预计总利润为 {money(profit)}。")
        elif role == "pricing" and current_profit:
            d = self.dispatch(role, f"按{allocation}核算预计总利润", [ref])
            parts = {k: n * self.rows[k]["margin"] for k, n in plan["units"].items()}
            msg = self.say(role, "；".join(f"商品 {k} 预计利润 {money(v)}" for k, v in parts.items()) + "。",
                           dict(parts=parts, profit=sum(parts.values())), [d])
            conclusion = f"按{title}售出 {self.req.quantity} 件，预计总利润为 {money(sum(parts.values()))}。"
        elif role == "pricing" and current_cost:
            d = self.dispatch(role, f"核对{allocation}的发券费用", [ref])
            base = self.req.quantity * self.req.coupon
            extra = plan["spend"] - base
            msg = self.say(role, f"通用券共 {money(base)}，商品 B 追加券共 {money(extra)}。",
                           dict(base=base, extra=extra, spend=plan["spend"]), [d])
            conclusion = f"按{title}售出 {self.req.quantity} 件，预计券费合计 {money(plan['spend'])}。"
        elif role == "pricing":
            d = self.dispatch(role, "比较三种分配的券费和预计利润", [ref])
            values = {k: dict(spend=p["spend"], profit=p["profit"]) for k, p in self.options.items()}
            lines = [f"{name}方案的券费为 {money(values[k]['spend'])}，预计利润 {money(values[k]['profit'])}"
                     for k, name in (("profit","利润优先"), ("saving","券费最低"), ("balance","分散供货"))]
            msg = self.say(role, "；".join(lines) + "。", values, [d])
            best, cheap = values["profit"], values["saving"]
            saved, lost = best["spend"] - cheap["spend"], best["profit"] - cheap["profit"]
            conclusion = ("利润优先和券费最低两种方案的券费与预计利润相同。" if not saved and not lost else
                          f"从利润优先改为券费最低，券费可省 {money(saved)}，预计利润减少 {money(lost)}。")
            if saved and lost and re.search("为什么|为何|原因", text):
                n = self.options["profit"]["units"].get("B", 0) - self.options["saving"]["units"].get("B", 0)
                conclusion += (f"两种方案都完成 {self.req.quantity} 件。券费最低的方案少分给商品 B {n} 件，"
                               f"每件少付追加券 {money(self.req.extra)}，但替代商品的合计利润更低。")
            if re.search("分散|均衡|平摊", text):
                balanced = values["balance"]
                conclusion = (f"分散供货比利润优先少赚 {money(best['profit']-balanced['profit'])}，"
                              f"比券费最低多花 {money(balanced['spend']-cheap['spend'])} 券费。")
        else:
            d = self.dispatch(role, f"模拟商品 {target} 断供" if target else "模拟当前分配中的单款断供", [ref])
            trials = self.outage_cases(target, goal=outage_goal)
            detail = "；".join(f"商品 {c['sku']} 断供时可完成 {c['capacity_without']} 件" for c in trials)
            msg = self.say(role, ("按当前条件试算，" if target else "逐款试算，") + detail + "。", trials, [d])
            worst = trials[0]
            gap = self.req.quantity - worst["capacity_without"]
            conclusion = (f"若商品 {worst['sku']} 断供，距离目标还差 {gap} 件。" if gap else
                          "任意一款断供后，重新分配仍可完成目标。")
            if compare_supply:
                tied = "、".join(c["sku"] for c in trials if c["capacity_without"] == worst["capacity_without"])
                conclusion = (f"按供货缺口比较，商品 {tied} 单独断供时缺口最大，缺 {gap} 件。"
                              if gap else "按可供件数比较，任一款单独断供后都能补齐，供货缺口均为 0 件。")
            if self.strict_review and not worst["backup"] and backup_limits(self.req, version=self.review_version) is not None:
                conclusion = f"商品 {worst['sku']} 断供后，没有同时满足上架款数、利润和券费要求的替代分配。"
            if target and not gap:
                conclusion = f"商品 {target} 断供后仍可完成 {self.req.quantity} 件。"
            if target and worst["backup"]:
                conclusion += "可改配为 " + amounts(worst["backup"]) + "。"
            elif worst["backup"]:
                conclusion += f"以商品 {worst['sku']} 断供为例，可改配为 " + amounts(worst["backup"]) + "。"
        if supply and policy >= 62 and outage_goal != "profit":
            criterion = "降低单款供货峰值" if outage_goal == "balance" else "降低券费"
            conclusion = f"先尽量补足件数，再{criterion}。" + conclusion
        d = self.dispatch("planner", "汇总试算结果", [msg])
        self.last = self.say("planner", conclusion + "本次只做比较，当前方案未变。", dict(reviewer=role), [d, msg])
        return True

    def outage_cases(self, target, *, goal="profit"):
        trials = outage_review(self.cat, self.req, self.rows, self.selected, enforce=self.strict_review,
                               version=self.review_version, goal=goal)
        return [case for case in trials if not target or case["sku"] == target]

    def review_outage_cost(self, first, ref, target=None, question="", *, follow_up=False, loss_limit=None,
                           goal="profit", show_goal=False):
        # Both roles cite the same substitutions, regardless of the proposed order.
        trials = self.outage_cases(target, goal=goal)
        cases = []
        for c in trials:
            backup = c["backup"] or dict(profit=0, spend=0)
            cases.append(dict(sku=c["sku"], quantity=c["capacity_without"],
                              profit=backup["profit"], spend=backup["spend"],
                              loss=self.selected["profit"] - backup["profit"]))
        basis = self.trace.add("outage_trials", dict(original=self.selected, trials=trials,
                               **({"goal": goal} if show_goal else {})), [ref])
        refs = [basis]
        for role in (first, "inventory" if first == "pricing" else "pricing"):
            if role == "inventory":
                d = self.dispatch(role, "复核替代分配和缺口", refs)
                rows = [f"{c['sku']} 断供时可完成 {c['capacity_without']} 件" for c in trials]
                msg = self.say(role, ("按当前条件试算，" if target else "逐款试算，") + "；".join(rows) + "。", trials, [d])
            else:
                d = self.dispatch(role, "按替代分配核算券费和利润", refs)
                rows = []
                for c in cases:
                    diff = c["spend"] - self.selected["spend"]
                    delta = ("增加 " + money(diff) if diff > 0 else
                             "减少 " + money(-diff) if diff < 0 else "与当前相同")
                    if c["quantity"] < self.req.quantity:
                        delta += f"，只能完成 {c['quantity']} 件"
                    rows.append(f"{c['sku']} 断供时券费 {money(c['spend'])}（{delta}），预计利润 {money(c['profit'])}")
                msg = self.say(role, "；".join(rows) + "。", cases, [d])
            refs.append(msg)
        worst = max(cases, key=lambda c: c["loss"])
        change = ("减少 " + money(worst["loss"]) if worst["loss"] > 0 else
                  "增加 " + money(-worst["loss"]) if worst["loss"] < 0 else "不变")
        method = "逐款模拟断供。" if goal != "profit" else "逐款模拟断供，优先补足件数，再选利润最高的分配。"
        note = (f"当前方案预计利润 {money(self.selected['profit'])}。{method}"
                f"其中商品 {worst['sku']} 断供时预计利润最低，可完成 {worst['quantity']} 件，"
                f"预计利润比当前方案{change}。")
        if target:
            backup = trials[0]["backup"]
            plan = ("可改配为 " + amounts(backup)) if backup else "其他商品无法补足任何件数"
            if not backup and self.strict_review and backup_limits(self.req, version=self.review_version) is not None:
                plan = "没有满足上架款数、利润和券费要求的替代分配"
            diff = worst["spend"] - self.selected["spend"]
            delta = ("增加 " + money(diff) if diff > 0 else "减少 " + money(-diff) if diff else "不变")
            note = (f"若商品 {target} 断供，{plan}。可完成 {worst['quantity']} 件。"
                    f"券费 {money(worst['spend'])}，比当前方案{delta}。"
                    f"预计利润 {money(worst['profit'])}，比当前方案{change}。")
            if loss_limit is not None:
                verdict = "超过" if worst["loss"] > loss_limit else "未超过"
                note += f"预计利润降幅{verdict} {money(loss_limit)}。"
        elif (re.search(r"券费|补贴|多花|省下|少花|省钱", question)
              or (follow_up and re.search(r"掏|贴钱|再贴|多贴|垫|花销|开支|支出|发券|付多少|费用", question))):
            lo = min(cases, key=lambda c: c["spend"])
            hi = max(cases, key=lambda c: c["spend"])
            if lo["spend"] == hi["spend"]:
                costs = f"逐款试算后的券费均为 {money(lo['spend'])}。"
            else:
                costs = (f"商品 {hi['sku']} 断供时券费最高，为 {money(hi['spend'])}；"
                         f"商品 {lo['sku']} 断供时最低，为 {money(lo['spend'])}。")
            if any(c["quantity"] < self.req.quantity for c in cases):
                costs += "部分情形无法补足目标件数，券费按实际可供数量计算。"
            if not re.search(r"利润|多赚|少赚|多挣|少挣", question) and not follow_up:
                note = f"当前方案券费为 {money(self.selected['spend'])}。" + costs
            else:
                note += costs
        return msg, note

    def discuss(self, text, tape, policy):
        q = self.req
        reports = []
        claims, unclear = parse_message(text, self.cat, q.region, policy=policy,
                                        reports=reports if self.guard else None, coupon=q.discount)
        before = self.excluded()
        decisions = []
        if self.parent.get("dispute_version"):
            from .dispute import qualify
            decisions = qualify(text,q.region,claims,reports,unclear,self.open_cases,self.trace,self.event,self.stock,
                                strict=self.parent["dispute_version"] >= 2, bounded=policy >= 25, partial=max(0, policy - 27),
                                scoped=self.parent.get("confirmed_only", 0) if self.parent.get("confirmed_only", 0) >= 2 else False)
        changed = before != self.excluded()
        if reports:
            self.observations.append(dict(event=self.event, reports=reports, claims=claims))
        interpretation = None
        from .spoken import digits
        from .triage import priority
        from .claims import WIDTH
        order = None
        if policy >= 6 and self.parent["strategy"] == "dynamic":
            order = priority(claims, ((self.selected or {}).get("units", {}), self.last))
        gaps = {}
        if (self.parent.get("coordination_version") and reports
                and any(c["metric"] == "margin" for c in claims)):
            gaps = coordination.shortfall(self, reports, order)
        if decisions and self.unresolved():
            queue = [role for role in ("inventory","pricing")
                     if any((c["metric"]=="margin") == (role=="pricing") for c in claims)]
            if order and order["first"]=="pricing":
                queue.reverse()
            needed = self.review_cost(queue+["planner"]) if queue else 0
            left = self.parent["budget"]-self.turns
        if decisions and self.unresolved() and (len(self.history)>=63 or needed>left):
            why = ("已达到讨论记录上限。" if len(self.history)>=63 else
                   f"核对其余消息需要 {needed} 个回合，当前只剩 {left} 个。")
            check = self.trace.add("review_limit",dict(text=why+"库存争议尚未解决，原方案未获确认。",
                                   required_roles=queue+["planner"] if queue else [], remaining=left,needed=needed,
                                   unclear=unclear,reports=reports,claims=claims,previous=self.selected),
                                   [self.last,self.event,*decisions])
            self.options, self.paths, self.selected, self.goal = {}, [], None, None
            self.closed, self.issue = True, "review_limit"
            self.last = self.trace.add("final", dict(approved=False, plan=None,
                    pending=sorted(set(self.pending)|set(self.unresolved())),
                    terms=asdict(q),stock_disputes=self.unresolved(),unresolved=check),
                    [check,self.event,*decisions])
            return
        if self.hold_if_short(claims, reports, unclear, order):
            return
        require(len(self.history) < 63, "请先确认或结束本次讨论。")
        if policy >= 41 and not (claims or reports or decisions) and self.review_question(text, tape, policy):
            return
        quoted = []
        if (policy >= 6 and claims and not unclear and
                [c["metric"] for c in claims] in (["stock"], ["stock", "quantity"]) and
                len({c["sku"] for c in claims}) == 1):
            values = digits(text)
            if [cn(n.translate(WIDTH)) for _, n in values] == [c["claimed"] for c in claims]:
                quoted = values
        if warehouse(text, self.cat, q.region) or quoted:
            # An area prefix can have its own comma. Split only after the stock unit.
            matched = warehouse_match(text)
            if quoted and not matched:
                parts = [part for part, _ in quoted]
                source = [n for _, n in quoted]
            else:
                source = [n for n in matched.groups()[2:] if n is not None]
                parts = re.split(r"(?<=件)[ \t]*[,，;；]", text.strip(), maxsplit=1)
                if len(parts) != len(source):
                    parts = re.split(r"(?<=件)[,;]", matched.string, maxsplit=1)
            raw = [
                tape.label(
                    "逐字摘录原句中表示件数的数字，保留原来的写法。不要转换或计算。只输出数字，不带单位。",
                    part,
                    [("A有三百件", "三百"), ("先卖二百件吧", "二百"), ("仓库报C还有30件", "30")],
                )
                for part in parts
            ]
            agrees = raw == source
            if agrees:
                claims = [dict(c, claimed=cn(n.translate(WIDTH))) for c, n in zip(claims, raw)]
            interpretation = dict(reply=raw, grounded=source, agrees=agrees)
        memo = self.trace.add(
            "extraction", dict(claims=claims, unclear=unclear, model=interpretation,
                               **({"reports": reports} if reports else {}),
                               **({"check_priority": order} if order else {})),
            [self.event, *decisions, *([self.last] if order else [])]
        )
        fixes = []
        if not claims:
            if self.parent.get("trace_version") or (policy >= 41 and changed):
                reasons = list(dict.fromkeys(x["reason"] for x in unclear))
                if decisions:
                    if policy >= 41 and changed and len(reasons) > 1:
                        reasons = [r for r in reasons if r.rstrip("。") != "疑问句未作为事实采纳"]
                    note = "。".join(r.rstrip("。") for r in reasons)+"。"
                elif any("撤回" in reason for reason in reasons):
                    note = "本条消息中的数值已撤回，未用于分配。"
                elif any("地区不一致" in reason for reason in reasons):
                    note = f"消息中的仓库与本次活动地区（{q.region}）不一致，未调整本仓库存。"
                elif reasons:
                    note = "。".join(reason.rstrip("。") for reason in reasons[:3]) + "。"
                else:
                    note = "未识别到可核对的库存、拟售数量或利润信息。"
                if changed:
                    self.caps = capacity.apply_limits(q, self.stock, self.observations)
                    note += self.reassess()
                self.last = self.say(
                    "planner", note + "活动条件保持不变。",
                    dict(status="not_applied", reasons=unclear),
                    [memo, self.last, self.scope, "rules"])
            elif policy >= 15 and any("撤回" in x["reason"] for x in unclear):
                self.last = self.say("planner", "已撤回的数字未参与计算，活动条件保持不变。",
                                     unclear, [memo, self.last])
            else:
                self.say(
                    "planner", "未得到明确且属于当前地区的事实。原文留待澄清，不改条件。", None, [memo]
                )
            return
        limits = None
        if policy >= 15 and reports:
            limits = capacity.apply_limits(q, self.stock, self.observations)
        proposal = reviewed = None
        roles = ["inventory", "pricing"]
        if order and order["first"] == "pricing":
            roles.reverse()
        for role in roles:
            group = [c for c in claims if (c["metric"] == "margin") == (role == "pricing")]
            if not group:
                continue
            refs = [memo, self.active[role]]
            if proposal:
                refs.append(proposal[0])
            if gaps:
                action = ("先核对缺口并提出替代分配" if role == "inventory"
                          else "复核利润消息和库存提出的分配")
            else:
                action = "复核新收到的主张"
            d = self.dispatch(role, action, refs)
            for c in group:
                k = c["sku"]
                row = self.rows[k]
                field = c["metric"]
                value = row["margin"] if field == "margin" else row["free"]
                counted = field == "stock" and any(r["sku"] == k and r["count"] == c["claimed"]
                                                    for r in reports)
                if counted:
                    value = self.stock[k]["available"]
                elif field == "quantity" and limits is not None:
                    value = limits[k]["free"] if k in limits else self.stock[k]["free"]
                if field == "quantity" and k in self.excluded():
                    value = None
                ok = (
                    c["claimed"] <= value
                    if field == "quantity" and value is not None
                    else c["claimed"] == value
                )
                status = "待核实" if value is None else "通过" if ok else "拒绝"
                fmt = money if field == "margin" else lambda x: f"{x}件"
                name = {"stock": "可用库存", "quantity": "拟售数量", "margin": "单件利润"}[field]
                result = (
                    "缺少记录"
                    if value is None
                    else "当前" + ("单件利润" if field == "margin" else "可用") + fmt(value)
                )
                msg = f"{k}的{name}{fmt(c['claimed'])}，{result}，{status}。"
                if self.parent.get("coordination_version") and field == "margin" and value is not None:
                    msg = (f"消息称商品 {k} 的单件利润为 {fmt(c['claimed'])}。"
                           f"按当前券额和成本核算，单件利润为 {fmt(value)}。"
                           + ("两者一致。" if ok else "未采用消息中的金额。"))
                if self.plain and field in ("stock", "quantity") and not counted:
                    if value is None:
                        msg = f"商品 {k} 缺少库存记录，暂时无法核对这条消息。"
                    elif field == "quantity":
                        excess = c["claimed"] - value
                        msg = (f"消息建议销售商品 {k} 共 {c['claimed']} 件，目前可用 {value} 件。"
                               + ("库存充足，活动目标保持不变。" if ok else f"还差 {excess} 件，未采用该建议。"))
                    else:
                        msg = (f"消息称商品 {k} 有 {c['claimed']} 件，当前可用 {value} 件。"
                               + ("数量一致。" if ok else "数量不符，未按这条消息调整分配。"))
                if counted and value is not None:
                    msg = (f"商品 {k} 盘点反馈为 {c['claimed']} 件，账面可售 {value} 件。"
                           + ("数量一致。" if ok else "两者不一致，保留原库存记录。"))
                if self.plain and counted and value is not None:
                    msg = (f"仓库反馈商品 {k} 可售 {c['claimed']} 件，账面可售 {value} 件。"
                           + ("数量一致。" if ok else
                              "两者不一致。先保留账面记录，再核对原分配是否超出可用数量。"
                              if self.parent.get("dispute_version") else
                              "本次分配不超过已核实的库存上限，账面记录保持不变。"))
                if field == "quantity" and ok and not self.plain:
                    msg += "仅表示库存足够，不改活动数量。"
                fixes.append(
                    self.say(
                        role,
                        msg,
                        dict(**c, verified=value, status=status),
                        [d, row["price_ref" if field == "margin" else "stock_ref"]],
                    )
                )
            if gaps and role == "inventory":
                proposal = coordination.propose(self, limits, gaps,
                                                 [d, self.last, self.capacity_ref, *fixes])
                fixes.append(proposal[0])
            elif proposal and role == "pricing":
                ref, reviewed = coordination.evaluate(self, proposal, [d, *fixes])
                fixes.append(ref)
        if unclear:
            note = "部分说法仍待澄清。"
            if self.plain:
                reasons = list(dict.fromkeys(x["reason"].rstrip("。") for x in unclear))
                note = "以下信息未用于计算。" + "。".join(reasons[:3]) + "。"
            fixes.append(self.say("planner", note, unclear, [memo]))
        d = self.dispatch("planner", "核对方案是否受影响", [self.last, *fixes])
        if reports or changed:
            prior = self.caps
            self.caps = capacity.apply_limits(q, self.stock, self.observations)
            if self.caps != prior or changed:
                explanation = self.describe_limits(self.caps)
                if set(prior) - set(self.caps):
                    cleared = "、".join(sorted(set(prior) - set(self.caps)))
                    explanation += f"商品 {cleared} 的复点结果与库存表一致，已解除对应限制。"
                result = self.reassess()
                if reviewed:
                    require(same_value(reviewed["alternative"], self.options.get("profit")),
                            "定价复核与策划重算不一致，未采纳分配。")
                    if reviewed["accepted"]:
                        explanation += "已核对库存提出的分配和定价给出的利润方案。"
                    elif self.options:
                        explanation += "库存提出的分配未通过定价复核，已排除该方案。"
                self.capacity_ref = self.last = self.say(
                    "planner", explanation + result, dict(limits=self.caps, offers=self.options),
                    [d, self.capacity_ref, *self.active.values()])
                return
        if self.selected:
            verify(self.cat, q, self.selected)
            capacity.verify_limits(self.selected, self.caps)
        self.last = self.say(
            "planner",
            (
                ("商品 " + "、".join(sorted(set(self.unresolved()) & set(self.selected["units"]))) +
                 " 的库存仍待核实，原分配暂不能确认。"
                 if set(self.unresolved()) & set(self.selected["units"]) else
                 "核查完成，原分配和活动条件均未改变。" if self.plain else "核查完成，保留已核对的分配和原条件。")
                if self.selected
                else (("活动条件未变，请先选择一种分配方案。" if self.options
                       else "当前条件下没有可行的分配方案，请调整活动条件。") if self.plain
                      else "未改变约束，仍需解决原有分歧。")
            ),
            self.selected,
            [d],
        )

    def refresh(self, rows):
        """Recalculate an open combination from later stock events, without writing on read."""
        if self.closed or not rows:
            return
        require(self.req and not self.pending_sources, "盘点同步顺序不正确")
        self.pending_sources = rows
        refs = [self.capacity_ref, self.last, *self.active.values()]
        before = self.excluded()
        if self.linked_review:
            refs, note = stock_bridge.receive(self,rows,refs)
        else:
            self.observations.extend(rows)
            refs = [self.trace.add("source_stock", dict(session=self.parent["session"], updates=rows), refs)]
            note = ""
        old = self.caps
        self.caps = capacity.apply_limits(self.req, self.stock, self.observations)
        explanation = ("单品会话新增了库存信息。" if self.linked_review else "单品会话新增了盘点记录。") + note
        if old != self.caps or before != self.excluded():
            explanation += self.describe_limits(self.caps)
            cleared = sorted(set(old) - set(self.caps))
            if cleared:
                explanation += "商品 " + "、".join(cleared) + " 的复点结果与库存表一致。"
            explanation += self.reassess()
        else:
            if self.linked_review and self.unresolved():
                explanation += "含待核实商品的方案暂不能确认。"
            elif not note:
                explanation += "本仓可用数量未变，保留原核查结果。"
        self.last = self.capacity_ref = self.say(
            "planner", explanation, dict(limits=self.caps, offers=self.options), refs)

        self.check_allocation()

    def check_allocation(self):
        # Attach the check to the actual decision, without adding an agent turn.
        if not self.parent.get("allocation_check") or self.issue == "review_limit":
            return
        record = self.trace.index[self.last]
        if record["kind"] == "final" and not record["data"]["approved"]:
            return
        counts = capacity.observations(self.observations, self.req.region, self.stock)
        recovery = None if self.options else constrained_recovery(
            self.cat, self.req, self.rows, version=self.review_version)
        if recovery:
            self.paths = recovery["paths"]
        elif not self.options and self.review_version >= 44 and self.req.preference:
            # A resumed discussion may have lifted the last voucher restriction.
            # Rebuild the ordinary alternatives instead of retaining a prior ban.
            self.paths = recovery_paths(self.cat, self.req, self.rows)
        bounds = inspect_allocation(self.cat, self.req, self.options, self.paths,
                                    counts=counts, pending=self.excluded(), recovery=recovery,
                                    preference_version=self.review_version, revised=self.revised)
        if self.reported_maximum is not None:
            require(self.reported_maximum == bounds["maximum"], "可供件数复核不一致，请重新核算。")
            self.reported_maximum = None
        if self.selected:
            require(same_value(self.selected, self.options.get(self.goal)),
                    "所选方案与当前经营目标不一致，请重新核对分配。")
        record["data"]["bounds"] = bounds

    def verify_choice(self, goal, target):
        """Validate a new action against recorded inputs, not a display label."""
        warning = choice_warning(self.req, goal, target)
        if warning:
            raise ValueError(warning)
        # Replay the current stock bounds in order. A resumed older discussion
        # may have omitted a corrected count from its recorded observations.
        # Never rewrite archived decisions or treat a model reply as stock.
        from .receipts import read_receipt
        from .claims import WIDTH
        from .stock_alerts import replaces_prior
        area = self.parent["conditions"]["region"]
        by_event = {obs["event"]: obs for obs in self.observations}
        missing = set()
        for row in self.trace.records:
            obs = by_event.get(row["id"])
            if obs:
                for report in obs["reports"]:
                    sku = report["sku"]
                    if sku in missing and report["region"] == self.req.region:
                        snapshot = self.stock[sku]["available"]
                        if snapshot is not None and replaces_prior(report, obs["claims"], snapshot):
                            missing.discard(sku)
            if row["kind"] != "input":
                continue
            event = row["data"]
            if event["kind"] == "conditions":
                area = event["value"].get("region", area)
            if event["kind"] != "message" or area != self.req.region:
                continue
            text = event["value"]
            if "件" not in text:
                continue
            counts, _, _, _ = read_receipt(text, area, WIDTH)
            for sku, n in counts.items():
                if sku not in target["units"] or n >= target["units"][sku] + (
                        self.req.hold if sku == self.req.held_sku else 0):
                    continue
                if obs and any(r["sku"] == sku and r["region"] == area and r["count"] <= n
                               for r in obs["reports"]):
                    continue
                # Eligibility and scope must still match the stock parser.
                reports = []
                parse_message(text, self.cat, area, reports=reports)
                if any(r["sku"] == sku and r["count"] == n for r in reports):
                    missing.add(sku)
        require(not missing, "商品 " + "、".join(sorted(missing)) + " 的最新可售数未计入原分配，请复点后再确认。")
        capacity.verify_limits(target, capacity.apply_limits(self.req, self.stock, self.observations))
        require(same_value(self.options.get(goal), target),
                "当前分配与所选方案不一致，请重新选择。")

    def step(self, event, tape):
        require(not self.closed and len(self.history) < 64, "当前讨论已结束或达到存档上限")
        require(isinstance(event, dict), "操作格式无效")
        kind = event.get("kind")
        require(kind in ("conditions", "choose", "message", "finish", "stop"), "操作无效")
        require(
            set(event) == ({"kind"} if kind in ("finish", "stop") else {"kind", "value"}),
            "请核对输入字段",
        )
        require(len(self.history) < 63 or kind in ("finish", "stop", "message"), "请先确认或结束本次讨论。")
        # Preserve pre-upgrade turns. Fresh messages in reopened discussions
        # use today's grammar and record it without rewriting the old snapshot.
        version = {}
        # Archived comparisons use the policy that produced them. A new
        # comparison must use the same constraints as selection and approval.
        backup = PREFERENCE_VERSION - 26 if tape.saved is None else tape.saved.get("backup_control", 0)
        require(type(backup) is int and 0 <= backup <= PREFERENCE_VERSION - 26 and backup not in (4, 7), "未知替代方案核验版本")
        self.strict_review = bool(backup)
        self.review_version = 26 + max(1, backup)
        stock_control = tape.stock_control if tape.saved is None else tape.saved.get("stock_control", 0)
        require(type(stock_control) is int and 0 <= stock_control <= 2, "未知库存复核版本")
        self.recheck_unique = stock_control >= 2
        if tape.saved is not None and tape.saved.get("incoming"):
            self.refresh(tape.saved["incoming"])
        if self.pending_sources:
            version["incoming"] = self.pending_sources
        self.guard = stock_control >= 1
        if (self.guard and kind == "message") or (self.recheck_unique and self.pending_sources):
            version["stock_control"] = stock_control
        data = event.get("value")
        require(self.req or kind == "conditions", "请先确认活动条件")
        target = self.selected if kind=="finish" else (
            self.options.get(data) if kind=="choose" and isinstance(data,str) else None)
        if tape.saved is None and self.req and kind in ("finish", "choose"):
            if target:
                self.verify_choice(data if kind == "choose" else self.goal, target)
            elif kind == "finish" and self.options and self.req.preference:
                reasons = [choice_warning(self.req, goal, option) for goal, option in self.options.items()]
                if all(reasons):
                    if len(set(reasons)) == 1:
                        raise ValueError(reasons[0])
                    raise ValueError("各候选方案均有未满足的限制，请查看各方案的原因并调整组合条件。")
            guard = preference_guard(self.req.preference)
            if guard == "terms":
                raise ValueError(preference_hint(guard))
            if guard and kind == "finish" and not self.explicit:
                raise ValueError("经营目标尚未确认，请先明确选择方案。")
        if target:
            blocked = sorted(set(target["units"]) & set(self.unresolved()))
            if blocked:
                raise ValueError("商品 " + "、".join(blocked) + " 的库存仍待核实。请补充盘点结果，或改选不含这些商品的方案。")
        # Validate rejected actions before adding them to the replayable trace.
        if kind == "conditions":
            require(isinstance(data, dict), "活动条件格式无效")
            old = asdict(self.req) if self.req else dict(self.parent["conditions"])
            updated = Request.parse({**old, **data}, self.cat)
            delta = {k for k, v in asdict(updated).items() if old.get(k) != v}
            require(delta or not self.history, "条件没有改变")
        elif kind == "choose":
            require(isinstance(data, str) and data in self.options, "该目标没有可选方案")
            need = self.review_cost(["inventory" if data == "balance" else "pricing", "planner"])
            left = self.parent["budget"] - self.turns
            require(left >= need, f"重新选择需要 {need} 个回合，当前只剩 {left} 个。未更改分配。")
        elif kind == "message":
            require(isinstance(data, str) and 1 <= len(data.strip()) <= 300, "请输入 1 至 300 字")
            original = self.parent.get("review_policy", 5)
            policy = (tape.saved.get("review_policy", original)
                      if tape.saved is not None else CLAIM_POLICY)
            require(type(policy) is int and (policy == original or max(original, 7) <= policy <= CLAIM_POLICY), "未知消息解析版本")
            if policy != original:
                version["review_policy"] = policy
        elif kind == "finish":
            if tape.saved is None and self.issue == "unique":
                note = ("请核对最多上架款数，并明确选择方案。"
                        if assortment_constraint(self.req.preference) or requires_coverage(self.req.preference)
                        else "请核对活动条件，并明确选择方案。")
                require(unique_decision(self.req, self.options)["goal"], note)
                require(not unconfirmed_goal(self.req.preference), "经营目标尚未确认，请先明确选择方案。")
                require(not capacity.distinct_offers(self.options),
                        "库存变化后有多种分配，请先选择经营目标。")
            if tape.saved is None and not self.explicit and self.issue != "unique":
                terms = preference_terms(self.req.preference)
                require(not (undecided_preference(terms) or direction_conflict(terms)),
                        "经营目标尚未确认，请先明确选择方案。")
            require(
                self.selected and self.issue != "suggestion", "尚无已核对的明确方案，请先选择"
            )
            verify(self.cat, self.req, self.selected)
            capacity.verify_limits(self.selected, self.caps)
        reviewed = updated if kind == "conditions" else self.req
        # Parent recounts are applied before the new conditions. Even if this
        # edit clears the preference, replay must use its original restrictions.
        has_terms = reviewed.preference or (self.pending_sources and self.req.preference)
        # A question can introduce terms even without a campaign preference.
        # Use the same gate as review_question; plain counts keep their format.
        question = (kind == "message" and policy >= 64
                    and re.search(comparison.QUESTION_CUE, re.sub(r"\s+", "", data)))
        if self.strict_review and (question or (self.review_version >= 36 and has_terms)
                                   or backup_limits(reviewed, version=self.review_version) is not None):
            version["backup_control"] = backup
        self.event = self.trace.add("input", event, [self.last or self.origin])
        if kind == "conditions":
            self.req = updated
            if "preference" in delta:
                self.explicit = None
            self.scope = self.trace.add(
                "terms", dict(current=asdict(self.req), changes=sorted(delta)), [self.event]
            )
            # Previously saved turns must replay under their original interpretation.
            control = PREFERENCE_VERSION if tape.saved is None else tape.saved.get("preference_control", 0)
            require(type(control) is int and 0 <= control <= PREFERENCE_VERSION, "未知经营偏好解析版本")
            if control >= 2 and self.req.preference:
                version["preference_control"] = control
            elif control == 1 and (undecided_preference(self.req.preference) or average_supply(self.req.preference)):
                version["preference_control"] = 1
            source = self.preference_source
            self.negotiate(tape, delta, [], version=control)
            if tape.reused:
                version["preference_source"] = dict(**source, requests=tape.reused)
        elif kind == "choose":
            self.explicit = data
            self.goal = data
            self.issue = "manual"
            self.select([self.last, self.event], False, tape, version=self.review_version)
        elif kind == "message":
            self.discuss(data, tape, policy)
        else:
            if kind == "finish" and self.strict_review and backup_limits(self.req, version=self.review_version) is not None:
                if self.goal == "balance":
                    self.probe = self.outage_cases(None)
                elif self.excluded_goal(("profit", "saving")):
                    self.probe = None
            self.closed = True
            self.last = self.trace.add(
                "final",
                dict(
                    plan=self.selected if kind == "finish" else None,
                    approved=kind == "finish",
                    **({"comparison": self.probe} if kind == "finish" and
                       self.parent.get("comparison_version") else {}),
                    pending=sorted(set(self.pending)|set(self.unresolved())) if self.open_cases else self.pending,
                    **({"stock_disputes":self.unresolved()} if self.unresolved() else {}),
                    terms=asdict(self.req),
                ),
                [self.last, self.event, *self.active.values(), *[r["ref"] for r in self.unresolved().values()]],
            )
        self.check_allocation()
        self.pending_sources = []
        self.recheck_unique = True  # Later live parent updates use current rules.
        self.history.append(
            dict(
                event=event,
                **version,
                mode=tape.mode,
                name=tape.name,
                calls=tape.log,
                upto=len(self.trace.records),
            )
        )
        self.cat.check_source()

    def dump(self):
        return dict(
            parent=self.parent,
            revision=len(self.history),
            history=self.history,
            records=self.trace.records,
            turns=self.turns,
            closed=self.closed,
            terms=asdict(self.req),
            options=self.options,
            goal=self.goal,
            route=self.issue,
            selected=self.selected,
            paths=self.paths,
            active=self.active,
            conclusion=self.last,
            **({"stock_disputes":self.unresolved()} if self.unresolved() else {}),
            **({"stock_limits": self.caps} if self.caps else {}),
        )


def make_parent(view, anchor, strategy, budget):
    require(
        view["kind"] == "chat" and view.get("scenario", "standard") == "standard",
        "请选择基础五款的群聊",
    )
    require(
        strategy in ("dynamic", "round-robin") and type(budget) is int and 3 <= budget <= 120,
        "策略或预算无效",
    )
    require(not (view.get("output") or {}).get("stock_conflict"),
            "本次盘点与库存记录不一致，请先核对库存再开始组合讨论。")
    records = view["records"]
    require(records and records[-1]["id"] == anchor, "原会话已变化，请刷新")
    ids = view["artifact_ids"]
    require(all(k in ids for k in ROLES), "请等待三个角色完成初稿")
    fields = dict(view["constraints"])
    fields["floor"] = fields.pop("min_margin")
    return dict(
        session=view["id"],
        **({"stock_sources": capacity.sources(records)} if capacity.sources(records) else {}),
        anchor=anchor,
        artifacts=ids,
        conditions=fields,
        strategy=strategy,
        budget=budget,
    )


def single_stock(meeting, region, sku, later):
    """Reconcile counts in their original order, without applying offer-specific holds."""
    if not meeting.linked_review or not sku:
        return None
    # A closed branch keeps its snapshot. Later parent recounts still count
    # when checking the live single-item proposal. Only mutate the replay.
    if later:
        stock_bridge.receive(meeting, later, [meeting.origin])
    pending = meeting.open_cases.get((region, sku))
    if pending:
        return dict(region=region, sku=sku, count=None, ref=pending["ref"])
    stock = meeting.cat.stock.get((sku, region))
    if not stock:
        return None
    available = max(0, stock["on_hand"] - stock["reserved"] - stock["safety"])
    limit = capacity.observations(meeting.observations, region, {sku: dict(available=available)}).get(sku)
    if limit:
        return dict(region=region, sku=sku, count=limit["count"], ref=limit["event"])
    return None


def process(w, payload, *, single=None, export=False):
    key = payload.get("session")
    require(
        isinstance(key, str) and re.fullmatch("[0-9a-f]{12}", key) and key in w.views,
        "请选择已有群聊",
    )
    view = w.views[key]
    path = w.directory / "joint" / (key + ".json")
    w.catalog.check_source()
    stored = read_json(path) if path.exists() else None
    require(not path.exists() or isinstance(stored, dict), "存档损坏，已阻止覆盖")
    if stored is not None:
        try:
            p = stored["parent"]
            require(
                p["session"] == key and any(r["id"] == p["anchor"] for r in view["records"]),
                "无法定位来源会话",
            )
            anchor_index = next(i for i, r in enumerate(view["records"]) if r["id"] == p["anchor"])
            def get_sources(records):
                if p.get("dispute_version") == 3:
                    return stock_bridge.sources(records, scoped=p.get("confirmed_only", 0) if p.get("confirmed_only", 0) >= 2 else False)
                return capacity.sources(records)
            if "stock_sources" in p or p.get("capacity_version"):
                require(same_value(p.get("stock_sources", []), get_sources(view["records"][:anchor_index+1])),
                        "来源会话的盘点记录不一致")
            if "dispute_version" in p:
                require(any(same_value(p["dispute_version"], n) for n in (1, 2, 3)), "无法识别库存复核记录版本")
            if "confirmed_only" in p:
                require(any(same_value(p["confirmed_only"], n) for n in (1, 2, 3, 4, 5)), "无法识别库存筛选版本")
            if "coordination_version" in p:
                require(same_value(p["coordination_version"], 1), "无法识别协作记录版本")
            if "trace_version" in p:
                require(same_value(p["trace_version"], 1), "无法识别依据记录版本")
            if "allocation_check" in p:
                require(same_value(p["allocation_check"], 1), "无法识别组合核算版本")
            if "comparison_version" in p:
                require(same_value(p["comparison_version"], 1), "无法识别方案比较版本")
            snapshot = {}
            available = {}
            for record in view["records"]:
                data = record["data"]
                if record["kind"] == "constraint":
                    snapshot[data["field"]] = data["value"]
                if record["kind"] == "artifact" and data["role"] in ROLES:
                    if data["role"] == "planner":
                        available["planner"] = record["id"]
                        for t in view["records"]:
                            if (
                                t["id"] in record["refs"]
                                and t["kind"] == "artifact"
                                and t["data"]["role"] in ROLES[:2]
                            ):
                                available[t["data"]["role"]] = t["id"]
                if record["id"] == p["anchor"]:
                    break
            snapshot["floor"] = snapshot.pop("min_margin")
            require(
                same_value(p["conditions"], snapshot) and same_value(available, p["artifacts"]),
                "单品依据不一致",
            )
            require(
                type(p["budget"]) is int
                and 3 <= p["budget"] <= 120
                and p["strategy"] in ("dynamic", "round-robin"),
                "原策略无效",
            )
            require("review_policy" not in p or any(same_value(p["review_policy"], n) for n in range(6, CLAIM_POLICY + 1)), "未知复核版本")
            meeting = Meeting(w.catalog, p)
            later = (get_sources(view["records"])[len(p.get("stock_sources",[])):]
                     if p.get("dispute_version")==3 else get_sources(view["records"][anchor_index+1:]))
            cursor = 0
            for turn in stored["history"]:
                if "incoming" in turn:
                    incoming = turn["incoming"]
                    require(isinstance(incoming, list) and incoming and
                            same_value(incoming, later[cursor:cursor+len(incoming)]),
                            "组合引用的新增盘点与单品原始记录不符")
                    cursor += len(incoming)
                meeting.step(turn["event"], ReplyTape(None, turn))
            require(same_value(stored, meeting.dump()), "重放结果不一致")
        except (KeyError, ValueError, TypeError, AttributeError, IndexError, RecursionError) as exc:
            raise ValueError("组合会话复核失败，已阻止覆盖。") from exc
    if export:
        # A pending recount is derived again from the parent on reopen. It
        # has no turn of its own and must never enter the saved transcript.
        require(set(payload) == {"session", "anchor", "revision"} and stored is not None
                and same_value(payload["revision"], stored["revision"])
                and payload["anchor"] == view["records"][-1]["id"],
                "会话记录已更新，请重新打开单品和组合讨论后再导出。")
        if view["editable"]:
            w.check_saved(key)
        else:
            # Read-only chats no longer have an active writer's digest.
            parent = read_json(w.directory / (key + ".json"))
            require(isinstance(parent, dict) and parent.get("id") == key
                    and same_value(parent.get("records"), view["records"]),
                    "单品会话的原始记录已变化，请重新载入后核对。")
        require(not view.get("combination_error"), "组合记录未通过核验，不能导出。")
        return stored
    if stored and single is not None:
        region, sku, snapshot = single
        # Replay incoming reports once, even when the user can ask about any
        # product after submission. Counts here exclude offer-specific holds.
        if sku is None:
            if later[cursor:] and meeting.linked_review:
                stock_bridge.receive(meeting, later[cursor:], [meeting.origin])
            for item in meeting.cat.priority:
                count = single_stock(meeting, region, item, [])
                if count:
                    snapshot[item] = dict(count=count["count"], ref=count["ref"])
        else:
            count = single_stock(meeting, region, sku, later[cursor:])
            if count:
                snapshot.update(count)
        return stored
    if stored and not meeting.closed and cursor < len(later):
        if view["editable"]:
            w.check_saved(key)
        meeting.strict_review = True
        meeting.review_version = PREFERENCE_VERSION
        meeting.refresh(later[cursor:])
        if "event" not in payload:
            return dict(meeting.dump(), preview_sources=meeting.pending_sources)
    if "event" not in payload:
        return stored
    require(view["editable"], "单品会话已归档，组合讨论仅供查看。请新建会话后再试。")
    w.check_saved(key)
    rev = payload.get("revision")
    require(
        type(rev) is int and rev == (stored["revision"] if stored else 0), "讨论已更新，请重新打开"
    )
    if stored is None:
        parent = make_parent(
            view, payload.get("anchor"), payload.get("strategy"), payload.get("budget")
        )
        parent["review_policy"] = CLAIM_POLICY
        parent["capacity_version"] = 1
        parent["confirmed_only"] = 5
        parent["comparison_version"] = 1
        parent["allocation_check"] = 1
        parent["trace_version"] = 1
        parent["coordination_version"] = 1
        parent["dispute_version"] = 3
        rows = stock_bridge.sources(view["records"], scoped=5)
        if rows:
            parent["stock_sources"] = rows
        meeting = Meeting(w.catalog, parent)
    if stored and isinstance(payload["event"], dict) and payload["event"].get("kind") in ("finish", "choose"):
        if meeting.pending_sources and payload.get("anchor") != view["records"][-1]["id"]:
            raise ValueError("单品库存已更新，请重新打开组合讨论并核对分配。")
    meeting.step(payload["event"], ReplyTape(w.model))
    reply = meeting.dump()
    path.parent.mkdir(exist_ok=True, parents=True)
    with staging_directory(path.parent) as tmp:
        stage = Path(tmp) / path.name
        stage.write_text(json.dumps(reply, ensure_ascii=False, indent=2), encoding="utf8")
        w.check_saved(key)
        require(
            (
                (path.exists() and same_value(read_json(path), stored))
                if stored
                else not path.exists()
            ),
            "记录已发生变化",
        )
        os.replace(stage, path)
    w.combinations.add(key)
    return reply
