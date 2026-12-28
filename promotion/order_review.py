"""Reproduce the order-size benchmark from aggregate UCI counts and the demo catalog."""
from itertools import combinations
from functools import lru_cache
from pathlib import Path
import json
from .claims import CLAIM_POLICY, parse_message
from .linked_check import Catalog, Meeting, Model, ReplyTape, parent

ROOT = Path(__file__).resolve().parents[1]/"evidence/order-review"
MESSAGE = "华东仓刚查过，B 只剩四十件，A利润30元，C利润50元。"
STRATEGIES = ("dynamic","round-robin")


def read(name):
    return json.loads((ROOT/name).read_text("utf8"))


def speech(*, policy=CLAIM_POLICY):
    cat = Catalog()
    rows = []
    for sample in read("cases.json"):
        reports = []
        c, notes = parse_message(sample["input"], cat, "华东", reports=reports, policy=policy)
        seen = [r["count"] for r in reports if r["region"]=="华东" and r["sku"]=="B"]
        rows.append(dict(sample, actual=seen, matches=seen==sample["expected"],
                         reasons=[e["reason"] for e in notes]))
    return rows


@lru_cache(maxsize=None)
def expected(quantity, b):
    # Independent bound for this one catalog. Only B uses extra budget.
    # Enumerate all three-SKU subsets and B quantities. The others all
    # cost 20 yuan per unit, so descending unit margin maximizes profit.
    caps = {"A":300,"B":b,"C":110,"D":250}
    margin = {"A":2100,"B":2600,"C":3700,"D":1500}
    best = None
    for group in combinations(caps,3):
        for n in range(min(quantity,b if "B" in group else 0)+1):
            if 2000*quantity+1000*n>900000:
                break
            left,profit = quantity-n,2600*n
            for k in "CAD":
                if k in group:
                    take = min(left,caps[k])
                    profit += take*margin[k]
                    left -= take
            if left==0 and (best is None or profit>best):
                best = profit
    return best


def check(plan,n,b):
    goal = expected(n,b)
    if goal is None:
        return plan is None
    if not plan:
        return False
    units = plan["units"]
    cap = dict(A=300,B=b,C=110,D=250)
    return (len(units)<=3 and sum(units.values())==n
            and all(0<x<=cap.get(k,0) for k,x in units.items())
            and plan["spend"]==n*2000+units.get("B",0)*1000<=900000
            and goal==plan["profit"]==sum(x*dict(A=2100,B=2600,C=3700,D=1500)[k] for k,x in units.items()))


def orders(out=None):
    result = []
    cat = Catalog()
    for index,n in enumerate(read("sizes.json")["sizes"]):
        for st in STRATEGIES:
            m = Meeting(cat, dict(parent(st), review_policy=CLAIM_POLICY, coordination_version=1,
                                  trace_version=1,comparison_version=1,budget=48))
            def send(kind, **kw):
                m.step(dict(kind=kind,**kw),ReplyTape(Model()))
            send("conditions",value=dict(quantity=n,held_sku="B",hold=32))
            original = m.options.get("profit")
            assert check(original,n,178)
            send("message",value=MESSAGE)
            selected = m.selected
            new = m.options.get("profit")
            if new and not selected:
                send("choose",value="profit")
            send("finish" if m.selected else "stop")
            final = m.trace.records[-1]["data"]
            plan = final["plan"]
            ok = (check(new,n,8) and check(plan,n,8)
                  and final["approved"]==(expected(n,8) is not None))
            calls = sum(len(h["calls"]) for h in m.history)
            assert calls==0
            result.append(dict(index=index,quantity=n,strategy=st,old=original,plan=plan,
                               reselect=bool(new and not selected),turns=m.turns,
                               model_calls=calls,tokens=0,approved=final["approved"],matches=ok))
            if out and index in (0,50,85,99):
                (out/f"order-{index}-{st}.json").write_text(
                    json.dumps(m.dump(),ensure_ascii=False,indent=1),"utf8")
    return result


def main():
    tests = speech()
    assert all(row["matches"] for row in tests)
    # Compare the original wording of reasons under its recorded grammar.
    assert speech(policy=24) == read("language-after.json")
    actual = orders()
    assert actual==read("after.json")
    old = read("before.json")
    for a,b in zip(old,actual,strict=True):
        assert all(a[k]==b[k] for k in ("index","quantity","strategy","old","model_calls","tokens"))
        assert b["matches"]
    for path in ROOT.glob("order-*.json"):
        trace = read(path.name)
        meeting = Meeting(Catalog(),trace["parent"])
        for h in trace["history"]:
            meeting.step(h["event"],ReplyTape(None,h))
        assert meeting.dump()==trace
    print(len(tests),"messages,",len(actual),"runs verified")


if __name__=="__main__":
    main()
