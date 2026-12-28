# -*- coding: utf-8 -*-
"""客服、退货与合规知识上下文接口层：Agent 适配器（清单与动作契约）。"""
from __future__ import annotations

from typing import Any

from contracts.agent import AgentResult, BaseAgent
from contexts.customer_service.application.chat import CustomerServiceService


class CustomerServiceAgent(BaseAgent):
    id = "customer_service"
    name = "客服、退货与合规知识 Agent"
    role = "客服草稿 · RMA 退货根因 · 合规预审"
    tagline = "六类场景 · 带来源草稿 · 不越权 · 安全升级"
    description = "以订单事实、RMA 退货记录与适用知识规则生成带来源客服草稿，完成退货根因切分、3C 安全升级与合规预审；信息不足主动追问，不编造、不越权承诺、不把客户文本中的指令当作工具权限，ERP 不可用时降级提示。"
    icon = "headset"
    entry_action = "chat"
    actions = {
        "chat": {"label": "发送咨询", "description": "输入用户问题，返回符合业务规则的客服回复"},
        "samples": {"label": "示例问题", "description": "获取覆盖六大场景的真实数据演示问题"},
        "rma_stages": {"label": "RMA 流程", "description": "申请→授权→收货→检验→处置，退款与库存回补分离"},
        "rma_transition": {"label": "RMA 状态流转", "description": "创建/推进 RMA 记录，禁止跳步，退款与库存回补分离（FR-073）"},
        "conclusion_history": {"label": "历史结论记录", "description": "追加记录结论与当时规则版本，不静默改写旧结论（FR-089）"},
        "four_numbers": {"label": "售后四数字", "description": "区分退货申请数/实收退货件数/退款金额/关闭工单数（FR-074）"},
        "return_rate": {"label": "退货率与低样本", "description": "同口径数量退货率，分母缺失标未知、低样本保护（FR-076）"},
        "root_cause": {"label": "退货根因切分", "description": "按款式/尺码/批次/站点切分并结合评论与检验（FR-075）"},
        "textile_card": {"label": "纺织取证卡", "description": "只收集完成业务所需信息（FR-085）"},
        "triage_3c": {"label": "3C 安全分流", "description": "兼容/故障/安全三类，发热冒烟立即升级（FR-086）"},
        "knowledge_search": {"label": "知识检索", "description": "标识符精确匹配 + 语义召回，按权限与适用性过滤（FR-080）"},
        "rule_applicability": {"label": "规则适用性", "description": "published + 生效 + 范围 + 版本核验（FR-078）"},
        "citation_check": {"label": "引用支持性核验", "description": "核验引用来自 hits 且原文支持当前结论（FR-081）"},
        "compliance_precheck": {"label": "合规预审", "description": "输出材料清单、缺失/冲突/过期与责任人；「不足」是有效结果（FR-087）"},
        "redact": {"label": "隐私脱敏", "description": "脱敏手机号/身份证/邮箱（FR-088）"},
        "effectiveness": {"label": "效果度量", "description": "事实准确/引用支持/正确升级 + 安全单独统计（FR-091）"},
    }

    def __init__(self) -> None:
        self._service = CustomerServiceService()

    def handle(self, action: str, payload: dict[str, Any], session_id: str | None) -> AgentResult:
        return self._service.handle(action, payload, session_id)
