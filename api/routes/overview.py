# -*- coding: utf-8 -*-
"""运营总览路由（跨上下文读模型聚合）。"""
from __future__ import annotations

from typing import Any

from composition.overview import build_overview


def overview_payload() -> dict[str, Any]:
    return {"ok": True, "data": build_overview()}
