"""Rebuild portfolio decisions from source data and saved model replies."""

import argparse
import json
from pathlib import Path

from .data import Catalog, read_json, same_value
from .model import Model
from .portfolio import PREFERENCE_VERSION, evaluate

# Both archived corpora predate versioned preference policies.
ARCHIVE_VERSION = 0

EVIDENCE = Path(__file__).resolve().parents[1] / "evidence" / "portfolio"


class Recorded:
    mode = "local-llm"

    def __init__(self, d):
        self.d = d
        self.name = d["request"]["model"]
        self.used = False

    def request(self, payload):
        if not same_value(payload, self.d["request"]) or self.used:
            raise ValueError("归档请求与现场构造的输入不同。")
        self.used = True
        return dict(
            choices=[dict(message=dict(content=self.d["reply"]))],
            usage=dict(
                prompt_tokens=self.d["input_tokens"], completion_tokens=self.d["output_tokens"]
            ),
        )


def check(condition, label):
    if not condition:
        raise ValueError(f"实验记录不符，{label}")


def campaign(cat):
    tests = [
        ("P1", {}, 400, 1066000),
        ("P2", dict(budget=899999), 400, 1065500),
        ("P3", dict(budget=799999), 399, None),
        ("P4", dict(held_sku="B", hold=32), 400, 1066000),
        # Two non-B items cover at most 130+120. At 384 pieces at
        # least 134 B vouchers would cost 9020 yuan in total.
        ("P5", dict(region="华南"), 383, None),
        ("P6", dict(slots=1), 300, None),
    ]
    for label, inputs, limit, profit in tests:
        r = evaluate(cat, Model(), inputs)
        check(r["maximum"] == limit, label)
        check(r["options"].get("profit", {}).get("profit") == profit, label)
        check((r["status"] == "blocked") == (profit is None), label)
        if label == "P3":
            check(r["adjustments"][0]["increase"] == 1, label)
        if label == "P6":
            check(r["adjustments"][0]["slots"] == 2, label)
        if label == "P4":
            check(r["price_issues"] and r["stock_issues"], label)
        if label == "P1":
            check(
                r["single"] is None
                and r["options"]["balance"]["peak"] == 145
                and r["options"]["saving"]["spend"] == 800000,
                label,
            )
        yield label, r


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--local-model", type=Path)
    cli.add_argument("--out", type=Path)
    args = cli.parse_args()
    if args.local_model and not args.out:
        cli.error("重新推理时请指定新的 --out 路径。")
    cat = Catalog()
    for label, result in campaign(cat):
        check(same_value(result, read_json(EVIDENCE / (label + ".json"))), label)
        print(
            label,
            result["status"],
            result["maximum"],
            result["options"].get("profit", {}).get("units"),
        )
    if args.local_model:
        from .local_model import LocalModel

        m = LocalModel(args.local_model)
        args.out.mkdir(exist_ok=False, parents=True)
    else:
        m = None
    for filename, label in [("preferences.json", "基础偏好"), ("contrast.json", "边界表达")]:
        print(label)
        replay(cat, args, m, filename, label)


def replay(cat, args, m, filename, label):
    cases = read_json(EVIDENCE / filename)
    check(len(cases) == 20, "偏好样本数")
    ok = raw_ok = rules_ok = tokens = 0
    version = PREFERENCE_VERSION if args.local_model else ARCHIVE_VERSION
    for i, case in enumerate(cases):
        expected, question, d = case["expected"], case["text"], case["decision"]
        model = m if args.local_model else Recorded(d)
        result = evaluate(cat, model, dict(preference=question), preference_version=version)
        current = result["decision"]
        if not args.local_model:
            check(model.used and same_value(d, current), f"{label}第 {i + 1} 条判断")
            check(same_value(result["stress"], case["stress"]), f"{label}第 {i + 1} 条复核")
        else:
            (args.out / f"{label}-{i:02}.json").write_text(
                json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8"
            )
        ok += current["goal"] == expected
        raw_ok += (
            current.get("reply", "").strip()
            == {"saving": "省钱", "profit": "利润", "balance": "分散", None: "未知"}[expected]
        )
        rules_ok += (
            evaluate(cat, Model(), dict(preference=question), preference_version=version)["decision"]["goal"] == expected
        )
        tokens += current["input_tokens"] + current["output_tokens"]
        print(i + 1, question, expected, current["goal"], current["route"])
    print(
        "模型重新推理" if args.local_model else "归档回放",
        "严格标签",
        raw_ok,
        "仅规则",
        rules_ok,
        "组合判断",
        ok,
        "共",
        len(cases),
        "Token",
        tokens,
    )


if __name__ == "__main__":
    main()
