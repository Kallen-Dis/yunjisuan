"""Matched 12-turn control. Stored evidence is replayed without model weights."""
import argparse
from dataclasses import asdict
import hashlib
from pathlib import Path

from promotion.audit import replay_chat
from promotion.data import Catalog, read_json, same_value
from promotion.engine import trace_metrics
from promotion.grounding import assess_explanations
from promotion.scenarios import message, update
from promotion.trace import read_trace
from .factor import TrialSession, check, dump, Replay
from .mixed import capture
from .scale import verify

ROOT = Path(__file__).resolve().parents[1] / "evidence" / "paired"
MODES = ("rotation-history", "dynamic-history")
DESIGN = {
    "budget": 12, "modes": list(MODES), "dataset": "SIM-001",
    "judgments": "每个策划产物的每条关键判断，以及每条群聊处置。核查全部源头及处理记录。",
    "cases": {
        "N01": dict(events=[dict(type="confirm", message="确认当前条件")], sequence="AA", checks=[]),
        "N02": dict(events=[message("待核实：\n华东仓：\nA有500件，活动可以卖400件。"),
                            update(coupon=3500), update(coupon=2000, min_margin=2200)],
                    sequence="AABB", checks=[["clarification_required", "pending"]]),
        "N03": dict(events=[message("A有500件，活动可以卖400件。E有0件。B单件利润21元。"),
                            update(region="华南"), update(region="华东")], sequence="AA-A",
                    checks=[["A", "stock", 500, 300, "rejected"], ["A", "quantity", 400, 300, "rejected"],
                            ["E", "stock", 0, None, "pending"], ["B", "margin", 2100, 3600, "rejected"]]),
        "N04": dict(events=[update(coupon=3500), update(quantity=301, coupon=5000, min_margin=2200),
                            update(quantity=210, coupon=2000)], sequence="AB-B", checks=[]),
    },
}


def run(case_id, strategy, model, *, legacy_notes=False, legacy_priority=False):
    case = DESIGN["cases"][case_id]
    cat = Catalog()
    raw = read_json(cat.path)
    wanted = asdict(cat.defaults)
    s = TrialSession(cat, cat.defaults, model, strategy, DESIGN["budget"],
                     legacy_notes=legacy_notes, legacy_priority=legacy_priority)
    s.start()
    def inspect():
        output = s.artifacts["planner"].output
        verify(output, raw, wanted)
        return output["sku"] or "-"
    sequence = inspect()
    for i, event in enumerate(case["events"]):
        old = s.turn
        if event["type"] == "update":
            info = s.preview_update(event["changes"])
            wanted.update(event["changes"])
        elif event["type"] == "message":
            info = s.preview_message(event)
        else:
            info = dict(turns=0, fits=True)
        check(info["fits"], f"{case_id} 预算不够")
        s.apply_event(event)
        check(s.turn-old == info["turns"], "预估与执行不同")
        sequence += inspect()
        if case_id == "N02" and i == 0:
            check(s.turn == 3 and s.current_ids() == s.draft_artifacts, "待确认消息导致重排")
        if case_id == "N04" and i == 1:
            check(s.artifacts["planner"].output["status"] == "blocked", "不可行的初始要求未被拦截")
    final = s.finish()
    verify(final, raw, wanted)
    rows = s.trace.records
    replay_chat(rows, cat, finished=True)
    check(case["sequence"] == sequence, f"{case_id}: {sequence}")
    actual = []
    proofs = []
    for rec in rows:
        data = rec["data"]
        if rec["kind"] == "artifact" and data["role"] == "planner":
            for field, rid in data["output"]["judgments"].items():
                related = s.trace.walk(rid)
                sources = [a["id"] for a in related if a["kind"] == "evidence" and a["id"] != "rules"]
                check(sources and s.trace.index[rid]["kind"] == "judgment", f"缺少来源 {field}")
                proofs.append(rid)
        elif rec["kind"] == "resolution":
            proofs.append(rec["id"])
            check(s.trace.index[rec["refs"][0]]["kind"] == "event", "处置缺少原始消息")
            if "sku" in data:
                check(data["proof"] in rec["refs"], "复核未引用核查记录")
                actual.append([data[k] for k in ("sku", "metric", "claimed", "verified", "status")])
            else:
                check(len(data["clauses"]) == 2, "待核实范围不完整")
                actual.append([data["reason"], data["status"]])
    check(same_value(sorted(actual), sorted(case["checks"])), "群聊处置不一致")
    if case_id == "N03":
        check(final["quantity"] == 200 and final["available"] == 300 and "E" in final["pending_skus"],
              "错误主张进入终稿")
    metrics = dict(case=case_id, strategy=strategy, sequence=sequence, checks=actual,
                   judgments=proofs, final=s.final_id, **trace_metrics(rows), **assess_explanations(rows, model.mode))
    return s.trace, metrics


