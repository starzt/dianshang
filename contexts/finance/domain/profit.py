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


def _norm_sign(v: Any) -> str | None:
    raw = str(v or "").strip().lower()
    if not raw:
        return None
    if raw in ("收", "收款", "receipt", "credit", "in", "income", "+", "add", "addition"):
        return "收"
    if raw in ("扣", "扣款", "deduction", "debit", "out", "expense", "-", "sub", "subtract"):
        return "扣"
    return raw


def _detail_key(r: dict[str, Any]) -> str | None:
    for k in ("detail_key", "detail_id", "item_id", "line_id", "sub_order_no", "line_no"):
        v = r.get(k)
        if v not in (None, ""):
            return str(v)
    return None


def reconcile_matching(orders: list[dict[str, Any]], settlements: list[dict[str, Any]],
                       fee_rate_version: str | None = None) -> dict[str, Any]:
    """FR-048~050 / 9.3.4~9.3.5 / 03 映射文档：匹配键 + 行膨胀检查 + 符号语义/明细匹配 + 可回溯差异表 + 排序。

    口径：
    - 匹配键：订单号 + 交易类型 + 币种 + 周期；
    - 核对前先确认金额符号语义（收/扣），缺失或不一致进入待核实，不做金额比较；
    - 一单多行（一单多次结算/退款）必须先按明细键匹配；没有明细键时禁止按顺序强行配对/直接相减；
    - 差异 = 预期 − 实际（正 = 应收少记，负 = 应收多记）；
    - 缺适用费率版本时只标记差异，不认定平台收费错误；
    - 零差异且符号语义已核对为 category=confirmed（对平）。
    """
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
    confirmed_pairs: list[dict[str, Any]] = []
    expanded: list[dict[str, Any]] = []
    unmatched_expected: list[dict[str, Any]] = []
    unmatched_actual: list[dict[str, Any]] = []
    pending_review: list[dict[str, Any]] = []
    matched_pairs = 0

    def unmatched_entry(k: tuple, row: dict[str, Any], side: str) -> dict[str, Any]:
        return {
            "match_key": " | ".join(k), "side": side,
            "record_id": row.get("record_id") or row.get("order_no"),
            "order_no": row.get("order_no"),
            "transaction_type": k[1], "currency": k[2], "period": k[3],
            "expected_amount": fmt(D(row.get("expected_amount"))) if side == "unmatched_expected" else None,
            "actual_amount": fmt(D(row.get("actual_amount"))) if side == "unmatched_actual" else None,
            "reason": ("有预期无结算：订单存在预期但结算明细中无对应记录"
                       if side == "unmatched_expected" else "有结算无预期：结算明细存在但订单侧无对应预期"),
            "category": "unmatched",
        }

    for k in sorted(all_keys):
        os_, ss = list(o_by_key.get(k, [])), list(s_by_key.get(k, []))
        os_ = sorted(os_, key=lambda x: str(x.get("record_id") or x.get("detail_key") or ""))
        ss = sorted(ss, key=lambda x: str(x.get("record_id") or x.get("detail_key") or ""))
        key_text = " | ".join(k)
        has_expansion = len(os_) > 1 or len(ss) > 1
        if has_expansion:
            expanded.append({
                "match_key": key_text, "order_rows": len(os_), "settlement_rows": len(ss),
                "row_expansion_flag": True,
                "orders": [{"record_id": o.get("record_id"), "detail_key": _detail_key(o),
                            "expected_amount": o.get("expected_amount")} for o in os_],
                "settlements": [{"record_id": s.get("record_id"), "detail_key": _detail_key(s),
                                 "actual_amount": s.get("actual_amount")} for s in ss],
                "note": "一单多次结算/多次退款，禁止一对多直接相减；需先按明细键匹配，再比较预期与实际",
            })
        if not os_:
            for s in ss:
                unmatched_actual.append(unmatched_entry(k, s, "unmatched_actual"))
            continue
        if not ss:
            for o in os_:
                unmatched_expected.append(unmatched_entry(k, o, "unmatched_expected"))
            continue
        # 先确定逐笔配对：单行-单行直接成对；多行必须按明细键匹配
        pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
        if len(os_) == 1 and len(ss) == 1:
            pairs = [(os_[0], ss[0])]
        else:
            o_keys = [_detail_key(o) for o in os_]
            s_keys = [_detail_key(s) for s in ss]
            if any(o_keys) or any(s_keys):
                s_map: dict[str, dict[str, Any]] = {}
                for s, dk in zip(ss, s_keys):
                    if dk is not None:
                        s_map.setdefault(dk, s)
                used_s: set[int] = set()
                for o, dk in zip(os_, o_keys):
                    if dk is None:
                        pending_review.append({
                            "match_key": key_text, "order_no": o.get("order_no"),
                            "record_id": o.get("record_id"), "category": "待核实",
                            "reason": "同一匹配键存在多行且该订单行缺少明细匹配键（detail_key），无法逐笔匹配",
                        })
                        continue
                    s = s_map.get(dk)
                    if s is not None and id(s) not in used_s:
                        pairs.append((o, s))
                        used_s.add(id(s))
                    else:
                        unmatched_expected.append(unmatched_entry(k, o, "unmatched_expected"))
                for s in ss:
                    if id(s) not in used_s:
                        dk = _detail_key(s)
                        if dk is None:
                            pending_review.append({
                                "match_key": key_text, "order_no": s.get("order_no"),
                                "record_id": s.get("record_id"), "category": "待核实",
                                "reason": "同一匹配键存在多行且该结算行缺少明细匹配键（detail_key），无法逐笔匹配",
                            })
                        elif dk not in {_detail_key(o) for o in os_}:
                            unmatched_actual.append(unmatched_entry(k, s, "unmatched_actual"))
            else:
                # 多行但无明细键：不强行配对/相减，全部转待核实
                pending_review.append({
                    "match_key": key_text, "category": "待核实",
                    "reason": (f"匹配键对应订单 {len(os_)} 行 / 结算 {len(ss)} 行（行膨胀），"
                               "缺少明细匹配键 detail_key，禁止按顺序强行配对或一对多直接相减"),
                    "row_expansion_flag": True,
                })
                continue
        for o, s in pairs:
            o_sign = _norm_sign(o.get("sign_semantics"))
            s_sign = _norm_sign(s.get("sign_semantics"))
            base_ref = {
                "match_key": key_text, "order_no": o.get("order_no") or s.get("order_no"),
                "source_order_no": o.get("order_no") or s.get("order_no"),
                "source_record_id": s.get("record_id") or o.get("record_id") or o.get("order_no"),
                "transaction_type": k[1], "currency": k[2], "period": k[3],
                "expected": fmt(D(o.get("expected_amount"))), "actual": fmt(D(s.get("actual_amount"))),
                "unit": k[2], "category": "待核实",
            }
            if not o_sign or not s_sign:
                pending_review.append({**base_ref, "reason": "金额符号语义缺失，无法确认收/扣，不能进入金额比较"})
                continue
            if o_sign != s_sign:
                pending_review.append({**base_ref, "sign_semantics": f"{o_sign} vs {s_sign}",
                                       "reason": f"订单符号语义（{o_sign}）与结算（{s_sign}）不一致，需先确认收/扣"})
                continue
            exp_raw = parse_decimal(o.get("expected_amount"))
            act_raw = parse_decimal(s.get("actual_amount"))
            if exp_raw is None or act_raw is None:
                pending_review.append({**base_ref, "reason": "预期/实际金额缺失或非法，不能比较"})
                continue
            expected, actual = exp_raw, act_raw
            difference = expected - actual  # 预期 − 实际（03 文档口径）
            matched_pairs += 1
            sign_ok = True
            if difference == 0:
                confirmed_pairs.append({
                    "source_order_no": base_ref["source_order_no"],
                    "source_record_id": base_ref["source_record_id"],
                    "transaction_type": k[1], "currency": k[2], "period": k[3],
                    "expected": fmt(expected), "actual": fmt(actual), "difference": 0.0,
                    "unit": k[2], "category": "confirmed",
                    "sign_semantics": s_sign, "sign_semantics_validated": True,
                    "fee_rate_version": fee_rate_version or "缺失",
                    "row_expansion_flag": has_expansion,
                })
                continue
            has_confirmed_cause = bool(o.get("confirmed_cause")) and bool(fee_rate_version)
            category = "confirmed" if has_confirmed_cause else "hypothesis"
            if not fee_rate_version:
                hypothesis = "适用费率版本缺失，仅标记差异，不认定平台收费错误"
            elif not has_confirmed_cause:
                hypothesis = "待财务结合费率版本与规格核验"
            else:
                hypothesis = "财务已结合费率版本确认差异原因"
            diffs.append({
                "source_order_no": base_ref["source_order_no"],
                "source_record_id": base_ref["source_record_id"],
                "transaction_type": k[1], "currency": k[2], "period": k[3],
                "expected": fmt(expected), "actual": fmt(actual), "difference": fmt(difference),
                "unit": k[2], "fee_rate_version": fee_rate_version or "缺失",
                "category": category,
                "row_expansion_flag": has_expansion,
                "sign_semantics": s_sign, "sign_semantics_validated": sign_ok,
                "evidence_source": "order:" + str(o.get("record_id") or o.get("order_no")) + " / settlement:" + str(s.get("record_id") or s.get("order_no")),
                "confirmed_cause": o.get("confirmed_cause") if has_confirmed_cause else None,
                "hypothesis": hypothesis,
                "next_evidence": ["补齐适用费率版本与商品尺寸重量", "核对跨期退款/仓储/调整明细", "保留原记录 ID 与查询参数"],
                "impact_scale": fmt(abs(difference)),
                "actionability": 3 if (fee_rate_version and (o.get("record_id") or o.get("order_no")) and (s.get("record_id") or s.get("order_no"))) else 1,
                "evidence_complete": bool(fee_rate_version and o.get("record_id") and s.get("record_id")),
                "resolution_deadline": s.get("deadline") or "月末回刷前",
            })
    diffs.sort(key=lambda x: (-x["impact_scale"], -x["actionability"]))
    unmatched = unmatched_expected + unmatched_actual
    matched_keys = len({k for k in all_keys if o_by_key.get(k) and s_by_key.get(k)})
    return {
        "status": "ok", "matched_keys": matched_keys, "matched_pairs": matched_pairs,
        "confirmed_count": len(confirmed_pairs), "confirmed_pairs": confirmed_pairs,
        "unmatched_expected": unmatched_expected, "unmatched_actual": unmatched_actual,
        "unmatched": unmatched, "pending_review": pending_review,
        "row_expansion": expanded, "diffs": diffs, "diff_count": len(diffs),
        "sign_convention": "差异 = 预期 − 实际（正 = 应收少记，负 = 应收多记）",
        "note": ("先核对金额符号语义（收/扣）并检查行膨胀/明细匹配，再比较预期与实际；"
                 "缺适用费率版本时只标差异，不认定平台收费错误；每条差异可回溯至原单号与原记录 ID"),
    }


