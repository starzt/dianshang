# -*- coding: utf-8 -*-
"""P0/P1 需求修复回归测试（财务、供应链、广告、客服知识、选品、角色接口）。"""
from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if "DIANSHANG_STATE_DB" not in os.environ:
    os.environ["DIANSHANG_STATE_DB"] = str(ROOT / "data" / "test_p0p1_state.db")

from composition.registry import dispatch  # noqa: E402
from contracts.agent import AgentError  # noqa: E402


class TestFinanceP0Fixes(unittest.TestCase):
    def test_missing_costs_and_fx_stop_and_no_decimal_json_error(self):
        self.assertEqual(dispatch("finance", "profit_bridge", {"gross_sales": 1000, "cost_cny": 1400, "fx": None}).data["status"], "STOPPED")
        self.assertEqual(dispatch("finance", "profit_bridge", {"gross_sales": 1000}).data["status"], "STOPPED")
        orders = [{"order_no": "O-1", "transaction_type": "sale", "currency": "USD", "period": "2026-09",
                   "expected_amount": 1000, "record_id": "ORD-1"}]
        settles = [{"order_no": "O-1", "transaction_type": "sale", "currency": "USD", "period": "2026-09",
                    "actual_amount": 950, "record_id": "STL-1"}]
        r = dispatch("finance", "match_reconcile", {"orders": orders, "settlements": settles})
        json.dumps(r.to_dict())  # 不应抛 Decimal 序列化错误
        d = r.data["diffs"][0]
        self.assertIsInstance(d["impact_scale"], float)
        self.assertIn("evidence_source", d)
        # 一对多不再把缺失侧按 0 造虚假差异
        r2 = dispatch("finance", "match_reconcile", {"orders": orders * 2, "settlements": settles})
        self.assertEqual(len(r2.data["diffs"]), 1)
        self.assertTrue(r2.data["unmatched"])
        # 多 SKU 混币种阻断
        self.assertEqual(dispatch("finance", "multi_sku_margin", {"items": [
            {"sku": "A", "net_sales": 100, "contribution_profit": 10, "currency": "USD"},
            {"sku": "B", "net_sales": 100, "contribution_profit": 20, "currency": "CNY"}]}).data["status"], "STOPPED")

    def test_calibers_refund_reversal_and_month_end_refresh(self):
        cal = dispatch("finance", "calibers", {}).data
        self.assertEqual(len(cal["items"]), 4)
        rev = dispatch("finance", "refund_cost_reversal", {
            "refund_type": "退回可售", "unit_cost": 20, "quantity": 5, "restockable_qty": 4,
            "inspection_record": {"id": "I-1"}}).data
        self.assertEqual(rev["cost_reversal"], 80.0)
        need = dispatch("finance", "refund_cost_reversal", {"refund_type": "残次", "unit_cost": 20, "quantity": 5}).data
        self.assertEqual(need["status"], "待补证据")
        base = {"gross_sales": 1000, "discount": 50, "refund": 100, "cogs_usd": 200, "platform_fee": 120,
                "fulfillment_fee": 80, "ad_fee": 150, "contribution_profit": 300}
        m = dispatch("finance", "month_end_refresh", {
            "original": base, "new_adjustments": {"refund": 50}, "version": "v2",
            "business_date": "2026-12-01", "observed_at": "2026-12-31"}).data
        self.assertEqual(m["new_contribution_profit"], 250.0)
        self.assertEqual(m["original_contribution_profit"], 300)
        self.assertEqual(m["history"][0]["caliber_version"], "v2")


