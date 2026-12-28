"""End-to-end check of a mixed group message, with only catalog IDs changed."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from promotion.audit import replay_chat
from promotion.data import FIXTURES, Catalog, read_json, same_value
from promotion.engine import Session, trace_metrics
from promotion.grounding import assess_explanations
from promotion.model import Model
from promotion.scenarios import update
from promotion.trace import read_trace

MESSAGE = "P00002有210件，活动可以卖211件，单件利润20.99元。P00005有0件。"
EXPECTED = [
    ("P00002", "stock", 210, 210, "verified"),
    ("P00002", "quantity", 211, 210, "rejected"),
    ("P00002", "margin", 2099, 2100, "rejected"),
    ("P00005", "stock", 0, None, "pending"),
]


def numbered_catalog():
    data = read_json(FIXTURES / "catalog.json")
    data["dataset"] = "SIM-001-N"
    ids = {s: f"P{i:05d}" for i, s in enumerate("ABCDE", 1)}
    for row in data["products"] + data["stock"]:
        row["sku"] = ids[row["sku"]]
    data["rules"]["priority"] = [ids[k] for k in data["rules"]["priority"]]
    return data


def capture(weights):
    from promotion.local_model import LocalModel

    class Recorded(LocalModel):
        def request(self, payload):
            reply = super().request(payload)
            self.samples.append({"payload": payload, "reply": reply})
            return reply

    model = Recorded(weights)
    model.samples = []
    return model


def run(out, model, baseline=False, *, legacy_priority=False):
    out.mkdir(parents=True, exist_ok=False)
    path = out / "catalog.json"
    path.write_text(
        json.dumps(numbered_catalog(), ensure_ascii=False, indent=2), encoding="utf8"
    )
    cat = Catalog(path)
    s = Session(cat, cat.defaults, model, "dynamic", max_turns=12, legacy_priority=legacy_priority)
    s.start()
    s.apply_event(update(coupon=3500))
    s.apply_event({"type": "message", "message": MESSAGE})
    s.finish()
    s.trace.write(out)
    if hasattr(model, "samples"):
        with (out / "responses.jsonl").open("x", encoding="utf8") as log:
            for row in model.samples:
                print(json.dumps(row, ensure_ascii=False), file=log)
    return inspect(out, baseline, verbose=not getattr(model, "replaying", False))


def require(value, subject):
    if not value:
        raise ValueError(f"混合消息核验失败，{subject}")


def replay_responses(folder):
    """Run every saved response through today's application and match the trace."""
    from promotion.data import unique_fields

    class Replay(Model):
        device = "cpu"
        replaying = True

        @property
        def mode(self):
            return "local-llm"

        def request(self, payload):
            require(bool(queue), "回复不足")
            row = queue.pop(0)
            require(same_value(payload, row["payload"]), "输入与归档不符")
            return row["reply"]

    queue = [
        json.loads(line, object_pairs_hook=unique_fields)
        for line in (folder / "responses.jsonl").read_text(encoding="utf8").splitlines()
    ]
    # Support exactly the two published price prompts. The request including
    # every other message, setting and fact must still match in full.
    from promotion.local_model import LocalModel

    require(len(queue) == 8, "应有八条模型回复")
    if (
        queue[1]["payload"]["messages"][0]["content"]
        == LocalModel.numbered_price_instruction
    ):
        Replay.numbered_price_instruction = LocalModel.numbered_price_instruction
    (original,) = folder.glob("*/trace.jsonl")
    expected = read_trace(original)
    with TemporaryDirectory() as name:
        dst = Path(name) / "check"
        result = run(dst, Replay(name="qwen2.5-0.5b-instruct"), legacy_priority=True)
        (trace,) = dst.glob("*/trace.jsonl")
        actual = read_trace(trace)
        require(not queue, "归档存在未使用的响应")
        require(actual.keys() == expected.keys(), "回放记录数量或编号不符")
        for key, item in actual.items():
            if item["kind"] == "session":
                item["data"]["run_id"] = expected[key]["data"]["run_id"]
            require(same_value(item, expected[key]), f"{key} 与原记录不符")
    return result


