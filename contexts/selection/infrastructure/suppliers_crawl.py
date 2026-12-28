# -*- coding: utf-8 -*-
"""1688 / Alibaba.com 供应商实时寻源（公开搜索页抓取；失败或反爬时如实降级，不绕过验证）。

数据来源与边界：
- Alibaba.com：公开国家馆搜索页 ``https://www.alibaba.com/countrysearch/CN/<keyword>.html``，
  页面内 ``window._PAGE_DATA_`` 含结构化 products.items（标题、价格区间、MOQ、供应商、年限、成交/评分等）。
- 1688：公开 ``https://www.1688.com/chanpin/-<GBK hex>.html``。未登录访问会被跳转登录或触发平台安全验证，
  因此只支持使用用户本人已登录浏览器的 Cookie（环境变量 SUPPLIER_1688_COOKIE 或文件 data/crawler_cookies/1688.txt），
  不自动破解验证码、不绕过登录/风控；无 Cookie 或仍被拦截时返回 login_required / blocked，由上层如实降级。
- 结果缓存到 data/cache/crawler/suppliers_*.json：成功默认 30 分钟，失败 5 分钟；``force=True`` 可重新抓取。
- 外部报价仅代表公开搜索页展示的线索，规格、MOQ、交期、资质均未核验；不替代 ERP 报价库与人工询价。
"""
from __future__ import annotations

import hashlib
import html as html_lib
import json
import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from shared.infrastructure import config

try:  # 可选依赖：未安装时返回明确失败，由上层降级
    import httpx
except Exception:  # noqa: BLE001
    httpx = None
try:
    from bs4 import BeautifulSoup
except Exception:  # noqa: BLE001
    BeautifulSoup = None

CACHE_DIR = config.CACHE_DIR / "crawler"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
BLOCK_MARKERS = ("punish", "x5sec", "rgv587", "baxia-punish", "captcha", "验证码")
# 常见英文关键词 → 中文（仅用于 1688 搜索词；命中 ERP 商品时优先用商品中文名）
EN_ZH = {
    "wireless headphones": "无线耳机", "headphones": "耳机", "earbuds": "蓝牙耳机", "sony headphones": "索尼耳机",
    "knit skirt": "针织半身裙", "skirt": "半身裙", "dress": "连衣裙", "floral dress": "碎花连衣裙",
    "t-shirt": "T恤", "tshirt": "T恤", "t shirt": "T恤", "cotton t-shirt": "纯棉圆领T恤",
    "water bottle": "水杯", "storage box": "收纳盒", "cable organizer": "理线包",
    "pet water fountain": "宠物饮水机", "pet fountain": "宠物饮水机", "cat water fountain": "猫咪饮水机",
    "nail clipper": "指甲剪", "hair dryer": "吹风机", "cheongsam": "旗袍", "ashtray": "烟灰缸",
    "toothpaste": "牙膏", "slippers": "拖鞋", "vacuum flask": "保温杯", "razor": "剃须刀",
}
# 中文 → 英文（Alibaba.com 搜索词；优先用英文，避免直接用中文词搜海外站）
ZH_EN = {
    "宠物饮水机": "pet water fountain", "猫咪饮水机": "cat water fountain",
    "无线耳机": "wireless headphones", "蓝牙耳机": "bluetooth earbuds", "耳机": "headphones",
    "索尼耳机": "sony headphones", "针织半身裙": "knit skirt", "半身裙": "skirt",
    "连衣裙": "dress", "碎花连衣裙": "floral dress", "T恤": "t-shirt", "T桖": "t-shirt",
    "纯棉圆领T恤": "cotton t-shirt", "水杯": "water bottle", "收纳盒": "storage box",
    "理线包": "cable organizer", "指甲剪": "nail clipper", "吹风机": "hair dryer",
    "旗袍": "cheongsam", "烟灰缸": "ashtray", "牙膏": "toothpaste", "拖鞋": "slippers",
    "保温杯": "vacuum flask", "剃须刀": "razor",
}
# 用 EN_ZH 反向补全未显式列出的中文译名
for _en, _zh in EN_ZH.items():
    ZH_EN.setdefault(_zh, _en)


def _has_zh(text: str) -> bool:
    return bool(re.search(r"[一-鿿]", str(text or "")))


def _to_zh_term(text: str) -> str:
    s = str(text or "").strip()
    if not s:
        return ""
    if _has_zh(s):
        return s
    return EN_ZH.get(s.lower(), "")


