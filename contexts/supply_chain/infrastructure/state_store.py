# -*- coding: utf-8 -*-
"""供应链计划上下文基础设施：检查点/审批/本地采购单/账本持久化适配器（本地 SQLite 状态库）。

仅保存应用自身状态（运行记录、幂等草稿、本地采购单、模拟回执、动作账本），不保存 ERP 业务数据。
采购单写入 `supply_purchase_orders` 表，供本上下文检查点恢复与其他上下文（如财务对账）只读查询。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from shared.infrastructure import config, database


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _ensure() -> None:
    database.init_db()


def load_state() -> dict[str, Any]:
    _ensure()
    with database.db() as conn:
        run_rows = database.rows(conn, "SELECT * FROM supply_runs")
        kv_rows = database.rows(conn, "SELECT key, value_json FROM supply_state_kv")
        po_rows = database.rows(conn, "SELECT po_id, payload_json FROM supply_purchase_orders")
    runs: dict[str, dict[str, Any]] = {}
    for r in run_rows:
        try:
            rec = json.loads(r.get("payload_json") or "{}")
        except (TypeError, ValueError):
            continue
        if isinstance(rec, dict):
            runs[str(r.get("run_id"))] = rec
    if not runs and not kv_rows and not po_rows:
        legacy = config.DATA_DIR / "supply_chain_state.json"
        if config.STATE_DB_PATH == config.DATA_DIR / "app_state.db" and legacy.is_file():
            # 仅在生产默认状态库首次启动时迁移旧 JSON 状态，避免测试库被历史文件污染
            try:
                old = json.loads(legacy.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                old = None
            if isinstance(old, dict) and old:
                save_state(old)
                try:
                    legacy.replace(legacy.with_suffix(".json.migrated"))
                except OSError:
                    pass
                return old
        return {}
    kv: dict[str, Any] = {}
    for r in kv_rows:
        try:
            kv[str(r.get("key"))] = json.loads(r.get("value_json") or "null")
        except (TypeError, ValueError):
            kv[str(r.get("key"))] = None
    return {
        "runs": runs,
        "drafts": kv.get("drafts") or {},
        "_runs_by_key": kv.get("_runs_by_key") or {},
        "receipts": kv.get("receipts") or {},
        "ledger": kv.get("ledger") or [],
    }


def _po_row(run_id: str, rec: dict[str, Any]) -> tuple | None:
    po = rec.get("purchase_order")
    if not isinstance(po, dict) or not po.get("po_id"):
        return None
    approval = rec.get("approval") if isinstance(rec.get("approval"), dict) else {}
    sup = rec.get("supplier") if isinstance(rec.get("supplier"), dict) else {}
    rec_sup = sup.get("recommended") if isinstance(sup.get("recommended"), dict) else {}
    receipt = po.get("erp_receipt") if isinstance(po.get("erp_receipt"), dict) else {}
    supplier_name = str(rec_sup.get("supplier_name") or rec_sup.get("name") or po.get("supplier_name") or "")
    payload = {
        **po,
        "run_id": run_id,
        "sku_key": rec.get("sku_key") or po.get("sku_key"),
        "approval_state": approval.get("state") or "",
        "supplier_name": supplier_name,
        "currency": po.get("currency") or "CNY",
        "arrival": rec.get("arrival"),
        "updated_at": _now(),
    }
    updated = _now()
    return (
        str(po.get("po_id")), str(run_id), str(rec.get("sku_key") or po.get("sku_key") or ""),
        str(po.get("supplier_id") or ""), supplier_name,
        po.get("qty"), po.get("unit_price"), po.get("total"), str(po.get("currency") or "CNY"),
        str(po.get("status") or rec.get("status") or ""), str(approval.get("state") or ""),
        str(po.get("risk") or ""), str(po.get("approval_route") or ""),
        str(po.get("idempotency_key") or rec.get("idempotency_key") or ""),
        str(po.get("approval_id") or approval.get("approval_id") or ""),
        str(receipt.get("po_no") or ""), str(receipt.get("status") or ""),
        str(po.get("created_at") or rec.get("as_of") or ""), updated,
        json.dumps(payload, ensure_ascii=False, default=str),
    )


def save_state(data: dict[str, Any]) -> None:
    _ensure()
    runs = data.get("runs") if isinstance(data.get("runs"), dict) else {}
    now = _now()
    with database.db() as conn:
        conn.execute("DELETE FROM supply_runs")
        conn.execute("DELETE FROM supply_purchase_orders")
        conn.execute("DELETE FROM supply_state_kv")
        for rid, rec in runs.items():
            if not isinstance(rec, dict):
                continue
            conn.execute(
                "INSERT INTO supply_runs(run_id, sku_key, as_of, status, checkpoint, idempotency_key, payload_json, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (str(rid), str(rec.get("sku_key") or ""), str(rec.get("as_of") or ""),
                 str(rec.get("status") or ""), str(rec.get("checkpoint") or ""),
                 str(rec.get("idempotency_key") or ""), json.dumps(rec, ensure_ascii=False, default=str), now),
            )
            po_row = _po_row(str(rid), rec)
            if po_row:
                conn.execute(
                    "INSERT INTO supply_purchase_orders(po_id, run_id, sku_key, supplier_id, supplier_name, qty, unit_price, total, "
                    "currency, status, approval_status, risk_level, approval_route, idempotency_key, approval_id, erp_po_no, "
                    "erp_receipt_status, created_at, updated_at, payload_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    po_row,
                )
        for key in ("drafts", "_runs_by_key", "receipts", "ledger"):
            conn.execute(
                "INSERT INTO supply_state_kv(key, value_json, updated_at) VALUES(?,?,?)",
                (key, json.dumps(data.get(key), ensure_ascii=False, default=str), now),
            )


def list_purchase_orders(limit: int = 200, status: str | None = None) -> list[dict[str, Any]]:
    from shared.infrastructure import local_purchase_orders as _lpo
    return _lpo.list_orders(limit=limit, status=status)


def get_purchase_order(po_id: str) -> dict[str, Any] | None:
    """按采购单号 / 回执号 / 幂等键读取单张本地采购单详情。"""
    from shared.infrastructure import local_purchase_orders as _lpo
    return _lpo.get_order(po_id)


def get_purchase_order(order_no: str) -> dict[str, Any] | None:
    from shared.infrastructure import local_purchase_orders as _lpo
    return _lpo.get_order(order_no)


def clear_state() -> None:
    _ensure()
    with database.db() as conn:
        conn.execute("DELETE FROM supply_runs")
        conn.execute("DELETE FROM supply_purchase_orders")
        conn.execute("DELETE FROM supply_state_kv")
