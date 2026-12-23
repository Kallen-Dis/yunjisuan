"""Stateful campaign negotiation linked to the exact single-item chat snapshot."""

from dataclasses import asdict, replace
from pathlib import Path
import json, re, os
from . import capacity, coordination
from .agents import Agents, ROLES
from .data import Constraints, same_value, read_json, staging_directory
from .claims import CLAIM_POLICY, parse_message
from .trace import Trace
from .portfolio import (
    GOALS,
    Request,
    solve,
    maximum,
    verify,
    stock_review,
    price_review,
    recovery_paths,
    outage_review,
    preference_call,
)
from .speech import cn, warehouse, warehouse_match


def money(n):
    return f"{n/100:.2f}元"


def amounts(plan):
    return "、".join(f"{k} {v}件" for k, v in sorted(plan["units"].items()))


def require(ok, why):
    if not ok:
        raise ValueError(why)


class ReplyTape:
    """Permit a replay only for the same model input. Never infer on read."""

    def __init__(self, model, saved=None):
        self.model = model
        self.saved = saved
        self.log = []
        self.mode = saved["mode"] if saved is not None else model.mode
        self.name = saved["name"] if saved is not None else getattr(model, "name", "offline")

    def request(self, payload):
        if self.saved is None:
            try:
                reply = self.model.request(payload)
                text = reply["choices"][0]["message"]["content"]
                usage = reply["usage"]
                a, b = usage["prompt_tokens"], usage["completion_tokens"]
                require(
                    isinstance(text, str)
                    and len(text) <= 512
                    and all(type(i) is int and i >= 0 for i in (a, b)),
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
                rec = dict(request=payload, failed=True, inputs=0, outputs=0)
        else:
            rec = self.saved["calls"][len(self.log)]
            require(same_value(rec["request"], payload), "模型请求与原输入不符")
        self.log.append(rec)
        if rec.get("failed"):
            raise RuntimeError("模型不可用")
        return dict(
            choices=[dict(message=dict(content=rec["reply"]))],
            usage=dict(prompt_tokens=rec["inputs"], completion_tokens=rec["outputs"]),
        )

    def label(self, system, text, examples):
        if self.mode != "local-llm":
            return None
        messages = [dict(role="system", content=system)]
        for q, a in examples:
            messages.extend([dict(role="user", content=q), dict(role="assistant", content=a)])
        messages.append(dict(role="user", content=text))
        try:
            return self.request(
                dict(model=self.name, temperature=0, max_tokens=10, messages=messages)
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
        self.req = None
        self.last = None
        self.selected = None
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

    def negotiate(self, tape, delta, extra_refs):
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
        draft = (
            prev
            if prev and prev["quantity"] == q.quantity
            else solve(
                replace(q, budget=10**11),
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
                delta = peer["spend"] - other["spend"]
                msg += "库存建议的分配也满足预算。" + (
                    "两案券费相同。"
                    if not delta
                    else "与库存建议相比可再节约" + money(delta) + "。"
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
        decision = dict(route="blocked", goal=None)
        if opts and self.explicit:
            decision = dict(goal=self.explicit, route="manual")
        elif opts:
            decision = (
                preference_call(q, tape)
                if any(x["units"] != opts["profit"]["units"] for x in opts.values())
                else dict(goal="profit", route="unique")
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
            vote = synonyms.get(vote, vote)
            if vote in ("利润", "省钱", "分散"):
                decision = dict(
                    goal={"利润": "profit", "省钱": "saving", "分散": "balance"}[vote],
                    route="suggestion",
                    label=vote,
                )
        proof = self.trace.add(
            "objective", dict(decision=decision, offers=opts), [self.event, *review]
        )
        self.goal = decision["goal"]
        self.options = opts
        self.issue = decision["route"]
        self.select([proof], bool(stock or price), tape)

    def select(self, refs, disputed, tape):
        q = self.req
        choice = self.options.get(self.goal)
        self.selected = choice
        self.paths = []
        self.probe = None
        if choice:
            verify(self.cat, q, choice)
            if self.goal == "balance":
                d = self.dispatch("inventory", "逐款撤掉库存，检查替代分配", refs)
                simulations = outage_review(self.cat, q, self.rows, choice)
                weak = simulations[0]
                self.probe = simulations
                msg = f"逐款断供时，最少仍可供应{weak['capacity_without']}件。对应停供商品为{weak['sku']}。"
                if self.plain:
                    msg = (f"逐一模拟单款商品断供，商品 {weak['sku']} 断供时影响最大。"
                           f"此时最多可供 {weak['capacity_without']} 件，活动目标为 {q.quantity} 件。")
                refs = [self.say("inventory", msg, simulations, [d])]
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
            if self.issue == "suggestion":
                text = "模型建议，需明确选择目标。" + text
        elif self.options:
            text = "目标不明确或冲突，保留三个方案，请先选定经营目标。"
        else:
            d = self.dispatch("inventory", "核算能承诺的件数", refs)
            n = maximum(q, self.rows)
            fallback = solve(replace(q, quantity=n), self.rows) if n else None
            if fallback:
                verify(self.cat, replace(q, quantity=n), fallback)
            i = self.say(
                "inventory",
                f"维持原条件最多可供{n}件。",
                dict(maximum=n, alternative=fallback),
                [d],
            )
            d = self.dispatch("pricing", "核算保留件数所需的最低券费", [i])
            self.paths = recovery_paths(self.cat, q, self.rows)
            msg = "；".join(
                f"限{a['slots']}款，最低券费{money(a['plan']['spend'])}，需追加{money(a['increase'])}"
                for a in self.paths
            )
            refs = [
                self.say(
                    "pricing",
                    msg + "。" if msg else "仅放宽预算和款数也无法达到目标。",
                    self.paths,
                    [d],
                )
            ]
            text = (f"活动需要 {q.quantity} 件，目前最多可供 {n} 件，还差 {q.quantity-n} 件。请调整活动条件后重新核算。"
                    if self.plain else f"暂停，缺{q.quantity-n}件。调整条件需用户确认。")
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
            dict(choice=choice, pending=pending, goal=self.goal),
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
            new = outage_review(self.cat, self.req, self.rows, self.selected)
            if self.probe != new:
                self.probe = new
                text += (f"按新库存逐款模拟断供，商品 {new[0]['sku']} 停供时可供应的数量最少，"
                         f"为 {new[0]['capacity_without']} 件。")
            return text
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

    def discuss(self, text, tape, policy):
        q = self.req
        reports = []
        claims, unclear = parse_message(text, self.cat, q.region, policy=policy,
                                        reports=reports if self.guard else None)
        before = self.excluded()
        decisions = []
        if self.parent.get("dispute_version"):
            from .dispute import qualify
            decisions = qualify(text,q.region,claims,reports,unclear,self.open_cases,self.trace,self.event,self.stock,
                                strict=self.parent["dispute_version"] >= 2, scoped=self.parent.get("confirmed_only", 0) if self.parent.get("confirmed_only", 0) >= 2 else False)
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
            if self.parent.get("trace_version"):
                reasons = list(dict.fromkeys(x["reason"] for x in unclear))
                if decisions:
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
        if tape.saved is not None and tape.saved.get("incoming"):
            self.refresh(tape.saved["incoming"])
        if self.pending_sources:
            version["incoming"] = self.pending_sources
        self.guard = tape.saved is None or tape.saved.get("stock_control") == 1
        if self.guard and kind == "message":
            version["stock_control"] = 1
        data = event.get("value")
        require(self.req or kind == "conditions", "请先确认活动条件")
        target = self.selected if kind=="finish" else (
            self.options.get(data) if kind=="choose" and isinstance(data,str) else None)
        if target:
            blocked = sorted(set(target["units"]) & set(self.unresolved()))
            if blocked:
                raise ValueError("商品 " + "、".join(blocked) + " 的库存仍待核实。请补充盘点结果，或改选不含这些商品的方案。")
        self.event = self.trace.add("input", event, [self.last or self.origin])
        if kind == "conditions":
            require(isinstance(data, dict), "活动条件格式无效")
            old = asdict(self.req) if self.req else dict(self.parent["conditions"])
            self.req = Request.parse({**old, **data}, self.cat)
            delta = {k for k, v in asdict(self.req).items() if old.get(k) != v}
            require(delta or not self.history, "条件没有改变")
            if "preference" in delta:
                self.explicit = None
            self.scope = self.trace.add(
                "terms", dict(current=asdict(self.req), changes=sorted(delta)), [self.event]
            )
            self.negotiate(tape, delta, [])
        elif kind == "choose":
            require(isinstance(data, str) and data in self.options, "该目标没有可选方案")
            need = self.review_cost(["inventory" if data == "balance" else "pricing", "planner"])
            left = self.parent["budget"] - self.turns
            require(left >= need, f"重新选择需要 {need} 个回合，当前只剩 {left} 个。未更改分配。")
            self.explicit = data
            self.goal = data
            self.issue = "manual"
            self.select([self.last, self.event], False, tape)
        elif kind == "message":
            require(isinstance(data, str) and 1 <= len(data.strip()) <= 300, "请输入 1 至 300 字")
            original = self.parent.get("review_policy", 5)
            policy = (tape.saved.get("review_policy", original)
                      if tape.saved is not None else CLAIM_POLICY)
            require(type(policy) is int and (policy == original or max(original, 7) <= policy <= CLAIM_POLICY), "未知消息解析版本")
            if policy != original:
                version["review_policy"] = policy
            self.discuss(data, tape, policy)
        else:
            if kind == "finish":
                require(
                    self.selected and self.issue != "suggestion", "尚无已核对的明确方案，请先选择"
                )
                verify(self.cat, self.req, self.selected)
                capacity.verify_limits(self.selected, self.caps)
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
        self.pending_sources = []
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


def process(w, payload):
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
    if stored and not meeting.closed and cursor < len(later):
        if view["editable"]:
            w.check_saved(key)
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
    return reply
