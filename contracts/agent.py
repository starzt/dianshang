# -*- coding: utf-8 -*-
"""Agent 基类与统一输入 / 输出契约。

所有 Agent 均遵循：
    输入:  (action: str, payload: dict, session_id: str | None)
    输出:  AgentResult -> {ok, agent, action, request_id, elapsed_ms, summary, data, evidence, warnings, meta, error}
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from shared.common import guardrails


class AgentError(Exception):
    """业务 / 参数错误，由服务端统一转换为错误响应。"""

    def __init__(self, code: str, message: str, http_status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


@dataclass
class AgentResult:
    agent: str
    action: str
    ok: bool = True
    summary: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    evidence: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)
    error: dict[str, Any] | None = None
    request_id: str = ""
    elapsed_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "agent": self.agent,
            "action": self.action,
            "request_id": self.request_id,
            "elapsed_ms": self.elapsed_ms,
            "summary": self.summary,
            "data": self.data,
            "evidence": self.evidence,
            "warnings": self.warnings,
            "meta": self.meta,
            "error": self.error,
        }


class BaseAgent:
    id: str = ""
    name: str = ""
    role: str = ""
    tagline: str = ""
    description: str = ""
    icon: str = "agent"
    entry_action: str = ""
    # action -> {"label": str, "description": str, "public": bool}
    actions: dict[str, dict[str, Any]] = {}

    def manifest(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "role": self.role,
            "tagline": self.tagline,
            "description": self.description,
            "icon": self.icon,
            "entry_action": self.entry_action or next(iter(self.actions), ""),
            "actions": [
                {"name": k, "label": v.get("label", k), "description": v.get("description", ""), "public": v.get("public", True)}
                for k, v in self.actions.items()
            ],
        }

    # ------------------------------------------------------------------
    def run(self, action: str, payload: dict[str, Any] | None = None, session_id: str | None = None) -> AgentResult:
        action = (action or "").strip()
        if action not in self.actions:
            raise AgentError("UNKNOWN_ACTION", f"Agent[{self.id}] 不支持动作：{action or '(空)'}，支持：{', '.join(self.actions)}")
        if payload is None:
            payload = {}
        if not isinstance(payload, dict):
            raise AgentError("INVALID_PAYLOAD", "payload 必须是 JSON 对象")

        started = time.perf_counter()
        result = self.handle(action, payload, session_id)
        if not isinstance(result, AgentResult):
            raise AgentError("INTERNAL_ERROR", f"Agent[{self.id}] 返回了非法结果", 500)
        result.agent = self.id
        result.action = action
        result.request_id = uuid.uuid4().hex[:16]
        result.elapsed_ms = int((time.perf_counter() - started) * 1000)
        result.meta.setdefault("agent_name", self.name)
        result.meta.setdefault("engine", "rule")
        self._apply_guardrails(action, result)
        return result

    def handle(self, action: str, payload: dict[str, Any], session_id: str | None) -> AgentResult:
        raise NotImplementedError

    # ------------------------------------------------------------------
    def _apply_guardrails(self, action: str, result: AgentResult) -> None:
        """输出兜底：仅在存在需要文本护栏的动作（客服对话）时执行。"""
        if not result.meta.get("guardrail"):
            return
        reply = (result.data or {}).get("reply", "")
        violations = guardrails.check_reply(reply)
        result.meta["guardrail_violations"] = violations
        if not violations:
            return

        def _sync(text: str) -> None:
            result.data["reply"] = text
            if "draft_text" in result.data:
                result.data["draft_text"] = text
            if result.summary == reply:
                result.summary = text

        # 第一步：去除续写角色前缀 / 重复句后复检
        from shared.common.textutil import sanitize_text

        cleaned = sanitize_text(reply, 300)
        remaining = guardrails.check_reply(cleaned)
        if not remaining:
            _sync(cleaned)
            result.meta["guardrail_violations"] = []
            result.warnings.append("输出已自动清洗重复句与续写前缀")
            return
        # 第二步：违规无法通过清洗消除 → 使用安全兜底话术
        category = (result.data or {}).get("category", "general")
        fallback = guardrails.safe_fallback(category)
        _sync(fallback)
        result.meta["guardrail_violations"] = remaining
        result.meta["guardrail_blocked"] = True
        result.warnings.append("检测到越权/虚假执行/敏感信息风险，已拦截并改用安全话术")
