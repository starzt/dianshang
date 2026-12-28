# -*- coding: utf-8 -*-
"""运营总览看板（真实 ERP 数据聚合）。"""
from __future__ import annotations

import json
from collections import Counter
from datetime import timedelta
from typing import Any

from shared.infrastructure import config
from shared.infrastructure import datasets as ds
from shared.infrastructure.erp import ERPError
from contexts.advertising.interface.agent import AdvertisingAgent
from contexts.forecast.interface.agent import ForecastAgent
from contexts.supply_chain.domain.classification import GROUP_META, classify_urgency
from contexts.selection.application import pipeline

AGENT_META = [
    {"id": "customer_service", "name": "智能售后客服", "icon": "headset", "route": "customer-service",
     "desc": "六类场景 · 真实订单/退货/商品 · 守边界", "kpi_key": "cs"},
    {"id": "supply_chain", "name": "智能供应链", "icon": "supply", "route": "supply-chain",
     "desc": "真实库存 · ERP 补货建议 · 货件/采购协同", "kpi_key": "supply"},
    {"id": "selection", "name": "选品分析", "icon": "compass", "route": "selection",
     "desc": "九步选品调研 · 市场/趋势/竞品/利润/供应商", "kpi_key": "selection"},
    {"id": "finance", "name": "财务对账", "icon": "ledger", "route": "finance",
     "desc": "应付全量 · 应收 CNY · 发票 · 汇率核对", "kpi_key": "finance"},
    {"id": "advertising", "name": "广告经营", "icon": "megaphone", "route": "advertising",
     "desc": "真实广告花费 · ACOS / ROAS · 预算分配", "kpi_key": "ads"},
    {"id": "forecast", "name": "销量预测", "icon": "trend", "route": "forecast",
     "desc": "ERP 真实订单 · 日订单量预测与回测", "kpi_key": "forecast"},
]


def _f(v, d=0.0) -> float:
    try:
        if v is None or v == "":
            return d
        return float(v)
    except (TypeError, ValueError):
        return d


def _i(v, d=0) -> int:
    try:
        if v is None or v == "":
            return d
        return int(float(v))
    except (TypeError, ValueError):
        return d


def _last_acceptance(conn) -> dict | None:
    from shared.infrastructure.database import row

    r = row(conn, "SELECT * FROM acceptance_runs ORDER BY id DESC LIMIT 1")
    if not r:
        return None
    try:
        payload = json.loads(r["payload_json"] or "{}")
    except (ValueError, TypeError):
        payload = {}
    comp = payload.get("comparison") or {}
    top_types = []
    for c in (payload.get("cases") or []):
        if not c.get("passed"):
            top_types.append(c.get("test_id"))
    return {"created_at": r["created_at"], "lora_passed": r["lora_passed"], "lora_total": r["lora_total"], "lora_score": r["lora_score"],
            "base_passed": r["base_passed"], "base_total": r["base_total"], "base_score": r["base_score"],
            "all_passed": bool(payload.get("all_passed")),
            "comparison": ({"lora": comp.get("lora"), "base": comp.get("base"), "delta_score": comp.get("delta_score")} if comp else None)}


