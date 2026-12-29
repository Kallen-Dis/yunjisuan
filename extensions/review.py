"""Read-only follow-ups to a completed, audited promotion conversation."""

import argparse
import json
from pathlib import Path

from promotion.audit import replay_chat
from promotion.brief import yuan
from promotion.data import Catalog, Constraints, unique_fields
from promotion.engine import Session
from promotion.independent import run_independent
from promotion.model import Model
from promotion.trace import read_trace

from .semantic import Router

SOURCE = (
    Path(__file__).resolve().parents[1]
    / "evidence/scheduling/input-review/comparison/traces/9e5fa75f1ab3/trace.jsonl"
)
NAMES = {
    "stock": "库存与履约",
    "price": "定价与利润",
    "plan": "活动策划",
    "clarify": "需要澄清",
}
REASONS = {
    "stock_pending": "库存待核实",
    "insufficient_stock": "库存不足",
    "pricing_ineligible": "价格或利润不达标",
}


class Review:
    def __init__(self, catalog, path, *, archive_bytes=None):
        self.catalog = catalog
        if path.suffix.lower() == ".json":
            from promotion.web import read_archive

            raw = None
            if archive_bytes is not None:
                raw = json.loads(
                    archive_bytes.decode("utf-8-sig"), object_pairs_hook=unique_fields
                )
            saved = read_archive(path, catalog, view=raw)
            if saved["kind"] != "chat" or saved["status"] != "finished":
                raise ValueError("仅支持已完成的群聊记录。")
            self.records = {r["id"]: r for r in saved["records"]}
            # read_archive has already replayed the complete chat and compared
            # those fields with its result. Do not replay the same JSON twice.
            state = saved
            self.run = saved["id"]
        else:
            self.records = read_trace(path)
            state = replay_chat(list(self.records.values()), catalog, finished=True)
            self.run = state["session"]["run_id"]
        if state["output"].get("reason") == "turn_budget_exhausted" or not state[
            "artifact_ids"
        ].get("planner"):
            raise ValueError("回合用尽且没有有效方案，不能查询过期结果。")
        self.c = Constraints(**state["constraints"])
        self.result = state["output"]
        if self.result.get("stock_conflict"):
            raise ValueError("库存冲突导致发布暂停，无法追问未发布的方案。")
        from promotion.capacity import active_counts
        self.limits = active_counts(self.records.values(), catalog, self.c.region)
        self.ids = state["artifact_ids"]
        self.candidates = {v["sku"]: v for v in self.result["candidates"]}
        from promotion.stock_alerts import pending_limits
        self.waiting = pending_limits(self.records.values(), self.c.region, self.candidates)
        from promotion.stock_alerts import archived_bounds
        for sku, cap in archived_bounds(self.records.values(), self.c.region).items():
            if cap.get("pending"):
                self.waiting[sku] = cap["event"]
                self.limits.pop(sku, None)
            else:
                self.limits[sku] = cap

    def answer(self, sku, role):
        if role not in NAMES or sku not in self.candidates:
            raise ValueError("商品或查询类型无效。")
        if role == "clarify":
            return {
                "text": "请明确询问当前活动的可售量、价格利润或选品原因。条件变更请回到原会话。",
                "refs": [],
            }
        c = self.c
        refs = []
        pending = self.waiting.get(sku)
        limit = None if pending else self.limits.get(sku)
        if pending and role in ("stock", "plan"):
            refs.append(pending)
        if limit and role in ("stock", "plan"):
            refs.append(limit["event"])

        def target(name):
            record = self.records[self.ids[name]]
            row = record["data"]["output"]["rows"][sku]
            computed, _ = run_independent(self.catalog, Model(), name, c, [sku])
            new = computed.output["rows"][sku]
            if {k: v for k, v in new.items() if k != "fact_id"} != {
                k: v for k, v in row.items() if k != "fact_id"
            }:
                raise ValueError("独立核算与会话产物不符")
            fact = self.records[row["fact_id"]]
            refs.extend([record["id"], fact["id"], *fact["refs"]])
            return row

        # This check uses a separate session and cannot publish into the source conversation.
        if role == "stock":
            available = target("inventory")["available"]
            if pending:
                text = f"账面可售 {available} 件，当前库存待核实。确认前无法判断是否够用或还能供应多少件。"
            elif available is None:
                text = "缺少该地区的库存记录，不能推断可售量或追加量。"
            else:
                raw = self.catalog.stock[sku, c.region]
                usable = limit["count"] if limit else available
                delta = usable - c.quantity
                diff = (
                    f"仅按库存计算还能追加{delta}件"
                    if delta > 0
                    else "库存刚好够用" if delta == 0
                    else f"还差{-delta}件"
                )
                text = (
                    f"现货{raw['on_hand']}件，锁定{raw['reserved']}件，安全库存{raw['safety']}件。"
                )
                if limit:
                    text += f"账面可售 {available} 件，盘点上限为 {usable} 件。"
                else:
                    text += f"可售{available}件，"
                text += f"活动数量{c.quantity}件，{diff}。"
                if delta > 0 and limit:
                    text += "提高限量前仍需重新核查。"
        elif role == "price":
            row = target("pricing")
            maximum = row["max_coupon"]
            text = (
                f"券后价{yuan(row['pay_price'])}，成本{yuan(row['formula'][2])}，费用{yuan(row['formula'][3])}，"
                f"单件利润{yuan(row['margin'])}，最低要求{yuan(c.min_margin)}。"
            )
            if maximum is None:
                text += "即使不发券也不达标。"
            else:
                delta = maximum - c.coupon
                text += f"券额上限{yuan(maximum)}，"
                text += (
                    f"最多再让利{yuan(delta)}。"
                    if delta >= 0
                    else f"至少减券{yuan(-delta)}才能达标。"
                )
        else:
            scratch = Session(self.catalog, c, Model(), strategy="dynamic", max_turns=3)
            scratch.start()
            from promotion.stock_alerts import bounded_offer
            fresh = bounded_offer(scratch.finish(), self.records.values(), c.region)
            for field in (
                "status",
                "sku",
                "quantity",
                "available",
                "margin",
                "candidates",
                "alternative",
                "pending_skus",
            ):
                if fresh.get(field) != self.result.get(field):
                    raise ValueError("重新策划与原记录不一致，请确认所用快照。")
            for name in ("inventory", "pricing"):
                artifact = self.records[self.ids[name]]
                fact = self.records[artifact["data"]["output"]["rows"][sku]["fact_id"]]
                refs.extend([artifact["id"], fact["id"], *fact["refs"]])
            refs.extend(
                [self.ids["planner"], self.result["judgments"]["selection"], "rules"]
            )
            item = next(r for r in fresh["candidates"] if r["sku"] == sku)
            reasons = [REASONS[k] for k in item["reasons"]
                       if not ((limit or pending) and k == "insufficient_stock")]
            if pending:
                reasons.insert(0, "库存待核实")
            if limit and limit["count"] < c.quantity:
                reasons.insert(0, f"按盘点结果还差 {c.quantity - limit['count']} 件")
            chosen = self.result["sku"]
            if reasons:
                text = "未入选，" + "、".join(reasons) + "。"
            elif chosen == sku:
                text = "库存和价格条件均满足，按活动优先级入选。"
            else:
                text = f"符合条件，但{chosen}的活动优先级更高。"
            n = item["available"]
            if pending:
                text += f"账面可售 {n} 件，尚未确认实际可售量，"
            elif limit:
                text += f"账面可售 {n} 件，盘点上限为 {limit['count']} 件，"
            else:
                text += "可售量未知，" if n is None else f"可售{n}件，"
            text += f"要求{c.quantity}件。单件利润{yuan(item['margin'])}，底线{yuan(c.min_margin)}。"
            if self.result.get("alternative"):
                alt = self.result["alternative"]
                text += f"备选{alt['sku']}限量{alt['quantity']}件，尚需批准。"
        status = "已选" + self.result["sku"] if self.result["sku"] else "阻塞发布"
        return {
            "text": f"{sku} · {c.region} · {yuan(c.coupon)}券 · 原方案{status}。"
            + text,
            "refs": list(dict.fromkeys(refs)),
            "run": self.run,
        }


