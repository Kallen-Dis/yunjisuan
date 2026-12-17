import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys

from .agents import Agents, Artifact, ROLE_NAMES, ROLES
from .data import Catalog, money, read_json, require_integer
from .engine import CLAIM_ROLES, STRATEGIES, Session
from .evaluation import compare, load_cases, replay
from .model import Model
from .trace import Trace, read_trace, walk_records


def show_json(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def configured_constraints(args, catalog):
    settings = {field: getattr(args, field) for field in asdict(catalog.defaults) if getattr(args, field) is not None}
    for field in ("coupon", "min_margin"):
        if field in settings:
            settings[field] = money(settings[field])
    return catalog.defaults.update(settings, catalog.regions)


def import_standalone(path, role, agents, constraints):
    data = read_json(path)
    output = data["output"]
    if data["role"] != role:
        raise ValueError(f"{path} 不是 {ROLE_NAMES[role]}的结果。")
    if role == "inventory" and output["region"] != constraints.region:
        raise ValueError("独立策划的输入库存区域不匹配。")
    if role == "pricing" and (output["coupon"], output["min_margin"]) != (constraints.coupon, constraints.min_margin):
        raise ValueError("独立策划的输入券额或利润下限不匹配。")
    imported_rows = {}
    for sku, row in output["rows"].items():
        agents.catalog.validate_skus([sku])
        if role == "inventory":
            if row["available"] is not None:
                require_integer("可售量", row["available"])
            status = "pending" if row["available"] is None else "verified"
        else:
            price, coupon, cost, fee = row["formula"]
            for amount in (price, coupon, cost, fee):
                require_integer("金额", amount)
            if (coupon != constraints.coupon or row["pay_price"] != price - coupon
                or row["margin"] != price - coupon - cost - fee
                or row["eligible"] != (row["pay_price"] > 0 and row["margin"] >= constraints.min_margin)):
                raise ValueError(f"商品 {sku} 的导入利润产物不一致。")
            status = "verified"
        evidence = agents.trace.add("evidence", {
            "source": str(path), "locator": f"output.rows.{sku}", "value": row, "source_kind": "supplied_artifact",
        })
        fact_id = agents.fact("supplied_" + role, row, [evidence], status)
        imported_rows[sku] = {**row, "fact_id": fact_id}
    imported = {**output, "rows": imported_rows}
    artifact = agents.trace.add("artifact", {"role": role, "output": imported, "imported": True},
                                [row["fact_id"] for row in imported_rows.values()])
    return Artifact(artifact, imported)


def run_agent(args, catalog, model):
    constraints = configured_constraints(args, catalog)
    trace = Trace()
    agents = Agents(catalog, trace, model)
    event = trace.add("event", {"type": "independent", "source": "user", "constraints": asdict(constraints)})
    fields = {field: trace.add("constraint", {"field": field, "value": value, "version": 1}, [event])
              for field, value in asdict(constraints).items()}
    dispatch = trace.add("dispatch", {"role": args.role, "action": "independent"}, [event])
    if args.role == "planner":
        if not args.inventory or not args.pricing:
            raise ValueError("独立策划需要 --inventory 和 --pricing 两份输入。")
        if args.sku:
            raise ValueError("独立策划从两份输入读取完整商品范围。")
        inventory = import_standalone(args.inventory, "inventory", agents, constraints)
        pricing = import_standalone(args.pricing, "pricing", agents, constraints)
        result = agents.planner(constraints, fields, inventory, pricing, [], dispatch)
    else:
        if args.inventory or args.pricing:
            raise ValueError("--inventory 和 --pricing 用于独立策划。")
        skus = catalog.validate_skus([sku.upper() for sku in args.sku]) if args.sku else catalog.priority
        result = getattr(agents, args.role)(constraints, fields, skus, dispatch)
    path = trace.write(args.out)
    payload = {"role": args.role, "mode": model.mode, "artifact_id": result.id,
               "output": result.output, "trace": str(path)}
    if args.save:
        with args.save.open("x", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
    show_json(payload)


def display_messages(session, start=0):
    for row in session.trace.records[start:]:
        if row["kind"] == "dispatch":
            data = row["data"]
            print(f"[调度 {data['turn']}] {ROLE_NAMES[data['role']]} · {data['action']} · {data['reason']}")
        elif row["kind"] == "message":
            data = row["data"]
            print(f"[{ROLE_NAMES[data['speaker']]}] {data['text']}")


def interactive_event(value):
    command, _, remainder = value.partition(" ")
    if command == "/set":
        field, _, data = remainder.strip().partition(" ")
        if field not in {"region", "quantity", "coupon", "min_margin"} or not data:
            raise ValueError("用法 /set region 华南、/set quantity 200、/set coupon 35 或 /set min_margin 15")
        parsed = data.strip() if field == "region" else int(data) if field == "quantity" else money(data)
        return {"type": "update", "changes": {field: parsed}, "message": value}
    if command == "/claim":
        parts = remainder.split()
        if len(parts) != 3 or parts[0] not in CLAIM_ROLES:
            raise ValueError("用法 /claim stock A 500、/claim quantity A 400 或 /claim margin A 6.00")
        metric, sku, amount = parts
        if metric == "margin":
            claimed = -money(amount[1:]) if amount.startswith("-") else money(amount)
        else:
            claimed = int(amount)
        return {"type": "claim", "claims": [{"sku": sku.upper(), "metric": metric, "claimed": claimed}],
                "message": value}
    if command.startswith("/"):
        raise ValueError("未知命令。可用 /set、/claim 或 /finish。")
    return {"type": "message", "message": value}


def run_chat(args, catalog, model):
    if args.interactive:
        session = Session(catalog, configured_constraints(args, catalog), model, args.strategy, args.max_turns)
        session.start()
        display_messages(session)
        print("可输入群聊消息，用 /set coupon 35 改券、/set region 华南改区域、/finish 结束。")
        while True:
            try:
                value = input("群聊> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                value = "/finish"
            if not value:
                continue
            if value == "/finish":
                session.apply_event({"type": "confirm", "message": "结束讨论，提交当前结论。"})
                break
            start = len(session.trace.records)
            try:
                session.apply_event(interactive_event(value))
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
    show_json({"final_record": session.final_id, "trace": str(path),
               "final": session.finish(), "metrics": session.metrics()})


def add_conditions(parser):
    parser.add_argument("--region")
    parser.add_argument("--quantity", type=int)
    parser.add_argument("--coupon", metavar="元")
    parser.add_argument("--min-margin", metavar="元")


def add_output(parser, default):
    parser.add_argument("--offline", action="store_true", help="使用本地规则说明，不请求模型")
    parser.add_argument("--local-model", type=Path, metavar="目录", help="使用已下载的本地指令模型权重")
    parser.add_argument("--out", type=Path, default=Path(default))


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
    chat.add_argument("--strategy", choices=STRATEGIES, default="dynamic")
    chat.add_argument("--max-turns", type=int, default=9)
    chat.add_argument("--json", action="store_true")
    add_conditions(chat)
    add_output(chat, "runs/chat")
    experiment = commands.add_parser("compare", help="两种策略在同一组案例下对照")
    experiment.add_argument("--case", action="append", default=[])
    experiment.add_argument("--repeat", type=int, default=1)
    experiment.add_argument("--max-turns", type=int, default=9)
    add_output(experiment, "runs/experiments")
    trace = commands.add_parser("trace", help="从一个记录追溯证据")
    trace.add_argument("path", type=Path)
    trace.add_argument("record", nargs="?")
    args = parser.parse_args(argv)
    try:
        if args.command == "trace":
            index = read_trace(args.path)
            root = args.record or next((row["id"] for row in reversed(list(index.values()))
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
                    status = "通过" if item["passed"] else "失败"
                    message = (f"{item['case']} {item['strategy']:12} {status}，调度 {item['turns']} 回合，"
                               f"证据 {item['evidence_valid']}/{item['evidence_total']}")
                    if item["model_mode"] != "offline":
                        tokens = item["total_tokens"] if item["total_tokens"] is not None else "无完整用量"
                        message += (f"，模型 {item['successful_model_calls']}/{item['model_calls']} 次有效，"
                                    f"Token {tokens}")
                    print(message, flush=True)
                print(f"实验输出：{folder}")
                return int(any(not item["passed"] or item["model_verified"] is False for item in reports))
    except (OSError, KeyError, ValueError) as exc:
        print(f"运行失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
