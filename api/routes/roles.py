# -*- coding: utf-8 -*-
"""用户与角色路由：完整角色目录与权限矩阵仅管理员 / 维护人员可见；角色切换器使用精简公开选项。"""
from __future__ import annotations

from typing import Any

from api.routes.access import require_capability
from shared.infrastructure import access_control


def catalog_payload(role: str | None = None, approver_identity: str | None = None) -> dict[str, Any]:
    """完整角色目录 / 权限矩阵 / 用户关系流程：仅管理员与维护人员可访问。"""
    ident = require_capability(role, approver_identity, access_control.SYSTEM_MAINTAIN)
    return {"ok": True, "identity": ident.to_dict(), **access_control.role_catalog()}


def options_payload() -> dict[str, Any]:
    """精简角色选项：仅供无登录角色切换器展示，不包含动作权限矩阵与说明。"""
    catalog = access_control.role_catalog()
    return {
        "ok": True,
        "default_role": catalog["default_role"],
        "roles": [{"key": r["key"], "label": r["label"], "module": r["module"]} for r in catalog["roles"]],
        "approver_identities": catalog["approver_identities"],
    }
