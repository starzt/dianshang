# -*- coding: utf-8 -*-
"""路由身份与能力校验辅助：从请求头解析无登录身份，失败统一转为 AgentError。"""
from __future__ import annotations

from contracts.agent import AgentError
from shared.infrastructure import access_control


def identity_from_headers(role: str | None, approver_identity: str | None) -> access_control.Identity:
    try:
        return access_control.resolve_identity(role, approver_identity)
    except access_control.UnknownRole as exc:
        raise AgentError("INVALID_ROLE", str(exc), 400) from exc


def require_capability(role: str | None, approver_identity: str | None, capability: str) -> access_control.Identity:
    ident = identity_from_headers(role, approver_identity)
    try:
        access_control.require_capability(ident, capability)
    except access_control.AccessDenied as exc:
        raise AgentError("FORBIDDEN", exc.message, 403) from exc
    return ident
