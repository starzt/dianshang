# -*- coding: utf-8 -*-
"""Amazon 搜索爬虫（适配自 amazon_crawler_app.py 的 AmazonSearchCrawler，去掉 Streamlit 依赖）。

保留原解析逻辑：
- 卡片选择器：div[data-component-type="s-search-result"], div.s-result-item[data-asin]
- 字段：ASIN / 商品标题 / 图片 / 价格 / 评分 / 评论数 / 商品链接
- 验证码 / Robot Check 检测后不尝试绕过
- 超时、重试、随机 UA 与随机延迟

新增：结果磁盘缓存（data/cache/crawler）、失败降级结果、Amazon 搜索建议（用于关键词扩展）。
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

from shared.infrastructure import config

try:  # 可选依赖：未安装时给出明确失败信息，由上层做降级
    import httpx
except Exception:  # noqa: BLE001
    httpx = None
try:
    from bs4 import BeautifulSoup
except Exception:  # noqa: BLE001
    BeautifulSoup = None

MARKETPLACES = {
    "US": "com", "UK": "co.uk", "CA": "ca", "DE": "de", "FR": "fr", "IT": "it", "ES": "es", "JP": "co.jp", "AU": "com.au",
}
MARKETPLACE_CURRENCY = {"US": "USD", "UK": "GBP", "DE": "EUR", "JP": "JPY", "CA": "CAD"}
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
]

CACHE_DIR = config.CACHE_DIR / "crawler"
SUCCESS_TTL = 6 * 3600
FAIL_TTL = 180


def _cache_path(kind: str, key: str) -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha1(f"{kind}|{key}".encode("utf-8")).hexdigest()[:20]
    return CACHE_DIR / f"{kind}_{h}.json"


def _cache_get(kind: str, key: str) -> dict | None:
    fp = _cache_path(kind, key)
    if not fp.exists():
        return None
    try:
        raw = json.loads(fp.read_text(encoding="utf-8"))
        ttl = SUCCESS_TTL if raw.get("ok") else FAIL_TTL
        ts = float(raw.get("_cache_ts") or 0)
        if ts and time.time() - ts < ttl:
            raw.pop("_cache_ts", None)
            return raw
    except Exception:  # noqa: BLE001
        return None
    return None


def _cache_put(kind: str, key: str, payload: dict) -> None:
    try:
        data = dict(payload)
        data["_cache_ts"] = time.time()
        _cache_path(kind, key).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _windows_system_proxy() -> str | None:
    """Return the current-user Windows proxy used by browsers on this machine."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Internet Settings") as key:
            enabled = winreg.QueryValueEx(key, "ProxyEnable")[0]
            server = str(winreg.QueryValueEx(key, "ProxyServer")[0] or "").strip()
        if not enabled or not server:
            return None
        entries = {}
        for part in server.split(";"):
            if "=" in part:
                scheme, address = part.split("=", 1)
                entries[scheme.strip().lower()] = address.strip()
        address = entries.get("https") or entries.get("http") or entries.get("socks") or server
        if address.startswith(("http://", "https://", "socks5://")):
            return address
        return "http://" + address
    except Exception:  # noqa: BLE001
        return None


def _proxy_kwargs() -> dict[str, Any]:
    proxy = (os.environ.get("AMAZON_PROXY") or "").strip() or _windows_system_proxy()
    if not proxy:
        proxy = (os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
                 or os.environ.get("HTTP_PROXY") or os.environ.get("http_proxy") or "").strip()
    return {"proxy": proxy, "trust_env": False} if proxy else {}


def _parse_price(raw_price: str) -> float | None:
    if not raw_price:
        return None
    s = str(raw_price).replace(",", "")
    m = re.search(r"(\d+(?:\.\d+)?)", s)
    return float(m.group(1)) if m else None


def _parse_rating(raw: str) -> float | None:
    if not raw:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)", str(raw))
    return float(m.group(1)) if m else None


def _parse_reviews(raw: str) -> int | None:
    if not raw:
        return None
    s = str(raw).replace(",", "").replace(" ", "")
    m = re.search(r"(\d+(?:\.\d+)?)([KkMm万]?)", s)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2).lower()
    if unit in ("k",):
        val *= 1000
    elif unit in ("m",):
        val *= 1_000_000
    elif unit == "万":
        val *= 10000
    try:
        return int(round(val))
    except ValueError:
        return None


def _brand_from_title(title: str) -> str:
    """从标题首词推断品牌（启发式）；ERP 类目样本不使用此方法。"""
    t = (title or "").strip()
    if not t:
        return "未知"
    word = re.split(r"[\s,，\-–—|/]+", t)[0]
    return word[:24] if word else "未知"


