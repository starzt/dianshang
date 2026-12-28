# -*- coding: utf-8 -*-
"""管理员配置路由（§5 管理员：配置模型、利润目标、缓存参数等；API Key 只读环境变量）。"""
from __future__ import annotations

from typing import Any

from api.routes.access import require_capability
from contracts.agent import AgentError
from shared.infrastructure import access_control, runtime_config


def config_payload(role: str | None, approver_identity: str | None) -> dict[str, Any]:
    ident = require_capability(role, approver_identity, access_control.SYSTEM_ADMIN)
    return {"ok": True, "identity": ident.to_dict(), "config": runtime_config.snapshot()}


def update_payload(body: dict[str, Any], role: str | None, approver_identity: str | None) -> dict[str, Any]:
    ident = require_capability(role, approver_identity, access_control.SYSTEM_ADMIN)
    patch = body.get("settings") if isinstance(body.get("settings"), dict) else body.get("patch")
    if not isinstance(patch, dict):
        patch = {k: v for k, v in body.items() if k not in ("settings", "patch")}
    try:
        res = runtime_config.update(patch, role=ident.role)
    except runtime_config.RuntimeConfigError as exc:
        raise AgentError("INVALID_PAYLOAD", str(exc), 400) from exc
    return {"ok": True, "identity": ident.to_dict(), "updated": res["updated"],
            "config": runtime_config.snapshot(), "message": "配置已热更新并保存到运行期配置文件"}