def _to_en_term(text: str) -> str:
    s = str(text or "").strip()
    if not s:
        return ""
    if not _has_zh(s):
        return s
    return ZH_EN.get(s) or ZH_EN.get(re.sub(r"\s+", "", s)) or ""


def _zh_terms(keyword: str, product_name: str = "") -> list[str]:
    """1688 搜索词候选：优先 ERP 商品中文名，其次用户关键词，最后英文关键词翻译。"""
    out: list[str] = []
    for t in (product_name, keyword):
        z = _to_zh_term(t)
        if z and z not in out:
            out.append(z)
    return out


def _en_terms(keyword: str, product_name: str = "") -> list[str]:
    """Alibaba.com 搜索词候选：英文/可翻译为英文的优先，未翻译的中文词最后兜底。"""
    out: list[str] = []
    for t in (keyword, product_name):
        e = _to_en_term(t)
        if e and e not in out:
            out.append(e)
    for t in (keyword, product_name):
        s = str(t or "").strip()
        if _has_zh(s) and not _to_en_term(s) and s not in out:
            out.append(s)
    return out


# --------------------------------------------------------------------------
# 小工具
# --------------------------------------------------------------------------
def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _num(v: Any) -> float | None:
    try:
        n = float(str(v).replace(",", ""))
        return n if n > 0 else None
    except (TypeError, ValueError):
        return None


def _strip_html(text: Any) -> str:
    s = html_lib.unescape(re.sub(r"<[^>]+>", " ", str(text or "")))
    return re.sub(r"\s+", " ", s).strip()


def _abs_url(u: Any, base: str = "https://www.alibaba.com") -> str:
    s = str(u or "").strip()
    if not s:
        return ""
    if s.startswith("//"):
        return "https:" + s
    if s.startswith("/"):
        return base.rstrip("/") + s
    if s.startswith("http://") or s.startswith("https://"):
        return s
    return ""


def _parse_price_range(text: Any) -> tuple[float | None, float | None]:
    vals = []
    for m in re.findall(r"\d[\d,]*(?:\.\d+)?", str(text or "")):
        try:
            v = float(m.replace(",", ""))
            if v > 0:
                vals.append(v)
        except ValueError:
            pass
    if not vals:
        return None, None
    return min(vals), max(vals)


def _parse_int(text: Any) -> int | None:
    m = re.search(r"(\d[\d,]*)", str(text or ""))
    if not m:
        return None
    try:
        v = int(m.group(1).replace(",", ""))
        return v if v > 0 else None
    except ValueError:
        return None


def _currency_of(text: Any, default: str = "USD") -> str:
    s = str(text or "")
    if "¥" in s or "￥" in s or "CNY" in s.upper() or "RMB" in s.upper():
        return "CNY"
    if "$" in s or "USD" in s.upper():
        return "USD"
    if "€" in s or "EUR" in s.upper():
        return "EUR"
    if "£" in s or "GBP" in s.upper():
        return "GBP"
    return default


def _to_cny(unit: float | None, cur: str, fx_rate: float | None) -> float | None:
    if unit is None:
        return None
    c = (cur or "").upper()
    if c == "CNY":
        return round(unit, 2)
    if c == "USD" and fx_rate and fx_rate > 0:
        return round(unit * fx_rate, 2)
    return None


def _block_kind(html: str, final_url: str = "", login_marker: str = "") -> str:
    low = (html or "").lower()
    login_markers = ("login.1688.com", "login.alibaba.com") + ((login_marker.lower(),) if login_marker else ())
    if any(marker in low or marker in str(final_url or "").lower() for marker in login_markers):
        return "login_required"
    if any(k in low for k in BLOCK_MARKERS):
        return "blocked"
    return ""


def _cfg(key: str, default: Any = None) -> Any:
    return config.CRAWLER.get(key, default)


def _proxy() -> str:
    return str(_cfg("supplier_proxy", "") or "").strip()


def _client(timeout: float) -> "httpx.Client":
    if httpx is None:
        raise RuntimeError("未安装 httpx，无法抓取 1688 / Alibaba.com（pip install httpx beautifulsoup4）")
    kwargs: dict[str, Any] = {
        "timeout": timeout, "follow_redirects": True,
        "headers": {
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        },
    }
    if _proxy():
        kwargs["proxy"] = _proxy()
    return httpx.Client(**kwargs)