class AmazonSearchCrawler:
    """与原始爬虫一致的解析与请求策略（无 Streamlit 状态）。"""

    TIMEOUT = float(config.CRAWLER["timeout"])
    MAX_RETRIES = max(1, int(config.CRAWLER["max_retries"]))
    BASE_DELAY = max(0.0, float(config.CRAWLER["delay"]))

    def __init__(self) -> None:
        self.last_status: int | None = None
        self.last_error: str | None = None
        self.last_final_url: str | None = None
        self.request_attempts = 0
        self.last_response_bytes = 0

    def _headers(self) -> dict[str, str]:
        return {
            "User-Agent": random.choice(USER_AGENTS),
            "Accept-Language": "en-US,en;q=0.9",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }

    def request_text(self, url: str) -> str | None:
        if httpx is None:
            self.last_error = "缺少可选依赖 httpx，无法发起爬虫请求"
            return None
        self.last_error = None
        self.request_attempts = 0
        last_exc: Exception | None = None
        for attempt in range(self.MAX_RETRIES):
            self.request_attempts += 1
            try:
                with httpx.Client(timeout=self.TIMEOUT, follow_redirects=True, headers=self._headers(),
                                  **_proxy_kwargs()) as client:
                    resp = client.get(url)
                self.last_status = resp.status_code
                self.last_final_url = str(resp.url)
                self.last_response_bytes = len(resp.content)
                if resp.status_code == 200:
                    return resp.text
                self.last_error = f"HTTP {resp.status_code}"
                if resp.status_code in (403, 404, 503):
                    break
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                self.last_error = f"{type(exc).__name__}: {str(exc)[:120]}"
            if attempt < self.MAX_RETRIES - 1:
                time.sleep(self.BASE_DELAY + random.uniform(0, 1.0))
        if last_exc is not None and not self.last_error:
            self.last_error = str(last_exc)
        return None

    def _parse_search_html(self, html: str, marketplace: str) -> list[dict[str, Any]]:
        """解析逻辑沿用 amazon_crawler_app.py：提取 ASIN / 标题 / 图片 / 价格 / 评分 / 评论数 / 链接。"""
        if BeautifulSoup is None:
            return []
        soup = BeautifulSoup(html, "html.parser")
        cards = soup.select('div[data-component-type="s-search-result"], div.s-result-item[data-asin]')
        results: list[dict[str, Any]] = []
        seen: set[str] = set()
        domain = MARKETPLACES.get(marketplace, "com")
        base_url = f"https://www.amazon.{domain}"
        for card in cards:
            asin = (card.get("data-asin") or "").strip()
            if not asin or asin in seen:
                continue
            seen.add(asin)
            title_node = card.select_one("h2 a span") or card.select_one("h2 span")
            link_node = card.select_one("h2 a")
            title = title_node.get_text(" ", strip=True) if title_node else ""
            price_whole = card.select_one(".a-price .a-price-whole")
            price_fraction = card.select_one(".a-price .a-price-fraction")
            price_symbol = card.select_one(".a-price .a-price-symbol")
            price = ""
            if price_whole:
                price = price_whole.get_text(strip=True).replace(",", "")
                if price_fraction:
                    price += "." + price_fraction.get_text(strip=True)
                if price_symbol:
                    price = price_symbol.get_text(strip=True) + price
            # 价格归一化：Amazon 本地化页面可能返回 "CNY213..88" / "$29.99" / "¥1,299.00" 等格式
            default_currency = MARKETPLACE_CURRENCY.get(marketplace, "USD")
            currency = default_currency
            if price:
                raw_price = price
                for token in ("CNY", "USD", "GBP", "EUR", "JPY", "CAD", "￥", "¥", "$", "£", "€"):
                    if token in raw_price:
                        if token in ("￥", "¥"):
                            currency = "JPY" if marketplace == "JP" else "CNY"
                        elif token == "$":
                            currency = "CAD" if marketplace == "CA" else "USD"
                        elif token == "£":
                            currency = "GBP"
                        elif token == "€":
                            currency = "EUR"
                        else:
                            currency = token
                        raw_price = raw_price.replace(token, "")
                        break
                raw_price = raw_price.replace(",", "").replace(" ", "")
                raw_price = re.sub(r"\.{2,}", ".", raw_price).strip(".")
                mprice = re.search(r"\d+(?:\.\d{1,2})?", raw_price)
                price = mprice.group(0) if mprice else ""
            image_node = card.select_one("img.s-image")
            image_url = (image_node.get("src") or image_node.get("data-src") or image_node.get("data-a-dynamic-image") or "") if image_node else ""
            if str(image_url).startswith("{"):
                image_url = ""
            rating_node = card.select_one("span.a-icon-alt")
            rating = rating_node.get_text(" ", strip=True) if rating_node else ""
            review_node = card.select_one('a[href*="#customerReviews"] span, span[aria-label*="ratings"]')
            reviews = review_node.get_text(" ", strip=True) if review_node else ""
            href = ""
            if link_node and link_node.get("href"):
                href = str(link_node["href"])
            if not href:
                alt_link = card.select_one('a.a-link-normal[href*="/dp/"]') or card.select_one('a[href*="/dp/"]')
                href = str(alt_link.get("href")) if alt_link and alt_link.get("href") else f"/dp/{asin}"
            if href.startswith("/"):
                href = base_url + href
            if not title:
                continue
            results.append({
                "ASIN": asin, "商品标题": title, "商品图片": image_url, "价格": price, "货币": currency,
                "评分": rating, "评论数": reviews, "商品链接": href,
            })
        return results

    def search(self, keyword: str, marketplace: str = "US", limit: int = 40) -> dict:
        """带缓存与降级的搜索：返回 {ok, items, error, status, attempts, from_cache, fetched_at, source}。"""
        keyword = (keyword or "").strip()
        marketplace = (marketplace or "US").upper()
        if marketplace not in MARKETPLACES:
            marketplace = "US"
        cache_key = f"search|{marketplace}|{keyword}|{limit}"
        cached = _cache_get("amazon", cache_key)
        if cached is not None:
            cached = dict(cached)
            cached["from_cache"] = True
            return cached
        res = {"ok": False, "items": [], "error": None, "status": None, "attempts": 0, "from_cache": False,
               "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"), "source": f"Amazon {marketplace} 搜索"}
        if not config.CRAWLER["amazon_enabled"]:
            res["error"] = "Amazon 爬虫已通过 AMAZON_CRAWL=0 禁用"
        elif httpx is None or BeautifulSoup is None:
            res["error"] = "缺少可选依赖 httpx / beautifulsoup4，无法执行 Amazon 爬虫"
        else:
            domain = MARKETPLACES.get(marketplace, "com")
            url = f"https://www.amazon.{domain}/s?k={quote_plus(keyword)}&ref=nb_sb_noss"
            crawler = self
            html = crawler.request_text(url)
            res["status"] = crawler.last_status
            res["attempts"] = crawler.request_attempts
            if not html:
                res["error"] = f"Amazon 搜索请求失败（{crawler.last_error or '无响应'}），未获取到页面"
            else:
                lowered = html.lower()
                if "captcha" in lowered or "robot check" in lowered:
                    crawler.last_error = "页面疑似验证码/Robot Check，未尝试绕过"
                    res["error"] = crawler.last_error
                else:
                    parsed = crawler._parse_search_html(html, marketplace)[:limit]
                    if not parsed:
                        res["error"] = "页面已返回但未解析到商品（可能为限流/异常页，或页面结构变化）"
                    else:
                        res["ok"] = True
                        res["items"] = parsed
        _cache_put("amazon", cache_key, res)
        return res


