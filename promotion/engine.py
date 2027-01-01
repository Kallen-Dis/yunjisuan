from dataclasses import asdict
from time import perf_counter

from .agents import Agents, ROLES, ROLE_FIELDS
from .audit import audit
from .claims import CLAIM_POLICY, parse_message
from .data import require_integer
from .trace import Trace
from .triage import focus, priority
from .reuse import History, ROTATION, WITH_HISTORY


STRATEGIES = ("dynamic", "round-robin")
SESSION_STRATEGIES = (*STRATEGIES, "reuse")
CLAIM_ROLES = {"stock": "inventory", "quantity": "inventory", "margin": "pricing"}


class Session:
    supported = SESSION_STRATEGIES

    def __init__(self, catalog, constraints, model, strategy="dynamic", max_turns=9, *,
                 legacy_notes=False, legacy_priority=False):
        self.legacy_notes = legacy_notes
        self.legacy_priority = legacy_priority
        require_integer("调度预算", max_turns, len(ROLES))
        if strategy not in self.supported:
            raise ValueError("未知调度策略。")
        self.history = None
        if strategy in WITH_HISTORY:
            self.history = History(catalog, revisit=strategy != "reuse")
        self.catalog = catalog
        self.constraints = constraints.validate(catalog.regions)
        self.model = model
        self.strategy = strategy
        self.max_turns = max_turns
        self.trace = Trace()
        self.agents = Agents(catalog, self.trace, model)
        self.artifacts = {}
        self.draft_artifacts = {}
        self.queue = []
        self.corrections = {}
        self.cursor = 0
        self.turn = 0
        self.version = 1
        self.phase = "initial"
        self.last_event = self.trace.add("event", {"type": "initial", "source": "user",
                                                   "version": self.version, "constraints": asdict(constraints)})
        self.fields = self.record_fields(asdict(constraints), self.last_event)
        self.final_id = None
        self.started_at = perf_counter()
        self.trace.add("session", {"run_id": self.trace.run_id, "strategy": strategy, "model_mode": model.mode,
                                  "model_name": model.name or None, "model_device": getattr(model, "device", None),
                                  "dataset": catalog.dataset,
                                  "max_turns": max_turns}, [self.last_event])

    def record_fields(self, changes, event_id):
        return {
            field: self.trace.add("constraint", {"field": field, "value": value, "version": self.version}, [event_id])
            for field, value in changes.items()
        }

    def invalidate(self, roles, event_id):
        for role in ROLES:
            if role in roles and role in self.artifacts:
                stale = self.artifacts.pop(role)
                self.trace.add("invalidation", {"role": role, "stale_id": stale.id}, [event_id, stale.id])

    def current_ids(self):
        return {role: artifact.id for role, artifact in self.artifacts.items()}

    def start(self):
        if self.draft_artifacts:
            raise ValueError("当前会话已有初稿。")
        self.advance()
        self.draft_artifacts = self.current_ids()
        self.trace.add("checkpoint", {"name": "draft_ready", "artifact_ids": self.draft_artifacts},
                       self.draft_artifacts.values())
        self.phase = "after_intervention"

    def apply_event(self, event):
        if self.final_id is not None:
            raise ValueError("会话已结束。")
        if self.history:
            self.history.check(self.catalog)
        kind = event["type"]
        approval = None
        if kind == "approve_limit":
            plan = self.artifacts.get("planner")
            alternative = self.candidate().get("alternative") if plan else None
            if (not alternative or plan.id != event.get("plan_id")
                    or event.get("sku") != alternative["sku"]
                    or type(event.get("quantity")) is not int
                    or event["quantity"] != alternative["quantity"]):
                raise ValueError("备选方案不存在或已失效，请重新查看当前方案。")
            if not self.preview_update({"quantity": alternative["quantity"]})["fits"]:
                raise ValueError("剩余回合不足，无法重新策划。")
            approval = plan.id
            kind = "update"
            event = {"changes": {"quantity": alternative["quantity"]},
                     "message": f"确认将限量调整为{alternative['quantity']}件，按当前条件重新策划。"}
        if kind == "update":
            updated = self.constraints.update(event["changes"], self.catalog.regions)
            changes = {field: value for field, value in event["changes"].items()
                       if value != getattr(self.constraints, field)}
            if changes:
                self.version += 1
            update = {"type": kind, "source": "user", "version": self.version,
                      "changes": changes, "text": event.get("message", "")}
            if approval:
                update["approved_plan"] = approval
            # The margin claim is about the amount, never the eligibility verdict.
            # Keep that evidence only with the same coupon and frozen price data.
            retained = []
            if self.history and "min_margin" in changes and "coupon" not in changes:
                retained = [ref for ref, role in self.corrections.items() if role == "pricing"]
                if retained:
                    update["retained_margins"] = retained
            self.last_event = self.trace.add("event", update, [approval] if approval else retained)
            self.constraints = updated
            self.fields.update(self.record_fields(changes, self.last_event))
            self.invalidate({role for role in ROLES if ROLE_FIELDS[role] & changes.keys()}, self.last_event)
            self.corrections = {
                key: role for key, role in self.corrections.items()
                if key in retained or not ROLE_FIELDS[role] & changes.keys()
            }
        elif kind in {"message", "claim", "confirm"}:
            reports = []
            claims, unclear = self.parse_event(event)
            data = {"type": kind, "source": "group_chat", "version": self.version,
                    "text": event.get("message", ""), "claims": claims}
            # Record the earliest parser that reproduces this event exactly.
            if kind == "message":
                if any(x["metric"] == "stock" for x in claims):
                    current = parse_message(data["text"], self.catalog, self.constraints.region,
                                            quantity=self.constraints.quantity, reports=reports, coupon=self.constraints.coupon)
                    if current != (claims, unclear):
                        reports.clear()
                region = self.constraints.region
                from .count_language import pending_notices, separate_transit, partial_counts
                notice = separate_transit(data["text"], region) if reports else data["text"]
                if notice != data["text"]:
                    if separate_transit(data["text"], region, details=4) != notice:
                        data["separate_transit"] = 9
                    else:
                        data["separate_transit"] = 7 if separate_transit(data["text"], region, details=False) != notice else 2
                pending = pending_notices(notice, region, reports, claims) & set(self.catalog.priority)
                extra = partial_counts(data["text"], region, details=47)[1] & set(self.catalog.priority)
                if extra - pending:
                    pending.update(extra)
                    for detail in (4, 6, 8, 9, 11, 12, 14, 15, 16, 17, 20, 21, 22, 25, 28, 31, 33, 34, 35, 36, 37, 43, 44, 45, 46, 47):
                        if detail == 47 or partial_counts(data["text"], region, details=detail)[1] & set(self.catalog.priority) == extra:
                            data["partial_control"] = detail + 3
                            break
                from .count_language import unresolved_recounts
                missing = unresolved_recounts(data["text"], unclear, contextual=True, region=region) & set(self.catalog.priority)
                if missing - pending - unresolved_recounts(data["text"], unclear, contextual=True):
                    data["partial_control"] = max(49, data.get("partial_control", 0))
                if missing - pending and any(x.get("pending_sku") for x in unclear):
                    data["partial_control"] = CLAIM_POLICY - 27
                if missing - pending:
                    pending.update(missing)
                    data["partial_control"] = max(18, data.get("partial_control", 0))
                from .count_language import transaction_followup, movement_words
                changed = transaction_followup(movement_words(data["text"]), region, self.trace.records)
                if changed - pending:
                    pending.update(changed)
                    data["partial_control"] = max(47, data.get("partial_control", 0)) if movement_words(data["text"]) != data["text"] else max(46, data.get("partial_control", 0))
                if pending:
                    data["pending_stock"] = dict(region=region, skus=sorted(pending))
                if reports:
                    data["stock_reports"] = reports
                # Policy 19 also binds fallback offers to current stock limits.
                for policy in range(19 if reports else 1, CLAIM_POLICY + 1):
                    if policy >= 14:
                        prior_reports = []
                        parse_message(data["text"], self.catalog, self.constraints.region,
                                      policy=policy, quantity=self.constraints.quantity, reports=prior_reports, coupon=self.constraints.coupon)
                        if prior_reports != reports:
                            continue
                    if (claims, unclear) == parse_message(
                            data["text"], self.catalog, self.constraints.region, policy=policy,
                            quantity=self.constraints.quantity, coupon=self.constraints.coupon):
                        if policy > 1:
                            data["claim_policy"] = policy
                        break
                else:
                    raise ValueError("群聊主张与支持的解析规则不符")
            if unclear and not self.legacy_notes:
                data["decision_notes"] = 1
            fresh, links, repeats = self._classify_claims(claims)
            if any(links):
                data["prior_checks"] = links
            if repeats:
                data["repeat_of"] = repeats
            refs = [ref for ref in links if ref]
            if (data.get("claim_policy", 1) >= 12 and
                    (claims, unclear) != parse_message(data["text"], self.catalog, self.constraints.region, policy=data["claim_policy"], coupon=self.constraints.coupon)):
                data["quantity_basis"] = self.fields["quantity"]
                refs.insert(0, data["quantity_basis"])
            self.last_event = self.trace.add("event", data, refs)
            self.queue.extend({**claim, "event": self.last_event} for claim in fresh)
            if fresh:
                self.invalidate({"planner"}, self.last_event)
            if unclear:
                self.trace.add("resolution", {"status": "pending", "reason": "clarification_required",
                                              "clauses": unclear}, [self.last_event])
            elif kind == "message" and not claims:
                self.trace.add("resolution", {"status": "pending", "reason": "no_supported_claim"},
                               [self.last_event])
        else:
            raise ValueError(f"未知会话事件：{kind}")
        self.advance()

    def _classify_claims(self, claims):
        # Only prior resolutions still active under this snapshot are reusable.
        # The original message and every clause remain in the log.
        prior = {}
        if self.history and claims:
            for ref in self.corrections:
                row = self.trace.index[ref]["data"]
                prior[row["sku"], row["metric"], row["claimed"]] = ref
        links = [prior.get((c["sku"], c["metric"], c["claimed"])) for c in claims]
        # Positions refer to parsed claims (one-based), not punctuation or raw clauses.
        first, repeats, fresh = {}, [], []
        for pos, (claim, ref) in enumerate(zip(claims, links), 1):
            if ref:
                continue
            key = claim["sku"], claim["metric"], claim["claimed"]
            if self.history and key in first:
                repeats.append([pos, first[key]])
            else:
                first[key] = pos
                fresh.append(claim)
        return fresh, links, repeats

    def preview_message(self, event):
        """Project the actual verification queue without logging a message or calling a model."""
        if self.final_id or not self.draft_artifacts or event["type"] not in ("claim", "message"):
            raise ValueError("仅在讨论中可预估群聊主张。")
        if self.history:
            self.history.check(self.catalog)
        fresh, _, _ = self._classify_claims(self.extract_claims(event))
        missing, checks = self._outstanding()
        if fresh:
            missing.add("planner")
            checks.update(CLAIM_ROLES[c["metric"]] for c in fresh)
        steps = self._project(missing, checks, fresh)
        remaining = self.max_turns - self.turn
        return dict(steps=steps, turns=len(steps), remaining=remaining, fits=len(steps) <= remaining)

    def extract_claims(self, event):
        return self.parse_event(event)[0]

    def parse_event(self, event):
        if event["type"] == "message":
            return parse_message(event["message"], self.catalog, self.constraints.region,
                                 quantity=self.constraints.quantity, coupon=self.constraints.coupon)
        if event["type"] == "claim":
            claims = event["claims"]
            if not isinstance(claims, list):
                raise ValueError("主张应为列表。")
            for claim in claims:
                if not isinstance(claim, dict) or set(claim) != {"sku", "metric", "claimed"}:
                    raise ValueError("每项主张须包含商品、指标和数值。")
                if claim["metric"] not in CLAIM_ROLES:
                    raise ValueError("支持 stock、quantity 和 margin 主张。")
                self.catalog.validate_skus([claim["sku"]])
                if claim["metric"] == "margin":
                    if type(claim["claimed"]) is not int:
                        raise ValueError("利润主张须按整数分记录。")
                else:
                    require_integer("主张件数", claim["claimed"], minimum=int(claim["metric"] == "quantity"))
            return [dict(c) for c in claims], []
        return [], []

    @staticmethod
    def _ready(missing, checks):
        actions = {r: "verify" for r in ROLES[:2] if r in checks}
        for role in ROLES[:2]:
            if role in missing:
                actions.setdefault(role, "produce")
        if not actions and "planner" in missing:
            actions["planner"] = "produce"
        return actions

    def _outstanding(self):
        return set(ROLES).difference(self.artifacts), {CLAIM_ROLES[q["metric"]] for q in self.queue}

    def find_actions(self):
        return self._ready(*self._outstanding())

    def remaining_steps(self):
        """Project the unchanged schedule after advance(), without dispatching any role."""
        return self._project(*self._outstanding())

    def preview_update(self, changes):
        """Project scheduling only. No model calls, business approvals or trace writes."""
        if self.final_id is not None or not self.draft_artifacts:
            raise ValueError("仅在讨论中可预估调整回合。")
        proposed = self.constraints.update(changes, self.catalog.regions)
        delta = {k: v for k, v in changes.items() if v != getattr(self.constraints, k)}
        missing, checks = self._outstanding()
        missing.update(r for r in ROLES if ROLE_FIELDS[r].intersection(delta))
        reused = {}
        if self.history:
            self.history.check(self.catalog)
            for role in ROLES[:2]:
                if role in missing:
                    match = self.history.lookup(self.trace, role, proposed, delta)
                    if match:
                        original, rescreen = match
                        reused[role] = {"source": original, "rescreen": rescreen}
                        missing.remove(role)
        steps = self._project(missing, checks)
        remaining = self.max_turns - self.turn
        return dict(changes=delta, steps=steps, reused=reused, turns=len(steps),
                    remaining=remaining, fits=len(steps) <= remaining)

    def _project(self, missing, checks, extra=()):
        order = priority([*self.queue, *extra], focus(self.trace.records)) if len(checks) > 1 else None
        return self.project_steps(self.strategy, self.cursor, missing, checks, order)

    @classmethod
    def project_steps(cls, strategy, cursor, missing, checks, order=None):
        """Use the same scheduling rules in the live preview and read-only replay."""
        missing, checks = set(missing), set(checks)
        steps = []
        while actions := cls._ready(missing, checks):
            role = (ROLES[(cursor + len(steps)) % len(ROLES)] if strategy in ROTATION
                    else order["first"] if order and len(checks) > 1 else next(iter(actions)))
            action = actions.get(role, "no_work")
            steps.append(dict(role=role, action=action))
            if action == "verify":
                checks.remove(role)
            elif action == "produce":
                missing.remove(role)
        return steps

    def advance(self):
        if self.history:
            self.history.check(self.catalog)
            for role in ROLES[:2]:
                if role not in self.artifacts:
                    self.history.restore(self, role)
        while self.turn < self.max_turns:
            actions = self.find_actions()
            if not actions:
                break
            if self.strategy not in ROTATION:
                order = self.check_order(actions)
                role = order["first"] if order else next(iter(actions))
                reason = "unverified_claim" if actions[role] == "verify" else "missing_or_stale_artifact"
            else:
                role = ROLES[self.cursor % len(ROLES)]
                self.cursor += 1
                reason = "fixed_rotation"
            self.dispatch(role, actions, reason)

    def check_order(self, actions):
        if list(actions.values()).count("verify") == 2:
            return priority(self.queue, focus(self.trace.records))
        return None

    def dispatch(self, role, actions, reason):
        self.turn += 1
        action = actions.get(role, "no_work")
        current = self.current_ids()
        order = None if reason == "fixed_rotation" else self.check_order(actions)
        # Only older archives omitted the calculation when inventory won.
        if self.legacy_priority and order and order["first"] == next(iter(actions)):
            order = None
        dispatch = self.trace.add("dispatch", {
            **({"check_priority": order} if order else {}),
            "turn": self.turn, "phase": self.phase, "strategy": self.strategy, "role": role,
            "reason": reason, "action": action, "ready_actions": dict(actions), "valid_artifacts": current,
        }, [self.last_event, *current.values()])
        if action == "verify":
            claims = [claim for claim in self.queue if CLAIM_ROLES[claim["metric"]] == role]
            artifact, results = self.agents.verify(role, claims, self.constraints, self.fields, dispatch)
            self.corrections.update(dict.fromkeys(results, role))
            self.queue = [claim for claim in self.queue if CLAIM_ROLES[claim["metric"]] != role]
        elif action == "produce":
            if role == "planner":
                artifact = self.agents.planner(self.constraints, self.fields, self.artifacts["inventory"],
                                               self.artifacts["pricing"], self.corrections.keys(), dispatch)
            else:
                agent = getattr(self.agents, role)
                artifact = agent(self.constraints, self.fields, self.catalog.priority, dispatch)
                if self.history:
                    self.history.remember(role, self.constraints, artifact)
            self.artifacts[role] = artifact
        else:
            self.trace.add("dispatch_result", {"role": role, "status": "no_work"}, [dispatch])
            return
        self.trace.add("dispatch_result", {"role": role, "status": "completed", "artifact_id": artifact.id},
                       [dispatch, artifact.id])

    def candidate(self):
        from .stock_alerts import publication
        plan = self.artifacts.get("planner")
        return publication(plan.output if plan else None, self.trace.records,
                           self.constraints.region, self.constraints.quantity)

    def finish(self):
        if self.final_id is not None:
            return self.trace.index[self.final_id]["data"]
        if self.history:
            self.history.check(self.catalog)
        plan = self.artifacts.get("planner")
        reason = "constraints_evaluated"
        if self.find_actions() or plan is None:
            output = {"status": "blocked", "sku": None, "reason": "turn_budget_exhausted", "judgments": {}}
            if self.queue:
                output["unverified_claims"] = list(self.queue)
            reason = "turn_budget_exhausted"
        else:
            output = self.candidate()
            if output["status"] == "ready":
                self.validate_plan(output)
            else:
                reason = output["reason"]
        result = {
            **output, "artifact_ids": self.current_ids(), "draft_artifact_ids": self.draft_artifacts,
            "constraint_version": self.version, "finish_reason": reason,
        }
        refs = [self.last_event, *self.current_ids().values()]
        if self.trace.records[-1]["kind"] == "joint_limits":
            refs.append(self.trace.records[-1]["id"])
        for report in output.get("stock_conflict", {}).get("reports", []):
            if report["event"] not in refs:
                refs.append(report["event"])
        # Keep non-adopted input out of the accepted constraints. Record what
        # was set aside at the time, even when another clause was verified.
        notes = []
        for row in self.trace.records:
            d = row["data"]
            if row["kind"] != "resolution" or d.get("reason") != "clarification_required":
                continue
            if self.legacy_notes:
                continue
            source = row["refs"][0]
            for clause in d["clauses"]:
                notes.append(dict(event=source, resolution=row["id"], text=clause["text"],
                                  reason=clause["reason"]))
            refs.append(row["id"])
        if notes:
            result["unadopted"] = notes
        # Check the candidate before publishing. Failure leaves no final record.
        candidate = {"seq": len(self.trace.records) + 1, "kind": "final",
                     "id": "candidate", "data": result, "refs": refs}
        audit([*self.trace.records, candidate], self.catalog)
        self.final_id = self.trace.add("final", result, refs)
        return result

    def validate_plan(self, plan):
        constraints = self.constraints
        stock = self.artifacts["inventory"].output
        prices = self.artifacts["pricing"].output
        sku = plan["sku"]
        activity_matches = (
            plan["constraints"] == asdict(constraints)
            and stock["region"] == constraints.region
            and prices["coupon"] == constraints.coupon
            and prices["min_margin"] == constraints.min_margin
            and plan["quantity"] == constraints.quantity
            and plan["coupon"] == constraints.coupon
        )
        correct_stock = stock["rows"][sku]["available"] == plan["available"] and plan["available"] >= plan["quantity"]
        row = prices["rows"][sku]
        correct_price = row["pay_price"] == plan["pay_price"] > 0 and row["margin"] == plan["margin"] >= constraints.min_margin
        if not (activity_matches and correct_stock and correct_price):
            raise ValueError("方案没有通过当前版本的库存、价格或约束校验。")

    def metrics(self):
        return dict(trace_metrics(self.trace.records), elapsed_ms=round((perf_counter() - self.started_at) * 1000, 2))


