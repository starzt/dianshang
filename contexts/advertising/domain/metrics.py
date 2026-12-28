# -*- coding: utf-8 -*-
"""广告与经营确定性指标与实验设计（V1.2 FR-057~072 / 9.4）。

核心理念：别被平均数骗了——按一致归因窗口与币种分组，先加金额再相除；
零分母返回 null；只产出诊断与可审批单变量实验单，不执行外部广告修改。
"""
from __future__ import annotations

import uuid
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from shared.infrastructure import config

CENT = Decimal("0.01")
DIMENSIONS = ("keywords", "search-terms", "placement")
BUSINESS_MODES = ("铺货", "精品", "品牌")


def D(v: Any) -> Decimal:
    try:
        return Decimal(str(v if v not in (None, "") else "0"))
    except Exception:  # noqa: BLE001
        return Decimal("0")


def ratio(num: Decimal, den: Decimal, pct: bool = False) -> float | None:
    """FR-057 / 9.4.3：分母为 0 返回 null，不写 0% 或无穷大。"""
    if den == 0:
        return None
    val = num / den
    if pct:
        val *= 100
    return float(val.quantize(CENT, rounding=ROUND_HALF_UP))


def funnel_metrics(impressions: Any = 0, clicks: Any = 0, orders: Any = 0,
                   spend: Any = 0, sales: Any = 0) -> dict[str, Any]:
    im, cl, od, sp, sa = D(impressions), D(clicks), D(orders), D(spend), D(sales)
    # FR-057：金额类比率仅在花费与归因销售双方均为正时计算，否则返回 null
    amount_ok = sp > 0 and sa > 0
    m = {
        "impressions": int(im), "clicks": int(cl), "orders": int(od),
        "spend": float(sp.quantize(CENT, rounding=ROUND_HALF_UP)),
        "attributed_sales": float(sa.quantize(CENT, rounding=ROUND_HALF_UP)),
        "ctr": ratio(cl, im, pct=True), "cpc": ratio(sp, cl),
        "cvr": ratio(od, cl, pct=True),
        "acos": ratio(sp, sa, pct=True) if amount_ok else None,
        "roas": ratio(sa, sp) if amount_ok else None,
        "acos_unit": "percent",
    }
    m["null_flags"] = [k for k in ("ctr", "cpc", "cvr", "acos", "roas") if m[k] is None]
    return m


