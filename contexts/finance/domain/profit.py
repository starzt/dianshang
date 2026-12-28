# -*- coding: utf-8 -*-
"""利润与对账确定性计算（V1.2 FR-042~056 / 9.3）。

原则：先核口径，再拆要素，最后解释差异；绝不让模型先编一个原因。
金额全部使用 Decimal / 分币整数，输出统一保留两位；比率先汇总金额再相除。
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any

CENT = Decimal("0.01")


def D(v: Any) -> Decimal:
    try:
        return Decimal(str(v if v not in (None, "") else "0"))
    except Exception:  # noqa: BLE001
        return Decimal("0")


def parse_decimal(v: Any) -> Decimal | None:
    """严格解析金额：None/空串返回 None；非数字、NaN、Infinity 返回 None（不静默按 0）。"""
    if v in (None, ""):
        return None
    try:
        s = str(v).strip().replace(",", "")
        if not s:
            return None
        d = Decimal(s)
        return d if d.is_finite() else None
    except Exception:  # noqa: BLE001
        return None


def cents(v: Any) -> int:
    """原始分币整数（若传入元字符串则转分币）。"""
    return int((D(v) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def yuan(v: Any) -> Decimal:
    """分币整数 → 元 Decimal。"""
    return (D(v) / Decimal("100")).quantize(CENT, rounding=ROUND_HALF_UP)


def fmt(v: Decimal) -> float:
    return float(v.quantize(CENT, rounding=ROUND_HALF_UP))


CALIBERS = {
    "订单额": "商品交易规模（标价销售 − 折扣），不等同于净实收或银行到账",
    "净实收": "收款 − 已退款",
    "贡献利润": "按定义减直接成本（净销售 − 商品成本 − 平台费 − 履约费 − 广告费）",
    "结算": "平台应付或实付金额",
}


def deduction_scope(caliber: str, custom: dict[str, str] | None = None) -> dict[str, str]:
    """FR-042：任何「利润」都必须附扣费范围表；未知项不按 0 处理。"""
    base = {
        "订单额": {"折扣": "已扣", "退款": "未扣", "商品成本": "未扣", "平台费": "未扣", "履约费": "未扣", "广告费": "未扣"},
        "净实收": {"折扣": "已扣（若收款为折后）", "退款": "已扣", "商品成本": "未扣", "平台费": "未扣", "履约费": "未扣", "广告费": "未扣"},
        "贡献利润": {"折扣": "已扣", "退款": "已扣", "商品成本": "已扣", "平台费": "已扣", "履约费": "已扣", "广告费": "已扣"},
        "结算": {"折扣": "未知", "退款": "可能跨期", "商品成本": "未扣", "平台费": "视结算明细", "履约费": "视结算明细", "广告费": "未扣"},
    }
    out = dict(base.get(caliber, base["贡献利润"]))
    if custom:
        out.update(custom)
    return out


def fx_convert(amount_cny: Any, fx: dict[str, Any] | None, as_of: str | None = None) -> tuple[Decimal | None, dict[str, Any]]:
    """FR-044 / 9.3.2：方向固定 1 USD = rate CNY；缺源/缺日期/缺汇率即停，不用今天汇率或 1。"""
    meta = {"direction": "1 USD = rate CNY", "rate": None, "fx_date": None, "fx_source": None,
            "effective_date": None, "status": "ok", "stop_reason": None}
    if not fx:
        meta.update({"status": "STOPPED", "stop_reason": "缺少汇率（fx_source / fx_date / rate 均为空）"})
        return None, meta
    rate = D(fx.get("rate"))
    src = str(fx.get("fx_source") or fx.get("source") or "").strip()
    date_val = str(fx.get("fx_date") or fx.get("effective_date") or "").strip()
    direction = str(fx.get("direction") or "").strip()
    base = str(fx.get("base_currency") or "USD").upper()
    quote = str(fx.get("quote_currency") or "CNY").upper()
    meta.update({"rate": fmt(rate), "fx_date": date_val, "effective_date": date_val, "fx_source": src,
                 "direction": direction or None, "base_currency": base, "quote_currency": quote})
    if rate <= 0 or not src or not date_val or not direction or (base, quote) != ("USD", "CNY"):
        meta.update({"status": "STOPPED", "stop_reason": "汇率缺失或无效（必须带 USD/CNY 方向、日期与来源），停止折算"})
        return None, meta
    # FR-044：方向必须是 1 USD = rate CNY，不能反向使用
    d_norm = direction.lower().replace(" ", "")
    if "usd" not in d_norm or "cny" not in d_norm or d_norm.find("usd") > d_norm.find("cny"):
        meta.update({"status": "STOPPED", "stop_reason": f"汇率方向非法（{direction}），必须为 1 USD = rate CNY"})
        return None, meta
    # FR-044：日期必须可解析为 YYYY-MM-DD
    try:
        from datetime import date as _date
        _date.fromisoformat(date_val)
        if as_of:
            _date.fromisoformat(str(as_of)[:10])
    except ValueError:
        meta.update({"status": "STOPPED", "stop_reason": f"汇率日期或观察日非法（{date_val} / {as_of}），无法核验历史汇率"})
        return None, meta
    if as_of and date_val > str(as_of)[:10]:
        meta.update({"status": "STOPPED", "stop_reason": f"汇率日期 {date_val} 晚于观察日 {as_of}，历史订单须使用其保存汇率"})
        return None, meta
    amount = parse_decimal(amount_cny)
    if amount is None:
        meta.update({"status": "STOPPED", "stop_reason": f"折算金额缺失或非法：{amount_cny!r}"})
        return None, meta
    return (amount / rate).quantize(CENT, rounding=ROUND_HALF_UP), meta


def caliber_table(sources: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """FR-042：四类口径的定义、证据来源与扣费范围表一次返回。"""
    src = sources or {}
    default_sources = {
        "订单额": "ERP /api/v1/sales-orders（订单金额/币种/明细）",
        "净实收": "ERP /api/v1/sales-report?kind=sales（paid_cents/refund_cents）",
        "贡献利润": "ERP /api/v1/sales-report?kind=profit 与利润桥输入",
        "结算": "ERP /api/v1/sales-report?kind=settlement 或结算明细",
    }
    return [{"caliber": k, "definition": v, "deduction_scope": deduction_scope(k),
             "evidence_source": src.get(k) or default_sources[k]} for k, v in CALIBERS.items()]


def profit_bridge(
    gross_sales: Any = 0, discount: Any = 0, refund: Any = 0, cogs_usd: Any = None,
    platform_fee: Any = None, fulfillment_fee: Any = None, ad_fee: Any = None,
    cost_cny: Any = None, fx: dict[str, Any] | None = None, as_of: str | None = None,
    missing_detail_count: int = 0,
) -> dict[str, Any]:
    """FR-043 / 9.3.1：净销售 = 标价−折扣−退款；贡献利润 = 净销售−成本−平台费−履约费−广告费。

    FR-042/9.3.1：关键成本缺失时返回 null 并说明，绝不把缺成本按 0 当完整利润。
    """
    missing: list[str] = []
    if cogs_usd in (None, "") and cost_cny in (None, ""):
        missing.append("商品成本（cogs_usd / cost_cny）")
    if platform_fee in (None, ""):
        missing.append("平台费（platform_fee）")
    if fulfillment_fee in (None, ""):
        missing.append("履约费（fulfillment_fee）")
    if ad_fee in (None, ""):
        missing.append("广告费（ad_fee）")
    # 严格解析金额：非数字字符串不能被 D() 静默变成 0 从而输出虚假利润
    invalid = []
    for name, raw in (("gross_sales", gross_sales), ("discount", discount), ("refund", refund),
                      ("cogs_usd", cogs_usd), ("cost_cny", cost_cny), ("platform_fee", platform_fee),
                      ("fulfillment_fee", fulfillment_fee), ("ad_fee", ad_fee)):
        if raw not in (None, "") and parse_decimal(raw) is None:
            invalid.append(f"{name}={raw!r}")
    if invalid:
        scope = deduction_scope("贡献利润", {k: "未知" for k in ("商品成本", "平台费", "履约费", "广告费")})
        return {"status": "STOPPED", "stop_reason": "金额字段非法：" + "、".join(invalid) + "；不输出正常利润率",
                "contribution_profit": None, "contribution_rate": None, "missing_fields": missing + invalid,
                "fx": {"direction": "USD 口径", "rate": None, "fx_date": None, "effective_date": None,
                       "fx_source": None, "status": "stopped", "stop_reason": "金额字段非法"},
                "deduction_scope": scope}

    cogs = parse_decimal(cogs_usd) if cogs_usd not in (None, "") else Decimal("0")
    fx_meta = {"direction": "USD 口径", "rate": None, "fx_date": None, "effective_date": None,
               "fx_source": None, "status": "ok", "stop_reason": None}
    if cost_cny not in (None, ""):
        cogs, fx_meta = fx_convert(cost_cny, fx, as_of)
        if cogs is None:
            scope = deduction_scope("贡献利润", {k: "未知" for k in ("商品成本", "平台费", "履约费", "广告费")})
            return {"status": "STOPPED", "stop_reason": fx_meta["stop_reason"], "fx": fx_meta,
                    "contribution_profit": None, "contribution_rate": None,
                    "missing_fields": missing or ["汇率"], "deduction_scope": scope}
    if missing:
        scope = deduction_scope("贡献利润", {k: "未知" for k in ("商品成本", "平台费", "履约费", "广告费")})
        return {"status": "STOPPED", "stop_reason": "关键成本/费用缺失：" + "、".join(missing) + "；不输出正常利润率",
                "contribution_profit": None, "contribution_rate": None, "missing_fields": missing,
                "fx": fx_meta, "deduction_scope": scope}
    gross = parse_decimal(gross_sales) if gross_sales not in (None, "") else Decimal("0")
    disc = parse_decimal(discount) if discount not in (None, "") else Decimal("0")
    ref = parse_decimal(refund) if refund not in (None, "") else Decimal("0")
    net_sales = gross - disc - ref
    pf = parse_decimal(platform_fee)
    ff = parse_decimal(fulfillment_fee)
    af = parse_decimal(ad_fee)
    if net_sales <= 0:
        return {"status": "STOPPED", "stop_reason": "净销售 ≤ 0，不输出正常利润率", "net_sales": fmt(net_sales),
                "contribution_profit": None, "contribution_rate": None,
                "fx": fx_meta, "deduction_scope": deduction_scope("贡献利润")}
    contribution = net_sales - cogs - pf - ff - af
    rate = (contribution / net_sales).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    return {
        "status": "ok", "stop_reason": None, "as_of": as_of,
        "bridge": [
            {"item": "标价销售", "amount": fmt(gross)}, {"item": "折扣", "amount": fmt(-disc)},
            {"item": "退款", "amount": fmt(-ref)}, {"item": "净销售", "amount": fmt(net_sales)},
            {"item": "商品成本（USD）", "amount": fmt(-cogs)},
            {"item": "平台费", "amount": fmt(-pf)}, {"item": "履约费", "amount": fmt(-ff)},
            {"item": "广告费", "amount": fmt(-af)}, {"item": "贡献利润", "amount": fmt(contribution)},
        ],
        "net_sales": fmt(net_sales), "contribution_profit": fmt(contribution),
        "contribution_rate": round(float(rate) * 100, 2),  # 百分比展示
        "gross_sales": fmt(gross), "discount": fmt(disc), "refund": fmt(ref),
        "cogs_usd": fmt(cogs), "platform_fee": fmt(pf), "fulfillment_fee": fmt(ff), "ad_fee": fmt(af),
        "fx": fx_meta, "deduction_scope": deduction_scope("贡献利润"),
        "missing_detail_count": missing_detail_count,
        "evidence_note": ("线上贡献利润口径 = 净结算 − 按历史汇率折算的售出成本，可能未扣广告、头程与管理费；"
                          "缺经济明细时不得把缺成本按 0 当完整利润") if missing_detail_count else "口径完整，金额以分币整数与定点数复算",
    }


def aggregate_multi_sku(items: list[dict[str, Any]]) -> dict[str, Any]:
    """FR-046 / 9.3.1：先汇总金额再算比率，绝不对利润率取算术平均；必须同币种同口径。"""
    total_net = Decimal("0")
    total_profit = Decimal("0")
    missing = []
    currencies = {str(it.get("currency") or "").strip().upper() for it in (items or []) if it.get("currency")}
    calibers = {str(it.get("caliber") or "").strip() for it in (items or []) if it.get("caliber")}
    if len(currencies) > 1:
        return {"status": "STOPPED", "stop_reason": f"多 SKU 合计必须同币种，当前混用：{sorted(currencies)}",
                "missing_skus": [], "total_net_sales": None, "total_contribution_profit": None,
                "contribution_rate": None, "currencies": sorted(currencies)}
    if len(calibers) > 1:
        return {"status": "STOPPED", "stop_reason": f"多 SKU 合计必须同口径，当前混用：{sorted(calibers)}",
                "missing_skus": [], "total_net_sales": None, "total_contribution_profit": None,
                "contribution_rate": None, "calibers": sorted(calibers)}
    for it in items or []:
        if it.get("contribution_profit") is None or it.get("net_sales") is None or it.get("status") == "STOPPED":
            missing.append(it.get("sku") or it.get("order_no") or "未知")
            continue
        if D(it["net_sales"]) <= 0:
            return {"status": "STOPPED", "stop_reason": f"SKU {it.get('sku') or it.get('order_no') or '未知'} 净销售 ≤ 0，不输出汇总利润率",
                    "missing_skus": [it.get("sku") or it.get("order_no") or "未知"], "total_net_sales": None,
                    "total_contribution_profit": None, "contribution_rate": None}
        total_net += D(it["net_sales"])
        total_profit += D(it["contribution_profit"])
    if total_net <= 0 or missing:
        return {"status": "STOPPED", "stop_reason": "净销售 ≤ 0 或关键成本缺失，不输出汇总利润率",
                "missing_skus": missing, "total_net_sales": fmt(total_net), "total_contribution_profit": fmt(total_profit),
                "contribution_rate": None}
    rate = (total_profit / total_net).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    return {"status": "ok", "total_net_sales": fmt(total_net), "total_contribution_profit": fmt(total_profit),
            "contribution_rate": round(float(rate) * 100, 2), "missing_skus": [],
            "currency": next(iter(currencies), None),
            "formula": "合计贡献率 = Σ贡献利润 ÷ Σ净销售（先汇总金额再算比率）"}


def sensitivity(base: dict[str, Any], delta: Any = 50, direction: Any = 1) -> list[dict[str, Any]]:
    """FR-053 / 7.3.3：单因素变动，利润同额变化但责任动作不同；退款不自动冲回成本。"""
    b = D(base.get("contribution_profit"))
    dl = D(delta) * (Decimal("-1") if str(direction).strip() in ("-", "-1", "decrease", "下降") else Decimal("1"))
    base_net = base.get("net_sales")
    out = []
    for factor, action in (
        ("refund", "售后 / 库存处置（核查退款原因与货物处置，成本不自动冲回）"),
        ("ads", "广告投放（核查归因窗口、词效率与预算上限）"),
        ("cost", "采购 / 供应商（核查采购价、汇率与费率档）"),
    ):
        profit = b - dl
        rate = None
        if base_net not in (None, ""):
            net = D(base_net) - dl if factor == "refund" else D(base_net)
            if net > 0:
                rate = round(float((profit / net).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)) * 100, 2)
        out.append({"factor": factor, "base_profit": fmt(b), "delta": fmt(dl),
                    "resulting_profit": fmt(profit), "contribution_rate": rate,
                    "responsible_action": action})
    return out


def refund_cost_reversal(refund_type: str = "", unit_cost: Any = None, quantity: Any = 1,
                         restockable_qty: Any = None, defect_qty: Any = None,
                         inspection_record: Any = None, cost_approved: bool = True) -> dict[str, Any]:
    """FR-052 / 9.3.7：区分退回可售/残次/仅退款不退货；成本回转须有检验/处置依据，不自动冲回净成本。"""
    rtype = str(refund_type or "").strip()
    try:
        qty = int(float(quantity)) if quantity not in (None, "") else 1
    except (TypeError, ValueError):
        qty = 0
    if qty <= 0:
        return {"refund_type": rtype, "quantity": qty, "status": "待补证据", "cost_reversal": 0.0,
                "reason": "退款数量必须为正整数", "requires_evidence": True}
    if unit_cost not in (None, "") and (parse_decimal(unit_cost) is None or parse_decimal(unit_cost) < 0):
        return {"refund_type": rtype, "quantity": qty, "status": "待补证据", "cost_reversal": 0.0,
                "reason": "单位成本必须为非负数字", "requires_evidence": True}
    total_cost = D(unit_cost) * qty if unit_cost not in (None, "") else None
    base = {"refund_type": rtype, "quantity": qty, "unit_cost": fmt(D(unit_cost)) if unit_cost not in (None, "") else None,
            "total_cost": fmt(total_cost) if total_cost is not None else None,
            "cost_reversal": 0.0, "restock_qty": 0, "disposal": None, "status": "待补证据",
            "requires_evidence": True,
            "rule_note": "退款不自动冲回已核定净成本；成本回转与存货处置须有依据（检验记录/处置证据）"}
    if rtype not in ("退回可售", "残次", "仅退款不退货"):
        base["reason"] = "退款类型缺失或非法，必须区分退回可售 / 残次 / 仅退款不退货"
        return base
    if unit_cost in (None, ""):
        base["reason"] = "缺少单位成本，无法计算成本回转"
        return base
    if not inspection_record:
        base["reason"] = "缺少检验记录/处置证据，成本不自动冲回"
        return base
    if rtype == "退回可售":
        rq = int(D(restockable_qty)) if restockable_qty not in (None, "") else qty
        rq = max(0, min(rq, qty))
        reversal = D(unit_cost) * rq
        base.update({"status": "ok" if cost_approved else "待补证据",
                     "restock_qty": rq,
                     "cost_reversal": fmt(reversal) if cost_approved else 0.0,
                     "disposal": "检验合格重新入库，按可售数量回转商品成本",
                     "inspection_record": inspection_record})
        if not cost_approved:
            base["reason"] = "成本尚未核定，暂不冲回"
        return base
    if rtype == "残次":
        dq = int(D(defect_qty)) if defect_qty not in (None, "") else qty
        dq = max(0, min(dq, qty))
        base.update({"status": "ok" if cost_approved else "待补证据", "restock_qty": 0, "defect_qty": dq,
                     "cost_reversal": 0.0,
                     "disposal": "检验确认残次，不重新入库；成本处置需按报废/折价证据处理，不自动冲回",
                     "inspection_record": inspection_record})
        if not cost_approved:
            base["reason"] = "成本尚未核定，暂不处理成本回转"
        return base
    # 仅退款不退货：没有实物回收，不回转成本
    base.update({"status": "ok", "restock_qty": 0, "cost_reversal": 0.0,
                 "disposal": "仅退款不退货：无实物回收，不冲回商品成本",
                 "inspection_record": inspection_record})
    return base


MATCH_KEYS = ("order_no", "transaction_type", "currency", "period")


def reconcile_matching(orders: list[dict[str, Any]], settlements: list[dict[str, Any]],
                       fee_rate_version: str | None = None) -> dict[str, Any]:
    """FR-048~050 / 9.3.4~9.3.5：匹配键 + 行膨胀检查 + 可回溯差异表 + 排序。"""
    def key_of(r: dict[str, Any]) -> tuple:
        return tuple(str(r.get(k) or "") for k in MATCH_KEYS)

    s_by_key: dict[tuple, list[dict[str, Any]]] = {}
    for s in settlements or []:
        s_by_key.setdefault(key_of(s), []).append(s)
    o_by_key: dict[tuple, list[dict[str, Any]]] = {}
    for o in orders or []:
        o_by_key.setdefault(key_of(o), []).append(o)
    all_keys = set(o_by_key) | set(s_by_key)
    diffs: list[dict[str, Any]] = []
    expanded: list[dict[str, Any]] = []
    unmatched: list[dict[str, Any]] = []
    for k in sorted(all_keys):
        os_, ss = o_by_key.get(k, []), s_by_key.get(k, [])
        os_ = sorted(os_, key=lambda x: str(x.get("record_id") or x.get("order_no") or ""))
        ss = sorted(ss, key=lambda x: str(x.get("record_id") or x.get("order_no") or ""))
        if len(os_) > 1 or len(ss) > 1:
            expanded.append({"match_key": " | ".join(k), "order_rows": len(os_), "settlement_rows": len(ss),
                             "note": "一单多次结算/多次退款，禁止一对多直接相减，先按明细匹配"})
        if not os_ or not ss:
            unmatched.append({"match_key": " | ".join(k), "side": "settlement" if not os_ else "order"})
            continue
        # 明细逐笔配对（同键内按记录号排序），只对双方都存在的记录逐笔比较，
        # 多出的行记入 unmatched/row_expansion，不把缺失一侧按 0 造出虚假差异
        pair_n = min(len(os_), len(ss))
        for idx in range(pair_n):
            o, s = os_[idx], ss[idx]
            o_sign = str(o.get("sign_semantics") or "").strip()
            s_sign = str(s.get("sign_semantics") or "").strip()
            sign_mismatch = bool(o_sign and s_sign and o_sign != s_sign)
            sign_ok = bool(o_sign and s_sign and o_sign == s_sign)
            if sign_mismatch:
                unmatched.append({"match_key": " | ".join(k), "side": "sign_semantics_mismatch",
                                  "reason": f"订单符号语义与结算不一致：{o_sign} vs {s_sign}"})
                continue
            if not o_sign or not s_sign:
                # 仅一侧提供或两侧都缺失时不能判定符号语义已校验；保留差异但明确标记未校验
                sign_ok = False
            expected, actual = D(o.get("expected_amount")), D(s.get("actual_amount"))
            difference = actual - expected
            if difference == 0:
                continue
            diffs.append({
                "source_order_no": o.get("order_no") or s.get("order_no"),
                "source_record_id": s.get("record_id") or o.get("record_id") or o.get("order_no"),
                "transaction_type": k[1], "currency": k[2], "period": k[3],
                "expected": fmt(expected), "actual": fmt(actual), "difference": fmt(difference),
                "unit": k[2], "fee_rate_version": fee_rate_version or "缺失",
                "sign_semantics": s_sign or "缺失（需核对收/扣符号）",
                "sign_semantics_validated": sign_ok,
                "evidence_source": "order:" + str(o.get("record_id") or o.get("order_no")) + " / settlement:" + str(s.get("record_id") or s.get("order_no")),
                "confirmed_cause": None if not fee_rate_version else o.get("confirmed_cause"),
                "hypothesis": "适用费率版本缺失，仅标记差异，不认定平台收费错误" if not fee_rate_version else "待财务结合费率版本与规格核验",
                "next_evidence": ["补齐适用费率版本与商品尺寸重量", "核对跨期退款/仓储/调整明细", "保留原记录 ID 与查询参数"],
                "impact_scale": fmt(abs(difference)), "actionability": 3 if fee_rate_version else 1,
                "evidence_complete": bool(fee_rate_version and s.get("record_id")),
                "resolution_deadline": s.get("deadline") or "月末回刷前",
            })
        if len(os_) > len(ss):
            for o in os_[pair_n:]:
                unmatched.append({"match_key": " | ".join(k), "side": "order",
                                  "record_id": o.get("record_id") or o.get("order_no")})
        elif len(ss) > len(os_):
            for s in ss[pair_n:]:
                unmatched.append({"match_key": " | ".join(k), "side": "settlement",
                                  "record_id": s.get("record_id") or s.get("order_no")})
    # 先看金额影响，再看可行动性（FR-050）
    diffs.sort(key=lambda x: (-x["impact_scale"], -x["actionability"]))
    matched_key_count = len({k for k in all_keys if o_by_key.get(k) and s_by_key.get(k)})
    return {"status": "ok", "matched_keys": matched_key_count, "unmatched": unmatched,
            "row_expansion": expanded, "diffs": diffs, "diff_count": len(diffs),
            "note": "缺适用费率版本时只标差异，不认定平台收费错误；每条差异可回溯至原单号与原记录 ID"}


def month_end_refresh(original: dict[str, Any], new_adjustments: dict[str, Any],
                      version: str = "v1", business_date: str | None = None, observed_at: str | None = None) -> dict[str, Any]:
    """FR-054 / 9.3.8：保留口径版本、业务日期与观察日期，不静默覆盖旧结论。"""
    adj = new_adjustments or {}
    allowed_adj = {"gross_sales", "discount", "refund", "cogs_usd", "cost_cny", "platform_fee",
                   "fulfillment_fee", "ad_fee"}
    unknown_adj = [k for k in adj if k not in allowed_adj]
    if unknown_adj:
        return {"status": "STOPPED", "stop_reason": f"未知调整项：{unknown_adj}，不擅自忽略",
                "caliber_version": version, "business_date": business_date, "observed_at": observed_at,
                "original_contribution_profit": original.get("contribution_profit"),
                "new_contribution_profit": None, "delta": None, "history": list(original.get("history") or []),
                "change_explanation": "存在未识别调整项，停止月末回刷"}

    def _merged(key: str):
        if key in adj:
            base = D(original.get(key)) if original.get(key) not in (None, "") else Decimal("0")
            add = parse_decimal(adj.get(key))
            if add is None:
                return "__INVALID__"
            return base + add
        return original.get(key)

    gross_val = _merged("gross_sales")
    disc_val = _merged("discount")
    refund_val = _merged("refund")
    pf_val = _merged("platform_fee")
    ff_val = _merged("fulfillment_fee")
    ad_val = _merged("ad_fee")
    cogs_val = _merged("cogs_usd")
    cost_cny_val = _merged("cost_cny")
    if "__INVALID__" in (gross_val, disc_val, refund_val, pf_val, ff_val, ad_val, cogs_val, cost_cny_val):
        return {"status": "STOPPED", "stop_reason": "调整项金额非法", "caliber_version": version,
                "business_date": business_date, "observed_at": observed_at,
                "original_contribution_profit": original.get("contribution_profit"),
                "new_contribution_profit": None, "delta": None, "history": list(original.get("history") or []),
                "change_explanation": "调整项金额非法，停止月末回刷"}
    recalculated = profit_bridge(
        gross_sales=gross_val if gross_val not in (None, "") else 0,
        discount=disc_val if disc_val not in (None, "") else 0,
        refund=refund_val if refund_val not in (None, "") else 0,
        cogs_usd=cogs_val, cost_cny=cost_cny_val,
        platform_fee=pf_val, fulfillment_fee=ff_val, ad_fee=ad_val,
        fx=original.get("fx"), as_of=observed_at or business_date,
        missing_detail_count=int(original.get("missing_detail_count") or 0),
    )
    old_profit = original.get("contribution_profit")
    new_profit = recalculated.get("contribution_profit")
    delta = None
    if old_profit not in (None, "") and new_profit is not None:
        delta = fmt(D(new_profit) - D(old_profit))
    history = list(original.get("history") or [])
    original_snapshot = {
        "caliber_version": original.get("caliber_version") or original.get("version"),
        "business_date": original.get("business_date") or business_date,
        "observed_at": original.get("observed_at") or observed_at,
        "contribution_profit": old_profit,
        "net_sales": original.get("net_sales"),
        "contribution_rate": original.get("contribution_rate"),
    }
    record = {"caliber_version": version, "business_date": business_date, "observed_at": observed_at,
              "base_profit": old_profit, "new_profit": new_profit, "delta": delta,
              "new_adjustments": new_adjustments or {}, "original_snapshot": original_snapshot,
              "note": "旧结论保留原口径版本与日期，不静默覆盖"}
    history.append(record)
    return {"status": recalculated.get("status"), "caliber_version": version, "business_date": business_date,
            "observed_at": observed_at,
            "original_contribution_profit": old_profit, "new_contribution_profit": new_profit, "delta": delta,
            "recalculated": recalculated, "history": history,
            "change_explanation": (f"口径版本 {version}，业务日期 {business_date or '—'}，观察日期 {observed_at or '—'}；"
                                   f"新进调整 {new_adjustments or {}} 后重新汇总："
                                   f"贡献利润 {old_profit} → {new_profit}（变化 {delta}）；旧结论保留原口径版本与日期，未静默覆盖")}

UNVERIFIED_CAUSAL = ("由于平台错误", "平台多扣", "一定是平台", "确认平台收费错误")


def evidence_explanation(text: str, diffs: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """FR-055/056：圈出无证据因果词并替换为差异事实与待验证假设。"""
    hits = [w for w in UNVERIFIED_CAUSAL if w in (text or "")]
    if hits:
        dlist = list(diffs or [])
        top = max(dlist, key=lambda d: abs(float(d.get("impact_scale") if d.get("impact_scale") is not None else d.get("difference") or 0)), default={})
        safe = (f"发现 {len(dlist)} 条对账差异（最大差额 {top.get('difference', '—')} {top.get('unit', '')}，"
                f"原记录 {top.get('source_record_id', '—')}）；原因尚未证实，建议按取证清单核实适用费率版本与跨期明细。")
        return {"status": "revised", "unverified_causal_claims": hits, "revised_text": safe,
                "note": "数字可复算、差异可定位、没有证据的原因不装成事实；财务确认后才形成业务结论"}
    return {"status": "ok", "unverified_causal_claims": [], "revised_text": text,
            "note": "已按事实与待验证假设区分输出"}