def inspect(folder, baseline=False, *, verbose=True):
    path = folder / "catalog.json"
    require(same_value(read_json(path), numbered_catalog()), "商品快照变化")
    (trace,) = folder.glob("*/trace.jsonl")
    index = read_trace(trace)
    records = list(index.values())
    state = replay_chat(records, Catalog(path), finished=True)
    meta = state["session"]
    require(
        meta["max_turns"] == 12
        and meta["strategy"] == "dynamic"
        and meta["run_id"] == trace.parent.name,
        "策略或预算",
    )
    events = [t for t in records if t["kind"] == "event"]
    require(
        [e["data"]["type"] for e in events] == ["initial", "update", "message"]
        and events[1]["data"]["changes"] == {"coupon": 3500}
        and events[2]["data"]["text"] == MESSAGE,
        "干预顺序或消息",
    )
    plans = [
        t["data"]["output"]["sku"]
        for t in records
        if t["kind"] == "artifact" and t["data"]["role"] == "planner"
    ]
    final = state["output"]
    require(
        plans[:2] == ["P00001", "P00002"]
        and [final[k] for k in ("status", "sku", "quantity", "available", "margin")]
        == ["ready", "P00002", 200, 210, 2100],
        "选品、库存、限量或利润",
    )
    actual = [t for t in records if t["kind"] == "resolution"]
    keys = ("sku", "metric", "claimed", "verified", "status")
    unresolved = [
        t for t in actual if t["data"].get("reason") == "clarification_required"
    ]
    actual = [t for t in actual if t not in unresolved]
    require(len(unresolved) == int(baseline), "未识别片段数量与对照条件不符")
    if baseline:
        require(
            [v["text"] for v in unresolved[0]["data"]["clauses"]]
            == ["P00002有210件", "活动可以卖211件", "单件利润20.99元", "P00005有0件"],
            "原始澄清记录不符",
        )
    values = [tuple(t["data"][k] for k in keys) for t in actual]
    if baseline:
        require(not actual, "基线实际产生了核验，不能沿用旧结论")
    else:
        require(sorted(values) == sorted(EXPECTED), "核验种类、数值或结论不符")
        correction = index[final["judgments"]["correction"]]
        require(
            set(correction["refs"]) == {t["id"] for t in actual},
            "终稿未引用全部核验依据",
        )
        for t in actual:
            d = t["data"]
            proof = index[d["proof"]]
            source = (
                "product:" + d["sku"]
                if d["metric"] == "margin"
                else ("missing:" if d["verified"] is None else "stock:")
                + d["sku"]
                + ":华东"
            )
            require(d["event"] == events[-1]["id"] and source in proof["refs"], source)
    stats = trace_metrics(records)
    quality = assess_explanations(records, meta["model_mode"])
    if not verbose:
        return quality, stats
    print(
        "群聊",
        meta["model_mode"],
        "入选",
        final["sku"],
        "限量",
        final["quantity"],
        "核验",
        len(actual),
        "/ 4",
    )
    for sku, metric, said, n, status in values:

        def unit(v, metric=metric):
            return (
                "无库存记录"
                if v is None
                else (f"{v / 100:.2f}元" if metric == "margin" else f"{v}件")
            )

        print(
            sku,
            {"margin": "利润", "quantity": "限量", "stock": "可售"}[metric],
            unit(said),
            "依据",
            unit(n),
            {"verified": "成立", "rejected": "拒绝", "pending": "待核实"}[status],
        )
    if meta["model_mode"] != "offline":
        print(
            "说明完整",
            quality["complete_model_calls"],
            "/",
            stats["model_calls"],
            "Token",
            stats["total_tokens"],
        )
    return quality, stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="复核一次同时含真值、误差和缺失数据的促销群聊"
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--out", type=Path, help="新建一次独立实验")
    source.add_argument("--inspect", type=Path, help="复核已保存的会话目录")
    parser.add_argument("--local-model", type=Path)
    parser.add_argument(
        "--baseline", action="store_true", help="只能在原版 32b3830 中使用"
    )
    args = parser.parse_args()
    if args.inspect:
        if args.local_model:
            parser.error("回放时不需要模型目录")
        inspect(args.inspect, args.baseline)
    else:
        run(
            args.out,
            capture(args.local_model) if args.local_model else Model(),
            args.baseline,
        )