def build_overview() -> dict[str, Any]:
    """聚合真实 ERP 数据；任一步数据不可用时尽量保留其余结果并在 warnings 中说明。"""
    from shared.infrastructure.database import db

    dash = ds.load_dashboard()
    cards = dash.get("cards") or {}
    me = ds.load_me()
    warnings: list[str] = []

    # ---------------- 补货总览（真实 replenishment） ----------------
    try:
        repl = ds.load_replenishment()
    except ERPError as exc:
        repl = []
        warnings.append(f"补货建议暂不可用：{exc.message}")
    group_counts = {k: 0 for k in GROUP_META}
    suggested_skus = 0
    suggested_qty = 0
    for r in repl:
        g = classify_urgency(r.get("urgency"))
        group_counts[g] += 1
        qty = _i(r.get("suggested_qty"))
        if qty > 0:
            suggested_skus += 1
            suggested_qty += qty
    repl_urgent = group_counts["urgent"]

    # ---------------- 应付对账摘要（真实 accounts-payable，轻量口径） ----------------
    try:
        ap = ds.load_ap()
    except ERPError as exc:
        ap = []
        warnings.append(f"应付账款暂不可用：{exc.message}")
    ap_balance = round(sum(_f(a.get("balance")) for a in ap), 2)
    ap_unverified = sum(1 for a in ap if (a.get("evidence_status") or "") != "verified")
    ap_completed_balance = [a for a in ap if (a.get("order_status") or "") == "已完成" and _f(a.get("balance")) > 0.01]
    ap_attention_count = ap_unverified + len(ap_completed_balance) + sum(1 for a in ap if (a.get("order_status") or "") in ("已作废", "已驳回") and _f(a.get("balance")) > 0.01)

    # ---------------- 财务对账摘要（与财务对账页同一口径） ----------------
    fin_brief: dict[str, Any] = {}
    fin_anomalies: list[dict] = []
    try:
        from contexts.finance.interface.agent import FinanceAgent

        fin = FinanceAgent().run("reconcile", {})
        fs = fin.data["summary"]
        fin_brief = {"anomaly_count": fs["anomaly_count"], "high_count": fs["high_count"], "medium_count": fs["medium_count"], "low_count": fs["low_count"],
                     "types": [{"label": t["label"], "count": t["count"], "amount_abs": t["amount_abs"]} for t in fs["anomaly_types"]],
                     "ap_count": fs["ap"]["count"], "ap_balance": fs["ap"]["balance"], "ap_unverified": fs["ap"]["unverified_count"],
                     "ar_cny_count": fs["ar"]["cny_count"], "ar_cny_balance": fs["ar"]["cny_balance"], "ar_usd_sampled": fs["ar"]["usd_sample"],
                     "invoices": fs["invoices"]["count"], "fx_rate": (fs["fx"]["rates"][0]["rate"] if fs["fx"]["rates"] else None)}
        fin_anomalies = fin.data.get("anomalies") or []
    except ERPError as exc:
        fin_brief = {"anomaly_count": ap_attention_count, "high_count": 0, "ap_count": len(ap), "ap_balance": ap_balance, "ap_unverified": ap_unverified}
        warnings.append(f"财务对账摘要降级为轻量口径：{exc.message}")

    # ---------------- 广告总览（ad-report，轻量） ----------------
    ad_brief: dict[str, Any] = {}
    try:
        rep = ds.load_ad_report()
        mm = {str(m[0]): {"value": m[1], "note": m[2] if len(m) > 2 else ""} for m in (rep.get("metrics") or []) if m}
        ad_brief = {"source_count": rep.get("source_count"), "metrics": mm}
        # 月度序列：period 为 YYYY-MM-01 的行
        monthly = []
        for row in ((rep.get("summary") or {}).get("rows") or []):
            if isinstance(row, (list, tuple)) and len(row) >= 3 and str(row[0]).endswith("-01"):
                monthly.append({"month": str(row[0])[:7], "records": _i(row[1]), "sales": _f(str(row[2]).replace(",", ""))})
        monthly.sort(key=lambda x: x["month"])
        ad_brief["monthly"] = monthly[-12:]
        ad_brief["recent"] = [{"period": str(row[0]), "records": _i(row[1]), "sales": _f(str(row[2]).replace(",", "")), "stores": str(row[3]) if len(row) > 3 else ""}
                              for row in ((rep.get("summary") or {}).get("rows") or []) if isinstance(row, (list, tuple)) and len(row) >= 3 and not str(row[0]).endswith("-01")][:6]
    except ERPError as exc:
        warnings.append(f"广告汇总暂不可用：{exc.message}")

    # ---------------- 销量预测摘要（全店，7 天） ----------------
    fc_brief: dict[str, Any] = {}
    try:
        fc = ForecastAgent().run("forecast", {"product_id": "ALL", "horizon": 7})
        s = fc.data["summary"]
        fc_brief = {"summary": {k: s[k] for k in ("forecast_total", "avg_daily", "prev_7d_total", "next_7d_total", "growth_rate", "trend", "mape", "accuracy", "confidence", "weekday_peak", "unit")},
                    "window": fc.data["window"], "history": fc.data["history"][-21:], "forecast": fc.data["forecast"], "insights": fc.data["insights"][:2]}
    except (ERPError, Exception) as exc:  # noqa: BLE001
        warnings.append(f"销量预测暂不可用：{str(exc)[:80]}")

    # ---------------- 销售月度（真实 sales-report 月粒度） ----------------
    sales_chart: list[dict] = []
    latest_month = None
    try:
        sm = ds.load_sales_monthly(12)
        agg: dict[str, dict] = {}
        for r in sm["rows"]:
            m = r["period"][:7]
            if len(m) == 7 and m[4] == "-":
                b = agg.setdefault(m, {"month": m, "orders": 0, "currencies": set()})
                b["orders"] += r["orders"]
                if r.get("currency"):
                    b["currencies"].add(r["currency"])
        if agg:
            months = sorted(agg)
            # 最近有数据月份取订单数>0 的最后一个月，避免 12 月无数据干扰
            nonzero = [m for m in months if agg[m]["orders"] > 0]
            latest_month = nonzero[-1] if nonzero else months[-1]
            chart_months = [m for m in months if m <= latest_month][-12:]
            sales_chart = [{"month": m, "orders": agg[m]["orders"], "currencies": sorted(agg[m]["currencies"])} for m in chart_months]
    except ERPError as exc:
        warnings.append(f"销售月报暂不可用：{exc.message}")

    # ---------------- 品类库存货值构成（真实 inventory × products） ----------------
    cat_share: list[dict] = []
    try:
        products = ds.product_map()
        inv = ds.load_inventory()
        cat_val: dict[str, float] = {}
        for it in inv:
            sku = (it.get("sku") or "").strip()
            p = products.get(sku)
            if not p:
                continue
            cat = (p.get("category") or "未分类").split("/")[0].strip() or "未分类"
            cat_val[cat] = cat_val.get(cat, 0.0) + _i(it.get("quantity")) * _f(p.get("cost"))
        total = sum(cat_val.values()) or 1.0
        cat_share = sorted([{"category": k, "value": round(v, 2), "share": round(v / total * 100, 1)} for k, v in cat_val.items()], key=lambda x: -x["value"])[:8]
    except ERPError as exc:
        warnings.append(f"品类库存构成暂不可用：{exc.message}")

    # ---------------- 最近一次选品调研 / 验收 ----------------
    last_research = None
    try:
        runs = pipeline.list_runs(1)
        if runs:
            last_research = runs[0]
    except Exception:  # noqa: BLE001
        pass
    with db() as conn:
        last_acc = _last_acceptance(conn)

    kpis = {
        "sku_count": _i(cards.get("sku_count")), "inventory_qty": _i(cards.get("inventory_quantity")),
        "inventory_available": _i(cards.get("inventory_available")), "inventory_local_available": _i(cards.get("inventory_local_available")),
        "inventory_value": round(_f(cards.get("inventory_value_cny")), 2),
        "urgent_replenishment": _i(cards.get("urgent_replenishment")), "replen_urgent_skus": repl_urgent,
        "replen_suggested_skus": suggested_skus, "replen_suggested_qty": suggested_qty,
        "pending_purchase": _i(cards.get("pending_purchase")), "pending_sales": _i(cards.get("pending_sales")),
        "pending_approvals": _i(cards.get("pending_approvals")), "shipping_quantity": _i(cards.get("shipping_quantity")),
        "ap_count": len(ap), "ap_balance": ap_balance, "ap_unverified": ap_unverified, "ap_completed_balance_count": len(ap_completed_balance),
        "finance_attention": fin_brief.get("anomaly_count", ap_attention_count),
        "finance_high": fin_brief.get("high_count", 0),
        "dashboard_period": cards.get("period"), "dashboard_generated_at": dash.get("generated_at"),
        "sales_latest_month": latest_month,
        "acceptance": last_acc, "last_research": last_research,
        "forecast_7d": fc_brief.get("summary"),
        "data_latest_date": (fc_brief.get("window") or {}).get("date_to") if fc_brief else None,
    }

    urgent_repl_rows = [r for r in repl if classify_urgency(r.get("urgency")) == "urgent"]
    urgent_repl_rows.sort(key=lambda r: -_i(r.get("suggested_qty")))
    # 去重（同一 SKU 可能因带空格/多条建议重复出现，展示时按去空格后的 SKU 去重）
    _seen_skus: set[str] = set()
    _dedup = []
    for r in urgent_repl_rows:
        k = str(r.get("sku") or "").strip()
        if k in _seen_skus:
            continue
        _seen_skus.add(k)
        _dedup.append(r)
    urgent_repl_rows = _dedup
    alerts: list[dict] = []
    for a in (dash.get("alerts") or [])[:3]:
        alerts.append({"type": "inventory", "level": "medium", "route": "supply-chain",
                       "title": f"库存告警 · {a.get('warehouse_name') or ''} {a.get('sku') or ''}".strip(),
                       "detail": f"现有 {a.get('quantity')} 件，可用 {a.get('available')} 件" + (f"，批次 {a.get('batch_no')}" if a.get("batch_no") else "")})
    for r in urgent_repl_rows[:3]:
        alerts.append({"type": "inventory", "level": "high", "route": "supply-chain",
                       "title": f"紧急补货 · {r.get('sku')}",
                       "detail": f"紧急度「{r.get('urgency')}」，日均销量 {_f(r.get('daily_sales')):.1f}，ERP 建议补货 {_i(r.get('suggested_qty'))} 件，状态：{r.get('status_text') or '—'}"})
    for t in (fin_brief.get("types") or [])[:3]:
        alerts.append({"type": "finance", "level": "high" if ("作废" in t["label"] or "驳回" in t["label"]) else "medium", "route": "finance",
                       "title": f"财务对账 · {t['label']} {t['count']} 项",
                       "detail": f"涉及金额合计 ¥{_f(t['amount_abs']):,.2f}，建议进入财务对账查看明细与处理建议"})
    if ap_unverified:
        alerts.append({"type": "finance", "level": "low", "route": "finance",
                       "title": f"应付账款：{ap_unverified} 笔凭证为 legacy_unverified",
                       "detail": "缺少 due/paid/balance 明细的应付记录，建议在 ERP 中补充核对"})
    if last_acc and not last_acc.get("all_passed"):
        alerts.append({"type": "quality", "level": "high", "route": "acceptance",
                       "title": "客服验收存在未通过项", "detail": f"通过 {last_acc.get('lora_passed')}/{last_acc.get('lora_total')}"})

    agent_status = {
        "customer_service": {"headline": (f"{last_acc['lora_passed']}/{last_acc['lora_total']} 验收通过" if last_acc else "等待首次验收"),
                             "detail": ("18 条真实数据用例 + 通用能力探针" if last_acc else "可前往「验收测试」运行 18 条用例"), "tone": "success" if last_acc and last_acc.get("all_passed") else "info"},
        "supply_chain": {"headline": f"ERP 补货建议 {len(repl)} 条 · 看板紧急 {kpis['urgent_replenishment']}",
                         "detail": f"紧急分组（含 P1 等）{repl_urgent} 条 · 库存 {kpis['inventory_qty']:,} 件 / 可用 {kpis['inventory_available']:,} 件",
                         "tone": "danger" if repl_urgent else "success"},
        "selection": ({"headline": f"最近：{last_research.get('keyword', '')} · {last_research.get('total_score', '—')} 分 {last_research.get('grade') or ''}",
                       "detail": f"{last_research.get('status')} · 置信度 {last_research.get('data_confidence') or '—'}", "tone": "success"}
                      if last_research else {"headline": "尚未执行调研", "detail": "进入选品分析，输入关键词与 ERP SKU 启动九步调研", "tone": "info"}),
        "finance": {"headline": f"对账异常/关注 {fin_brief.get('anomaly_count', 0)} 项（高 {fin_brief.get('high_count', 0)}）",
                    "detail": f"应付余额 ¥{fin_brief.get('ap_balance', ap_balance):,.0f} · 未验证凭证 {fin_brief.get('ap_unverified', ap_unverified)} 笔",
                    "tone": "warning" if fin_brief.get("anomaly_count") else "success"},
        "advertising": {"headline": f"全量 ROAS {ad_brief.get('metrics', {}).get('ROAS', {}).get('value', '—')} · 花费 {ad_brief.get('metrics', {}).get('广告花费', {}).get('value', '—')}",
                        "detail": f"ACOS {ad_brief.get('metrics', {}).get('整体 ACOS', {}).get('value', '—')} · 归因销售 {ad_brief.get('metrics', {}).get('广告销售额', {}).get('value', '—')}", "tone": "info"},
        "forecast": {"headline": (f"未来 7 天预计日均 {fc_brief['summary']['avg_daily']:.1f} 单（{fc_brief['summary']['trend']}）" if fc_brief else "预测数据暂不可用"),
                     "detail": (f"回测准确度 {fc_brief['summary']['accuracy']}% · 置信度 {fc_brief['summary']['confidence']}" if fc_brief else ""), "tone": "info"},
    }

    return {
        "generated_at": config.now().strftime("%Y-%m-%d %H:%M:%S"),
        "data_source": "ERP OpenAPI（真实数据 · 只读）",
        "erp": {"base_url": config.ERP["base_url"], "user": me.get("name") or me.get("username"), "role_name": me.get("role_name"),
                "tenant_id": me.get("tenant_id"), "cache": ds.cache_info()},
        "dashboard_period": cards.get("period"),
        "kpis": kpis, "alerts": alerts, "agents": AGENT_META, "agent_status": agent_status,
        "sales_monthly": sales_chart, "category_inventory": cat_share,
        "ads_brief": ad_brief, "forecast_brief": fc_brief, "supply_brief": {"group_counts": group_counts, "urgent_skus": repl_urgent,
                                                                             "suggested_skus": suggested_skus, "suggested_qty": suggested_qty},
        "finance_brief": fin_brief,
        "warnings": warnings,
    }
