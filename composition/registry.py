# -*- coding: utf-8 -*-
"""Agent 注册中心：统一装载、调度与清单输出。"""
from __future__ import annotations

from typing import Any

from contracts.agent import AgentError, AgentResult, BaseAgent
from shared.infrastructure import access_control

_AGENTS: dict[str, BaseAgent] = {}
_LOADED = False


def _load() -> None:
    global _LOADED
    if _LOADED:
        return
    from contexts.advertising.interface.agent import AdvertisingAgent
    from contexts.customer_service.interface.agent import CustomerServiceAgent
    from contexts.finance.interface.agent import FinanceAgent
    from contexts.selection.interface.agent import SelectionAgent
    from contexts.supply_chain.interface.agent import SupplyChainAgent

    for cls in (CustomerServiceAgent, SupplyChainAgent, SelectionAgent, FinanceAgent, AdvertisingAgent):
        agent = cls()
        _AGENTS[agent.id] = agent
    _LOADED = True


def get_agent(agent_id: str) -> BaseAgent:
    _load()
    agent = _AGENTS.get(agent_id)
    if not agent:
        raise AgentError("UNKNOWN_AGENT", f"未知 Agent：{agent_id}，可用：{', '.join(_AGENTS)}", 404)
    return agent


def list_agents() -> list[dict[str, Any]]:
    _load()
    return [a.manifest() for a in _AGENTS.values()]


def dispatch(agent_id: str, action: str, payload: dict[str, Any] | None = None, session_id: str | None = None,
             role: str | None = None, approver_identity: str | None = None,
             identity: access_control.Identity | None = None) -> AgentResult:
    """统一调度：解析无登录身份 → 动作权限校验 → 审批身份注入 → 调用 Agent。"""
    try:
        ident = identity or access_control.resolve_identity(role, approver_identity)
    except access_control.UnknownRole as exc:
        raise AgentError("INVALID_ROLE", str(exc), 400) from exc
    try:
        access_control.authorize_action(ident, agent_id, action)
    except access_control.AccessDenied as exc:
        raise AgentError("FORBIDDEN", str(exc), 403) from exc
    data = dict(payload or {})
    if agent_id == "supply_chain":
        # 服务端身份注入：防止客户端 payload 自报更高角色绕过域层 RBAC
        data["role"] = ident.role
        if action == "approve_order" and ident.role == "approver":
            data["actor"] = ident.approval_actor or data.get("actor")
            data["approver_identity"] = ident.approver_identity
        elif action == "approve_order" and ident.is_admin:
            # 管理员可显式提供审批人身份；未提供时以 admin 身份审批（域层按管理员覆盖处理多级审批）
            data["actor"] = data.get("actor") or "admin"
    if agent_id == "advertising" and action == "approve_experiment" and ident.role == "approver":
        data["approver_identity"] = ident.approver_identity
        data["approver_label"] = ident.approver_label
    if agent_id == "customer_service":
        # FR-080/§15.1.5：知识检索角色由服务端身份决定，忽略客户端 JSON 中的 role 提权参数
        server_role = "admin" if ident.role == "admin" else ("teacher" if ident.role in ("safety_compliance", "maintainer") else "student")
        data["_server_role"] = server_role
    agent = get_agent(agent_id)
    result = agent.run(action, data, session_id)
    result.meta.update({"role": ident.role, "role_label": ident.label})
    if ident.approver_identity:
        result.meta["approver_identity"] = ident.approver_identity
        result.meta["approver_label"] = ident.approver_label
    return result
