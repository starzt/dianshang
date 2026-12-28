# -*- coding: utf-8 -*-
"""数据接口（§15.1.5）：X-API-Key 服务端角色判定、知识检索并发闸口与 429/Retry-After。

本地知识切片来源于 data/knowledge_slices.json（不存在时为空索引，不编造内容）。
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

from contracts.agent import AgentError
from contexts.customer_service.domain import knowledge as kn_mod
from shared.infrastructure import config

_SEMAPHORE = threading.BoundedSemaphore(2)
_QUEUE_TIMEOUT = 5.0


def _slice_file() -> Path:
    return config.DATA_DIR / "knowledge_slices.json"


def _load_slices() -> list[dict[str, Any]]:
    fp = _slice_file()
    if not fp.is_file():
        return []
    try:
        raw = json.loads(fp.read_text(encoding="utf-8"))
        return [x for x in raw if isinstance(x, dict)] if isinstance(raw, list) else []
    except (OSError, ValueError):
        return []


def _identity_from_api_key(key: str | None) -> dict[str, str]:
    """角色由服务端环境变量密钥判定；客户端 JSON/请求参数不能提权。"""
    k = str(key or "").strip()
    if not k:
        raise AgentError("UNAUTHORIZED", "缺少 X-API-Key", 401)
    mapping = [
        ("DATA_LAB_ADMIN_API_KEY", "admin"),
        ("DATA_LAB_TEACHER_API_KEY", "teacher"),
        ("DATA_LAB_STUDENT_API_KEY", "student"),
    ]
    for env, role in mapping:
        if os.environ.get(env) and k == os.environ.get(env):
            return {"role": role}
    raise AgentError("FORBIDDEN", "X-API-Key 无效", 403)


def _acquire() -> None:
    if not _SEMAPHORE.acquire(timeout=_QUEUE_TIMEOUT):
        raise AgentError("RATE_LIMITED", "知识检索并发已满，排队超过 5 秒，请稍后重试", 429)


def knowledge_search_payload(body: dict[str, Any], api_key: str | None) -> dict[str, Any]:
    ident = _identity_from_api_key(api_key)
    query = str(body.get("query") or "").strip()
    if not query:
        raise AgentError("INVALID_PAYLOAD", "query 不能为空", 400)
    try:
        limit = min(50, max(1, int(body.get("limit") or 5)))
    except (TypeError, ValueError):
        raise AgentError("INVALID_PAYLOAD", "limit 必须为整数", 400)
    as_of = str(body.get("as_of") or config.today().isoformat())
    slices = _load_slices()
    _acquire()
    try:
        res = kn_mod.search_hits(query, slices, role=ident["role"], limit=limit, as_of=as_of)
    finally:
        _SEMAPHORE.release()
    return {"ok": True, "role": ident["role"], **res}


def knowledge_status_payload(api_key: str | None) -> dict[str, Any]:
    ident = _identity_from_api_key(api_key)
    slices = _load_slices()
    return {"ok": True, "role": ident["role"], "index_model": "keyword+exact（本地切片）",
            "dimension": None, "source_count": len({s.get("source") for s in slices}), "slice_count": len(slices)}


def documents_payload(api_key: str | None) -> dict[str, Any]:
    ident = _identity_from_api_key(api_key)
    slices = _load_slices()
    if ident["role"] == "student":
        slices = [s for s in slices if str(s.get("role") or "student").lower() == "student"]
    docs = sorted({str(s.get("source") or "") for s in slices if s.get("source")})
    return {"ok": True, "role": ident["role"], "documents": [{"name": d} for d in docs]}


def document_payload(name: str, api_key: str | None) -> dict[str, Any]:
    ident = _identity_from_api_key(api_key)
    slices = [s for s in _load_slices() if str(s.get("source") or "") == name]
    if not slices:
        raise AgentError("NOT_FOUND", f"未找到资料：{name}", 404)
    if ident["role"] == "student":
        slices = [s for s in slices if str(s.get("role") or "student") == "student"]
        if not slices:
            raise AgentError("NOT_FOUND", f"未找到资料：{name}", 404)
    return {"ok": True, "role": ident["role"], "name": name, "slices": slices}


def warehouse_tables_payload(api_key: str | None) -> dict[str, Any]:
    ident = _identity_from_api_key(api_key)
    from shared.infrastructure.database import db, rows
    tables = []
    with db() as conn:
        names = rows(conn, "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")
        for item in names:
            name = item["name"]
            cnt = rows(conn, f"SELECT COUNT(*) AS n FROM \"{name}\"")
            cols = rows(conn, f"PRAGMA table_info(\"{name}\")")
            sample = rows(conn, f"SELECT * FROM \"{name}\" LIMIT 5")
            tables.append({"name": name, "rows": int(cnt[0]["n"]) if cnt else 0,
                           "fields": [{"name": c.get("name"), "type": c.get("type")} for c in cols],
                           "sample": sample})
    return {"ok": True, "role": ident["role"], "tables": tables}
