"""Replay the paired live conversations without loading any model weights."""

from pathlib import Path
from .data import read_json, Catalog, same_value
from .joint import Meeting, ReplyTape, require, make_parent
from .model import Model

ROOT = Path(__file__).resolve().parents[1] / "evidence" / "joint"
EVENTS = [
    ("conditions", dict(quantity=400, hold=32, held_sku="B")),
    ("message", "仓库说B还剩五百件，先按四百件卖吧"),
    ("conditions", dict(region="华南", hold=0)),
    ("conditions", dict(slots=4)),
    ("conditions", dict(preference="想尽可能多挣点")),
    ("conditions", dict(preference="希望这批货匀着卖")),
    ("choose", "saving"),
    ("finish", None),
]


def report_parent(view, strategy, budget):
    """Rebuild the workbench settings used to collect the report sessions."""
    base = make_parent(view, view["records"][-1]["id"], strategy, budget)
    base.update(
        review_policy=78, capacity_version=1, confirmed_only=5,
        comparison_version=1, allocation_check=1, trace_version=1,
        coordination_version=1, dispute_version=3,
    )
    return base


def audit(strategy):
    folder = ROOT / "current"
    p = read_json(folder / f"{strategy}-parent.json")
    r = read_json(folder / f"{strategy}.json")
    require(p["strategy"] == strategy and p["output"]["sku"] == "A", "来源会话错误")
    base = report_parent(p, strategy, 60)
    require(same_value(base, r["parent"]), "来源条件或产物不匹配")
    m = Meeting(Catalog(), base)
    rules = Meeting(Catalog(), base)
    facts = []
    for i, ((kind, value), log) in enumerate(zip(EVENTS, r["history"], strict=True)):
        event = dict(kind=kind, value=value) if value is not None else dict(kind=kind)
        require(same_value(event, log["event"]), "预设干预和实际记录不同")
        m.step(event, ReplyTape(None, log))
        rules.step(event, ReplyTape(Model()))
        facts.append((m.goal, m.turns, m.selected))
        require(same_value(m.options, rules.options), "模型影响了可行集合")
        if i == 0:
            require(m.selected["profit"] == 1066000 and m.rows["B"]["free"] == 178, "初稿复核失败")
            active = m.active.copy()
        if i == 1:
            require(m.selected == facts[0][2] and m.req.quantity == 400, "错误消息传播")
        if i == 2:
            require(
                not m.selected
                and [(t["slots"], t["increase"]) for t in m.paths] == [(3, 50000), (4, 0)],
                "换仓调整错误",
            )
            require(
                m.active["inventory"] != active["inventory"]
                and m.active["pricing"] == active["pricing"],
                "失效范围不符",
            )
        if i in (4, 5):
            require(
                rules.goal is None
                and m.issue == "suggestion"
                and m.goal == ("profit" if i == 4 else "balance"),
                "目标分流不符",
            )
        if i == 5:
            require(m.selected["peak"] == 100, "峰值不符")
    require(same_value(m.dump(), r), "回放结果不一致")
    seen = set()
    resolutions = []
    active = 0
    for t in r["records"]:
        require(t["id"] not in seen and set(t["refs"]) <= seen, "证据断链")
        seen.add(t["id"])
        if t["kind"] == "dispatch" and t["data"]["active"]:
            active += 1
        if t["kind"] == "message":
            obj = t["data"]["value"]
            if isinstance(obj, dict) and "claimed" in obj:
                resolutions.append((obj["metric"], obj["claimed"], obj["verified"], obj["status"]))
    require(resolutions == [("stock", 500, 210, "拒绝"), ("quantity", 400, 178, "拒绝")], "两项处置不符")
    require(active == 27 and m.turns == (27 if strategy == "dynamic" else 45), "调度结果不符")
    final = r["records"][-1]["data"]
    require(
        final["approved"]
        and final["pending"] == ["E"]
        and m.selected["units"] == dict(A=120, B=40, C=110, D=130)
        and m.selected["profit"] == 958000
        and m.selected["spend"] == 840000,
        "终稿不符",
    )
    calls = [c for h in m.history for c in h["calls"]]
    require(len(calls) == 5 and not any(c.get("failed") for c in calls)
            and sum(c["inputs"] for c in calls) == 597 and sum(c["outputs"] for c in calls) == 12,
            "组合模型用量与第 8.3 节不符")
    print(
        strategy,
        "组合回合",
        m.turns,
        "有效",
        active,
        "调用",
        len(calls),
        "输入",
        sum(c["inputs"] for c in calls),
        "输出",
        sum(c["outputs"] for c in calls),
        "单品另计",
        p["metrics"]["total_tokens"],
        "终稿",
        r["conclusion"],
    )
    return [(g, selected) for g, turns, selected in facts]


def main():
    require(audit("dynamic") == audit("round-robin"), "两侧业务方案不一致")
    print(
        "全部八次输入逐一核验通过。两种隐含偏好仅使用规则时都待澄清，模型给出建议后仍需用户选择。"
    )


if __name__ == "__main__":
    main()
