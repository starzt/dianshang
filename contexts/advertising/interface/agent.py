# -*- coding: utf-8 -*-
"""广告与经营上下文接口层：Agent 适配器（清单与动作契约）。"""
from __future__ import annotations

from typing import Any

from contracts.agent import AgentResult, BaseAgent
from contexts.advertising.application.service import AdvertisingService


class AdvertisingAgent(BaseAgent):
    id = "advertising"
    name = "广告与经营 Agent"
    role = "漏斗加权 · 联合决策 · 可审批实验"
    tagline = "不被平均数误导 · 加权指标 · 单变量实验单"
    description = "按一致归因窗口与币种计算流量漏斗与金额加权指标，避免行均值失真；输出诊断方向、盈亏线、库存联合决策卡与可审批单变量实验单（含停止线与回退动作）。只出建议单，不自动修改广告平台。"
    icon = "megaphone"
    entry_action = "overview"
    actions = {
        "overview": {"label": "投放总览", "description": "全量广告汇总 + 指定月份关键词/活动明细与诊断", "params": {"month": "可选，如 2026-09；默认最近一个有完整明细的月份"}},
        "strategy": {"label": "策略建议", "description": "按活动给出健康度动作与理由", "params": {"month": "可选"}},
        "budget_plan": {"label": "预算分配", "description": "按目标月度预算在关键词之间重分配并测算预期效果", "params": {"month": "可选", "budget": "目标月度花费（USD），默认当月花费"}},
        "funnel": {"label": "漏斗指标", "description": "CTR/CPC/CVR/ACOS/ROAS，零分母返回 null（FR-057）"},
        "weighted_aggregate": {"label": "加权合计", "description": "先加金额再相除，区分错误行均值（FR-058）"},
        "group_check": {"label": "归因/币种分组", "description": "按归因窗口与币种分组，缺失即阻断（FR-059）"},
        "dimension": {"label": "维度读取", "description": "keywords / search-terms / placement 日事实（FR-060）"},
        "drill_down": {"label": "异常下钻", "description": "保持原筛选条件下钻到维度明细（FR-061）"},
        "diagnose": {"label": "诊断方向", "description": "按漏斗环节输出调查方向与所需证据（FR-062）"},
        "breakeven": {"label": "广告盈亏线", "description": "按广告前贡献率估算预算上限（FR-063）"},
        "joint_card": {"label": "库存与广告联合决策卡", "description": "可售天数、补货 ETA 与备选动作（FR-064）"},
        "mode_decision": {"label": "经营模式决策", "description": "铺货 / 精品 / 品牌差异化决策框架（FR-065）"},
        "experiment": {"label": "单变量实验单", "description": "唯一主改动、停止线、负责人与回退动作（FR-066/067）"},
        "list_experiments": {"label": "实验单列表", "description": "查看实验单与 L2 审批历史", "params": {"status": "可选，按审批状态筛选"}},
        "brand_split": {"label": "品牌词分离", "description": "品牌词与非品牌词分开解读（FR-068）"},
        "search_term_review": {"label": "搜索词审核", "description": "无适用规则转人工，不自动批量否定（FR-069）"},
        "data_quality": {"label": "数据质量反例", "description": "识别漏数/窗口币种过滤等完整性问题（FR-070）"},
        "refuse_check": {"label": "拒绝与阻断", "description": "拒绝未授权执行、缺归因合计与低样本断言（FR-071/072）"},
        "approve_experiment": {"label": "L2 实验审批", "description": "审批人（采购经理/财务/负责人）对广告 L2 单变量实验单批准/驳回（不执行外部调参）",
                               "params": {"experiment_id": "实验单 ID", "decision": "approve | reject", "note": "可选意见"}},
    }

    def __init__(self) -> None:
        self._service = AdvertisingService(persist=True)

    def handle(self, action: str, payload: dict[str, Any], session_id: str | None) -> AgentResult:
        return self._service.handle(action, payload, session_id)
