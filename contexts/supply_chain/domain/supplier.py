# -*- coding: utf-8 -*-
"""供应商合规过滤、加权评分与推荐理由（V1.2 FR-024~026 / 9.2.2）。"""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from contexts.supply_chain.domain.planning import d, money

WEIGHTS = {"price": 0.40, "lead_time": 0.30, "quality": 0.20, "moq": 0.10}


def _is_compliant(supplier: dict[str, Any]) -> bool:
    """FR-024 / 9.2.2：仅 compliance == "ok" 进入评分；缺失或其它取值一律视为不合规剔除。"""
    return str(supplier.get("compliance") or "").strip().lower() == "ok"


def _demand_qty(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        n = int(float(value))
        return n if n > 0 else None
    except (TypeError, ValueError):
        return None


def select_supplier(suppliers: list[dict[str, Any]], demand_qty: int | str | None = None) -> dict[str, Any]:
    """合规硬过滤 → 有效报价校验 → MOQ 约束 → 各维度归一化(最优 100) → 加权降序 → 推荐理由。"""
    compliant = [s for s in suppliers or [] if _is_compliant(s)]
    filtered = [s for s in suppliers or [] if not _is_compliant(s)]
    # 价格/交期/MOQ 缺失或非正数视为无效候选，不能参与评分（避免 0 值反得满分）
    valid = []
    invalid = []
    for s in compliant:
        if d(s.get("price")) > 0 and d(s.get("lead_time_days")) > 0 and d(s.get("moq")) > 0:
            valid.append(s)
        else:
            invalid.append(s)
    demand = _demand_qty(demand_qty)
    # 有明确需求数量时，MOQ 高于需求量的供应商不可推荐（避免生成低于 MOQ 的采购单）
    moq_excluded = []
    if demand is not None:
        eligible = [s for s in valid if d(s.get("moq")) <= demand]
        moq_excluded = [s for s in valid if d(s.get("moq")) > demand]
    else:
        eligible = valid
    excluded = filtered + invalid + moq_excluded
    if not eligible:
        return {"status": "STOPPED", "stop_reason": "no_compliant_supplier", "candidates": [],
                "excluded": [s.get("supplier_id") or s.get("name") for s in excluded],
                "excluded_detail": {
                    "non_compliant": [s.get("supplier_id") or s.get("name") for s in filtered],
                    "invalid_quote": [s.get("supplier_id") or s.get("name") for s in invalid],
                    "moq_exceeds_demand": [s.get("supplier_id") or s.get("name") for s in moq_excluded],
                }}
    prices = [d(s.get("price")) for s in eligible]
    leads = [d(s.get("lead_time_days")) for s in eligible]
    moqs = [d(s.get("moq")) for s in eligible]
    min_price, min_lead, min_moq = min(prices), min(leads), min(moqs)
    rows = []
    for s in eligible:
        price, lead, moq = d(s.get("price")), d(s.get("lead_time_days")), d(s.get("moq"))
        qscore = Decimal("60") if s.get("quality_note") else Decimal("100")
        pscore = min_price / price * 100
        lscore = min_lead / lead * 100
        mscore = min_moq / moq * 100
        total = (pscore * Decimal("0.40") + lscore * Decimal("0.30") +
                 qscore * Decimal("0.20") + mscore * Decimal("0.10"))
        rows.append({
            "supplier_id": s.get("supplier_id") or s.get("name"),
            "name": s.get("name"), "price": money(price), "lead_time_days": int(lead),
            "moq": int(moq), "quality_note": s.get("quality_note"), "compliance": "ok",
            "scores": {"price": money(pscore), "lead_time": money(lscore), "quality": money(qscore), "moq": money(mscore)},
            "total_score": money(total),
        })
    rows.sort(key=lambda r: -r["total_score"])
    winner = rows[0]
    reasons = [f"综合得分 {winner['total_score']}（价格40% / 交期30% / 质量20% / MOQ10%），合规过滤通过"]
    runner = rows[1] if len(rows) > 1 else None
    if runner and winner["price"] > runner["price"] and winner["lead_time_days"] < runner["lead_time_days"]:
        reasons.append(f"胜者单价 ¥{winner['price']:g} 高于 {runner['supplier_id']} 的 ¥{runner['price']:g}，"
                       f"但交期 {winner['lead_time_days']} 天短于 {runner['lead_time_days']} 天：以更高单价换取降缺货风险")
    if demand is not None:
        reasons.append(f"MOQ {winner['moq']} ≤ 需求 {demand}，满足起订约束")
    if winner.get("quality_note"):
        reasons.append(f"存在质量备注「{winner['quality_note']}」，质量分已从 100 降至 60")
    return {"status": "ok", "recommended": winner, "candidates": rows, "reasons": reasons,
            "excluded": [s.get("supplier_id") or s.get("name") for s in excluded],
            "excluded_detail": {
                "non_compliant": [s.get("supplier_id") or s.get("name") for s in filtered],
                "invalid_quote": [s.get("supplier_id") or s.get("name") for s in invalid],
                "moq_exceeds_demand": [s.get("supplier_id") or s.get("name") for s in moq_excluded],
            }}
