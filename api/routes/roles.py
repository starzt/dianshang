# -*- coding: utf-8 -*-
"""用户与角色路由：公开只读角色目录、权限矩阵与用户关系说明（无需登录）。"""
from __future__ import annotations

from typing import Any

from shared.infrastructure import access_control


def catalog_payload() -> dict[str, Any]:
    return {"ok": True, **access_control.role_catalog()}
