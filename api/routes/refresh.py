# -*- coding: utf-8 -*-
"""缓存刷新路由（软刷新记忆化、ERP 响应缓存、爬虫缓存）。"""
from __future__ import annotations

from typing import Any

from api.routes.access import require_capability
from shared.infrastructure import access_control
from shared.infrastructure import datasets as ds
from shared.infrastructure.erp import get_client


def require_refresh_permission(role: str | None, approver_identity: str | None) -> None:
    """§12.2：清理/刷新缓存属于维护动作，需维护人员或管理员权限（查看者只读）。"""
    require_capability(role, approver_identity, access_control.SYSTEM_MAINTAIN)


def refresh_payload(body: dict[str, Any]) -> dict[str, Any]:
    scope = (body.get("scope") or "soft").lower()
    ds.clear_memo()
    removed_erp = 0
    removed_crawler = 0
    if scope in ("erp", "all"):
        removed_erp = get_client().invalidate()
    if scope in ("crawler", "all"):
        try:
            from contexts.selection.infrastructure import amazon as amz_mod, trends as tr_mod, suppliers_crawl
            from contexts.selection.application import tools as selection_tools

            removed_crawler = amz_mod.clear_cache() + tr_mod.clear_cache() + suppliers_crawl.clear_cache()
            removed_crawler += selection_tools.clear_cache()
        except Exception:  # noqa: BLE001
            pass
    return {"ok": True, "scope": scope, "removed_erp_cache": removed_erp, "removed_crawler_cache": removed_crawler,
            "message": "本地缓存已清除，下次请求将重新从 ERP / 爬虫获取真实数据（只读）"}
