# -*- coding: utf-8 -*-
"""真实数据服务层：对 ERP OpenAPI 的分页拉取做聚合缓存，供各 Agent 与看板复用。

所有数据均来自 ERP 接口（只读）；本模块不生成任何模拟业务数据。
"""
from __future__ import annotations

import json

import threading
import time
from datetime import date, datetime, timedelta
from typing import Any

from shared.infrastructure import config
from shared.infrastructure.erp import ERPClient, ERPError, get_client

_MEMO: dict[str, tuple[float, Any]] = {}
_MEMO_TTL = 90.0
_LOCK = threading.RLock()


def clear_memo() -> None:
    with _LOCK:
        _MEMO.clear()


def _memo(key: str, force: bool, loader):
    if not force:
        with _LOCK:
            hit = _MEMO.get(key)
            if hit and hit[0] > time.time():
                return hit[1]
    val = loader()
    with _LOCK:
        _MEMO[key] = (time.time() + _MEMO_TTL, val)
    return val


def _f(v: Any, default: float = 0.0) -> float:
    try:
        if v is None or v == "":
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def _i(v: Any, default: int = 0) -> int:
    try:
        if v is None or v == "":
            return default
        return int(float(v))
    except (TypeError, ValueError):
        return default


def client() -> ERPClient:
    return get_client()


# --------------------------------------------------------------------------
# 主数据
# --------------------------------------------------------------------------
def load_products(force: bool = False) -> list[dict]:
    return _memo("products", force, lambda: client().paged("/api/v1/products", ttl=21600, force=force)["items"])


def product_map(force: bool = False) -> dict[str, dict]:
    return _memo("product_map", force, lambda: {p["sku"]: p for p in load_products(force)})


def load_suppliers(force: bool = False) -> list[dict]:
    return _memo("suppliers", force, lambda: client().paged("/api/v1/suppliers", ttl=21600, force=force)["items"])


def load_quotes(force: bool = False) -> list[dict]:
    return _memo("quotes", force, lambda: client().paged("/api/v1/supplier-quotes", ttl=21600, force=force)["items"])


# --------------------------------------------------------------------------
# 库存 / 补货
# --------------------------------------------------------------------------
def load_inventory(force: bool = False) -> list[dict]:
    """全量库存（1382 条，与 ERP dashboard 的 inventory_quantity 对齐），并用分口径查询标注 local/fba/overseas。

    说明：inventory_scope 三个口径的并集只覆盖 1313 条，其余 69 条（约 1.1 万件）未归入三口径，
    为保证合计与 ERP 仪表盘一致，这里以未加 scope 的全量结果为准，未归类的行标记为 other。
    """
    def _load():
        scope_by_id: dict = {}
        for scope in ("local", "fba", "overseas"):
            res = client().paged("/api/v1/inventory", {"inventory_scope": scope}, ttl=900, force=force)
            for it in res["items"]:
                if it.get("id") is not None:
                    scope_by_id[it["id"]] = scope
        full = client().paged("/api/v1/inventory", ttl=900, force=force)
        out: list[dict] = []
        for it in full["items"]:
            row = dict(it)
            row["_scope"] = scope_by_id.get(it.get("id"), "other")
            out.append(row)
        return out
    return _memo("inventory", force, _load)


def load_balances(force: bool = False) -> list[dict]:
    return _memo("balances", force, lambda: client().paged("/api/v1/stock/balances", ttl=900, force=force)["items"])


def load_transfers(force: bool = False) -> list[dict]:
    return _memo("transfers", force, lambda: client().paged("/api/v1/stock/transfers", ttl=900, force=force)["items"])


def load_aging(force: bool = False) -> dict:
    def _load():
        res = client().paged("/api/v1/inventory-aging", ttl=1800, force=force)
        meta = client().get("/api/v1/inventory-aging", {"limit": 1}, ttl=1800, force=force)
        return {"items": res["items"], "summary": meta.get("summary") or [], "as_of": meta.get("as_of"),
                "total": res["total"], "quantity": meta.get("quantity"), "available": meta.get("available")}
    return _memo("aging", force, _load)


def load_replenishment(force: bool = False) -> list[dict]:
    return _memo("replenishment", force, lambda: client().paged("/api/v1/replenishment", ttl=900, force=force)["items"])


# --------------------------------------------------------------------------
# 物流 / 采购 / 审批
# --------------------------------------------------------------------------
def load_shipments(force: bool = False) -> list[dict]:
    return _memo("shipments", force, lambda: client().paged("/api/v1/shipments", ttl=900, force=force)["items"])


