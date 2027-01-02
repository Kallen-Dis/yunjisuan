"""Reproduce the single-product to portfolio transfer with and without dispute checks."""
import json
from pathlib import Path

from . import capacity
from .engine import Session
from .dispute_check import Catalog, Meeting, Model, ReplyTape, ancestry, parent, replay
from .recount_check import benchmark


def collect(cat, scenario, strategy, version, recorded=None):
    key, _, initial, messages, pending, limits, *options = scenario
    if recorded is None:
        session = Session(cat,cat.defaults,Model(),strategy,48)
        session.start()
        for text in messages:
            session.apply_event(dict(type="message",message=text))
        original = session.trace.records
    else:
        from .audit import replay_chat
        original = recorded
        replay_chat(original, cat, finished=False)
        assert [r["data"]["text"] for r in original if r["kind"]=="event"
                and r["data"]["type"]=="message"] == messages
    if version==3:
        from .stock_bridge import sources
    else:
        sources = capacity.sources
    rows = sources(original)
    header = dict(parent(strategy),budget=48,coordination_version=1,comparison_version=1,
                  trace_version=1,review_policy=17,dispute_version=version)
    if options:
        header["stock_sources"] = rows
    m = Meeting(cat,header)
    def send(kind,value=None):
        event = {"kind":kind}
        if value is not None:
            event["value"] = value
        # Use the parser of the archived experiment.
        from unittest.mock import patch
        with patch("promotion.joint.CLAIM_POLICY", 17):
            m.step(event,ReplyTape(Model(), stock_control=1))
    send("conditions",dict(quantity=400,held_sku="B",hold=32))
    for text in initial:
        send("message",text)
    if not options:
        m.refresh(rows)
    failed=[]
    actual = sorted(m.unresolved())
    free = {k:c["free"] for k,c in m.caps.items()}
    if actual!=pending:
        failed.append("待核实清单")
    if free!=limits:
        failed.append("可用上限")
    blocked=None
    if pending:
        from copy import deepcopy
        original_state = deepcopy(m)
        before = json.dumps(m.dump(),sort_keys=True)
        try:
            if not m.selected:
                send("choose","profit")
            send("finish")
            blocked=False
        except ValueError as exc:
            blocked="库存仍待核实" in str(exc) and before==json.dumps(m.dump(),sort_keys=True)
            # A rejected HTTP request is not persisted. The next action starts from the saved state.
            m=original_state
        if not blocked:
            failed.append("未能阻止确认")
        if not m.closed:
            send("stop")
    elif m.unresolved():
        failed.append("未能恢复")
        send("stop")
    else:
        if not m.selected:
            send("choose","profit")
        send("finish")
    records=m.trace.records
    last=records[-1]["data"]
    units=last["plan"]["units"] if last["approved"] else {}
    if pending:
        if last["approved"] or not set(pending).issubset(last["pending"]):
            failed.append("未保留争议")
    else:
        best,winners=benchmark(limits.get("B",178),limits.get("C",110))
        if (not last["approved"] or tuple(units.get(k,0) for k in "ABCD") not in winners or
                last["plan"]["profit"]!=best*100 or last["plan"]["spend"]!=800000+1000*units.get("B",0)):
            failed.append("最终分配")
    reached=ancestry(records)
    event_ids = [r["id"] for r in original if r["kind"]=="event" and r["data"]["type"]=="message"]
    linked=[]
    for r in records:
        if r["id"] in reached:
            if r["kind"]=="source_stock":
                linked.extend(x["event"] for x in r["data"]["updates"])
            if r["kind"]=="origin" and version==2:
                linked.extend(x["event"] for x in r["data"].get("stock_sources",[]))
    if linked!=event_ids or any(r["id"] not in reached or r["data"]["source"] not in reached
                                for r in records if r["kind"]=="stock_dispute"):
        failed.append("跨页引用")
    raw=m.dump()
    replay(cat,raw)
    calls=sum(len(h["calls"]) for h in raw["history"])
    assert not calls
    detail=dict(case=key,strategy=strategy,passed=not failed,failures=failed,limits=free,pending=actual,
                blocked=blocked,approved=last["approved"],units=units,turns=m.turns,
                source_ids=event_ids,reachable=linked,calls=calls)
    return detail,dict(source=original,combination=raw)


def canonical(log):
    # Session IDs are newly generated at startup. All event and evidence IDs must match.
    rows = [dict(r,data={k:v for k,v in r["data"].items() if k!="run_id"})
            if r["kind"]=="session" else r for r in log["source"]]
    return dict(log,source=rows)


def run(folder,version,save=False):
    cases=json.loads((folder/"cases.json").read_text("utf8"))
    cat=Catalog()
    rows,logs=[],[]
    archive = folder / ("before.jsonl" if version == 2 else "after.jsonl")
    sources = [] if save else [json.loads(line)["source"] for line in archive.read_text("utf8").splitlines()]
    for case in cases:
        for mode in ("dynamic","round-robin"):
            row,log=collect(cat,case,mode,version,None if save else sources[len(logs)])
            rows.append(row)
            logs.append(log)
    name="before" if version==2 else "after"
    result,trace=folder/(name+".json"),folder/(name+".jsonl")
    if save:
        result.write_text(json.dumps(rows,ensure_ascii=False,indent=2),"utf8")
        trace.write_text("".join(json.dumps(l,ensure_ascii=False)+"\n" for l in logs),"utf8")
    else:
        assert rows==json.loads(result.read_text("utf8"))
        assert [canonical(x) for x in logs]==[canonical(json.loads(l)) for l in trace.read_text("utf8").splitlines()]
    print(name,sum(x["passed"] for x in rows),"/",len(rows),[sum(t["turns"] for t in rows[i::2]) for i in (0,1)])
    if version==3:
        errors=[r for r in rows if not r["passed"]]
        assert not errors,errors[:2]
    return logs


if __name__=="__main__":
    root=Path(__file__).resolve().parents[1]/"evidence/bridge-review"
    old,new=[run(root,n) for n in (2,3)]
    for before,after in zip(old,new):
        assert canonical(before)["source"]==canonical(after)["source"]
