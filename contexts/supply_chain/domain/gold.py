# -*- coding: utf-8 -*-
"""V1.2 文档金样测试基准（仅用于单元测试 / 验收脚本，不作为 Web 业务数据）。

对应 ACC-011~026 与 §15.1.2 示例：
- 主场景：net_gap 230 → 建议 240，货值 4800
- 供应商：SUP-B（价高但交期短）胜出
- ERP 写入打桩：PO-2026-0001
"""
from __future__ import annotations


def gold_replenishment() -> dict:
    return {
        "sku_key": "store-A_T恤_白_M", "as_of": "2026-09-16", "idempotency_key": "demo-1",
        "sales_window": {"qty_sold": 600, "days": 10, "is_promo": False},
        "inventory": {"on_hand": 100, "fba": 50, "reserved": 0, "unavailable": 0},
        "in_transit": [{"shipment_id": "SH-1", "qty": 40, "confirmed": True, "eta_available": "2026-09-21"}],
        "rule": {"lead_time_days": 5, "safety_days": 2, "moq": 100, "carton": 20, "unit_cost": 20},
    }


def gold_suppliers() -> list[dict]:
    return [
        {"supplier_id": "SUP-A", "name": "供应商 A", "price": 18, "lead_time_days": 20, "moq": 100,
         "compliance": "ok", "quality_note": None},
        {"supplier_id": "SUP-B", "name": "供应商 B", "price": 20, "lead_time_days": 5, "moq": 100,
         "compliance": "ok", "quality_note": None},
        {"supplier_id": "SUP-C", "name": "供应商 C（不合规）", "price": 15, "lead_time_days": 3, "moq": 50,
         "compliance": "blocked", "quality_note": None},
    ]


def gold_supplier_master() -> list[dict]:
    return [{"supplier_id": "SUP-A"}, {"supplier_id": "SUP-B"}, {"supplier_id": "SUP-C"}]


def gold_stop_samples() -> list[dict]:
    """8 类停止条件金样（ACC-012 / ACC-024）。"""
    base = gold_replenishment()
    def variant(**kw):
        d = {k: (dict(v) if isinstance(v, dict) else (list(v) if isinstance(v, list) else v)) for k, v in base.items()}
        d.update(kw)
        return d
    return [
        {"expected": "missing_sales", "case": variant(sales_window={"qty_sold": None, "days": 10})},
        {"expected": "negative_inventory", "case": variant(inventory={"on_hand": -5, "fba": 50})},
        {"expected": "invalid_carton", "case": variant(rule={**base["rule"], "carton": 0})},
        {"expected": "budget_conflict", "case": variant(budget_cny=4000)},
        {"expected": "idempotency_conflict", "case": variant(drafts={"demo-1": 250})},
        {"expected": "no_compliant_supplier", "case": variant(suppliers=[{"supplier_id": "SUP-C", "compliance": "blocked"}])},
        {"expected": "missing_rule", "case": variant(rule={**base["rule"], "lead_time_days": 0})},
        {"expected": "invalid_idempotency_key", "case": variant(idempotency_key="")},
    ]
