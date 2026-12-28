# -*- coding: utf-8 -*-
"""客服会话历史路由。"""
from __future__ import annotations

import json
from typing import Any

from shared.infrastructure.database import db, rows


def history_payload(session_id: str, limit: int = 100) -> dict[str, Any]:
    with db() as conn:
        msgs = rows(conn, "SELECT role, content, meta_json, created_at FROM chat_messages WHERE session_id=? ORDER BY id", (session_id,))
    for m in msgs:
        try:
            m["meta"] = json.loads(m.pop("meta_json") or "{}")
        except (ValueError, TypeError):
            m["meta"] = {}
    limit = min(300, max(1, limit))
    return {"ok": True, "session_id": session_id, "messages": msgs[-limit:]}
