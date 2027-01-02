"""Read-only stock refresh drill. Every revision gets a separate, auditable session."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import tempfile

from promotion.audit import replay_chat
from promotion.data import Catalog, FIXTURES, read_json, same_value
from promotion.engine import Session
from promotion.model import Model
from promotion.scenarios import message, update
from promotion.trace import read_trace

ROOT = Path(__file__).resolve().parents[1] / "evidence" / "refresh"
MODES = ("dynamic", "round-robin")
# The same B figure from the draft is quoted after each later inventory snapshot.
STEPS = [
    ("base", 0, 210, "B", None, None),
    ("reserve-ten", 10, 200, "B", None, "rejected"),
    ("reserve-eleven", 11, 199, None, 199, "rejected"),
    ("not-reported", None, None, None, 110, "pending"),
    ("release-one", 10, 200, "B", None, "rejected"),
    ("restored", 0, 210, "B", None, "verified"),
]


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def snapshot(base, name, extra):
    """Derive a fresh version from the initial snapshot. Deltas never accumulate."""
    data = deepcopy(base)
    data["dataset"] = base["dataset"] + "-" + name
    target = [r for r in data["stock"] if r["sku"] == "B" and r["region"] == "华东"]
    check(len(target) == 1, "必须有且只有一条华东 B 的库存")
    row = target[0]
    if extra is None:
        data["stock"].remove(row)
    else:
        check(type(extra) is int and 0 <= extra <= row["on_hand"] - row["reserved"], "新增锁定件数超界")
        row["reserved"] += extra
    return data


def run(cat, mode, reference):
    s = Session(cat, cat.defaults, Model(), mode, 12)
    s.start()
    s.apply_event(update(coupon=3500))
    if reference is not None:
        s.apply_event(message(f"B可售库存{reference}件"))
    result = s.finish()
    replay_chat(s.trace.records, cat, finished=True)
    return s, result


def summarize(s, result, design):
    name, extra, available, winner, alternative, correction = design
    idx = s.trace.index
    stock = s.artifacts["inventory"].output["rows"]["B"]
    proof = idx[stock["fact_id"]]
    source = idx[proof["refs"][0]]
    check(stock["available"] == available, "B可售量不符")
    check(source["data"]["snapshot"] == s.catalog.dataset, "库存来源版本不符")
    check(result["sku"] == winner and result["constraints"]["quantity"] == 200, "选品或限量错误")
    check(("B" in result["pending_skus"]) == (available is None), "未知库存被混同为零")
    if winner:
        check(result["status"] == "ready" and result["margin"] == 2100 and
              result["quantity"] == 200 and result["available"] == available, "发布条件不符")
    else:
        alt = dict(sku="C" if available is None else "B", quantity=alternative, requires_approval=True)
        check(result["status"] == "blocked" and result["alternative"] == alt, "备选须明确待批准")
    resolutions = [r for r in idx.values() if r["kind"] == "resolution"]
    if correction is None:
        check(not resolutions, "初始场景不应引用旧值")
        ref = None
    else:
        (row,) = resolutions
        ref = row["id"]
        d = row["data"]
        check(d["sku"] == "B" and d["metric"] == "stock" and d["claimed"] == 210 and
              d["verified"] == available and d["status"] == correction, "旧库存判断错误")
        check(ref in idx[result["judgments"]["correction"]]["refs"], "终稿丢失处置依据")
    return dict(revision=name, strategy=s.strategy, stock_source=source["id"], stock_judgment=proof["id"],
                available=available, correction=correction, correction_ref=ref, selected=winner,
                pending=result["pending_skus"], alternative=result.get("alternative"), limit=200,
                final=s.final_id, turns=s.turn)


def drill(directory, save=False):
    if save:
        directory.mkdir(parents=True, exist_ok=False)
    else:
        check(directory.is_dir(), "缺少库存复测目录")
    base = read_json(FIXTURES / "catalog.json")
    rows, references, ids = [], {}, set()
    for step in STEPS:
        name, extra = step[:2]
        path = directory / name / "catalog.json"
        expected = snapshot(base, name, extra)
        if save:
            path.parent.mkdir()
            path.write_text(json.dumps(expected, ensure_ascii=False, indent=2), encoding="utf8")
        check(same_value(read_json(path), expected), "快照与预设不一致")
        for mode in MODES:
            dest = path.parent / mode
            cat = Catalog(path)
            # Reproduce the original snapshot inquiry before chat stock reports.
            from unittest.mock import patch
            from functools import partial
            from promotion.claims import parse_message
            with patch("promotion.engine.parse_message", partial(parse_message, policy=13)):
                s, result = run(cat, mode, references.get(mode, {}).get("available"))
            if save:
                s.trace.write(dest)
            (log,) = dest.glob("*/trace.jsonl")
            recorded = read_trace(log)
            state = replay_chat(list(recorded.values()), cat, finished=True)
            sid = state["session"]["run_id"]
            check(sid == log.parent.name and sid not in ids, "会话标识重复或错位")
            ids.add(sid)
            current = summarize(s, result, step)
            saved = deepcopy(s.trace.records)
            for r in saved:
                if r["kind"] == "session":
                    r["data"]["run_id"] = sid
            check(same_value(saved, list(recorded.values())), "回放与原记录不符")
            current["run"] = sid
            if name == "base":
                references[mode] = dict(run=sid, final=s.final_id, available=result["available"])
            else:
                current["quoted_from"] = references[mode]
            rows.append(current)
        verdict = {None: "基准", "verified": "属实", "pending": "待核实", "rejected": "不符"}[step[-1]]
        n = "未知" if step[2] is None else f"{step[2]}件"
        action = f"选{step[3]}" if step[3] else f"拦截发布，备选{step[4]}件待批准"
        print(f"{name}  B可售{n}，旧说法{verdict}，{action}")
    if save:
        (directory / "summary.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf8")
    check(same_value(read_json(directory / "summary.json"), rows), "汇总与会话不符")
    return rows


def custom(extra):
    with tempfile.TemporaryDirectory() as tmp:
        base = read_json(FIXTURES / "catalog.json")
        path = Path(tmp) / "catalog.json"
        path.write_text(json.dumps(snapshot(base, "try", extra), ensure_ascii=False), encoding="utf8")
        s, result = run(Catalog(path), "dynamic", 210)
        n = s.artifacts["inventory"].output["rows"]["B"]["available"]
        (ref,) = s.corrections
        status = s.trace.index[ref]["data"]["status"]
        verdict = {"verified": "属实", "rejected": "与当前库存不符", "pending": "暂时无法核实"}[status]
        print("模拟快照 · 华东 · 35元券 · 活动限量200件")
        print("B 当前" + ("缺少库存记录" if n is None else f"可售{n}件") + f"。原说法“可售210件”{verdict}。")
        if result["sku"]:
            print(f"满足发布条件，选择{result['sku']}，限量仍为200件。")
        else:
            print("未满足发布条件，原限量不变。")
            alt = result.get("alternative")
            if alt:
                print(f"备选为{alt['sku']}限量{alt['quantity']}件，需批准后重新策划。")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    group = p.add_mutually_exclusive_group()
    group.add_argument("--save", type=Path)
    group.add_argument("--reserve", type=int, help="相对初始快照新增锁定的件数，0 到 220")
    group.add_argument("--missing", action="store_true", help="模拟华东 B 库存记录缺失")
    a = p.parse_args()
    if a.reserve is not None and not 0 <= a.reserve <= 220:
        p.error("SIM-001 华东 B 新增锁定量应为 0 到 220 件。")
    try:
        if a.reserve is not None or a.missing:
            custom(a.reserve)
        else:
            drill(a.save or ROOT, save=a.save is not None)
    except FileExistsError:
        p.error("请指定一个不存在的新目录，已有记录未覆盖。")
    except (OSError, ValueError) as exc:
        p.error(str(exc))
