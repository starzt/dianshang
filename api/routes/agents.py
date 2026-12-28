# -*- coding: utf-8 -*-
"""Agent 清单与调度路由（从无登录请求头解析角色并交给注册中心鉴权）。"""
from __future__ import annotations

from typing import Any

from composition.registry import dispatch, list_agents
from shared.infrastructure import access_control


def agents_payload() -> dict[str, Any]:
    return {"ok": True, "agents": list_agents()}


def call_agent(agent_id: str, body: dict[str, Any], role: str | None = None,
               approver_identity: str | None = None) -> dict[str, Any]:
    action = body.get("action") or ""
    payload = body.get("payload") or {}
    session_id = body.get("session_id")
    try:
        ident = access_control.resolve_identity(role, approver_identity)
    except access_control.UnknownRole:
        ident = None  # 交给 composition.registry 统一转为 400 INVALID_ROLE
    result = dispatch(agent_id, action, payload, session_id, identity=ident, role=role, approver_identity=approver_identity)
    return result.to_dict()
