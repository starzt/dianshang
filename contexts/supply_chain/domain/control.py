# -*- coding: utf-8 -*-
"""供应链控制面：风险分级、自治矩阵、审批状态机、动作账本、策略版本、RBAC、ERP 写入打桩（V1.2 FR-030~041）。"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from typing import Any

from contexts.supply_chain.domain.planning import d

POLICY_VERSIONS = {
    "v1": {"version": "v1", "effective_from": "2026-01-01", "low_max": 10000, "high_min": 500000,
           "note": "默认档：<1万 auto；1万–50万 approval；>50万 multi_approval"},
    "v2": {"version": "v2", "effective_from": "2026-12-01", "low_max": 20000, "high_min": 500000,
           "note": "回归示例版本：同一金额可跨版本复算为不同风险档"},
}
AUTONOMY_LEVELS = ("assisted", "semi_auto", "autonomous")
ROLE_PERMISSIONS = {
    "planner": {"run", "resume", "read"}, "buyer": {"run", "read"}, "viewer": {"read"},
    "approver": {"approve", "reject", "read"}, "admin": {"run", "resume", "approve", "reject", "read"},
    "采购经理": {"approve", "reject", "read"}, "财务": {"approve", "reject", "read"},
    "负责人": {"approve", "reject", "read"},
    "seller": {"read"},
}
APPROVAL_FLOW = ("DRAFT", "PENDING", "APPROVED", "EXECUTED")


class PermissionDenied(Exception):
    pass


class ApprovalStateError(Exception):
    pass


def require_permission(role: str, action: str) -> None:
    if action not in ROLE_PERMISSIONS.get(role, set()):
        raise PermissionDenied(f"角色 {role} 无权限执行 {action}")


def policy(version: str = "v1") -> dict[str, Any]:
    if version not in POLICY_VERSIONS:
        raise ValueError(f"未知策略版本：{version}")
    return POLICY_VERSIONS[version]


def risk_level(amount: float | int | str, action_type: str = "purchase_order", policy_version: str = "v1") -> str:
    p = policy(policy_version)
    v = d(amount)
    if action_type == "payment":
        return "high"
    if v < d(p["low_max"]):
        return "low"
    if v > d(p["high_min"]):
        return "high"
    return "medium"


def policy_decide(intent: dict[str, Any], autonomy: str = "semi_auto", policy_version: str = "v1") -> dict[str, Any]:
    """FR-031 / 9.2.6：付款始终 deny；只读始终 auto；写操作按自治矩阵。"""
    if autonomy not in AUTONOMY_LEVELS:
        raise ValueError(f"未知自治档：{autonomy}")
    action_type = str(intent.get("action_type") or "read")
    amount = intent.get("amount", 0)
    risk = risk_level(amount, action_type, policy_version)
    if action_type == "payment":
        decision, approvers = "deny", []
    elif action_type == "read":
        decision, approvers = "auto", []
    elif autonomy == "assisted":
        decision, approvers = "deny", []
    elif autonomy == "autonomous" and risk == "low":
        decision, approvers = "auto", []
    elif risk == "high":
        decision, approvers = "multi_approval", ["采购经理", "财务", "负责人"]
    else:
        decision, approvers = "approval", ["采购经理"]
    # FR-027：采购单不可撤销，必然走审批（写操作更严）
    if action_type == "purchase_order" and decision == "auto":
        decision, approvers = "approval", ["采购经理"]
    return {"decision": decision, "risk": risk, "required_approvers": approvers,
            "policy_version": policy_version, "autonomy": autonomy,
            "reversibility": bool(intent.get("reversibility", action_type != "purchase_order"))}


class Approval:
    """FR-032 / 9.2.5 审批状态机：DRAFT → PENDING → APPROVED → EXECUTED，可中途 REJECTED。"""

    def __init__(self, intent_id: str, required_approvers: list[str], approver: str | None = None):
        self.approval_id = "AP-" + uuid.uuid4().hex[:10]
        self.intent_id = intent_id
        self.required_approvers = required_approvers or ["采购经理"]
        self.approver = approver
        self.approved_by: list[str] = []
        self.state = "DRAFT"
        self.history: list[dict[str, Any]] = []

    def _transition(self, to: str, actor: str | None = None) -> None:
        allowed = {
            "DRAFT": {"PENDING", "REJECTED"}, "PENDING": {"APPROVED", "REJECTED"},
            "APPROVED": {"EXECUTED", "REJECTED"}, "EXECUTED": set(), "REJECTED": set(),
        }
        if to not in allowed[self.state]:
            raise ApprovalStateError(f"非法状态迁移：{self.state} → {to}")
        if to in ("APPROVED", "REJECTED"):
            if not actor or (actor not in self.required_approvers and actor != "admin"):
                raise PermissionDenied(f"审批人 {actor} 不在审批链 {self.required_approvers} 中")
        self.history.append({"from": self.state, "to": to, "actor": actor, "at": datetime.now().isoformat(timespec="seconds")})
        self.state = to

    def submit(self) -> None:
        self._transition("PENDING")

    def approve(self, actor: str) -> None:
        if self.state != "PENDING":
            raise ApprovalStateError(f"非法状态迁移：{self.state} → APPROVED")
        if not actor or (actor not in self.required_approvers and actor != "admin"):
            raise PermissionDenied(f"审批人 {actor} 不在审批链 {self.required_approvers} 中")
        if actor not in self.approved_by:
            self.approved_by.append(actor)
        if len(self.required_approvers) > 1 and actor != "admin":
            remaining = [a for a in self.required_approvers if a not in self.approved_by]
            if remaining:
                # FR-032：多人审批链须全部审批人批准后才进入 APPROVED
                self.history.append({"from": "PENDING", "to": "PENDING", "actor": actor,
                                     "action": "approve", "remaining_approvers": remaining,
                                     "at": datetime.now().isoformat(timespec="seconds")})
                return
        self._transition("APPROVED", actor)
        self.approver = actor

    def reject(self, actor: str) -> None:
        self._transition("REJECTED", actor)

    def execute(self) -> None:
        self._transition("EXECUTED")

    def to_dict(self) -> dict[str, Any]:
        return {"approval_id": self.approval_id, "intent_id": self.intent_id, "state": self.state,
                "required_approvers": self.required_approvers, "approved_by": list(self.approved_by),
                "approver": self.approver, "history": self.history}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Approval":
        """从检查点恢复审批对象（保留状态、审批人与历史）。"""
        obj = cls(str(data.get("intent_id") or data.get("po_id") or ""),
                  list(data.get("required_approvers") or ["采购经理"]))
        obj.approval_id = str(data.get("approval_id") or obj.approval_id)
        obj.approved_by = list(data.get("approved_by") or [])
        obj.approver = data.get("approver")
        obj.state = str(data.get("state") or "DRAFT")
        obj.history = list(data.get("history") or [])
        return obj


class ActionLedger:
    """FR-033 / FR-040 动作账本：每次动作留痕可溯源，支持多维过滤与聚合。"""

    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []

    def record(self, action_type: str, object_ref: str, risk: str, outcome: str,
               approval_id: str | None = None, idempotency_key: str | None = None,
               policy_version: str = "v1", created_at: str | None = None, **extra: Any) -> dict[str, Any]:
        rec = {"record_id": "LED-" + uuid.uuid4().hex[:10], "action_type": action_type, "object_ref": object_ref,
               "risk_level": risk, "outcome": outcome, "approval_id": approval_id,
               "idempotency_key": idempotency_key, "policy_version": policy_version,
               "created_at": created_at or datetime.now().isoformat(timespec="seconds"), **extra}
        self.records.append(rec)
        return rec

    def query(self, action_type: str | None = None, risk: str | None = None, outcome: str | None = None,
              object_ref: str | None = None, date_from: str | None = None, date_to: str | None = None) -> dict[str, Any]:
        """FR-040：时间过滤仅作用于带 created_at 的记录。"""
        rows = self.records
        if action_type:
            rows = [r for r in rows if r.get("action_type") == action_type]
        if risk:
            rows = [r for r in rows if r.get("risk_level") == risk]
        if outcome:
            rows = [r for r in rows if r.get("outcome") == outcome]
        if object_ref:
            rows = [r for r in rows if object_ref in str(r.get("object_ref") or "")]
        if date_from:
            rows = [r for r in rows if r.get("created_at") and str(r["created_at"])[:10] >= date_from]
        if date_to:
            rows = [r for r in rows if r.get("created_at") and str(r["created_at"])[:10] <= date_to]
        from collections import Counter
        return {"records": rows, "total": len(rows),
                "by_outcome": dict(Counter(r.get("outcome") for r in rows)),
                "by_risk": dict(Counter(r.get("risk_level") for r in rows))}


def erp_write_po(po: dict[str, Any], supplier_master: list[dict[str, Any]], receipts: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """FR-028 ERP 写入打桩：权威校验 + 幂等（同键只生成一次 PO 号）；不写真实 ERP。"""
    key = str(po.get("idempotency_key") or "")
    if key in receipts:
        return {**receipts[key], "idempotent_replay": True}
    supplier_id = po.get("supplier_id")
    valid = {str(s.get("supplier_id") or s.get("name")) for s in supplier_master or []}
    if supplier_id not in valid:
        return {"status": "rejected", "message": f"供应商 {supplier_id} 不在 ERP 主数据，拒绝写入", "stub": True}
    qty = d(po.get("qty"))
    if qty <= 0:
        return {"status": "rejected", "message": "采购数量非法（≤0），拒绝写入", "stub": True}
    receipt = {"po_no": f"PO-2026-{len(receipts) + 1:04d}", "status": "confirmed",
               "message": "打桩回执：权威校验与幂等通过，未写入真实 ERP",
               "idempotency_key": key, "stub": True}
    receipts[key] = receipt
    return receipt


def _iso_date(value: Any, default: str | None = None) -> str | None:
    try:
        return date.fromisoformat(str(value)[:10]).isoformat()
    except (TypeError, ValueError):
        return default


def arrival_tracking(po: dict[str, Any], lead_days: int, as_of: str | None = None) -> dict[str, Any]:
    """FR-037 / 9.2.19：ETA = 下单日 + 供应商交期；已到则 arrived。"""
    today = _iso_date(as_of, None) if as_of else date.today().isoformat()
    if not today:
        # 非法观察日不能按字符串直接比较，回退到系统当天
        today = date.today().isoformat()
    order_date = _iso_date(po.get("created_at"), None) or _iso_date(as_of, None) or today
    try:
        eta = (date.fromisoformat(order_date) + timedelta(days=int(lead_days))).isoformat()
    except ValueError:
        eta = None
    return {"po_id": po.get("po_id"), "eta": eta, "status": "arrived" if eta and eta <= today else "scheduled",
            "lead_days": int(lead_days), "as_of": today}


def explain_decision(result: dict[str, Any]) -> str:
    """FR-041：只解释、不演算，不改变任何数字或结论；无 LLM 时确定性字段拼装。"""
    if not isinstance(result, dict):
        result = {}
    repl = result.get("replenishment") if isinstance(result.get("replenishment"), dict) else None
    if repl and result.get("status") in ("PENDING_APPROVAL", "DENIED", "FAILED", "REJECTED"):
        po = result.get("purchase_order") or {}
        ap = result.get("approval") or {}
        sup = (result.get("supplier") or {}).get("recommended") or {}
        return (f"运行 {result.get('run_id')} 状态 {result.get('status')}：建议补货 {((repl.get('calculation') or {}).get('suggested_qty'))} 件，"
                f"采购单 {po.get('po_id')}（供应商 {po.get('supplier_id') or sup.get('supplier_id')}，金额 ¥{po.get('total')}），"
                f"风险档 {po.get('risk')}，审批路由 {po.get('approval_route')}，审批状态 {ap.get('state')}。"
                "该解释仅复述确定性计算与审批状态，不自行执行或改变结论。")
    calc = result.get("calculation") or (repl.get("calculation") if repl else {}) or {}
    status = result.get("status")
    if status == "STOPPED":
        return f"本次供应链决策已停止：{result.get('stop_label') or result.get('stop_reason')}。按业务规则遇阻即停，不擅自减量或硬凑数值，请人工核实后重试。"
    if calc:
        return (f"按当前销量与库存规则计算：日均销量 {calc.get('daily_sales')} 件，目标库存 {calc.get('target_stock')} 件，"
                f"有效在途 {calc.get('effective_in_transit')} 件，净缺口 {calc.get('net_gap')} 件；"
                f"按 MOQ {calc.get('moq')} 与箱规 {calc.get('carton')} 取整后建议补货 {calc.get('suggested_qty')} 件，"
                f"货值 ¥{calc.get('cargo_value_cny')}，审批路由「{result.get('approval_route') or (repl or {}).get('approval_route')}」。"
                "该解释仅复述确定性计算结果，关键采购动作须人工审批确认。")
    if "recommended" in result:
        w = result["recommended"]
        return (f"推荐供应商 {w.get('supplier_id')}（综合分 {w.get('total_score')}，单价 ¥{w.get('price')}，"
                f"交期 {w.get('lead_time_days')} 天）。" + "；".join(result.get("reasons") or []) + "。")
    if result.get("status"):
        return f"本次结果状态为 {result.get('status')}；该解释仅复述确定性输出，最终执行需人工把关。"
    return "本次结果为确定性计算与审批路由输出，仅作说明，不自行演算或改变结论；最终执行需人工把关。"
