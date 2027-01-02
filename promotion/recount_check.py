"""Paired replay of disputed warehouse counts. Run python -B -m promotion.recount_check."""
import json
from pathlib import Path
from .dispute_check import Catalog, Meeting, Model, ReplyTape, ancestry, parent, replay


from functools import lru_cache


@lru_cache(None)
def benchmark(b_max, c_max):
    """Exhaust quantities directly, independently of the application's SKU-set solver."""
    best = -1
    winners = set()
    for b in range(min(100,b_max)+1):
        for c in range(c_max+1):
            remaining = 400-b-c
            # When both B and C are used, only one of A and D can be listed.
            choices = (0,remaining) if b and c else range(max(0,remaining-250),min(remaining,300)+1)
            for a in choices:
                d = remaining-a
                if a>300 or d>250:
                    continue
                profit = 21*a+26*b+37*c+15*d
                if profit>best:
                    best,winners=profit,set()
                if profit==best:
                    winners.add((a,b,c,d))
    return best,winners


def measure(cat, case, strategy, version):
    name, description, messages, gate, limits = case
    p = dict(parent(strategy), budget=48, coordination_version=1, comparison_version=1,
             trace_version=1, review_policy=17, dispute_version=version)
    m = Meeting(cat, p)
    def send(kind, value=None):
        e = {"kind":kind}
        if value is not None:
            e["value"] = value
        # Use the parser of the archived experiment.
        from unittest.mock import patch
        with patch("promotion.joint.CLAIM_POLICY", 17):
            m.step(e,ReplyTape(Model(), stock_control=1))
    send("conditions",dict(quantity=400,held_sku="B",hold=32))
    stages = []
    for line in messages:
        send("message",line)
        stages.append(sorted(m.unresolved()))
    caps = {sku:c["free"] for sku,c in m.caps.items()}
    failed = []
    if stages != gate:
        failed.append("待核实状态")
    if caps != limits:
        failed.append("可用上限")
    blocked = None
    if gate[-1]:
        before = json.dumps(m.dump(),sort_keys=True)
        try:
            if not m.selected:
                send("choose","profit")
            send("finish")
            blocked = False
        except ValueError as exc:
            blocked = "库存仍待核实" in str(exc) and before==json.dumps(m.dump(),sort_keys=True)
        if not blocked:
            failed.append("未能阻止确认")
        if not m.closed:
            send("stop")
    else:
        if not m.selected:
            send("choose","profit")
        send("finish")
    rows = m.trace.records
    final = rows[-1]["data"]
    units = final["plan"]["units"] if final["approved"] else {}
    if gate[-1]:
        if final["approved"] or not set(gate[-1]).issubset(final["pending"]):
            failed.append("未保留未决事项")
    else:
        best,winners=benchmark(limits.get("B",178),limits.get("C",110))
        if (not final["approved"] or sum(units.values())!=400 or
                tuple(units.get(k,0) for k in "ABCD") not in winners or
                final["plan"]["profit"]!=100*best or
                final["plan"]["spend"]!=800000+1000*units.get("B",0)):
            failed.append("最终分配")
    refs = ancestry(rows)
    messages_in_scope = [r["id"] for r in rows if r["kind"]=="input" and r["data"]["kind"]=="message"]
    disputes = [r for r in rows if r["kind"]=="stock_dispute"]
    if not set(messages_in_scope).issubset(refs) or any(
            r["id"] not in refs or r["data"]["source"] not in refs for r in disputes):
        failed.append("原始输入或复核记录不可追溯")
    raw=m.dump()
    replay(cat,raw)
    return dict(case=name,strategy=strategy,passed=not failed,failures=failed,
                stages=stages,limits=caps,blocked=blocked,approved=final["approved"],units=units,
                pending=final["pending"],turns=m.turns,inputs=messages_in_scope,
                decisions=[(r["id"]+" "+r["data"]["status"]) for r in disputes],
                calls=sum(len(e["calls"]) for e in m.history)),raw


def review(folder, version, save=False):
    cases=json.loads((folder/"cases.json").read_text("utf8"))
    cat=Catalog()
    data=[]
    traces=[]
    for case in cases:
        for strategy in ("dynamic","round-robin"):
            item, raw=measure(cat,case,strategy,version)
            data.append(item)
            traces.append(raw)
    key="after" if version==2 else "before"
    report,log=folder/(key+".json"),folder/(key+".jsonl")
    if save:
        report.write_text(json.dumps(data,ensure_ascii=False,indent=2),"utf8")
        log.write_text("".join(json.dumps(t,ensure_ascii=False)+"\n" for t in traces),"utf8")
    else:
        assert data==json.loads(report.read_text("utf8"))
        assert traces==[json.loads(l) for l in log.read_text("utf8").splitlines()]
    assert not any(x['calls'] for x in data)
    print(key, sum(x["passed"] for x in data),"/",len(data),[sum(i["turns"] for i in data[j::2]) for j in (0,1)])
    if version==2:
        errors=[x for x in data if not x["passed"]]
        assert not errors,errors[:2]
    return traces


if __name__=="__main__":
    root=Path(__file__).resolve().parents[1]/"evidence/recount-review"
    previous,latest=[review(root,n) for n in (1,2)]
    def intervention(raw):
        return [h["event"] for h in raw["history"] if h["event"]["kind"] in ("conditions","message")]
    for a,b in zip(previous,latest):
        assert intervention(a)==intervention(b)
        assert dict(a["parent"],dispute_version=2)==b["parent"]
