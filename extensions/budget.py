"""Reproduce the limited-turn case or audit the three archived runs offline."""

import argparse
import json
from pathlib import Path

from promotion.audit import replay_chat
from promotion.claims import parse_message
from promotion.data import Catalog, read_json, same_value, unique_fields
from promotion.engine import Session, trace_metrics
from promotion.grounding import assess_explanations
from promotion.local_model import LocalModel
from promotion.model import Model
from promotion.scenarios import message, update
from promotion.trace import read_trace

from .mixed import capture, numbered_catalog

ROOT = Path(__file__).resolve().parents[1] / "evidence/expanded/budget"
STRATEGIES = ("dynamic", "round-robin")


def spec(strategy):
    return {
        "strategy": strategy,
        "budget": 6,
        "expected": "P00002",
        "coupon": 3500,
        "text": "以下数据待确认，P00001有500件，限量400件",
    }


def check(ok, note):
    if not ok:
        raise ValueError(f"六回合对照核验失败，{note}")


class PriorSession(Session):
    """Only for replaying the earlier archived parser. Never used by a live run."""

    def parse_event(self, event):
        if event["type"] == "message":
            return parse_message(
                event["message"], self.catalog, self.constraints.region, policy=1
            )
        return super().parse_event(event)


def execute(catalog, model, config, *, prior=False, legacy_notes=False):
    cls = PriorSession if prior else Session
    s = cls(
        catalog, catalog.defaults, model, config["strategy"], max_turns=config["budget"],
        legacy_notes=legacy_notes
    )
    s.start()
    start = s.turn
    note = message(config["text"])
    forecast = s.preview_message(note)["turns"]
    s.apply_event(note)
    used = s.turn - start
    check(forecast == used, "消息回合预估")
    fits = s.preview_update({"coupon": config["coupon"]})["fits"]
    if fits:
        s.apply_event(update(coupon=config["coupon"]))
    plan = s.finish()
    records = s.trace.records
    replay_chat(records, catalog, finished=True)
    success = (
        used == 0
        and fits
        and plan["sku"] == config["expected"]
        and plan["quantity"] == 200
        and plan["margin"] == 2100
    )
    return s.trace, {
        "strategy": config["strategy"],
        "turns_for_unconfirmed": used,
        "coupon_applied": fits,
        "sku": plan["sku"],
        "success": success,
        **trace_metrics(records),
        **assess_explanations(records, model.mode),
    }


def verify_case(folder, strategy, stage):
    directory = folder / strategy
    config = read_json(directory / "input.json")
    check(same_value(config, spec(strategy)), "输入或通过条件发生变化")
    path = folder / "catalog.json"
    check(same_value(read_json(path), numbered_catalog()), "商品数据变化")
    cat = Catalog(path)
    (trace,) = directory.glob("*/trace.jsonl")
    expected = read_trace(trace)
    state = replay_chat(list(expected.values()), cat, finished=True)
    session = state["session"]
    check(
        session["run_id"] == trace.parent.name and session["model_mode"] == "local-llm",
        "会话来源",
    )
    calls = [
        json.loads(s, object_pairs_hook=unique_fields)
        for s in (directory / "calls.jsonl").read_text(encoding="utf8").splitlines()
    ]

    class Replay(Model):
        device = session["model_device"]
        numbered_price_instruction = (
            LocalModel.numbered_price_instruction
            if stage == "final"
            else Model.numbered_price_instruction
        )

        @property
        def mode(self):
            return "local-llm"

        def request(self, payload):
            check(bool(calls), "缺少模型回复")
            row = calls.pop(0)
            check(same_value(payload, row["payload"]), "请求与存档不一致")
            return row["reply"]

    run, stats = execute(
        cat, Replay(name="qwen2.5-0.5b-instruct"), config, prior=stage == "before",
        legacy_notes=not any("decision_notes" in row["data"] for row in expected.values()),
    )
    check(not calls and run.index.keys() == expected.keys(), "回复数或记录编号")
    for key, row in run.index.items():
        if row["kind"] == "session":
            row["data"]["run_id"] = session["run_id"]
        check(same_value(row, expected[key]), key)
    check(same_value(stats, read_json(directory / "metrics.json")), "汇总与记录不一致")
    check(stats["success"] == (stage != "before"), "业务结果变化")
    check(stats["model_verified"] == (stage != "after"), "模型完整性变化")
    return stats


def verify(root=ROOT):
    for stage in ("before", "after", "final"):
        for strategy in STRATEGIES:
            stats = verify_case(root / stage, strategy, stage)
            print(
                stage,
                strategy,
                "待确认消息占用",
                stats["turns_for_unconfirmed"],
                "改券",
                stats["coupon_applied"],
                "选品",
                stats["sku"],
                "回合",
                stats["turns"],
                "模型说明",
                stats["complete_model_calls"],
                "/",
                stats["model_calls"],
                "Token",
                stats["total_tokens"],
            )


def run(weights, folder):
    model = capture(weights)
    folder.mkdir(parents=True, exist_ok=False)
    path = folder / "catalog.json"
    path.write_text(json.dumps(numbered_catalog(), ensure_ascii=False), encoding="utf8")
    for strategy in STRATEGIES:
        out = folder / strategy
        out.mkdir()
        config = spec(strategy)
        (out / "input.json").write_text(
            json.dumps(config, ensure_ascii=False, indent=2), encoding="utf8"
        )
        model.samples.clear()
        trace, stats = execute(Catalog(path), model, config)
        trace.write(out)
        with (out / "calls.jsonl").open("x", encoding="utf8") as log:
            for sample in model.samples:
                print(json.dumps(sample, ensure_ascii=False), file=log)
        (out / "metrics.json").write_text(
            json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf8"
        )
        print(stats)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="六回合对照实验，默认只复核现有记录")
    parser.add_argument("--local-model", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if bool(args.local_model) != bool(args.out):
        parser.error("重新实测请同时指定模型和新的输出目录")
    if args.out:
        run(args.local_model, args.out)
    else:
        verify()