def trace_metrics(records):
    """Use the same count and missing-usage rules for running and saved sessions."""
    calls = [row["data"] for row in records if row["kind"] == "model_call"]
    dispatches = [row["data"] for row in records if row["kind"] == "dispatch"]
    # Independent checks have one dispatch, with no group-chat intervention.
    after = [row for row in dispatches if row.get("phase") == "after_intervention"]
    effective = [(index, row) for index, row in enumerate(after, start=1) if row["action"] != "no_work"]
    first_index, first_action = effective[0] if effective else (None, {})
    has_usage = bool(calls) and all(
        type(row[key]) is int and row[key] >= 0 for row in calls for key in ("input_tokens", "output_tokens")
    )
    return {
        "turns": len(dispatches),
        "turns_after_intervention": len(after),
        "role_actions": sum(row["action"] != "no_work" for row in dispatches),
        "noop_turns": sum(row["action"] == "no_work" for row in dispatches),
        "first_action_after_intervention": first_action.get("role"),
        "turns_to_first_action": first_index,
        "model_calls": len(calls), "failed_model_calls": sum(row["status"] == "failed" for row in calls),
        "successful_model_calls": sum(row["status"] == "ok" for row in calls),
        "input_tokens": sum(row["input_tokens"] for row in calls) if has_usage else None,
        "output_tokens": sum(row["output_tokens"] for row in calls) if has_usage else None,
        "total_tokens": sum(row["input_tokens"] + row["output_tokens"] for row in calls) if has_usage else None,
    }
