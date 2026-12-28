# -*- coding: utf-8 -*-
"""Best-effort extraction of public Amazon review pages without bypassing challenges."""
from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from shared.infrastructure import config
from contexts.selection.infrastructure import amazon

try:
    import httpx
except Exception:  # noqa: BLE001
    httpx = None
try:
    from bs4 import BeautifulSoup
except Exception:  # noqa: BLE001
    BeautifulSoup = None

CACHE_DIR = config.CACHE_DIR / "crawler"
SUCCESS_TTL = 6 * 60 * 60
FAILURE_TTL = 3 * 60
MAX_ASINS = 5
REVIEWS_PER_ASIN = 10
REVIEW_TIMEOUT = min(8.0, float(config.CRAWLER["timeout"]))
REVIEW_TERMS = {
    "selling": {
        "易用": ("easy to use", "easy", "simple", "intuitive", "方便", "易用"),
        "效果": ("works great", "works well", "effective", "powerful", "fast", "cuts well", "效果好"),
        "做工": ("well made", "quality", "sturdy", "solid", "durable", "质量", "做工"),
        "静音": ("quiet", "quietly", "silent", "安静", "噪音小"),
        "便携": ("compact", "lightweight", "portable", "comfortable", "便携", "轻便"),
    },
    "pain": {
        "噪音": ("noisy", "loud", "noise", "too loud", "噪音", "声音大"),
        "耐用性": ("broke", "broken", "stopped working", "defect", "failed", "质量差", "坏了"),
        "效果": ("weak", "ineffective", "poor suction", "slow", "doesn't work", "效果差"),
        "发热": ("overheating", "too hot", "gets hot", "heat", "过热", "发烫"),
        "电池": ("battery", "charging", "won't charge", "battery life", "电池", "充电"),
        "说明书": ("instructions", "manual", "confusing", "difficult to use", "说明书", "难用"),
    },
}
IMPROVEMENTS = {
    "噪音": "复核运行噪音，并补充噪声水平与使用场景的样品验收项。",
    "耐用性": "增加连续运行、关键部件寿命和跌落等耐久测试。",
    "效果": "围绕实际性能建立量化验收标准，核对不同使用条件下的效果。",
    "发热": "测量连续运行温升，并增加高温保护与异常工况测试。",
    "电池": "核实续航、充电时间和循环寿命，测试低电量表现。",
    "说明书": "优化上手指引和关键操作说明，检查不同语言版本。",
}
LANGUAGES = {"US": "en_US", "UK": "en_GB", "CA": "en_CA", "DE": "de_DE", "JP": "ja_JP"}


def _cache_file(key: str) -> Path:
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
    return CACHE_DIR / f"amazon_reviews_{digest}.json"


def _cache_get(key: str) -> dict[str, Any] | None:
    path = _cache_file(key)
    if not path.exists():
        return None
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
        ttl = SUCCESS_TTL if result.get("reviews") else FAILURE_TTL
        if time.time() - float(result.get("_cache_time", 0)) < ttl:
            result.pop("_cache_time", None)
            result["from_cache"] = True
            return result
    except (OSError, TypeError, ValueError):
        return None
    return None


