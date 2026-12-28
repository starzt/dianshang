# -*- coding: utf-8 -*-
"""利润测算（FBA 费用模型，测算口径）。

对应 V1.2 需求 FR-010：售价、采购成本、重量尺寸、类目、头程运费、关税与平台/FBA 费用；
FBA 按尺寸档位（小号标准 / 大号标准 / 大件超尺寸）查表；佣金 15%（最低 $0.30）。
所有费率来自 config.RESEARCH['fee_table']，结果明确标注为「测算/估算」并与 ERP 汇率联动。
"""
from __future__ import annotations

from typing import Any

from shared.infrastructure import config


def _size_tier(weight: float, dims: tuple[float, float, float], ft: dict) -> str:
    w, l, h = sorted(dims, reverse=True)
    sm = sorted(ft["small_max_cm"], reverse=True)
    ov = sorted(ft["oversize_max_cm"], reverse=True)
    if weight <= ft["small_weight_kg"] and w <= sm[0] and l <= sm[1] and h <= sm[2]:
        return "小号标准"
    if weight <= ft["oversize_weight_kg"] and w <= ov[0] and l <= ov[1] and h <= ov[2]:
        return "大号标准"
    return "大件超尺寸"


def estimate_profit(price_usd: float, cost_cny: float, fx_rate: float, weight_kg: float | None = None,
                    extra_freight_cny: float = 0.0, category: str = "default",
                    dimensions_cm: tuple[float, float, float] | None = None,
                    import_duty_rate: float | None = None, marketplace: str = "US") -> dict[str, Any]:
    mp_key = str(marketplace or "US").upper()
    tables = config.RESEARCH.get("fee_tables") or {"US": config.RESEARCH["fee_table"]}
    ft = tables.get(mp_key) or config.RESEARCH["fee_table"]
    weight = float(weight_kg if weight_kg is not None else config.RESEARCH["profit_weight_kg"])
    dims = tuple(float(x) for x in (dimensions_cm or (config.RESEARCH["profit_length_cm"],
                                                      config.RESEARCH["profit_width_cm"],
                                                      config.RESEARCH["profit_height_cm"])))
    tier = _size_tier(weight, dims, ft)
    price = round(float(price_usd), 2)
    cost_cny = round(float(cost_cny), 2)
    fx_rate = float(fx_rate)
    referral = round(max(price * ft["referral_rate"], ft["referral_min"]), 2)
    if tier == "小号标准":
        fba = round(float(ft["fba_small_standard"]), 2)
        fba_note = f"小号标准固定 ${fba:.2f}（≤{ft['small_weight_kg']}kg 且尺寸≤{'×'.join(str(int(x)) for x in ft['small_max_cm'])}cm）"
    elif tier == "大件超尺寸":
        fba = round(float(ft["fba_oversize_base"]) + ft["fba_per_kg"] * weight, 2)
        fba_note = f"大件超尺寸基础 ${ft['fba_oversize_base']:.2f} + ${ft['fba_per_kg']:.2f}/kg × {weight}kg"
    else:
        fba = round(float(ft["fba_base"]) + ft["fba_per_kg"] * weight, 2)
        fba_note = f"大号标准基础 ${ft['fba_base']:.2f} + ${ft['fba_per_kg']:.2f}/kg × {weight}kg"
    storage = round(ft["storage_per_unit"], 2)
    return_rate = float(ft["return_rate"])
    return_loss = round(price * return_rate * (ft["return_loss_rate"] + 0.6), 2)  # 退货损耗 + 退货运费/折价估算
    cost_usd = round(cost_cny / fx_rate, 2) if fx_rate > 0 else None
    freight_usd = round(float(extra_freight_cny) / fx_rate, 2) if fx_rate > 0 else 0.0
    duty_rate = float(ft.get("import_duty_rate", 0.0) if import_duty_rate is None else import_duty_rate)
    duty_usd = round((cost_cny + float(extra_freight_cny)) * duty_rate / fx_rate, 2) if duty_rate and fx_rate > 0 else 0.0
    lines = [
        {"name": "商品采购成本", "amount_usd": cost_usd, "amount_cny": round(cost_cny, 2), "note": f"¥{cost_cny:.2f} ÷ 汇率 {fx_rate}"},
        {"name": "平台佣金（referral fee）", "amount_usd": referral, "amount_cny": round(referral * fx_rate, 2),
         "note": f"售价 × {ft['referral_rate'] * 100:.1f}%（最低 ${ft['referral_min']:.2f}）"},
        {"name": "FBA 配送费", "amount_usd": fba, "amount_cny": round(fba * fx_rate, 2), "note": fba_note},
        {"name": "仓储费", "amount_usd": storage, "amount_cny": round(storage * fx_rate, 2), "note": "按件月度仓储估算"},
        {"name": "退货损耗计提", "amount_usd": return_loss, "amount_cny": round(return_loss * fx_rate, 2),
         "note": f"退货率 {return_rate * 100:.1f}% × 折损/运费估算"},
    ]
    if freight_usd:
        lines.append({"name": "头程运费", "amount_usd": freight_usd, "amount_cny": round(float(extra_freight_cny), 2), "note": "用户填写"})
    if duty_usd:
        lines.append({"name": "进口关税", "amount_usd": duty_usd, "amount_cny": round(duty_usd * fx_rate, 2),
                      "note": f"(采购成本+头程) × 关税率 {duty_rate * 100:.2f}%（估算）"})
    total_usd = round(sum(x["amount_usd"] or 0 for x in lines), 2)
    net_profit = round(price - total_usd, 2)
    net_margin = round(net_profit / price, 4) if price > 0 else 0.0
    gross_profit = round(price - (cost_usd or 0) - freight_usd, 2)
    gross_margin = round(gross_profit / price, 4) if price > 0 else 0.0
    target = float(config.RESEARCH["profit_target_margin"])
    return {
        "price_usd": price, "cost_cny": cost_cny, "fx_rate": fx_rate, "weight_kg": weight, "marketplace": mp_key,
        "size_tier": tier, "dimensions_cm": list(dims), "import_duty_rate": duty_rate,
        "lines": lines, "total_cost_usd": total_usd, "total_cost_cny": round(total_usd * fx_rate, 2),
        "net_profit_usd": net_profit, "net_margin": net_margin, "gross_profit_usd": gross_profit, "gross_margin": gross_margin,
        "target_margin": target, "meets_target": net_margin >= target,
        "conditions": {
            "售价": f"${price:.2f}", "采购成本": f"¥{cost_cny:.2f}（≈${cost_usd:.2f}）", "汇率 USD→CNY": fx_rate,
            "重量": f"{weight}kg", "尺寸(cm)": "×".join(str(x) for x in dims), "FBA 尺寸档": tier, "类目": category,
            "头程运费": f"¥{float(extra_freight_cny):.2f}", "关税率": f"{duty_rate * 100:.2f}%", "站点": mp_key,
            "费率口径": f"亚马逊 {mp_key} 站参考费率：" + f"佣金 {ft['referral_rate'] * 100:.0f}%（最低 ${ft['referral_min']:.2f}）、FBA {tier}、仓储 ${ft['storage_per_unit']:.2f}/件、退货率 {ft['return_rate'] * 100:.0f}%",
        },
        "assumptions_note": "费用为估算模型，未含广告、长期仓储、促销折扣与平台政策差异；关税率未设置时按 0 估算，正式决策前请以实际报价与平台费用为准。",
    }


def capital_occupation(cost_cny: float, moq: int | None, trial_qty: int | None) -> dict[str, Any] | None:
    """首批资金占用测算：moq × 成本；若试销数量小于 MOQ，计算多备库存与多占用资金。"""
    if not moq or moq <= 0 or cost_cny is None or cost_cny <= 0:
        return None
    first_order = round(moq * cost_cny, 2)
    out: dict[str, Any] = {"moq": int(moq), "unit_cost_cny": round(cost_cny, 2), "first_order_capital_cny": first_order,
                           "trial_qty": int(trial_qty) if trial_qty else None,
                           "note": "首批货款 = 起订量 × 采购单价，另计物流与推广费用"}
    if trial_qty and trial_qty > 0 and trial_qty < moq:
        extra_qty = int(moq) - int(trial_qty)
        out["extra_qty"] = extra_qty
        out["trial_capital_cny"] = round(trial_qty * cost_cny, 2)
        out["extra_capital_cny"] = round(extra_qty * cost_cny, 2)
        out["note"] = f"计划试销 {trial_qty} 件，但 MOQ 为 {moq} 件：需多备 {extra_qty} 件，多占用货款 ¥{out['extra_capital_cny']:,.2f}；建议先谈小批量试单或寻找其他供应商"
    return out
