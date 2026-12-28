# -*- coding: utf-8 -*-
"""销量预测上下文接口层：Agent 适配器（清单与动作契约）。"""
from __future__ import annotations

from typing import Any

from contracts.agent import AgentResult, BaseAgent
from contexts.forecast.application.service import ForecastService


class ForecastAgent(BaseAgent):
    id = "forecast"
    name = "销量预测 Agent"
    role = "真实订单趋势预测"
    tagline = "ERP 真实订单 · 周内季节性 · 置信区间"
    description = "基于 ERP 销售订单（近两个月真实订单，剔除已取消），以日订单量为预测对象，采用周内季节性与阻尼线性趋势模型预测未来 7/14/30 天，并回测最近 14 天给出 MAPE / 准确度与置信度。"
    icon = "trend"
    entry_action = "forecast"
    actions = {
        "forecast": {"label": "销量预测", "description": "全店或指定 SKU 未来 7/14/30 天日订单量预测", "params": {"product_id": "ALL 或 SKU，如 SKT-BK-M", "horizon": "7 | 14 | 30"}},
    }

    def __init__(self) -> None:
        self._service = ForecastService()

    def handle(self, action: str, payload: dict[str, Any], session_id: str | None) -> AgentResult:
        return self._service.handle(action, payload, session_id)
