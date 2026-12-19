"""Reproduce paired tests of consecutive events and budget exhaustion."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from uuid import uuid4

from .data import Catalog
from .engine import STRATEGIES, Session
from .evaluation import proof_closure
from .model import Model


CASES = {
    "X01": {
        "name": "连续改券、证据不足消息、跑题和改区",
        "budget": 15,
        "events": (
            ("coupon", {"type": "update", "changes": {"coupon": 3500}, "message": "优惠券调整为 35 元。"}),
            ("unknown", {"type": "message", "message": "E 有 999 件。"}),
            ("unrelated", {"type": "message", "message": "午饭吃什么？"}),
            ("region", {"type": "update", "changes": {"region": "华南"}, "message": "活动改到华南，仍需 200 件。"}),
        ),
    },
    "X02": {
        "name": "改券后调度预算耗尽",
        "budget": 3,
        "events": (
            ("coupon", {"type": "update", "changes": {"coupon": 3500}, "message": "优惠券调整为 35 元。"}),
        ),
    },
}


def changed_roles(before, after):
    return sorted(role for role in before.keys() | after.keys() if before.get(role) != after.get(role))


def capture_step(session, name, before, start):
    records = session.trace.records[start:]
    plan = session.artifacts.get("planner")
    dispatch = [row["data"] for row in records if row["kind"] == "dispatch"]
    after = session.current_ids()
    origin_ids = [record["id"] for record in records if record["kind"] == "evidence"]
    resolutions = [
        {"id": row["id"], "source_ids": sorted(
            ref for ref, record in proof_closure(session.trace, row["id"]).items() if record["kind"] == "evidence"
        ), **row["data"]}
        for row in records if row["kind"] == "resolution"
    ]
    return {
        "name": name, "event_id": session.last_event, "constraint_version": session.version,
        "artifacts_before": before, "artifacts_after": after, "changed_roles": changed_roles(before, after),
        "turns": [f"{row['role']}:{row['action']}" for row in dispatch],
        "model_calls": sum(row["kind"] == "model_call" for row in records),
        "evidence_ids": origin_ids, "resolutions": resolutions, "plan": plan.output if plan else None,
    }


def verify(case_id, strategy, session, steps, final):
    checks = []

    def check(name, actual, expected):
        checks.append({"name": name, "actual": actual, "expected": expected, "passed": actual == expected})

    initial = session.draft_artifacts
    coupon = steps["coupon"]
    initial_plan = session.trace.index.get(initial.get("planner"), {}).get("data", {}).get("output", {})
    check("初稿选 A", initial_plan.get("sku"), "A")
    check("改券形成约束 v2", coupon["constraint_version"], 2)
    check("改券只改变定价与策划产物", coupon["changed_roles"], ["planner", "pricing"])

    if case_id == "X02":
        check("预算耗尽后没有递交旧方案", [final["status"], final["sku"], final.get("reason")],
              ["blocked", None, "turn_budget_exhausted"])
        check("旧定价与策划产物已失效", sorted(final["artifact_ids"]), ["inventory"])
        check("用满相同的 3 回合预算", session.turn, 3)
        check("改券后没有新增调度", coupon["turns"], [])
        return checks

    unknown, unrelated, region = (steps[label] for label in ("unknown", "unrelated", "region"))
    coupon_plan = coupon["plan"] or {}
    unknown_plan = unknown["plan"] or {}
    check("改券选 B 且沿用库存", [coupon_plan.get("sku"), coupon_plan.get("quantity"),
                                 coupon["artifacts_after"].get("inventory") == initial.get("inventory")],
          ["B", 200, True])
    expected_first = "pricing:produce" if strategy == "dynamic" else "inventory:no_work"
    check("改券后的首个动作", next(iter(coupon["turns"]), None), expected_first)
    resolution = next(iter(unknown["resolutions"]), {})
    check("缺失库存证据的主张暂缓", [resolution.get(key) for key in ("sku", "claimed", "verified", "status")],
          ["E", 999, None, "pending"])
    check("待核实主张定位至华东库存缺失", resolution.get("source_ids"), ["missing:E:华东"])
    check("库存未知未改变可发布的 B 方案", [unknown_plan.get("sku"), unknown_plan.get("quantity")], ["B", 200])
    off_topic = next(iter(unrelated["resolutions"]), {})
    check("跑题消息保留记录", [off_topic.get("reason"), off_topic.get("status")],
          ["no_supported_claim", "pending"])
    check("跑题消息没有额外调度或改变产物", [unrelated["turns"], unrelated["changed_roles"]], [[], []])
    check("改区时沿用定价并刷新库存与策划", region["changed_roles"], ["inventory", "planner"])
    check("改区后以实际库存阻塞发布",
          [final.get(key) for key in ("status", "sku", "max_known_available", "pending_skus")],
          ["blocked", None, 150, ["E"]])
    check("备选方案明确须经批准", final.get("alternative"),
          {"sku": "B", "quantity": 150, "requires_approval": True})
    closure = proof_closure(session.trace, final.get("judgments", {}).get("selection"))
    check("当前选品结论引用华南库存证据",
          all(ref in closure for ref in ("stock:B:华南", "missing:E:华南")), True)
    check("已过期的华东待核实主张保留在原日志中", resolution.get("id") in session.trace.index, True)
    check("已过期的华东待核实主张退出当前选品依据", resolution.get("id") in closure, False)
    return checks


def run_case(case_id, strategy, catalog, model):
    spec = CASES[case_id]
    session = Session(catalog, catalog.defaults, model, strategy=strategy, max_turns=spec["budget"])
    session.start()
    steps = {}
    for name, event in spec["events"]:
        before, start = session.current_ids(), len(session.trace.records)
        session.apply_event(event)
        steps[name] = capture_step(session, name, before, start)
    session.apply_event({"type": "confirm", "message": "按当前约束结束讨论。"})
    final = session.finish()
    checks = verify(case_id, strategy, session, steps, final)
    metrics = session.metrics()
    report = {
        "case": case_id, "strategy": strategy, "run_id": session.trace.run_id, "budget": spec["budget"],
        "final_record": session.final_id, "final_status": final["status"],
        "finish_reason": final["finish_reason"], "passed": all(row["passed"] for row in checks),
        "model_verified": None if model.mode == "offline" else (
            metrics["model_calls"] == metrics["role_actions"]
            and not metrics["failed_model_calls"] and metrics["total_tokens"] is not None),
        "checks": checks,
        "steps": list(steps.values()),
        **metrics,
    }
    return session, report


def main(argv=None):
    parser = argparse.ArgumentParser(description="复跑连续条件变化、未知证据、跑题和结束预算的配对验证")
    model_args = parser.add_mutually_exclusive_group()
    model_args.add_argument("--offline", action="store_true")
    model_args.add_argument("--local-model", type=Path)
    parser.add_argument("--out", type=Path, default=Path("runs/boundary"))
    args = parser.parse_args(argv)
    try:
        model = Model.from_env(args.offline, args.local_model)
        catalog = Catalog()
        run_dir = args.out / f"boundary-{uuid4().hex[:12]}"
        run_dir.mkdir(parents=True, exist_ok=False)
        reports = []
        print(f"运行目录 {run_dir.as_posix()}", flush=True)
        for case_id in CASES:
            for strategy in STRATEGIES:
                session, report = run_case(case_id, strategy, catalog, model)
                path = session.trace.write(run_dir / "traces")
                reports.append({**report, "trace": path.relative_to(run_dir).as_posix()})
                print(f"{case_id} {strategy} 通过={report['passed']} "
                      f"回合={report['turns']} 调用={report['model_calls']} Token={report['total_tokens']}", flush=True)
        document = {
            "time": datetime.now(timezone.utc).isoformat(), "dataset": catalog.dataset,
            "model": model.name or None, "model_mode": model.mode,
            "model_device": getattr(model, "device", None),
            "cases": CASES, "reports": reports,
        }
        (run_dir / "report.json").write_text(json.dumps(document, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
        return int(any(not item["passed"] or item["model_verified"] is False for item in reports))
    except (ValueError, OSError) as error:
        parser.exit(1, f"补充实验失败：{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
