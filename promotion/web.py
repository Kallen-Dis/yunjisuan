"""Loopback web frontend for the existing promotion engine."""

import argparse
from copy import deepcopy
from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from threading import RLock
from urllib.parse import urlsplit

from .agents import ROLE_NAMES
from .audit import audit, require
from .brief import explain, session_review, yuan
from .data import Catalog, money, read_json, same_value, unique_fields
from .engine import SESSION_STRATEGIES, Session, trace_metrics
from .independent import run_independent
from .impact import latest_change
from .model import Model
from .trace import read_trace


STATIC = Path(__file__).with_name("web_static")
EVIDENCE = STATIC.parent.parent / "evidence" / "real-model"
SUBMISSION_COMPARISON = EVIDENCE.parent / "final-submission" / "comparison"
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
}


class SessionChanged(ValueError):
    """Another request has advanced or closed the displayed session."""


class BudgetWarning(ValueError):
    """The input can be processed but the revised plan will not fit."""


def read_archive(file, catalog):
    """Treat the timeline as the source of a completed chat, not the display cache."""
    view = read_json(file)
    require(view["id"] == file.stem and view["kind"] in ("chat", "spot")
            and isinstance(view["title"], str) and view["records"], file.name, "历史记录不完整")
    datetime.fromisoformat(view["updated"])
    rows = view["records"]
    if view["kind"] == "chat" and (view["status"] == "finished" or rows[-1]["kind"] == "final"
                                    or view.get("final_id") is not None):
        audit(rows, catalog)
        final = rows[-1]
        result = final["data"]
        session, = [r["data"] for r in rows if r["kind"] == "session"]
        constraints = {}
        for r in rows:
            if r["kind"] == "constraint":
                constraints[r["data"]["field"]] = r["data"]["value"]
        require(session["run_id"] == view["id"] and session["strategy"] == view["strategy"]
                and view["status"] == "finished" and final["id"] == view["final_id"]
                and same_value(result, view["output"]) and same_value(constraints, view["constraints"])
                and result["artifact_ids"] == view["artifact_ids"]
                and result["artifact_ids"].get("planner") == view["artifact_id"],
                file.name, "归档方案、条件或来源与日志不一致")
        metrics = trace_metrics(rows)
        require(all(same_value(view["metrics"][k], value) for k, value in metrics.items())
                and view["remaining"] == session["max_turns"] - metrics["turns"]
                and view["mode"] == session["model_mode"], file.name, "归档统计与调用记录不一致")
        index = {r["id"]: r for r in rows}
        view["review"] = explain(index, view["artifact_id"])
        view["impact"] = latest_change(rows) if view["strategy"] == "reuse" else None
    return {**view, "editable": False}