def load_purchase_orders(force: bool = False) -> list[dict]:
    return _memo("po", force, lambda: client().paged("/api/v1/purchase-orders", ttl=900, force=force)["items"])


def load_approvals(force: bool = False) -> list[dict]:
    return _memo("approvals", force, lambda: client().paged("/api/v1/approvals", ttl=900, force=force)["items"])


# --------------------------------------------------------------------------
# 财务
# --------------------------------------------------------------------------
def load_ap(force: bool = False) -> list[dict]:
    return _memo("ap", force, lambda: client().paged("/api/v1/accounts-payable", ttl=1800, force=force)["items"])


def load_ar_cny(force: bool = False) -> dict:
    return _memo("ar_cny", force, lambda: client().paged("/api/v1/accounts-receivable", {"currency": "CNY"},
                                                         ttl=1800, force=force))


def load_ar_sample(n: int = 300, force: bool = False) -> dict:
    return _memo(f"ar_sample_{n}", force, lambda: client().paged("/api/v1/accounts-receivable", {"currency": "USD"},
                                                                 max_items=n, ttl=1800, force=force))


def load_invoices(force: bool = False) -> list[dict]:
    return _memo("invoices", force, lambda: client().paged("/api/v1/commercial-invoices", ttl=1800, force=force)["items"])


def load_exchange_rates(force: bool = False) -> dict:
    return _memo("fx", force, lambda: client().get("/api/v1/exchange-rates", {"limit": 100}, ttl=21600, force=force))


def load_exchange_history_sample(n: int = 100, force: bool = False) -> dict:
    return _memo(f"fx_hist_{n}", force, lambda: client().paged("/api/v1/exchange-rates/history", max_items=n,
                                                               ttl=21600, force=force))


# --------------------------------------------------------------------------
# 销售 / 广告
# --------------------------------------------------------------------------
def parse_sales_rows(rows: list) -> list[dict]:
    """sales-report 的 summary.rows: [期间(可含 · 币种), 订单数, 净销售额, 店铺]。"""
    out = []
    for r in rows or []:
        if not isinstance(r, (list, tuple)) or len(r) < 3:
            continue
        period_raw = str(r[0])
        period, currency = period_raw, ""
        if " · " in period_raw:
            period, currency = period_raw.split(" · ", 1)
        out.append({
            "period": period.strip(), "currency": currency.strip(), "orders": _i(r[1]),
            "net_sales_raw": str(r[2]), "net_sales": _f(str(r[2]).replace(",", "")),
            "stores": str(r[3]) if len(r) > 3 else "",
        })
    return out


def load_sales_monthly(months: int = 12, force: bool = False) -> dict:
    def _load():
        end = datetime.now().date()
        start = (end - timedelta(days=31 * months + 5)).replace(day=1)
        res = client().get("/api/v1/sales-report", {"kind": "sales", "granularity": "month",
                                                    "date_from": start.isoformat(), "date_to": end.isoformat()},
                           ttl=21600, force=force)
        rows = parse_sales_rows((res.get("summary") or {}).get("rows") or [])
        return {"metrics": res.get("metrics") or [], "rows": rows, "source_count": res.get("source_count", 0),
                "date_from": start.isoformat(), "date_to": end.isoformat()}
    return _memo(f"sales_monthly_{months}", force, _load)


def load_sales_daily(date_from: str, date_to: str, sku: str | None = None, force: bool = False) -> dict:
    def _load():
        params = {"kind": "sales", "granularity": "day", "date_from": date_from, "date_to": date_to}
        if sku:
            params["sku"] = sku
        res = client().get("/api/v1/sales-report", params, ttl=21600, force=force)
        rows = parse_sales_rows((res.get("summary") or {}).get("rows") or [])
        return {"metrics": res.get("metrics") or [], "rows": rows, "source_count": res.get("source_count", 0)}
    return _memo(f"sales_daily_{date_from}_{date_to}_{sku or 'ALL'}", force, _load)


def load_orders_window(date_from: str, date_to: str, force: bool = False, max_items: int | None = None) -> dict:
    """按日期窗口分页拉取销售订单（用于近期真实销量/趋势计算）。"""
    key = f"orders_{date_from}_{date_to}_{max_items}"
    return _memo(key, force,
                 lambda: client().paged("/api/v1/sales-orders", {"date_from": date_from, "date_to": date_to},
                                        max_items=max_items, ttl=1800, force=force))


