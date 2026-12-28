# -*- coding: utf-8 -*-
"""选品上下文基础设施：ERP 只读仓储适配器（商品 / 报价 / 供应商 / 汇率 / 缓存状态）。"""
from __future__ import annotations

from shared.infrastructure import datasets as _ds
from shared.infrastructure.erp import ERPError


def product_map(force: bool = False):
    return _ds.product_map(force=force)


def load_quotes(force: bool = False):
    return _ds.load_quotes(force=force)


def load_suppliers(force: bool = False):
    return _ds.load_suppliers(force=force)


def load_exchange_rates(force: bool = False):
    return _ds.load_exchange_rates(force=force)


def load_inventory(force: bool = False):
    return _ds.load_inventory(force=force)


def cache_info(force: bool = False):
    return _ds.cache_info(force=force)


__all__ = ["product_map", "load_quotes", "load_suppliers", "load_exchange_rates", "load_inventory", "cache_info", "ERPError"]