# ---------------------------------------------------------------------------
# ERP economics 利润桥（03_profit_recon_erp_mapping.md）
# sales-orders.economics: gross_cents / fee_cents / refund_cents /
#   settlement_cents / cogs_cny_cents / fx_cny_per_usd
# ---------------------------------------------------------------------------
ECONOMICS_KEYS = ("gross_cents", "fee_cents", "refund_cents", "settlement_cents",
                  "cogs_cny_cents", "fx_cny_per_usd")


def _cents(v: Any) -> Decimal | None:
    """分币值 → 元（严格解析；缺失/非法返回 None，不按 0 处理）。"""
    if v in (None, ""):
        return None
    d = parse_decimal(v)
    if d is None:
        return None
    return (d / Decimal("100")).quantize(CENT, rounding=ROUND_HALF_UP)


def _opt_money(v: Any) -> Decimal | None:
    if v in (None, ""):
        return None
    return parse_decimal(v)


def economics_components(order: dict[str, Any], as_of: str | None = None) -> dict[str, Any]:
    """解析单笔订单 economics 并完成成本汇率折算与 settlement 恒等式校验。"""
    sn = str(order.get("order_sn") or "")
    econ = order.get("economics")
    base = {"order_sn": sn, "ok": False, "stop_reason": None, "missing_fields": [],
            "economics": econ if isinstance(econ, dict) else None}
    if not isinstance(econ, dict) or not econ:
        base["stop_reason"] = "订单缺少 economics 经济快照（gross_cents 等），不以订单 amount 代替、不把未知成本/费用按 0 处理"
        base["missing_fields"] = ["economics"]
        return base
    # 关键字段存在性/合法性校验：缺失或非法均阻断，不按 0 处理
    parsed: dict[str, Decimal] = {}
    for k in ECONOMICS_KEYS:
        raw = econ.get(k)
        if raw in (None, ""):
            base["missing_fields"].append(k)
            continue
        d = parse_decimal(raw)
        if d is None:
            base["missing_fields"].append(k + "(非法)")
            continue
        parsed[k] = d
    if base["missing_fields"]:
        base["stop_reason"] = "economics 关键字段缺失/非法：" + "、".join(base["missing_fields"]) + "；不把未知成本/费用按 0 处理"
        return base
    gross = (parsed["gross_cents"] / Decimal("100")).quantize(CENT, rounding=ROUND_HALF_UP)
    fee = (parsed["fee_cents"] / Decimal("100")).quantize(CENT, rounding=ROUND_HALF_UP)
    refund = (parsed["refund_cents"] / Decimal("100")).quantize(CENT, rounding=ROUND_HALF_UP)
    settlement = (parsed["settlement_cents"] / Decimal("100")).quantize(CENT, rounding=ROUND_HALF_UP)
    cogs_cny = (parsed["cogs_cny_cents"] / Decimal("100")).quantize(CENT, rounding=ROUND_HALF_UP)
    fx_rate = parsed["fx_cny_per_usd"]
    order_date = str(order.get("order_time") or order.get("created_at") or "")[:10]
    if fx_rate <= 0:
        base["stop_reason"] = "economics.fx_cny_per_usd 非法（必须 > 0），停止折算"
        base["missing_fields"] = ["fx_cny_per_usd"]
        return base
    fx = {"rate": float(fx_rate), "fx_date": order_date, "fx_source": "order_economics（该单保存汇率）",
          "direction": "1 USD = rate CNY", "base_currency": "USD", "quote_currency": "CNY"}
    cogs_usd, fx_meta = fx_convert(cogs_cny, fx, as_of=as_of or order_date or None)
    if cogs_usd is None:
        base["stop_reason"] = fx_meta.get("stop_reason") or "历史汇率折算失败"
        base["missing_fields"] = ["fx_cny_per_usd", "order_time"]
        base["fx"] = fx_meta
        return base
    net_sales = gross - refund
    pre_ad_profit = net_sales - fee - cogs_usd
    expected_settlement = gross - fee - refund
    identity_ok = abs(settlement - expected_settlement) <= CENT
    base.update({
        "ok": True, "order_sn": sn, "currency": str(order.get("currency") or ""),
        "order_time": order.get("order_time"), "order_date": order_date,
        "gross_sales": gross, "fee_merged": fee, "refund": refund,
        "settlement_cents_value": settlement, "cogs_cny": cogs_cny, "cogs_usd": cogs_usd,
        "fx": fx_meta, "fx_rate": float(fx_rate),
        "net_sales": net_sales, "pre_ad_profit": pre_ad_profit,
        "settlement_identity_ok": identity_ok, "settlement_identity_expected": expected_settlement,
        "settlement_identity_diff": fmt(settlement - expected_settlement),
        "economics": econ,
    })
    return base


