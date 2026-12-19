"""Session-local reuse of completed upstream computations on a frozen catalog."""
from copy import deepcopy
import hashlib
import json

from .agents import Artifact, ROLE_FIELDS


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def snapshot(catalog):
    return fingerprint([catalog.dataset, catalog.rules, catalog.products,
                        sorted(catalog.stock.items())])


def inputs(role, constraints):
    return {k: getattr(constraints, k) for k in sorted(ROLE_FIELDS[role])}


class History:
    """Only original inventory/pricing artifacts enter history, never a plan or claim."""

    def __init__(self, catalog, roles=("inventory", "pricing")):
        self.roles = frozenset(roles)
        self.snapshot = snapshot(catalog)
        self.entries = {}

    def check(self, catalog):
        if snapshot(catalog) != self.snapshot:
            raise ValueError("商品或库存快照已改变，请新建会话重新核实。")

    def remember(self, role, constraints, artifact):
        if role not in self.roles:
            return
        key = (role, tuple(inputs(role, constraints).items()))
        self.entries[key] = artifact.id, fingerprint(artifact.output)

    def restore(self, session, role):
        values = inputs(role, session.constraints)
        entry = self.entries.get((role, tuple(values.items())))
        if not entry:
            return
        original, digest = entry
        trace = session.trace
        source = trace.index[original]["data"]
        if source["role"] != role or fingerprint(source["output"]) != digest:
            raise ValueError("历史产物内容已改变，停止复用。")
        output = deepcopy(source["output"])
        fields = [session.fields[k] for k in values]
        reuse = trace.add("reuse", {"role": role, "from": original, "inputs": values,
                                    "version": session.version, "snapshot": self.snapshot},
                          [session.last_event, original, *fields])
        # Issue fresh judgments tied to the latest constraints. The old artifact is
        # reachable through the reuse decision, never presented as current evidence.
        refs = [reuse]
        for row in output["rows"].values():
            old = trace.index[row["fact_id"]]
            refs.append(trace.add("judgment", deepcopy(old["data"]), [old["refs"][0], *fields]))
            row["fact_id"] = refs[-1]
        record = trace.add("artifact", {"role": role, "output": output}, refs)
        session.artifacts[role] = Artifact(record, output)
