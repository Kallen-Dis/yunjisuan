"""从任一版 B 的源码根目录运行。本脚本只在临时目录中创建会话。"""
import sys
import json
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path.cwd()))
from promotion.data import Catalog
from promotion.model import Model
from promotion.web import Workspace
from promotion.joint import process


def single(work, key, texts):
    work.apply(key, {"action": "coupon", "coupon": "35"})
    result = []
    for text in texts:
        state = work.apply(key, {"action": "message", "text": text})
        entry = state.get("stock_limits", {}).get("B") or {}
        result.append([state["output"]["status"], entry.get("count")])
    return result


def combo(work, session, strategy, note, target):
    args = dict(session=session["id"], revision=0, anchor=session["records"][-1]["id"],
                strategy=strategy, budget=60)

    def step(kind, value=None):
        event = dict(kind=kind)
        if value is not None:
            event["value"] = value
        state = process(work, dict(**args, event=event))
        args["revision"] = state["revision"]
        return state

    step("conditions", dict(quantity=400, slots=3, coupon=2000, extra=1000, budget=900000,
                            held_sku="B", hold=32, floor=1500, preference=note))
    try:
        step("choose", target)
        final = step("finish")
    except ValueError as exc:
        return {"拒绝原因": str(exc)}
    assert final["closed"]
    return {"确认": final["records"][-1]["data"]["approved"], "分配": final["selected"]["units"]}


sequences = [
    ["华东仓刚盘点完，商品 B 只剩 100 件。", "华东仓重新盘点后，商品 B 可售 205 件。"],
    ["华东仓B复点后确认可售100件", "华东仓B复点后确认可售205件"],
    ["华东仓刚盘点完，商品 B 只剩 100 件。", "华东仓B复点后确认可售205件，随后又卖出12件"],
    ["商品 B 可售库存为 100 件。"],
    ["华东仓B复点后确认可售205件，随后又卖出12件"],
    ["华东仓B复点后确认可售100件", "华南仓B复点后确认可售205件"],
]
preferences = [
    ("", "profit"),
    ("利润优先，另外不发追加券", "profit"),
    ("利润优先，另外不发追加券", "saving"),
    ("不能有额外补贴", "profit"),
    ("只能选两款", "profit"),
    ("只能选两款", "saving"),
    ("利润优先，券费预算至少剩500元", "profit"),
    ("利润优先，券费预算至少剩500元", "saving"),
    ("预算必须留有余额", "profit"),
    ("预算必须留有余额", "saving"),
    ("不能只靠两款供货", "saving"),
    ("至少选三款", "saving"),
    ("至少选三款", "profit"),
    ("三款平均分配", "profit"),
    ("限两款，利润优先", "profit"),
    ("限两款，利润优先", "saving"),
    ("不使用商品B", "profit"),
    ("不使用商品B", "saving"),
]
for strategy in ("dynamic", "round-robin"):
    for texts in sequences:
        with TemporaryDirectory() as folder:
            work = Workspace(Catalog(), Model(), Path(folder))
            sess = work.create_chat(dict(max_turns=24, strategy=strategy))
            print(json.dumps([strategy, texts, single(work, sess["id"], texts)], ensure_ascii=False))
    for note, target in preferences:
        with TemporaryDirectory() as folder:
            work = Workspace(Catalog(), Model(), Path(folder))
            sess = work.create_chat(dict(max_turns=24, strategy=strategy))
            print(json.dumps([strategy, note, target, combo(work, sess, strategy, note, target)], ensure_ascii=False))
