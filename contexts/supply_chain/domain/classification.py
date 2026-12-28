# -*- coding: utf-8 -*-
"""供应链领域规则：紧急度分类与库存健康度判定（纯函数，不依赖基础设施）。"""
from __future__ import annotations

from typing import Any

URGENT_WORDS = {"最急", "紧急", "急", "P0", "P1", "HIGH", "high", "高"}
WATCH_WORDS = {"P2", "一般", "中等", "关注"}
HEALTHY_WORDS = {"正常", "充足"}
GROUP_META = {
    "urgent": {"label": "紧急", "tone": "danger", "priority": 4},
    "watch": {"label": "关注", "tone": "warning", "priority": 3},
    "healthy": {"label": "充足", "tone": "success", "priority": 2},
    "other": {"label": "未分级", "tone": "neutral", "priority": 1},
}
STOCK_META = {
    "stockout_risk": {"label": "断货风险", "tone": "danger", "priority": 5},
    "low": {"label": "库存偏低", "tone": "warning", "priority": 4},
    "healthy": {"label": "健康", "tone": "success", "priority": 3},
    "high": {"label": "库存偏高", "tone": "neutral", "priority": 2},
    "nodata": {"label": "无销量数据", "tone": "neutral", "priority": 1},
}
DONE_SHIPMENT = {"已接收", "已签收", "部分签收", "已取消"}


def classify_urgency(u: Any) -> str:
    s = str(u or "").strip()
    if not s:
        return "other"
    if s in URGENT_WORDS:
        return "urgent"
    if s in WATCH_WORDS:
        return "watch"
    if s in HEALTHY_WORDS:
        return "healthy"
    return "other"


def urgency_rank(u: Any) -> int:
    return GROUP_META[classify_urgency(u)]["priority"]


def stock_health(daily_sales: float, coverage, lead_days, safety_days) -> str:
    if not daily_sales or coverage is None:
        return "nodata"
    lead = lead_days or 0
    safety = safety_days or 0
    if coverage < lead:
        return "stockout_risk"
    if coverage < lead + safety:
        return "low"
    if coverage > max(120, (lead + safety) * 4):
        return "high"
    return "healthy"