class TestSupplyChainP0Fixes(unittest.TestCase):
    def test_in_transit_strict_and_sales_window_derivation(self):
        from contexts.supply_chain.domain import gold, planning
        g = gold.gold_replenishment()
        shipments = [
            {"shipment_id": "S1", "qty": 10, "eta_available": "2026-09-20"},  # 缺 confirmed
            {"shipment_id": "S2", "qty": 20, "confirmed": True},  # 缺 ETA
            {"shipment_id": "S3", "qty": 30, "confirmed": True, "eta_available": "2026-09-21"},
        ]
        qty, used = planning.effective_in_transit(shipments, "2026-09-21")
        self.assertEqual(qty, 30)
        self.assertEqual(used, ["S3"])
        daily, basis = planning.derive_sales_window({"windows": [
            {"qty_sold": 100, "days": 3, "is_promo": False},
            {"qty_sold": 900, "days": 30, "is_promo": True},
            {"qty_sold": 600, "qty_cancelled": 60, "days": 10, "is_promo": False},
        ]})
        self.assertEqual(float(daily), 54.0)
        self.assertIn("最长自然窗口", basis)

    def test_multi_approval_unique_po_and_plan_idempotency(self):
        from contexts.supply_chain.domain import control, gold
        from contexts.supply_chain.application.orchestrator import SupplyOrchestrator
        ap = control.Approval("PO-X", ["采购经理", "财务", "负责人"])
        ap.submit()
        ap.approve("采购经理")
        self.assertEqual(ap.state, "PENDING")
        ap.approve("财务")
        self.assertEqual(ap.state, "PENDING")
        ap.approve("负责人")
        self.assertEqual(ap.state, "APPROVED")
        self.assertEqual(len(ap.approved_by), 3)
        g = gold.gold_replenishment()
        orch = SupplyOrchestrator(supplier_master=gold.gold_supplier_master())
        a = orch.run(g["sku_key"], g["as_of"], "k-1", "planner", g["sales_window"], g["inventory"], g["in_transit"],
                     g["rule"], gold.gold_suppliers())
        b = orch.run(g["sku_key"], g["as_of"], "k-2", "planner", g["sales_window"], g["inventory"], g["in_transit"],
                     g["rule"], gold.gold_suppliers())
        # 分别批准并完成写入，PO 号不重复
        for r in (a, b):
            orch.approve(r["run_id"], "采购经理", "approve")
        po_nos = {r.get("purchase_order", {}).get("erp_receipt", {}).get("po_no")
                  for r in orch.runs.values() if r.get("purchase_order")}
        self.assertEqual(len(po_nos), 2)
        self.assertIn("PO-2026-0001", po_nos)
        # plan_replenishment 也写幂等草稿
        from contexts.supply_chain.application.service import SupplyChainService
        svc = SupplyChainService()
        with mock.patch.object(svc, "_erp_inputs") as m:
            m.return_value = {"sales_window": g["sales_window"], "inventory": g["inventory"],
                              "in_transit": g["in_transit"], "rule": g["rule"], "in_transit_source": "test"}
            r1 = svc.handle("plan_replenishment", {"sku": "X", "idempotency_key": "same-key", "as_of": "2026-09-16"}, None)
            self.assertEqual(r1.data["status"], "ok")
            g2 = {**g, "sales_window": {"qty_sold": 650, "days": 10, "is_promo": False}}
            m.return_value = {"sales_window": g2["sales_window"], "inventory": g["inventory"],
                              "in_transit": g["in_transit"], "rule": g["rule"], "in_transit_source": "test"}
            r2 = svc.handle("plan_replenishment", {"sku": "X", "idempotency_key": "same-key", "as_of": "2026-09-16"}, None)
            self.assertEqual(r2.data["stop_reason"], "idempotency_conflict")

    def test_explain_run_record_uses_nested_fields(self):
        from contexts.supply_chain.domain import control
        text = control.explain_decision({"run_id": "R1", "status": "PENDING_APPROVAL",
                                         "replenishment": {"calculation": {"suggested_qty": 240, "cargo_value_cny": 4800}},
                                         "purchase_order": {"po_id": "PO-DRAFT-1", "supplier_id": "SUP-B",
                                                            "total": 4800, "approval_route": "approval", "risk": "low"},
                                         "approval": {"state": "PENDING"}})
        self.assertIn("240", text)
        self.assertIn("PO-DRAFT-1", text)


