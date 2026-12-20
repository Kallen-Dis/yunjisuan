import csv
import json
from pathlib import Path
from uuid import uuid4

from .audit import replay_chat, require
from .data import Constraints, FIXTURES, read_json, require_integer, same_value
from .engine import Session, STRATEGIES, trace_metrics
from .grounding import assess_explanations


def load_cases():
    return {case["id"]: case for case in read_json(FIXTURES / "cases.json")}


def replay(case, catalog, model, strategy, max_turns):
    session = Session(catalog, Constraints(**case["initial"]), model, strategy, max_turns)
    session.start()
    session.apply_event(case["intervention"])
    session.finish()
    return session


def proof_closure(trace, root):
    return _closure(trace.index, root)


def _closure(index, root):
    if not root:
        return {}
    stack = [root]
    proof = {}
    while stack:
        current = stack.pop()
        if current in proof:
            continue
        record = index[current]
        if record["kind"] == "dispatch":
            continue
        proof[current] = record
        stack.extend(record["refs"])
    return proof


def propagated_claim(final, resolutions):
    """Check only rejected claims still applicable to this product and context."""
    columns = {"stock": "available", "quantity": "quantity", "margin": "margin"}
    return any(
        row["status"] == "rejected" and row["sku"] == final.get("sku")
        and final.get(columns[row["metric"]]) == row["claimed"]
        for row in resolutions
    )


def verify_trial(case, session):
    """Bind the scored run to the prescribed input before crediting its evidence."""
    trace = session.trace
    require(len(trace.index) == len(trace.records)
            and all(trace.index.get(r["id"]) is r for r in trace.records)
            and trace.records[-1]["id"] == session.final_id, case["id"], "日志与索引不一致")
    meta, = (r["data"] for r in trace.records if r["kind"] == "session")
    require(meta["strategy"] == session.strategy and meta["run_id"] == trace.run_id
            and meta["max_turns"] == session.max_turns and meta["model_mode"] == session.model.mode
            and meta["model_name"] == (session.model.name or None)
            and meta.get("model_device") == getattr(session.model, "device", None),
            case["id"], "运行标识、模型、策略或回合预算不符")
    return score_records(case, trace.records, session.catalog)


def evaluate(case, session):
    if session.final_id is None:
        session.finish()
    try:
        report = verify_trial(case, session)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        # An invalid trial cannot support a coverage or propagation claim.
        reason = f"试验核验失败: {exc}"
        return {
            "case": case["id"], "name": case["name"], "strategy": session.strategy,
            "run_id": session.trace.run_id, "passed": False, "failures": [reason],
            "status": "invalid_trace", "sku": None, "evidence_valid": 0,
            "evidence_total": len(case["required_evidence"]), "evidence_ratio": 0.0,
            "evidence_details": {key: dict(valid=False, reason=reason) for key in case["required_evidence"]},
            "corrections_handled": None, "corrections_expected": len(case.get("corrections", [])) or None,
            "error_propagated": None, "model_mode": session.model.mode, "model_name": session.model.name or None,
            "model_device": getattr(session.model, "device", None), "model_verified": None,
        }
    return dict(report, elapsed_ms=session.metrics()["elapsed_ms"])


