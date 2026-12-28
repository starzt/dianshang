# -*- coding: utf-8 -*-
"""本地应用状态库（SQLite）。

只保存应用自身产生的状态：
- chat_messages：客服会话消息
- acceptance_runs：验收运行记录
- research_runs：选品调研九步流程快照
- supply_runs / supply_purchase_orders / supply_state_kv：供应链运行检查点、本地采购单与审批/回执/账本
- ad_experiments / ad_experiment_history：广告单变量实验单与 L2 审批历史
不保存任何模拟业务数据；业务数据全部实时/缓存自 ERP OpenAPI。
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Any, Iterable, Iterator

from shared.infrastructure import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT, role TEXT, content TEXT, meta_json TEXT, created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_messages_session ON chat_messages(session_id);
CREATE TABLE IF NOT EXISTS acceptance_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT, lora_passed INTEGER, lora_total INTEGER, lora_score REAL,
    base_passed INTEGER, base_total INTEGER, base_score REAL, payload_json TEXT
);
CREATE TABLE IF NOT EXISTS research_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT UNIQUE, created_at TEXT, keyword TEXT, marketplace TEXT, sku TEXT,
    status TEXT, total_score REAL, grade TEXT, recommendation TEXT, payload_json TEXT
);
CREATE TABLE IF NOT EXISTS supply_runs (
    run_id TEXT PRIMARY KEY, sku_key TEXT, as_of TEXT, status TEXT, checkpoint TEXT,
    idempotency_key TEXT, payload_json TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS supply_purchase_orders (
    po_id TEXT PRIMARY KEY, run_id TEXT, sku_key TEXT, supplier_id TEXT, supplier_name TEXT,
    qty REAL, unit_price REAL, total REAL, currency TEXT, status TEXT, approval_status TEXT,
    risk_level TEXT, approval_route TEXT, idempotency_key TEXT, approval_id TEXT,
    erp_po_no TEXT, erp_receipt_status TEXT, created_at TEXT, updated_at TEXT, payload_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_supply_po_erp_no ON supply_purchase_orders(erp_po_no);
CREATE INDEX IF NOT EXISTS idx_supply_po_run ON supply_purchase_orders(run_id);
CREATE TABLE IF NOT EXISTS supply_state_kv (
    key TEXT PRIMARY KEY, value_json TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS ad_experiments (
    experiment_id TEXT PRIMARY KEY, object TEXT, date_window TEXT, population TEXT,
    primary_metric TEXT, guardrail_metric TEXT, budget_cap REAL, stop_line TEXT, owner TEXT,
    rollback_action TEXT, approval_status TEXT, requested_by_role TEXT, approver_identity TEXT,
    approver_label TEXT, decision_note TEXT, why_change TEXT, created_at TEXT, updated_at TEXT,
    payload_json TEXT
);
CREATE TABLE IF NOT EXISTS ad_experiment_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT, experiment_id TEXT, action TEXT, actor TEXT, note TEXT,
    status TEXT, created_at TEXT, payload_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_ad_exp_history ON ad_experiment_history(experiment_id);
"""


def get_conn() -> sqlite3.Connection:
    config.STATE_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(config.STATE_DB_PATH), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    conn = get_conn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def rows(conn: sqlite3.Connection, sql: str, params: Iterable[Any] = ()) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, tuple(params)).fetchall()]


def row(conn: sqlite3.Connection, sql: str, params: Iterable[Any] = ()) -> dict | None:
    r = conn.execute(sql, tuple(params)).fetchone()
    return dict(r) if r else None


def scalar(conn: sqlite3.Connection, sql: str, params: Iterable[Any] = ()) -> Any:
    r = conn.execute(sql, tuple(params)).fetchone()
    return r[0] if r else None


def init_db(force: bool = False) -> None:
    """创建应用状态表。force=True 时清空本地状态（不影响 ERP 数据）。"""
    config.STATE_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if force and config.STATE_DB_PATH.exists():
        for suffix in ("", "-wal", "-shm"):
            p = config.STATE_DB_PATH.parent / (config.STATE_DB_PATH.name + suffix)
            if p.exists():
                p.unlink()
    conn = get_conn()
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()
