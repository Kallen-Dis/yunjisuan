import csv
import json
from pathlib import Path
from uuid import uuid4

from .data import Constraints, FIXTURES, read_json, require_integer
from .engine import Session, STRATEGIES


def load_cases():
    return {case["id"]: case for case in read_json(FIXTURES / "cases.json")}


def replay(case, catalog, model, strategy, max_turns):
    session = Session(catalog, Constraints(**case["initial"]), model, strategy, max_turns)
    session.start()
    session.apply_event(case["intervention"])
    session.finish()
    return session


def proof_closure(trace, root):
    if not root:
        return {}
    stack = [root]
    proof = {}
    while stack:
        current = stack.pop()
        if current in proof:
            continue
        record = trace.index[current]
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


def evaluate(case, session):
    final = session.finish()
    field_refs = session.fields
    failures = [f"{key}: expected {value!r}, got {final.get(key)!r}"
                for key, value in case["expected"].items() if final.get(key) != value]
    for relation in ("reuse_roles", "refresh_roles"):
        for role in case.get(relation, []):
            previous = final["draft_artifact_ids"].get(role)
            latest = final["artifact_ids"].get(role)
            if previous is None or latest is None or (previous == latest) != (relation == "reuse_roles"):
                failures.append(f"{relation}: {role} ({previous} → {latest})")
    coverage = {}
    for key, required in case["required_evidence"].items():
        selected = final["judgments"].get(key)
        closure = proof_closure(session.trace, selected)
        required = list(required)
        if key == "margin":
            required.extend([field_refs["coupon"], field_refs["min_margin"]])
        if key == "stock":
            required.append(field_refs["region"])
        missing = [ref for ref in required if ref not in closure]
        valid = bool(selected) and session.trace.index[selected]["data"]["status"] == "verified"
        coverage[key] = {"judgment_id": selected, "valid": valid and not missing, "missing_refs": missing}
        if not coverage[key]["valid"]:
            failures.append(f"evidence: {key}")
    planned_corrections = case.get("corrections", [])
    actual_corrections = [row["data"] for row in session.trace.records if row["kind"] == "resolution"]
    remaining = actual_corrections.copy()
    for expected in planned_corrections:
        for actual in remaining:
            if all(actual.get(key) == value for key, value in expected.items()):
                remaining.remove(actual)
                break
    handled = len(actual_corrections) - len(remaining)
    if handled != len(planned_corrections):
        failures.append("corrections: expected claims were not all handled against evidence")
    propagated = None
    if planned_corrections:
        relevant = (session.trace.index[ref]["data"] for ref in session.corrections)
        propagated = propagated_claim(final, relevant)
        if propagated:
            failures.append("corrections: rejected value entered the final plan")
    valid_count = sum(item["valid"] for item in coverage.values())
    metrics = session.metrics()
    model_verified = None if session.model.mode == "offline" else (
        metrics["model_calls"] == metrics["role_actions"] and metrics["model_calls"] > 0
        and metrics["failed_model_calls"] == 0 and metrics["total_tokens"] is not None
    )
    return {
        "case": case["id"], "name": case["name"], "strategy": session.strategy, "run_id": session.trace.run_id,
        "passed": not failures, "failures": failures,
        "status": final["status"], "sku": final["sku"], "evidence_valid": valid_count,
        "evidence_total": len(coverage), "evidence_ratio": valid_count / len(coverage),
        "evidence_details": coverage,
        "corrections_handled": handled if planned_corrections else None,
        "corrections_expected": len(planned_corrections) if planned_corrections else None,
        "error_propagated": propagated, "model_mode": session.model.mode, "model_name": session.model.name or None,
        "model_device": getattr(session.model, "device", None), "model_verified": model_verified,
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
    keys = [key for key in reports[0] if key not in {"evidence_details", "failures"}] + ["failures"]
    with (run_dir / "report.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=keys)
        writer.writeheader()
        for report in reports:
            flat = {key: report[key] for key in keys}
            flat["failures"] = " | ".join(report["failures"])
            writer.writerow(flat)
    return run_dir, reports
