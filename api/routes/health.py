# -*- coding: utf-8 -*-
"""健康检查路由（ERP 连通性、LLM 状态、缓存与状态库计数）。"""
from __future__ import annotations

import time
from typing import Any

from shared.infrastructure import config, datasets as ds
from shared.infrastructure.database import db, row
from shared.infrastructure.erp import ERPError, get_client


def health_payload(version: str) -> dict[str, Any]:
    erp_ok, erp_detail = False, None
    erp_health, me = {}, {}
    try:
        client = get_client()
        erp_health = client.get("/api/health", ttl=15)
        erp_ok = (erp_health.get("status") == "ok")
        me = ds.load_me()
    except ERPError as exc:
        erp_detail = exc.message[:160]
    except Exception as exc:  # noqa: BLE001
        erp_detail = f"{type(exc).__name__}: {str(exc)[:120]}"
    with db() as conn:
        msgs = row(conn, "SELECT COUNT(*) AS n FROM chat_messages")["n"]
        runs = row(conn, "SELECT COUNT(*) AS n FROM research_runs")["n"]
    llm_status = {}
    try:
        from shared.infrastructure import llm as llm_mod
        st = llm_mod.status()
        llm_status = {"ok": True if not st.get("enabled") else bool(st.get("base_url")), "enabled": st.get("enabled"),
                      "provider": st.get("provider"), "model": st.get("model")}
    except Exception as exc:  # noqa: BLE001
        llm_status = {"ok": False, "error": type(exc).__name__}
    crawler_status = {
        "amazon_enabled": bool(config.CRAWLER.get("amazon_enabled", True)),
        "trends_enabled": bool(config.CRAWLER.get("trends_enabled", True)),
        "supplier_enabled": bool(config.CRAWLER.get("supplier_enabled", True)),
        "timeout": config.CRAWLER.get("timeout"),
        "trends_timeout": config.CRAWLER.get("trends_timeout"),
    }
    tool_status = {
        "selection_tools": ["market_overview", "trend", "category", "competitor", "review", "keyword", "profit", "supplier", "score"],
        "supplier_platforms": {"alibaba": bool(config.CRAWLER.get("supplier_alibaba_enabled", True)),
                               "1688": bool(config.CRAWLER.get("supplier_1688_enabled", True))},
    }
    return {
        "ok": True, "status": "ok" if erp_ok else "degraded", "version": version, "service": "电商智能运营中枢（真实数据版）",
        "server_time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "erp": {"ok": erp_ok, "base_url": config.ERP["base_url"], "detail": erp_detail,
                "health": erp_health, "user": (me or {}).get("name") or (me or {}).get("username"),
                "role_name": (me or {}).get("role_name"), "cache": ds.cache_info()},
        "llm_enabled": config.llm_enabled(), "llm_model": config.LLM_CONFIG["model"] if config.llm_enabled() else None,
        "llm_provider": config.LLM_CONFIG.get("provider") if config.llm_enabled() else None,
        "llm": llm_status, "crawlers": crawler_status, "tools": tool_status,
        "state": {"chat_messages": msgs, "research_runs": runs, "state_db": str(config.STATE_DB_PATH)},
        "data_source": "ERP OpenAPI（只读）",
    }


def llm_status_payload() -> dict[str, Any]:
    from shared.infrastructure import llm as llm_mod

    return {"ok": True, **llm_mod.status()}
