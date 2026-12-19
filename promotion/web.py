"""Loopback web frontend for the existing promotion engine."""

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from threading import RLock
from urllib.parse import urlsplit

from .agents import ROLE_NAMES
from .brief import explain
from .data import Catalog, money, read_json
from .engine import SESSION_STRATEGIES, Session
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
        for file in self.directory.glob("*.json"):
            saved = read_json(file)
            self.views[saved["id"]] = {**saved, "editable": False}

    def meta(self):
        stock = read_json(self.reference_stock)["output"]
        pricing = read_json(self.reference_pricing)["output"]
        return {
            "roles": ROLE_NAMES, "products": list(self.catalog.products.values()),
            "regions": self.catalog.regions, "defaults": asdict(self.catalog.defaults),
            "planner_inputs": {"region": stock["region"], "coupon": pricing["coupon"],
                               "min_margin": pricing["min_margin"]},
            "model": {"mode": self.model.mode, "name": self.model.name},
        }

    def save(self, view):
        self.directory.mkdir(parents=True, exist_ok=True)
        file = self.directory / (view["id"] + ".json")
        temporary = file.with_suffix(".tmp")
        temporary.write_text(json.dumps(view, ensure_ascii=False), encoding="utf-8")
        temporary.replace(file)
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
        review = explain(session.trace.index, plan.id if plan else None)
        if review and session.history and final is None:
            for option in review["options"]:
                # Region and profit floor stay fixed in these previews. Only a new
                # coupon without a matching artifact costs a pricing turn.
                proposed = session.constraints.update({"coupon": option["coupon"]}, self.catalog.regions)
                reprice = option["cut_coupon"] and not session.history.has_exact("pricing", proposed)
                option["turns"] = 1 + int(bool(reprice))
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

    def apply(self, session_id, payload):
        with self.lock:
            view = self.views[session_id]
            if not view["editable"]:
                raise ValueError("这条记录已归档，请开启新会话继续演示。")
            session = self.sessions[session_id]
            if "last" in payload and payload["last"] != session.trace.records[-1]["id"]:
                raise ValueError("会话已更新，请刷新并核对最新方案后再操作。")
            action = payload.get("action")
            if session.turn >= session.max_turns and action != "finish":
                raise ValueError("本次调度回合已用完，请结束并保存记录。")
            if action == "approve_limit":
                session.apply_event(dict(type="approve_limit", plan_id=payload.get("plan_id"),
                                         sku=payload.get("sku"), quantity=payload.get("quantity")))
            elif action == "conditions":
                area, quantity = payload.get("region"), payload.get("quantity")
                if not isinstance(area, str) or area not in self.catalog.regions:
                    raise ValueError("请选择有效的活动地区。")
                if type(quantity) is not int or not 1 <= quantity <= 999999999:
                    raise ValueError("活动数量应为正整数。")
                coupon = money(str(payload.get("coupon", "")))
                floor = money(str(payload.get("min_margin", "")))
                changes = dict(region=area, quantity=quantity, coupon=coupon, min_margin=floor)
                label = (f"调整活动条件：{area}，限量{quantity}件，优惠券{coupon / 100:g}元，"
                         f"单件利润至少{floor / 100:g}元。")
                session.apply_event({"type": "update", "changes": changes, "message": label})
            elif action == "coupon":
                coupon = money(str(payload.get("coupon", "")))
                session.apply_event({"type": "update", "changes": {"coupon": coupon},
                                     "message": f"将优惠券调整为 {coupon / 100:g} 元。"})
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
                session.apply_event({"type": "message", "message": message})
            return self.save(self.chat_view(session))

    def spot(self, payload):
        role = payload.get("role")
        if role not in ROLE_NAMES:
            raise ValueError("请选择要抽测的智能体。")
        defaults = self.catalog.defaults
        params = {}
        inputs = {}
        if role == "planner":
            params = {**self.meta()["planner_inputs"], "quantity": payload.get("quantity")}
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
                payload = json.loads(self.rfile.read(size))
                if not isinstance(payload, dict):
                    raise ValueError("请求内容格式无效。")
                if path == "/api/sessions":
                    self.reply(workspace.create_chat(payload), 201)
                elif path == "/api/spot-checks":
                    self.reply(workspace.spot(payload), 201)
                elif parts[:2] == ["api", "sessions"] and len(parts) == 4 and parts[3] == "events":
                    self.reply(workspace.apply(parts[2], payload))
                else:
                    self.reply({"error": "未找到该操作。"}, 404)
            except KeyError:
                self.reply({"error": "未找到该记录。"}, 404)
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
