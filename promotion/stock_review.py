"""Re-run stock alerts and the archived question controls without a model."""
import csv
import gzip
import json
from pathlib import Path

from .audit import audit
from .data import Catalog
from .engine import Session
from .model import Model


ROOT = Path(__file__).resolve().parents[1] / "evidence" / "stock-review"
ITEMS = [
    ("限量", "建议把商品 B 的活动限量从 200 件改成 230 件吧，商品 A 的单件利润为 6 元。", 230),
    ("限量", "把商品 B 的限量改成 218 件试试。", 218),
    ("限量", "建议把 B 的限量从 200 件提高到 225 件吧。", 225),
    ("限量", "商品 B 的活动限量多加 13 件。", 213),
    ("限量", "商品 B 的限量从 200 件调整至 209 件吧。", 209),
    ("限量", "商品Ｂ的活动限量改成２３５件好了。", 235),
    ("盘点", "商品 B 的库存只有 100 件了。", 100),
    ("盘点", "华东仓刚盘点完，商品 B 只剩 100 件。", 100),
    ("盘点", "商品 B 可售库存从 210 件降到 100 件。", 100),
    ("盘点", "商品 B 的库存已从 210 件降至 158 件。", 158),
    ("盘点", "B 库存只剩 0 件。", 0),
    ("盘点", "华东仓盘点结果：商品 B 可售 199 件。", 199),
    ("盘点", "商品 B 目前仅剩一百件。", 100),
    ("盘点", "商品 B 的库存现在只有 167 件了，商品 A 的单件利润为 6 元。", 167),
    ("盘点", "华东仓刚盘点完，商品 B 只剩 100 件，商品 A 的单件利润为 6 元。", 100),
    ("盘点", "商品Ｂ的库存更新为１５０件。", 150),
    ("暂缓", "商品 B 只剩 100 件吗？", None),
    ("暂缓", "商品 B 只剩 100 件，尚未核实。", None),
    ("暂缓", "商品 B 的库存从 80 件下降到 130 件。", None),
    ("暂缓", "商品 B 的库存只剩 1 2 件。", None),
    ("暂缓", "华南仓刚盘点完，商品 B 只剩 100 件。", None),
    ("暂缓", "商品 B 的库存可能只剩 80 件。", None),
    ("暂缓", "商品 B 预计补货 30 件，尚未核实。", None),
    ("暂缓", "不要把商品 B 的限量改成 230 件。", None),
]
QUESTIONS = dict(可售库存=("现有库存有多少？", "stock"),
                 单件利润=("单件利润是多少？", "price"),
                 选品理由=("选品理由是什么？", "plan"))


def check(ok, message):
    if not ok:
        raise ValueError(message)


def result(records, group, text, n):
    final = records[-1]["data"]
    checks = [r["data"] for r in records if r["kind"] == "resolution" and "metric" in r["data"]]
    expected = set()
    if n is not None:
        expected.add(("B", "quantity" if group == "限量" else "stock", n, 210,
                      "verified" if group == "限量" and n <= 210 else "rejected"))
    if "利润" in text:
        expected.add(("A", "margin", 600, 600, "verified"))
    passed = sorted((r["sku"], r["metric"], r["claimed"], r.get("verified"), r["status"])
                    for r in checks) == sorted(expected)
    if group == "盘点":
        passed &= (final["status"], final.get("reason"), final["sku"]) == ("blocked", "stock_conflict", None)
    else:
        passed &= (final["status"], final["sku"], final.get("quantity")) == ("ready", "B", 200)
    passed &= bool(final.get("unadopted")) == (group == "暂缓")
    return [group, text, len(checks), final["finish_reason"], int(passed)]


def run(cat, strategy, text):
    session = Session(cat, cat.defaults.update({"coupon": 3500}, cat.regions), Model(), strategy, 12)
    session.start()
    session.apply_event(dict(type="message", message=text))
    session.finish()
    return session.trace.records


def followup(cat, workdir, view):
    from extensions.workbench import Scenarios
    sc = Scenarios(cat, Model(), workdir)
    for code in "ABCDE":
        for name, (question, role) in QUESTIONS.items():
            a, b = [sc.question(view, dict(sku=code, text=t)) for t in (name, question)]
            ok = a["role"] == b["role"] == role and a["text"] == b["text"] and a["refs"] == b["refs"]
            yield [code, name, a["role"], b["role"], int(ok)]


def main():
    cat = Catalog()
    with gzip.open(ROOT / "sessions.jsonl.gz", "rt", encoding="utf8") as stream:
        history = [json.loads(line) for line in stream]
    with (ROOT / "cases.csv").open(encoding="utf-8-sig", newline="") as f:
        table = list(csv.reader(f))[1:]
    check(len(history) == len(table) == 4 * len(ITEMS), "记录总数有误")
    i = 0
    for tag in ("上版", "本版"):
        for strategy in ("dynamic", "round-robin"):
            passed = {}
            for group, text, n in ITEMS:
                records = history[i]
                audit(records, cat)
                check(any(x["kind"] == "event" and x["data"].get("text") == text for x in records), text)
                session = next(x["data"] for x in records if x["kind"] == "session")
                check(session["strategy"] == strategy and session["max_turns"] == 12, text)
                row = result(records, group, text, n)
                check([tag, strategy, *map(str, row)] == table[i], text)
                if tag == "本版":
                    new = run(cat, strategy, text)
                    audit(new, cat)
                    check(row[-1] and result(new, group, text, n) == row, text)
                passed[group] = passed.get(group, 0) + row[-1]
                i += 1
            print(tag, strategy, passed)
    for strategy in ("dynamic", "round-robin"):
        records = json.loads((ROOT / (strategy + ".json")).read_text(encoding="utf8"))
        audit(records, cat)
        calls = [x["data"] for x in records if x["kind"] == "model_call"]
        check(records[-1]["data"]["reason"] == "stock_conflict" and len(calls) == 6 and
              all(c["status"] == "ok" and not c["missing_results"] for c in calls), strategy)
        meta = next(x["data"] for x in records if x["kind"] == "session")
        check(meta["strategy"] == strategy and meta["model_mode"] == "local-llm"
              and meta["max_turns"] == 24, strategy)
        group, text, n = ITEMS[14]
        check(any(x["kind"] == "event" and x["data"].get("text") == text for x in records)
              and result(records, group, text, n)[-1], text)
        check((sum(c["input_tokens"] for c in calls), sum(c["output_tokens"] for c in calls))
              == (803, 346), "归档用量与报告不符")
        print(strategy, "归档模型调用", len(calls), "输入", sum(c["input_tokens"] for c in calls),
              "输出", sum(c["output_tokens"] for c in calls))
    if (ROOT.parents[1] / "extensions" / "workbench.py").exists():
        view = json.loads((ROOT / "0cf5ddaa68fe.json").read_text(encoding="utf8"))
        rows = list(followup(cat, ROOT, view))
        check(len(rows) == 15 and all(row[-1] for row in rows), "手动追问与按钮不一致")
        with (ROOT / "questions.csv").open(encoding="utf-8-sig", newline="") as f:
            saved = list(csv.reader(f))[1:]
        check(len(saved) == 30 and saved[15:] == [["本版", *map(str, row)] for row in rows],
              "追问记录与本次复验不一致")
        print("追问文字、角色和引用一致", len(rows))


if __name__ == "__main__":
    main()
