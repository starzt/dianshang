# -*- coding: utf-8 -*-
"""供应链端到端编排与检查点恢复（V1.2 FR-034~035 / 9.2.16~9.2.17）。"""
from __future__ import annotations

import uuid
from typing import Any

from contexts.supply_chain.domain import control, planning, supplier as supplier_mod


class SupplyOrchestrator:
    def __init__(self, supplier_master: list[dict[str, Any]] | None = None) -> None:
        self.runs: dict[str, dict[str, Any]] = {}
        self.drafts: dict[str, int] = {}
        self._runs_by_key: dict[str, str] = {}
        self.receipts: dict[str, dict[str, Any]] = {}
        self.ledger = control.ActionLedger()
        self.supplier_master = supplier_master or []

    def run(self, sku_key: str, as_of: str, idempotency_key: str, role: str,
            sales_window: dict[str, Any], inventory: dict[str, Any], in_transit: list[dict[str, Any]],
            rule: dict[str, Any], suppliers: list[dict[str, Any]], budget_cny: float | None = None,
            autonomy: str = "semi_auto", policy_version: str = "v1") -> dict[str, Any]:
        control.require_permission(role, "run")
        run_id = "SUP-" + uuid.uuid4().hex[:10]
        rec: dict[str, Any] = {"run_id": run_id, "sku_key": sku_key, "as_of": as_of,
                               "idempotency_key": idempotency_key, "role": role,
                               "status": "RUNNING", "checkpoint": "start", "replenishment": None,
                               "supplier": None, "purchase_order": None, "approval": None,
                               "arrival": None, "stop_reason": None}
        self.runs[run_id] = rec

        def stop(code: str, source: str) -> dict[str, Any]:
            rec.update({"status": "STOPPED", "checkpoint": source, "stop_reason": code})
            self.ledger.record("replenishment" if source == "replenishment" else "procurement", sku_key,
                               "low", "STOPPED", idempotency_key=idempotency_key, policy_version=policy_version,
                               stop_reason=code)
            return rec

        # 1 补货数量决策
        repl = planning.calculate_replenishment(sales_window, inventory, in_transit, rule, as_of=as_of,
                                                idempotency_key=idempotency_key, drafts=self.drafts,
                                                budget_cny=budget_cny, policy_version=policy_version)
        rec["replenishment"] = repl
        if repl["status"] == "STOPPED":
            return stop(repl["stop_reason"], "replenishment")
        qty = repl["calculation"]["suggested_qty"]
        cargo = repl["calculation"]["cargo_value_cny"]
        # FR-022 / 9.2.7：同幂等键 + 同数量重复提交 → 返回原运行（不再生成第二张 PO 草稿）
        prev_id = self._runs_by_key.get(idempotency_key)
        prev = self.runs.get(prev_id) if prev_id else None
        if prev and int(((prev.get("purchase_order") or {}).get("qty")) or 0) == qty:
            out = self._public(prev)
            out["idempotent_replay"] = True
            return out
        self.ledger.record("replenishment", sku_key, "low", "ok",
                           idempotency_key=idempotency_key, policy_version=policy_version, suggested_qty=qty)
        # 2 供应商选择
        sup = supplier_mod.select_supplier(suppliers, qty)
        rec["supplier"] = sup
        if sup["status"] == "STOPPED":
            return stop(sup["stop_reason"], "procurement")
        winner = sup["recommended"]
        # 3 控制面策略判定与采购单草稿
        intent = {"action_type": "purchase_order", "amount": cargo, "reversibility": False}
        dec = control.policy_decide(intent, autonomy=autonomy, policy_version=policy_version)
        po_id = "PO-DRAFT-" + uuid.uuid4().hex[:8]
        rec["checkpoint"] = "pending_approval"
        rec["status"] = "PENDING_APPROVAL" if dec["decision"] != "deny" else "DENIED"
        rec["purchase_order"] = {
            "po_id": po_id, "sku_key": sku_key, "supplier_id": winner["supplier_id"],
            "qty": qty, "unit_price": winner["price"], "total": round(qty * winner["price"], 2),
            "idempotency_key": idempotency_key, "status": rec["status"], "created_at": as_of,
            "approval_route": dec["decision"], "risk": dec["risk"], "erp_receipt": None,
        }
        self.drafts[idempotency_key] = qty
        self._runs_by_key[idempotency_key] = run_id
        if dec["decision"] != "deny":
            approval = control.Approval(po_id, dec["required_approvers"])
            approval.submit()
            rec["approval"] = approval.to_dict()
            rec["_approval_obj"] = approval
            rec["purchase_order"]["approval_id"] = approval.approval_id
        self.ledger.record("purchase_order", po_id, dec["risk"], rec["status"],
                           approval_id=(rec["approval"] or {}).get("approval_id"),
                           idempotency_key=idempotency_key, policy_version=policy_version,
                           cargo_value_cny=cargo)
        return self._public(rec)

    def pending(self) -> list[dict[str, Any]]:
        """FR-029/032/035：列出停在 PENDING_APPROVAL 的采购草稿（当前进程内存检查点），供审批人查看与处理。"""
        out = [self._public(rec) for rec in self.runs.values() if rec.get("status") == "PENDING_APPROVAL"]
        out.sort(key=lambda r: str(r.get("as_of") or ""), reverse=True)
        return out

    def approve(self, run_id: str, actor: str, action: str = "approve") -> dict[str, Any]:
        control.require_permission(actor, "approve" if action == "approve" else "reject")
        rec = self.runs.get(run_id)
        if not rec:
            raise KeyError(f"未知运行记录：{run_id}")
        approval = rec.get("_approval_obj")
        if not approval:
            raise control.ApprovalStateError("该运行没有待审批的采购单")
        if action == "approve":
            approval.approve(actor)
        else:
            approval.reject(actor)
        rec["approval"] = approval.to_dict()
        return self.resume(run_id, actor, bypass_role_check=True)

    def resume(self, run_id: str, role: str, as_of: str | None = None, bypass_role_check: bool = False) -> dict[str, Any]:
        if not bypass_role_check:
            control.require_permission(role, "resume")
        rec = self.runs.get(run_id)
        if not rec:
            raise KeyError(f"未知运行记录：{run_id}")
        approval = rec.get("_approval_obj")
        if rec["status"] == "PENDING_APPROVAL" and (not approval or approval.state == "PENDING"):
            return self._public(rec)
        po = rec.get("purchase_order") or {}
        lead = int((rec.get("supplier") or {}).get("recommended", {}).get("lead_time_days", 0))
        if approval and approval.state == "EXECUTED" and po.get("erp_receipt"):
            po["erp_receipt"] = control.erp_write_po(po, self.supplier_master, self.receipts)
            # FR-035/037：完成后仍可按新观察日推进到货状态（scheduled → arrived）
            rec["arrival"] = control.arrival_tracking(po, lead, as_of=as_of or rec.get("as_of"))
            return self._public(rec)
        if approval and approval.state == "APPROVED":
            approval.execute()
            rec["approval"] = approval.to_dict()
            receipt = control.erp_write_po(po, self.supplier_master, self.receipts)
            po["erp_receipt"] = receipt
            po["status"] = "confirmed" if receipt.get("status") == "confirmed" else "failed"
            rec["arrival"] = control.arrival_tracking(po, lead, as_of=as_of or rec.get("as_of"))
            rec["status"] = "COMPLETED" if po["status"] == "confirmed" else "FAILED"
            rec["checkpoint"] = "arrival"
            self.ledger.record("erp_write", receipt.get("po_no") or po.get("po_id"),
                               po.get("risk") or "low", po["status"],
                               approval_id=rec["approval"].get("approval_id"),
                               idempotency_key=po.get("idempotency_key"),
                               policy_version=rec["replenishment"].get("policy_version", "v1"))
        elif approval and approval.state == "REJECTED":
            rec["status"] = "REJECTED"
            po["status"] = "rejected"
            rec["checkpoint"] = "rejected"
            self.ledger.record("purchase_order", po.get("po_id"), po.get("risk") or "medium", "REJECTED",
                               approval_id=rec["approval"].get("approval_id"),
                               idempotency_key=po.get("idempotency_key"),
                               policy_version=rec["replenishment"].get("policy_version", "v1"))
        return self._public(rec)

    @staticmethod
    def _public(rec: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in rec.items() if k != "_approval_obj"}