def _economics_ad_fee(ad_fee: Any, ad_fee_basis: str | None, ad_fee_status: str | None) -> tuple[bool, Decimal, str]:
    """返回 (广告费是否已确定, 金额, 口径说明)；未知时金额不进入正常贡献利润口径。"""
    if ad_fee not in (None, ""):
        d = parse_decimal(ad_fee)
        if d is not None and d >= 0:
            return True, d.quantize(CENT, rounding=ROUND_HALF_UP), (ad_fee_basis or "已扣（输入值）")
    return False, Decimal("0"), (ad_fee_status or "未知（未分摊，不按 0 计入完整利润）")


def _economics_scope(ad_known: bool) -> dict[str, str]:
    return {
        "折扣": "已含在标价",
        "退款": "已扣",
        "商品成本": "已扣",
        "平台费": "已扣（合并）",
        "履约费": "已扣（合并）",
        "广告费": "已扣" if ad_known else "未知",
    }


def profit_bridge_from_economics(order: dict[str, Any], ad_fee: Any = None,
                                 ad_fee_basis: str | None = None, ad_fee_status: str | None = None,
                                 as_of: str | None = None) -> dict[str, Any]:
    """FR-043 + 03 映射文档：按单订单 economics 计算利润桥（fee 合并行、成本汇率折算）。"""
    comp = economics_components(order, as_of=as_of)
    if not comp.get("ok"):
        scope = _economics_scope(False)
        scope.update({"商品成本": "未知", "平台费": "未知", "履约费": "未知", "广告费": "未知"})
        return {"status": "STOPPED", "stop_reason": comp.get("stop_reason"), "order_sn": comp.get("order_sn"),
                "missing_fields": comp.get("missing_fields") or [], "contribution_profit": None,
                "contribution_rate": None, "fx": comp.get("fx"), "deduction_scope": scope,
                "economics": comp.get("economics")}
    ad_known, ad_val, ad_note = _economics_ad_fee(ad_fee, ad_fee_basis, ad_fee_status)
    net_sales = comp["net_sales"]
    if net_sales <= 0:
        return {"status": "STOPPED", "stop_reason": "净销售 ≤ 0，不输出正常利润率",
                "order_sn": comp["order_sn"], "net_sales": fmt(net_sales),
                "contribution_profit": None, "contribution_rate": None,
                "deduction_scope": _economics_scope(ad_known), "fx": comp["fx"]}
    contribution = net_sales - comp["fee_merged"] - comp["cogs_usd"] - ad_val
    rate = (contribution / net_sales).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    bridge = [
        {"item": "标价销售（毛额）", "amount": fmt(comp["gross_sales"]), "note": "economics.gross_cents（已含折扣）"},
        {"item": "退款", "amount": fmt(-comp["refund"]), "note": "economics.refund_cents"},
        {"item": "净销售", "amount": fmt(net_sales)},
        {"item": "费（平台费+履约费，合并）", "amount": fmt(-comp["fee_merged"]), "note": "economics.fee_cents 合并值"},
        {"item": "商品成本（USD）", "amount": fmt(-comp["cogs_usd"]), "note": "cogs_cny_cents ÷ fx_cny_per_usd"},
        {"item": "广告费" + ("" if ad_known else "（未分摊）"), "amount": fmt(-ad_val),
         "note": ad_note if ad_known else "店铺/活动级费用，未分摊到单订单；不按 0 计入完整利润"},
        {"item": "贡献利润" + ("" if ad_known else "（未扣未分摊广告费）"), "amount": fmt(contribution)},
    ]
    return {
        "status": "ok", "source": "sales-orders.economics", "order_sn": comp["order_sn"],
        "currency": comp["currency"], "order_time": comp.get("order_time"),
        "gross_sales": fmt(comp["gross_sales"]), "discount": 0.0,
        "refund": fmt(comp["refund"]), "net_sales": fmt(net_sales),
        "fee": fmt(comp["fee_merged"]), "platform_fee": None, "fulfillment_fee": None,
        "fee_note": "economics.fee_cents 为平台费+履约费合并值（已扣（合并））",
        "cogs_usd": fmt(comp["cogs_usd"]), "cogs_cny": fmt(comp["cogs_cny"]),
        "ad_fee": fmt(ad_val) if ad_known else None,
        "ad_fee_status": "已扣" if ad_known else "未知（未分摊）",
        "ad_fee_basis": ad_note,
        "ad_fee_included_in_profit": fmt(ad_val) if ad_known else 0.0,
        "profit_complete": bool(ad_known),
        "settlement_cents": fmt(comp["settlement_cents_value"]),
        "settlement_identity_ok": comp["settlement_identity_ok"],
        "settlement_identity_expected": fmt(comp["settlement_identity_expected"]),
        "settlement_identity_diff": comp["settlement_identity_diff"],
        "fx": comp["fx"], "fx_rate": comp["fx_rate"],
        "contribution_profit": fmt(contribution),
        "contribution_rate": round(float(rate) * 100, 2),
        "deduction_scope": _economics_scope(ad_known),
        "bridge": bridge,
        "evidence_note": ("按 economics 逐单口径计算；fee 为平台费+履约费合并值；"
                          "广告费为店铺/活动级，未分摊时标记未知且不做完整利润认定"),
        "economics": comp["economics"],
    }


