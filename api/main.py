# -*- coding: utf-8 -*-
"""跨境电商 Agent 平台 HTTP 入口（组合根）。

标准库 ThreadingHTTPServer，零第三方依赖；只做协议解析、错误映射与路由分派，
业务能力全部在 `contexts/` 各限界上下文中，跨上下文装配在 `composition/`，共享能力在 `shared/`。
"""
from __future__ import annotations

import json
import mimetypes
import sys
import time
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from api.routes import acceptance as acceptance_routes
from api.routes import admin as admin_routes
from api.routes import agents as agents_routes
from api.routes import chat as chat_routes
from api.routes import datalab as datalab_routes
from api.routes import health as health_routes
from api.routes import maintenance as maintenance_routes
from api.routes import overview as overview_routes
from api.routes import refresh as refresh_routes
from api.routes import research as research_routes
from api.routes import roles as roles_routes
from api.routes import static as static_routes
from contracts.agent import AgentError
from shared import __version__
from shared.infrastructure.database import init_db
from shared.infrastructure.erp import ERPError
from shared.infrastructure import runtime_config

ALLOWED_ORIGINS = "*"


class ApiHandler(BaseHTTPRequestHandler):
    server_version = "DianshangAgent/2.0"
    protocol_version = "HTTP/1.1"

    def _send(self, status: int, body: bytes, content_type: str, extra_headers: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", ALLOWED_ORIGINS)
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Role, X-Approver-Identity")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, obj: dict) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8", {"Cache-Control": "no-store"})

    def _error(self, status: int, code: str, message: str, agent: str | None = None, action: str | None = None,
               extra_headers: dict | None = None) -> None:
        payload = {"ok": False, "error": {"code": code, "message": message}, "request_id": uuid.uuid4().hex[:16]}
        if agent is not None:
            payload["agent"] = agent
        if action is not None:
            payload["action"] = action
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Cache-Control": "no-store"}
        if extra_headers:
            headers.update(extra_headers)
        self._send(status, body, "application/json; charset=utf-8", headers)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > 2 * 1024 * 1024:
            raise AgentError("PAYLOAD_TOO_LARGE", "请求体过大（上限 2MB）", 413)
        raw = self.rfile.read(length)
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise AgentError("INVALID_JSON", "请求体不是合法的 JSON", 400)
        if not isinstance(data, dict):
            raise AgentError("INVALID_PAYLOAD", "请求体必须是 JSON 对象", 400)
        return data

    def _identity_headers(self) -> tuple[str | None, str | None]:
        return self.headers.get("X-Role"), self.headers.get("X-Approver-Identity")

    # ---------------- GET ----------------
    def do_OPTIONS(self) -> None:  # noqa: N802
        self._send(204, b"", "text/plain")

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        try:
            if path == "/api/health":
                return self._json(200, health_routes.health_payload(__version__))
            if path == "/api/llm/status":
                return self._json(200, health_routes.llm_status_payload())
            if path == "/api/agents":
                return self._json(200, agents_routes.agents_payload())
            if path == "/api/roles":
                role, approver = self._identity_headers()
                return self._json(200, roles_routes.catalog_payload(role, approver))
            if path == "/api/role-options":
                return self._json(200, roles_routes.options_payload())
            if path == "/api/admin/config":
                role, approver = self._identity_headers()
                return self._json(200, admin_routes.config_payload(role, approver))
            if path == "/api/maintenance/status":
                role, approver = self._identity_headers()
                return self._json(200, maintenance_routes.status_payload(role, approver))
            if path == "/api/overview":
                return self._json(200, overview_routes.overview_payload())
            if path == "/api/chat/history":
                sid = (query.get("session_id") or [""])[0]
                if not sid:
                    return self._error(400, "INVALID_PAYLOAD", "缺少 session_id")
                try:
                    limit = int((query.get("limit") or ["100"])[0] or 100)
                except ValueError:
                    return self._error(400, "INVALID_PAYLOAD", "limit 必须为整数")
                return self._json(200, chat_routes.history_payload(sid, limit))
            if path == "/api/acceptance/last":
                return self._json(200, acceptance_routes.last_payload())
            if path == "/api/research/markdown":
                rid = (query.get("run_id") or [""])[0]
                return self._json(200, research_routes.markdown_payload(rid))
            if path == "/data-lab/knowledge/status":
                return self._json(200, datalab_routes.knowledge_status_payload(self.headers.get("X-API-Key")))
            if path == "/data-lab/documents":
                return self._json(200, datalab_routes.documents_payload(self.headers.get("X-API-Key")))
            if path.startswith("/data-lab/documents/"):
                name = unquote(path[len("/data-lab/documents/"):])
                return self._json(200, datalab_routes.document_payload(name, self.headers.get("X-API-Key")))
            if path == "/data-lab/warehouse/tables":
                return self._json(200, datalab_routes.warehouse_tables_payload(self.headers.get("X-API-Key")))
            if path.startswith("/api/"):
                return self._error(404, "NOT_FOUND", f"未知接口：{path}")
            return self._serve_static(path)
        except ERPError as exc:
            return self._error(503 if exc.status in (0, 503) else (exc.status or 502), "ERP_UNAVAILABLE", f"ERP 接口暂不可用：{exc.message}")
        except AgentError as exc:
            extra = {"Retry-After": "1"} if exc.code == "RATE_LIMITED" else None
            return self._error(exc.http_status, exc.code, exc.message, extra_headers=extra)
        except BrokenPipeError:
            return
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return self._error(500, "INTERNAL_ERROR", f"服务内部错误：{type(exc).__name__}")

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    # ---------------- POST ----------------
    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        agent_id = action = None
        try:
            body = self._read_json()
            role_h, approver_h = self._identity_headers()
            if path.startswith("/api/agent/"):
                agent_id = path[len("/api/agent/"):].strip("/")
                action = body.get("action") or ""
                return self._json(200, agents_routes.call_agent(agent_id, body, role_h, approver_h))
            if path == "/api/admin/config":
                return self._json(200, admin_routes.update_payload(body, role_h, approver_h))
            if path == "/api/maintenance/actions":
                return self._json(200, maintenance_routes.actions_payload(body, role_h, approver_h))
            if path == "/data-lab/knowledge/search":
                return self._json(200, datalab_routes.knowledge_search_payload(body, self.headers.get("X-API-Key")))
            if path == "/api/acceptance/run":
                acceptance_routes.require_run_permission(role_h, approver_h)
                return self._json(200, acceptance_routes.run_payload(body))
            if path == "/api/refresh":
                refresh_routes.require_refresh_permission(role_h, approver_h)
                return self._json(200, refresh_routes.refresh_payload(body))
            if path.startswith("/api/"):
                return self._error(404, "NOT_FOUND", f"未知接口：{path}")
            return self._error(405, "METHOD_NOT_ALLOWED", "静态资源仅支持 GET")
        except AgentError as exc:
            extra = {"Retry-After": "1"} if exc.code == "RATE_LIMITED" else None
            return self._error(exc.http_status, exc.code, exc.message, agent_id, action, extra_headers=extra)
        except ERPError as exc:
            return self._error(503, "ERP_UNAVAILABLE", f"ERP 接口暂不可用：{exc.message}", agent_id, action)
        except BrokenPipeError:
            return
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return self._error(500, "INTERNAL_ERROR", f"服务内部错误：{type(exc).__name__}", agent_id, action)

    # ---------------- 静态资源 ----------------
    def _serve_static(self, path: str) -> None:
        target, status, message = static_routes.resolve_static(path)
        if target is None:
            if status == 403:
                return self._error(403, "FORBIDDEN", message)
            return self._error(404, "NOT_FOUND", message)
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if target.suffix == ".js":
            ctype = "application/javascript; charset=utf-8"
        elif target.suffix == ".css":
            ctype = "text/css; charset=utf-8"
        elif target.suffix == ".html":
            ctype = "text/html; charset=utf-8"
        elif target.suffix == ".svg":
            ctype = "image/svg+xml"
        self._send(200, target.read_bytes(), ctype, {"Cache-Control": "no-cache"})

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("%s - %s\n" % (time.strftime("%H:%M:%S"), fmt % args))


def create_server(host: str = "127.0.0.1", port: int = 8000) -> ThreadingHTTPServer:
    init_db(force=False)
    runtime_config.load_and_apply()
    ThreadingHTTPServer.allow_reuse_address = True
    return ThreadingHTTPServer((host, port), ApiHandler)