def _run_with_deadline(fn, timeout: float) -> dict[str, Any]:
    box: dict[str, Any] = {}

    def _worker() -> None:
        try:
            box["v"] = fn()
        except Exception as exc:  # noqa: BLE001
            box["v"] = {"ok": False, "status": "error", "items": [],
                        "error": f"{type(exc).__name__}: {str(exc)[:140]}"}

    th = threading.Thread(target=_worker, daemon=True)
    th.start()
    th.join(timeout)
    if th.is_alive():
        return {"ok": False, "status": "timeout", "items": [], "error": f"抓取超时（>{timeout:g}s）"}
    return box.get("v") or {"ok": False, "status": "error", "items": [], "error": "抓取无返回"}


# --------------------------------------------------------------------------
# 缓存
# --------------------------------------------------------------------------
def _cache_path(key: str) -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha1(f"suppliers|{key}".encode("utf-8")).hexdigest()[:20]
    return CACHE_DIR / f"suppliers_{h}.json"


def _cache_get(key: str) -> dict[str, Any] | None:
    fp = _cache_path(key)
    if not fp.exists():
        return None
    try:
        raw = json.loads(fp.read_text(encoding="utf-8"))
        ttl_ok = max(60.0, float(_cfg("supplier_cache_minutes", 30) or 30) * 60)
        ttl_fail = 300.0
        ttl = ttl_ok if raw.get("ok") else ttl_fail
        ts = float(raw.get("_cache_ts") or 0)
        if ts and time.time() - ts < ttl:
            raw.pop("_cache_ts", None)
            return raw
    except Exception:  # noqa: BLE001
        return None
    return None


def _cache_put(key: str, payload: dict[str, Any]) -> None:
    try:
        data = dict(payload)
        data["_cache_ts"] = time.time()
        _cache_path(key).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def clear_cache() -> int:
    """清除供应商实时寻源缓存（页面「同步」/ /api/refresh?scope=crawler 可触发）。"""
    n = 0
    if CACHE_DIR.exists():
        for p in CACHE_DIR.glob("suppliers_*.json"):
            try:
                p.unlink()
                n += 1
            except OSError:
                pass
    return n


# --------------------------------------------------------------------------
# Alibaba.com：countrysearch 公开页 → window._PAGE_DATA_
# --------------------------------------------------------------------------
def _alibaba_url(term: str) -> str:
    slug = term.strip().lower().replace(" ", "-")
    return f"https://www.alibaba.com/countrysearch/CN/{quote(slug, safe='')}.html"


def _alibaba_items(html: str, limit: int, fx_rate: float | None, keyword: str = "") -> tuple[list[dict], int]:
    m = re.search(r"window\._PAGE_DATA_\s*=\s*", html or "")
    data: dict[str, Any] | None = None
    if m:
        try:
            data, _ = json.JSONDecoder().raw_decode(html[m.end():])
        except Exception:  # noqa: BLE001
            data = None
    if not isinstance(data, dict):
        return [], 0
    products = data.get("products") or {}
    items = products.get("items") or []
    total = int(products.get("totalCount") or 0)
    out: list[dict] = []
    for it in items:
        if len(out) >= limit:
            break
        if not isinstance(it, dict):
            continue
        supplier = it.get("supplier") or {}
        review = it.get("review") or {}
        title = _strip_html(it.get("title"))
        sup_name = _strip_html(supplier.get("name"))
        if not title or not sup_name:
            continue
        price_text = str(it.get("price") or "").strip()
        unit, unit_max = _parse_price_range(price_text)
        cur = _currency_of(price_text, "USD")
        sid = str(it.get("id") or "").strip()
        sup_url = _abs_url(supplier.get("href"))
        host = ""
        mh = re.search(r"//([a-z0-9-]+)\.", sup_url)
        if mh:
            host = mh.group(1)
        years = supplier.get("years")
        try:
            years = int(years) if years not in (None, "") else None
        except (TypeError, ValueError):
            years = None
        trade = bool(supplier.get("tradeAssurance"))
        order_count = supplier.get("orderCount")
        try:
            order_count = int(order_count) if order_count not in (None, "") else None
        except (TypeError, ValueError):
            order_count = None
        rating = review.get("score")
        try:
            rating = float(rating) if rating not in (None, "") else None
        except (TypeError, ValueError):
            rating = None
        reviews = review.get("count")
        try:
            reviews = int(reviews) if reviews not in (None, "") else None
        except (TypeError, ValueError):
            reviews = None
        out.append({
            "source": "alibaba", "source_label": "Alibaba.com", "source_kind": "alibaba_realtime",
            "quote_no": f"ALI-{sid}" if sid else f"ALI-{abs(hash(title)) % 1000000}",
            "supplier_name": sup_name,
            "supplier_code": f"ALI-{host or sid or (abs(hash(sup_name)) % 1000000)}",
            "supplier_level": f"{years} 年" if years else "Alibaba 供应商",
            "supplier_status": "Trade Assurance" if trade else "平台展示",
            "sku": "", "product_name": title,
            "unit_price": unit, "unit_price_max": unit_max, "price_text": price_text or (f"${unit}" if unit is not None else ""),
            "currency": cur, "unit_price_cny": _to_cny(unit, cur, fx_rate),
            "moq": _parse_int(it.get("moq")), "moq_text": str(it.get("moq") or "").strip(),
            "lead_days": None, "valid_from": None, "valid_to": None, "version": None,
            "enabled": True, "status": "realtime", "status_label": "实时线索",
            "location": str(supplier.get("country") or "").strip(),
            "rating": rating, "reviews": reviews,
            "orders": order_count, "years": years, "trade_assurance": trade,
            "product_url": _abs_url(it.get("url")), "supplier_url": sup_url,
            "match_type": "keyword", "fetched_at": _now(),
        })
    return out, total


