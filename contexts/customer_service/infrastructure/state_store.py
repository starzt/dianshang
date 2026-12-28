# -*- coding: utf-8 -*-
"""客服上下文基础设施：会话消息持久化适配器（本地应用状态库）。"""
from __future__ import annotations

import json
from datetime import datetime

from shared.infrastructure.database import db


def save_turn(conn, session_id: str, message: str, category: str, sub: str, reply: str, meta: dict, persist: bool) -> None:
    if not persist:
        return
    now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        conn.execute("INSERT INTO chat_messages(session_id,role,content,meta_json,created_at) VALUES(?,?,?,?,?)",
                     (session_id, "user", message, json.dumps({"category": category}, ensure_ascii=False), now_s))
        conn.execute("INSERT INTO chat_messages(session_id,role,content,meta_json,created_at) VALUES(?,?,?,?,?)",
                     (session_id, "assistant", reply, json.dumps({"category": category, "subcategory": sub, "engine": meta.get("engine"),
                                                                   "degraded": bool(meta.get("degraded"))}, ensure_ascii=False), now_s))
    except Exception:  # noqa: BLE001 - 状态库写入失败不影响回复
        pass


def load_history(session_id: str, limit: int = 300) -> list[dict]:
    with db() as conn:
        rows = conn.execute("SELECT role, content, meta_json, created_at FROM chat_messages WHERE session_id=? ORDER BY id",
                            (session_id,)).fetchall()
    out = []
    for r in rows:
        m = dict(r)
        try:
            m["meta"] = json.loads(m.pop("meta_json") or "{}")
        except (ValueError, TypeError):
            m["meta"] = {}
        out.append(m)
    return out[-limit:]


__all__ = ["db", "save_turn", "load_history"]
