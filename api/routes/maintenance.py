# -*- coding: utf-8 -*-
"""维护人员路由（§5 维护人员）：系统运行状态、清缓存、策略版本与爬虫/模型维护。"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from api.routes.access import require_capability
from composition.registry import list_agents
from contracts.agent import AgentError
from shared import __version__
from shared.infrastructure import access_control, runtime_config
from shared.infrastructure import config, datasets as ds
from shared.infrastructure.database import db, row
from shared.infrastructure.erp import get_client


def _dir_stats(p: Path, pattern: str = "*") -> dict[str, Any]:
    files = [f for f in p.glob(pattern) if f.is_file()] if p.exists() else []
    return {"count": len(files), "bytes": sum(f.stat().st_size for f in files)}


def _file_stats(p: Path) -> dict[str, Any]:
    return {"exists": p.exists(), "bytes": p.stat().st_size if p.exists() else 0}


def status_payload(role: str | None, approver_identity: str | None) -> dict[str, Any]:
    ident = require_capability(role, approver_identity, access_control.SYSTEM_MAINTAIN)
    from contexts.selection.application import tools as selection_tools
    from contexts.selection.infrastructure import trends as selection_trends
    from contexts.supply_chain.domain import control as supply_control

    agents = []
    for a in list_agents():
        acts = a.get("actions") or []
        names = [x.get("name") for x in acts] if isinstance(acts, list) else list(acts.keys())
        agents.append({"id": a.get("id"), "name": a.get("name"), "role": a.get("role"), "actions": names})
    with db() as conn:
        chat_n = row(conn, "SELECT COUNT(*) AS n FROM chat_messages")["n"]
        research_n = row(conn, "SELECT COUNT(*) AS n FROM research_runs")["n"]
        acc_n = row(conn, "SELECT COUNT(*) AS n FROM acceptance_runs")["n"]
    try:
        erp_cache = _dir_stats(config.CACHE_DIR / "erp", "*.json")
    except OSError:
        erp_cache = {"count": 0, "bytes": 0}
    return {
        "ok": True, "identity": ident.to_dict(), "version": __version__, "server_time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "agents": agents,
        "caches": {"erp": erp_cache, "crawler": _dir_stats(config.CACHE_DIR / "crawler", "*.json"),
                   "research_cache": _dir_stats(config.CACHE_DIR / "research", "*.json"),
                   "research_tools": _dir_stats(config.CACHE_DIR / "research" / "tools", "*.json"),
                   "state_db": _file_stats(config.STATE_DB_PATH),
                   "output_research_md": _dir_stats(config.OUTPUT_DIR / "research", "*.md")},
        "state_counts": {"chat_messages": chat_n, "research_runs": research_n, "acceptance_runs": acc_n},
        "llm": {"enabled": config.llm_enabled(), "provider": config.LLM_CONFIG.get("provider"),
                "model": config.LLM_CONFIG.get("model")},
        "crawler": {"amazon_enabled": config.CRAWLER.get("amazon_enabled"),
                    "trends_enabled": config.CRAWLER.get("trends_enabled"),
                    "timeout": config.CRAWLER.get("timeout"), "max_retries": config.CRAWLER.get("max_retries"),
                    "delay": config.CRAWLER.get("delay"), "trends_timeout": config.CRAWLER.get("trends_timeout"),
                    "trends_cache_hours": config.CRAWLER.get("trends_cache_hours"),
                    "trends_proxy": config.CRAWLER.get("trends_proxy") or "",
                    "trends_resolved_proxy": selection_trends._resolve_proxy(),
                    "tool_cache_hours": config.RESEARCH.get("tool_cache_hours")},
        "policy_versions": {"active_default": runtime_config.current("default_policy_version"),
                            "versions": supply_control.POLICY_VERSIONS},
        "runtime_config": runtime_config.snapshot(),
    }


def actions_payload(body: dict[str, Any], role: str | None, approver_identity: str | None) -> dict[str, Any]:
    ident = require_capability(role, approver_identity, access_control.SYSTEM_MAINTAIN)
    action = str(body.get("action") or "").strip()
    if action == "clear_crawler_cache":
        from contexts.selection.application import tools as selection_tools
        from contexts.selection.infrastructure import amazon as amz_mod, trends as tr_mod

        removed = {"amazon": amz_mod.clear_cache(), "trends": tr_mod.clear_cache(), "tools": selection_tools.clear_cache()}
        return {"ok": True, "identity": ident.to_dict(), "action": action, "removed": removed,
                "message": "爬虫与选品工具缓存已清理"}
    if action == "clear_erp_cache":
        n = get_client().invalidate()
        ds.clear_memo()
        return {"ok": True, "identity": ident.to_dict(), "action": action, "removed": {"erp": n},
                "message": "ERP 响应缓存已清理，下次请求重新获取真实数据（只读）"}
    if action == "refresh_all_cache":
        from contexts.selection.application import tools as selection_tools
        from contexts.selection.infrastructure import amazon as amz_mod, trends as tr_mod

        n = get_client().invalidate()
        ds.clear_memo()
        removed = {"erp": n, "amazon": amz_mod.clear_cache(), "trends": tr_mod.clear_cache(), "tools": selection_tools.clear_cache()}
        return {"ok": True, "identity": ident.to_dict(), "action": action, "removed": removed,
                "message": "ERP / 爬虫 / 工具缓存已清理"}
    if action == "set_policy_version":
        version = str(body.get("version") or "").strip()
        try:
            res = runtime_config.update({"default_policy_version": version}, role=ident.role)
        except runtime_config.RuntimeConfigError as exc:
            raise AgentError("INVALID_PAYLOAD", str(exc), 400) from exc
        return {"ok": True, "identity": ident.to_dict(), "action": action, "updated": res["updated"],
                "message": f"默认策略版本已切换为 {version}"}
    if action == "set_config":
        patch = body.get("settings")
        if not isinstance(patch, dict) or not patch:
            raise AgentError("INVALID_PAYLOAD", "settings 不能为空", 400)
        try:
            res = runtime_config.update(patch, role=ident.role)
        except runtime_config.RuntimeConfigError as exc:
            raise AgentError("INVALID_PAYLOAD", str(exc), 400) from exc
        return {"ok": True, "identity": ident.to_dict(), "action": action, "updated": res["updated"],
                "message": "维护配置已更新"}
    if action == "reload_runtime_config":
        applied = runtime_config.load_and_apply()
        return {"ok": True, "identity": ident.to_dict(), "action": action, "applied": applied,
                "message": "已重新加载运行期配置文件"}
    if action == "list_tools":
        return {"ok": True, "identity": ident.to_dict(), "action": action, "agents": list_agents()}
    raise AgentError("INVALID_PAYLOAD", f"不支持的维护动作：{action}", 400)