def aggregate_sku_profit_bridge(orders: list[dict[str, Any]], sku: str, period_label: str | None = None,
                                ad_fee: Any = None, ad_fee_basis: str | None = None,
                                ad_fee_status: str | None = None, as_of: str | None = None) -> dict[str, Any]:
    """按 SKU 汇总订单 economics 利润桥；缺失 economics / 汇率的订单单独暴露，不按 0 处理。"""
    sku_norm = str(sku or "").strip()
    matched, missing, identity_violations = [], [], []
    totals = {"gross": Decimal("0"), "refund": Decimal("0"), "fee": Decimal("0"),
              "cogs_usd": Decimal("0"), "cogs_cny": Decimal("0"), "net_sales": Decimal("0"),
              "pre_ad_profit": Decimal("0")}
    fx_rates: set[str] = set()
    currencies: set[str] = set()
    for order in orders or []:
        items = order.get("item_list") or []
        if sku_norm and not any(str(i.get("sku") or "").strip().casefold() == sku_norm.casefold() for i in items):
            continue
        comp = economics_components(order, as_of=as_of)
        if not comp.get("ok"):
            missing.append({"order_sn": str(order.get("order_sn") or ""), "reason": comp.get("stop_reason"),
                            "missing_fields": comp.get("missing_fields") or []})
            continue
        matched.append(comp)
        totals["gross"] += comp["gross_sales"]; totals["refund"] += comp["refund"]
        totals["fee"] += comp["fee_merged"]; totals["cogs_usd"] += comp["cogs_usd"]
        totals["cogs_cny"] += comp["cogs_cny"]; totals["net_sales"] += comp["net_sales"]
        totals["pre_ad_profit"] += comp["pre_ad_profit"]
        fx_rates.add(str(comp["fx_rate"]))
        if comp.get("currency"):
            currencies.add(str(comp["currency"]))
        if not comp["settlement_identity_ok"]:
            identity_violations.append({"order_sn": comp["order_sn"],
                                        "settlement_cents": fmt(comp["settlement_cents_value"]),
                                        "expected": fmt(comp["settlement_identity_expected"]),
                                        "diff": comp["settlement_identity_diff"]})
    if not matched:
        scope = _economics_scope(False)
        scope.update({"商品成本": "未知", "平台费": "未知", "履约费": "未知", "广告费": "未知"})
        return {"status": "STOPPED", "stop_reason": "没有可用于利润桥的 economics 订单（缺失或非法），不把未知成本/费用按 0 处理",
                "sku": sku_norm, "period": period_label, "order_count": len(orders or []),
                "checked_orders": 0, "missing_count": len(missing), "missing_orders": missing[:50],
                "deduction_scope": scope, "contribution_profit": None, "contribution_rate": None,
                "settlement_identity_violations": identity_violations, "complete": False}
    ad_known, ad_val, ad_note = _economics_ad_fee(ad_fee, ad_fee_basis, ad_fee_status)
    net_sales = totals["net_sales"]
    if net_sales <= 0:
        return {"status": "STOPPED", "stop_reason": "净销售 ≤ 0，不输出正常利润桥",
                "sku": sku_norm, "period": period_label, "checked_orders": len(matched),
                "missing_count": len(missing), "missing_orders": missing[:50],
                "net_sales": fmt(net_sales), "contribution_profit": None, "contribution_rate": None,
                "deduction_scope": _economics_scope(ad_known), "complete": False,
                "settlement_identity_violations": identity_violations}
    contribution = totals["pre_ad_profit"] - ad_val
    rate = (contribution / net_sales).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    bridge = [
        {"item": "标价销售（毛额合计）", "amount": fmt(totals["gross"]), "note": "Σ economics.gross_cents（已含折扣）"},
        {"item": "退款合计", "amount": fmt(-totals["refund"]), "note": "Σ economics.refund_cents"},
        {"item": "净销售", "amount": fmt(net_sales)},
        {"item": "费（平台费+履约费，合并）", "amount": fmt(-totals["fee"]), "note": "Σ economics.fee_cents 合并值"},
        {"item": "商品成本（USD）", "amount": fmt(-totals["cogs_usd"]), "note": "Σ cogs_cny_cents ÷ 该单 fx_cny_per_usd"},
        {"item": "广告费" + ("" if ad_known else "（未分摊）"), "amount": fmt(-ad_val),
         "note": ad_note if ad_known else "广告费为店铺/活动级；未提供店铺广告费时标记未知/未分摊，不按 0 做完整利润认定"},
        {"item": "贡献利润" + ("" if ad_known else "（未扣未分摊广告费）"), "amount": fmt(contribution)},
    ]
    order_details = [{
        "order_sn": c["order_sn"], "order_time": c.get("order_time"), "currency": c.get("currency"),
        "gross_sales": fmt(c["gross_sales"]), "fee": fmt(c["fee_merged"]), "refund": fmt(c["refund"]),
        "cogs_usd": fmt(c["cogs_usd"]), "fx_rate": c["fx_rate"], "net_sales": fmt(c["net_sales"]),
        "pre_ad_profit": fmt(c["pre_ad_profit"]),
        "settlement_cents": fmt(c["settlement_cents_value"]),
        "settlement_identity_ok": c["settlement_identity_ok"],
    } for c in matched]
    return {
        "status": "ok", "source": "sales-orders.economics", "sku": sku_norm, "period": period_label,
        "order_count": len(orders or []), "checked_orders": len(matched),
        "missing_count": len(missing), "missing_orders": missing[:50],
        "incomplete": bool(missing), "complete": not missing,
        "currencies": sorted(currencies), "fx_rates": sorted(fx_rates),
        "gross_sales": fmt(totals["gross"]), "discount": 0.0, "refund": fmt(totals["refund"]),
        "net_sales": fmt(net_sales), "fee": fmt(totals["fee"]),
        "cogs_usd": fmt(totals["cogs_usd"]), "cogs_cny": fmt(totals["cogs_cny"]),
        "ad_fee": fmt(ad_val) if ad_known else None,
        "ad_fee_status": "已扣" if ad_known else "未知（未分摊）",
        "ad_fee_basis": ad_note,
        "ad_fee_included_in_profit": fmt(ad_val) if ad_known else 0.0,
        "profit_complete": bool(ad_known and not missing),
        "contribution_profit": fmt(contribution),
        "contribution_rate": round(float(rate) * 100, 2),
        "deduction_scope": _economics_scope(ad_known),
        "bridge": bridge,
        "settlement_identity_violations": identity_violations,
        "order_details": order_details,
        "evidence_note": ("按 sales-orders.economics 逐单口径汇总；fee 为平台费+履约费合并值；"
                          "缺失 economics/汇率的订单已单独列出且未按 0 计入；广告费按店铺级或标记未知/未分摊"),
    }