def parse_alibaba_html(html: str, limit: int = 8, fx_rate: float | None = None, keyword: str = "") -> list[dict]:
    """解析 Alibaba.com countrysearch 页面（供测试与手动核验使用）。"""
    return _alibaba_items(html, limit, fx_rate, keyword)[0]


def _fetch_alibaba(keyword: str, fallback_keyword: str, limit: int, fx_rate: float | None) -> dict[str, Any]:
    terms = _en_terms(keyword, fallback_keyword)
    if not terms:
        return {"ok": False, "status": "error", "items": [], "error": "缺少搜索关键词"}
    timeout = float(_cfg("supplier_timeout", 15) or 15)
    last_err = ""
    last_url = ""
    for term in terms:
        url = _alibaba_url(term)
        last_url = url
        try:
            with _client(timeout) as c:
                r = c.get(url, headers={"Referer": "https://www.alibaba.com/"})
        except Exception as exc:  # noqa: BLE001
            last_err = f"{type(exc).__name__}: {str(exc)[:100]}"
            continue
        html = r.text
        block = _block_kind(html, str(r.url))
        if block:
            return {"ok": False, "status": block, "items": [], "url": url, "http_status": r.status_code,
                    "error": "Alibaba.com 返回安全验证页（未绕过）"}
        if r.status_code != 200:
            last_err = f"HTTP {r.status_code}"
            continue
        items, total = _alibaba_items(html, limit, fx_rate, term)
        if items:
            return {"ok": True, "status": "ok", "items": items, "url": url, "http_status": r.status_code,
                    "total": total, "term": term, "error": None}
        last_err = "页面未解析到商品"
    return {"ok": False, "status": "empty", "items": [], "url": last_url,
            "error": last_err or "未匹配到商品"}


# --------------------------------------------------------------------------
# 1688：公开 chanpin 页（需要用户本人登录态 Cookie；不绕过登录/验证）
# --------------------------------------------------------------------------
def _zh_keyword(*terms: str) -> str:
    for t in terms:
        z = _to_zh_term(t)
        if z:
            return z
    return ""


def _url_1688(keyword_zh: str) -> str:
    hx = keyword_zh.encode("gbk", errors="ignore").hex().upper()
    return f"https://www.1688.com/chanpin/-{hx}.html"


def _cookie_1688() -> str:
    c = str(_cfg("supplier_1688_cookie", "") or "").strip()
    if not c:
        fp = str(_cfg("supplier_1688_cookie_file", "") or "").strip()
        p = Path(fp) if fp else (config.DATA_DIR / "crawler_cookies" / "1688.txt")
        try:
            if p.is_file():
                c = p.read_text(encoding="utf-8", errors="ignore").strip()
        except OSError:
            c = ""
    if c.lower().startswith("cookie:"):
        c = c[7:].strip()
    return c


