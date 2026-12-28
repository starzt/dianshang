# -*- coding: utf-8 -*-
"""运行期可配置项（管理员 / 维护人员）：校验、持久化到 data/runtime_config.json 并热更新 config。

安全边界（§12.1）：API Key 只从环境变量读取，本模块只读展示是否已配置与来源，不接受写入。
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from shared.infrastructure import config

RUNTIME_PATH = config.DATA_DIR / "runtime_config.json"

# 每个配置项：目标字典、字段、类型、范围/选项、是否允许维护人员修改
SETTINGS: dict[str, dict[str, Any]] = {
    "profit_target_margin": {"target": "RESEARCH", "field": "profit_target_margin", "type": "float", "min": 0.01, "max": 0.95,
                             "label": "目标净利率（0–1 小数）", "maintainer": False, "step": 0.01},
    "profit_price_usd": {"target": "RESEARCH", "field": "profit_price_usd", "type": "float", "min": 0.01, "max": 100000,
                         "label": "默认售价（USD）", "maintainer": False, "step": 0.01},
    "profit_cost_usd": {"target": "RESEARCH", "field": "profit_cost_usd", "type": "float", "min": 0.01, "max": 100000,
                        "label": "默认成本（USD）", "maintainer": False, "step": 0.01},
    "profit_weight_kg": {"target": "RESEARCH", "field": "profit_weight_kg", "type": "float", "min": 0.01, "max": 100,
                         "label": "默认重量（kg）", "maintainer": False, "step": 0.05},
    "tool_cache_hours": {"target": "RESEARCH", "field": "tool_cache_hours", "type": "float", "min": 0.1, "max": 72,
                         "label": "工具结果缓存（小时）", "maintainer": True, "step": 0.5},
    "default_marketplace": {"target": "RESEARCH", "field": "default_marketplace", "type": "enum",
                            "options": ["US", "UK", "DE", "JP", "CA"], "label": "默认站点", "maintainer": False},
    "default_currency": {"target": "RESEARCH", "field": "default_currency", "type": "enum",
                         "options": ["USD", "CNY", "GBP", "EUR", "JPY"], "label": "默认币种", "maintainer": False},
    "default_timeframe": {"target": "RESEARCH", "field": "default_timeframe", "type": "enum",
                          "options": ["3m", "6m", "12m", "5y"], "label": "默认趋势时间范围", "maintainer": False},
    "crawler_timeout": {"target": "CRAWLER", "field": "timeout", "type": "float", "min": 1, "max": 120,
                        "label": "Amazon 请求超时（秒）", "maintainer": True, "step": 1},
    "crawler_max_retries": {"target": "CRAWLER", "field": "max_retries", "type": "int", "min": 0, "max": 5,
                            "label": "Amazon 重试次数", "maintainer": True, "step": 1},
    "crawler_delay": {"target": "CRAWLER", "field": "delay", "type": "float", "min": 0, "max": 10,
                      "label": "Amazon 请求间隔（秒）", "maintainer": True, "step": 0.1},
    "trends_timeout": {"target": "CRAWLER", "field": "trends_timeout", "type": "float", "min": 1, "max": 120,
                       "label": "Google Trends 超时（秒）", "maintainer": True, "step": 1},
    "trends_cache_hours": {"target": "CRAWLER", "field": "trends_cache_hours", "type": "float", "min": 0.5, "max": 168,
                           "label": "Trends 成功缓存（小时）", "maintainer": True, "step": 0.5},
    "trends_proxy": {"target": "CRAWLER", "field": "trends_proxy", "type": "str", "max_len": 200,
                     "label": "Trends 代理（空=自动系统代理）", "maintainer": True},
    "llm_model": {"target": "LLM", "field": "model", "type": "str", "min_len": 1, "max_len": 80,
                  "label": "大模型名称", "maintainer": True},
    "default_policy_version": {"target": "PLATFORM", "field": "default_policy_version", "type": "enum",
                               "options": ["v1", "v2"], "label": "默认策略版本", "maintainer": True},
}
FORBIDDEN_KEY_WORDS = ("api_key", "apikey", "secret", "password", "token")


class RuntimeConfigError(ValueError):
    pass


def _coerce(key: str, value: Any) -> Any:
    spec = SETTINGS.get(key)
    if not spec:
        low = key.lower()
        if any(w in low for w in FORBIDDEN_KEY_WORDS):
            raise RuntimeConfigError(f"敏感字段 {key} 不可写入：API Key 仅从环境变量加载（§12.1），页面只读展示")
        raise RuntimeConfigError(f"不支持的配置项：{key}")
    typ = spec["type"]
    try:
        if typ == "float":
            v = float(value)
            if not (spec["min"] <= v <= spec["max"]):
                raise ValueError
            return round(v, 4)
        if typ == "int":
            v = int(float(value))
            if not (spec["min"] <= v <= spec["max"]):
                raise ValueError
            return v
        if typ == "enum":
            v = str(value).strip()
            if v not in spec["options"]:
                raise ValueError
            return v
        v = str(value if value is not None else "").strip()
        lo = spec.get("min_len", 0)
        hi = spec.get("max_len", 200)
        if not (lo <= len(v) <= hi):
            raise ValueError
        return v
    except (TypeError, ValueError):
        raise RuntimeConfigError(f"配置项 {key}（{spec['label']}）取值非法：{value!r}") from None


def _apply_one(key: str, value: Any) -> None:
    spec = SETTINGS[key]
    target = {"RESEARCH": config.RESEARCH, "CRAWLER": config.CRAWLER, "LLM": config.LLM_CONFIG,
              "PLATFORM": config.PLATFORM}[spec["target"]]
    target[spec["field"]] = value


def _read_file() -> dict[str, Any]:
    if not RUNTIME_PATH.exists():
        return {}
    try:
        raw = json.loads(RUNTIME_PATH.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def load_and_apply() -> dict[str, Any]:
    """启动时加载已保存的运行期覆盖项（逐项校验，非法值忽略）。"""
    applied: dict[str, Any] = {}
    for key, value in _read_file().items():
        if key not in SETTINGS:
            continue
        try:
            v = _coerce(key, value)
            _apply_one(key, v)
            applied[key] = v
        except RuntimeConfigError:
            continue
    return applied


def update(patch: dict[str, Any], role: str = "admin") -> dict[str, Any]:
    """校验并应用一批配置；维护人员只允许 SETTINGS.maintainer=True 的项。"""
    if not isinstance(patch, dict) or not patch:
        raise RuntimeConfigError("请提供要更新的配置项")
    cleaned: dict[str, Any] = {}
    for key, value in patch.items():
        spec = SETTINGS.get(key)
        if role != "admin":
            if not spec or not spec.get("maintainer"):
                raise RuntimeConfigError(f"维护人员不可修改配置项：{key}")
        cleaned[key] = _coerce(key, value)
    for key, value in cleaned.items():
        _apply_one(key, value)
    merged = _read_file()
    merged.update(cleaned)
    try:
        RUNTIME_PATH.parent.mkdir(parents=True, exist_ok=True)
        RUNTIME_PATH.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        raise RuntimeConfigError(f"配置保存失败：{exc}") from exc
    return {"updated": cleaned, "runtime_file": str(RUNTIME_PATH)}


def current(key: str) -> Any:
    spec = SETTINGS[key]
    target = {"RESEARCH": config.RESEARCH, "CRAWLER": config.CRAWLER, "LLM": config.LLM_CONFIG,
              "PLATFORM": config.PLATFORM}[spec["target"]]
    return target.get(spec["field"])


def _api_key_status() -> dict[str, Any]:
    source = None
    if (os.environ.get("LLM_API_KEY") or "").strip():
        source = "LLM_API_KEY"
    elif (os.environ.get("DEEPSEEK_API_KEY") or "").strip():
        source = "DEEPSEEK_API_KEY"
    elif (os.environ.get("QWEN_API_KEY") or "").strip():
        source = "QWEN_API_KEY"
    elif (os.environ.get("ANTHROPIC_API_KEY") or "").strip():
        source = "ANTHROPIC_API_KEY"
    return {"configured": bool(source), "source": source, "value": "***" if source else None,
            "writable": False, "note": "按 §12.1 API Key 仅从环境变量加载，不写入代码、日志或运行期配置文件"}


def snapshot() -> dict[str, Any]:
    """当前生效配置（安全字段，不含密钥原文）。"""
    settings = {}
    for key, spec in SETTINGS.items():
        item = {"value": current(key), "label": spec["label"], "type": spec["type"],
                "maintainer": bool(spec.get("maintainer")), "target": spec["target"]}
        for k in ("min", "max", "step", "options", "max_len", "min_len"):
            if k in spec:
                item[k] = spec[k]
        settings[key] = item
    return {"settings": settings, "api_key": _api_key_status(),
            "llm": {"enabled": config.llm_enabled(), "provider": config.LLM_CONFIG.get("provider"),
                    "model": config.LLM_CONFIG.get("model")},
            "runtime_file": str(RUNTIME_PATH), "runtime_exists": RUNTIME_PATH.exists(),
            "role_matrix": {"admin": "可修改全部安全配置项；API Key 只读",
                            "maintainer": "可修改爬虫 / Trends / 模型 / 工具缓存 / 默认策略版本并执行维护操作"}}
