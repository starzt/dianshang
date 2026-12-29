# -*- coding: utf-8 -*-
"""利润与对账上下文基础设施：ERP 应付/应收/发票/汇率/订单只读仓储适配器。"""
from __future__ import annotations

from shared.infrastructure import datasets as _ds


def find_order(order_sn: str):
    return _ds.find_order(order_sn)


def returns_for_order(order_id):
    return _ds.returns_for_order(order_id)


def order_by_sn_for_po(order_sn: str):
    return _ds.order_by_sn_for_po(order_sn)


def ap_for_order(order_sn: str):
    return _ds.ap_for_order(order_sn)


def ar_for_order(order_sn: str):
    return _ds.ar_for_order(order_sn)


def ar_rows_for_order(order_sn: str):
    return _ds.ar_rows_for_order(order_sn)


def load_ap(force: bool = False):
    return _ds.load_ap(force=force)


def load_purchase_orders(force: bool = False):
    return _ds.load_purchase_orders(force=force)


def load_ar_cny(force: bool = False):
    return _ds.load_ar_cny(force=force)


def load_ar_sample(n: int = 300, force: bool = False):
    return _ds.load_ar_sample(n=n, force=force)


def load_invoices(force: bool = False):
    return _ds.load_invoices(force=force)


def load_exchange_rates(force: bool = False):
    return _ds.load_exchange_rates(force=force)


def load_exchange_history_sample(n: int = 100, force: bool = False):
    return _ds.load_exchange_history_sample(n=n, force=force)


def load_sales_monthly(months: int = 12, force: bool = False):
    return _ds.load_sales_monthly(months=months, force=force)


def load_orders_window(date_from: str, date_to: str, max_items: int | None = None):
    return _ds.load_orders_window(date_from, date_to, max_items=max_items)


def load_sales_orders_for_sku(sku: str, date_from: str, date_to: str, max_items: int = 2000):
    return _ds.load_sales_orders_for_sku(sku, date_from, date_to, max_items=max_items)


def find_exchange_history_for_order(order_sn: str | None = None, order_id=None):
    return _ds.find_exchange_history_for_order(order_sn, order_id)


def load_ad_traffic(month: str, dimension: str = "keywords"):
    return _ds.load_ad_traffic(month, dimension=dimension)


def parse_sales_rows(rows):
    return _ds.parse_sales_rows(rows)


def local_purchase_orders(limit: int = 200):
    """本地状态库中由供应链计划生成的采购单（非 ERP 数据，仅只读展示/单笔核对）。"""
    from shared.infrastructure import local_purchase_orders as _lpo
    return _lpo.list_orders(limit=limit)


def local_purchase_order(order_no: str):
    from shared.infrastructure import local_purchase_orders as _lpo
    return _lpo.get_order(order_no)


def load_sku_profit(sku: str, date_from: str, date_to: str):
    return client().get("/api/v1/sales-report", {
        "kind": "profit", "granularity": "month", "sku": sku,
        "date_from": date_from, "date_to": date_to,
    })


def recent_window(force: bool = False):
    return _ds.recent_window(force=force)


def client():
    return _ds.client()


def cache_info(force: bool = False):
    return _ds.cache_info(force=force)


__all__ = [name for name in dir() if not name.startswith("_")]
