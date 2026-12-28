# -*- coding: utf-8 -*-
"""广告与经营上下文基础设施：ERP ad-report / ad-traffic 只读仓储适配器。"""
from __future__ import annotations

from shared.infrastructure import datasets as _ds


def load_ad_report(force: bool = False):
    return _ds.load_ad_report(force=force)


def load_ad_traffic(month: str, force: bool = False):
    return _ds.load_ad_traffic(month, force=force)


def cache_info(force: bool = False):
    return _ds.cache_info(force=force)


__all__ = ["load_ad_report", "load_ad_traffic", "cache_info"]
