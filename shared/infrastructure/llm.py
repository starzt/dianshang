# -*- coding: utf-8 -*-
"""可选大模型客户端（OpenAI 兼容 /chat/completions），仅用标准库。

配置来源（见 config._resolve_llm_config）：
- 显式 LLM_BASE_URL + LLM_API_KEY；或
- 系统环境 DEEPSEEK_API_KEY（DEEPSEEK_API_BASE）；或
- 系统环境 QWEN_API_KEY（DashScope 兼容模式）。
未配置时自动禁用，客服 Agent 使用离线规则引擎；任何模型输出都会经过业务护栏校验。
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

from shared.infrastructure import config


class LLMError(Exception):
    pass


def endpoint() -> str:
    base = (config.LLM_CONFIG.get("base_url") or "").strip().rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def chat(messages: list[dict], max_tokens: int = 400, temperature: float = 0.3, timeout: float | None = None) -> str:
    if not config.llm_enabled():
        raise LLMError("LLM 未配置")
    if config.LLM_CONFIG.get("provider") == "anthropic":
        return _chat_anthropic(messages, max_tokens, timeout)
    body = {
        "model": config.LLM_CONFIG["model"],
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "top_p": 0.9,
        "repetition_penalty": 1.08,
    }
    req = urllib.request.Request(
        endpoint(),
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {config.LLM_CONFIG['api_key']}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout or config.LLM_CONFIG["timeout"]) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")[:200]
        except Exception:  # noqa: BLE001
            pass
        raise LLMError(f"LLM 调用失败：HTTP {exc.code} {detail}".strip()) from exc
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise LLMError(f"LLM 调用失败：{exc}") from exc
    try:
        return (data["choices"][0]["message"]["content"] or "").strip()
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError("LLM 返回格式异常") from exc


def _chat_anthropic(messages: list[dict], max_tokens: int, timeout: float | None) -> str:
    """Anthropic /messages 协议（FR-018）。"""
    system = "\n".join(str(m.get("content") or "") for m in messages if m.get("role") == "system")
    turns = [{"role": m.get("role"), "content": str(m.get("content") or "")} for m in messages if m.get("role") != "system"]
    body = {"model": config.LLM_CONFIG["model"], "max_tokens": max_tokens, "messages": turns}
    if system:
        body["system"] = system
    url = (config.LLM_CONFIG["base_url"] or "").rstrip("/") + "/messages"
    req = urllib.request.Request(
        url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-api-key": config.LLM_CONFIG["api_key"],
                 "anthropic-version": "2023-06-01"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout or config.LLM_CONFIG["timeout"]) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")[:200]
        except Exception:  # noqa: BLE001
            pass
        raise LLMError(f"LLM 调用失败：HTTP {exc.code} {detail}".strip()) from exc
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise LLMError(f"LLM 调用失败：{exc}") from exc
    try:
        return "".join(str(b.get("text") or "") for b in data["content"] if b.get("type") == "text").strip()
    except (KeyError, TypeError) as exc:
        raise LLMError("LLM 返回格式异常") from exc


def status() -> dict:
    """返回大模型配置状态（不暴露 Key）。"""
    return {
        "enabled": config.llm_enabled(),
        "provider": config.LLM_CONFIG.get("provider"),
        "model": config.LLM_CONFIG["model"] if config.llm_enabled() else None,
        "base_url": config.LLM_CONFIG.get("base_url") if config.llm_enabled() else None,
        "timeout": config.LLM_CONFIG.get("timeout"),
        "mode": "llm+guardrail" if config.llm_enabled() else "rule-engine",
    }
