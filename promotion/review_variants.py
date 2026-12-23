"""Check wording sensitivity with fresh combination runs from a frozen draft."""
import argparse
import json
from pathlib import Path

from .data import Catalog, read_json, same_value
from .joint import Meeting, ReplyTape, make_parent, require
from .joint_check import ROOT, EVENTS

CASES = ["仓库说B还剩五百件，先按四百件卖吧",
         "仓库刚确认，B还有500件，活动先放400件",
         "华东仓库反馈：商品B的可售数量为五百件，建议上架四百件"]


def series(catalog, strategy, text, model, saved):
    view = read_json(ROOT / (strategy + "-parent.json"))
    anchor = view["records"][-1]["id"]
    source = make_parent(view, anchor, strategy, 60)
    source["review_policy"] = 6
    m = Meeting(catalog, source)
    output = []
    for i, (kind, value) in enumerate(EVENTS):
        if i == 1:
            value = text
        event = dict(kind=kind)
        if value is not None:
            event["value"] = value
        tape = ReplyTape(model) if model else ReplyTape(None, saved["history"][i])
        m.step(event, tape)
        output.append((m.goal, m.issue, m.selected))
    data = m.dump()
    if saved is not None:
        require(same_value(data, saved), "记录与回放不一致")
    return data, output


def assess(data):
    records = data["records"]
    calls = [c for step in data["history"] for c in step["calls"]]
    extras = [row["data"] for row in records if row["kind"] == "extraction"]
    claimed = [row["data"]["value"] for row in records if row["kind"] == "message"
               and isinstance(row["data"].get("value"), dict) and "claimed" in row["data"]["value"]]
    checks = [(c["claimed"],c["verified"],c["status"]) for c in claimed]
    draft = data["selected"]
    return dict(turns=data["turns"], calls=len(calls), failures=sum(bool(c.get("failed")) for c in calls),
                inputs=sum(c.get("inputs",0) for c in calls), outputs=sum(c.get("outputs",0) for c in calls),
                raw_numbers=extras[0]["model"]["reply"], exact=extras[0]["model"]["agrees"],
                corrections=checks == [(500,178,"拒绝"),(400,178,"拒绝")],
                completed=data["closed"] and draft["units"] == dict(A=120,B=40,C=110,D=130)
                and draft["spend"] == 840000 and draft["profit"] == 958000)


def run(folder, model=None):
    cat = Catalog()
    if model:
        folder.mkdir(parents=True, exist_ok=False)
    results = []
    for i, text in enumerate(CASES):
        order = ["dynamic","round-robin"]
        if i % 2:
            order.reverse()
        first = None
        for strategy in order:
            file = folder / f"{i+1}-{strategy}.json"
            saved = None if model else read_json(file)
            data, states = series(cat, strategy, text, model, saved)
            if model:
                file.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf8")
                series(cat, strategy, text, None, read_json(file))
            row = dict(case=i+1, strategy=strategy, **assess(data))
            row["preference"] = [states[n][0] for n in (4,5)]
            row["agrees"] = first is None or first == states
            first = states
            print(json.dumps(row,ensure_ascii=False),flush=True)
            results.append(row)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--local-model")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    model = None
    if args.local_model:
        if not args.out:
            parser.error("实测请指定新的 --out 目录")
        from .local_model import LocalModel
        model = LocalModel(args.local_model)
    results = run(args.out or ROOT.parent / "recheck" / "variants", model)
    require(all(r["completed"] and r["corrections"] for r in results), "业务核查未通过")