def _cache_put(key: str, result: dict[str, Any]) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cached = {**result, "_cache_time": time.time()}
        _cache_file(key).write_text(json.dumps(cached, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def parse_review_html(html: str, asin: str, limit: int = REVIEWS_PER_ASIN) -> list[dict[str, Any]]:
    """Parse visible review cards; the caller is responsible for honoring the page response."""
    if BeautifulSoup is None:
        return []
    soup = BeautifulSoup(html or "", "html.parser")
    cards = soup.select('[data-hook="review"]')
    rows = []
    for card in cards:
        body_node = card.select_one('[data-hook="review-body"]')
        body = body_node.get_text(" ", strip=True) if body_node else ""
        if not body:
            continue
        title_node = card.select_one('[data-hook="review-title"]')
        rating_node = card.select_one('[data-hook="review-star-rating"] .a-icon-alt, [data-hook="cmps-review-star-rating"] .a-icon-alt')
        date_node = card.select_one('[data-hook="review-date"]')
        helpful_node = card.select_one('[data-hook="helpful-vote-statement"]')
        title = title_node.get_text(" ", strip=True) if title_node else ""
        title = re.sub(r"^\d(?:\.\d)?\s+out of 5 stars\s*", "", title, flags=re.I)
        rating_match = re.search(r"(\d(?:\.\d)?)\s+out of 5 stars", rating_node.get_text(" ", strip=True), re.I) if rating_node else None
        rating = float(rating_match.group(1)) if rating_match else None
        date_text = date_node.get_text(" ", strip=True) if date_node else ""
        rows.append({
            "asin": asin,
            "title": title,
            "body": body[:3000],
            "rating": rating,
            "date": date_text,
            "verified_purchase": bool(card.select_one('[data-hook="avp-badge"]')),
            "helpful": helpful_node.get_text(" ", strip=True) if helpful_node else "",
        })
        if len(rows) >= limit:
            break
    return rows


def _review_page(asin: str, marketplace: str, limit: int = REVIEWS_PER_ASIN) -> dict[str, Any]:
    if httpx is None or BeautifulSoup is None:
        return {"status": "unavailable", "reviews": [], "error": "缺少 httpx / beautifulsoup4"}
    domain = amazon.MARKETPLACES.get(marketplace, "com")
    language = LANGUAGES.get(marketplace, "en_US")
    query = urlencode({"reviewerType": "all_reviews", "pageNumber": 1, "language": language})
    url = f"https://www.amazon.{domain}/product-reviews/{asin}?{query}"
    headers = {**amazon.AmazonSearchCrawler()._headers(), "Referer": f"https://www.amazon.{domain}/"}
    try:
        with httpx.Client(timeout=REVIEW_TIMEOUT, follow_redirects=True, headers=headers,
                          **amazon._proxy_kwargs()) as client:
            response = client.get(url)
    except Exception as exc:  # noqa: BLE001
        return {"status": "error", "reviews": [], "error": f"{type(exc).__name__}: {str(exc)[:120]}"}
    if response.status_code in (403, 429):
        return {"status": "blocked", "reviews": [], "url": url, "error": f"Amazon HTTP {response.status_code}"}
    if response.status_code != 200:
        return {"status": "error", "reviews": [], "url": url, "error": f"Amazon HTTP {response.status_code}"}
    page = response.text
    lowered = page.lower()
    if ("robot check" in lowered or "captcha" in lowered
            or response.url.path.rstrip("/").endswith("/nojavascript")
            or "verifying browser capabilities" in lowered):
        return {"status": "blocked", "reviews": [], "url": url, "error": "Amazon 返回验证页"}
    reviews = parse_review_html(page, asin, limit=limit)
    return {"status": "ok" if reviews else "empty", "reviews": reviews, "url": url,
            "error": None if reviews else "该评论页未解析到评论正文"}


def fetch_reviews(asins: list[str], marketplace: str = "US", max_reviews: int = REVIEWS_PER_ASIN) -> dict[str, Any]:
    """Fetch a bounded sample of public review pages and cache the result."""
    try:
        limit_reviews = max(1, min(int(max_reviews or REVIEWS_PER_ASIN), 50))
    except (TypeError, ValueError):
        limit_reviews = REVIEWS_PER_ASIN
    unique = list(dict.fromkeys(str(asin).strip().upper() for asin in asins if str(asin).strip()))[:MAX_ASINS]
    key = f"{marketplace}|{','.join(unique)}|{limit_reviews}"
    cached = _cache_get(key)
    if cached is not None:
        return cached
    pages = []
    collected = []
    errors = []
    for asin in unique:
        result = _review_page(asin, marketplace, limit=limit_reviews)
        pages.append({"asin": asin, "status": result["status"], "count": len(result["reviews"]),
                      "url": result.get("url"), "error": result.get("error")})
        collected.extend(result["reviews"])
        if result.get("error"):
            errors.append(f"{asin}: {result['error']}")
        if result["status"] in ("blocked", "error"):
            break
        if len(pages) < len(unique):
            time.sleep(min(0.5, max(0.0, float(config.CRAWLER["delay"]))))
    result = {
        "ok": bool(collected), "status": "ok" if collected else ("blocked" if any(p["status"] == "blocked" for p in pages) else "missing"),
        "reviews": collected, "asins_requested": unique, "asins_fetched": [p["asin"] for p in pages],
        "pages": pages, "errors": errors, "source": "Amazon 商品评论页",
        "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "from_cache": False,
    }
    _cache_put(key, result)
    return result


__all__ = ["fetch_reviews", "parse_review_html"]
