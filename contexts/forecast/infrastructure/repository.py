# -*- coding: utf-8 -*-
"""销量预测上下文基础设施：ERP 订单窗口只读仓储适配器。"""
from __future__ import annotations

from shared.infrastructure import datasets as _ds


def recent_window(force: bool = False):
    return _ds.recent_window(force=force)


def load_orders_window(date_from: str, date_to: str, force: bool = False):
    return _ds.load_orders_window(date_from, date_to, force=force)


def product_map(force: bool = False):
    return _ds.product_map(force=force)


def cache_info(force: bool = False):
    return _ds.cache_info(force=force)


__all__ = ["recent_window", "load_orders_window", "product_map", "cache_info"]