def _1688_cards(html: str, limit: int) -> list[dict]:
    if BeautifulSoup is None:
        return []
    soup = BeautifulSoup(html or "", "html.parser")
    cards = soup.select("li[offerid], li[offerId]")
    if not cards:
        cards = soup.select("li[data-offerid]")
    out: list[dict] = []
    for c in cards:
        if len(out) >= limit:
            break
        offerid = str(c.get("offerid") or c.get("offerId") or c.get("data-offerid") or "").strip()
        if not offerid:
            continue
        title_el = c.select_one(".sm-offerShopwindow-title, .sm-offerShopwindow-titleLink")
        title = _strip_html(title_el.get_text(" ", strip=True)) if title_el else ""
        price_el = c.select_one(".su-price, .sm-offerShopwindow-price")
        price_text = _strip_html(price_el.get_text(" ", strip=True)) if price_el else ""
        pm = re.search(r"[¥￥]\s*[\d,.]+", price_text)
        if pm:
            price_text = pm.group(0).replace("￥", "¥").strip()
        unit, _unit_max = _parse_price_range(price_text)
        company_el = c.select_one(".sm-previewCompany, .sm-offerShopwindow-company a")
        company = _strip_html(company_el.get_text(" ", strip=True)) if company_el else ""
        company_box = c.select_one(".sm-offerShopwindow-company")
        company_box_text = _strip_html(company_box.get_text(" ", strip=True)) if company_box else company
        years = _parse_int(re.search(r"(\d+)\s*年", company_box_text).group(1)) if re.search(r"(\d+)\s*年", company_box_text) else None
        trade_el = c.select_one(".sm-offerShopwindow-trade")
        trade_text = _strip_html(trade_el.get_text(" ", strip=True)) if trade_el else ""
        orders = _parse_int(re.search(r"成交\s*([\d,]+)", trade_text).group(1)) if re.search(r"成交\s*([\d,]+)", trade_text) else None
        loc_el = c.select_one(".sm-offerShopwindow-summary, .sm-offerShopwindow-foot")
        location = _strip_html(loc_el.get_text(" ", strip=True)) if loc_el else ""
        img_el = c.select_one("img")
        image = ""
        if img_el:
            image = str(img_el.get("src") or img_el.get("data-src") or "").strip()
        if not title:
            continue
        supplier_name = company or "1688 商家"
        out.append({
            "source": "1688", "source_label": "1688", "source_kind": "1688_realtime",
            "quote_no": f"1688-{offerid}",
            "supplier_name": supplier_name,
            "supplier_code": f"1688-{offerid}",
            "supplier_level": "1688 商家",
            "supplier_status": ("1688 商家" + (f" · {years} 年" if years else "")),
            "sku": "", "product_name": title,
            "unit_price": unit, "unit_price_max": None,
            "price_text": price_text or (f"¥{unit}" if unit is not None else ""),
            "currency": "CNY", "unit_price_cny": _to_cny(unit, "CNY", None),
            "moq": None, "moq_text": "",
            "lead_days": None, "valid_from": None, "valid_to": None, "version": None,
            "enabled": True, "status": "realtime", "status_label": "实时线索",
            "location": location, "rating": None, "reviews": None,
            "orders": orders, "years": years, "trade_assurance": None,
            "product_url": f"https://detail.1688.com/offer/{offerid}.html",
            "supplier_url": _abs_url(company_el.get("href"), "https://www.1688.com") if company_el else "", "image": image,
            "match_type": "keyword", "fetched_at": _now(),
        })
    return out


def parse_1688_html(html: str, limit: int = 8) -> list[dict]:
    """解析 1688 chanpin 页商品卡（供测试与手动核验使用）。"""
    return _1688_cards(html, limit)