def configure_control(model, keyed):
    # N01–N04 vary only the price table. Keep the original text explanation
    # for individual claims, including N03's verification of B's margin.
    model.keyed_prices = keyed
    model.separate_area = True
    model.single_margin_instruction = None


def collect(folder, weights, keyed=False):
    folder.mkdir(parents=True, exist_ok=False)
    dump(folder / "design.json", dict(DESIGN, keyed_prices=True) if keyed else DESIGN)
    model = capture(weights)
    configure_control(model, keyed)
    for i, key in enumerate(DESIGN["cases"]):
        for mode in MODES[::(-1 if i % 2 else 1)]:
            print("开始", key, mode, flush=True)
            model.samples.clear()
            trace, stats = run(key, mode, model)
            dest = folder / key / mode
            trace.write(dest)
            dump(dest / "metrics.json", stats)
            dump(dest / "requests.json", model.samples)
            print(key, mode, stats["turns"], stats["complete_model_calls"], stats["model_calls"], flush=True)
    dump(folder / "records.json", digests(folder))
    review(folder)


def digests(folder):
    # Keep repository checkouts portable while detecting changes to raw replies,
    # including replies rejected by the business validator.
    return {f.relative_to(folder).as_posix(): hashlib.sha256(
        f.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        for f in sorted(folder.rglob("*")) if f.is_file() and f.suffix in (".json", ".jsonl")
        and f != folder / "records.json"}


def review(folder=ROOT):
    check(same_value(digests(folder), read_json(folder / "records.json")), "配对实验记录清单不符")
    design = read_json(folder / "design.json")
    keyed = design.get("keyed_prices", False)
    check(same_value(design, dict(DESIGN, keyed_prices=True) if keyed else DESIGN), "预设变动")
    ids, settings = set(), set()
    for key in DESIGN["cases"]:
        for mode in MODES:
            dest = folder / key / mode
            (path,) = dest.glob("*/trace.jsonl")
            saved = read_trace(path)
            meta = replay_chat(list(saved.values()), Catalog(), finished=True)["session"]
            check(meta["run_id"] == path.parent.name and meta["run_id"] not in ids, "会话标识错误")
            ids.add(meta["run_id"])
            check(meta["model_mode"] == "local-llm" and meta["strategy"] == mode
                  and meta["dataset"] == DESIGN["dataset"], "策略、模型或数据来源不符")
            settings.add((meta["model_name"], meta["model_device"]))
            model = Replay(name=meta["model_name"])
            model.separate_area = True
            model.keyed_prices = keyed
            model.device = meta["model_device"]
            model.calls = read_json(dest / "requests.json")
            # Reproduce the format recorded by this run, including historical omissions.
            legacy = not any("decision_notes" in row["data"] for row in saved.values())
            omitted = any(r["kind"] == "dispatch" and r["data"]["reason"] == "unverified_claim"
                          and list(r["data"]["ready_actions"].values()).count("verify") == 2
                          and "check_priority" not in r["data"] for r in saved.values())
            trace, stats = run(key, mode, model, legacy_notes=legacy, legacy_priority=omitted)
            for rec in trace.records:
                if rec["kind"] == "session":
                    rec["data"]["run_id"] = meta["run_id"]
            check(not model.calls and same_value(trace.records, list(saved.values())), "回放不一致")
            check(same_value(stats, read_json(dest / "metrics.json")), "统计与回放不一致")
            print(key, mode, stats["sequence"], "关键判断与处置",len(stats["judgments"]),
                  "回合", stats["turns"], "说明完整", stats["complete_model_calls"], "/", stats["model_calls"],
                  "Token", stats["total_tokens"])
    check(len(settings) == 1, "模型配置不同")
    return ids, settings


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--local-model", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--keyed-prices", action="store_true")
    a = p.parse_args()
    if a.local_model:
        if a.out is None or a.out.exists():
            p.error("指定未使用的 --out 目录")
        collect(a.out, a.local_model, a.keyed_prices)
    elif a.out or a.keyed_prices:
        review(a.out or ROOT.with_name("paired-prices"))
    else:
        other = ROOT.with_name("paired-prices")
        check("keyed_prices" not in read_json(ROOT / "design.json")
              and read_json(other / "design.json").get("keyed_prices") is True, "对照配置不符")
        ids, settings = review(ROOT)
        new_ids, new_settings = review(other)
        check(not ids.intersection(new_ids) and settings == new_settings, "两组运行重复或模型不一致")