def load_sales_orders_for_sku(sku: str, date_from: str, date_to: str, max_items: int = 2000,
                              force: bool = False) -> dict:
    """按 SKU + 日期窗口读取销售订单（含 economics 经济快照），仅保留 item_list 精确包含该 SKU 的订单。"""
    sku_norm = str(sku or "").strip()
    key = f"orders_sku_{sku_norm}_{date_from}_{date_to}_{max_items}"
    res = _memo(key, force, lambda: client().paged(
        "/api/v1/sales-orders", {"q": sku_norm, "date_from": date_from, "date_to": date_to},
        max_items=max_items, ttl=1800, force=force))
    items = [o for o in (res.get("items") or [])
             if any(str(i.get("sku") or "").strip().casefold() == sku_norm.casefold()
                    for i in (o.get("item_list") or []))]
    out = dict(res)
    out["items"] = items
    out["sku"] = sku_norm
    out["matched_total"] = len(items)
    out["source_total"] = res.get("total", len(res.get("items") or []))
    return out


def find_exchange_history_for_order(order_sn: str | None = None, order_id: int | str | None = None,
                                    force: bool = False) -> dict | None:
    """按 order_sn / order_id 查询该订单保存的历史汇率（不使用未来/当前汇率替代）。"""
    params: dict[str, Any] = {"limit": 5}
    if order_sn:
        params["order_sn"] = str(order_sn).strip()
    if order_id not in (None, ""):
        params["order_id"] = str(order_id)
    if len(params) == 1:
        return None
    key = f"fx_hist_order_{params.get('order_sn', '')}_{params.get('order_id', '')}"
    res = _memo(key, force, lambda: client().get("/api/v1/exchange-rates/history", params, ttl=21600, force=force))
    items = res.get("items") or []
    return items[0] if items else None


def recent_window(force: bool = False) -> tuple[str, str, str]:
    """返回最近两个有数据月份的窗口 (date_from, date_to, latest_month)。"""
    def _load():
        sm = load_sales_monthly(6, force=force)
        by_month: dict[str, int] = {}
        for r in sm["rows"]:
            p = r["period"][:7]
            if len(p) == 7 and p[4] == "-":
                by_month[p] = by_month.get(p, 0) + r["orders"]
        months = sorted([m for m, n in by_month.items() if n > 0])
        if not months:
            end = datetime.now().date()
            return ((end - timedelta(days=60)).isoformat(), end.isoformat(), end.strftime("%Y-%m"))
        latest = months[-1]
        y, m = int(latest[:4]), int(latest[5:7])
        # 取最近两个连续（或相邻）有数据月份，窗口 = 前一月起 ~ 最新月最后一天
        prev = f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"
        start_month = prev if prev in months else latest
        sy, smn = int(start_month[:4]), int(start_month[5:7])
        start = date(sy, smn, 1)
        if m == 12:
            end = date(y + 1, 1, 1) - timedelta(days=1)
        else:
            end = date(y, m + 1, 1) - timedelta(days=1)
        return (start.isoformat(), end.isoformat(), latest)
    return _memo("recent_window", force, _load)


def load_ad_report(force: bool = False) -> dict:
    return _memo("ad_report", force, lambda: client().get("/api/v1/ad-report", ttl=1800, force=force))


