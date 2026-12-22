"""Optional offline demonstration. Fixed route and default web sessions are untouched."""
import argparse
from pathlib import Path
from promotion.audit import replay_chat
from promotion.brief import session_review, yuan
from promotion.data import Catalog, money
from promotion.model import Model
from promotion.scenarios import UP, update
from .factor import MODES, TrialSession, check

LABELS = {
    "round-robin": "固定轮询",
    "dynamic": "动态调度",
    "rotation-history": "固定轮询和新复用",
    "dynamic-history": "动态调度和新复用",
    "reuse": "原有动态复用",
}


def evaluate(mode, cap, target):
    cat = Catalog()
    s = TrialSession(cat, cat.defaults, Model(), mode, cap)
    s.start()
    attempted = 0
    details = []
    for delta in (UP["changes"], target):
        estimate = s.preview_update(delta)
        step = dict(changed=bool(estimate["changes"]), needed=estimate["turns"], remaining=estimate["remaining"], accepted=estimate["fits"])
        details.append(step)
        if not step["accepted"]:
            break
        start = s.turn
        s.apply_event(update(**delta))
        check(s.turn == start + step["needed"], "估计回合与实际不符")
        attempted += 1
    review = session_review(s, s.current_ids()["planner"]) if attempted == 2 else None
    result = s.finish()
    replay_chat(s.trace.records, cat, finished=True)
    return s, result, details, review


def show(cap, coupon, floor, quantity, out=None):
    if out is not None:
        out.mkdir(parents=True, exist_ok=False)
    delta = dict(coupon=coupon, min_margin=floor, quantity=quantity)
    print("SIM-001 华东 · 离线业务复算 · 不调用模型")
    print("初始券额20元，限量200件，单件利润底线15元。第一次将券额调至35元。")
    print(f"第二次指定券额{yuan(coupon)}、限量{quantity}件、单件利润底线{yuan(floor)}。")
    print(f"各组上限{cap}回合。未能执行全部变更时，不计为完成。")
    chosen = None
    for mode in MODES:
        s, result, details, review = evaluate(mode, cap, delta)
        if out is not None:
            s.trace.write(out / mode)
        if not review:
            last = details[-1]
            summary = (f"第{len(details)}次变更未执行，需{last['needed']}回合，"
                       f"剩余{last['remaining']}回合，保留上次结果")
        elif result["sku"]:
            summary = f"已执行，选择{result['sku']}，限量{quantity}件，每件利润{yuan(result['margin'])}"
        else:
            summary = "已执行，当前没有满足条件的商品，拦截发布"
        if review and not details[-1]["changed"]:
            summary = summary.replace("已执行", "条件未变，保留原方案")
        print(f"{LABELS[mode]}（{s.turn}回合）  {summary}")
        if mode == "dynamic-history" and review:
            chosen = s, result, review
    if chosen:
        s, result, review = chosen
        records = s.trace.index
        print("\n动态调度和新复用的最后一次判断")
        src = records[s.artifacts["pricing"].id]["refs"][0]
        decision = records[src]
        if decision["kind"] == "reuse":
            label = "按最新利润底线重新判断" if decision["data"].get("operation") == "rescreen" else "恢复相同输入的结果"
            print(f"定价来源 {decision['data']['from']} → {src}，{label}。")
        else:
            print(f"当前定价来自调度 {src}。")
        print(review["summary"])
        for row in review["details"]:
            print(f"  {row['sku']}  {row['reason']}（库存 {row['stock']}，定价 {row['pricing']}）")
        if review["options"]:
            remaining = cap - s.turn
            print(f"终稿前还剩{remaining}回合。以下调整仅供选择，均未采用。")
            options = review["options"] + review.get("extra_options", [])
            for item in sorted(options, key=lambda x: (x["turns"] > remaining, -x["quantity"], -x["coupon"])):
                label = "可执行" if item["turns"] <= remaining else "回合不足"
                print(f"  {label}，需{item['turns']}回合  {item['sku']} 限量{item['quantity']}件，"
                      f"券额{yuan(item['coupon'])}，单件利润{yuan(item['margin'])}。")
        print(f"选品记录 {result['judgments']['selection']}，终稿 {s.final_id}。")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="离线比较五种调度策略，试算不会自动调整活动条件。")
    p.add_argument("--coupon", type=money, default=2000, help="第二次券额，单位元")
    p.add_argument("--floor", type=money, default=2200, help="最低单件利润，单位元")
    p.add_argument("--limit", type=int, default=200, help="第二次限量，默认200件")
    p.add_argument("--cap", type=int, default=6, help="每组总回合数，默认6，最少3")
    p.add_argument("--out", type=Path, help="将五组轨迹保存至新目录")
    a = p.parse_args()
    if a.cap < 3 or a.limit < 1:
        p.error("至少3回合，限量为正整数")
    try:
        show(a.cap, a.coupon, a.floor, a.limit, a.out)
    except FileExistsError:
        p.error("输出目录已存在，请指定新目录，已有记录未覆盖。")
    except OSError as exc:
        p.error(f"无法保存轨迹，{exc}")
