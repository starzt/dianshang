# -*- coding: utf-8 -*-
"""客服上下文基础设施适配器：ERP 订单 / 退货单 / 商品只读访问（端口实现）。"""
from __future__ import annotations

from shared.infrastructure import datasets as ds
from shared.infrastructure.erp import ERPError


def find_order(order_sn: str):
    return ds.find_order(order_sn)


def returns_for_order(order_id):
    return ds.returns_for_order(order_id)


def product_map(force: bool = False):
    return ds.product_map(force=force)


def load_inventory(force: bool = False):
    return ds.load_inventory(force=force)


def cache_info(force: bool = False):
    return ds.cache_info(force=force)


__all__ = ["find_order", "returns_for_order", "product_map", "load_inventory", "cache_info", "ERPError"]