def _fetch_1688(keyword_zh: str, limit: int) -> dict[str, Any]:
    if not keyword_zh:
        return {"ok": False, "status": "skipped", "items": [], "url": "",
                "error": "1688 需要中文关键词（英文关键词可在问题中给出 ERP SKU，自动使用商品中文名）"}
    url = _url_1688(keyword_zh)
    cookie = _cookie_1688()
    if not cookie:
        return {"ok": False, "status": "login_required", "items": [], "url": url,
                "error": "1688 搜索需要登录 Cookie；请配置 SUPPLIER_1688_COOKIE 或 data/crawler_cookies/1688.txt"}
    timeout = float(_cfg("supplier_timeout", 15) or 15)
    try:
        with _client(timeout) as c:
            r = c.get(url, headers={"Cookie": cookie, "Referer": "https://www.1688.com/"})
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "status": "error", "items": [], "url": url,
                "error": f"{type(exc).__name__}: {str(exc)[:120]}"}
    html = r.text
    block = _block_kind(html, str(r.url), login_marker="login.1688.com")
    if block:
        return {"ok": False, "status": block, "items": [], "url": str(r.url), "http_status": r.status_code,
                "error": ("1688 需要登录态（Cookie 缺失或已过期）" if block == "login_required"
                          else "1688 返回安全验证页（未绕过）")}
    if r.status_code != 200:
        return {"ok": False, "status": "error", "items": [], "url": url, "http_status": r.status_code,
                "error": f"HTTP {r.status_code}"}
    items = _1688_cards(html, limit)
    if items:
        return {"ok": True, "status": "ok", "items": items, "url": url, "http_status": r.status_code,
                "total": len(items), "term": keyword_zh, "error": None}
    return {"ok": False, "status": "empty", "items": [], "url": url, "http_status": r.status_code,
            "error": "页面未解析到商品卡（1688 页面结构可能已变更）"}


