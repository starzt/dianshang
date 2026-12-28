# -*- coding: utf-8 -*-
"""本地应用状态库（SQLite）。

只保存应用自身产生的状态：
- chat_messages：客服会话消息
- acceptance_runs：验收运行记录
- research_runs：选品调研九步流程快照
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
