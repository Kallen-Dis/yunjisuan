"""Session-local reuse of completed upstream computations on a frozen catalog."""
from copy import deepcopy
import hashlib
import json

from .agents import Artifact, ROLE_FIELDS, apply_floor


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def snapshot(catalog):
    return fingerprint([catalog.dataset, catalog.rules, catalog.products,
                        sorted(catalog.stock.items())])


def inputs(role, constraints):
    return {k: getattr(constraints, k) for k in sorted(ROLE_FIELDS[role])}


# The extra combinations are opt-in comparisons, never default web modes.
ROTATION = ("round-robin", "rotation-history")
WITH_HISTORY = ("reuse", "rotation-history", "dynamic-history")


class History:
    """Only original inventory/pricing artifacts enter history, never a plan or claim."""

    def __init__(self, catalog, roles=("inventory", "pricing"), *, revisit=False):
        self.revisit = revisit
        self.roles = frozenset(roles)
        self.snapshot = snapshot(catalog)
        self.entries = {}
        self.prices_by_coupon = {}

    def check(self, catalog):
        if snapshot(catalog) != self.snapshot:
            raise ValueError("商品或库存快照已改变，请新建会话重新核实。")

    def coupons_at_floor(self, floor):
        return {dict(fields)["coupon"] for role, fields in self.entries
                if role == "pricing" and dict(fields)["min_margin"] == floor}

    def remember(self, role, constraints, artifact):
        if role not in self.roles:
            return
        key = (role, tuple(inputs(role, constraints).items()))
        self.entries[key] = artifact.id, fingerprint(artifact.output)
        if role == "pricing":
            self.prices_by_coupon[constraints.coupon] = self.entries[key]

    def lookup(self, trace, role, constraints, changes):
        """Read-only lookup shared by the scheduler and the cost preview."""
        values = inputs(role, constraints)
        entry = self.entries.get((role, tuple(values.items())))
        rescreen = (not entry and role == "pricing" and (
            self.revisit or ("min_margin" in changes and "coupon" not in changes)
        ))
        if rescreen:
            entry = self.prices_by_coupon.get(values["coupon"])
        if not entry:
            return
        original, digest = entry
        source = trace.index[original]["data"]
        if source["role"] != role or fingerprint(source["output"]) != digest:
            raise ValueError("历史产物内容已改变，停止复用。")
        return original, rescreen

    def restore(self, session, role):
        trace = session.trace
        changes = trace.index[session.last_event]["data"].get("changes", {})
        match = self.lookup(trace, role, session.constraints, changes)
        if not match:
            return
        original, rescreen = match
        values = inputs(role, session.constraints)
        output = deepcopy(trace.index[original]["data"]["output"])
        fields = [session.fields[k] for k in values]
        data = dict(role=role, inputs=values, version=session.version, snapshot=self.snapshot)
        data["from"] = original
        if rescreen:
            output["min_margin"] = values["min_margin"]
            data["operation"] = "rescreen"
        reuse = trace.add("reuse", data, [session.last_event, original, *fields])
        # Issue fresh judgments tied to the latest constraints. The old artifact is
        # reachable through the reuse decision, never presented as current evidence.
        refs = [reuse]
        for row in output["rows"].values():
            old = trace.index[row["fact_id"]]
            fact = deepcopy(old["data"])
            if rescreen:
                row.update(apply_floor(row["pay_price"], row["margin"], row["formula"], values["min_margin"]))
                fact["value"] = {k: deepcopy(v) for k, v in row.items() if k != "fact_id"}
            refs.append(trace.add("judgment", fact, [old["refs"][0], *fields]))
            row["fact_id"] = refs[-1]
        record = trace.add("artifact", {"role": role, "output": output}, refs)
        session.artifacts[role] = Artifact(record, output)
