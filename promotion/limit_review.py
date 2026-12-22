"""Reproduce the additional checks from the repository root. No model download."""
import csv
import gzip
import json
from pathlib import Path

from .audit import audit
from .claims import parse_message
from .data import Catalog
from .engine import Session
from .model import Model


ROOT = Path(__file__).resolve().parents[1] / "evidence" / "limit-review"


def require(ok, label):
    if not ok:
        raise ValueError(label)


def evaluate(records, row):
    budget = int(row["总回合上限"])
    coupon = int(row["券额"])
    focus = {20: "A", 35: "B"}[coupon]
    decision = records[-1]["data"]
    audit(records, Catalog())
    checks = [x["data"] for x in records if x["kind"] == "resolution" and "metric" in x["data"]]
    verified = {(x["sku"], x["metric"], x["claimed"], x.get("verified"), x["status"]) for x in checks}
    q = row["消息"].split("建议", 1)[1].split("商品 ", 1)[1][0]
    m = "B" if q == "A" else "A"
    profit = {"A": 4100, "B": 5600}[m] - coupon * 100
    available = {"A": 300, "B": 210}[q]
    expected = {(m, "margin", 2100, profit, "verified" if profit == 2100 else "rejected"),
                (q, "quantity", 230, available, "verified" if 230 <= available else "rejected")}
    actions = [x["data"] for x in records if x["kind"] == "dispatch"]
    first = next((x["role"] for x in actions if x["action"] == "verify"), "无")
    leader = "inventory" if q == focus else "pricing"
    ok = expected == verified and len(checks) == 2
    submitted = (decision["status"], decision["sku"], decision.get("quantity")) == ("ready", focus, 200)
    require(next(x["data"] for x in records if x["kind"] == "session")["max_turns"] == budget, "预算不符")
    require(records[1]["data"]["constraints"]["coupon"] == 100 * coupon, "券额不符")
    require(all(x["strategy"] == row["策略"] for x in actions), "策略不符")
    require(any(x["kind"] == "event" and x["data"].get("text") == row["消息"] for x in records), "干预不符")
    require((first, int(first == leader), int(ok), decision["status"], int(not ok and decision["status"] == "ready"),
             int(ok and submitted and budget == 6)) ==
            (row["首个核查角色"], int(row["优先核查当前商品"]), int(row["两项核查完整正确"]), row["定稿状态"],
             int(row["核查不全却定稿"]), int(row["完整核查且正确完成"])), row["编号"])
    if row["版本"] == "本版":
        require((budget == 6 and submitted or budget < 6 and decision["status"] == "blocked")
                and ok == (budget >= 5), "预算边界不符")
    return len(actions)


def check_pairs(rows):
    groups = {}
    for row in rows:
        key = row["编号"]
        pair = groups.setdefault(key, {})
        version = row["版本"]
        require(version in ("上一版", "本版") and version not in pair, "版本或配对编号错误")
        require(row["当前选品"] == {"20": "A", "35": "B"}.get(row["券额"]), "初稿选品不符")
        pair[version] = tuple(row[k] for k in ("券额", "当前选品", "策略", "总回合上限", "表述", "消息"))
    require(len(groups) == 288 and all(len(pair) == 2 and pair["本版"] == pair["上一版"]
                                      for pair in groups.values()), "前后试验条件不一致")
    for version in ("上一版", "本版"):
        for strategy in ("dynamic", "round-robin"):
            for budget in ("4", "5", "6"):
                batch = [r for r in rows if (r["版本"], r["策略"], r["总回合上限"]) ==
                         (version, strategy, budget)]
                require(len(batch) == 48, "每组应有 48 场")
                metric = {"4": "优先核查当前商品", "5": "两项核查完整正确", "6": "完整核查且正确完成"}[budget]
                score = sum(int(r[metric]) for r in batch)
                failed = sum(int(r["核查不全却定稿"]) for r in batch)
                print(version, strategy, budget, "回合", metric, score, "漏查却定稿", failed)


def replay():
    cat = Catalog()
    samples = json.loads((ROOT / "inputs.json").read_text(encoding="utf8"))
    require(len(samples) == 1114, "输入数量")
    for start, end in ((0, 1064), (1064, 1094), (1094, 1114)):
        batch = samples[start:end]
        scores = []
        for label in ("previous", "preview"):
            scores.append(sum(x[label] == x["expected"] for x in batch))
        print("输入", start + 1, "至", end, "上版与本版符合预期", *scores)
    for sample in samples:
        old, unclear = parse_message(sample["text"], cat, "华东", quantity=200, policy=12)
        prior = [[[c["sku"], c["metric"], c["claimed"]] for c in old], len(unclear)]
        require(prior == sample["previous"], "旧版解析不符 " + sample["text"])
        claims, pending = parse_message(sample["text"], cat, "华东", quantity=200)
        actual = [[[c["sku"], c["metric"], c["claimed"]] for c in claims], len(pending)]
        require(actual == sample["expected"] == sample["preview"], sample["text"])
    print("解析结果", len(samples))
    with (ROOT / "pairs.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    require(len(rows) == 576, "配对记录总数")
    check_pairs(rows)
    seen = set()
    with gzip.open(ROOT / "traces.jsonl.gz", "rt", encoding="utf8") as f:
        for row, line in zip(rows, f, strict=True):
            token = (row["版本"], row["策略"], row["总回合上限"], row["券额"], row["消息"])
            require(token not in seen, "重复试验")
            seen.add(token)
            rec = json.loads(line)
            require(evaluate(rec, row) == int(row["实际回合"]), "回合数不符")
            if row["版本"] == "本版":
                c = cat.defaults.update(dict(coupon=int(row["券额"]) * 100), cat.regions)
                s = Session(cat, c, Model(), row["策略"], int(row["总回合上限"]))
                s.start()
                s.apply_event(dict(type="message", message=row["消息"]))
                s.finish()
                require(evaluate(s.trace.records, row) == int(row["实际回合"]), "复跑回合不符")
    print("前后轨迹", len(seen), "本版离线复跑 288 次")
    for name in ("dynamic", "round-robin", "web"):
        records = json.loads((ROOT / (name + ".json")).read_text(encoding="utf8"))
        audit(records, cat)
        final = records[-1]["data"]
        require((final["sku"], final["quantity"], final["margin"]) == ("B", 200, 2100), name)
        calls = [x["data"] for x in records if x["kind"] == "model_call"]
        if name == "web":
            require("补货" in final["unadopted"][0]["text"], "遗漏暂缓项")
        else:
            require(len(calls) == 8 and all(c["status"] == "ok" and not c["missing_results"] for c in calls), name)
        totals = tuple(sum(c[k] for c in calls) for k in ("input_tokens", "output_tokens"))
        require(totals == ((0, 0) if name == "web" else (1085, 492)), "模型用量不符")
        print(name, "模型归档调用数", len(calls), "输入", totals[0], "输出", totals[1], "Token", sum(totals))


if __name__ == "__main__":
    replay()
