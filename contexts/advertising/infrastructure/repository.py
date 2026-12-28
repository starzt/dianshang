# -*- coding: utf-8 -*-
"""广告与经营上下文基础设施：ERP ad-report / ad-traffic 只读仓储适配器。"""
from __future__ import annotations

from shared.infrastructure import datasets as _ds


def load_ad_report(force: bool = False):
    return _ds.load_ad_report(force=force)


def load_ad_traffic(month: str, force: bool = False, dimension: str = "keywords",
                    filters: dict | None = None):
    return _ds.load_ad_traffic(month, force=force, dimension=dimension, filters=filters)


def cache_info(force: bool = False):
    return _ds.cache_info(force=force)


def product_brands() -> list[str]:
    """从 ERP 商品资料提取可用品牌词（排除无品牌/演示占位），供品牌词分离自动使用。"""
    brands: set[str] = set()
    ignore = {"无品牌", "DEMO", "TEACHING", "P3-VERIFY", "NONE", "N/A", "-"}
    for p in _ds.load_products():
        b = str(p.get("brand") or "").strip()
        if b and b.upper() not in ignore and len(b) >= 2:
            brands.add(b)
    return sorted(brands)


def load_inventory(force: bool = False) -> list[dict]:
    return _ds.load_inventory(force=force)


def load_replenishment(force: bool = False) -> list[dict]:
    return _ds.load_replenishment(force=force)


def load_shipments(force: bool = False) -> list[dict]:
    return _ds.load_shipments(force=force)


__all__ = ["load_ad_report", "load_ad_traffic", "cache_info", "product_brands", "load_inventory",
           "load_replenishment", "load_shipments"]