class Workspace:
    def __init__(self, catalog, model, directory, evidence=EVIDENCE):
        self.catalog = catalog
        self.model = model
        self.directory = Path(directory)
        self.comparison_dir = SUBMISSION_COMPARISON if evidence == EVIDENCE else evidence / "comparison"
        self.comparisons = read_json(self.comparison_dir / "report.json")
        self.reference_stock = evidence / "independent" / "inventory.json"
        self.reference_pricing = evidence / "independent" / "pricing.json"
        self.views = {}
        self.sessions = {}
        self.lock = RLock()
        self.archive_errors = {}
        for file in self.directory.glob("*.json"):
            try:
                saved = read_archive(file, self.catalog)
            except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
                self.archive_errors[file.name] = str(exc)
                continue
            self.views[saved["id"]] = saved

    def meta(self):
        stock = read_json(self.reference_stock)["output"]
        pricing = read_json(self.reference_pricing)["output"]
        return {
            "roles": ROLE_NAMES, "products": list(self.catalog.products.values()),
            "regions": self.catalog.regions, "defaults": asdict(self.catalog.defaults),
            "planner_inputs": {"region": stock["region"], "coupon": pricing["coupon"],
                               "min_margin": pricing["min_margin"]},
            "model": {"mode": self.model.mode, "name": self.model.name},
            "unavailable_archives": sorted(self.archive_errors),
        }

    def save(self, view):
        self.directory.mkdir(parents=True, exist_ok=True)
        file = self.directory / (view["id"] + ".json")
        temporary = file.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps(view, ensure_ascii=False), encoding="utf-8")
            temporary.replace(file)
        except OSError:
            temporary.unlink(missing_ok=True)
            raise
        self.views[view["id"]] = view
        return view

    def history(self):
        fields = ("id", "title", "kind", "updated", "editable")
        with self.lock:
            recent = sorted(self.views.values(), key=lambda view: view["updated"], reverse=True)
            return [{key: view[key] for key in fields} for view in recent]

    def view(self, session_id):
        with self.lock:
            return self.views[session_id]

    def chat_view(self, session):
        plan = session.artifacts.get("planner")
        final = session.trace.index[session.final_id]["data"] if session.final_id else None
        current = final if final is not None else plan.output if plan else None
        constraints = asdict(session.constraints)
        review = session_review(session, plan.id if plan else None)
        return {
            "id": session.trace.run_id, "kind": "chat",
            "title": f'{constraints["region"]}促销决策',
            "editable": final is None, "status": "finished" if final is not None else "active",
            "updated": datetime.now(timezone.utc).isoformat(), "strategy": session.strategy,
            "constraints": constraints, "output": current, "final_id": session.final_id,
            "remaining": session.max_turns - session.turn, "pending": list(session.queue),
            "remaining_steps": session.remaining_steps(), "active_checks": list(session.corrections),
            "artifact_id": plan.id if plan else None, "artifact_ids": session.current_ids(),
            "draft_artifact_ids": session.draft_artifacts, "records": list(session.trace.records),
            "review": review,
            "impact": latest_change(session.trace.records) if session.strategy == "reuse" else None,
            "metrics": session.metrics(), "mode": session.model.mode,
        }

    def create_chat(self, payload):
        strategy = payload.get("strategy", "dynamic")
        if strategy not in SESSION_STRATEGIES:
            raise ValueError("请选择有效的调度策略。")
        with self.lock:
            session = Session(self.catalog, self.catalog.defaults, self.model, strategy, max_turns=24)
            session.start()
            view = self.save(self.chat_view(session))
            self.sessions[session.trace.run_id] = session
            return view

    def apply(self, session_id, payload, *, preview=False):
        with self.lock:
            view = self.views[session_id]
            if not view["editable"]:
                raise SessionChanged("这条记录已归档。")
            session = self.sessions[session_id]
            if "last" in payload and payload["last"] != session.trace.records[-1]["id"]:
                raise SessionChanged("会话已更新。")
            action = payload.get("action")
            if preview and action not in ("conditions", "coupon"):
                raise ValueError("只能预估活动条件或券额调整。")
            if session.turn >= session.max_turns and action != "finish":
                raise ValueError("本次调度回合已用完，请结束并保存记录。")
            # Stage the whole turn together. Model weights and the read-only catalog
            # stay shared. A failed write must not advance the live turn or its revision.
            if not preview:
                session = deepcopy(session, {id(session.model): session.model, id(session.catalog): session.catalog})
            if action == "approve_limit":
                session.apply_event(dict(type="approve_limit", plan_id=payload.get("plan_id"),
                                         sku=payload.get("sku"), quantity=payload.get("quantity")))
            elif action in ("conditions", "coupon"):
                coupon = money(str(payload.get("coupon", "")))
                changes = {"coupon": coupon}
                label = f"将优惠券调整为 {yuan(coupon)}。"
                if action == "conditions":
                    area, quantity = payload.get("region"), payload.get("quantity")
                    if not isinstance(area, str) or area not in self.catalog.regions:
                        raise ValueError("请选择有效的活动地区。")
                    if type(quantity) is not int or not 1 <= quantity <= 999999999:
                        raise ValueError("活动数量应为正整数。")
                    floor = money(str(payload.get("min_margin", "")))
                    changes.update(region=area, quantity=quantity, min_margin=floor)
                    label = (f"调整活动条件：{area}，限量{quantity}件，优惠券{yuan(coupon)}，"
                             f"单件利润至少{yuan(floor)}。")
                estimate = session.preview_update(changes)
                if preview:
                    return estimate
                if not estimate["fits"]:
                    raise ValueError(f"调整需要 {estimate['turns']} 回合，只剩 {estimate['remaining']} 回合，已保留原方案。")
                session.apply_event({"type": "update", "changes": changes, "message": label})
            elif action == "finish":
                plan = session.artifacts.get("planner")
                if plan and plan.output["status"] == "ready":
                    session.apply_event({"type": "confirm", "message": "提交当前促销方案。"})
                session.finish()
            else:
                if action == "stock-demo":
                    plan = session.artifacts.get("planner")
                    sku = (plan.output["sku"] if plan else None) or self.catalog.priority[0]
                    message = f"{sku} 有 500 件，活动可以卖 400 件。"
                elif action == "message":
                    message = payload.get("text")
                    if not isinstance(message, str) or not 1 <= len(message.strip()) <= 500:
                        raise ValueError("请输入 1–500 字的会话消息。")
                    message = message.strip()
                else:
                    raise ValueError("未知的会话操作。")
                event = {"type": "message", "message": message}
                cost = session.preview_message(event)
                if not cost["fits"] and not (payload.get("accept_incomplete") is True and "last" in payload):
                    raise BudgetWarning(f"核实消息并重新策划需要 {cost['turns']} 回合，只剩 {cost['remaining']} 回合。"
                                        "继续发送后，原方案失效，本次只能保存核查记录，无法提交新方案。")
                session.apply_event(event)
            saved = self.save(self.chat_view(session))
            self.sessions[session_id] = session
            return saved

    def spot(self, payload):
        role = payload.get("role")
        if role not in ROLE_NAMES:
            raise ValueError("请选择要抽测的智能体。")
        defaults = self.catalog.defaults
        params = {}
        inputs = {}
        if role == "planner":
            quantity = payload.get("quantity")
            if type(quantity) is not int or not 1 <= quantity <= 2**53 - 1:
                raise ValueError("活动数量须为网页可精确表示的正整数。")
            params = {**self.meta()["planner_inputs"], "quantity": quantity}
            inputs = {"inventory_path": self.reference_stock, "pricing_path": self.reference_pricing}
        elif role == "inventory":
            params = {"region": payload.get("region")}
        else:
            params = {name: money(str(payload.get(name, ""))) for name in ("coupon", "min_margin")}
        skus = [] if role == "planner" else [payload.get("sku")]
        if skus and skus[0] not in self.catalog.products:
            raise ValueError("请选择有效商品。")
        constraints = defaults.update(params, self.catalog.regions)
        with self.lock:
            result, trace = run_independent(self.catalog, self.model, role, constraints, skus, **inputs)
            return self.save({
                "id": trace.run_id, "kind": "spot", "title": f"{ROLE_NAMES[role]}抽测",
                "editable": False, "status": "finished", "updated": datetime.now(timezone.utc).isoformat(),
                "role": role, "constraints": asdict(constraints), "skus": skus,
                "artifact_id": result.id, "output": result.output, "records": trace.records,
                "review": explain(trace.index, result.id) if role == "planner" else None,
                "mode": self.model.mode,
            })

    def comparison_trace(self, run_id):
        run = next((row for row in self.comparisons if row["run_id"] == run_id), None)
        if not run:
            raise KeyError(run_id)
        path = self.comparison_dir / run["trace"]
        return {"id": run_id, "kind": "comparison", "title": f'{run["case"]} {run["name"]}',
                "records": list(read_trace(path).values()), "final_id": run["final_record"]}


