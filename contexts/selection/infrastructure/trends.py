# -*- coding: utf-8 -*-
"""Google Trends 趋势分析（适配自 google_trends_demo.py 的 GoogleTrendsProvider，去掉 Streamlit 依赖）。

口径与原脚本一致：
- 月度热度 = 原始序列按自然月求平均（0 视为缺失后线性插值，再补 0）
- 方向：至少 4 个月；后半段均值 > 前半段 × 1.1 → up；< 前半段 × 0.9 → down；否则 stable
- 变化率 = (后半段均值 − 前半段均值) / 前半段均值 × 100
- 峰值月份：热度最高的前 3 个月
- 数据不可用（网络受限 / 未安装 pytrends / 返回空）时：降级返回 direction=stable、confidence=Low，并标记 fallback=True（符合业务说明：不应理解为已证实需求稳定）
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime, timezone
from typing import Any

from shared.infrastructure import config

try:
    import pandas as pd  # noqa: F401
except Exception:  # noqa: BLE001
    pd = None

MARKETPLACES = {
    "US": {"label": "美国 (US)", "hl": "en-US"},
    "UK": {"label": "英国 (UK)", "hl": "uk-UK"},
    "DE": {"label": "德国 (DE)", "hl": "de-DE"},
    "JP": {"label": "日本 (JP)", "hl": "jp-JP"},
    "CA": {"label": "加拿大 (CA)", "hl": "ca-CA"},
}
GEO_MAP = {"US": "", "UK": "GB", "DE": "DE", "JP": "JP", "CA": "CA"}
DATA_SOURCE_LABEL = {
    "US": "Google Trends（美国）", "UK": "Google Trends（英国）", "DE": "Google Trends（德国）",
    "JP": "Google Trends（日本）", "CA": "Google Trends（加拿大）",
}
TIMEFRAME_MAP = {"3m": "today 3-m", "6m": "today 6-m", "12m": "today 12-m", "5y": "today 5-y"}
CACHE_DIR = config.CACHE_DIR / "crawler"


def _timeframe_to_pytrends(timeframe: str) -> str:
    return TIMEFRAME_MAP.get(timeframe, "today 12-m")


def _cache_file(key: str):
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha1(key.encode("utf-8")).hexdigest()[:20]
    return CACHE_DIR / f"trends_{h}.json"


def _patch_urllib3_retry() -> None:
    """兼容 pytrends 4.9 与 urllib3 2.x：method_whitelist → allowed_methods。"""
    try:
        import urllib3.util.retry as _retry

        if getattr(_retry.Retry.__init__, "_pytrends_patched", False):
            return
        orig = _retry.Retry.__init__

        def patched(self, *args, **kwargs):  # type: ignore[no-untyped-def]
            if "method_whitelist" in kwargs:
                kwargs["allowed_methods"] = kwargs.pop("method_whitelist")
            return orig(self, *args, **kwargs)

        patched._pytrends_patched = True  # type: ignore[attr-defined]
        _retry.Retry.__init__ = patched
    except Exception:  # noqa: BLE001
        pass


def _to_monthly(series) -> dict:
    try:
        import numpy as np

        if hasattr(series.index, "to_period"):
            monthly = series.groupby(series.index.to_period("M")).mean()
        else:
            monthly = series.resample("ME").mean()
        monthly = monthly.replace(0, np.nan).interpolate().fillna(0)
        return monthly.to_dict()
    except Exception:  # noqa: BLE001
        return {}


def _compute_direction(monthly: dict) -> str:
    if len(monthly) < 4:
        return "stable"
    values = list(monthly.values())
    half = len(values) // 2
    recent = sum(values[half:]) / len(values[half:]) if values[half:] else 0
    earlier = sum(values[:half]) / len(values[:half]) if values[:half] else 0
    if earlier > 0 and recent > earlier * 1.1:
        return "up"
    if earlier > 0 and recent < earlier * 0.9:
        return "down"
    return "stable"


def _compute_growth(monthly: dict) -> tuple[float, dict[str, Any], str]:
    items = list(monthly.items())
    half = len(items) // 2
    earlier_items = dict(items[:half])
    recent_items = dict(items[half:])
    earlier_vals = list(earlier_items.values())
    recent_vals = list(recent_items.values())
    avg_earlier = sum(earlier_vals) / len(earlier_vals) if earlier_vals else 0
    avg_recent = sum(recent_vals) / len(recent_vals) if recent_vals else 0
    evidence = {
        "earlier_period": {str(d): round(float(v), 1) for d, v in earlier_items.items()},
        "recent_period": {str(d): round(float(v), 1) for d, v in recent_items.items()},
        "earlier_avg": round(avg_earlier, 2), "recent_avg": round(avg_recent, 2),
    }
    if avg_earlier == 0:
        return 0.0, evidence, "N/A (earlier average is 0)"
    growth = round((avg_recent - avg_earlier) / avg_earlier * 100, 1)
    formula = f"({avg_recent:.1f} - {avg_earlier:.1f}) / {avg_earlier:.1f} × 100 = {growth}%"
    return growth, evidence, formula


def _compute_yoy(monthly: dict) -> float | None:
    """同比：最近一个月与上年同月对比；不足 13 个月返回 None（不复制期间增长率）。"""
    items = list(monthly.items())
    if len(items) < 13:
        return None
    try:
        from collections import OrderedDict
        by_key = {}
        for dt, val in items:
            label = str(dt)[:7]
            by_key[label] = float(val)
        latest = sorted(by_key.keys())[-1]
        y, m = int(latest[:4]), latest[5:7]
        prev = f"{y - 1:04d}-{m}"
        if prev not in by_key or by_key[prev] <= 0:
            return None
        return round((by_key[latest] - by_key[prev]) / by_key[prev] * 100, 1)
    except Exception:  # noqa: BLE001
        return None


def _compute_seasonality(monthly: dict, peaks: list[dict[str, Any]]) -> str:
    values = [float(v) for v in (monthly or {}).values() if v is not None]
    if len(values) < 3:
        return "数据不足，无法判断季节性"
    avg = sum(values) / len(values)
    if peaks and avg > 0 and float(peaks[0].get("value") or 0) >= avg * 1.3:
        return f"存在明显季节性：峰值集中在 {peaks[0].get('label')}（峰值约为均值 {avg:.1f} 的 {float(peaks[0].get('value')) / avg:.1f} 倍）"
    return "季节性不明显：峰值接近月均热度"


def _compute_peak_months(monthly: dict) -> list[dict[str, Any]]:
    if len(monthly) < 3:
        return []
    peaks = []
    for dt, val in sorted(monthly.items(), key=lambda x: x[1], reverse=True)[:3]:
        try:
            label = str(dt)
            month = int(dt.month) if hasattr(dt, "month") else int(label.split("-")[1])
            year = int(dt.year) if hasattr(dt, "year") else int(label.split("-")[0])
            peaks.append({"rank": len(peaks) + 1, "month": month, "year": year, "label": label, "value": round(float(val), 1)})
        except (ValueError, IndexError):
            pass
    return peaks


def _now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fallback(keyword: str, marketplace: str, timeframe: str, error: str) -> dict:
    return {
        "direction": "stable", "growth": 0.0, "yoy_growth": None, "evidence": {}, "formula": "N/A（数据不可用）",
        "peak_months": [], "seasonality": "数据不可用", "data": [], "source": "Google Trends（数据不可用，降级）", "confidence": "Low",
        "data_timestamp": _now_utc(), "keyword": keyword, "marketplace": marketplace, "timeframe": timeframe,
        "fallback": True, "error": error,
    }


def _windows_system_proxy() -> str | None:
    """读取 Windows 系统代理（浏览器使用的代理，如 127.0.0.1:7897）；非 Windows 返回 None。"""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Internet Settings") as k:
            enabled = winreg.QueryValueEx(k, "ProxyEnable")[0]
            server = winreg.QueryValueEx(k, "ProxyServer")[0]
        if enabled and server:
            server = str(server).strip()
            return server if "://" in server else "http://" + server
    except Exception:  # noqa: BLE001
        pass
    return None


def _resolve_proxy() -> str | None:
    """Google Trends 代理选择：TRENDS_PROXY > Windows 系统代理（与浏览器一致）> 环境变量 > 直连。

    注意：部分终端/工具注入的 HTTP(S)_PROXY 可能是受限沙箱代理，无法访问 Google；
    优先使用浏览器同款系统代理，确保与人工可访问性一致。
    """
    explicit = (config.CRAWLER.get("trends_proxy") or os.environ.get("TRENDS_PROXY") or "").strip()
    if explicit:
        return explicit
    sys_proxy = _windows_system_proxy()
    if sys_proxy:
        return sys_proxy
    return (os.getenv("HTTPS_PROXY") or os.getenv("HTTP_PROXY") or "").strip() or None


def _req_timeout() -> float:
    """单次 Google Trends 请求超时（秒），与 TRENDS_TIMEOUT 保持一致，默认 30 秒。"""
    return float(config.CRAWLER.get("trends_timeout", 30))


def _fetch_blocking(keyword: str, marketplace: str = "US", timeframe: str = "12m", force: bool = False) -> dict:
    """获取关键词趋势并计算指标。失败/无网络时返回降级结果（不抛异常）。"""
    keyword = (keyword or "").strip()
    marketplace = (marketplace or "US").upper()
    if marketplace not in MARKETPLACES:
        marketplace = "US"
    cache_key = f"trends|{marketplace}|{timeframe}|{keyword}"
    fp = _cache_file(cache_key)
    ttl_ok = float(config.CRAWLER["trends_cache_hours"]) * 3600
    ttl_fail = 1800.0
    if not force and fp.exists():
        try:
            raw = json.loads(fp.read_text(encoding="utf-8"))
            ttl = ttl_fail if raw.get("fallback") else ttl_ok
            if time.time() - float(raw.get("fetched_at", 0)) < ttl:
                out = raw["result"]
                out["from_cache"] = True
                return out
        except Exception:  # noqa: BLE001
            pass
    result: dict
    if not config.CRAWLER["trends_enabled"]:
        result = _fallback(keyword, marketplace, timeframe, "Google Trends 爬虫已通过 TRENDS_CRAWL=0 禁用")
    else:
        try:
            _patch_urllib3_retry()
            from pytrends.request import TrendReq

            proxy = _resolve_proxy()
            try:
                pytrends = TrendReq(hl=MARKETPLACES[marketplace]["hl"], timeout=_req_timeout(), retries=0, backoff_factor=0.1,
                                    requests_args=({"proxies": {"https": proxy, "http": proxy}} if proxy else {}))
            except TypeError:
                pytrends = TrendReq(hl=MARKETPLACES[marketplace]["hl"], timeout=_req_timeout(), retries=0)
            pytrends.build_payload([keyword], cat=0, timeframe=_timeframe_to_pytrends(timeframe), geo=GEO_MAP.get(marketplace, ""), gprop="")
            df = pytrends.interest_over_time()
            if df is None or df.empty:
                result = _fallback(keyword, marketplace, timeframe, "Google Trends 返回空数据")
            else:
                if "isPartial" in df.columns:
                    df = df.drop(columns=["isPartial"])
                values = df[keyword].tolist() if keyword in df.columns else []
                monthly = _to_monthly(df[keyword]) if values else {}
                if not monthly:
                    result = _fallback(keyword, marketplace, timeframe, "趋势序列转换月度数据失败")
                else:
                    direction = _compute_direction(monthly)
                    growth, evidence, formula = _compute_growth(monthly)
                    peaks = _compute_peak_months(monthly)
                    yoy = _compute_yoy(monthly)
                    result = {
                        "direction": direction, "growth": growth,
                        "yoy_growth": yoy if yoy is not None else "数据不足（不足 13 个月）",
                        "evidence": evidence, "formula": formula, "peak_months": peaks,
                        "seasonality": _compute_seasonality(monthly, peaks),
                        "data": [{"date": str(d), "value": round(float(v), 1)} for d, v in monthly.items()],
                        "source": DATA_SOURCE_LABEL.get(marketplace, "Google Trends"), "confidence": "Medium",
                        "data_timestamp": _now_utc(), "keyword": keyword, "marketplace": marketplace,
                        "timeframe": timeframe, "fallback": False, "error": None,
                    }
        except Exception as exc:  # noqa: BLE001
            result = _fallback(keyword, marketplace, timeframe, f"{type(exc).__name__}: {str(exc)[:140]}")
    result["from_cache"] = False
    try:
        fp.write_text(json.dumps({"fetched_at": time.time(), "result": result}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return result


def clear_cache() -> int:
    n = 0
    if CACHE_DIR.exists():
        for p in CACHE_DIR.glob("trends_*.json"):
            try:
                p.unlink(); n += 1
            except OSError:
                pass
    return n


def fetch(keyword: str, marketplace: str = "US", timeframe: str = "12m", force: bool = False) -> dict:
    """获取趋势（带缓存 + 硬超时保护）。pytrends 在受限网络下可能长时间阻塞，这里用守护线程限时等待，
    超时即返回降级结果（direction=stable, confidence=Low, fallback=True），不阻塞九步流程。"""
    import threading

    keyword = (keyword or "").strip()
    marketplace = (marketplace or "US").upper()
    if marketplace not in MARKETPLACES:
        marketplace = "US"
    cache_key = f"trends|{marketplace}|{timeframe}|{keyword}"
    fp = _cache_file(cache_key)
    ttl_ok = float(config.CRAWLER["trends_cache_hours"]) * 3600
    if not force and fp.exists():
        try:
            raw = json.loads(fp.read_text(encoding="utf-8"))
            ttl = 1800.0 if raw.get("fallback") else ttl_ok
            if time.time() - float(raw.get("fetched_at", 0)) < ttl:
                out = raw["result"]
                out["from_cache"] = True
                return out
        except Exception:  # noqa: BLE001
            pass
    box: dict = {}

    def _worker() -> None:
        try:
            box["result"] = _fetch_blocking(keyword, marketplace, timeframe, force=True)
        except Exception as exc:  # noqa: BLE001
            box["result"] = _fallback(keyword, marketplace, timeframe, f"{type(exc).__name__}: {str(exc)[:120]}")

    limit = float(config.CRAWLER.get("trends_timeout", 30))
    th = threading.Thread(target=_worker, daemon=True)
    th.start()
    th.join(limit)
    if th.is_alive():
        result = _fallback(keyword, marketplace, timeframe, f"Google Trends 请求超时（>{limit:.0f}s），已降级")
    else:
        result = box.get("result") or _fallback(keyword, marketplace, timeframe, "Google Trends 无返回")
    result["from_cache"] = False
    try:
        fp.write_text(json.dumps({"fetched_at": time.time(), "result": result}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return result