def score_records(case, records, catalog):
    """Rebuild a trial from its log without trusting cached session state or report totals."""
    replayed = replay_chat(records, catalog, finished=True)
    meta, final = replayed["session"], replayed["output"]
    index = {r["id"]: r for r in records}
    field_refs = {r["data"]["field"]: r["id"] for r in records if r["kind"] == "constraint"}
    events = [r["data"] for r in records if r["kind"] == "event"]
    require(len(events) == 2 and same_value(events[0]["constraints"], case["initial"]),
            case["id"], "初始条件或干预次数不符")
    given, logged = case["intervention"], events[1]
    require(given["type"] == logged["type"] and given.get("message", "") == logged["text"],
            case["id"], "干预类型或原文不符")
    if given["type"] == "update":
        delta = {k: v for k, v in given["changes"].items() if case["initial"][k] != v}
        require(same_value(delta, logged["changes"]), case["id"], "变更参数不符")
    if given["type"] == "claim":
        require(same_value(given["claims"], logged["claims"]), case["id"], "主张不符")
    failures = [f"{key}: expected {value!r}, got {final.get(key)!r}"
                for key, value in case["expected"].items() if not same_value(final.get(key), value)]
    for relation in ("reuse_roles", "refresh_roles"):
        for role in case.get(relation, []):
            previous = final["draft_artifact_ids"].get(role)
            latest = final["artifact_ids"].get(role)
            if previous is None or latest is None or (previous == latest) != (relation == "reuse_roles"):
                failures.append(f"{relation}: {role} ({previous} → {latest})")
    coverage = {}
    for key, required in case["required_evidence"].items():
        selected = final["judgments"].get(key)
        closure = _closure(index, selected)
        required = list(required)
        if key == "margin":
            required.extend([field_refs["coupon"], field_refs["min_margin"]])
        if key == "stock":
            required.append(field_refs["region"])
        missing = [ref for ref in required if ref not in closure]
        valid = bool(selected) and index[selected]["data"]["status"] == "verified"
        coverage[key] = {"judgment_id": selected, "valid": valid and not missing, "missing_refs": missing}
        if not coverage[key]["valid"]:
            failures.append(f"evidence: {key}")
    planned_corrections = case.get("corrections", [])
    actual_corrections = [row["data"] for row in records if row["kind"] == "resolution"]
    remaining = actual_corrections.copy()
    for expected in planned_corrections:
        for actual in remaining:
            if all(same_value(actual.get(key), value) for key, value in expected.items()):
                remaining.remove(actual)
                break
    handled = len(actual_corrections) - len(remaining)
    if handled != len(planned_corrections):
        failures.append("corrections: expected claims were not all handled against evidence")
    if remaining and "corrections" in case:
        failures.append("corrections: unexpected additional resolutions")
    propagated = None
    if planned_corrections:
        relevant = (index[ref]["data"] for ref in replayed["active_checks"])
        propagated = propagated_claim(final, relevant)
        if propagated:
            failures.append("corrections: rejected value entered the final plan")
    valid_count = sum(item["valid"] for item in coverage.values())
    metrics = trace_metrics(records)
    assessment = assess_explanations(records, meta["model_mode"])
    return {
        "case": case["id"], "name": case["name"], "strategy": meta["strategy"], "run_id": meta["run_id"],
        "passed": not failures, "failures": failures,
        "status": final["status"], "sku": final["sku"], "evidence_valid": valid_count,
        "evidence_total": len(coverage), "evidence_ratio": valid_count / len(coverage),
        "evidence_details": coverage,
        "corrections_handled": handled if planned_corrections else None,
        "corrections_expected": len(planned_corrections) if planned_corrections else None,
        "error_propagated": propagated, "model_mode": meta["model_mode"], "model_name": meta["model_name"],
        "model_device": meta.get("model_device"), **assessment,
        **metrics,
    }


def compare(cases, catalog, model, output, repeat=1, max_turns=9):
    require_integer("实验重复次数", repeat, 1)
    run_dir = Path(output) / f"experiment-{uuid4().hex[:12]}"
    run_dir.mkdir(parents=True, exist_ok=False)
    reports = []
    for iteration in range(1, repeat + 1):
        for case in cases:
            for strategy in STRATEGIES:
                session = replay(case, catalog, model, strategy, max_turns)
                report = evaluate(case, session)
                path = session.trace.write(run_dir / "traces")
                reports.append({**report, "iteration": iteration, "trace": path.relative_to(run_dir).as_posix(),
                                "final_record": session.final_id})
    with (run_dir / "report.json").open("w", encoding="utf-8") as stream:
        json.dump(reports, stream, ensure_ascii=False, indent=2)
    keys = list(dict.fromkeys(k for report in reports for k in report if k not in {"evidence_details", "failures"})) + ["failures"]
    with (run_dir / "report.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=keys)
        writer.writeheader()
        for report in reports:
            flat = {key: report.get(key) for key in keys}
            flat["failures"] = " | ".join(report["failures"])
            writer.writerow(flat)
    return run_dir, reports
