# -*- coding: utf-8 -*-
"""静态资源定位（防止目录穿越）。"""
from __future__ import annotations

from pathlib import Path

from shared.infrastructure import config


def resolve_static(path: str) -> tuple[Path | None, int, str]:
    if path in ("/", "/index.html"):
        rel = "index.html"
    elif path.startswith("/static/"):
        rel = path[len("/static/"):]
    else:
        rel = path.lstrip("/")
    target = (config.WEB_DIR / rel).resolve()
    try:
        target.relative_to(config.WEB_DIR.resolve())
    except ValueError:
        return None, 403, "非法路径"
    if not target.is_file():
        return None, 404, f"资源不存在：{path}"
    return target, 200, ""
