# -*- coding: utf-8 -*-
"""用户与角色（需求文档 §5 / §12.2）：角色目录、动作权限矩阵与无登录身份解析。

设计：
- 不做登录；前端顶部角色切换器选择角色（管理员/维护人员另有管理、维护面板）；
- 请求头 X-Role 携带角色 key，X-Approver-Identity 携带审批人子身份（仅 approver）；
- 所有角色可读（read / 查看），写与业务动作按角色授权，越权抛 AccessDenied（API 映射 403）；
- 审批人合并为一个角色，子身份：采购经理 / 财务 / 负责人，审批时作为 actor 参与审批链校验。
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

READ = "read"
SELECTION_USE = "selection.use"
SUPPLY_RUN = "supply_chain.run"
SUPPLY_RESUME = "supply_chain.resume"
SUPPLY_APPROVE = "supply_chain.approve"
FINANCE_REVIEW = "finance.review"
ADS_EXPERIMENT = "advertising.experiment"
ADS_APPROVE_L2 = "advertising.approve_l2"
CS_CHAT = "customer_service.chat"
CS_RMA = "customer_service.rma"
CS_SAFETY = "customer_service.safety"
CS_COMPLIANCE = "customer_service.compliance"
SYSTEM_ADMIN = "system.admin"
SYSTEM_MAINTAIN = "system.maintain"

CAPABILITY_LABELS = {
    READ: "只读查看（全部模块：页面、决策、审计、看板）",
    SELECTION_USE: "使用选品调研（完整调研 / 单工具查询 / 问答）",
    SUPPLY_RUN: "运行供应链计划（补货/采购/供应商/执行流程）",
    SUPPLY_RESUME: "审批通过后恢复供应链续跑",
    SUPPLY_APPROVE: "按审批链批准 / 驳回采购单（含广告 L2 动作）",
    FINANCE_REVIEW: "财务复核差异、认定原因、输出争议证据清单",
    ADS_EXPERIMENT: "设计广告单变量实验单（经审批后由外部执行）",
    ADS_APPROVE_L2: "广告 L2 高价值 / 高风险动作审批",
    CS_CHAT: "生成客服草稿（带来源、护栏与安全升级）",
    CS_RMA: "处理 RMA 退货、售后四数字、退货率与根因取证",
    CS_SAFETY: "3C 安全分流（发热冒烟等立即升级）",
    CS_COMPLIANCE: "合规适用性确认与合规预审",
    SYSTEM_ADMIN: "系统配置（模型、利润目标、缓存与爬虫参数；API Key 仅环境变量只读）",
    SYSTEM_MAINTAIN: "系统维护（清缓存、爬虫/模型/策略版本、监控运行）",
}

APPROVER_IDENTITIES = {
    "purchasing_manager": {"label": "采购经理", "actor": "采购经理"},
    "finance_approver": {"label": "财务", "actor": "财务"},
    "lead": {"label": "负责人", "actor": "负责人"},
}

ROLE_DEFINITIONS = [
    {"key": "seller_operator", "label": "卖家 / 运营", "module": "选品调研",
     "description": "使用系统完成选品调研业务操作", "needs": "输入关键词获取市场分析、选品建议",
     "permissions": [SELECTION_USE, READ]},
    {"key": "planner", "label": "计划员（planner）", "module": "供应链计划",
     "description": "运营 / 供应链计划人员，发起并推进端到端供应链", "needs": "运行补货 / 采购 / 执行全流程，审批通过后恢复续跑",
     "permissions": [SUPPLY_RUN, SUPPLY_RESUME, READ]},
    {"key": "buyer", "label": "采购员（buyer）", "module": "供应链计划",
     "description": "采购执行人员", "needs": "运行供应链流程，但不能恢复审批流程",
     "permissions": [SUPPLY_RUN, READ]},
    {"key": "viewer", "label": "查看者（viewer）", "module": "供应链计划",
     "description": "只读查看人员", "needs": "查看决策、审计与看板结果",
     "permissions": [READ]},
    {"key": "approver", "label": "审批人（采购经理 / 财务 / 负责人）", "module": "供应链计划 / 广告经营",
     "description": "管理决策人员", "needs": "对高价值 / 高风险动作（含广告 L2 动作）进行分级审批",
     "permissions": [SUPPLY_APPROVE, ADS_APPROVE_L2, READ], "approver_identities": APPROVER_IDENTITIES},
    {"key": "finance", "label": "财务（finance）", "module": "利润与对账",
     "description": "费用、结算、汇率与资金复核人员", "needs": "复核差异、认定原因、输出可提交的争议证据清单",
     "permissions": [FINANCE_REVIEW, READ]},
    {"key": "ads_operator", "label": "广告运营（ads operator）", "module": "广告与经营",
     "description": "广告投放与经营分析人员", "needs": "核算漏斗与加权指标、诊断、设计并执行经审批的实验",
     "permissions": [ADS_EXPERIMENT, READ]},
    {"key": "cs_agent", "label": "客服专员（cs_agent）", "module": "客服退货合规",
     "description": "售后与客诉处理人员", "needs": "生成客服草稿、处理 RMA、补充证据",
     "permissions": [CS_CHAT, CS_RMA, CS_SAFETY, READ]},
    {"key": "safety_compliance", "label": "产品安全 / 合规负责人（safety/compliance）", "module": "客服退货合规",
     "description": "安全升级与合规确认人员", "needs": "处理 3C 安全升级、确认合规适用性",
     "permissions": [CS_SAFETY, CS_COMPLIANCE, CS_RMA, READ]},
    {"key": "admin", "label": "管理员", "module": "平台通用",
     "description": "管理系统运行与配置", "needs": "配置 API Key、模型、利润目标、缓存参数等",
     "permissions": ["*"]},
    {"key": "maintainer", "label": "维护人员", "module": "平台通用",
     "description": "负责系统维护", "needs": "优化爬虫、扩展工具、升级模型、配置规则与策略版本、监控系统运行",
     "permissions": [SYSTEM_MAINTAIN, READ]},
]
ROLES = {r["key"]: r for r in ROLE_DEFINITIONS}

# 动作权限：所有未列出的写动作均拒绝；read 能力对所有角色开放
ACTION_PERMISSIONS: dict[tuple[str, str], str] = {
    # 客服、退货与合规知识
    ("customer_service", "chat"): CS_CHAT,
    ("customer_service", "samples"): READ,
    ("customer_service", "rma_stages"): READ,
    ("customer_service", "rma_transition"): CS_RMA,
    ("customer_service", "conclusion_history"): READ,
    ("customer_service", "four_numbers"): CS_RMA,
    ("customer_service", "return_rate"): CS_RMA,
    ("customer_service", "root_cause"): CS_RMA,
    ("customer_service", "textile_card"): CS_RMA,
    ("customer_service", "triage_3c"): CS_SAFETY,
    ("customer_service", "knowledge_search"): READ,
    ("customer_service", "rule_applicability"): READ,
    ("customer_service", "citation_check"): READ,
    ("customer_service", "compliance_precheck"): CS_COMPLIANCE,
    ("customer_service", "redact"): READ,
    ("customer_service", "effectiveness"): READ,
    # 选品调研
    ("selection", "ask"): SELECTION_USE,
    ("selection", "intent"): READ,
    ("selection", "tool"): SELECTION_USE,
    ("selection", "research"): SELECTION_USE,
    ("selection", "report"): READ,
    ("selection", "history"): READ,
    ("selection", "get_run"): READ,
    ("selection", "options"): READ,
    ("selection", "progress"): READ,
    # 供应链计划
    ("supply_chain", "inventory_overview"): READ,
    ("supply_chain", "replenishment_plan"): READ,
    ("supply_chain", "logistics_coordination"): READ,
    ("supply_chain", "plan_replenishment"): SUPPLY_RUN,
    ("supply_chain", "select_supplier"): SUPPLY_RUN,
    ("supply_chain", "run_pipeline"): SUPPLY_RUN,
    ("supply_chain", "approve_order"): SUPPLY_APPROVE,
    ("supply_chain", "pending_approvals"): READ,
    ("supply_chain", "purchase_orders"): READ,
    ("supply_chain", "purchase_order_detail"): READ,
    ("supply_chain", "resume_run"): SUPPLY_RESUME,
    ("supply_chain", "audit_ledger"): READ,
    ("supply_chain", "policy_versions"): READ,
    ("supply_chain", "explain"): READ,
    # 利润与对账
    ("finance", "reconcile"): READ,
    ("finance", "sku_performance"): READ,
    ("finance", "sku_profit_bridge"): READ,
    ("finance", "settlement_reconcile"): READ,
    ("finance", "order_check"): READ,
    ("finance", "profit_bridge"): READ,
    ("finance", "fx_convert"): READ,
    ("finance", "multi_sku_margin"): READ,
    ("finance", "sensitivity"): READ,
    ("finance", "match_reconcile"): READ,
    ("finance", "evidence_explain"): READ,
    ("finance", "calibers"): READ,
    ("finance", "refund_cost_reversal"): READ,
    ("finance", "month_end_refresh"): READ,
    ("finance", "review_confirm"): FINANCE_REVIEW,
    ("finance", "dispute_evidence"): FINANCE_REVIEW,
    # 广告与经营
    ("advertising", "overview"): READ,
    ("advertising", "strategy"): READ,
    ("advertising", "budget_plan"): READ,
    ("advertising", "funnel"): READ,
    ("advertising", "weighted_aggregate"): READ,
    ("advertising", "group_check"): READ,
    ("advertising", "dimension"): READ,
    ("advertising", "drill_down"): READ,
    ("advertising", "diagnose"): READ,
    ("advertising", "breakeven"): READ,
    ("advertising", "joint_card"): READ,
    ("advertising", "mode_decision"): READ,
    ("advertising", "experiment"): ADS_EXPERIMENT,
    ("advertising", "approve_experiment"): ADS_APPROVE_L2,
    ("advertising", "list_experiments"): READ,
    ("advertising", "brand_split"): READ,
    ("advertising", "search_term_review"): READ,
    ("advertising", "data_quality"): READ,
    ("advertising", "refuse_check"): READ,
}
AGENT_LABELS = {
    "customer_service": "客服、退货与合规知识", "selection": "选品调研", "supply_chain": "供应链计划",
    "finance": "利润与对账", "advertising": "广告与经营",
}


class AccessDenied(Exception):
    """越权访问（API 映射为 HTTP 403 FORBIDDEN）。"""

    def __init__(self, message: str, role: str | None = None, capability: str | None = None):
        super().__init__(message)
        self.message = message
        self.role = role
        self.capability = capability


class UnknownRole(ValueError):
    def __init__(self, role: str):
        self.role = role
        super().__init__(f"未知角色：{role}")


@dataclass(frozen=True)
class Identity:
    role: str
    label: str
    permissions: frozenset[str]
    approver_identity: str | None = None
    approver_label: str | None = None

    @property
    def is_admin(self) -> bool:
        return "*" in self.permissions

    @property
    def approval_actor(self) -> str | None:
        """审批链中使用的 actor 名称（采购经理 / 财务 / 负责人）。"""
        if not self.approver_identity:
            return None
        return APPROVER_IDENTITIES.get(self.approver_identity, {}).get("actor")

    def has(self, capability: str) -> bool:
        return self.is_admin or capability == READ or capability in self.permissions

    def to_dict(self) -> dict[str, Any]:
        return {"role": self.role, "label": self.label, "is_admin": self.is_admin,
                "approver_identity": self.approver_identity, "approver_label": self.approver_label,
                "permissions": sorted(self.permissions), "permission_labels": [CAPABILITY_LABELS.get(p, p) for p in sorted(self.permissions)]}


def default_role_key() -> str:
    key = (os.environ.get("DEFAULT_ROLE") or "admin").strip()
    return key if key in ROLES else "admin"


def resolve_identity(role: str | None = None, approver_identity: str | None = None) -> Identity:
    key = (role or "").strip() or default_role_key()
    if key not in ROLES:
        raise UnknownRole(key)
    r = ROLES[key]
    akey = None
    alabel = None
    if key == "approver":
        akey = (approver_identity or "").strip() or "purchasing_manager"
        if akey not in APPROVER_IDENTITIES:
            raise UnknownRole(f"审批人子身份 {akey}")
        alabel = APPROVER_IDENTITIES[akey]["label"]
    return Identity(role=key, label=r["label"], permissions=frozenset(r["permissions"]),
                    approver_identity=akey, approver_label=alabel)


def roles_allowing(capability: str) -> list[str]:
    if capability == READ:
        return [r["key"] for r in ROLE_DEFINITIONS]
    return [r["key"] for r in ROLE_DEFINITIONS if "*" in r["permissions"] or capability in r["permissions"]]


def permission_for(agent_id: str, action: str) -> str | None:
    return ACTION_PERMISSIONS.get((agent_id, action))


def require_capability(identity: Identity, capability: str) -> None:
    if not identity.has(capability):
        allowed = "、".join(ROLES[k]["label"] for k in roles_allowing(capability))
        raise AccessDenied(f"当前角色「{identity.label}」无权执行该操作（{CAPABILITY_LABELS.get(capability, capability)}）；需要角色：{allowed}",
                           role=identity.role, capability=capability)


def authorize_action(identity: Identity, agent_id: str, action: str) -> str:
    capability = permission_for(agent_id, action)
    if capability is None:
        if identity.is_admin:
            return "admin"
        raise AccessDenied(f"动作 {agent_id}.{action} 未配置角色权限，非管理员禁止执行", role=identity.role)
    if not identity.has(capability):
        allowed = "、".join(ROLES[k]["label"] for k in roles_allowing(capability))
        raise AccessDenied(
            f"当前角色「{identity.label}」无权执行 {AGENT_LABELS.get(agent_id, agent_id)} / {action}；需要角色：{allowed}",
            role=identity.role, capability=capability)
    return capability


def role_catalog() -> dict[str, Any]:
    """角色目录 + 权限矩阵 + 用户关系说明（§5.1 / §5.2），公开只读供前端展示。"""
    roles = []
    for r in ROLE_DEFINITIONS:
        item = dict(r)
        item["permission_labels"] = ["全部权限（含系统管理与维护）" if p == "*" else CAPABILITY_LABELS.get(p, p) for p in r["permissions"]]
        roles.append(item)
    actions = []
    for (agent, action), cap in ACTION_PERMISSIONS.items():
        actions.append({"agent": agent, "agent_label": AGENT_LABELS.get(agent, agent), "action": action,
                        "permission": cap, "permission_label": CAPABILITY_LABELS.get(cap, cap),
                        "roles": roles_allowing(cap)})
    flows = {
        "选品调研": ["用户输入（品类关键词 / 问题）", "系统识别意图", "路由（完整调研 / 单工具查询 / 通用问答）",
                     "数据查询（Amazon / Google Trends / 1688）", "分析处理", "生成结果（结构化报告）", "用户确认"],
        "供应链计划": ["用户输入（SKU + 观察日 + 幂等键）", "系统处理（确定性计算 + 评分 + 控制面路由）",
                       "数据查询（销量 / 库存 / 在途 / 规则 / 供应商）", "生成结果（补货建议 / 采购计划 / 采购订单 / 到货跟踪）", "用户确认（人工审批把关）"],
        "利润与对账": ["用户输入（订单 / 结算 / 汇率 / 观察日）", "先核口径 + 校验汇率（缺失即停）",
                       "数据查询（订单经济字段 / 结算明细 / 汇率）", "生成结果（利润桥 / 对账匹配 / 差异表）", "用户确认（财务核实后形成结论）"],
        "广告与经营": ["用户输入（维度 + 日期 + 店铺 + 活动 + 归因窗口）", "按币种与归因窗口分组 + 计算加权指标",
                       "数据查询（广告日事实 / 库存 / 利润约束）", "生成结果（诊断表 / 决策卡 / 实验单 + 停止条件）", "用户确认（审批后由外部执行，平台不自动调参）"],
        "客服、退货与合规知识": ["用户输入（订单 / 客诉 / 合规材料）", "读取订单事实 + RMA 状态 + 检索适用规则",
                                "引用核验 + 提示注入防护", "生成结果（带来源草稿 / 安全升级清单 / 合规预审）", "用户确认（可发送 / 需修改 / 转人工）"],
    }
    return {"default_role": default_role_key(), "roles": roles, "actions": actions,
            "capability_labels": CAPABILITY_LABELS, "approver_identities": APPROVER_IDENTITIES,
            "flows": flows,
            "note": "无需登录：角色由顶部切换器选择并随请求头 X-Role / X-Approver-Identity 发送；"
                    "所有角色全模块只读可见，动作按角色授权，越权返回 403。"}
