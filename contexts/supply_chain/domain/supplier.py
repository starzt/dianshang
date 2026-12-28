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


def select_supplier(suppliers: list[dict[str, Any]], demand_qty: int | None = None) -> dict[str, Any]:
    """合规硬过滤 → 各维度归一化(最优 100) → 加权降序 → 推荐理由。"""
    compliant = [s for s in suppliers or [] if _is_compliant(s)]
    filtered = [s for s in suppliers or [] if not _is_compliant(s)]
    if not compliant:
        return {"status": "STOPPED", "stop_reason": "no_compliant_supplier", "candidates": [],
                "excluded": [s.get("supplier_id") or s.get("name") for s in filtered]}
    prices = [d(s.get("price")) for s in compliant]
    leads = [d(s.get("lead_time_days")) for s in compliant]
    moqs = [d(s.get("moq")) for s in compliant]
    min_price, min_lead, min_moq = min(prices), min(leads), min(moqs)
    rows = []
    for s in compliant:
        price, lead, moq = d(s.get("price")), d(s.get("lead_time_days")), d(s.get("moq"))
        qscore = Decimal("60") if s.get("quality_note") else Decimal("100")
        pscore = (min_price / price * 100) if price > 0 else Decimal("100")
        lscore = (min_lead / lead * 100) if lead > 0 else Decimal("100")
        mscore = (min_moq / moq * 100) if moq > 0 else Decimal("100")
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
    if demand_qty and winner["moq"] <= demand_qty:
        reasons.append(f"MOQ {winner['moq']} ≤ 需求 {demand_qty}，满足起订约束")
    if winner.get("quality_note"):
        reasons.append(f"存在质量备注「{winner['quality_note']}」，质量分已从 100 降至 60")
    return {"status": "ok", "recommended": winner, "candidates": rows, "reasons": reasons,
            "excluded": [s.get("supplier_id") or s.get("name") for s in filtered]}
