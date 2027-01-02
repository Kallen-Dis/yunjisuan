"""Paired business checks. Run with python -B -m promotion.dispute_check."""
import json
from pathlib import Path
from .linked_check import parent, Meeting, Catalog, ReplyTape, Model


def ancestry(records):
    by_id = {r['id']:r for r in records}
    pending = [records[-1]['id']]
    seen = set()
    while pending:
        k = pending.pop()
        if k not in seen:
            seen.add(k)
            pending.extend(by_id[k]['refs'])
    return seen


def replay(cat, raw):
    repeat = Meeting(cat,raw["parent"])
    for item in raw["history"]:
        repeat.step(item["event"], ReplyTape(None,item))
    assert repeat.dump() == raw
    return repeat


def check(cat, case, strategy, after=True, *, revision=1):
    key,title,events,pending,limits,target,b = case
    source = dict(parent(strategy),trace_version=1,comparison_version=1,
                  coordination_version=1,review_policy=17,budget=48)
    if after:
        source["dispute_version"] = revision
    m = Meeting(cat,source)
    def send(kind,value=None):
        event = dict(kind=kind)
        if value is not None:
            event["value"] = value
        # Use the parser of the archived experiment.
        from unittest.mock import patch
        with patch("promotion.joint.CLAIM_POLICY", 17):
            m.step(event,ReplyTape(Model(), stock_control=1))
    send("conditions",dict(quantity=400,held_sku="B",hold=32))
    errors = []
    for i,t in enumerate(events):
        send("message" if isinstance(t,str) else "conditions",t)
        if key in {"D6","D14"} and not i and "B" not in m.dump().get("stock_disputes",{}):
            errors.append("未先暂停")
        if key=="D10" and i==1 and m.dump().get("stock_disputes"):
            errors.append("跨仓误停")
    active = sorted(m.dump().get("stock_disputes",{}))
    free = {k:c["free"] for k,c in m.caps.items()}
    if active!=pending:
        errors.append("待核实清单")
    if free!=limits:
        errors.append("库存上限")
    rejected = None
    if target=="stop":
        # The attempted action is logged separately. Rejected actions cannot change history.
        baseline = json.dumps(m.dump(),sort_keys=True)
        try:
            if not m.selected:
                send("choose","profit")
            send("finish")
            rejected = False
        except ValueError as exc:
            rejected = "库存仍待核实" in str(exc) and json.dumps(m.dump(),sort_keys=True)==baseline
        if not rejected:
            errors.append("未阻止确认")
        if not m.closed:
            send("stop")
    else:
        if not m.selected or m.goal!=target:
            send("choose",target)
        send("finish")
    records = m.trace.records
    end = records[-1]["data"]
    units = end["plan"]["units"] if end["approved"] else {}
    actual = units.get("B",0) if end["approved"] else None
    if actual!=b or (end["approved"] and sum(units.values())!=400):
        errors.append("最终分配")
    if not set(pending).issubset(end["pending"]):
        errors.append("未保留疑点")
    refs = ancestry(records)
    check_refs = [r["id"] for r in records if r["kind"]=="stock_dispute"]
    if not set(check_refs).issubset(refs) or any(r["data"]["source"] not in refs
            for r in records if r["kind"]=="stock_dispute"):
        errors.append("争议引用不完整")
    if key in {"D2","D12"} and not any(r["id"] in refs and r["kind"]=="message" and
            r["data"].get("value")==dict(sku="A",metric="margin",claimed=3000,
                                          verified=2100,status="拒绝") for r in records):
        errors.append("错误利润未纠正")
    raw = m.dump()
    replay(cat,raw)
    return dict(case=key,strategy=strategy,passed=not errors,problems=errors,
                pending=active,limits=free,b=actual,rejected=rejected,approved=end["approved"],
                turns=m.turns,calls=sum(len(h["calls"]) for h in m.history),
                disputes=check_refs,ancestors=len(refs)),raw


def run(folder,after=True,write=False):
    cat = Catalog()
    cases = json.loads((folder/"cases.json").read_text("utf8"))
    rows,logs = [],[]
    for case in cases:
        for st in ("dynamic","round-robin"):
            row,raw = check(cat,case,st,after)
            rows.append(row)
            logs.append(raw)
    name = "after" if after else "before"
    summary,trace = folder/(name+".json"),folder/(name+".jsonl")
    if write:
        summary.write_text(json.dumps(rows,ensure_ascii=False,indent=2),"utf8")
        trace.write_text("".join(json.dumps(item,ensure_ascii=False)+"\n" for item in logs),"utf8")
    else:
        assert rows == json.loads(summary.read_text("utf8"))
        assert logs == [json.loads(line) for line in trace.read_text("utf8").splitlines()]
        before = [json.loads(line) for line in (folder/"before.jsonl").read_text("utf8").splitlines()]
        assert len(before)==len(logs)
        for old,new in zip(before,logs):
            replay(cat,old)
            assert old["parent"]=={k:v for k,v in new["parent"].items() if k!="dispute_version"}
            def inputs(raw):
                return [h["event"] for h in raw["history"] if h["event"]["kind"] in ("conditions","message")]
            assert inputs(old)==inputs(new)
        assert all(r["passed"] for r in rows)
    print(name,sum(r["passed"] for r in rows),"/",len(rows),[(r["case"],r["problems"]) for r in rows if not r["passed"]][:10])


if __name__ == "__main__":
    run(Path(__file__).resolve().parents[1]/"evidence/dispute-review")
