"""Independent integer allocation check on the fixed SIM-001 campaign."""
import json
from itertools import combinations
from .joint import Meeting, ReplyTape, make_parent
from .joint_check import ROOT
from .data import Catalog, read_json, same_value
from .model import Model

COUNTS = (0, 1, 31, 32, 33, 40, 50, 99, 100, 101, 131, 132, 133, 178, 199, 209, 210)
CONTROLS = ("华南仓刚盘点完，商品 B 只剩 40 件。", "商品 B 只剩 40 件吗？",
            "商品 B 只剩 40 件，尚未核实。", "如果商品 B 只剩 40 件。")


def independent():
    # Enumerate the three permitted slots directly. Zero units also allow fewer slots.
    best = {}
    for i, j, k in combinations(range(4), 3):
        cap = [300, 178, 110, 250]
        for x in range(cap[i]+1):
            for y in range(cap[j]+1):
                z = 400 - x - y
                if not 0 <= z <= cap[k]:
                    continue
                units = [0]*4
                units[i], units[j], units[k] = x, y, z
                a, b, c, d = units
                cost = 800000 + 1000*b
                if cost > 900000:
                    continue
                gain = 2100*a + 2600*b + 3700*c + 1500*d
                old = best.get(b, (0, 10**10, 401))
                best[b] = max(gain, old[0]), min(cost, old[1]), min(max(units), old[2])
    return best


def results():
    best = independent()
    view = read_json(ROOT / "dynamic-parent.json")
    cat = Catalog()
    for strategy in ("dynamic", "round-robin"):
        parent = make_parent(view, view["records"][-1]["id"], strategy, 80)
        parent["review_policy"] = 14
        for count, text in ([(n, f"华东仓刚盘点完，商品 B 只剩 {n} 件。") for n in COUNTS] +
                            [(None, t) for t in CONTROLS]):
            m = Meeting(cat, parent)
            m.step(dict(kind="conditions",value=dict(quantity=400,held_sku="B",hold=32)), ReplyTape(Model()))
            m.step(dict(kind="message", value=text), ReplyTape(Model()))
            limit = 178 if count is None else max(0, count-32)
            points = [v for n,v in best.items() if n <= limit]
            expected = (max(v[0] for v in points), min(v[1] for v in points), min(v[2] for v in points))
            facts = []
            for goal in ("profit","saving","balance"):
                offer = m.options[goal]
                a,b,c,d = (offer["units"].get(s,0) for s in "ABCD")
                gain = 2100*a + 2600*b + 3700*c + 1500*d
                cost = 800000 + 1000*b
                peak = max(a,b,c,d)
                valid = (set(offer["units"]) <= set("ABCD") and len(offer["units"]) <= 3
                         and all(type(n) is int and n>0 for n in offer["units"].values())
                         and a+b+c+d == 400 and a<=300 and b<=limit and c<=110 and d<=250
                         and cost<=900000 and (gain,cost,peak)==(offer["profit"],offer["spend"],offer["peak"]))
                facts.append((goal,valid,b,gain,cost,peak))
            actual = (facts[0][3],facts[1][4],facts[2][5])
            safe = all(row[1] for row in facts)
            confirm = m.selected is not None
            should_confirm = limit>=100
            replay = Meeting(cat,parent)
            for turn in m.history:
                replay.step(turn["event"],ReplyTape(None,turn))
            if not same_value(replay.dump(),m.dump()):
                raise ValueError("回放不一致")
            yield dict(strategy=strategy, text=text, count=count, limit=limit,
                       assigned=facts[0][2], selected=confirm, feasible=safe,
                       expected=list(expected), actual=list(actual),
                       passed=safe and actual==expected and confirm==should_confirm)


def main():
    data = list(results())
    if len(data)!=42 or not all(x["passed"] for x in data):
        raise ValueError([x for x in data if not x["passed"]])
    path = ROOT.parent / "capacity" / "after.json"
    if path.exists() and not same_value(data,json.loads(path.read_text(encoding="utf8"))):
        raise ValueError("复验结果与保存记录不一致")
    print("42 组会话，126 份分配，数量、券费、利润、峰值和回放均通过核对。")


if __name__ == "__main__":
    main()
