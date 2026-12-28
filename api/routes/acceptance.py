# -*- coding: utf-8 -*-
"""客服验收评测路由（18 条用例 + 探针 + 基座对比）。"""
from __future__ import annotations

import json
from typing import Any

from api.routes.access import require_capability
from composition import acceptance
from contracts.agent import AgentError
from shared.infrastructure import access_control
from shared.infrastructure.database import db, row


def require_run_permission(role: str | None, approver_identity: str | None) -> None:
    """验收重跑会触发模型调用并写入验收记录，仅管理员或维护人员可执行。"""
    require_capability(role, approver_identity, access_control.SYSTEM_MAINTAIN)


def last_payload() -> dict[str, Any]:
    with db() as conn:
        r = row(conn, "SELECT * FROM acceptance_runs ORDER BY id DESC LIMIT 1")
    if not r:
        return {"ok": True, "result": None}
    try:
        payload = json.loads(r["payload_json"] or "{}")
    except (ValueError, TypeError):
        payload = {}
    return {"ok": True, "result": payload}


def run_payload(body: dict[str, Any]) -> dict[str, Any]:
    mode = (body.get("mode") or "both").lower()
    if mode == "both":
        res = acceptance.run_both(persist=True)
    elif mode == "lora":
        res = acceptance.run_acceptance("lora", persist=True)
    elif mode == "base":
        res = acceptance.run_acceptance("base", persist=True)
    else:
        raise AgentError("INVALID_PAYLOAD", "mode 仅支持 both / lora / base")
    return {"ok": True, "result": res}
