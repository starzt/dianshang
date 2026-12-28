# -*- coding: utf-8 -*-
"""广告与经营上下文基础设施：实验单与 L2 审批历史持久化适配器（本地 SQLite 状态库）。"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from shared.infrastructure import database


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _ensure() -> None:
    database.init_db()


def _decorate(row: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    try:
        raw = json.loads(row.get("payload_json") or "{}")
        if isinstance(raw, dict):
            payload = raw
    except (TypeError, ValueError):
        payload = {}
    out = dict(payload)
    for k in ("experiment_id", "object", "date_window", "population", "primary_metric", "guardrail_metric",
              "stop_line", "owner", "rollback_action", "approval_status", "requested_by_role",
              "approver_identity", "approver_label", "decision_note", "why_change", "created_at", "updated_at"):
        if row.get(k) not in (None, ""):
            out[k] = row.get(k)
    if row.get("budget_cap") is not None:
        out["budget_cap"] = row.get("budget_cap")
    out.setdefault("experiment_id", row.get("experiment_id"))
    out["approval_status"] = row.get("approval_status") or out.get("approval_status") or "PENDING_APPROVAL"
    out["history"] = history
    return out


def _history(conn, exp_id: str) -> list[dict[str, Any]]:
    rs = database.rows(conn, "SELECT action, actor, note, status, created_at FROM ad_experiment_history "
                             "WHERE experiment_id=? ORDER BY id", (exp_id,))
    return rs


def _save_row(conn, exp: dict[str, Any], now: str) -> None:
    conn.execute(
        "INSERT INTO ad_experiments(experiment_id, object, date_window, population, primary_metric, guardrail_metric, "
        "budget_cap, stop_line, owner, rollback_action, approval_status, requested_by_role, approver_identity, "
        "approver_label, decision_note, why_change, created_at, updated_at, payload_json) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(experiment_id) DO UPDATE SET object=excluded.object, date_window=excluded.date_window, "
        "population=excluded.population, primary_metric=excluded.primary_metric, guardrail_metric=excluded.guardrail_metric, "
        "budget_cap=excluded.budget_cap, stop_line=excluded.stop_line, owner=excluded.owner, rollback_action=excluded.rollback_action, "
        "approval_status=excluded.approval_status, requested_by_role=excluded.requested_by_role, "
        "approver_identity=excluded.approver_identity, approver_label=excluded.approver_label, decision_note=excluded.decision_note, "
        "why_change=excluded.why_change, updated_at=excluded.updated_at, payload_json=excluded.payload_json",
        (
            str(exp.get("experiment_id") or ""), str(exp.get("object") or ""), str(exp.get("date_window") or ""),
            str(exp.get("population") or ""), str(exp.get("primary_metric") or ""), str(exp.get("guardrail_metric") or ""),
            exp.get("budget_cap"), str(exp.get("stop_line") or ""), str(exp.get("owner") or ""),
            str(exp.get("rollback_action") or ""), str(exp.get("approval_status") or "PENDING_APPROVAL"),
            str(exp.get("requested_by_role") or "ads_operator"), exp.get("approver_identity"),
            exp.get("approver_label"), str(exp.get("decision_note") or ""), str(exp.get("why_change") or ""),
            str(exp.get("created_at") or now), str(exp.get("updated_at") or now),
            json.dumps({k: v for k, v in exp.items() if k != "history"}, ensure_ascii=False, default=str),
        ),
    )


def save_experiment(exp: dict[str, Any], actor: str = "ads_operator") -> dict[str, Any]:
    _ensure()
    now = _now()
    out = dict(exp)
    out.setdefault("created_at", now)
    out["updated_at"] = now
    with database.db() as conn:
        _save_row(conn, out, now)
        conn.execute(
            "INSERT INTO ad_experiment_history(experiment_id, action, actor, note, status, created_at, payload_json) "
            "VALUES(?,?,?,?,?,?,?)",
            (str(out.get("experiment_id")), "CREATED", actor, str(out.get("why_change") or ""),
             str(out.get("approval_status") or "PENDING_APPROVAL"), now,
             json.dumps(out, ensure_ascii=False, default=str)),
        )
    return get_experiment(str(out.get("experiment_id"))) or out


def update_experiment(exp: dict[str, Any], action: str, actor: str, note: str = "") -> dict[str, Any]:
    _ensure()
    now = _now()
    out = dict(exp)
    out["updated_at"] = now
    with database.db() as conn:
        _save_row(conn, out, now)
        conn.execute(
            "INSERT INTO ad_experiment_history(experiment_id, action, actor, note, status, created_at, payload_json) "
            "VALUES(?,?,?,?,?,?,?)",
            (str(out.get("experiment_id")), action, actor, note, str(out.get("approval_status") or ""), now,
             json.dumps(out, ensure_ascii=False, default=str)),
        )
    return get_experiment(str(out.get("experiment_id"))) or out


def get_experiment(exp_id: str) -> dict[str, Any] | None:
    _ensure()
    with database.db() as conn:
        r = database.row(conn, "SELECT * FROM ad_experiments WHERE experiment_id=?", (exp_id,))
        if not r:
            return None
        return _decorate(r, _history(conn, exp_id))


def list_experiments(limit: int = 100, status: str | None = None) -> list[dict[str, Any]]:
    _ensure()
    limit = max(1, min(int(limit or 100), 500))
    with database.db() as conn:
        if status:
            rows = database.rows(conn, "SELECT * FROM ad_experiments WHERE approval_status=? "
                                       "ORDER BY updated_at DESC, created_at DESC LIMIT ?", (status, limit))
        else:
            rows = database.rows(conn, "SELECT * FROM ad_experiments ORDER BY updated_at DESC, created_at DESC LIMIT ?",
                                 (limit,))
        return [_decorate(r, _history(conn, str(r.get("experiment_id")))) for r in rows]


def clear_experiments() -> None:
    _ensure()
    with database.db() as conn:
        conn.execute("DELETE FROM ad_experiment_history")
        conn.execute("DELETE FROM ad_experiments")