def reconcile_orders_with_ar(records: list[dict[str, Any]], extra_settlements: list[dict[str, Any]] | None = None,
                             period_label: str | None = None) -> dict[str, Any]:
    """03 映射文档：订单毛额（economics.gross_cents） vs ERP 应收 due_amount 对账。

    - 匹配键：订单号 + 交易类型(sale) + 币种 + 周期；
    - 退款单（refund_cents > 0）从主对账分流单独核对；
    - 差异 = 预期 − 实际（正 = 应收少记，负 = 应收多记）；
    - AR 金额字段缺失/为 null 保留待核实，不按 0 处理；evidence_status=mismatch 保留待核实。
    """
    diffs, unmatched_expected, unmatched_actual, pending_review, missing_economics = [], [], [], [], []
    refund_orders, identity_violations, row_expansion = [], [], []
    matched_count = 0
    ar_seen: set[str] = set()
    order_sns: set[str] = set()
    for rec in records or []:
        order = rec.get("order") or {}
        ar_rows = rec.get("ar_rows")
        ar = rec.get("ar") or None
        ar_error = rec.get("ar_error")
        sn = str(order.get("order_sn") or "")
        if isinstance(ar_rows, list):
            if ar_rows:
                ar_seen.add(sn)
            if len(ar_rows) > 1 and ar is None:
                row_expansion.append({
                    "order_sn": sn, "order_rows": 1, "ar_rows": len(ar_rows),
                    "row_expansion_flag": True,
                    "ars": [{"ar_id": a.get("id"), "due_amount": a.get("due_amount"),
                             "recorded_paid": a.get("recorded_paid"), "balance": a.get("balance"),
                             "evidence_status": a.get("evidence_status")} for a in ar_rows[:10]],
                    "note": "同一订单存在多条应收记录（一单多次结算/拆分/退款），禁止只取第一条或按总额直接相减，需先按明细核对",
                })
            if len(ar_rows) == 1:
                ar = ar_rows[0]
            elif len(ar_rows) != 1:
                ar = None
        if sn:
            order_sns.add(sn)
        period = str(order.get("order_time") or order.get("created_at") or "")[:7] or period_label or ""
        currency = str(order.get("currency") or "").upper()
        econ = order.get("economics")
        if not isinstance(econ, dict) or econ.get("gross_cents") in (None, ""):
            missing_economics.append({"order_sn": sn, "period": period, "currency": currency,
                                      "reason": "缺少 economics.gross_cents，阻断订单预期金额计算（不以订单 amount 代替）"})
            continue
        gross_d = _cents(econ.get("gross_cents"))
        if gross_d is None:
            missing_economics.append({"order_sn": sn, "period": period, "currency": currency,
                                      "reason": "economics.gross_cents 非法"})
            continue
        fee_d = _cents(econ.get("fee_cents")) if econ.get("fee_cents") not in (None, "") else None
        refund_d = _cents(econ.get("refund_cents")) if econ.get("refund_cents") not in (None, "") else None
        settle_d = _cents(econ.get("settlement_cents")) if econ.get("settlement_cents") not in (None, "") else None
        if fee_d is not None and refund_d is not None and settle_d is not None:
            if abs(settle_d - (gross_d - fee_d - refund_d)) > CENT:
                identity_violations.append({
                    "order_sn": sn, "gross": fmt(gross_d), "fee": fmt(fee_d), "refund": fmt(refund_d),
                    "settlement": fmt(settle_d), "expected_settlement": fmt(gross_d - fee_d - refund_d),
                })
        ar_unknown = []
        ar_info = None
        if ar is not None:
            ar_seen.add(str(ar.get("order_sn") or sn))
            due_d = _opt_money(ar.get("due_amount"))
            paid_d = _opt_money(ar.get("recorded_paid"))
            reversed_d = _opt_money(ar.get("reversed_amount"))
            balance_d = _opt_money(ar.get("balance"))
            for k, v in (("due_amount", due_d), ("recorded_paid", paid_d),
                         ("reversed_amount", reversed_d), ("balance", balance_d)):
                if v is None:
                    ar_unknown.append(k)
            ar_info = {
                "ar_id": ar.get("id"), "order_sn": ar.get("order_sn"), "currency": ar.get("currency"),
                "ordered_amount": fmt(_opt_money(ar.get("ordered_amount"))) if _opt_money(ar.get("ordered_amount")) is not None else None,
                "due_amount": fmt(due_d) if due_d is not None else None,
                "recorded_paid": fmt(paid_d) if paid_d is not None else None,
                "reversed_amount": fmt(reversed_d) if reversed_d is not None else None,
                "balance": fmt(balance_d) if balance_d is not None else None,
                "evidence_status": ar.get("evidence_status"), "order_status": ar.get("order_status"),
                "unknown_fields": ar_unknown,
            }
        if isinstance(ar_rows, list) and len(ar_rows) > 1:
            pending_review.append({
                "order_sn": sn, "category": "待核实", "row_expansion_flag": True,
                "reason": f"同一订单存在 {len(ar_rows)} 条应收记录（行膨胀），需先按明细匹配，不直接相减",
                "ar_rows": len(ar_rows),
            })
            continue
        # 退款单分流
        if refund_d is not None and refund_d > 0:
            refund_orders.append({
                "order_sn": sn, "period": period, "currency": currency,
                "gross_sales": fmt(gross_d), "refund_expected": fmt(refund_d),
                "settlement_expected": fmt(gross_d - (fee_d or Decimal("0")) - refund_d),
                "ar": ar_info,
                "reversed_amount_actual": (ar_info or {}).get("reversed_amount"),
                "status": "待核实" if (ar is None or ar_error or ar_unknown or (ar_info or {}).get("evidence_status") == "mismatch") else "已分流核对",
                "note": "refund_cents > 0 的退款单从主对账分流，单独列示核对",
            })
            continue
        if ar is None:
            if ar_error:
                pending_review.append({"order_sn": sn, "reason": f"应收记录查询失败：{ar_error}"})
            else:
                unmatched_expected.append({
                    "order_sn": sn, "transaction_type": "sale", "currency": currency, "period": period,
                    "expected_amount": fmt(gross_d), "record_id": sn,
                    "side": "unmatched_expected",
                    "reason": "订单有预期（gross_cents）但未查询到应收记录（有预期无结算）",
                })
            continue
        if str(ar.get("currency") or currency).upper() != currency:
            pending_review.append({"order_sn": sn, "reason": f"订单币种 {currency} 与应收币种 {ar.get('currency')} 不一致",
                                   "ar": ar_info})
            continue
        if ar_info["due_amount"] is None:
            pending_review.append({"order_sn": sn, "reason": "应收 due_amount 缺失/待核实，不以 0 比较",
                                   "ar": ar_info})
            continue
        actual_d = _opt_money(ar.get("due_amount"))
        diff_d = gross_d - actual_d  # 03 文档口径：预期 − 实际（正=应收少记，负=应收多记）
        evidence_bad = (ar_info.get("evidence_status") == "mismatch") or bool(ar_unknown)
        if abs(diff_d) <= CENT:
            if evidence_bad:
                pending_review.append({
                    "order_sn": sn, "reason": "金额一致但应收凭证/字段待核实（evidence_status="
                                              f"{ar_info.get('evidence_status')}；缺失字段={ar_unknown}）",
                    "expected": fmt(gross_d), "actual": fmt(actual_d), "ar": ar_info,
                    "category": "待核实",
                })
            else:
                matched_count += 1
            continue
        diffs.append({
            "source_order_no": sn,
            "source_record_id": str(ar.get("id") or sn),
            "transaction_type": "sale", "currency": currency, "period": period,
            "expected": fmt(gross_d), "actual": fmt(actual_d), "difference": fmt(diff_d),
            "unit": currency,
            "fee_rate_version": "不适用（毛额对毛额）/缺失",
            "category": "hypothesis",
            "sign_semantics": "收（毛额对毛额）",
            "sign_semantics_validated": True,
            "confirmed_cause": None,
            "hypothesis": ("订单毛额与应收 due_amount 差异原因待核实（可能为应收漏记/优惠口径/退款或同步差异），"
                           + ("应收 evidence_status=mismatch，需核对凭证" if evidence_bad else "未证实前不认定平台或客户责任")),
            "next_evidence": ["核对应收 recorded_paid / balance 与收款凭证", "核对退款、优惠与订单毛额口径",
                               "保留原订单号与应收记录 ID"],
            "evidence_source": f"order:economics:{sn} / ar:id={ar.get('id')}",
            "impact_scale": fmt(abs(diff_d)),
            "actionability": 2 if evidence_bad else 3,
            "evidence_complete": not evidence_bad,
            "resolution_deadline": "月末回刷前",
            "ar": ar_info,
            "ar_unknown_fields": ar_unknown,
        })
    # 有结算无预期（外部提供的 AR 记录中订单号不在本次订单集合）
    for st in extra_settlements or []:
        if not isinstance(st, dict):
            continue
        sn = str(st.get("order_sn") or "")
        if not sn or sn in order_sns or sn in ar_seen:
            continue
        due = _opt_money(st.get("due_amount"))
        if due is None and st.get("actual_amount") not in (None, ""):
            due = _opt_money(st.get("actual_amount"))
        unmatched_actual.append({
            "order_sn": sn, "transaction_type": "sale",
            "currency": str(st.get("currency") or "").upper(), "period": str(st.get("period") or period_label or ""),
            "actual_amount": fmt(due) if due is not None else None,
            "record_id": str(st.get("id") or st.get("record_id") or sn),
            "side": "unmatched_actual",
            "reason": "存在应收/结算记录但无对应订单预期（有结算无预期）",
        })
    diffs.sort(key=lambda x: (-abs(float(x["difference"])), -int(x["actionability"])))
    return {
        "status": "ok", "source": "sales-orders.economics vs accounts-receivable.due_amount",
        "period": period_label, "checked_orders": len(order_sns),
        "matched_count": matched_count, "diff_count": len(diffs),
        "diffs": diffs, "unmatched_expected": unmatched_expected,
        "unmatched_actual": unmatched_actual, "refund_orders": refund_orders,
        "missing_economics": missing_economics, "pending_review": pending_review,
        "missing_economics_count": len(missing_economics),
        "unmatched_expected_count": len(unmatched_expected),
        "unmatched_actual_count": len(unmatched_actual),
        "refund_order_count": len(refund_orders),
        "pending_review_count": len(pending_review),
        "row_expansion": row_expansion,
        "row_expansion_count": len(row_expansion),
        "settlement_identity_violations": identity_violations,
        "note": ("口径：主对账预期=sales-orders.economics.gross_cents（毛额），实际=AR due_amount（毛应收），"
                 "差异=预期−实际（正=应收少记，负=应收多记）；refund_cents>0 的退款单已分流；"
                 "AR 金额缺失/为 null 或 evidence_status=mismatch 时保留待核实，不按 0 处理；"
                 "对账相符不代表客户已付款或平台已结算"),
    }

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