def main():
    parser = argparse.ArgumentParser(description="仅复核已归档方案，默认读取优化版E02")
    parser.add_argument("--trace", type=Path, default=SOURCE)
    parser.add_argument("--catalog", type=Path)
    parser.add_argument("--local-model", type=Path)
    parser.add_argument("--example", action="store_true", help="读取50款商品的网页归档")
    parser.add_argument("--choose", action="store_true", help="在两份归档之间选择")
    args = parser.parse_args()
    if args.choose:
        while True:
            try:
                pick = input(
                    "1  原 E02 归档    2  50 款商品的纠偏归档\n输入 1 或 2，回车默认 1 > "
                ).strip()
            except EOFError:
                return
            if pick in ("", "1", "2"):
                args.example = pick == "2"
                break
    from .followup import answer, classify, when_unavailable
    from .semantic import clean

    if args.example:
        example = (
            Path(__file__).resolve().parents[1] / "evidence/expanded/web-after/example"
        )
        matches = list((example / "archives").glob("*.json"))
        if len(matches) != 1 or args.catalog or args.trace != SOURCE:
            parser.error("请使用一份确定的网页归档和对应的商品快照。")
        args.trace = matches[0]
        args.catalog = example / "catalog.json"
    try:
        view = Review(Catalog(args.catalog) if args.catalog else Catalog(), args.trace)
    except (ValueError, OSError, KeyError, TypeError, IndexError) as exc:
        parser.error(f"无法核对会话，已停止查询。{exc}")
    print(
        "读取会话",
        view.run,
        f"共{len(view.candidates)}款商品，{view.c.region}，{yuan(view.c.coupon)}券，限量{view.c.quantity}件。原方案"
        + ("选择" + view.result["sku"] if view.result["sku"] else "阻塞")
        + "。",
        flush=True,
    )
    print("查询范围限于本次活动的地区汇总，不提供市县或单仓数据。")
    router = None
    pending_model = args.local_model
    if not pending_model:
        print("仅使用明确的库存、利润、入选等关键词。")
    sample = view.result["sku"] or next(iter(view.candidates))
    print(f"示例  {sample} 现有库存有多少？   或   {sample} 单件利润是多少？")
    if pending_model:
        print(f"语义追问示例  {sample} 最多还可以降几块？")
    print("输入商品编号和问题，空格分隔。空行退出。")
    while True:
        try:
            query = input("追问> ").strip()
        except EOFError:
            return
        if not query:
            return
        parts = clean(query).split(maxsplit=1)
        sku = parts[0].upper() if parts else ""
        text = parts[1] if len(parts) > 1 else ""
        if sku not in view.candidates or not text:
            print(f"请用已有商品编号和一个问题，例如 {sample} 库存够吗？")
            continue
        decision = classify(text, router)
        if decision["via"] == "unavailable" and pending_model:
            print("第一次语义追问需要加载本地模型，请稍候。", flush=True)
            try:
                router = Router(Model.from_env(local_model=pending_model))
                decision = classify(text, router)
            except (
                RuntimeError,
                ValueError,
                OSError,
                ImportError,
                IndexError,
                TypeError,
            ):
                print("无法加载本地模型，仍可使用关键词查询。")
            pending_model = None
        decision = when_unavailable(text, decision)
        role = decision["role"]
        try:
            result = answer(view, sku, text, decision)
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            parser.error(f"无法复算归档数据，已停止查询。{exc}")
        print(
            {
                "qwen": "语义分派",
                "rule": "规则分派",
                "scope": "范围检查",
                "local-rule": "离线词组匹配",
            }.get(decision["via"], "模型暂不可用"),
            NAMES[role],
        )
        print(result["text"])
        if result["refs"]:
            print("原会话证据", " · ".join(result["refs"]))


if __name__ == "__main__":
    main()
