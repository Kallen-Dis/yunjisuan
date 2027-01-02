"""Offline paired tests and exhaustive small-instance oracle. Monetary values are cents."""
from pathlib import Path
from itertools import product
import random
import tempfile
import json
from .linked_check import parent, Catalog, Meeting, ReplyTape, Model
from .claims import CLAIM_POLICY

STRATEGIES = ("dynamic", "round-robin")
ALERTS = [
    "B只剩40件", "华东仓反馈，商品 B 有 40 件", "华东仓反馈，商品B库存40件", "华东仓反馈，商品B当前库存40件", "华东仓反馈，商品B可售40件", "华东仓反馈，商品 B 的库存只剩下 40 件了",
    "华东仓刚刚核过，商品B现在只剩40件", "华东仓库存更新：B 剩40件",
    "华东仓发来消息，B 只剩 40 件", "华东仓盘点，B 库存40件",
    "华东仓反馈，B 现在只剩40件", "华东仓反馈，B 只剩40件",
]
CONTROLS = ["商品B库存40件。","华东仓反馈，商品B预计明天只剩40件。","华南仓反馈，B 只剩40件。", "华东仓反馈，B 只剩40件吗？",
            "华东仓反馈，B 只剩40件，别用这个数。", "华东仓反馈，B 只剩180件。"]
TAIL = "A利润30元，C利润50元。"


def play(m, kind, value):
    m.step(dict(kind=kind, value=value), ReplyTape(Model()))


def start(cat, strategy, terms):
    p = dict(parent(strategy), review_policy=CLAIM_POLICY, comparison_version=1, trace_version=1)
    if CLAIM_POLICY >= 16:
        p["coordination_version"] = 1
    m = Meeting(cat, p)
    play(m, "conditions", terms)
    return m


def paired(out=None):
    rows = []
    for st in STRATEGIES:
        for i, msg in enumerate([a+"，"+TAIL for a in ALERTS] + [a+TAIL for a in CONTROLS]):
            for floor in ([1500,1600] if i < len(ALERTS) else [1500]):
                m = start(Catalog(), st, dict(quantity=400,held_sku="B",hold=32,floor=floor))
                assert m.selected["units"]["B"] == 100
                turns = m.turns
                k = len(m.trace.records)
                play(m, "message", msg)
                records = m.trace.records[k:]
                roles = [r["data"]["role"] for r in records if r["kind"]=="dispatch" and r["data"]["active"]]
                reviews = [v for r in records if isinstance(v:=r["data"].get("value"),dict)
                           and v.get("stage")=="price_review"]
                limit = m.options.get("profit",{}).get("units",{}).get("B")
                alert = i<len(ALERTS)
                row = dict(strategy=st, message=msg, floor=floor, alert=alert,
                           allocated=limit, active=roles, turns=m.turns-turns,
                           reselect=m.selected is None, review=reviews[0]["accepted"] if reviews else None)
                rows.append(row)
                if out and i==2:
                    (out/f"{st}-{floor}.json").write_text(json.dumps(m.dump(),ensure_ascii=False,indent=2),"utf8")
    return rows


def oracle(data, q, drop):
    # Compute directly from the raw tables. Never use the production solver or its helpers.
    keys = "ABCD"
    cap = {r["sku"]:r["on_hand"]-r["reserved"]-r["safety"] for r in data["stock"] if r["region"]=="华东"}
    if drop:
        cap[drop] = 0
    cap[q["held_sku"]] -= q["hold"]
    fees = {k:q["coupon"]+(q["extra"] if k=="B" else 0) for k in keys}
    margins = {p["sku"]:p["price"]-p["cost"]-p["fee"]-fees[p["sku"]] for p in data["products"] if p["sku"] in keys}
    n = q["quantity"]
    limits = [max(0,min(n,cap[k])) if margins[k]>=q["floor"] else 0 for k in keys]
    result = {}
    for a,b,c in product(*(range(v+1) for v in limits[:3])):
        d = n-a-b-c
        if not 0<=d<=limits[3]:
            continue
        amounts = (a,b,c,d)
        if sum(x>0 for x in amounts)>q["slots"]:
            continue
        spend = sum(x*fees[k] for k,x in zip(keys,amounts))
        if spend<=q["budget"]:
            result[amounts] = (sum(x*margins[k] for k,x in zip(keys,amounts)),spend,max(amounts))
    return result