class TestAdsCustomerServiceAndSelectionFixes(unittest.TestCase):
    def test_advertising_strict_blocks(self):
        zero = dispatch("advertising", "funnel", {"impressions": 0, "clicks": 0, "orders": 0, "spend": 100, "sales": 0}).data
        self.assertIsNone(zero["roas"])
        rows = [{"fact_id": "F1", "currency": "USD", "attribution_window_days": "7"},
                {"fact_id": "F2", "currency": "CNY", "attribution_window_days": "14"}]
        self.assertEqual(dispatch("advertising", "weighted_aggregate", {"rows": rows}).data["status"], "BLOCKED")
        self.assertEqual(dispatch("advertising", "refuse_check", {"action": "set_budget"}).data["status"], "REFUSED")
        self.assertEqual(dispatch("advertising", "search_term_review", {"term": "x", "rules": [{"platform": "none"}]}).data["status"], "REVIEW_REQUIRED")
        self.assertEqual(dispatch("advertising", "drill_down", {"rows": rows, "filters": {}}).data["status"], "BLOCKED")
        with self.assertRaises(AgentError) as ctx:
            dispatch("advertising", "experiment", {"object": "C"})
        self.assertEqual(ctx.exception.code, "INVALID_PAYLOAD")

    def test_knowledge_security_and_cs_flows(self):
        from contexts.customer_service.domain import knowledge as kn
        s = kn.make_slice("KB", "退款", "退款规则", "买家可申请退款，平台按规则审核", "v1", "published",
                          effective_from="2026-01-01", effective_to="2026-12-31")
        teacher = kn.make_slice("KB-T", "退款", "教师规则", "教师内部退款规则", "v1", "published",
                                effective_from="2026-01-01", effective_to="2026-12-31", role="teacher")
        stu = dispatch("customer_service", "knowledge_search",
                       {"query": "退款", "slices": [s, teacher], "role": "admin"}, role="seller_operator").data
        self.assertEqual(len(stu["hits"]), 1)
        self.assertTrue(all(h.get("id") and len(h.get("sha256", "")) == 64 for h in stu["hits"]))
        tea = dispatch("customer_service", "knowledge_search",
                       {"query": "退款", "slices": [s, teacher]}, role="safety_compliance").data
        self.assertEqual(len(tea["hits"]), 2)
        bad_date = kn.rule_applicability({**s, "effective_to": "not-a-date"})
        self.assertFalse(bad_date["applicable"])
        self.assertEqual(bad_date["status"], "needs_review")
        cite = dispatch("customer_service", "citation_check", {"claim": "已为您退款", "source": "KB",
                                                               "section": "退款", "quoted_text": "申请退款",
                                                               "hits": stu["hits"]}).data
        self.assertFalse(cite["supported"])
        rma = dispatch("customer_service", "rma_transition", {"create": True, "order_no": "O1", "return_no": "R1"}, role="cs_agent").data
        rec = rma.get("record") or rma
        self.assertEqual(rec["stage"], "申请")
        skipped = dispatch("customer_service", "rma_transition", {"record": rec, "to_stage": "处置"}, role="cs_agent").data
        self.assertEqual(skipped["status"], "error")
        chat = dispatch("customer_service", "chat", {"message": "充电器发热冒烟了", "persist": False}, role="cs_agent").data
        self.assertTrue(chat.get("escalation", {}).get("escalate"))
        red = dispatch("customer_service", "redact", {"text": "地址 广东省深圳市南山区科技路 10 号 5 栋 501 室"}, role="cs_agent").data["redacted"]
        self.assertIn("[地址已脱敏]", red)
        hist = dispatch("customer_service", "conclusion_history",
                        {"history": [{"conclusion": {"v": 1}, "as_of": "2026-01-01"}],
                         "conclusion": {"v": 2}, "as_of": "2026-12-24"}, role="cs_agent").data
        self.assertEqual(hist["count"], 2)
        self.assertEqual(hist["history"][0]["conclusion"]["v"], 1)

    def test_selection_new_fixes(self):
        from contexts.selection.domain.intent import classify_intent
        r = classify_intent("我想在亚马逊美国站卖瑜伽垫，请做一次完整的选品调研，看看还有没有市场机会，值不值得做？", products={})
        self.assertEqual(r["intent"], "full_pipeline")
        self.assertEqual(r["keyword"], "瑜伽垫")
        self.assertNotEqual(classify_intent("帮我分析 costume 的市场机会", products={})["intent"], "profit")
        q = dispatch("selection", "ask", {"message": "你好，什么是 FBA？售价 29.99 美元"}, role="seller_operator").data
        self.assertTrue(q.get("qna"))

    def test_api_permission_guards(self):
        from api.routes import refresh, datalab
        from shared.infrastructure import access_control
        with self.assertRaises(AgentError) as ctx:
            refresh.require_refresh_permission("viewer", None)
        self.assertEqual(ctx.exception.http_status, 403)
        with self.assertRaises(AgentError) as ctx2:
            datalab.knowledge_search_payload({"query": "x"}, None)
        self.assertEqual(ctx2.exception.http_status, 401)
        with mock.patch.dict(os.environ, {"DATA_LAB_STUDENT_API_KEY": "student-key"}, clear=False):
            res = datalab.knowledge_search_payload({"query": "x"}, "student-key")
            self.assertEqual(res["role"], "student")


if __name__ == "__main__":
    unittest.main(verbosity=2)
