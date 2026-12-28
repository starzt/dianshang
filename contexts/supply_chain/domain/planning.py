# -*- coding: utf-8 -*-
"""补货数量确定性计算、停止条件、在途抵扣与幂等（V1.2 FR-019~023 / 9.2.1~9.2.3）。"""
from __future__ import annotations

import math
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

STOP_REASONS = (
    "missing_sales", "negative_inventory", "invalid_carton", "budget_conflict",
    "idempotency_conflict", "no_compliant_supplier", "missing_rule", "invalid_idempotency_key",
)
STOP_LABELS = {
    "missing_sales": "销量缺失，停止计算（不臆造销量）",
    "negative_inventory": "库存为负，停止计算（需先核实库存快照）",
    "invalid_carton": "箱规为 0 或非法，无法取整",
    "budget_conflict": "货值超预算，停止（不擅自减量）",
    "idempotency_conflict": "同幂等键已存在草稿且数量不一致",
    "no_compliant_supplier": "无合规供应商，停止推荐",
    "missing_rule": "补货规则缺失（交期/安全天数/MOQ/箱规）",
    "invalid_idempotency_key": "缺少幂等键，拒绝生成草稿",
}


def d(value: Any, default: str = "0") -> Decimal:
    try:
        return Decimal(str(value if value not in (None, "") else default))
    except Exception:  # noqa: BLE001
        return Decimal(default)