def load_ad_traffic(month: str, force: bool = False, dimension: str = "keywords",
                    filters: dict | None = None) -> dict:
    dim = str(dimension or "keywords").strip() or "keywords"
    flt = {str(k): v for k, v in (filters or {}).items() if v not in (None, "")}
    key = f"ad_traffic_{month}" if dim == "keywords" and not flt else         f"ad_traffic_{month}_{dim}_{json.dumps(flt, ensure_ascii=False, sort_keys=True)}"

    def _load():
        y, m = int(month[:4]), int(month[5:7])
        start_date = date(y, m, 1)
        end_date = (date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)) - timedelta(days=1)
        params = {"date_from": start_date.isoformat(), "date_to": end_date.isoformat(), "dimension": dim}
        params.update(flt)
        res = client().paged("/api/v1/ad-traffic", params, ttl=1800, force=force)
        return {"items": res["items"], "total": res["total"], "complete": res["complete"],
                "month": month, "date_from": start_date.isoformat(), "date_to": end_date.isoformat(),
                "dimension": dim, "filters": flt}
    data = dict(_memo(key, force, _load))
    # 对缓存/新取结果统一补齐维度元数据（不改写 ERP 原始字段）
    items = []
    for idx, it in enumerate(data.get("items") or []):
        row = dict(it) if isinstance(it, dict) else {"value": it}
        row.setdefault("dimension", dim)
        grp = row.get("group") if isinstance(row.get("group"), dict) else {}
        for k in ("business_date", "store_id", "sku", "keyword_text", "search_term", "placement", "match_type"):
            if row.get(k) is None and grp.get(k) is not None:
                row[k] = grp.get(k)
        if dim == "keywords" and row.get("keyword_text") is None and grp.get("keyword_text") is not None:
            row["keyword_text"] = grp.get("keyword_text")
        row.setdefault("fact_id", f"{dim}-{row.get('campaign_id')}-{idx}")
        row.setdefault("lookback_date", row.get("business_date") or data.get("date_from"))
        items.append(row)
    data["items"] = items
    data["missing_contract_fields"] = [f for f in ("business_date", "store_id", "sku")
                                       if items and all(it.get(f) in (None, "") for it in items)]
    data.setdefault("dimension", dim)
    data.setdefault("filters", flt)
    return data

def ad_months(force: bool = False) -> list[str]:
    """从 ad-report 的 summary 行中提取最近有数据的月份（倒序）。"""
    rep = load_ad_report(force=force)
    months: set[str] = set()
    for r in ((rep.get("summary") or {}).get("rows") or []):
        p = str(r[0])[:7]
        if len(p) == 7 and p[4] == "-":
            months.add(p)
    return sorted(months, reverse=True)


# --------------------------------------------------------------------------
# 看板 / 系统
# --------------------------------------------------------------------------
def load_dashboard(force: bool = False) -> dict:
    return _memo("dashboard", force, lambda: client().get("/api/v1/dashboard", ttl=120, force=force))


def load_me(force: bool = False) -> dict:
    return _memo("me", force, lambda: client().me(force=force))


def cache_info(force: bool = False) -> dict:
    try:
        c = client()
        return {"erp": c.cache_summary(), "token_cached": bool(c._token), "base_url": c.base_url}
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}


# --------------------------------------------------------------------------
# 订单 / 售后单点查询（客服使用）
# --------------------------------------------------------------------------
def find_order(order_sn: str, force: bool = False) -> dict | None:
    sn = (order_sn or "").strip()
    if not sn:
        return None
    res = client().get("/api/v1/sales-orders", {"q": sn, "limit": 20}, ttl=600, force=force)
    for it in res.get("items") or []:
        if str(it.get("order_sn", "")).upper() == sn.upper():
            return it
    return None


def order_by_id(order_id: int | str) -> dict | None:
    res = client().get("/api/v1/sales-orders", {"ids": str(order_id), "limit": 5}, ttl=600)
    items = res.get("items") or []
    return items[0] if items else None


def returns_for_order(order_id: int | str) -> list[dict]:
    res = client().get("/api/v1/sales-returns", {"order_id": str(order_id), "limit": 20}, ttl=600)
    return res.get("items") or []


def returns_by_state(state: str, limit: int = 100) -> dict:
    return client().get("/api/v1/sales-returns", {"state": state, "limit": limit}, ttl=600)


def find_shipment_by_tracking(tracking_no: str) -> dict | None:
    res = client().get("/api/v1/shipments", {"q": tracking_no, "limit": 10}, ttl=600)
    for it in res.get("items") or []:
        if str(it.get("tracking_no") or "").upper() == tracking_no.upper():
            return it
    return None


def ar_rows_for_order(order_sn: str) -> list[dict]:
    res = client().get("/api/v1/accounts-receivable", {"order_sn": order_sn, "limit": 50}, ttl=900)
    return res.get("items") or []


def ar_for_order(order_sn: str) -> dict | None:
    rows = ar_rows_for_order(order_sn)
    return rows[0] if rows else None


def ap_for_order(order_sn: str) -> dict | None:
    res = client().get("/api/v1/accounts-payable", {"order_sn": order_sn, "limit": 5}, ttl=900)
    items = res.get("items") or []
    return items[0] if items else None


def order_by_sn_for_po(order_sn: str) -> dict | None:
    res = client().get("/api/v1/purchase-orders", {"q": order_sn, "limit": 10}, ttl=900)
    for it in res.get("items") or []:
        if str(it.get("order_sn", "")).upper() == order_sn.upper():
            return it
    return None