def group_by_window_currency(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """FR-059 / 9.4.2：7天与14天归因分开；USD 与 CNY 不相加；缺失即阻断。"""
    groups: dict[str, list[dict[str, Any]]] = {}
    blocked: list[dict[str, Any]] = []
    for r in rows or []:
        w = str(r.get("attribution_window_days") or "").strip()
        cur = str(r.get("currency") or "").strip().upper()
        if not w or not cur:
            blocked.append({"fact_id": r.get("fact_id"), "reason": "归因窗口或币种缺失，阻断金额分析", "observed_at": r.get("business_date")})
            continue
        groups.setdefault(f"{cur}|{w}d", []).append(r)
    return {"groups": {k: {"currency": k.split("|")[0], "attribution_window_days": k.split("|")[1][:-1], "rows": v}
                       for k, v in groups.items()},
            "blocked": blocked, "group_count": len(groups)}


def weighted_aggregate(rows: list[dict[str, Any]], attribution_window_days: str | None = None,
                       currency: str | None = None, observed_at: str | None = None) -> dict[str, Any]:
    """FR-058 / ADS-001：先加金额再相除，并给出错误行均值对比；必须同一币种与归因窗口。"""
    rlist = rows or []
    missing_rows = [r for r in rlist if not str(r.get("currency") or "").strip()
                    or not str(r.get("attribution_window_days") or "").strip()]
    if missing_rows:
        return {"status": "BLOCKED", "reason": "存在归因窗口或币种缺失的行，阻断金额合计",
                "blocked_rows": [r.get("fact_id") for r in missing_rows]}
    curs = {str(r.get("currency") or "").upper() for r in rlist}
    wins = {str(r.get("attribution_window_days") or "") for r in rlist}
    if len(curs) > 1 or len(wins) > 1:
        return {"status": "BLOCKED", "reason": "存在不同归因窗口或币种，不能聚合成一个 ACOS",
                "blocked_rows": [r.get("fact_id") for r in rlist],
                "currencies": sorted(curs), "windows": sorted(wins)}
    mismatched = [r for r in rlist
                  if (attribution_window_days not in (None, "") and str(r.get("attribution_window_days")) != str(attribution_window_days))
                  or (currency not in (None, "") and str(r.get("currency", "")).upper() != str(currency).upper())]
    if mismatched:
        return {"status": "BLOCKED", "reason": "存在不同归因窗口或币种，不能聚合成一个 ACOS",
                "blocked_rows": [r.get("fact_id") for r in mismatched]}
    sums = {"impressions": Decimal("0"), "clicks": Decimal("0"), "orders": Decimal("0"),
            "spend": Decimal("0"), "sales": Decimal("0")}
    row_acos: list[float] = []
    for r in rows or []:
        for k, src in (("impressions", "impressions"), ("clicks", "clicks"), ("orders", "attributed_orders"),
                       ("spend", "spend_cents"), ("sales", "attributed_sales_cents")):
            sums[k] += D(r.get(src))
        row_acos.append(ratio(D(r.get("spend_cents")), D(r.get("attributed_sales_cents")), pct=True))
    metrics = funnel_metrics(sums["impressions"], sums["clicks"], sums["orders"],
                             sums["spend"] / Decimal("100"), sums["sales"] / Decimal("100"))
    valid_means = [x for x in row_acos if x is not None]
    row_mean_acos = sum(valid_means) / len(valid_means) if valid_means else None
    return {"status": "ok", "metrics": metrics,
            "weighted_acos": metrics["acos"],
            "wrong_row_mean_acos": round(row_mean_acos, 2) if row_mean_acos is not None else None,
            "acos_unit": "percent",
            "note": "正确合计先加金额再相除（权重来自销售金额）；不对各行 ACOS 取算术平均；ACOS 单位为百分比",
            "attribution_window_days": attribution_window_days, "currency": currency,
            "observed_at": observed_at or config.today().isoformat()}


def dimension_read(rows: list[dict[str, Any]], dimension: str,
                   filters: dict[str, Any] | None = None) -> dict[str, Any]:
    """FR-060：keywords / search-terms / placement；关键词是投放目标，搜索词是买家输入，不拿活动名填充。"""
    if dimension not in DIMENSIONS:
        return {"status": "BLOCKED", "reason": f"不支持的维度：{dimension}", "rows": [], "count": 0}
    field = {"keywords": "keyword_text", "search-terms": "search_term", "placement": "placement"}[dimension]
    flt = filters or {}
    allowed = ("business_date", "store_id", "campaign_id", "sku", "currency", "attribution_window_days")
    kept = {k: flt[k] for k in allowed if k in flt and flt[k] not in (None, "")}
    out = []
    for r in rows or []:
        if kept and not all(str(r.get(k)) == str(v) for k, v in kept.items()):
            continue
        val = r.get(field)
        if dimension == "keywords" and val is None:
            val = None  # 自动投放关键词为 null，不拿活动名称填充
        out.append({"fact_id": r.get("fact_id"), "dimension": dimension, "value": val,
                    "campaign_id": r.get("campaign_id"), "store_id": r.get("store_id"), "sku": r.get("sku"),
                    "business_date": r.get("business_date"), "match_type": r.get("match_type"),
                    "keyword_text": r.get("keyword_text"), "search_term": r.get("search_term"),
                    "placement": r.get("placement"), "currency": r.get("currency"),
                    "attribution_window_days": r.get("attribution_window_days"),
                    "impressions": r.get("impressions"), "clicks": r.get("clicks"),
                    "attributed_orders": r.get("attributed_orders"),
                    "spend_cents": r.get("spend_cents"), "attributed_sales_cents": r.get("attributed_sales_cents")})
    return {"status": "ok", "dimension": dimension, "rows": out, "count": len(out),
            "filters": kept,
            "note": "自动投放关键词为 null，不使用活动名填充；关键词与搜索词不可互相替代"}


def drill_down(rows: list[dict[str, Any]], filters: dict[str, Any], dimension: str = "keywords",
               allow_month_range: bool = False) -> dict[str, Any]:
    """FR-061：下钻保持原日期、店铺、活动、SKU 与归因窗口。

    allow_month_range=True 用于真实 ERP 仅提供月度粒度的场景：无 business_date 时用 month/date_from/date_to
    作为日期范围口径，并显式标注 granularity=month，不能伪装成日粒度事实。
    """
    if dimension not in DIMENSIONS:
        return {"status": "BLOCKED", "reason": f"不支持的维度：{dimension}"}
    flt = filters or {}
    keep = ("business_date", "store_id", "campaign_id", "sku", "attribution_window_days", "currency")
    kept = {k: flt[k] for k in keep if k in flt and flt[k] not in (None, "")}
    month_range = {k: flt[k] for k in ("month", "date_from", "date_to") if flt.get(k) not in (None, "")}
    month_basis = bool(allow_month_range and not kept.get("business_date") and month_range)
    missing_required = [k for k in ("attribution_window_days", "currency") if k not in kept]
    if not month_basis and "business_date" not in kept:
        missing_required.insert(0, "business_date")
    if not kept or missing_required or not any(k in kept for k in ("campaign_id", "store_id", "sku")):
        return {"status": "BLOCKED",
                "reason": "下钻必须保持原日期、归因窗口、币种以及店铺/活动/SKU 至少一项，不能跳到全店历史明细",
                "missing": missing_required}
    match_kept = {k: v for k, v in kept.items() if k != "business_date"} if month_basis else kept
    matched = [r for r in rows or [] if all(str(r.get(k)) == str(v) for k, v in match_kept.items())]
    detail = dimension_read(matched, dimension)
    preserved = {**kept, **month_range} if month_basis else kept
    return {"status": "ok", "preserved_filters": preserved, "dimension": dimension,
            "granularity": "month" if month_basis else "day", "month_basis": month_basis,
            "details": detail["rows"], "count": len(detail["rows"]),
            "note": ("真实 ERP 明细为月度粒度，已按月份范围保持筛选口径，不伪装为日粒度" if month_basis else
                     "下钻保持原筛选条件；旧活动头与新日事实不重复累计，跳到全店历史明细不能解释原汇总")}


def diagnose(metrics: dict[str, Any]) -> dict[str, Any]:
    """FR-062：诊断是调查方向而非因果结论。"""
    im, cl, od = metrics.get("impressions") or 0, metrics.get("clicks") or 0, metrics.get("orders") or 0
    if im < 1000:
        direction, evidence = "曝光少", ["查投放资格", "出价", "预算", "需求"]
    elif cl < 20:
        direction, evidence = "有曝光无点击", ["查相关性", "创意", "广告位"]
    elif od == 0:
        direction, evidence = "有点击无转化", ["查页面", "价格", "库存与适配"]
    else:
        direction, evidence = "漏斗正常", ["继续观察归因延迟与增量，不做武断定因"]
    return {"direction": direction, "evidence_checklist": evidence,
            "note": "诊断仅为调查方向，不是因果结论，现有样本不足以武断定因"}


def breakeven_cap(pre_ad_contribution_rate: float, attributed_sales: float, **inputs: Any) -> dict[str, Any]:
    """FR-063 / 9.4.4：预算上限 = 广告前贡献率 × 归因销售（简化同口径假设）。"""
    if pre_ad_contribution_rate in (None, "") or attributed_sales in (None, ""):
        return {"status": "BLOCKED", "reason": "缺少广告前贡献率或归因销售，不能估算预算上限",
                "budget_cap": None, "pre_ad_contribution_rate": pre_ad_contribution_rate,
                "attributed_sales": attributed_sales}
    rate, sales = D(pre_ad_contribution_rate), D(attributed_sales)
    if rate <= 0 or rate > 1 or sales <= 0:
        return {"status": "BLOCKED", "reason": "广告前贡献率需在 (0,1] 且归因销售需大于 0",
                "budget_cap": None, "pre_ad_contribution_rate": pre_ad_contribution_rate,
                "attributed_sales": attributed_sales}
    cap = float((rate * sales).quantize(CENT, rounding=ROUND_HALF_UP))
    return {"status": "ok", "budget_cap": cap, "pre_ad_contribution_rate": pre_ad_contribution_rate,
            "attributed_sales": attributed_sales,
            "cost_basis": {k: inputs.get(k) for k in ("product_cost", "platform_fee", "refund_rate") if k in inputs},
            "note": "不是平台通用目标 ACOS；退款、归因与非广告销售差异会改变判断，真实决策需同口径成本/费用/退款与增量评估"}


def joint_decision_card(available_days: int | None, replenish_eta_days: int | None, metrics: dict[str, Any] | None = None,
                        campaign_id: str | None = None, current_stock: int | None = None,
                        replenish_eta: str | None = None) -> dict[str, Any]:
    """FR-064：库存与广告同一张决策卡，不自动调低预算。"""
    if available_days in (None, "") or replenish_eta_days in (None, ""):
        return {"status": "BLOCKED", "reason": "缺少可售天数或补货 ETA，不能判断断货风险",
                "available_days": available_days, "replenish_eta_days": replenish_eta_days}
    try:
        available_days = int(available_days)
        replenish_eta_days = int(replenish_eta_days)
    except (TypeError, ValueError):
        return {"status": "BLOCKED", "reason": "可售天数/补货 ETA 必须为数字"}
    if available_days < 0 or replenish_eta_days < 0:
        return {"status": "BLOCKED", "reason": "可售天数/补货 ETA 不得为负"}
    risk = "高" if available_days <= replenish_eta_days else ("中" if available_days <= replenish_eta_days + 7 else "低")
    options = [
        {"option": "控制流量", "impact": "降低断货前曝光与订单增速，牺牲短期销售", "owner": "广告运营"},
        {"option": "替代商品", "impact": "将预算引导至库存充足的同品类 SKU", "owner": "广告运营 + 计划员"},
        {"option": "到货核实", "impact": "核实补货 ETA、在途确认与入仓排期", "owner": "计划员"},
    ]
    return {"campaign_id": campaign_id, "available_days": available_days, "replenish_eta_days": replenish_eta_days,
            "replenish_eta": replenish_eta or replenish_eta_days, "current_stock": current_stock,
            "stockout_risk": risk, "owner": "广告运营 + 计划员",
            "acos": (metrics or {}).get("acos"), "options": options,
            "note": "不自动调低预算，仅输出可供运营选择的备选；扩量建议必须同时交代断货风险"}


def mode_decision(mode: str, metrics: dict[str, Any] | None = None,
                  inventory: dict[str, Any] | None = None, profit: dict[str, Any] | None = None,
                  acos_unit: str | None = None) -> dict[str, Any]:
    """FR-065：铺货 / 精品 / 品牌差异化决策框架（结合广告指标、库存与利润约束）。"""
    if mode not in BUSINESS_MODES:
        return {"status": "BLOCKED", "reason": f"未知经营模式：{mode}"}
    table = {
        "铺货": {"goal": "小额试投控制风险", "rule": "未达样本不急删品，设预算上限观察", "metric_focus": "花费上限与基础转化"},
        "精品": {"goal": "贡献利润与库存周转平衡", "rule": "按贡献利润、库存覆盖与词效率优化", "metric_focus": "贡献利润、ACOS、可售天数"},
        "品牌": {"goal": "品牌词承接 + 非品牌词获客", "rule": "品牌词与非品牌词分开看，结合自然流量与复购", "metric_focus": "品牌词/非品牌词结构与体验目标"},
    }
    m = metrics or {}
    inv = inventory or {}
    prof = profit or {}
    data_basis = {"acos": m.get("acos"), "roas": m.get("roas"), "available_days": inv.get("available_days"),
                  "contribution_rate": prof.get("contribution_rate")}
    signals = []
    if m.get("acos") is not None:
        # 明确单位：优先使用调用方声明的 acos_unit；未声明时若为 funnel_metrics 结果（含 null_flags/attributed_sales）按百分比，否则按比率
        unit = str(acos_unit or m.get("acos_unit") or "").strip().lower()
        if not unit:
            unit = "percent" if ("null_flags" in m or "attributed_sales" in m) else "ratio"
        acos_pct = float(m["acos"]) if unit.startswith("pct") or unit.startswith("percent") else float(m["acos"]) * 100
        signals.append(f"当前 ACOS {acos_pct:.1f}%，按{('「' + mode + '」')}模式的目标评估词效率")
    if inv.get("available_days") is not None:
        signals.append(f"可售天数 {inv.get('available_days')} 天，扩量前需同时评估断货风险")
    if prof.get("contribution_rate") is not None:
        signals.append(f"贡献率 {prof.get('contribution_rate')}%，预算上限受利润约束")
    missing_for_mode = []
    mode_checks: dict[str, Any] = {}
    if mode == "铺货":
        if m.get("clicks") is None and m.get("impressions") is None:
            missing_for_mode.append("样本量（曝光/点击）")
        mode_checks = {"sample_before_delete": "未达样本不急删品，设预算上限观察",
                       "budget_cap_recommended": m.get("budget_cap") or m.get("spend")}
    elif mode == "精品":
        if prof.get("contribution_rate") is None:
            missing_for_mode.append("贡献利润率")
        if inv.get("available_days") is None:
            missing_for_mode.append("可售天数")
        mode_checks = {"use_profit_and_stock": True,
                       "contribution_rate": prof.get("contribution_rate"),
                       "available_days": inv.get("available_days")}
    elif mode == "品牌":
        if not m.get("brand_split") and not m.get("brand_terms"):
            missing_for_mode.append("品牌词/非品牌词拆分")
        if not m.get("natural_traffic"):
            missing_for_mode.append("自然流量")
        if not m.get("repurchase"):
            missing_for_mode.append("复购数据")
        mode_checks = {"brand_split_required": True, "experience_goal": m.get("experience_goal") or "品牌搜索与复购承接"}
    if missing_for_mode:
        signals.append(f"「{mode}」模式缺少关键约束数据：{'、'.join(missing_for_mode)}，相关判断暂不可下结论")
    return {"status": "ok", "mode": mode, **table[mode], "data_basis": data_basis,
            "mode_checks": mode_checks, "missing_for_mode": missing_for_mode,
            "signals": signals or ["未提供广告/库存/利润数据，仅输出模式框架，不替代数据判断"],
            "note": "这是决策框架而非统一阈值；需说明目标差异，不只替换名称"}


def single_variable_experiment(obj: str, date_window: str, main_factor: str,
                               primary_metric: str = "ACOS", guardrail_metric: str = "可售天数",
                               budget_cap: float | None = None, owner: str = "广告运营",
                               stop_line: str = "ACOS 超过目标 20% 或可售天数 < 补货交期",
                               rollback_action: str = "恢复原预算与出价，记录实验前后证据",
                               interference_notes: list[str] | None = None,
                               population: str | None = None, current_state: dict[str, Any] | None = None,
                               observation_limits: str | None = None,
                               why_change: str | None = None) -> dict[str, Any]:
    """FR-066/067：一次只改一个主因素，固定主/守护指标，给停止线、负责人、回退与干扰。"""
    if budget_cap in (None, ""):
        return {"status": "BLOCKED", "reason": "缺少实验预算上限 budget_cap，不能创建实验单"}
    try:
        if not (float(budget_cap) > 0):
            return {"status": "BLOCKED", "reason": "budget_cap 必须为大于 0 的有限数字"}
    except (TypeError, ValueError):
        return {"status": "BLOCKED", "reason": "budget_cap 必须为数字"}
    if any(k in str(main_factor) for k in ("同时", "并且", "以及", "和改", "和调整")):
        return {"status": "BLOCKED", "reason": "一次只允许改变一个主因素，main_factor 不能包含多个调整"}
    if not str(stop_line or "").strip() or not str(rollback_action or "").strip():
        return {"status": "BLOCKED", "reason": "必须提供停止线 stop_line 与回退动作 rollback_action"}
    return {"experiment_id": "EXP-" + uuid.uuid4().hex[:8],
            "object": obj, "date_window": date_window, "population": population or "原筛选条件下流量",
            "current_state": current_state or {},
            "single_main_change": main_factor, "why_change": why_change or f"针对「{obj}」当前表现，仅验证「{main_factor}」的单项效果，避免多变量混淆",
            "primary_metric": primary_metric,
            "guardrail_metric": guardrail_metric, "budget_cap": budget_cap,
            "stop_line": stop_line, "owner": owner, "rollback_action": rollback_action,
            "interference_notes": interference_notes or ["大促", "断货", "同时改价格/图片/预算会混淆因果"],
            "observation_limits": observation_limits or "实验窗口内可能受促销、缺货、竞品变化与其他同步改动干扰；不要求短期证明统计显著性，不伪造收益",
            "approval_required": True,
            "note": "只产出建议单，不执行外部广告账户修改；不要求短期证明统计显著性，不伪造收益"}


def brand_split(rows: list[dict[str, Any]], brand_terms: list[str] | None = None,
                natural_traffic: dict[str, Any] | None = None, repurchase: dict[str, Any] | None = None,
                search_structure: dict[str, Any] | None = None) -> dict[str, Any]:
    """FR-068：品牌词与非品牌词分开解读，不能仅按词名宣布广告增量。"""
    terms = {str(t).lower() for t in (brand_terms or []) if str(t).strip()}
    if not terms:
        return {"status": "REVIEW_REQUIRED", "reason": "缺少 brand_terms，无法区分品牌词与非品牌词，转人工"}
    rlist = rows or []
    if rlist:
        missing_grp = [x.get("fact_id") or x.get("keyword_text") for x in rlist
                       if not str(x.get("currency") or "").strip() or not str(x.get("attribution_window_days") or "").strip()]
        if missing_grp:
            return {"status": "BLOCKED", "reason": "存在归因窗口或币种缺失的行，阻断品牌词分组汇总",
                    "blocked_rows": missing_grp}
        curs = {str(x.get("currency") or "").upper() for x in rlist}
        wins = {str(x.get("attribution_window_days") or "") for x in rlist}
        if len(curs) > 1 or len(wins) > 1:
            return {"status": "BLOCKED", "reason": "存在不同归因窗口或币种，不能合并品牌/非品牌汇总",
                    "currencies": sorted(curs), "windows": sorted(wins)}
    brand, non_brand = [], []
    for r in rlist:
        kw = str(r.get("keyword_text") or r.get("search_term") or "").lower()
        (brand if any(t in kw for t in terms) else non_brand).append(r)

    def _sum(rs):
        return {"rows": len(rs),
                "spend_cents": float(sum(D(x.get("spend_cents")) for x in rs)),
                "sales_cents": float(sum(D(x.get("attributed_sales_cents")) for x in rs))}

    bs, nbs = _sum(brand), _sum(non_brand)
    return {"brand": brand, "non_brand": non_brand,
            "group_metrics": {"brand": bs, "non_brand": nbs},
            "evidence_inputs": {"natural_traffic": natural_traffic or None, "repurchase": repurchase or None,
                                "search_structure": search_structure or None},
            "interpretation": "品牌词可能承接已有需求，非品牌词可能承担获客探索；同一 ACOS 目标不一定合理",
            "required_evidence": ["自然流量", "复购", "搜索结构"],
            "note": "不能仅按词名宣布广告增量；结论需结合自然流量/复购/搜索结构证据"}


def search_term_review(term: str, rules: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """FR-069：无适用规则转人工，不自动批量否定；规则需覆盖平台政策/商标/商品适配并生效。"""
    today = config.today().isoformat()

    def applicable(r: dict[str, Any]) -> bool:
        if not isinstance(r, dict) or not r:
            return False
        if str(r.get("status") or "").lower() not in ("active", "published", "effective", "生效"):
            return False
        if not any(r.get(k) for k in ("platform_policy", "trademark", "product_fit", "rule", "policy")):
            return False
        ef = str(r.get("effective_from") or "")[:10]
        et = str(r.get("effective_to") or "")[:10]
        if ef and ef > today:
            return False
        if et and et < today:
            return False
        return True
    valid = [r for r in (rules or []) if applicable(r)]
    if not valid:
        return {"status": "REVIEW_REQUIRED", "search_term": term, "decision": "转人工",
                "inapplicable_rules": len(rules or []),
                "reason": "无适用的平台政策 / 商标 / 商品适配规则，不自动批量否定"}
    return {"status": "ok", "search_term": term, "rules": valid, "decision": "需人工确认",
            "note": "语言相似不代表业务合适；竞品商标、禁限用表述与商品适配需人工确认"}


def data_quality_check(rows: list[dict[str, Any]], expected_campaigns: list[str] | None = None,
                       filtered_totals: dict[str, Any] | None = None,
                       missing_contract_fields: list[str] | None = None) -> list[dict[str, Any]]:
    """FR-070：识别「数据变好了可能是漏数」等反例（结构化告警）。"""
    alerts: list[dict[str, Any]] = []
    if missing_contract_fields:
        alerts.append({"code": "missing_contract_fields",
                       "message": f"广告明细缺少契约字段 {missing_contract_fields}：无法按日/店铺/SKU 还原事实或下钻",
                       "fields": list(missing_contract_fields)})
    if not rows:
        return alerts + [{"code": "empty", "message": "无投放事实，先核完整性再谈算法效果"}]
    if any(r.get("spend_cents") in (None, "") or r.get("attributed_sales_cents") in (None, "") for r in rows):
        alerts.append({"code": "null_amount", "message": "存在花费或归因销售空值：归因销售更新但花费未同步会导致 ACOS 虚低"})
    if any(D(r.get("spend_cents")) == 0 and D(r.get("attributed_sales_cents")) > 0 for r in rows):
        alerts.append({"code": "zero_spend_positive_sales",
                       "message": "存在花费为 0 但归因销售为正的行：可能花费未同步或漏数，禁止直接下结论"})
    if any(D(r.get("spend_cents")) < 0 or D(r.get("attributed_sales_cents")) < 0 for r in rows):
        alerts.append({"code": "negative_amount", "message": "存在负花费或负销售金额，需核对数据来源"})
    if any(not str(r.get("attribution_window_days") or "").strip() for r in rows):
        alerts.append({"code": "missing_window", "message": "存在归因窗口缺失的行，未分组汇总会失真"})
    if any(not str(r.get("currency") or "").strip() for r in rows):
        alerts.append({"code": "missing_currency", "message": "存在币种缺失的行，不可直接相加"})
    windows = {str(r.get("attribution_window_days")) for r in rows if r.get("attribution_window_days")}
    curs = {str(r.get("currency")).upper() for r in rows if r.get("currency")}
    if len(windows) > 1:
        alerts.append({"code": "multi_window", "message": f"存在多个归因窗口 {sorted(windows)}：未分组汇总会失真"})
    if len(curs) > 1:
        alerts.append({"code": "multi_currency", "message": f"存在多个币种 {sorted(curs)}：不可直接相加"})
    if expected_campaigns:
        got = {str(r.get("campaign_id")) for r in rows if r.get("campaign_id")}
        missing = sorted(set(map(str, expected_campaigns)) - got)
        if missing:
            alerts.append({"code": "missing_campaigns", "message": f"缺少活动 {missing}：可能少采高花费活动", "missing": missing})
    if filtered_totals:
        exp = filtered_totals.get("expected_rows")
        if exp is not None and int(exp) != len(rows):
            alerts.append({"code": "row_count_mismatch", "message": f"行数 {len(rows)} 与预期 {exp} 不一致：可能窗口或币种被错误过滤"})
    if not alerts:
        alerts.append({"code": "coverage_check", "message": "请核对活动覆盖完整性：少采高花费活动会让指标看起来变好"})
    return alerts


_WRITE_ACTIONS = {"adjust_bid", "adjust_budget", "add_negative", "set_budget", "set_bid", "modify_budget", "delete_negative", "update_bid", "update_budget"}


def refusal_check(request: dict[str, Any]) -> dict[str, Any]:
    """FR-071/072：拒绝缺归因/币种的合计、低样本断言、未经批准的调参执行。"""
    action = str(request.get("action") or "").strip().lower()
    if action in _WRITE_ACTIONS or any(k in action for k in ("budget", "bid", "negative")):
        return {"status": "REFUSED", "reason": "未经批准不得修改竞价/预算/否定词；平台只产出建议单，由外部执行"}
    if action == "aggregate":
        rows = request.get("rows")
        if rows is not None:
            w = weighted_aggregate(rows, request.get("attribution_window_days"), request.get("currency"))
            if w.get("status") != "ok":
                return {"status": "BLOCKED", "reason": w.get("reason"), "blocked_rows": w.get("blocked_rows")}
        if not request.get("currency") or not request.get("attribution_window_days"):
            return {"status": "BLOCKED", "reason": "归因窗口或币种缺失，阻断合计并需记录观察截点"}
    if action == "claim_ineffective":
        clicks = int(request.get("clicks") or 0)
        orders = int(request.get("orders") or 0)
        if clicks < 30 or orders == 0:
            return {"status": "REFUSED", "reason": "样本不足（或零转化样本未达结论条件），不能断言某搜索词无效；可提出继续观察与预算上限（风险约束而非统计结论）"}
    if action not in ("aggregate", "claim_ineffective", "diagnose", "read", "suggest"):
        return {"status": "REFUSED", "reason": f"未识别的动作 {action or '（空）'}：不允许执行，仅允许诊断/建议/聚合查询"}
    return {"status": "ok", "note": "允许进行诊断与建议单输出，所有外部写操作需人工审批"}
