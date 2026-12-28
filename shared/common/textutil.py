# -*- coding: utf-8 -*-
"""文本处理工具：分句、去重、截断、金额格式化、关键词匹配。"""
from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal

_SENT_RE = re.compile(r"[^。！？!?；;\n]+[。！？!?；;]?|\n")
_ROLE_PREFIX_RE = re.compile(
    r"^\s*(用户问题|用户咨询|用户|系统提示|系统|客服回复|客服|助手|assistant|system|user|human)\s*[:：]\s*",
    re.IGNORECASE,
)


def money(x: float) -> float:
    return float(Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def fmt_yuan(x: float, keep_zero_decimals: bool = True) -> str:
    v = money(x)
    if keep_zero_decimals and abs(v - round(v)) < 1e-9:
        return f"{int(round(v))} 元"
    return f"{v:.2f} 元"


def split_sentences(text: str) -> list[str]:
    parts = [m.group(0).strip() for m in _SENT_RE.finditer(text or "")]
    return [p for p in parts if p]


def strip_role_prefixes(text: str) -> str:
    """去除模型偶发续写的对话角色前缀（如“用户问题：”“客服回复：”）。"""
    out = []
    for line in (text or "").replace("\r\n", "\n").split("\n"):
        out.append(_ROLE_PREFIX_RE.sub("", line))
    return "\n".join(out).strip()


def dedupe_sentences(text: str) -> str:
    """去掉重复句子，保留首次出现顺序。"""
    seen: set[str] = set()
    kept: list[str] = []
    for s in split_sentences(text):
        key = re.sub(r"\s+", "", s)
        if not key:
            continue
        if key in seen:
            continue
        seen.add(key)
        kept.append(s)
    return "".join(kept) if kept else ""


def has_repetition(text: str) -> bool:
    seen: set[str] = set()
    for s in split_sentences(text):
        key = re.sub(r"\s+", "", s)
        if key in seen:
            return True
        seen.add(key)
    return False


def truncate_sentences(text: str, max_chars: int) -> str:
    text = (text or "").strip()
    if len(text) <= max_chars:
        return text
    sents = split_sentences(text)
    out = ""
    for s in sents:
        if len(out) + len(s) <= max_chars:
            out += s
        else:
            break
    if out:
        return out
    cut = text[: max_chars - 1]
    for sep in ("，", "、", ",", "；", " "):
        idx = cut.rfind(sep)
        if idx > max_chars * 0.6:
            return cut[:idx] + "。"
    return cut + "…"


def sanitize_text(text: str, max_chars: int) -> str:
    """客服输出统一后处理：去角色前缀 → 去重 → 截断。"""
    t = strip_role_prefixes(text or "")
    t = re.sub(r"[ \t]+", " ", t)
    t = dedupe_sentences(t)
    t = re.sub(r"[，；]{2,}", "，", t)
    return truncate_sentences(t, max_chars)


def contains_any(text: str, words) -> bool:
    t = (text or "").lower()
    return any(w.lower() in t for w in words)


def contains_all(text: str, words) -> bool:
    t = (text or "").lower()
    return all(w.lower() in t for w in words)


def normalize(text: str) -> str:
    return re.sub(r"\s+", "", (text or "")).lower()


def days_between(earlier, later) -> int:
    return (later - earlier).days
