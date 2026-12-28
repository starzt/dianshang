# -*- coding: utf-8 -*-
"""选品调研 Markdown 报告下载路由。"""
from __future__ import annotations

import re
from typing import Any

from contracts.agent import AgentError
from contexts.selection.application import pipeline as pl
from contexts.selection.application import report as report_mod


def markdown_payload(run_id: str | None = None) -> dict[str, Any]:
    rid = re.sub(r"[^A-Za-z0-9]", "", run_id or "")
    if rid:
        rec = pl.get_run(rid)
    else:
        runs = pl.list_runs(1)
        rec = pl.get_run(runs[0]["run_id"]) if runs else None
    if not rec:
        raise AgentError("NOT_FOUND", f"未找到调研报告：{rid or '最近一次'}", 404)
    md = rec.get("report_markdown") or ""
    if not md:
        md = report_mod.build_markdown_report(rec)
    return {"ok": True, "run_id": rec["run_id"], "keyword": rec.get("keyword"),
            "markdown": md, "filename": f"{rec['run_id']}_{rec.get('keyword', 'research')}.md"}