# --------------------------------------------------------------------------
# 聚合入口
# --------------------------------------------------------------------------
def search(keyword: str, product_name: str = "", fx_rate: float | None = None,
           limit: int | None = None, force: bool = False,
           platforms: list[str] | None = None) -> dict[str, Any]:
    """实时搜索 1688 / Alibaba.com 供应商线索，返回结构化候选与各来源状态。

    返回：{"ok": bool, "items": [...], "sources": {"alibaba": {...}, "1688": {...}},
           "degraded": bool, "errors": [...], "fetched_at": "...", "from_cache": bool}
    """
    keyword = str(keyword or "").strip()
    product_name = str(product_name or "").strip()
    limit = int(limit or _cfg("supplier_limit", 8) or 8)
    limit = max(1, min(limit, 20))
    now = _now()
    if not keyword:
        return {"ok": False, "items": [], "sources": {}, "degraded": True, "errors": ["缺少关键词"],
                "fetched_at": now, "from_cache": False}
    if not bool(_cfg("supplier_enabled", True)):
        return {"ok": False, "items": [], "sources": {
                    "alibaba": {"ok": False, "status": "disabled", "count": 0, "error": "SUPPLIER_CRAWL=0"},
                    "1688": {"ok": False, "status": "disabled", "count": 0, "error": "SUPPLIER_CRAWL=0"}},
                "degraded": False, "errors": [], "fetched_at": now, "from_cache": False}
    cookie = _cookie_1688()
    want_platforms = [str(x).strip().lower().replace("alibaba.com", "alibaba") for x in (platforms or []) if str(x).strip()]
    want_alibaba = not want_platforms or "alibaba" in want_platforms or "阿里巴巴" in want_platforms
    want_1688 = not want_platforms or "1688" in want_platforms
    cache_params = {
        "keyword": keyword, "product_name": product_name, "limit": limit, "fx_rate": fx_rate,
        "want_alibaba": want_alibaba, "want_1688": want_1688,
        "alibaba_enabled": bool(_cfg("supplier_alibaba_enabled", True)),
        "1688_enabled": bool(_cfg("supplier_1688_enabled", True)),
        "cookie_version": hashlib.sha256(cookie.encode("utf-8")).hexdigest(),
        # 搜索词解析版本：中文/英文互译规则变化后不复用旧缓存里的错误搜索词
        "terms_version": 2,
        "zh_terms": _zh_terms(keyword, product_name),
        "en_terms": _en_terms(keyword, product_name),
    }
    key = json.dumps(cache_params, ensure_ascii=False, sort_keys=True)
    if not force:
        hit = _cache_get(key)
        if hit is not None:
            hit["from_cache"] = True
            return hit

    zh_terms = _zh_terms(keyword, product_name)
    zh_kw = zh_terms[0] if zh_terms else ""
    timeout = float(_cfg("supplier_timeout", 15) or 15)
    sources: dict[str, dict] = {}
    all_items: list[dict] = []

    # Alibaba.com（公开 countrysearch 页；无需登录，搜索词优先英文）
    if want_alibaba and bool(_cfg("supplier_alibaba_enabled", True)):
        alibaba_terms = _en_terms(keyword, product_name)
        res = _run_with_deadline(lambda: _fetch_alibaba(keyword, product_name, limit, fx_rate), timeout)
        a_items = [x for x in (res.pop("items", []) or []) if isinstance(x, dict)]
        sources["alibaba"] = {"ok": bool(res.get("ok")), "status": res.get("status", "error"),
                              "count": len(a_items), "url": res.get("url", ""),
                              "total": res.get("total"),
                              "term": res.get("term") or (alibaba_terms[0] if alibaba_terms else keyword),
                              "terms_tried": alibaba_terms,
                              "error": res.get("error"), "fetched_at": now}
        all_items.extend(a_items)
    else:
        sources["alibaba"] = {"ok": False, "status": "disabled" if not want_alibaba else "disabled", "count": 0,
                              "error": "未选择 Alibaba 平台" if not want_alibaba else "ALIBABA_CRAWL=0"}

    # 1688（需要用户本人登录 Cookie；无 Cookie 直接如实降级，不发请求绕过）
    if want_1688 and bool(_cfg("supplier_1688_enabled", True)):
        if not zh_kw:
            sources["1688"] = {"ok": False, "status": "skipped", "count": 0, "url": "",
                               "error": "1688 需要中文关键词（可提供 ERP SKU，自动使用商品中文名）"}
        elif not cookie:
            sources["1688"] = {"ok": False, "status": "login_required", "count": 0,
                               "url": _url_1688(zh_kw), "term": zh_kw, "terms_tried": zh_terms,
                               "error": "1688 搜索需要登录 Cookie；请配置 SUPPLIER_1688_COOKIE 或 data/crawler_cookies/1688.txt"}
        else:
            res: dict[str, Any] = {}
            for zt in zh_terms:
                res = _run_with_deadline(lambda zt=zt: _fetch_1688(zt, limit), timeout)
                if res.get("ok"):
                    break
            c_items = [x for x in (res.pop("items", []) or []) if isinstance(x, dict)]
            sources["1688"] = {"ok": bool(res.get("ok")), "status": res.get("status", "error"),
                               "count": len(c_items), "url": res.get("url", ""),
                               "term": res.get("term") or zh_kw, "terms_tried": zh_terms,
                               "error": res.get("error"), "fetched_at": now}
            all_items.extend(c_items)
    else:
        sources["1688"] = {"ok": False, "status": "disabled", "count": 0,
                           "error": "未选择 1688 平台" if not want_1688 else "ALIBABA_1688_CRAWL=0"}

    all_items.sort(key=lambda x: (x.get("unit_price_cny") is None,
                                  x.get("unit_price_cny") if x.get("unit_price_cny") is not None else 1e18))
    enabled_sources = [k for k, v in sources.items() if v.get("status") not in ("disabled", "skipped")]
    degraded = bool(enabled_sources) and any(not sources[k].get("ok") for k in enabled_sources)
    errors = [f"{k}: {v.get('error')}" for k, v in sources.items() if v.get("error")]
    out = {"ok": bool(all_items), "items": all_items, "sources": sources, "degraded": degraded,
           "errors": errors, "fetched_at": now, "from_cache": False, "keyword": keyword,
           "keyword_1688": zh_kw, "limit": limit}
    _cache_put(key, out)
    return out


# --------------------------------------------------------------------------
# 供应侧类目/细分方向：复用 1688 / Alibaba.com 搜索结果，按标题词聚类（启发式）
# --------------------------------------------------------------------------
_DIRECTION_STOP = {
    "the", "and", "for", "with", "new", "hot", "sale", "best", "good", "high", "quality", "factory",
    "wholesale", "cheap", "custom", "logo", "amazon", "from", "pcs", "piece", "pieces", "set", "kit",
}


def _direction_terms(title: str, avoid: set[str]) -> set[str]:
    """从平台商品标题提取细分方向候选词（英文单词 + 中文 2/3 字片段），去除种子词本身。"""
    low = (title or "").lower()
    for a in sorted(avoid, key=len, reverse=True):
        if a and len(a) >= 2:
            low = low.replace(a, " ")
    terms: set[str] = set()
    for w in re.findall(r"[a-z]{3,}", low):
        if w not in _DIRECTION_STOP:
            terms.add(w)
    for seg in re.findall(r"[一-鿿]+", low):
        for n in (2, 3):
            for i in range(len(seg) - n + 1):
                g = seg[i:i + n]
                if g not in avoid and not any(g in a or a in g for a in avoid if len(a) >= 2):
                    terms.add(g)
    return terms


