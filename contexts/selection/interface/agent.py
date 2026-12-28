# -*- coding: utf-8 -*-
"""选品调研上下文接口层：Agent 适配器（清单与动作契约）。"""
from __future__ import annotations

from typing import Any

from contracts.agent import AgentResult, BaseAgent
from contexts.selection.application.service import SelectionService


class SelectionAgent(BaseAgent):
    id = "selection"
    name = "选品调研 Agent"
    role = "问答式九步选品调研"
    tagline = "提问即调研 · 意图路由 · 市场 · 趋势 · 竞品 · 利润 · 供应商 · 综合评分"
    description = "V1.2 选品调研 Agent：意图识别与路由（完整调研 / 单工具查询 / 通用问答）、九步调研流程、结构化 Markdown 报告与五维加权评分；支持缺信息追问、参数微调重跑与基于报告的回答。外部数据来自 Amazon / Google Trends（失败即如实降级），成本、报价、汇率来自 ERP 真实数据。"
    icon = "compass"
    entry_action = "ask"
    actions = {
        "ask": {"label": "问答调研", "description": "输入自然语言问题，识别意图并路由到完整九步调研 / 单工具查询 / 通用问答",
                "params": {"message": "如：帮我调研针织半身裙在美国站的机会，SKU SKT-BK-M，售价 36.99 美元"}},
        "intent": {"label": "意图识别", "description": "仅分类意图并提取关键词、站点与附加参数（FR-001）",
                   "params": {"message": "用户输入"}},
        "tool": {"label": "单工具查询", "description": "执行单个选品分析工具并返回结构化结果（FR-002 / ACC-008）",
                 "params": {"intent": "market_overview|trend|competitor|profit|keyword|review|supplier|category|score", "keyword": "关键词", "marketplace": "US"}},
        "report": {"label": "Markdown 报告", "description": "按 run_id 输出含来源/证据/置信度/更新时间的结构化报告（FR-013）",
                   "params": {"run_id": "可选，默认最近一次调研"}},
        "research": {"label": "启动选品调研", "description": "显式参数执行九步流程，返回各阶段结果、综合评分与建议",
                     "params": {"keyword": "关键词", "marketplace": "US/UK/DE/JP/CA", "sku": "可选 ERP SKU", "price_usd": "售价 USD", "cost_cny": "采购成本 CNY（默认取 ERP 商品成本）", "weight_kg": "重量", "moq": "起订量（可选）", "trial_qty": "试销数量", "extra_freight_cny": "头程运费（可选）"}},
        "history": {"label": "调研历史", "description": "最近 12 次调研摘要"},
        "get_run": {"label": "读取报告", "description": "按 run_id 读取某次调研完整报告", "params": {"run_id": "如 RS20261224xxxx"}},
        "options": {"label": "演示示例", "description": "默认示例提问（真实 ERP SKU/类目/报价）与参数说明"},
        "progress": {"label": "调研阶段进度", "description": "按 progress_id 查询九步流程实时阶段状态（运行中/完成/失败/跳过，FR-017）",
                     "params": {"progress_id": "ask/research 传入的进度标识"}},
    }

    def __init__(self) -> None:
        self._service = SelectionService()

    def handle(self, action: str, payload: dict[str, Any], session_id: str | None) -> AgentResult:
        return self._service.handle(action, payload, session_id)
