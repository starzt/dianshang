# -*- coding: utf-8 -*-
"""供应链计划上下文接口层：Agent 适配器（清单与动作契约）。"""
from __future__ import annotations

from typing import Any

from contracts.agent import AgentResult, BaseAgent
from contexts.supply_chain.application.service import SupplyChainService


class SupplyChainAgent(BaseAgent):
    id = "supply_chain"
    name = "供应链计划 Agent"
    role = "补货决策 · 供应商选择 · 采购审批与执行"
    tagline = "确定性补货 · 控制面审批 · 动作账本 · ERP 只读"
    description = "基于 ERP 实时库存、销量、在途与报价，按确定性公式计算补货数量、过滤并评分供应商、生成采购草稿经控制面审批与检查点恢复；所有写动作只生成草稿与打桩回执，不修改 ERP 数据。"
    icon = "supply"
    entry_action = "inventory_overview"
    actions = {
        "inventory_overview": {"label": "库存总览", "description": "SKU 库存健康、可用/锁定/次品、覆盖天数与 ERP 补货紧急度", "params": {"q": "可选，SKU/名称关键字"}},
        "replenishment_plan": {"label": "补货计划", "description": "ERP 补货建议 + MOQ 校验 + 独立口径复核 + 预计采购金额", "params": {"group": "可选 urgent/watch/healthy/other"}},
        "logistics_coordination": {"label": "物流协同", "description": "货件状态与超期 ETA、调拨单、采购单待到货与待审批"},
        "plan_replenishment": {"label": "补货数量计算", "description": "按 V1.2 确定性公式计算净缺口/建议量并检测停止条件（FR-019~023）",
                               "params": {"sku": "SKU", "idempotency_key": "幂等键", "as_of": "观察日", "budget_cny": "预算上限"}},
        "select_supplier": {"label": "供应商评分", "description": "合规过滤 + 价格/交期/质量/MOQ 加权评分（FR-024~026）", "params": {"sku": "可选 SKU"}},
        "run_pipeline": {"label": "端到端供应链运行", "description": "补货→采购→审批→ERP 打桩→到货跟踪并落检查点（FR-034）"},
        "approve_order": {"label": "审批采购单", "description": "按状态机批准/驳回并恢复续跑（FR-032/035）", "params": {"run_id": "运行 ID", "actor": "审批人", "action": "approve|reject"}},
        "pending_approvals": {"label": "待审批采购单", "description": "列出停在 PENDING_APPROVAL 的采购草稿，供审批人批准/驳回（FR-029/032/035）", "params": {}},
        "purchase_orders": {"label": "采购单列表", "description": "列出供应链计划生成的采购单及审批/回执状态", "params": {"status": "可选，按状态筛选", "q": "可选，采购单号/回执号/SKU/供应商关键字"}},
        "purchase_order_detail": {"label": "采购单详情", "description": "查看单张采购单完整详情（审批流转、ERP 回执、到货跟踪、补货计算与供应商理由）", "params": {"po_id": "采购单号 / 回执号 / 幂等键"}},
        "resume_run": {"label": "恢复运行", "description": "审批通过后从检查点恢复（仅 planner/admin，FR-036）"},
        "audit_ledger": {"label": "动作账本看板", "description": "多维过滤与聚合统计（FR-040）"},
        "policy_versions": {"label": "策略版本", "description": "查看策略版本与阈值（FR-039）"},
        "explain": {"label": "自然语言解释", "description": "只解释确定性结果，不改变数字或结论（FR-041）"},
    }

    def __init__(self) -> None:
        # 生产/API 通过 Agent 实例启用检查点/审批/账本持久化
        self._service = SupplyChainService(persist=True)

    def handle(self, action: str, payload: dict[str, Any], session_id: str | None) -> AgentResult:
        return self._service.handle(action, payload, session_id)
