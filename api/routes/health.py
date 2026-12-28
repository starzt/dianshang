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
    }
    tool_status = {
        "selection_tools": ["market_overview", "trend", "category", "competitor", "review", "keyword", "profit", "supplier", "score"],
        "supplier_platforms": {"alibaba": bool(config.CRAWLER.get("supplier_alibaba_enabled", True)),
                               "1688": bool(config.CRAWLER.get("supplier_1688_enabled", True))},
    }
    return {
        "ok": True, "status": "ok" if erp_ok else "degraded", "version": version, "service": "电商智能运营中枢（真实数据版）",
        "server_time": time.strftime("%Y-%m-%d %H:%M:%S"),
        # §12.3：健康检查不暴露内部地址、账号、数据库路径、代理/超时等内部配置
        "erp": {"ok": erp_ok, "detail": None if erp_ok else "ERP 接口暂不可用"},
        "llm_enabled": config.llm_enabled(), "llm_model": config.LLM_CONFIG["model"] if config.llm_enabled() else None,
        "llm_provider": config.LLM_CONFIG.get("provider") if config.llm_enabled() else None,
        "llm": {"ok": llm_status.get("ok"), "enabled": llm_status.get("enabled"),
                "provider": llm_status.get("provider"), "model": llm_status.get("model")},
        "crawlers": crawler_status, "tools": tool_status,
        "state": {"chat_messages": msgs, "research_runs": runs},
        "data_source": "ERP OpenAPI（只读）",
    }


def llm_status_payload() -> dict[str, Any]:
    from shared.infrastructure import llm as llm_mod

    st = llm_mod.status()
    # 不暴露 base_url、timeout 等内部配置（§12.3）
    return {"ok": True, "enabled": st.get("enabled"), "provider": st.get("provider"),
            "model": st.get("model"), "mode": st.get("mode")}