def check(m, feasible):
    if not feasible:
        assert not m.options and not m.selected
        return None
    best = [fn(r[i] for r in feasible.values()) for i,fn in enumerate((max,min,min))]
    for i,goal in enumerate(("profit","saving","balance")):
        opt = m.options[goal]
        assert set(opt["units"])<=set("ABCD")
        vec = tuple(opt["units"].get(k,0) for k in "ABCD")
        assert feasible[vec]==(opt["profit"],opt["spend"],opt["peak"])
        assert feasible[vec][i]==best[i], (goal,vec,best,opt)
    return best


def trials(seed, count):
    rng = random.Random(seed)
    base = Catalog().path.read_text("utf8")
    samples = []
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"catalog.json"
        for i in range(count):
            data = json.loads(base)
            data["dataset"] = f"SIM-{seed}-{i}"
            rng.shuffle(data["rules"]["priority"])
            for p in data["products"]:
                p.update(price=rng.randint(3000,7500), cost=rng.randint(1600,3200),fee=rng.randint(0,600))
            for r in data["stock"]:
                if r["region"]=="华东":
                    r.update(on_hand=rng.randint(5,17),reserved=rng.randint(0,3),safety=rng.randint(0,2))
            path.write_text(json.dumps(data,ensure_ascii=False),"utf8")
            cat = Catalog(path)
            n = rng.randint(6,14)
            coupon = rng.randint(200,1000)
            extra = rng.randint(0,500)
            q = dict(quantity=n, held_sku=rng.choice("ABCD"),hold=rng.randint(0,3),coupon=coupon,
                     extra=extra,budget=n*coupon+rng.randint(-5, n*extra),floor=rng.randint(0,650),slots=rng.randint(1,4))
            initial = oracle(data,q,None)
            for st in STRATEGIES:
                m = start(cat, st, q)
                best = check(m,initial)
                row = dict(seed=seed,case=i,strategy=st,terms=q,initial=best, feasible=len(initial))
                if initial:
                    k = max(m.selected["units"],key=m.selected["units"].get)
                    play(m,"message",f"华东仓反馈，商品 {k} 的库存只剩下 0 件了，"+TAIL)
                    after = oracle(data,q,k)
                    row.update(drop=k,revised=check(m,after),remaining=len(after))
                    assert m.selected is None
                    reviews = [v for r in m.trace.records if isinstance(v:=r["data"].get("value"),dict)
                               and v.get("stage")=="price_review"]
                    assert len(reviews)==1
                    rv = reviews[0]
                    assert rv["alternative"]==m.options.get("profit")
                    row["accepted"] = rv["accepted"]
                    if after:
                        play(m,"choose","profit")
                        assert m.selected==rv["alternative"]
                        m.step(dict(kind="finish"), ReplyTape(Model()))
                        assert m.closed and m.trace.records[-1]["data"]["approved"]
                samples.append(row)
    return samples


def main():
    target = Path(__file__).resolve().parents[1]/"evidence/team-review"
    rows = paired()
    assert rows==json.loads((target/"after.json").read_text("utf8"))
    before = json.loads((target/"before.json").read_text("utf8"))
    for old, new in zip(before, rows, strict=True):
        assert all(old[k]==new[k] for k in ("strategy","floor","message","alert"))
        if new["alert"]:
            assert new["reselect"] and new["allocated"]==8
            assert new["active"]==["inventory","pricing","planner"] and new["turns"]==3
            assert new["review"] is (new["floor"]==1500)
        else:
            assert new["allocated"]==100 and new["review"] is None
    for f in sorted(target.glob("*-*.json")):
        archived = json.loads(f.read_text("utf8"))
        m = Meeting(Catalog(), archived["parent"])
        for h in archived["history"]:
            m.step(h["event"], ReplyTape(None,h))
        assert m.dump()==archived, f
    result = trials(1729,100)+trials(9517,100)
    assert result==json.loads((target/"catalogs.json").read_text("utf8"))
    print(len(rows),"messages,",len(result),"catalog/strategy pairs verified")


if __name__=="__main__":
    main()