def fetch_suggestions(keyword: str, marketplace: str = "US", limit: int = 12) -> dict:
    """Amazon 搜索建议（自动补全），用于关键词扩展；失败返回 ok=False，不抛异常。"""
    keyword = (keyword or "").strip()
    marketplace = (marketplace or "US").upper()
    cache_key = f"suggest|{marketplace}|{keyword}"
    cached = _cache_get("amazon_suggest", cache_key)
    if cached is not None:
        out = dict(cached)
        out["from_cache"] = True
        return out
    res = {"ok": False, "suggestions": [], "error": None, "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    if httpx is None:
        res["error"] = "缺少可选依赖 httpx"
        _cache_put("amazon_suggest", cache_key, res)
        return res
    mid = {"US": "ATVPDKIKX0DER", "UK": "A3P5ROKL5A1OLE", "CA": "A2EUQ1WTGCTBG2", "DE": "A1PA6795UKMFR9",
           "FR": "A13V1IB3VIYZZH", "IT": "APJ6JRA9NG5V4", "ES": "A1RKKUPIHCS9HS", "JP": "A1VC38T7YXB528", "AU": "A39IBJ37TRP1C6"}
    try:
        params = {
            "session-id": "000-0000000-0000000", "customer-id": "", "request-id": "", "page-type": "Search",
            "lop": "en_US", "site-variant": "desktop", "client-info": "amazon-search-ui", "mid": mid.get(marketplace, mid["US"]),
            "alias": "aps", "b2b": "0", "fresh": "0", "ks": "71", "prefix": keyword, "event": "onKeyPress", "limit": str(limit),
            "fb": "1", "suggestion-type": "KEYWORD",
        }
        with httpx.Client(timeout=min(10.0, float(config.CRAWLER["timeout"])),
                          headers={"User-Agent": random.choice(USER_AGENTS)}, **_proxy_kwargs()) as client:
            resp = client.get("https://completion.amazon.com/api/2017/suggestions", params=params)
        if resp.status_code == 200:
            data = resp.json()
            out = []
            for s in data.get("suggestions", []):
                v = s.get("value")
                if v and v.lower() != keyword.lower():
                    out.append(v)
            res["ok"] = bool(out)
            res["suggestions"] = out[:limit]
            if not out:
                res["error"] = "未返回搜索建议"
        else:
            res["error"] = f"HTTP {resp.status_code}"
    except Exception as exc:  # noqa: BLE001
        res["error"] = f"{type(exc).__name__}: {str(exc)[:100]}"
    _cache_put("amazon_suggest", cache_key, res)
    return res


def clear_cache() -> int:
    n = 0
    if CACHE_DIR.exists():
        for p in CACHE_DIR.glob("*.json"):
            try:
                p.unlink(); n += 1
            except OSError:
                pass
    return n


def search(keyword: str, marketplace: str = "US", limit: int = 40) -> dict:
    """模块级搜索入口：等价于 AmazonSearchCrawler().search(...)（带缓存与降级）。"""
    return AmazonSearchCrawler().search(keyword, marketplace, limit)
