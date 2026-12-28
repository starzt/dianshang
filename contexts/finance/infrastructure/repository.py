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


def load_orders_window(date_from: str, date_to: str):
    return _ds.load_orders_window(date_from, date_to)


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
