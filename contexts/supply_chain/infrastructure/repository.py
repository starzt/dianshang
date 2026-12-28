# -*- coding: utf-8 -*-
"""供应链计划上下文基础设施：ERP 只读仓储适配器。"""
from __future__ import annotations

from shared.infrastructure import datasets as _ds


def product_map(force: bool = False):
    return _ds.product_map(force=force)


def load_inventory(force: bool = False):
    return _ds.load_inventory(force=force)


def load_balances(force: bool = False):
    return _ds.load_balances(force=force)


def load_replenishment(force: bool = False):
    return _ds.load_replenishment(force=force)


def load_transfers(force: bool = False):
    return _ds.load_transfers(force=force)


def load_shipments(force: bool = False):
    return _ds.load_shipments(force=force)


def load_purchase_orders(force: bool = False):
    return _ds.load_purchase_orders(force=force)


def load_dashboard(force: bool = False):
    return _ds.load_dashboard(force=force)


def load_suppliers(force: bool = False):
    return _ds.load_suppliers(force=force)


def load_quotes(force: bool = False):
    return _ds.load_quotes(force=force)


def load_exchange_rates(force: bool = False):
    return _ds.load_exchange_rates(force=force)


def cache_info(force: bool = False):
    return _ds.cache_info(force=force)


__all__ = ["product_map", "load_inventory", "load_balances", "load_replenishment", "load_transfers",
           "load_shipments", "load_purchase_orders", "load_dashboard", "load_suppliers", "load_quotes",
           "load_exchange_rates", "cache_info"]