def _price_summary(prices: list[float]) -> dict[str, Any]:
    ps = sorted(p for p in prices if p is not None and p > 0)
    if not ps:
        return {"count": 0, "min_cny": None, "max_cny": None, "avg_cny": None}
    return {"count": len(ps), "min_cny": round(ps[0], 2), "max_cny": round(ps[-1], 2),
            "avg_cny": round(sum(ps) / len(ps), 2)}


def _platform_category(key: str, label: str, src: dict[str, Any], items: list[dict],
                       keyword: str, product_name: str) -> dict[str, Any]:
    term = str(src.get("term") or keyword or "")
    avoid = {t for t in re.findall(r"[a-z]{2,}|[一-鿿]{2,}", f"{keyword} {product_name} {term}".lower())}
    docs = []
    for it in items:
        title = str(it.get("product_name") or "").strip()
        docs.append((it, _direction_terms(title, avoid)))
    freq: dict[str, int] = {}
    for _, terms in docs:
        for t in terms:
            freq[t] = freq.get(t, 0) + 1
    picked = [t for t, c in sorted(freq.items(), key=lambda kv: (-kv[1], kv[0])) if c >= 2][:6]
    if not picked and freq:
        picked = [t for t, _ in sorted(freq.items(), key=lambda kv: (-kv[1], kv[0]))[:3]]
    nodes = []
    for term in picked:
        hit = [it for it, terms in docs if term in terms]
        prices = [it.get("unit_price_cny") for it in hit if it.get("unit_price_cny") is not None]
        nodes.append({
            "name": term, "item_count": len(hit),
            "price": _price_summary(prices),
            "examples": [{"title": it.get("product_name") or "", "url": it.get("product_url") or "",
                          "supplier_name": it.get("supplier_name") or "", "price_text": it.get("price_text") or ""}
                         for it in hit[:3]],
        })
    brief = [{"title": it.get("product_name") or "", "price_text": it.get("price_text") or "",
              "unit_price_cny": it.get("unit_price_cny"), "moq": it.get("moq"),
              "supplier_name": it.get("supplier_name") or "", "product_url": it.get("product_url") or "",
              "supplier_url": it.get("supplier_url") or ""} for it in items[:10]]
    return {
        "key": key, "label": label,
        "ok": bool(src.get("ok")) and bool(items),
        "status": src.get("status") or ("ok" if items else "empty"),
        "error": src.get("error"),
        "term": src.get("term") or keyword,
        "terms_tried": src.get("terms_tried") or [],
        "url": src.get("url") or "",
        "item_count": len(items),
        "price": _price_summary([it.get("unit_price_cny") for it in items]),
        "nodes": nodes, "items": brief,
    }


def category_overview(keyword: str, product_name: str = "", fx_rate: float | None = None,
                      limit: int | None = None, force: bool = False) -> dict[str, Any]:
    """1688 / Alibaba.com 平台类目线索：复用供应商搜索，按商品标题聚类出细分方向（启发式）。

    说明：两平台公开搜索页不提供稳定的官方类目路径，因此节点来自平台商品标题分词，
    只代表当前搜索样本的细分方向线索，需在平台内人工核对类目。
    """
    res = search(keyword, product_name=product_name, fx_rate=fx_rate, limit=limit, force=force)
    sources = res.get("sources") or {}
    items = [it for it in (res.get("items") or []) if isinstance(it, dict)]
    platforms: dict[str, dict[str, Any]] = {}
    for key, label in (("1688", "1688"), ("alibaba", "Alibaba.com")):
        src = sources.get(key) or {"ok": False, "status": "no_data", "error": "平台未返回数据"}
        p_items = [it for it in items if it.get("source") == key]
        platforms[key] = _platform_category(key, label, src, p_items, keyword, product_name)
    errors = list(res.get("errors") or [])
    return {
        "ok": any(p["ok"] for p in platforms.values()),
        "platforms": platforms, "degraded": bool(res.get("degraded")),
        "errors": errors, "fetched_at": res.get("fetched_at"), "from_cache": bool(res.get("from_cache")),
        "note": "平台节点由公开搜索页商品标题分词聚合（启发式），非平台官方类目路径，仅作供应侧细分方向参考",
    }
