import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys

from .agents import ROLE_NAMES, ROLES, verification_note
from .brief import explain, print_explanation, session_review
from .data import Catalog, money
from .engine import CLAIM_ROLES, SESSION_STRATEGIES, Session
from .evaluation import compare, load_cases, replay
from .model import Model
from .grounding import assess_explanations
from .independent import run_independent
from .trace import read_trace, walk_records


def show_json(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def configured_constraints(args, catalog):
    settings = {field: getattr(args, field) for field in asdict(catalog.defaults) if getattr(args, field) is not None}
    for field in ("coupon", "min_margin"):
        if field in settings:
            settings[field] = money(settings[field])
    return catalog.defaults.update(settings, catalog.regions)


def run_agent(args, catalog, model):
    constraints = configured_constraints(args, catalog)
    result, trace = run_independent(
        catalog, model, args.role, constraints, args.sku, args.inventory, args.pricing,
    )
    path = trace.write(args.out)
    payload = {"role": args.role, "mode": model.mode, "artifact_id": result.id,
               "output": result.output, "trace": str(path)}
    payload.update(assess_explanations(trace.records, model.mode))
    if args.role == "planner":
        payload["review"] = explain(trace.index, result.id)
    if args.save:
        with args.save.open("x", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
    show_json(payload)


def business_summary(output):
    """Display the underlying artifact even if the model's wording is incomplete."""
    if "resolutions" in output:
        return "；".join(verification_note(r) for r in output["resolutions"])
    if "rows" in output:
        parts = []
        for sku, row in output["rows"].items():
            if "margin" in row:
                value = f"利润 {row['margin']/100:.2f} 元，" + ("达标" if row["eligible"] else "未达标")
            else:
                value = "库存待核实" if row["available"] is None else f"可售 {row['available']} 件"
            parts.append(f"{sku} {value}")
        return "；".join(parts)
    if output["status"] == "ready":
        return f"{output['sku']} 限量 {output['quantity']} 件，单件利润 {output['margin']/100:.2f} 元"
    return "无符合条件的商品，无法发布"


def conflict_summary(conflict):
    status = "盘点结果待核实"
    if not conflict.get("pending"):
        minimum = min(item["count"] for item in conflict["reports"])
        status = f"盘点消息中最低为 {minimum} 件，低于活动限量 {conflict['requested']} 件"
    return (f"暂停发布。商品 {conflict['sku']} 的库存记录显示可售 {conflict['snapshot']} 件，"
            f"{status}。请核对库存，消息未改写原始记录。")


def inventory_checks(session, results):
    """A rejection against the ledger does not cancel a lower stock ceiling."""
    from .capacity import active_counts
    counts = active_counts(session.trace.records, session.catalog, session.constraints.region)
    for result in results:
        cap = counts.get(result["sku"])
        if (result["metric"] == "stock" and cap and cap["event"] == result["event"]
                and cap["count"] == result["claimed"]):
            yield (f"{result['sku']} 账面可售 {result['verified']} 件（{result['proof']}），"
                   f"本次按盘点反馈限制为 {cap['count']} 件（{cap['event']}），库存表不变")
        else:
            yield verification_note(result)


def reviewed_plan(session, plan_id):
    from .capacity import annotate
    review = session_review(session, plan_id)
    if review:
        out = session.trace.index[plan_id]["data"]["output"]
        # Use the same cap and conflict explanation as the workbench. The
        # underlying inventory artifact remains a snapshot of the ledger.
        view = dict(kind="chat", records=session.trace.records, constraints=out["constraints"],
                    output=out, review=review)
        annotate(view, session.catalog)
        if view.get("stock_limits"):
            review["limits"] = view["stock_limits"]
    return review


def display_messages(session, start=0):
    from .stock_alerts import held_candidates
    held = held_candidates(session.trace.records)
    for row in session.trace.records[start:]:
        if row["kind"] == "dispatch":
            data = row["data"]
            print(f"[调度 {data['turn']}] {ROLE_NAMES[data['role']]} · {data['action']} · {data['reason']}")
        elif row["kind"] == "event":
            for pos, first in row["data"].get("repeat_of", []):
                print(f"[重复主张] 第 {pos} 项与第 {first} 项相同，合并核查")
            if not row["data"].get("prior_checks"):
                continue
            for ref in row["data"]["prior_checks"]:
                if not ref:
                    continue
                check = session.trace.index[ref]["data"]
                print(f"[重复主张] {check['sku']} · 沿用核查 {ref} · {check['status']}")
        elif row["kind"] == "reuse":
            data = row["data"]
            action = "利润底线重新筛选" if data.get("operation") == "rescreen" else "历史复用"
            print(f"[{action}] {ROLE_NAMES[data['role']]} · {data['from']} · {data['inputs']}")
        elif row["kind"] == "resolution" and row["data"].get("clauses"):
            for item in row["data"]["clauses"]:
                print(f"[待澄清] {item['text']} · {item['reason']}")
        elif row["kind"] == "message":
            data = row["data"]
            output = session.trace.index[row["refs"][0]]["data"]["output"]
            if row["refs"][0] in held:
                conflict = held[row["refs"][0]]
                print("[活动策划] " + conflict_summary(conflict))
                continue
            if output.get("resolutions") and data["speaker"] == "inventory":
                checks = inventory_checks(session, output["resolutions"])
                print("[库存与履约 · 账面核对] " + "；".join(checks))
            elif data["origin"] == "llm":
                print(f"[{ROLE_NAMES[data['speaker']]} · 核实结果] {business_summary(output)}")
            else:
                print(f"[{ROLE_NAMES[data['speaker']]}] {data['text']}")
            if data["speaker"] == "planner":
                print_explanation(reviewed_plan(session, row["refs"][0]))
            for entry in output.get("limit_reviews", []):
                label = {"price_blocked": "价格或利润不达标", "different_limit": "与正式限量不一致",
                         "lower_priority": "其他商品优先", "matches_plan": "符合当前方案"}
                print(f"[策划核验] {entry['sku']} 建议 {entry['quantity']} 件，{label[entry['status']]}")


def parse_count(value):
    digits = value.removeprefix("+")
    if not digits.isascii() or not digits.isdecimal():
        raise ValueError("件数须用十进制整数表示。")
    return int(digits)


def interactive_event(value):
    command, _, remainder = value.partition(" ")
    if command == "/set":
        parts = remainder.split()
        if not parts or len(parts) % 2:
            raise ValueError("每个条件需要一个值，例如 /set quantity 200 coupon 20")
        changes = {}
        for field, data in zip(parts[::2], parts[1::2]):
            if field not in {"region", "quantity", "coupon", "min_margin"}:
                raise ValueError("可设置 region、quantity、coupon 或 min_margin")
            if field in changes:
                raise ValueError(f"同一次调整不能重复指定 {field}")
            changes[field] = data if field == "region" else parse_count(data) if field == "quantity" else money(data)
        return {"type": "update", "changes": changes, "message": value}
    if command == "/claim":
        parts = remainder.split()
        if len(parts) != 3 or parts[0] not in CLAIM_ROLES:
            raise ValueError("用法 /claim stock A 500、/claim quantity A 400 或 /claim margin A 6.00")
        metric, sku, amount = parts
        if metric == "margin":
            if amount.startswith("-+"):
                raise ValueError("利润只能带一个正负号。")
            claimed = -money(amount[1:]) if amount.startswith("-") else money(amount)
        else:
            claimed = parse_count(amount)
        return {"type": "claim", "claims": [{"sku": sku.upper(), "metric": metric, "claimed": claimed}],
                "message": value}
    if command.startswith("/"):
        raise ValueError("未知命令。可用 /set、/claim 或 /finish。")
    return {"type": "message", "message": value}


def read_line(prompt):
    try:
        return input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        raise ValueError("输入中断，未提交当前方案。请用 /finish 明确结束讨论。") from None


def interactive_messages(areas):
    """Keep a warehouse heading and the rows below in one scoped event."""
    from .claims import CLAIM_POLICY, HEADING, WIDTH, confirmed, notice, unknown_heading

    while True:
        value = read_line("群聊> ")
        if not value or value.startswith("/"):
            yield value
            continue
        title = HEADING.match(value.translate(WIDTH))
        if title:
            label = title["label"].strip("【】[] ")
            if (title[0].rstrip().endswith((":", "：", "】", "]"))
                    and ("仓" in label or any(area in label for area in areas)
                         or notice(label, CLAIM_POLICY) or confirmed(label, CLAIM_POLICY)
                         or unknown_heading(title, CLAIM_POLICY))):
                lines = [value]
                while True:
                    line = read_line("分组库存（空行发送）> ")
                    if not line or line.startswith("/"):
                        break
                    lines.append(line)
                yield "\n".join(lines)
                if line:
                    yield line
                continue
        yield value


def run_chat(args, catalog, model):
    if args.interactive:
        session = Session(catalog, configured_constraints(args, catalog), model, args.strategy, args.max_turns)
        session.start()
        display_messages(session)
        print("可输入群聊消息，用 /set coupon 35 改券、/set region 华南 quantity 150 同时调整地区和限量、/finish 结束。")
        for value in interactive_messages(catalog.regions):
            if not value:
                continue
            if value == "/finish":
                session.apply_event({"type": "confirm", "message": "结束讨论，提交当前结论。"})
                break
            start = len(session.trace.records)
            try:
                event = interactive_event(value)
                if event["type"] == "update":
                    cost = session.preview_update(event["changes"])
                    if not cost["fits"]:
                        print(f"调整需要 {cost['turns']} 回合，只剩 {cost['remaining']} 回合，已保留原方案。")
                        continue
                else:
                    cost = session.preview_message(event)
                    if not cost["fits"]:
                        print(f"核实消息并重新策划需要 {cost['turns']} 回合，只剩 {cost['remaining']} 回合。"
                              "继续后原方案失效，无法提交新方案。")
                        answer = read_line("仍发送并保存未完成记录？[y/N] ").lower()
                        if answer not in ("y", "yes", "是"):
                            print("消息未发送，保留原方案。")
                            continue
                session.apply_event(event)
            except ValueError as exc:
                print(f"输入有误：{exc}", file=sys.stderr)
                continue
            display_messages(session, start)
            if session.find_actions() and session.turn >= session.max_turns:
                print("已达到调度预算，保存当前处置结果。")
                break
        session.finish()
    else:
        if any(getattr(args, field) is not None for field in asdict(catalog.defaults)):
            raise ValueError("自定义活动条件请使用 --interactive。")
        case = load_cases().get(args.case or "E01")
        if case is None:
            raise ValueError(f"未知案例：{args.case}")
        session = replay(case, catalog, model, args.strategy, args.max_turns)
        if not args.json:
            display_messages(session)
    path = session.trace.write(args.out)
    result = {"final_record": session.final_id, "trace": str(path),
              "final": session.finish(), "metrics": session.metrics()}
    result["metrics"].update(assess_explanations(session.trace.records, model.mode))
    if result["final"].get("stock_conflict"):
        result["review"] = {"summary": conflict_summary(result["final"]["stock_conflict"])}
    elif result["final"]["finish_reason"] == "turn_budget_exhausted":
        result["remaining_steps"] = session.remaining_steps()
    else:
        result["review"] = reviewed_plan(session, session.current_ids()["planner"])
    show_json(result)


def add_conditions(parser):
    parser.add_argument("--region")
    parser.add_argument("--quantity", type=parse_count)
    parser.add_argument("--coupon", metavar="元")
    parser.add_argument("--min-margin", metavar="元")


def add_output(parser, default):
    parser.add_argument("--offline", action="store_true", help="使用本地规则说明，不请求模型")
    parser.add_argument("--local-model", type=Path, metavar="目录", help="使用已下载的本地指令模型权重")
    parser.add_argument("--out", type=Path, default=Path(default))


def trace_source(path):
    if path.suffix.lower() != ".json":
        return read_trace(path), None
    from .web import Workspace
    from .joint import process

    joint = path.parent.name == "joint"
    parent = path.parent.parent / path.name if joint else path
    w = Workspace(Catalog(), Model(), parent.parent, archive=parent)
    key = parent.stem
    if w.archive_errors or key not in w.views:
        detail = next(iter(w.archive_errors.values()), "未找到会话")
        raise ValueError(f"归档核验失败，请检查原始会话及关联记录。{detail}")
    view = w.views[key]
    if joint:
        # Request an audited snapshot only, without projecting later stock reports.
        if key not in w.combinations or not path.is_file():
            raise ValueError("未找到对应的组合记录。")
        view = process(w, {"session": key}, single=(view["constraints"]["region"], None, {}))
    root = view.get("conclusion") or view.get("final_id") or view.get("artifact_id")
    return {row["id"]: row for row in view["records"]}, root


def main(argv=None):
    if hasattr(sys.stdin, "reconfigure") and not sys.stdin.isatty():
        sys.stdin.reconfigure(encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="电商促销多智能体系统")
    commands = parser.add_subparsers(dest="command", required=True)
    independent = commands.add_parser("agent", help="独立运行指定业务角色")
    independent.add_argument("role", choices=ROLES)
    independent.add_argument("--sku", action="append", default=[])
    independent.add_argument("--inventory", type=Path)
    independent.add_argument("--pricing", type=Path)
    independent.add_argument("--save", type=Path)
    add_conditions(independent)
    add_output(independent, "runs/agents")
    chat = commands.add_parser("chat", help="运行群聊或复现单个案例")
    chat_mode = chat.add_mutually_exclusive_group()
    chat_mode.add_argument("--case")
    chat_mode.add_argument("--interactive", action="store_true")
    chat.add_argument("--strategy", choices=SESSION_STRATEGIES, default="dynamic")
    chat.add_argument("--max-turns", type=int, default=9)
    chat.add_argument("--json", action="store_true")
    add_conditions(chat)
    add_output(chat, "runs/chat")
    experiment = commands.add_parser("compare", help="两种策略在同一组案例下对照")
    experiment.add_argument("--case", action="append", default=[])
    experiment.add_argument("--repeat", type=int, default=1)
    experiment.add_argument("--max-turns", type=int, default=9)
    add_output(experiment, "runs/experiments")
    trace = commands.add_parser("trace", help="从命令行 JSONL 或工作台 JSON 追溯证据")
    trace.add_argument("path", type=Path)
    trace.add_argument("record", nargs="?")
    args = parser.parse_args(argv)
    try:
        if args.command == "trace":
            index, saved = trace_source(args.path)
            root = args.record or saved or next((row["id"] for row in reversed(list(index.values()))
                                        if row["kind"] in {"final", "artifact"}), None)
            if root not in index:
                raise ValueError("找不到指定记录。")
            show_json(walk_records(index, root))
        else:
            catalog = Catalog()
            model = Model.from_env(args.offline, args.local_model)
            if args.command == "agent":
                run_agent(args, catalog, model)
            elif args.command == "chat":
                run_chat(args, catalog, model)
            else:
                cases = load_cases()
                unknown = set(args.case) - cases.keys()
                if unknown:
                    raise ValueError(f"未知案例：{', '.join(sorted(unknown))}")
                selected = [cases[key] for key in dict.fromkeys(args.case)] if args.case else list(cases.values())
                folder, reports = compare(selected, catalog, model, args.out, args.repeat, args.max_turns)
                for item in reports:
                    if item["status"] == "invalid_trace":
                        print(item["case"], item["strategy"], " | ".join(item["failures"]))
                        continue
                    status = "通过" if item["passed"] else "失败"
                    message = (f"{item['case']} {item['strategy']:12} {status}，调度 {item['turns']} 回合，"
                               f"证据 {item['evidence_valid']}/{item['evidence_total']}")
                    if item["model_mode"] != "offline":
                        tokens = item["total_tokens"] if item["total_tokens"] is not None else "无完整用量"
                        verdict = "通过" if item["model_verified"] else "未通过"
                        message += (f"，模型核验{verdict}，说明完整 {item['complete_model_calls']}/{item['model_calls']}，"
                                    f"漏答 {item['incomplete_model_calls']}，回退 {item['failed_model_calls']}，Token {tokens}")
                    print(message, flush=True)
                print(f"实验输出：{folder}")
                return int(any(not item["passed"] or item["model_verified"] is False for item in reports))
    except (OSError, KeyError, ValueError) as exc:
        print(f"运行失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
