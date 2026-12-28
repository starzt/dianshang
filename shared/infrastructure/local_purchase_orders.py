# -*- coding: utf-8 -*-
"""本地状态库中的供应链采购单只读查询适配器。

采购单由供应链计划上下文写入本地 SQLite（`supply_purchase_orders` 表），
财务/对账等其他上下文通过本模块只读查询，避免跨上下文直接依赖。
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from shared.infrastructure import database


def _ensure() -> None:
    try:
        with database.db() as conn:
            conn.execute("SELECT 1 FROM supply_purchase_orders LIMIT 1").fetchall()
    except sqlite3.OperationalError:
        database.init_db()


def _decorate(row: dict[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    try:
        raw = json.loads(row.get("payload_json") or "{}")
        if isinstance(raw, dict):
            payload = raw
    except (TypeError, ValueError):
        payload = {}
    out: dict[str, Any] = {
        "source": "local_db",
        "is_local": True,
        "erp_written": False,
        "po_id": row.get("po_id") or payload.get("po_id"),
        "run_id": row.get("run_id"),
        "sku_key": row.get("sku_key") or payload.get("sku_key"),
        "supplier_id": row.get("supplier_id") or payload.get("supplier_id"),
        "supplier_name": row.get("supplier_name") or "",
        "qty": row.get("qty") if row.get("qty") is not None else payload.get("qty"),
        "unit_price": row.get("unit_price") if row.get("unit_price") is not None else payload.get("unit_price"),
        "total": row.get("total") if row.get("total") is not None else payload.get("total"),
        "currency": row.get("currency") or payload.get("currency") or "CNY",
        "status": row.get("status") or payload.get("status"),
        "approval_status": row.get("approval_status") or "",
        "risk_level": row.get("risk_level") or payload.get("risk"),
        "approval_route": row.get("approval_route") or payload.get("approval_route"),
        "idempotency_key": row.get("idempotency_key") or payload.get("idempotency_key"),
        "approval_id": row.get("approval_id") or payload.get("approval_id"),
        "erp_po_no": row.get("erp_po_no") or (payload.get("erp_receipt") or {}).get("po_no") or "",
        "erp_receipt_status": row.get("erp_receipt_status") or (payload.get("erp_receipt") or {}).get("status") or "",
        "erp_receipt": payload.get("erp_receipt") or None,
        "created_at": row.get("created_at") or payload.get("created_at"),
        "updated_at": row.get("updated_at") or "",
        "payload": payload,
    }
    return out


def list_orders(limit: int = 200, status: str | None = None) -> list[dict[str, Any]]:
    _ensure()
    limit = max(1, min(int(limit or 200), 1000))
    with database.db() as conn:
        if status:
            rs = database.rows(
                conn,
                "SELECT * FROM supply_purchase_orders WHERE status = ? ORDER BY updated_at DESC, created_at DESC LIMIT ?",
                (status, limit),
            )
        else:
            rs = database.rows(
                conn,
                "SELECT * FROM supply_purchase_orders ORDER BY updated_at DESC, created_at DESC LIMIT ?",
                (limit,),
            )
    return [_decorate(r) for r in rs]


def get_order(order_no: str) -> dict[str, Any] | None:
    key = str(order_no or "").strip()
    if not key:
        return None
    _ensure()
    with database.db() as conn:
        r = database.row(conn, "SELECT * FROM supply_purchase_orders WHERE po_id = ?", (key,))
        if not r:
            r = database.row(conn, "SELECT * FROM supply_purchase_orders WHERE erp_po_no = ?", (key,))
        if not r:
            r = database.row(conn, "SELECT * FROM supply_purchase_orders WHERE idempotency_key = ?", (key,))
    return _decorate(r) if r else None