def handler_for(workspace):
    class Handler(BaseHTTPRequestHandler):
        def send(self, data, mime, status=200):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def reply(self, value, status=200):
            self.send(json.dumps(value, ensure_ascii=False).encode("utf-8"),
                      "application/json; charset=utf-8", status)

        def do_GET(self):
            path = urlsplit(self.path).path
            parts = path.strip("/").split("/")
            try:
                if path in ASSETS:
                    file, mime = ASSETS[path]
                    self.send((STATIC / file).read_bytes(), mime)
                elif path == "/api/meta":
                    self.reply(workspace.meta())
                elif path == "/api/sessions":
                    self.reply(workspace.history())
                elif parts[:2] == ["api", "sessions"] and len(parts) == 3:
                    self.reply(workspace.view(parts[2]))
                elif path == "/api/comparisons":
                    self.reply(workspace.comparisons)
                elif parts[:2] == ["api", "comparisons"] and len(parts) == 3:
                    self.reply(workspace.comparison_trace(parts[2]))
                else:
                    self.reply({"error": "未找到该页面。"}, 404)
            except KeyError:
                self.reply({"error": "未找到该记录。"}, 404)

        def do_POST(self):
            path = urlsplit(self.path).path
            parts = path.strip("/").split("/")
            try:
                if self.headers.get_content_type() != "application/json":
                    raise ValueError("需要 JSON 请求。")
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 12000:
                    raise ValueError("请求内容为空或超过允许长度。")
                payload = json.loads(self.rfile.read(size), parse_float=Decimal, object_pairs_hook=unique_fields)
                if not isinstance(payload, dict):
                    raise ValueError("请求内容格式无效。")
                if path == "/api/sessions":
                    self.reply(workspace.create_chat(payload), 201)
                elif path == "/api/spot-checks":
                    self.reply(workspace.spot(payload), 201)
                elif parts[:2] == ["api", "sessions"] and len(parts) == 4 and parts[3] in ("events", "preview"):
                    self.reply(workspace.apply(parts[2], payload, preview=parts[3] == "preview"))
                else:
                    self.reply({"error": "未找到该操作。"}, 404)
            except KeyError:
                self.reply({"error": "未找到该记录。"}, 404)
            except SessionChanged as exc:
                self.reply({"error": str(exc), "code": "session_changed"}, 409)
            except BudgetWarning as exc:
                self.reply({"error": str(exc), "code": "incomplete_plan"}, 409)
            except OSError:
                self.reply({"error": "本次操作未保存，原会话未改变。请检查存储空间或文件占用后重试。"}, 500)
            except (InvalidOperation, RecursionError):
                self.reply({"error": "请求中的数字或嵌套层级超出范围。"}, 400)
            except (ValueError, TypeError) as exc:
                self.reply({"error": str(exc)}, 400)

    return Handler


def main(argv=None):
    parser = argparse.ArgumentParser(description="启动电商促销决策答辩网页")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--offline", action="store_true")
    source.add_argument("--local-model", type=Path)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--out", type=Path, default=Path("runs/web"))
    args = parser.parse_args(argv)
    try:
        model = Model.from_env(args.offline, args.local_model)
        workspace = Workspace(Catalog(), model, args.out)
        with ThreadingHTTPServer(("127.0.0.1", args.port), handler_for(workspace)) as server:
            print(f"答辩工作台 http://127.0.0.1:{server.server_port}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError) as exc:
        parser.exit(1, f"网页启动失败：{exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
