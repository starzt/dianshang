# -*- coding: utf-8 -*-
"""选品上下文基础设施：调研记录状态库适配器（research_runs 表）。"""
from __future__ import annotations

import json

from shared.infrastructure.database import db, row, rows


def save_record(result: dict) -> None:
    try:
        sc = result.get("score") or {}
        with db() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO research_runs(run_id,created_at,keyword,marketplace,sku,status,total_score,grade,recommendation,payload_json) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (result["run_id"], result["generated_at"], result["keyword"], result["marketplace"], result.get("erp_sku") or "",
                 result["status"], sc.get("total"), sc.get("grade"), sc.get("recommendation"),
                 json.dumps({"run_id": result["run_id"], "keyword": result["keyword"], "marketplace": result["marketplace"],
                             "erp_sku": result.get("erp_sku"), "status": result["status"], "generated_at": result["generated_at"],
                             "score": sc, "aborted_at": result.get("aborted_at"), "abort_reason": result.get("abort_reason"),
                             "data_confidence": result.get("data_confidence"), "assumptions": result.get("assumptions"),
                             "disclaimer": result.get("disclaimer")}, ensure_ascii=False)),
            )
    except Exception:  # noqa: BLE001 - 本地状态库不可用不影响调研结果返回
        pass


def list_records(limit: int = 12) -> list[dict]:
    try:
        with db() as conn:
            rs = rows(conn, "SELECT run_id,created_at,keyword,marketplace,sku,status,total_score,grade,recommendation,payload_json "
                            "FROM research_runs ORDER BY id DESC LIMIT ?", (limit,))
        out = []
        for r in rs:
            try:
                p = json.loads(r.pop("payload_json") or "{}")
            except ValueError:
                p = {}
            out.append({**r, "aborted_at": p.get("aborted_at"), "abort_reason": p.get("abort_reason"),
                        "data_confidence": p.get("data_confidence"), "score": p.get("score")})
        return out
    except Exception:  # noqa: BLE001
        return []


def get_record(run_id: str) -> dict | None:
    try:
        with db() as conn:
            r = row(conn, "SELECT payload_json FROM research_runs WHERE run_id=?", (run_id,))
        if r:
            return json.loads(r["payload_json"] or "{}")
    except Exception:  # noqa: BLE001
        return None
    return None