def money(x: Decimal) -> float:
    return float(x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def effective_in_transit(shipments: list[dict], target_arrival: str | None = None) -> tuple[int, list[str]]:
    """FR-021：按货件号去重；仅抵扣已确认且带预计可售日、且预计可售日 ≤ 目标到仓日的货件。

    缺少目标到仓日时无法判断货件是否能在目标到仓日前可售，保守起见不抵扣任何货件。
    去重仅在货件通过全部校验后进行，避免同货件号的第一条无效记录屏蔽后续有效记录。
    """
    seen: set[str] = set()
    total = 0
    used: list[str] = []
    if not target_arrival:
        return 0, []
    for sh in shipments or []:
        sid = str(sh.get("shipment_id") or sh.get("id") or "")
        if not sid or sid in seen:
            continue
        # 缺失 confirmed 不能视为已确认（只有明确确认才可抵扣）
        if str(sh.get("confirmed", "")).strip().lower() not in ("true", "1", "yes", "confirmed"):
            continue
        eta = str(sh.get("eta_available") or sh.get("eta") or "").strip()[:10]
        if not eta:
            # 缺少预计可售日无法判断是否早于目标到仓日，不抵扣
            continue
        if eta > target_arrival:
            continue
        qty = int(d(sh.get("qty")))
        if qty > 0:
            seen.add(sid)
            total += qty
            used.append(sid)
    return total, used


def derive_sales_window(sales_window: dict[str, Any]) -> tuple[Decimal | None, str]:
    """FR-019 / 9.2.1：优先取最长自然窗口，剔除取消量与促销峰值；返回 (日均净销量, 口径来源)。"""
    windows = sales_window.get("windows") if isinstance(sales_window, dict) else None
    if isinstance(windows, list) and windows:
        natural = [w for w in windows if isinstance(w, dict) and not w.get("is_promo")]
        if not natural:
            return None, "无自然（非促销）销售窗口"
        # 最长自然窗口：days 最大；同天数优先非促销、无取消
        pick = max(natural, key=lambda w: (int(d(w.get("days") or 0)), -int(d(w.get("qty_cancelled") or 0))))
        days = int(d(pick.get("days")))
        sold = d(pick.get("qty_sold"))
        cancelled = d(pick.get("qty_cancelled") or 0)
        if days <= 0 or pick.get("qty_sold") in (None, ""):
            return None, "自然窗口缺少有效销量/天数"
        net = max(Decimal("0"), sold - cancelled)
        return net / Decimal(days), f"最长自然窗口（{days} 天，已剔除取消 {cancelled}，促销窗口已排除）"
    if sales_window.get("is_promo"):
        return None, "仅有促销窗口，不用于日均销量推导"
    qty_sold = sales_window.get("qty_sold")
    days = int(d(sales_window.get("days")))
    if qty_sold is None or qty_sold == "" or days <= 0:
        return None, "缺少自然销售窗口（qty_sold/days）"
    cancelled = d(sales_window.get("qty_cancelled") or 0)
    net = max(Decimal("0"), d(qty_sold) - cancelled)
    return net / Decimal(days), "单一自然窗口（已剔除取消）"


def check_idempotency(idempotency_key: str, suggested_qty: int, drafts: dict[str, int] | None) -> str | None:
    """FR-022 / 9.2.7：同键换数量 → idempotency_conflict。"""
    if not idempotency_key:
        return "invalid_idempotency_key"
    if drafts and idempotency_key in drafts and int(drafts[idempotency_key]) != int(suggested_qty):
        return "idempotency_conflict"
    return None


def approval_route(cargo_value_cny: Decimal, policy_version: str = "v1") -> str:
    """FR-023 / 9.2.4：<1万 auto；1万–50万 approval；>50万 multi_approval（阈值随策略版本）。"""
    if policy_version not in ("v1", "v2"):
        raise ValueError(f"未知策略版本：{policy_version}")
    thresholds = {"v1": (Decimal("10000"), Decimal("500000")), "v2": (Decimal("20000"), Decimal("500000"))}
    low_max, high_min = thresholds[policy_version]
    v = d(cargo_value_cny)
    if v < low_max:
        return "auto"
    if v <= high_min:
        return "approval"
    return "multi_approval"


def calculate_replenishment(
    sales_window: dict[str, Any],
    inventory: dict[str, Any],
    in_transit: list[dict[str, Any]],
    rule: dict[str, Any],
    as_of: str | None = None,
    idempotency_key: str | None = None,
    drafts: dict[str, int] | None = None,
    budget_cny: float | None = None,
    policy_version: str = "v1",
    suppliers: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """FR-019 / 9.2.1 纯确定性补货计算；遇停止条件立即短路，绝不硬凑或擅自减量。"""
    out: dict[str, Any] = {
        "as_of": as_of, "idempotency_key": idempotency_key, "status": "ok", "stop_reason": None,
        "stop_label": None, "calculation": None, "approval_route": None, "policy_version": policy_version,
    }
    # 策略版本非法时立即报错（不因后续停止条件提前返回而漏校验）
    approval_route(Decimal("0"), policy_version)

    def stop(code: str) -> dict[str, Any]:
        out.update({"status": "STOPPED", "stop_reason": code, "stop_label": STOP_LABELS[code]})
        return out

    # 停止条件：规则 / 销量 / 库存 / 箱规
    lead = d(rule.get("lead_time_days"))
    safety = d(rule.get("safety_days"))
    carton = int(d(rule.get("carton")))
    moq = int(d(rule.get("moq")))
    unit_cost = d(rule.get("unit_cost"))
    if lead <= 0 or safety < 0 or moq <= 0 or carton <= 0 or unit_cost <= 0:
        return stop("invalid_carton" if carton <= 0 else "missing_rule")
    on_hand = d(inventory.get("on_hand"))
    fba = d(inventory.get("fba"))
    if on_hand < 0 or fba < 0:
        return stop("negative_inventory")
    daily, sales_basis = derive_sales_window(sales_window)
    if daily is None:
        return stop("missing_sales")
    # 自然销售窗口净销量 ÷ 窗口天数（已剔除取消，排除促销窗口，取最长自然窗口）
    target_arrival = None
    if as_of and lead > 0:
        from datetime import date, timedelta
        try:
            target_arrival = (date.fromisoformat(as_of) + timedelta(days=int(lead))).isoformat()
        except ValueError:
            pass
    # FR-021：仅抵扣预计可售日不晚于目标到仓日的已确认货件
    in_transit_qty, used_shipments = effective_in_transit(in_transit, target_arrival)
    # 未验证在途（缺确认/ETA、或 ETA 晚于目标到仓日、或 ERP inbound 聚合）不计入抵扣，
    # 但单独透出明细与合计，避免建议量偏高被误认为完整净缺口。
    used_set = set(used_shipments)
    unverified_details = []
    for sh in in_transit or []:
        sid = str(sh.get("shipment_id") or sh.get("id") or "")
        qty_u = int(d(sh.get("qty")))
        if qty_u <= 0 or sid in used_set:
            continue
        reason = "ERP inbound 聚合（缺确认/ETA）" if sh.get("unverified_inbound") else (
            "缺少确认或 ETA" if not sh.get("confirmed") or not (sh.get("eta_available") or sh.get("eta")) else "ETA 晚于目标到仓日")
        unverified_details.append({"shipment_id": sid, "qty": qty_u,
                                   "status_text": sh.get("status_text"), "reason": reason})
    unverified_inbound = sum(x["qty"] for x in unverified_details)
    target_stock = daily * (lead + safety)
    net_gap = max(Decimal("0"), target_stock - on_hand - fba - Decimal(in_transit_qty))
    suggested = int(math.ceil(max(float(net_gap), moq) / carton) * carton)
    cargo = Decimal(suggested) * unit_cost
    out["calculation"] = {
        "daily_sales": money(daily), "sales_window_basis": sales_basis, "target_arrival": target_arrival,
        "target_stock": money(target_stock), "effective_in_transit": in_transit_qty,
        # 供结果卡片展示可复算链路：现存/FBA 与交期/安全天数（均为确定性输入，不参与额外推断）
        "on_hand": money(on_hand), "fba": money(fba),
        "lead_time_days": money(lead), "safety_days": money(safety),
        "used_shipments": used_shipments, "net_gap": money(net_gap),
        "suggested_qty": suggested, "carton": carton, "moq": moq,
        "unit_cost": money(unit_cost), "cargo_value_cny": money(cargo),
        "unverified_inbound_qty": unverified_inbound,
        "unverified_shipments": unverified_details,
        "in_transit_note": (f"存在 {unverified_inbound} 件未验证在途未计入抵扣（缺确认/ETA 或晚于目标到仓日），建议量可能偏高"
                            if unverified_inbound > 0 else ""),
        "formula": "目标库存=日均销量×(交期+安全天数)；净缺口=max(0,目标库存−现存−FBA−有效在途)；建议量=ceil(max(净缺口,MOQ)/箱规)×箱规",
    }
    # 幂等校验 & 预算冲突（货值超预算时停止，不擅自减量）
    idem = check_idempotency(idempotency_key or "", suggested, drafts)
    if idem:
        return stop(idem)
    if budget_cny is not None and cargo > d(budget_cny):
        return stop("budget_conflict")
    if suppliers is not None and not any(str(s.get("compliance") or "").strip().lower() == "ok" for s in suppliers):
        return stop("no_compliant_supplier")
    out["approval_route"] = approval_route(cargo, policy_version)
    return out
