# -*- coding: utf-8 -*-
"""选品调研九步流程编排（对应《01_选品调研九步流程业务说明》）。

市场概览 → 趋势分析 → 类目穿透 → 竞品分析 → 评论分析 → 关键词研究 → 利润测算 → 供应商寻源 → 综合评分

数据来源：
- 外部：Amazon 搜索（amazon_crawler_app.py 解析逻辑）、Google Trends（google_trends_demo.py 计算逻辑）；
- 内部：ERP 商品主数据、供应商与报价、库存、汇率（真实数据，只读）；
- 当外部爬虫不可用（限流/验证码/网络受限）时，阶段如实标记失败/低置信度并继续；
  市场/竞品阶段在提供 ERP SKU 时使用「ERP 同类目商品」作为替代样本并显著降权标记，不伪装成 Amazon 数据。
流程规则：趋势下行 → 提前终止；利润率低于目标 25% → 提前终止。
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
import statistics
import threading
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from shared.infrastructure import config
from contexts.selection.infrastructure import erp_repository as ds
from shared.infrastructure.erp import ERPError
from contexts.selection.infrastructure import amazon as amazon_mod
from contexts.selection.domain import fees as fee_mod
from contexts.selection.infrastructure import trends as trends_mod
from contexts.selection.infrastructure import research_store
from contexts.selection.infrastructure import suppliers_crawl
from contexts.selection.infrastructure import reviews as reviews_mod

RESEARCH_DIR = config.CACHE_DIR / "research"
STAGE_NAMES = [
    ("market", "市场概览", "目标关键词的市场大致有多大，价格和品牌格局如何？"),
    ("trend", "趋势分析", "需求是在增长、稳定还是下滑，是否存在季节性？"),
    ("category", "类目穿透", "产品可能归属哪些细分类目，细分方向和类目层级是什么？"),
    ("competitor", "竞品分析", "当前主要对手是谁，价格、口碑和商品页面呈现如何？"),
    ("review", "评论分析", "消费者认可哪些卖点，常见抱怨和产品改进机会是什么？"),
    ("keyword", "关键词研究", "消费者可能用哪些相关词搜索，哪些词适合定位与推广？"),
    ("profit", "利润测算", "按假设售价和成本销售，扣除主要费用后是否仍有利润？"),
    ("supplier", "供应商寻源", "是否存在可进一步询价和核验的货源，报价与起订条件是否匹配？"),
    ("score", "综合评分", "综合需求、趋势、竞争、利润和供应链条件形成初步判断"),
]


# --------------------------------------------------------------------------
# FR-017：九步调研实时阶段进度（内存态，按 progress_id 由前端轮询）
# --------------------------------------------------------------------------
_PROGRESS_LOCK = threading.RLock()
_PROGRESS: dict[str, dict[str, Any]] = {}
_PROGRESS_TTL = 3600.0


def _progress_new(pid: str) -> dict[str, Any]:
    now = time.time()
    return {
        "progress_id": pid, "status": "pending", "current": None,
        "steps": [{"key": k, "index": i + 1, "name": n, "question": q,
                   "status": "pending", "result_status": None, "summary": "", "error": None}
                  for i, (k, n, q) in enumerate(STAGE_NAMES)],
        "run_id": None, "abort_reason": None, "error": None,
        "started_at": now, "updated_at": now,
    }


def _progress_map_status(result_status: str | None) -> str:
    if result_status == "skipped":
        return "skipped"
    if result_status == "failed":
        return "failed"
    return "completed"


def progress_start(pid: str | None) -> None:
    if not pid:
        return
    now = time.time()
    with _PROGRESS_LOCK:
        # 清理过期记录，避免内存无限增长
        for old in [k for k, v in _PROGRESS.items() if now - float(v.get("updated_at") or 0) > _PROGRESS_TTL]:
            _PROGRESS.pop(old, None)
        rec = _progress_new(str(pid))
        rec["status"] = "running"
        _PROGRESS[str(pid)] = rec


def progress_mark(pid: str | None, key: str, status: str, summary: str = "",
                  error: str | None = None, result_status: str | None = None) -> None:
    if not pid:
        return
    with _PROGRESS_LOCK:
        rec = _PROGRESS.get(str(pid))
        if not rec:
            return
        for step in rec.get("steps") or []:
            if step.get("key") == key:
                step["status"] = status
                if result_status is not None:
                    step["result_status"] = result_status
                if summary:
                    step["summary"] = summary[:200]
                step["error"] = str(error)[:200] if error else None
                break
        rec["status"] = "running"
        if status == "running":
            rec["current"] = key
        rec["updated_at"] = time.time()


def progress_mark_stage(pid: str | None, stage: dict[str, Any]) -> None:
    if not pid:
        return
    result_status = str(stage.get("status") or "")
    progress_mark(pid, str(stage.get("key") or ""), _progress_map_status(result_status),
                  str(stage.get("summary") or ""), stage.get("error"), result_status)


def progress_finish(pid: str | None, result: dict[str, Any]) -> None:
    if not pid:
        return
    with _PROGRESS_LOCK:
        rec = _PROGRESS.get(str(pid))
        if not rec:
            return
        by_key = {str(s.get("key")): s for s in result.get("stages") or [] if isinstance(s, dict)}
        for step in rec.get("steps") or []:
            stage = by_key.get(str(step.get("key")))
            if not stage:
                continue
            rs = str(stage.get("status") or "")
            step["status"] = _progress_map_status(rs)
            step["result_status"] = rs
            step["summary"] = str(stage.get("summary") or "")[:200]
            step["error"] = str(stage.get("error"))[:200] if stage.get("error") else None
        rec["status"] = "completed" if result.get("status") == "completed" else "aborted"
        rec["run_id"] = result.get("run_id")
        rec["abort_reason"] = result.get("abort_reason")
        rec["current"] = None
        rec["updated_at"] = time.time()


def progress_fail(pid: str | None, error: str) -> None:
    if not pid:
        return
    with _PROGRESS_LOCK:
        rec = _PROGRESS.get(str(pid))
        if not rec:
            return
        cur = rec.get("current")
        for step in rec.get("steps") or []:
            if step.get("key") == cur and step.get("status") == "running":
                step["status"] = "failed"
                step["result_status"] = "failed"
                step["error"] = str(error)[:200]
        rec["status"] = "failed"
        rec["error"] = str(error)[:300]
        rec["current"] = None
        rec["updated_at"] = time.time()


def get_progress(pid: str) -> dict[str, Any]:
    key = str(pid or "").strip()
    with _PROGRESS_LOCK:
        rec = _PROGRESS.get(key)
        if not rec:
            out = _progress_new(key or "unknown")
            out["status"] = "pending"
            return out
        # 返回拷贝，避免调用方修改内部状态
        return json.loads(json.dumps(rec, ensure_ascii=False, default=str))


# --------------------------------------------------------------------------
# 小工具
# --------------------------------------------------------------------------
def _clip(x: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, x))


def _num(v, default=None):
    try:
        if v is None or v == "":
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def _tokens(text: str) -> set[str]:
    text = (text or "").lower()
    toks = set()
    for t in re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]+", text):
        if len(t) >= 2:
            toks.add(t)
        if re.match(r"[\u4e00-\u9fff]", t) and len(t) >= 2:
            for i in range(len(t) - 1):
                toks.add(t[i:i + 2])
    return toks


def _stage(key: str, status: str, source: str = "", confidence: str = "", summary: str = "",
           highlights: list | None = None, data: dict | None = None, notes: list | None = None, error: str | None = None) -> dict:
    idx = [k for k, _, _ in STAGE_NAMES].index(key) + 1
    name, question = next((n, q) for k, n, q in STAGE_NAMES if k == key)
    return {"key": key, "index": idx, "name": name, "question": question, "status": status, "source": source,
            "confidence": confidence, "summary": summary, "highlights": highlights or [], "data": data or {},
            "notes": notes or [], "error": error}


def _skipped(key: str, reason: str) -> dict:
    idx = [k for k, _, _ in STAGE_NAMES].index(key) + 1
    name, question = next((n, q) for k, n, q in STAGE_NAMES if k == key)
    return {"key": key, "index": idx, "name": name, "question": question, "status": "skipped", "source": "",
            "confidence": "", "summary": reason, "highlights": [], "data": {}, "notes": [], "error": None}


def _price_stats(prices: list[float]) -> dict:
    ps = sorted(p for p in prices if p is not None and p > 0)
    if not ps:
        return {"count": 0, "min": None, "max": None, "mean": None, "median": None, "stdev": None}
    return {"count": len(ps), "min": round(ps[0], 2), "max": round(ps[-1], 2),
            "mean": round(sum(ps) / len(ps), 2), "median": round(statistics.median(ps), 2),
            "stdev": round(statistics.pstdev(ps), 2) if len(ps) > 1 else 0.0}


def _confidence_from_sample(n: int) -> str:
    if n >= 30:
        return "High"
    if n >= 15:
        return "Medium"
    if n >= 3:
        return "Low"
    return "Low"


# --------------------------------------------------------------------------
# 第 1 步：市场概览
# --------------------------------------------------------------------------
def _cur_sym(cur: str) -> str:
    return {"CNY": "¥", "USD": "$", "GBP": "£", "EUR": "€", "JPY": "¥"}.get((cur or "").upper(), "$" if not cur else cur + " ")


def _norm_amazon(items: list[dict], marketplace: str = "US") -> list[dict]:
    out = []
    default_currency = {"US": "USD", "UK": "GBP", "DE": "EUR", "JP": "JPY", "CA": "CAD"}.get((marketplace or "US").upper(), "USD")
    for it in items:
        title = it.get("商品标题") or ""
        raw_price = str(it.get("价格") or "").replace(",", "").replace("..", ".")
        mp = re.search(r"\d+(?:\.\d{1,2})?", raw_price)
        price = float(mp.group(0)) if mp else None
        fallback_cur = "JPY" if ((marketplace or "").upper() == "JP" and any(x in raw_price for x in ("¥", "￥"))) else \
                       ("CNY" if any(x in raw_price for x in ("CNY", "¥", "￥")) else default_currency)
        cur = it.get("货币") or fallback_cur
        rating = None
        m = re.search(r"(\d+(?:\.\d+)?)", str(it.get("评分") or ""))
        if m:
            rating = float(m.group(1))
        rev_raw = str(it.get("评论数") or "").replace(",", "")
        m2 = re.search(r"(\d+(?:\.\d+)?)([KkMm万]?)", rev_raw)
        reviews = None
        if m2:
            v = float(m2.group(1)); u = m2.group(2).lower()
            v *= 1000 if u == "k" else 1_000_000 if u == "m" else 10000 if u == "万" else 1
            reviews = int(round(v))
        low = title.lower()
        url = it.get("商品链接") or ""
        if not url and it.get("ASIN"):
            url = f"https://www.amazon.com/dp/{it.get('ASIN')}"
        out.append({"id": it.get("ASIN"), "title": title, "price": price, "currency": cur, "rating": rating,
                    "reviews": reviews, "brand": amazon_mod._brand_from_title(title) if hasattr(amazon_mod, "_brand_from_title") else (title.split()[0] if title else "未知"),
                    "url": url, "image": it.get("商品图片") or "",
                    "is_new": ("new" in low or "2026" in low or "2025" in low), "source": "amazon"})
    return out


def _norm_erp(products: list[dict]) -> list[dict]:
    out = []
    for p in products:
        out.append({"id": p.get("sku"), "title": p.get("name") or p.get("sku"), "price": _num(p.get("price")), "currency": "CNY",
                    "rating": None, "reviews": None, "brand": p.get("brand") or "—", "url": "", "image": p.get("image_url") or "",
                    "is_new": False, "source": "erp", "category": p.get("category") or "", "sku": p.get("sku"),
                    "cost": _num(p.get("cost")), "moq": p.get("moq"), "lead_days": p.get("procurement_lead_days")})
    return out


def _match_products_erp(keyword: str, products: dict[str, dict]) -> list[dict]:
    kw = (keyword or "").lower().strip()
    toks = _tokens(kw)
    hits = []
    for p in products.values():
        text = " ".join(str(p.get(k) or "") for k in ("name", "category", "description", "brand", "sku", "material")).lower()
        if kw and (kw in text or any(t in text for t in toks)):
            hits.append(p)
    return hits


def resolve_product(keyword: str, sku: str, products: dict[str, dict]) -> tuple[dict | None, str, bool]:
    """选品主数据解析：优先用户给定 SKU；未给 SKU 时，仅在关键词唯一命中 ERP 商品时自动关联。

    例：「索尼耳机」→ ERP 商品名精确匹配 → Sony-WH-1000；关键词命中多个商品时不猜测，仍按默认口径。
    返回 (商品, 生效 SKU, 是否关键词自动匹配)。
    """
    if sku:
        return products.get(sku), sku, False
    kw = (keyword or "").strip()
    if not kw or not products:
        return None, "", False
    hits = _match_products_erp(kw, products)
    exact = [p for p in hits if str(p.get("name") or "").strip().lower() == kw.lower()]
    pick = exact[0] if len(exact) == 1 else (hits[0] if len(hits) == 1 else None)
    if pick is None:
        return None, "", False
    return pick, str(pick.get("sku") or "").strip(), True


def erp_price_usd(selected: dict | None, fx_rate: float | None) -> tuple[float | None, str]:
    """ERP 商品售价 → USD：retail_currency=USD 直接使用；CNY 或缺失时按 ERP 汇率折算；其它币种不猜。"""
    if not selected:
        return None, ""
    raw = _num(selected.get("price"))
    if raw is None or raw <= 0:
        return None, ""
    cur = str(selected.get("retail_currency") or "").strip().upper()
    if cur == "USD":
        return round(raw, 2), f"ERP 商品售价 ${raw:.2f}"
    if cur in ("", "CNY", "RMB"):
        if fx_rate and fx_rate > 0:
            return round(raw / fx_rate, 2), f"ERP 商品售价 ¥{raw:.2f} ÷ {fx_rate:g}"
    return None, ""


def _erp_peer_sample(products: dict[str, dict], selected: dict | None, keyword: str, extra_products: list[str] | None = None) -> tuple[list[dict], str, str]:
    """返回 (样本, 来源标签, 类目)。优先：所选 SKU 的同类目商品；否则关键词命中最多的类目。"""
    cat = None
    peers: list[dict] = []
    if selected and selected.get("category"):
        cat = selected["category"]
        peers = [p for p in products.values() if p.get("category") == cat]
        label = f"ERP 同类目样本（{cat}）"
    else:
        hits = _match_products_erp(keyword, products)
        if hits:
            cat = Counter(p.get("category") for p in hits).most_common(1)[0][0]
            peers = [p for p in products.values() if p.get("category") == cat] if cat else hits
            label = f"ERP 同类目样本（{cat or '关键词匹配'}）"
        else:
            return [], "", ""
    # 所选 SKU 排在最前，保证进入样本
    if selected:
        rest = [p for p in peers if p.get("sku") != selected.get("sku")]
        peers = [selected] + rest
    sample = _norm_erp(peers[:30])
    return sample, label, cat or ""


def _market_step(keyword: str, marketplace: str, products: dict, selected: dict | None) -> tuple[dict, list[dict], str]:
    """返回（阶段, 样本列表, 样本来源 amz/erp/none）"""
    amz_error = None
    try:
        res = amazon_mod.search(keyword, marketplace, limit=int(config.RESEARCH["amazon_max_products"]))
    except Exception as exc:  # noqa: BLE001
        res = {"ok": False, "items": [], "error": f"{type(exc).__name__}: {str(exc)[:120]}"}
    if res.get("ok") and len(res.get("items") or []) >= 3:
        sample = _norm_amazon(res["items"], marketplace)
        prices = _price_stats([x["price"] for x in sample])
        ratings = [x["rating"] for x in sample if x["rating"]]
        reviews = [x["reviews"] for x in sample if x["reviews"] is not None]
        brands = Counter(x["brand"] for x in sample if x["brand"])
        total_reviews = sum(reviews) if reviews else 0
        brand_stats = []
        for b, n in brands.most_common(5):
            breviews = sum((x["reviews"] or 0) for x in sample if x["brand"] == b)
            brand_stats.append({"brand": b, "count": n, "share": round(n / len(sample) * 100, 1),
                                "review_share": round(breviews / total_reviews * 100, 1) if total_reviews else None})
        top3_ids = {b for b, _ in brands.most_common(3)}
        cr3 = round(sum((x["reviews"] or 0) for x in sample if x["brand"] in top3_ids) / total_reviews, 4) if total_reviews else None
        new_ratio = round(sum(1 for x in sample if x["is_new"]) / len(sample), 4)
        cur_main = Counter(x["currency"] for x in sample if x.get("price")).most_common(1)[0][0] if prices["count"] else "USD"
        sym = _cur_sym(cur_main)
        stats = {
            "sample_size": len(sample), "total_product_count": len(sample), "currency": cur_main, "price": prices,
            "price_stats": prices,
            "rating_avg": round(sum(ratings) / len(ratings), 2) if ratings else None, "rated_count": len(ratings),
            "rating_distribution": dict(Counter(str(int(round(r))) for r in ratings)),
            "rating_stats": {"avg": round(sum(ratings) / len(ratings), 2) if ratings else None,
                             "distribution": dict(Counter(str(int(round(r))) for r in ratings))},
            "reviews_total": total_reviews, "reviews_median": round(statistics.median(reviews), 1) if reviews else None,
            "reviewed_count": len(reviews),
            "review_distribution": dict(Counter("1000+" if r >= 1000 else "100-999" if r >= 100 else "10-99" if r >= 10 else "0-9" for r in reviews)),
            "brand_count": len(brands), "brand_concentration": cr3, "top_brands": brand_stats, "cr3_review_share": cr3,
            "new_count": sum(1 for x in sample if x["is_new"]),
            "new_product_ratio": new_ratio,
            "new_ratio": new_ratio, "new_ratio_note": "标题含 New/2026/2025 的样本占比（启发式，非上架时间）",
            "data_timestamp": res.get("fetched_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        highlights = [
            {"label": "市场样本", "value": f"{len(sample)} 个商品", "sub": res.get("source", "Amazon 搜索")},
            {"label": "价格区间（中位数）", "value": f"{sym}{prices['median']:.2f}" if prices["median"] is not None else "—",
             "sub": (f"最低 {sym}{prices['min']:.2f} / 最高 {sym}{prices['max']:.2f} / 均价 {sym}{prices['mean']:.2f}" if prices["min"] is not None else "搜索卡片未展示价格")},
            {"label": "平均评分", "value": f"{stats['rating_avg']:.2f}" if stats["rating_avg"] else "—", "sub": f"{len(ratings)} 个样本有评分"},
            {"label": "评论总量", "value": f"{total_reviews:,}" if total_reviews else "—", "sub": f"中位数 {stats['reviews_median']} 条"},
            {"label": "品牌数 / CR3", "value": f"{len(brands)} 个 / {cr3 * 100:.0f}%" if cr3 is not None else f"{len(brands)} 个", "sub": "CR3 为前三大品牌评论份额"},
            {"label": "新品占比", "value": f"{new_ratio * 100:.1f}%", "sub": "启发式：标题关键词"},
        ]
        if prices["median"] is not None and cr3 is not None:
            summary = (f"Amazon 搜索样本 {len(sample)} 个商品：价格中位数 {sym}{prices['median']:.2f}（{sym}{prices['min']:.2f}~{sym}{prices['max']:.2f}，{cur_main}），"
                       f"平均评分 {stats['rating_avg'] if stats['rating_avg'] is not None else '—'}，评论总量 {total_reviews:,}，"
                       f"覆盖 {len(brands)} 个品牌（CR3 {cr3 * 100:.0f}%）。")
        else:
            summary = f"Amazon 搜索样本 {len(sample)} 个商品：价格有效样本 {prices['count']} 个，评分覆盖 {len(ratings)} 个，评论总量 {total_reviews:,}。"
        if prices["min"] is None:
            highlights[1] = {"label": "价格区间（中位数）", "value": "—", "sub": "搜索卡片未展示价格"}
        notes = ["搜索结果样本仅代表采集到的有限商品，不等同于完整市场容量或真实销量",
                 "品牌为首词启发式识别；新品占比为标题关键词启发式，不代表真实上架时间",
                 "Amazon 搜索结果页不包含月销量/BSR，需求规模以评论量级近似"]
        stage = _stage("market", "ok", source=res.get("source", "Amazon 搜索"), confidence=_confidence_from_sample(len(sample)),
                       summary=summary, highlights=highlights,
                       data={"sample_source": "amazon", "sample": sample[:30], "stats": stats,
                             "amazon_status": res.get("status"), "amazon_attempts": res.get("attempts"),
                             "from_cache": res.get("from_cache", False)},
                       notes=notes)
        return stage, sample, "amazon"
    amz_error = res.get("error") or "样本不足"

    # ---- 回退：ERP 同类目样本（真实数据，但非 Amazon 市场样本，低置信度）----
    sample, label, cat = _erp_peer_sample(products, selected, keyword)
    if len(sample) >= 3:
        prices = _price_stats([x["price"] for x in sample])
        brands = Counter(x["brand"] for x in sample if x["brand"])
        brand_stats = [{"brand": b, "count": n, "share": round(n / len(sample) * 100, 1), "review_share": None} for b, n in brands.most_common(5)]
        stats = {"sample_size": len(sample), "currency": "CNY", "price": prices, "rating_avg": None, "rated_count": 0,
                 "reviews_total": None, "reviews_median": None, "reviewed_count": 0, "brand_count": len(brands),
                 "top_brands": brand_stats, "cr3_review_share": None, "new_ratio": None, "new_ratio_note": "ERP 无评分/评论/上架时间字段"}
        highlights = [
            {"label": "市场样本", "value": f"{len(sample)} 个同类目商品", "sub": label + "（替代样本）"},
            {"label": "价格区间（中位数）", "value": f"¥{prices['median']:.2f}" if prices["median"] else "—",
             "sub": f"最低 ¥{prices['min']:.2f} / 最高 ¥{prices['max']:.2f} / 均价 ¥{prices['mean']:.2f}" if prices["min"] else ""},
            {"label": "平均评分", "value": "—", "sub": "ERP 未提供"},
            {"label": "评论总量", "value": "—", "sub": "ERP 未提供"},
            {"label": "品牌数", "value": f"{len(brands)} 个", "sub": "ERP 同类目品牌分布"},
            {"label": "新品占比", "value": "—", "sub": "ERP 未提供上架时间"},
        ]
        summary = (f"Amazon 样本不可用（{str(amz_error)[:60]}），改用 ERP 同类目在售商品 {len(sample)} 个作为替代样本："
                   f"价格中位数 ¥{prices['median']:.2f}，品牌 {len(brands)} 个；无评分/评论/销量字段。")
        notes = [f"替代样本来源：{label}；不是 Amazon 市场样本，市场与竞争评分将按替代口径计算并标记为低置信度",
                 "解读边界：ERP 商品价格可能为人民币口径，与 Amazon 美元售价不可直接比较"]
        stage = _stage("market", "degraded", source=label + "（Amazon 不可用）", confidence="Low", summary=summary,
                       highlights=highlights,
                       data={"sample_source": "erp", "sample": sample[:30], "stats": stats, "amazon_error": amz_error},
                       notes=notes, error=f"Amazon 搜索不可用：{amz_error}")
        return stage, sample, "erp"

    stage = _stage("market", "failed", source="Amazon 搜索 / ERP 商品库", confidence="Low",
                   summary=f"未能获取市场样本：Amazon 搜索失败（{str(amz_error)[:70]}），且 ERP 商品库没有可匹配的同类目样本。",
                   highlights=[], data={"amazon_error": amz_error, "sample_source": "none", "sample": [],
                                        "stats": {"sample_size": 0, "currency": None, "price": _price_stats([]), "rating_avg": None,
                                                  "rated_count": 0, "reviews_total": None, "brand_count": 0, "top_brands": [],
                                                  "cr3_review_share": None, "new_ratio": None, "new_count": 0,
                                                  "data_timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}},
                   notes=["阶段数据缺失，市场与竞争维度将不计入综合评分"], error=str(amz_error))
    return stage, [], "none"


# --------------------------------------------------------------------------
# 第 3 步：类目穿透（ERP 真实类目树 + 1688 / Alibaba.com 供应侧类目线索）
# --------------------------------------------------------------------------
def _platform_highlights(platforms: dict) -> list[dict]:
    out = []
    for key in ("1688", "alibaba"):
        p = platforms.get(key) or {}
        label = p.get("label") or ("Alibaba.com" if key == "alibaba" else "1688")
        if p.get("ok"):
            pr = p.get("price") or {}
            rng = f" · ¥{pr['min_cny']:.2f}~¥{pr['max_cny']:.2f}" if pr.get("min_cny") is not None else ""
            out.append({"label": f"{label} 类目线索",
                        "value": f"{p.get('item_count', 0)} 个商品 / {len(p.get('nodes') or [])} 个细分方向",
                        "sub": f"搜索词 {p.get('term') or '—'}{rng}（标题分词启发式）"})
        else:
            st = p.get("status") or "unavailable"
            out.append({"label": f"{label} 类目线索", "value": "未获取",
                        "sub": f"状态 {st}：{str(p.get('error') or '平台未返回数据')[:60]}"})
    return out


def _platform_notes(platforms: dict) -> list[str]:
    notes = ["1688 / Alibaba.com 平台节点来自公开搜索页商品标题分词聚合（启发式），不是平台官方类目路径，仅作供应侧细分方向参考"]
    for key in ("1688", "alibaba"):
        p = platforms.get(key) or {}
        label = p.get("label") or ("Alibaba.com" if key == "alibaba" else "1688")
        if not p.get("ok"):
            notes.append(f"{label} 类目线索未获取（{p.get('status') or 'unavailable'}：{str(p.get('error') or '平台未返回数据')[:80]}）")
    return notes


def _category_step(keyword: str, products: dict, selected: dict | None, sample: list[dict], amz_ok: bool,
                   fx_rate: float | None = None, force: bool = False,
                   category_node: str | None = None, depth: int | None = None) -> dict:
    product_name = (selected or {}).get("name") or ""
    try:
        platform_cats = suppliers_crawl.category_overview(
            keyword, product_name=product_name, fx_rate=fx_rate, force=force)
    except Exception as exc:  # noqa: BLE001
        platform_cats = {"ok": False, "platforms": {}, "errors": [f"{type(exc).__name__}: {str(exc)[:120]}"], "note": ""}
    platforms = platform_cats.get("platforms") or {}
    focus_cats: list[str] = []
    # FR-006：支持指定类目节点；未指定时按关键词/SKU/样本匹配焦点类目，同时返回完整根类目树
    if category_node:
        focus_cats.append(str(category_node).strip())
    elif selected and selected.get("category"):
        focus_cats.append(selected["category"])
    if not category_node:
        hits = _match_products_erp(keyword, products)
        if hits:
            focus_cats += [c for c, _ in Counter(p.get("category") for p in hits if p.get("category")).most_common(3)]
        if not focus_cats:
            cats = [s.get("category") for s in sample if s.get("category")]
            focus_cats += [c for c, _ in Counter(cats).most_common(3)]
    focus_cats = list(dict.fromkeys([c for c in focus_cats if c]))
    if not focus_cats:
        ok_ps = [p for p in platforms.values() if p.get("ok")]
        if ok_ps:
            summary = ("ERP 商品库未匹配到类目，改用供应侧平台搜索结果：" +
                       "；".join(f"{p['label']} {p['item_count']} 个商品、{len(p.get('nodes') or [])} 个细分方向" for p in ok_ps) +
                       "（标题分词启发式，非平台官方类目，低置信度）。")
            return _stage("category", "degraded", source="1688 / Alibaba.com 平台搜索（替代类目线索）",
                          confidence="Low", summary=summary, highlights=_platform_highlights(platforms),
                          data={"focus_category": None, "focus_categories": [], "nodes": [], "focus": None,
                                "inventory_total": None, "bsr_reference": None, "platforms": platforms,
                                "platform_note": platform_cats.get("note"),
                                "platform_errors": platform_cats.get("errors") or []},
                          notes=["ERP 未匹配到类目（可提供 ERP SKU 后重试）"] + _platform_notes(platforms),
                          error="ERP 无匹配类目")
        return _stage("category", "failed", source="ERP 商品类目 / 1688 / Alibaba.com", confidence="Low",
                      summary="ERP 商品库与 1688 / Alibaba.com 均未找到可用的类目线索，无法构建类目树。",
                      highlights=_platform_highlights(platforms),
                      notes=["未匹配通常因为关键词为英文/新品类而 ERP 商品库为其他品类；可提供 ERP SKU 后重试"] +
                            _platform_notes(platforms), error="无匹配类目")

    # 收集焦点路径 + 同父级兄弟节点
    paths: set[str] = set()
    for cat in focus_cats[:1]:
        parts = [p.strip() for p in re.split(r"[/／>]", cat) if p.strip()]
        for i in range(len(parts)):
            paths.add("/".join(parts[:i + 1]))
        parent = "/".join(parts[:-1]) if len(parts) > 1 else None
        for p in products.values():
            pc = p.get("category") or ""
            if parent and pc.startswith(parent + "/"):
                pp = [x.strip() for x in re.split(r"[/／>]", pc) if x.strip()]
                for i in range(len(pp)):
                    paths.add("/".join(pp[:i + 1]))
    for cat in focus_cats[1:]:
        parts = [p.strip() for p in re.split(r"[/／>]", cat) if p.strip()]
        for i in range(len(parts)):
            paths.add("/".join(parts[:i + 1]))

    agg: dict[str, dict] = {p: {"path": p, "name": p.split("/")[-1], "level": p.count("/") + 1,
                                "prices": [], "count": 0, "skus": []} for p in paths}
    for p in products.values():
        cat = p.get("category") or ""
        parts = [x.strip() for x in re.split(r"[/／>]", cat) if x.strip()]
        for i in range(len(parts)):
            path = "/".join(parts[:i + 1])
            if path in agg:
                agg[path]["count"] += 1
                if p.get("price"):
                    agg[path]["prices"].append(float(p["price"]))
                agg[path]["skus"].append(p.get("sku"))
    # BSR 基准/类目规模为启发式估计（明确标注方法；真实 BSR 由 Amazon 类目页面提供，本流程未抓取）
    rev_vals = [s.get("reviews") for s in sample if isinstance(s.get("reviews"), (int, float)) and s.get("reviews") > 0]
    median_rev = float(statistics.median(rev_vals)) if rev_vals else None
    bsr_est = max(1, int(round(100000 / max(median_rev, 10)))) if median_rev else None
    bsr_method = "按样本评论中位数启发式估算（评论越少估算排名越靠后），非真实 BSR"

    def _size_est(count: int, prices_list: list[float]) -> float | int:
        return round(count * (sum(prices_list) / len(prices_list)), 2) if prices_list else count

    nodes = []
    node_paths = sorted(paths, key=lambda x: (x.count("/"), x))
    for path in node_paths:
        a = agg[path]
        if depth is not None and a["level"] > int(depth):
            continue
        children = [p for p in node_paths if p.startswith(path + "/") and p.count("/") == path.count("/") + 1]
        nodes.append({"node_id": "CAT-" + hashlib.sha1(path.encode("utf-8")).hexdigest()[:10],
                      "path": path, "name": a["name"], "level": a["level"], "product_count": a["count"],
                      "avg_price": round(sum(a["prices"]) / len(a["prices"]), 2) if a["prices"] else None,
                      "price_min": round(min(a["prices"]), 2) if a["prices"] else None,
                      "price_max": round(max(a["prices"]), 2) if a["prices"] else None,
                      "bsr_benchmark": bsr_est, "estimated_category_size": _size_est(a["count"], a["prices"]),
                      "size_estimate_note": "在册SKU数×均价（启发式规模估计）",
                      "children": [{"node_id": "CAT-" + hashlib.sha1(c.encode("utf-8")).hexdigest()[:10],
                                    "path": c, "name": c.split("/")[-1]} for c in children]})

    # 完整根类目树（ERP 全部商品类目；当未指定类目节点时可作为根类目下钻入口）
    all_paths: set[str] = set()
    full_agg: dict[str, dict] = {}
    for prod in products.values():
        cat_text = prod.get("category") or ""
        parts = [x.strip() for x in re.split(r"[/／>]", cat_text) if x.strip()]
        for i in range(len(parts)):
            path = "/".join(parts[:i + 1])
            all_paths.add(path)
            blk = full_agg.setdefault(path, {"count": 0, "prices": []})
            blk["count"] += 1
            if prod.get("price"):
                blk["prices"].append(float(prod["price"]))

    def _tree(prefix: str, level: int) -> list[dict]:
        out_nodes = []
        for path in sorted([p for p in all_paths if p.count("/") == level - 1 and (not prefix or p.startswith(prefix + "/"))]):
            blk = full_agg.get(path, {"count": 0, "prices": []})
            children = [] if (depth is not None and level >= int(depth)) else _tree(path, level + 1)
            out_nodes.append({"node_id": "CAT-" + hashlib.sha1(path.encode("utf-8")).hexdigest()[:10],
                              "path": path, "name": path.split("/")[-1], "level": level,
                              "product_count": blk["count"],
                              "avg_price": round(sum(blk["prices"]) / len(blk["prices"]), 2) if blk["prices"] else None,
                              "bsr_benchmark": bsr_est, "estimated_category_size": _size_est(blk["count"], blk["prices"]),
                              "children": children})
        return out_nodes

    root_tree = _tree("", 1)
    focus_node = next((n for n in nodes if n["path"] == focus_cats[0]), None)
    # 焦点类目库存与规模参考（真实 ERP 库存）
    focus_skus = set()
    for p in products.values():
        if (p.get("category") or "") == focus_cats[0]:
            focus_skus.add(p.get("sku"))
    inv_total = None
    try:
        inv = ds.load_inventory()
        inv_total = int(sum((it.get("quantity") or 0) for it in inv if (it.get("sku") or "").strip() in focus_skus))
    except ERPError:
        pass
    highlights = [
        {"label": "聚焦类目", "value": focus_cats[0], "sub": f"层级深度 {focus_cats[0].count('/') + 1}"},
        {"label": "类目节点数", "value": f"{len(nodes)} 个", "sub": "来自 ERP 商品类目树"},
        {"label": "同类目 SKU", "value": f"{focus_node['product_count'] if focus_node else '—'} 个", "sub": "ERP 在册商品数"},
        {"label": "类目价格区间", "value": f"¥{focus_node['avg_price']:.2f}" if focus_node and focus_node["avg_price"] else "—", "sub": "均价（ERP 商品售价）"},
        {"label": "类目库存", "value": f"{inv_total:,} 件" if inv_total is not None else "—", "sub": "ERP 实时库存合计"},
        {"label": "BSR 基准（估算）", "value": f"约 {bsr_est}" if bsr_est else "—", "sub": bsr_method},
    ]
    highlights += _platform_highlights(platforms)
    ok_ps = [p for p in platforms.values() if p.get("ok")]
    plat_bits = ""
    if ok_ps:
        plat_bits = ("供应侧平台：" +
                     "；".join(f"{p['label']} {p['item_count']} 个商品、{len(p.get('nodes') or [])} 个细分方向" for p in ok_ps) + "。")
    summary = (f"聚焦类目「{focus_cats[0]}」：类目树共 {len(nodes)} 个节点，同类目在册 SKU {focus_node['product_count'] if focus_node else 0} 个"
               f"，价格区间 ¥{focus_node['price_min']}~¥{focus_node['price_max']}" if focus_node and focus_node["price_min"] is not None else f"聚焦类目「{focus_cats[0]}」，共 {len(nodes)} 个节点")
    if plat_bits:
        summary += "。" + plat_bits
    source = "ERP 商品类目树（真实数据）" + (" + " + " / ".join(f"{p['label']} 搜索" for p in ok_ps) if ok_ps else "")
    return _stage("category", "ok", source=source, confidence="Medium", summary=summary,
                  highlights=highlights,
                  data={"focus_category": focus_cats[0] if focus_cats else None, "focus_categories": focus_cats,
                        "nodes": nodes, "root_tree": root_tree,
                        "category_node_input": category_node, "depth": depth,
                        "focus": focus_node, "inventory_total": inv_total, "bsr_reference": bsr_est,
                        "bsr_benchmark_method": bsr_method,
                        "platforms": platforms, "platform_note": platform_cats.get("note"),
                        "platform_errors": platform_cats.get("errors") or []},
                  notes=["类目节点来自 ERP 商品类目（真实数据）；BSR 基准按样本评论中位数启发式估算、类目规模按在册SKU数×均价估算，均需用平台工具复核",
                         "Amazon 搜索结果页未提供类目路径，类目以 ERP 口径呈现"] + _platform_notes(platforms))


# --------------------------------------------------------------------------
# 第 4 步：竞品分析
# --------------------------------------------------------------------------
def _competitor_step(sample: list[dict], sample_source: str) -> dict:
    if not sample:
        return _stage("competitor", "failed", source="", confidence="Low", summary="缺少市场样本，无法进行竞品分析", error="无样本")
    comps = []
    for s in sample[:20]:
        completeness = None
        listing_quality = None
        quality_components = {}
        if sample_source == "amazon":
            fields = [bool(s.get("title")), bool(s.get("image")), bool(s.get("price")), bool(s.get("rating") is not None),
                      bool(s.get("reviews") is not None), bool(s.get("url"))]
            completeness = round(sum(fields) / len(fields) * 100, 0)
            title_len = len(str(s.get("title") or "").strip())
            # FR-007：标题长度/图片/价格/评分/评论/链接；五点/视频/A+ 需详情页，当前未采集，明确记 0 并注明上限
            quality_components = {
                "title_length": 20 if 50 <= title_len <= 160 else (12 if title_len >= 25 else 5),
                "image": 15 if s.get("image") else 0,
                "price": 10 if s.get("price") else 0,
                "rating": 15 if s.get("rating") is not None else 0,
                "reviews": 15 if s.get("reviews") is not None else 0,
                "url": 10 if s.get("url") else 0,
                "bullets_video_aplus": 0,
            }
            listing_quality = round(sum(quality_components.values()), 0)
        rev_n = s.get("reviews")
        est_sales = round(rev_n * 0.5) if isinstance(rev_n, (int, float)) and rev_n > 0 else None
        comps.append({"id": s.get("id"), "asin": s.get("id"), "title": s.get("title"), "price": s.get("price"), "currency": s.get("currency"),
                      "rating": s.get("rating"), "reviews": s.get("reviews"), "review_count": s.get("reviews"),
                      "brand": s.get("brand"), "bsr": None, "estimated_sales": est_sales,
                      "estimated_sales_note": "按评论数 ×0.5 的启发式估算，非真实销量" if est_sales is not None else "缺评论数，无法估算",
                      "url": s.get("url"), "page_completeness": completeness,
                      "listing_quality_score": listing_quality, "listing_quality_components": quality_components,
                      "listing_quality_note": "基于搜索结果卡片可见字段评分（满分 85，五点/视频/A+ 需详情页未采集）" if listing_quality is not None else None,
                      "source": s.get("source")})
    prices = _price_stats([c["price"] for c in comps])
    ratings = [c["rating"] for c in comps if c["rating"]]
    reviews = [c["reviews"] for c in comps if c["reviews"] is not None]
    comp_vals = [c["page_completeness"] for c in comps if c["page_completeness"] is not None]
    avg_comp = round(sum(comp_vals) / len(comp_vals), 1) if comp_vals else None
    if sample_source == "amazon":
        cur_main = Counter(c["currency"] for c in comps if c.get("price")).most_common(1)[0][0] if prices["count"] else "USD"
        sym = _cur_sym(cur_main)
        highlights = [
            {"label": "竞品样本", "value": f"{len(comps)} 个", "sub": "Amazon 搜索前 20"},
            {"label": "价格区间", "value": (f"{sym}{prices['min']:.2f} ~ {sym}{prices['max']:.2f}" if prices["min"] is not None else "—"), "sub": (f"均价 {sym}{prices['mean']:.2f}（{prices['count']} 个有价格，{cur_main}）" if prices["mean"] is not None else "样本未展示价格")},
            {"label": "平均评分", "value": f"{sum(ratings) / len(ratings):.2f}" if ratings else "—", "sub": f"{len(ratings)} 个有评分"},
            {"label": "页面完整度", "value": f"{avg_comp:.0f}%" if avg_comp is not None else "—", "sub": "标题/图片/价格/评分/评论/链接 6 项覆盖"},
            {"label": "最高评论", "value": f"{max(reviews):,}" if reviews else "—", "sub": "头部竞品评论量"},
            {"label": "ASIN 数", "value": f"{len(comps)} 个", "sub": "可传递给评论分析"},
        ]
        if prices["min"] is not None and ratings and avg_comp is not None:
            summary = (f"整理 {len(comps)} 个 Amazon 竞品：价格 {sym}{prices['min']:.2f}~{sym}{prices['max']:.2f}、均价 {sym}{prices['mean']:.2f}（{cur_main}），"
                       f"平均评分 {sum(ratings) / len(ratings):.2f}（{len(ratings)} 个有评分），搜索卡片字段完整度均值 {avg_comp:.0f}%。")
        else:
            summary = f"整理 {len(comps)} 个 Amazon 竞品样本（部分卡片缺少价格/评分，价格统计覆盖 {prices['count']} 个、评分覆盖 {len(ratings)} 个）。"
        notes = ["页面完整度仅基于搜索结果卡片可获得的 6 个字段；Listing 质量评分当前上限 85（五点/视频/A+ 需进入详情页，本流程未采集）",
                 "评论数为搜索结果展示值，可作热度参考，不等于真实销量"]
        status, source, conf = "ok", "Amazon 搜索（卡片字段）", _confidence_from_sample(len(comps))
    else:
        avg_price = prices["mean"]
        highlights = [
            {"label": "竞品样本", "value": f"{len(comps)} 个", "sub": "ERP 同类目商品（替代样本）"},
            {"label": "价格区间", "value": f"¥{prices['min']:.2f} ~ ¥{prices['max']:.2f}" if prices["min"] else "—", "sub": f"均价 ¥{avg_price:.2f}" if avg_price else ""},
            {"label": "平均评分", "value": "—", "sub": "ERP 未提供"},
            {"label": "页面完整度", "value": "—", "sub": "ERP 未提供详情页字段"},
            {"label": "ASIN 数", "value": "—", "sub": "替代样本无 ASIN"},
            {"label": "样本 SKU", "value": f"{len(comps)} 个", "sub": "可继续用于供应商寻源"},
        ]
        summary = f"Amazon 不可用，竞品以 ERP 同类目 {len(comps)} 个商品替代：价格 ¥{prices['min']:.2f}~¥{prices['max']:.2f}、均价 ¥{avg_price:.2f}（无评分/评论/页面质量字段）。" if prices["min"] else f"ERP 同类目竞品样本 {len(comps)} 个。"
        notes = ["替代样本不是真实 Amazon 竞品，价格可能为人民币口径；竞争评分按替代口径计算并降权", "页面完整度需 Amazon 搜索卡片或详情页字段，替代样本不可用"]
        status, source, conf = "degraded", "ERP 同类目商品（Amazon 不可用）", "Low"
    return _stage("competitor", status, source=source, confidence=conf, summary=summary, highlights=highlights,
                  data={"competitors": comps, "price": prices, "rating_avg": round(sum(ratings) / len(ratings), 2) if ratings else None,
                        "avg_completeness": avg_comp, "asins": [c["id"] for c in comps if c["source"] == "amazon"],
                        "sample_source": sample_source},
                  notes=notes)


# --------------------------------------------------------------------------
# 第 5 步：评论分析
# --------------------------------------------------------------------------
def _review_step(sample: list[dict], sample_source: str, marketplace: str = "US",
                 asins: list[str] | None = None, max_reviews: int | None = None) -> dict:
    ratings = [s["rating"] for s in sample if s.get("rating") is not None]
    reviews = [s["reviews"] for s in sample if s.get("reviews") is not None]
    if asins:
        asins = list(dict.fromkeys(str(a) for a in asins if a))
    else:
        asins = list(dict.fromkeys(s.get("id") for s in sample if s.get("source") == "amazon" and s.get("id")))
    fetched = reviews_mod.fetch_reviews(asins, marketplace, max_reviews=max_reviews or reviews_mod.REVIEWS_PER_ASIN) if asins else {
        "ok": False, "reviews": [], "pages": [], "errors": [],
        "error": "缺少 Amazon ASIN，无法请求评论页",
    }
    review_rows = fetched.get("reviews") or []
    star_distribution = Counter(str(int(round(r["rating"]))) for r in review_rows if r.get("rating") is not None)
    star_total = sum(star_distribution.values())
    sentiment_counts = {
        "positive": sum(n for star, n in star_distribution.items() if int(star) >= 4),
        "neutral": star_distribution.get("3", 0),
        "negative": sum(n for star, n in star_distribution.items() if int(star) <= 2),
    }
    sentiment = {
        "counts": sentiment_counts,
        "percentages": {k: round(v / star_total * 100, 1) if star_total else None for k, v in sentiment_counts.items()},
        "rated_reviews": star_total,
    }
    theme_counts = {"selling": Counter(), "pain": Counter()}

    def _term_hit(term: str, text: str) -> bool:
        term = str(term or "").lower().strip()
        if not term:
            return False
        if re.fullmatch(r"[a-z0-9' -]+", term):
            return re.search(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", text) is not None
        return term in text

    for row in review_rows:
        try:
            rating_val = float(row.get("rating")) if row.get("rating") is not None else None
        except (TypeError, ValueError):
            rating_val = None
        if rating_val is None:
            continue
        # 好评（>=4 星）只提取卖点，差评（<=2 星）只提取痛点，中评不参与卖点/痛点计数
        group = "selling" if rating_val >= 4 else ("pain" if rating_val <= 2 else None)
        if not group:
            continue
        text = f"{row.get('title') or ''} {row.get('body') or ''}".lower()
        for topic, terms in reviews_mod.REVIEW_TERMS.get(group, {}).items():
            if any(_term_hit(term, text) for term in terms):
                theme_counts[group][topic] += 1
    selling_points = [{"topic": topic, "count": count} for topic, count in theme_counts["selling"].most_common()]
    pain_points = [{"topic": topic, "count": count} for topic, count in theme_counts["pain"].most_common()]
    improvements = [
        {"pain_point": row["topic"], "mentions": row["count"], "suggestion": reviews_mod.IMPROVEMENTS[row["topic"]]}
        for row in pain_points if row["topic"] in reviews_mod.IMPROVEMENTS
    ]
    overview = {"avg_rating": round(sum(ratings) / len(ratings), 2) if ratings else None, "rated_count": len(ratings),
                "reviews_total": sum(reviews) if reviews else None, "reviewed_count": len(reviews),
                "collected_rating_average": round(sum(r["rating"] for r in review_rows if r.get("rating") is not None) / star_total, 2) if star_total else None,
                "star_distribution": dict(star_distribution)}
    count = len(review_rows)
    if count:
        confidence = "High" if count >= 100 else ("Medium" if count >= 20 else "Low")
        summary = (f"从 {len(fetched.get('asins_fetched') or asins)} 个竞品 ASIN 的 Amazon 评论页采集 {count} 条评论；"
                   f"星级样本 {star_total} 条，正面 {sentiment_counts['positive']}、中性 {sentiment_counts['neutral']}、负面 {sentiment_counts['negative']}。")
        status = "ok"
        error = None
        highlights = [
            {"label": "评论正文采集", "value": f"{count} 条", "sub": f"{len(fetched.get('asins_fetched') or asins)} 个竞品 ASIN"},
            {"label": "评论均分", "value": f"{overview['collected_rating_average']:.2f}" if overview["collected_rating_average"] is not None else "—", "sub": f"{star_total} 条有星级"},
            {"label": "情感分布", "value": f"{sentiment_counts['positive']} 正 / {sentiment_counts['neutral']} 中 / {sentiment_counts['negative']} 负", "sub": "按评论星级分组"},
            {"label": "卖点 / 痛点", "value": f"{len(selling_points)} / {len(pain_points)} 类", "sub": "评论词典匹配"},
        ]
    else:
        confidence = "Low"
        status = "missing"
        error = "; ".join(fetched.get("errors") or []) or fetched.get("error") or "未获取到评论正文"
        summary = (f"Amazon 评论页未返回可解析的评论正文：{error}。"
                   f"搜索卡片上有 {overview['reviewed_count']} 个商品展示评论数，但这不等于已采集评论正文。")
        highlights = [
            {"label": "评论正文采集", "value": "0 条", "sub": "Amazon 评论页无可解析正文"},
            {"label": "搜索卡片评分", "value": f"{overview['avg_rating']}" if overview["avg_rating"] is not None else "—", "sub": f"{overview['rated_count']} 个商品有评分"},
            {"label": "搜索卡片评论数", "value": f"{overview['reviews_total']:,}" if overview["reviews_total"] is not None else "—", "sub": "不是已采集评论正文"},
            {"label": "卖点 / 痛点", "value": "未识别", "sub": "缺少评论正文"},
        ]
    notes = [
        "评论按竞品 ASIN 从 Amazon 评论页采样，最多 5 个 ASIN、每个最多 10 条；星级情感与主题词由规则匹配。",
        "采样评论不代表完整消费者研究；主题只反映本次采集到的评论样本。",
    ]
    if fetched.get("errors"):
        notes.append("采集状态：" + "；".join(fetched["errors"]))
    elif not count:
        notes.append("未采集到评论正文；Amazon 可能返回空页、限流页或验证页，本流程不绕过验证。")
    return _stage("review", status, source=fetched.get("source") or "Amazon 商品评论页",
                  confidence=confidence, summary=summary,
                  highlights=highlights,
                  data={"reviews_collected": count, "rating_overview": overview, "sentiment": sentiment,
                        "pain_points": pain_points, "selling_points": selling_points,
                        "improvements": improvements, "asins": asins, "reviews": review_rows[:50],
                        "review_sources": fetched.get("pages") or []},
                  notes=notes, error=error)


# --------------------------------------------------------------------------
# 第 6 步：关键词研究
# --------------------------------------------------------------------------
def _keyword_step(keyword: str, marketplace: str, sample: list[dict], sample_source: str, products: dict, selected: dict | None,
                  max_keywords: int | None = None) -> dict:
    kw0 = keyword.strip().lower()
    suggestions: list[str] = []
    source_parts: list[str] = []
    if config.CRAWLER["amazon_enabled"]:
        try:
            sug = amazon_mod.fetch_suggestions(keyword, marketplace)
            if sug.get("ok") and sug.get("suggestions"):
                suggestions = sug["suggestions"]
                source_parts.append("Amazon 搜索建议")
        except Exception:  # noqa: BLE001
            pass
    freq: Counter = Counter()
    titles = [s["title"] for s in sample if s.get("title")]
    for t in titles:
        low = t.lower()
        for w in set(re.findall(r"[a-z]{3,}(?:\s+[a-z]{3,}){0,3}", low)):
            freq[w] += 1
        if re.search(r"[\u4e00-\u9fff]", t):
            for i in range(len(t) - 3):
                seg = t[i:i + 4]
                if re.match(r"^[\u4e00-\u9fff]{4}$", seg):
                    freq[seg] += 1
    kws: list[dict] = []
    seen: set[str] = set()

    def add_kw(text: str, source: str, f: int = 0):
        text = re.sub(r"\s+", " ", str(text or "").strip().lower())
        if not text or text in seen:
            return
        if source != "种子词" and len(text) < 3:
            return
        seen.add(text)
        if re.search(r"[\u4e00-\u9fff]", text):
            wc = max(1, (len(text) + 1) // 2)
        else:
            wc = len(text.split())
        if wc >= 5:
            ktype, comp, cpc = "长尾词", "低", 0.4
        elif wc >= 3:
            ktype, comp, cpc = "长尾词", "中", 0.55
        else:
            ktype, comp, cpc = "核心词", "高", 0.85
        kws.append({"keyword": text, "word_count": wc, "type": ktype, "is_long_tail": ktype == "长尾词",
                    "competition": comp, "competition_level": comp,
                    "cpc_ref_usd": cpc, "suggested_cpc": cpc, "frequency": int(f),
                    "search_volume": None, "source": source})
    add_kw(keyword, "种子词", len(titles))
    limit_kw = int(max_keywords) if max_keywords not in (None, "") else 0
    for s in suggestions[: (limit_kw or 12)]:
        add_kw(s, "Amazon 搜索建议", len(titles))
    if not suggestions:
        # FR-009 / 11.1 建议不可获取时使用预设扩展词兜底 + 样本标题高频短语
        kw_has_zh = bool(re.search(r"[一-鿿]", kw0))
        kw_en = kw0 if (re.search(r"[a-z]", kw0) and not kw_has_zh) else None
        preset = ([f"best {kw_en}", f"{kw_en} for women", f"{kw_en} 2026", f"{kw_en} review", f"cheap {kw_en}"]
                  if kw_en else [f"{kw0} 推荐", f"{kw0} 2026", f"{kw0} 评价", f"{kw0} 平价"])
        source_parts.append("预设扩展词兜底")
        for p in preset:
            add_kw(p, "预设扩展词兜底", max(1, len(titles) // 2))
        for phrase, f in freq.most_common(30):
            if f >= 2 and phrase != kw0 and not phrase.startswith(kw0):
                add_kw(phrase, "样本标题分词" if sample_source == "amazon" else "ERP 同类目商品名", f)
            if len(kws) >= 16:
                break
        if len(kws) <= 1 and titles:
            for t in titles[:10]:
                add_kw(t[:24], "样本标题摘录", 1)
    if not source_parts:
        source_parts.append("样本标题分词（Amazon 搜索建议不可用）" if sample_source == "amazon" else "ERP 同类目商品名（Amazon 搜索建议不可用）")
    core = sum(1 for k in kws if k["type"] == "核心词")
    long_tail = len(kws) - core
    status = "ok" if len(kws) > 1 else ("degraded" if len(kws) == 1 else "failed")
    groups = {"core": [k for k in kws if k["type"] == "核心词"],
              "long_tail": [k for k in kws if k["type"] == "长尾词"],
              "low_competition": [k for k in kws if k["competition"] == "低"]}
    highlights = [
        {"label": "关键词数", "value": f"{len(kws)} 个", "sub": f"核心词 {core} · 长尾词 {long_tail}"},
        {"label": "扩展来源", "value": source_parts[0], "sub": " / ".join(source_parts)},
        {"label": "搜索量", "value": "无真实数据", "sub": "接口未提供，不做估算"},
        {"label": "竞争度 / CPC", "value": "启发式", "sub": "按词数估算，需广告平台复核"},
    ]
    summary = (f"围绕种子词「{keyword}」整理 {len(kws)} 个关键词（核心词 {core}、长尾词 {long_tail}）；"
               f"来源：{' / '.join(source_parts)}；搜索量无真实数据，竞争度与 CPC 为启发式参考。")
    return _stage("keyword", status, source=" / ".join(source_parts), confidence="Medium" if suggestions else "Low",
                  summary=summary, highlights=highlights,
                  data={"seed": keyword, "keywords": kws, "groups": groups, "suggestions_count": len(suggestions),
                        "note": "搜索量当前无数据支撑；竞争度按词长启发式（≥5 词=低，3-4 词=中，≤2 词=高）；CPC 为启发式参考（$0.85/$0.55/$0.40），用于广告预算前需通过广告平台复核"},
                  notes=["竞争度与 CPC 属于估算，不代表真实竞价环境", "建议用广告后台或关键词数据服务复核搜索量与 CPC", "Amazon 搜索建议不可用时按 FR-009 使用预设扩展词兜底"])


# --------------------------------------------------------------------------
# 第 7 步：利润测算
# --------------------------------------------------------------------------
def _profit_step(price_usd, cost_cny, fx_rate, weight_kg, extra_freight_cny, category, input_meta,
                 marketplace: str = "US") -> tuple[dict, dict | None]:
    p = fee_mod.estimate_profit(price_usd, cost_cny, fx_rate, weight_kg=weight_kg, extra_freight_cny=extra_freight_cny or 0.0,
                                category=category,
                                dimensions_cm=tuple(input_meta.get(k) or config.RESEARCH[f"profit_{k}"] for k in ("length_cm", "width_cm", "height_cm")),
                                import_duty_rate=input_meta.get("import_duty_rate"), marketplace=marketplace)
    source_bits = [x for x in (input_meta.get("price_source"), input_meta.get("cost_source")) if x]
    highlights = [
        {"label": "售价 / 采购成本", "value": f"${p['price_usd']:.2f} / ¥{p['cost_cny']:.2f}",
         "sub": (("；".join(source_bits) + " · ") if source_bits else "") + f"汇率 USD→CNY {p['fx_rate']}"},
        {"label": "总成本（含费用）", "value": f"${p['total_cost_usd']:.2f}", "sub": f"≈ ¥{p['total_cost_cny']:.2f}"},
        {"label": "单件净利润", "value": f"${p['net_profit_usd']:.2f}", "sub": f"净利率 {p['net_margin'] * 100:.1f}%"},
        {"label": "毛利率（售价-采购）", "value": f"{p['gross_margin'] * 100:.1f}%", "sub": f"毛利 ${p['gross_profit_usd']:.2f}"},
        {"label": "目标净利率", "value": f"{p['target_margin'] * 100:.0f}%", "sub": "达标" if p["meets_target"] else "未达标（将触发流程终止）"},
        {"label": "测算条件", "value": f"{p['weight_kg']}kg · {p['size_tier']} · {category}", "sub": "费用为估算口径"},
    ]
    summary = (f"按售价 ${p['price_usd']:.2f}、采购成本 ¥{p['cost_cny']:.2f}（汇率 {p['fx_rate']}）测算：总成本 ${p['total_cost_usd']:.2f}，"
               f"单件净利 ${p['net_profit_usd']:.2f}，净利率 {p['net_margin'] * 100:.1f}%（目标 {p['target_margin'] * 100:.0f}%，{'达标' if p['meets_target'] else '未达标'}）。")
    notes = [p["assumptions_note"], "费用费率见 config.RESEARCH['fee_table']，可在部署时按实际费率调整"]
    if any(str(input_meta.get(k) or "").startswith("默认") for k in ("price_source", "cost_source")):
        notes.insert(0, "售价或采购成本未匹配到 ERP 商品且未由用户提供，当前采用默认示例口径；利润结果仅作示例，请补充实际售价/成本后重跑。")
    stage = _stage("profit", "ok", source="ERP 汇率 + FBA 费用测算模型", confidence="Medium", summary=summary,
                   highlights=highlights,
                   data={"profit": p, "inputs": input_meta, "abort": not p["meets_target"]},
                   notes=notes)
    return stage, p


# --------------------------------------------------------------------------
# 第 8 步：供应商寻源（ERP 供应商 + 报价）
# --------------------------------------------------------------------------
def _supplier_step(keyword: str, sku: str, cost_cny: float, fx_rate: float | None, trial_qty: int | None,
                   input_moq: int | None, quotes: list[dict], suppliers: list[dict], products: dict,
                   force: bool = False, max_price_cny: float | None = None, max_moq: int | None = None,
                   platform: str | None = None) -> dict:
    sup_by_name = {s.get("name"): s for s in suppliers}
    sup_by_code = {s.get("supplier_code"): s for s in suppliers}
    targets: list[dict] = []
    erp_scope = ""
    if sku:
        targets = [q for q in quotes if str(q.get("sku") or "").strip() == sku]
        erp_scope = f"ERP 报价库 · SKU {sku}"
    if not targets:
        toks = _tokens(keyword)
        matched = []
        for q in quotes:
            text = f"{q.get('product_name') or ''} {q.get('sku') or ''}".lower()
            if toks and any(t in text for t in toks):
                matched.append(q)
        targets = matched
        erp_scope = f"ERP 报价库 · 关键词「{keyword}」匹配"
    today_str = config.today().isoformat()

    def _quote_active(q: dict) -> bool:
        status = str(q.get("status") or "").strip().lower()
        if status and status not in ("effective", "active", "enabled", "ok", "启用", "生效"):
            return False
        valid_from = str(q.get("valid_from") or "").strip()[:10]
        valid_to = str(q.get("valid_to") or "").strip()[:10]
        if valid_from and valid_from > today_str:
            return False
        if valid_to and valid_to < today_str:
            return False
        return True

    enabled = [q for q in targets if q.get("enabled") and _quote_active(q)]

    # ERP：同一供应商取最新版本
    latest: dict[str, dict] = {}
    for q in enabled:
        key = q.get("supplier_code") or q.get("supplier_name") or q.get("quote_no")
        if key not in latest or int(_num(q.get("version"), 0) or 0) > int(_num(latest[key].get("version"), 0) or 0):
            latest[key] = q
    erp_cands: list[dict] = []
    for q in latest.values():
        price = _num(q.get("unit_price"))
        cur = (q.get("currency") or "").upper()
        if cur == "CNY":
            price_cny = price
        elif cur == "USD" and fx_rate:
            price_cny = round(price * fx_rate, 2) if price is not None else None
        else:
            # 非 CNY/USD 币种不能套用 USD→CNY 汇率；标为不可比，等待对应汇率
            price_cny = None
        sup = sup_by_name.get(q.get("supplier_name")) or sup_by_code.get(q.get("supplier_code")) or {}
        status_text = str(q.get("status") or "").strip()
        status_label = {"effective": "生效", "active": "生效", "enabled": "启用"}.get(status_text.lower(), status_text or "启用")
        erp_cands.append({
            "source": "erp", "source_label": "ERP 报价库", "source_kind": "erp_quote",
            "quote_no": q.get("quote_no"), "supplier_name": q.get("supplier_name"), "supplier_code": q.get("supplier_code"),
            "supplier_level": sup.get("level"), "supplier_status": sup.get("status_text"),
            "sku": q.get("sku"), "product_name": q.get("product_name"), "unit_price": price, "currency": cur,
            "price_text": (f"¥{price:.2f}" if cur == "CNY" and price is not None else (f"${price:.2f}" if cur == "USD" and price is not None else (f"{price} {cur}" if price is not None else ""))),
            "unit_price_cny": price_cny, "moq": q.get("minimum_quantity"), "lead_days": q.get("lead_days"),
            "valid_from": q.get("valid_from"), "valid_to": q.get("valid_to"), "version": q.get("version"),
            "enabled": q.get("enabled"), "status": q.get("status"), "status_label": status_label,
            "minimum_amount": q.get("minimum_amount"), "is_latest": True,
            "product_url": "", "supplier_url": "", "match_type": "sku" if sku else "keyword",
        })
    erp_cands.sort(key=lambda x: (x["unit_price_cny"] is None, x["unit_price_cny"] if x["unit_price_cny"] is not None else 1e18))

    # 外部实时寻源：1688 / Alibaba.com（失败/需登录时如实降级，不绕过验证）
    external: dict[str, Any] = {}
    if bool(config.CRAWLER.get("supplier_enabled", True)):
        try:
            platform_filter = [p.strip() for p in str(platform or "").lower().replace("alibaba.com", "alibaba").split(",") if p.strip()]
            external = suppliers_crawl.search(
                keyword=keyword,
                product_name=((products.get(sku) or {}).get("name") if sku else ""),
                fx_rate=fx_rate,
                force=force,
                platforms=platform_filter or None,
            )
        except Exception as exc:  # noqa: BLE001
            external = {"ok": False, "items": [], "sources": {}, "degraded": True,
                        "errors": [f"{type(exc).__name__}: {str(exc)[:120]}"],
                        "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
    ext_items = [c for c in (external.get("items") or []) if isinstance(c, dict)]

    # 用户给定的寻源约束：采购单价上限、起订量上限（文档第 8 题）
    constraints = {"max_price_cny": max_price_cny, "max_moq": max_moq}
    constraint_bits: list[str] = []
    if max_price_cny is not None:
        constraint_bits.append(f"采购单价 ≤ ¥{max_price_cny:g}")
    if max_moq is not None:
        constraint_bits.append(f"起订量 ≤ {max_moq} 件")
    constraint_desc = "、".join(constraint_bits)

    def _meets_constraints(c: dict) -> bool:
        if max_price_cny is not None:
            p = c.get("unit_price_cny")
            if p is None or p > max_price_cny:
                return False
        if max_moq is not None:
            moq_val = _num(c.get("moq"))
            if moq_val is None or int(moq_val) > max_moq:
                return False
        return True

    total_before_filter = len(erp_cands) + len(ext_items)
    if constraint_bits:
        erp_cands = [c for c in erp_cands if _meets_constraints(c)]
        ext_items = [c for c in ext_items if _meets_constraints(c)]
    removed_by_filter = total_before_filter - len(erp_cands) - len(ext_items)
    cands = erp_cands + ext_items
    cands.sort(key=lambda c: (c.get("unit_price_cny") is None,
                              c.get("unit_price_cny") if c.get("unit_price_cny") is not None else 0))
    source_counts = Counter(c.get("source") or "erp" for c in cands)
    # FR-011/14.1.1：补齐平台、店铺评分、经营信息与商品链接字段（缺失时标注未知，不编造）
    for c in cands:
        c.setdefault("name", c.get("supplier_name") or c.get("name") or "—")
        c.setdefault("platform", c.get("source_label") or c.get("source") or "ERP 报价库")
        c.setdefault("min_order_qty", c.get("moq"))
        c.setdefault("store_rating", c.get("rating"))
        c.setdefault("contact_info", c.get("contact_info") or c.get("contact") or "需询价时获取")
        c.setdefault("total_revenue", c.get("total_revenue") or c.get("revenue") or c.get("orders"))
        c.setdefault("product_url", c.get("product_url") or "")
        c.setdefault("price", c.get("unit_price_cny") if c.get("unit_price_cny") is not None else c.get("unit_price"))

    def _external_brief() -> str:
        src = (external or {}).get("sources") or {}
        bits = []
        for key, label in (("alibaba", "Alibaba.com"), ("1688", "1688")):
            s = src.get(key)
            if not s:
                continue
            if s.get("ok"):
                bits.append(f"{label} 成功 {s.get('count', 0)} 条")
            else:
                bits.append(f"{label} 未获取（{s.get('status') or 'error'}）")
        return "；".join(bits)

    ext_brief = _external_brief()
    ext_count = len(ext_items)
    src_parts = []
    if erp_cands:
        src_parts.append(erp_scope)
    if ext_count:
        src_parts.append("1688 / Alibaba.com 实时搜索")
    scope_desc = " + ".join(src_parts) or erp_scope or "ERP 报价库 / 外部实时搜索"
    stage_source = scope_desc

    if not cands:
        reason = f"ERP 供应商报价库中未找到与 {('SKU ' + sku) if sku else ('关键词「' + keyword + '」')} 匹配且启用的报价"
        if constraint_bits and removed_by_filter:
            reason += f"；应用寻源条件（{constraint_desc}）后剔除 {removed_by_filter} 条不满足条件的候选"
        if ext_brief:
            reason += f"；外部实时寻源：{ext_brief}"
        if external.get("errors"):
            reason += "；" + "；".join(str(x) for x in external["errors"])[:240]
        ext_notes = (["外部实时寻源：" + ext_brief] if ext_brief else []) + ([f"已应用寻源条件：{constraint_desc}（不满足条件或无对应字段的候选已剔除）"] if constraint_bits else []) + [
            "解读边界：ERP 报价仅代表已入库供应商报价，外部实时报价来自 1688 / Alibaba.com 公开搜索页，均未通过资质、样品、质量、交期审核；需线下询价复核",
        ]
        return _stage("supplier", "missing", source=stage_source, confidence="Low",
                      summary=reason + "；无法给出报价与起订条件，供应链维度不计入评分。",
                      highlights=[{"label": "匹配报价", "value": "0 条", "sub": (constraint_desc or scope_desc)},
                                  {"label": "外部实时寻源", "value": ext_brief or "—", "sub": "1688 / Alibaba.com 公开搜索页"}],
                      data={"candidates": [], "scope": scope_desc, "constraints": constraints,
                            "filtered_out_count": removed_by_filter,
                            "summary": {"count": 0, "erp_count": 0, "external_count": 0, "source_counts": {}},
                            "capital": None, "external": external},
                      notes=ext_notes, error=reason)

    comparable = [c for c in cands if c.get("unit_price_cny") is not None]
    price_cny_list = [c["unit_price_cny"] for c in comparable]
    moqs = [int(c["moq"]) for c in cands if c.get("moq")]
    leads = [int(c["lead_days"]) for c in cands if c.get("lead_days")]
    erp_comparable = [c for c in erp_cands if c.get("unit_price_cny") is not None]
    ext_comparable = [c for c in comparable if c.get("source") in ("1688", "alibaba")]
    erp_best = erp_comparable[0] if erp_comparable else None
    ext_best = ext_comparable[0] if ext_comparable else None
    lowest = comparable[0] if comparable else None
    # 资金占用优先用 ERP 最低报价（外部搜索价可能对应不同规格）；若用户给了 MOQ 上限，优先选择 MOQ 不大于它的报价
    pool = erp_comparable if erp_comparable else ext_comparable
    if input_moq:
        fitting = [c for c in pool if c.get("moq") and int(c["moq"]) <= input_moq]
        cap_best = fitting[0] if fitting else (pool[0] if pool else None)
    else:
        cap_best = pool[0] if pool else None
    cap_basis = "ERP 最低报价" if erp_best else ("外部实时最低报价（线索）" if ext_best else "输入成本")
    cap_cost = cap_best["unit_price_cny"] if cap_best else cost_cny
    if cap_best and cap_best.get("moq"):
        cap_moq = int(cap_best["moq"])
        if input_moq and int(input_moq) >= cap_moq:
            cap_moq = int(input_moq)
    else:
        cap_moq = input_moq or (min(moqs) if moqs else None)
    capital = fee_mod.capital_occupation(cap_cost, cap_moq, trial_qty) if cap_cost else None

    erp_enabled_count = len(enabled)
    highlights = [
        {"label": "候选供应商", "value": f"{len(cands)} 家",
         "sub": f"ERP 启用报价 {erp_enabled_count} 条（同供应商取最新版）" + (f" · 外部实时 {ext_count} 条" if ext_count else "")},
        {"label": "报价区间", "value": f"¥{min(price_cny_list):.2f} ~ ¥{max(price_cny_list):.2f}" if price_cny_list else "—",
         "sub": "折算人民币可比价" + ("（ERP + 外部实时线索）" if ext_count else "")},
        {"label": "最低报价", "value": (f"¥{lowest['unit_price_cny']:.2f} · {lowest['supplier_name']}" if lowest else "—"),
         "sub": (f"原币 {lowest.get('price_text') or str(lowest.get('unit_price'))} · {lowest.get('source_label') or 'ERP 报价库'}" if lowest else "")},
        {"label": "起订量 MOQ", "value": f"{min(moqs)} ~ {max(moqs)} 件" if moqs else "—",
         "sub": "ERP 最新报价" + (" / 外部实时线索" if ext_count else "")},
        {"label": "交期", "value": f"{min(leads)} ~ {max(leads)} 天" if leads else "—",
         "sub": "ERP 最新报价" if leads else "外部实时线索通常未提供交期，需询价确认"},
        {"label": "首批资金占用", "value": f"¥{capital['first_order_capital_cny']:,.2f}" if capital else "—",
         "sub": (f"基于 {cap_basis} · MOQ {capital['moq']} 件 × ¥{capital['unit_cost_cny']:.2f}" if capital else "缺少 MOQ/单价")},
    ]
    if constraint_bits:
        highlights.append({"label": "寻源条件", "value": constraint_desc,
                           "sub": f"已剔除 {removed_by_filter} 条不满足条件的候选"})
    src_summary = []
    if erp_enabled_count:
        src_summary.append(f"ERP 启用报价 {erp_enabled_count} 条（同供应商取最新版本）")
    if ext_count:
        src_summary.append(f"外部实时线索 {ext_count} 条")
    price_summary = f"可比价 ¥{min(price_cny_list):.2f}~¥{max(price_cny_list):.2f}" if price_cny_list else "报价待询价确认"
    summary = (f"在 {scope_desc} 找到 {len(cands)} 家候选（{'、'.join(src_summary)}）："
               f"{price_summary}，"
               f"MOQ {min(moqs) if moqs else '—'}~{max(moqs) if moqs else '—'} 件，"
               f"交期 {min(leads) if leads else '—'}~{max(leads) if leads else '—'} 天。")
    if capital and capital.get("extra_capital_cny"):
        summary += f" 计划试销 {capital['trial_qty']} 件低于 MOQ：需多备 {capital['extra_qty']} 件，多占用货款 ¥{capital['extra_capital_cny']:,.2f}。"

    notes = ["解读边界：ERP 报价仅是线索，不代表供应商已通过资质、样品、质量、交期、知识产权或贸易条款审核",
             "报价按供应商最新启用版本展示；外币报价按 ERP 汇率折算为人民币用于比较"]
    if constraint_bits:
        notes.append(f"已应用寻源条件：{constraint_desc}；剔除 {removed_by_filter} 条不满足条件的候选（缺少价格或 MOQ 的候选按不满足处理）")
    if external:
        ext_line = "外部实时寻源：" + (ext_brief or "未返回数据")
        if external.get("errors"):
            ext_line += "；" + "；".join(str(x) for x in external["errors"])[:240]
        notes.append(ext_line + "。外部报价来自 1688 / Alibaba.com 公开搜索页，规格、MOQ、交期、资质未核验，采购前需询价确认；1688 需用户本人登录 Cookie，未绕过登录或安全验证。")
    confidence = "High" if (erp_cands and sku) else ("Medium" if erp_cands else "Low")
    return _stage("supplier", "ok", source=stage_source, confidence=confidence, summary=summary,
                  highlights=highlights,
                  data={"candidates": cands, "scope": scope_desc, "constraints": constraints,
                        "filtered_out_count": removed_by_filter,
                        "summary": {"count": len(cands), "enabled_quotes": erp_enabled_count,
                                    "erp_count": len(erp_cands), "external_count": ext_count,
                                    "source_counts": dict(source_counts),
                                    "price_min_cny": min(price_cny_list) if price_cny_list else None,
                                    "price_max_cny": max(price_cny_list) if price_cny_list else None,
                                    "moq_min": min(moqs) if moqs else None,
                                    "moq_max": max(moqs) if moqs else None,
                                    "lead_min": min(leads) if leads else None,
                                    "lead_max": max(leads) if leads else None,
                                    "best": lowest, "erp_best": erp_best, "external_best": ext_best},
                        "capital": capital, "capital_basis": cap_basis, "external": external},
                  notes=notes)


# --------------------------------------------------------------------------
# 第 9 步：综合评分
# --------------------------------------------------------------------------
def _score_step(kw: str, mp: str, sku: str, sample: list, sample_source: str, trend: dict, market_stats: dict,
                comp_price: dict, profit: dict | None, supplier: dict | None, category: dict, aborted_at: str | None, abort_reason: str | None,
                assumptions: dict | None = None) -> dict:
    weights = dict(config.RESEARCH["weights"])
    dims: list[dict] = []

    # 市场
    if sample_source == "amazon" and market_stats.get("reviews_total") is not None:
        tr = market_stats["reviews_total"] or 0
        score = 35 + 12 * math.log10(tr + 1)
        if market_stats.get("rating_avg"):
            score += (market_stats["rating_avg"] - 4.0) * 6
        if market_stats.get("new_ratio") is not None and market_stats["new_ratio"] >= 0.1:
            score += 6
        conf = "Medium"
        reason = f"Amazon 样本 {market_stats['sample_size']} 个，评论合计 {tr:,}、平均评分 {market_stats.get('rating_avg')}，按需求规模对数换算"
    elif sample_source == "erp":
        n = market_stats.get("sample_size") or 0
        score = 30 + 1.6 * n + (10 if n >= 20 else 0)
        conf = "Low"
        reason = f"ERP 同类目在售商品 {n} 个（替代样本），按同类目商品数量换算；缺 Amazon 需求数据"
    else:
        score, conf, reason = None, "Low", "缺少市场样本，市场维度不计入"
    dims.append({"key": "market", "name": "市场需求", "weight": weights["market"], "score": round(_clip(score), 1) if score is not None else None,
                 "confidence": conf, "reason": reason})

    # 趋势
    if trend.get("fallback"):
        score, conf = 55.0, "Low"
        reason = "Google Trends 数据不可用，按业务规则降级为「稳定」中性分 55（不应理解为已证实需求稳定）"
    else:
        d = trend.get("direction")
        g = float(trend.get("growth") or 0)
        if d == "up":
            score, conf = _clip(78 + g * 0.8, 78, 100), "Medium"
            reason = f"Google Trends 后半段均值较前半段 +{g:.1f}%（上升），按增长幅度换算"
        elif d == "down":
            score, conf = 25.0, "Medium"
            reason = f"Google Trends 后半段均值较前半段 {g:.1f}%（下行），需求走弱"
        else:
            score, conf = 60.0, "Medium"
            reason = f"Google Trends 前后半段变化 {g:.1f}%（稳定）"
    dims.append({"key": "trend", "name": "趋势", "weight": weights["trend"], "score": round(score, 1), "confidence": conf, "reason": reason})

    # 竞争（分数越高=竞争环境越友好）
    cr3 = market_stats.get("cr3_review_share")
    med_rev = market_stats.get("reviews_median")
    if sample_source == "amazon" and cr3 is not None and med_rev is not None:
        score = 100 - 45 * cr3 - 20 * min(1.0, math.log10(med_rev + 1) / 4.0)
        conf = "Medium"
        reason = f"前三大品牌评论份额 {cr3 * 100:.0f}%，样本评论中位数 {med_rev:.0f} 条：集中度与评论壁垒越高，竞争分越低"
    elif sample_source == "erp":
        n = market_stats.get("sample_size") or 0
        prices = [s.get("price") for s in sample if s.get("price")]
        cv = (statistics.pstdev(prices) / (sum(prices) / len(prices))) if len(prices) > 1 and sum(prices) > 0 else 0.0
        score = _clip(85 - 1.1 * n - min(15, cv * 40), 20, 85)
        conf = "Low"
        reason = f"ERP 同类目商品 {n} 个、价格离散系数 {cv:.2f}（替代口径）：商品越多、价格越分散，竞争越激烈"
    else:
        score, conf, reason = None, "Low", "缺少竞品样本，竞争维度不计入"
    dims.append({"key": "competition", "name": "竞争格局", "weight": weights["competition"], "score": round(score, 1) if score is not None else None,
                 "confidence": conf, "reason": reason})

    # 盈利
    default_basis = bool(assumptions and (
        str(assumptions.get("price_source") or "").startswith("默认")
        or str(assumptions.get("cost_source") or "").startswith("默认")))
    if profit and not default_basis:
        m = float(profit.get("net_margin") or 0)
        score = _clip(m / 0.35 * 100, 0, 100)
        conf = "Medium"
        reason = f"净利率 {m * 100:.1f}% ÷ 35% × 100（售价 ${profit['price_usd']:.2f}，总成本 ${profit['total_cost_usd']:.2f}，目标 {profit['target_margin'] * 100:.0f}%）"
    elif profit and default_basis:
        score, conf, reason = None, "Low", "利润测算使用默认示例售价/成本，不参与评分；请补充实际售价/成本或关联 ERP SKU"
    else:
        score, conf, reason = None, "Low", "利润测算未完成，盈利维度不计入"
    dims.append({"key": "profit", "name": "盈利能力", "weight": weights["profit"], "score": round(score, 1) if score is not None else None,
                 "confidence": conf, "reason": reason})

    # 供应链
    sup_sum = (supplier or {}).get("data", {}).get("summary") if supplier else None
    if supplier and supplier.get("status") == "ok" and sup_sum and sup_sum.get("count"):
        n = sup_sum["count"]
        score = 50.0
        notes = []
        if n >= 3:
            score += 12; notes.append(f"候选 {n} 家≥3 家")
        moq_min = sup_sum.get("moq_min") or 0
        trial = None
        cap = supplier["data"].get("capital")
        if cap and cap.get("trial_qty"):
            trial = cap["trial_qty"]
        if moq_min and trial and moq_min <= trial:
            score += 12; notes.append(f"最低 MOQ {moq_min} ≤ 试销 {trial}")
        elif moq_min and moq_min <= 300:
            score += 6; notes.append(f"最低 MOQ {moq_min} ≤ 300")
        lead_min = sup_sum.get("lead_min") or 999
        if lead_min <= 15:
            score += 10; notes.append(f"最短交期 {lead_min} 天≤15 天")
        else:
            score += 4; notes.append(f"最短交期 {lead_min} 天")
        best = sup_sum.get("best")
        base_cost = (profit or {}).get("cost_cny") or 0
        if best and base_cost and best["unit_price_cny"] <= base_cost:
            score += 8; notes.append(f"最低报价 ¥{best['unit_price_cny']:.2f} ≤ 测算成本 ¥{base_cost:.2f}")
        score = _clip(score, 0, 100)
        conf = "High" if (supplier.get("confidence") == "High") else "Medium"
        reason = "ERP 报价：" + "；".join(notes)
    else:
        score, conf, reason = None, "Low", "ERP 报价库无匹配货源，供应链维度不计入"
    dims.append({"key": "supply", "name": "供应链", "weight": weights["supply"], "score": round(score, 1) if score is not None else None,
                 "confidence": conf, "reason": reason})

    available = [d for d in dims if d["score"] is not None]
    missing = [d["name"] for d in dims if d["score"] is None]
    wsum = sum(d["weight"] for d in available) or 1.0
    total = 0.0
    for d in dims:
        if d["score"] is None:
            d["renormalized_weight"] = 0.0
            d["weighted"] = 0.0
        else:
            d["renormalized_weight"] = round(d["weight"] / wsum, 4)
            d["weighted"] = round(d["renormalized_weight"] * d["score"], 2)
            total += d["renormalized_weight"] * d["score"]
    total = round(total, 1)
    if total >= 80:
        grade = "A"
    elif total >= 65:
        grade = "B"
    elif total >= 50:
        grade = "C"
    else:
        grade = "D"
    raw_grade = grade
    missing_count = len(missing)
    # 数据完整性约束：缺失 1 维最高 B；缺失 ≥2 维最高 C 且不得给 go
    if missing_count >= 1 and grade == "A":
        grade = "B"
    if missing_count >= 2 and grade in ("A", "B"):
        grade = "C"
    if aborted_at:
        recommendation = "放弃 / 暂缓（流程提前终止）"
        action = "abandon"
    elif missing_count >= 2:
        if total >= 50:
            recommendation = f"谨慎（数据不足：缺失 {'、'.join(missing)}，补齐后再评估）"
            action = "caution"
        else:
            recommendation = "不建议（数据不足且综合得分偏低）"
            action = "abandon"
    elif grade == "A":
        recommendation = "进入（强烈推荐，建议打样与询价验证）"
        action = "go"
    elif grade == "B":
        recommendation = "推荐（先小批量试销/询价，补齐低分项）"
        action = "go"
    elif grade == "C":
        recommendation = "谨慎（补齐数据后再评估）"
        action = "caution"
    else:
        recommendation = "不建议（放弃当前品类）"
        action = "abandon"
    lows = [f"{d['name']}（{d['score']}）" for d in dims if d["score"] is not None and d["score"] < 60]
    explanation = (f"综合得分 {total}（{grade} 级）。按权重 "
                   + "、".join(f"{d['name']} {int(d['weight'] * 100)}%" for d in dims)
                   + " 加权" + (f"；缺失维度 {('、'.join(missing))} 已剔除并重新归一化权重" if missing else "")
                   + (f"；低分项：{'、'.join(lows)}" if lows else "") + "。")
    if raw_grade != grade:
        explanation += f" 因缺失 {missing_count} 个维度，等级由 {raw_grade} 下调为 {grade}，不得给 A/go。"
    if aborted_at:
        explanation += f" 流程在第 {aborted_at} 步提前终止：{abort_reason}"
    data = {"total": total, "grade": grade, "grade_raw": raw_grade, "action": action, "recommendation": recommendation,
            "dims": dims, "missing_dims": missing,
            "aborted": bool(aborted_at), "abort_reason": abort_reason, "aborted_at": aborted_at,
            "explanation": explanation,
            "grade_rule": "A ≥ 80（强烈推荐）；B 65–79.9（推荐）；C 50–64.9（谨慎）；D < 50（不建议）；缺失≥1维最高 B，缺失≥2维最高 C 且不得 go",
            "recommendation_rule": "go / caution / abandon；流程提前终止 → abandon；缺失≥2维 → caution/abandon",
            "weights": weights}
    highlights = [
        {"label": "综合得分", "value": f"{total} / 100", "sub": f"{grade} 级 · {recommendation}"},
        {"label": "已计入维度", "value": f"{len(available)} / 5", "sub": ("缺失：" + "、".join(missing)) if missing else "五维完整"},
        {"label": "市场需求 / 趋势", "value": f"{dims[0]['score'] if dims[0]['score'] is not None else '—'} / {dims[1]['score']}",
         "sub": f"权重 {int(weights['market'] * 100)}% / {int(weights['trend'] * 100)}%"},
        {"label": "竞争 / 盈利 / 供应链", "value": f"{dims[2]['score'] if dims[2]['score'] is not None else '—'} / {dims[3]['score'] if dims[3]['score'] is not None else '—'} / {dims[4]['score'] if dims[4]['score'] is not None else '—'}",
         "sub": f"权重 {int(weights['competition'] * 100)}% / {int(weights['profit'] * 100)}% / {int(weights['supply'] * 100)}%"},
    ]
    return _stage("score", "ok", source="五维加权评分模型", confidence="Medium" if not missing else "Low",
                  summary=explanation, highlights=highlights, data=data,
                  notes=["评分适合作为筛选和讨论起点；分项依赖前序数据与口径，缺失或估算信息会降低总分的解释力",
                         "综合评分不能替代真实销量验证、供应商资质审核与完整成本复核"])


# --------------------------------------------------------------------------
# 编排入口
# --------------------------------------------------------------------------
def run_research(params: dict[str, Any], progress_id: str | None = None) -> dict[str, Any]:
    keyword = str(params.get("keyword") or "").strip()
    if not keyword:
        raise ValueError("keyword 不能为空")
    progress_start(progress_id)
    marketplace = str(params.get("marketplace") or config.RESEARCH["default_marketplace"]).upper()
    if marketplace not in ("US", "UK", "DE", "JP", "CA"):
        marketplace = "US"
    sku_input = str(params.get("sku") or "").strip()
    sku = sku_input
    timeframe = str(params.get("timeframe") or config.RESEARCH["default_timeframe"])
    force = bool(params.get("force"))

    # ---- ERP 基础数据 ----
    erp_error = None
    products: dict[str, dict] = {}
    quotes: list[dict] = []
    suppliers: list[dict] = []
    fx_rate = None
    try:
        products = ds.product_map(force=force)
        quotes = ds.load_quotes(force=force)
        suppliers = ds.load_suppliers(force=force)
        fx = ds.load_exchange_rates(force=force)
        for r in fx.get("items") or []:
            if (r.get("base_currency") or "").upper() == "USD" and (r.get("quote_currency") or "").upper() == "CNY" and r.get("rate"):
                fx_rate = float(r["rate"])
                break
    except ERPError as exc:
        erp_error = exc.message
    selected = products.get(sku) if sku else None
    sku_auto = False
    if selected is None:
        # 未指定 SKU 时：仅在关键词唯一命中 ERP 商品时自动关联，避免拿默认示例售价/成本测算
        picked, picked_sku, auto = resolve_product(keyword, sku, products)
        if picked is not None:
            selected = picked
            if auto and picked_sku:
                sku = picked_sku
            sku_auto = auto

    # ---- 参数与假设 ----
    def inp(name, default=None, cast=float):
        v = params.get(name)
        if v is None or v == "":
            return default
        try:
            return cast(v)
        except (TypeError, ValueError):
            return default

    user_price = _num(params.get("price_usd"))
    erp_price, erp_price_src = erp_price_usd(selected, fx_rate)
    if user_price is not None:
        price_usd = user_price; price_source = "用户输入"
    elif erp_price is not None:
        price_usd = erp_price; price_source = erp_price_src
    else:
        price_usd = config.RESEARCH["profit_price_usd"]; price_source = "默认示例售价"
    default_cost = round(config.RESEARCH["profit_cost_usd"] * (fx_rate or 7.12), 2)
    user_cost = _num(params.get("cost_cny"))
    if user_cost is not None:
        cost_cny = user_cost; cost_source = "用户输入"
    elif selected and selected.get("cost") not in (None, ""):
        cost_cny = float(selected["cost"]); cost_source = "ERP 商品采购成本"
    else:
        cost_cny = default_cost; cost_source = "默认示例成本"
    weight_kg = inp("weight_kg", config.RESEARCH["profit_weight_kg"])
    input_moq = inp("moq", None, int)
    max_price_cny = _num(params.get("max_price_cny"))
    max_moq = inp("max_moq", None, int)
    trial_qty = inp("trial_qty", 100, int)
    extra_freight = inp("extra_freight_cny", 0.0)
    max_keywords = inp("max_keywords", None, int)
    max_reviews = inp("max_reviews", None, int)
    platform_filter = str(params.get("platform") or "").strip() or None
    category_node = str(params.get("category_node") or params.get("category") or "").strip() or None
    category_depth = inp("depth", None, int)
    length_cm = inp("length_cm", None)
    width_cm = inp("width_cm", None)
    height_cm = inp("height_cm", None)
    import_duty_rate = inp("import_duty_rate", None)
    assumptions = {
        "keyword": keyword, "marketplace": marketplace, "erp_sku": sku or None, "timeframe": timeframe,
        "sku_source": ("用户指定" if sku_input else ("关键词自动匹配 ERP 商品" if sku_auto else "未指定")),
        "product_name": (selected or {}).get("name"),
        "price_usd": price_usd, "price_source": price_source,
        "cost_cny": cost_cny, "cost_source": cost_source,
        "weight_kg": weight_kg, "moq": input_moq, "trial_qty": trial_qty, "extra_freight_cny": extra_freight,
        "max_price_cny": max_price_cny, "max_moq": max_moq, "max_keywords": max_keywords,
        "dimensions_cm": [length_cm or config.RESEARCH["profit_length_cm"],
                          width_cm or config.RESEARCH["profit_width_cm"],
                          height_cm or config.RESEARCH["profit_height_cm"]],
        "import_duty_rate": import_duty_rate if import_duty_rate is not None else config.RESEARCH["fee_table"].get("import_duty_rate", 0.0),
        "fx_rate_usd_cny": fx_rate, "fee_table": config.RESEARCH["fee_table"], "profit_target_margin": config.RESEARCH["profit_target_margin"],
        "erp_error": erp_error,
    }

    stages: list[dict] = []
    aborted_at = None
    abort_reason = None
    stage_map: dict[str, dict] = {}
    profit: dict | None = None

    # 1 市场概览
    progress_mark(progress_id, "market", "running")
    market_stage, sample, sample_source = _market_step(keyword, marketplace, products, selected)
    progress_mark_stage(progress_id, market_stage)
    stages.append(market_stage); stage_map["market"] = market_stage
    market_stats = market_stage["data"].get("stats") or {}

    # 2 趋势分析
    progress_mark(progress_id, "trend", "running")
    try:
        trend_res = trends_mod.fetch(keyword, marketplace, timeframe, force=force)
    except Exception as exc:  # noqa: BLE001
        trend_res = trends_mod._fallback(keyword, marketplace, timeframe, f"{type(exc).__name__}: {str(exc)[:120]}")
    tdir = trend_res.get("direction", "stable")
    fallback = bool(trend_res.get("fallback"))
    if fallback:
        t_highlights = [
            {"label": "趋势方向", "value": "稳定（降级）", "sub": "Google Trends 数据不可用，不代表需求已证实稳定"},
            {"label": "前后半段变化", "value": "—", "sub": "无数据"},
            {"label": "峰值月份", "value": "—", "sub": "无数据"},
            {"label": "数据来源", "value": "Google Trends（不可用）", "sub": "置信度 Low"},
        ]
        t_summary = f"Google Trends 数据不可用（{str(trend_res.get('error'))[:80]}），按业务规则降级为「稳定」方向并标记低置信度；趋势得分按中性 55 分计。"
        t_status, t_conf, t_src = "degraded", "Low", "Google Trends（数据不可用，降级）"
        t_notes = ["业务规则：数据无法取得时可能返回稳定方向并标记低置信度，这种结果不应理解为已证实需求稳定", "可稍后重试或配置可访问 Google Trends 的网络环境"]
    else:
        t_highlights = [
            {"label": "趋势方向", "value": {"up": "上升", "down": "下降", "stable": "稳定"}.get(tdir, tdir), "sub": f"后半段均值较前半段 {trend_res.get('growth')}%"},
            {"label": "变化率", "value": f"{trend_res.get('growth')}%", "sub": str(trend_res.get("formula") or "")[:60]},
            {"label": "峰值月份", "value": "、".join(f"{p['year']}-{p['month']:02d}" for p in (trend_res.get("peak_months") or [])[:3]) or "—",
             "sub": "月度相对热度最高的前 3 个月"},
            {"label": "数据来源", "value": trend_res.get("source"), "sub": f"时间范围 {timeframe} · 月度热度均值"},
        ]
        t_summary = (f"Google Trends 判断为「{ {'up': '上升', 'down': '下降', 'stable': '稳定'}.get(tdir, tdir) }」：后半段均值较前半段 {trend_res.get('growth')}%；"
                     f"峰值月份：{'、'.join(p['label'] for p in (trend_res.get('peak_months') or [])[:3]) or '—'}。")
        t_status, t_conf, t_src = "ok", "Medium", trend_res.get("source") or "Google Trends"
        t_notes = ["Google Trends 为相对热度指数，不等同于实际搜索量或销售额", "方向判定：后半段均值 > 前半段 × 1.1 为上升，< 0.9 为下降，否则稳定；至少需要 4 个月数据"]
    trend_stage = _stage("trend", t_status, source=t_src, confidence=t_conf, summary=t_summary, highlights=t_highlights,
                         data={"direction": tdir, "direction_label": {"up": "上升", "down": "下降", "stable": "稳定"}.get(tdir, tdir),
                               "growth": trend_res.get("growth"), "yoy_growth": trend_res.get("yoy_growth"),
                               "evidence": trend_res.get("evidence"), "formula": trend_res.get("formula"),
                               "peak_months": trend_res.get("peak_months") or [], "seasonality": trend_res.get("seasonality"),
                               "series": trend_res.get("data") or [],
                               "fallback": fallback, "error": trend_res.get("error"), "timeframe": timeframe,
                               "marketplace": marketplace, "keyword": keyword},
                         notes=t_notes, error=trend_res.get("error") if fallback else None)
    progress_mark_stage(progress_id, trend_stage)
    stages.append(trend_stage); stage_map["trend"] = trend_stage

    remaining = ["category", "competitor", "review", "keyword", "profit", "supplier"]
    if tdir == "down" and not fallback:
        aborted_at = "2 · 趋势分析"
        abort_reason = f"Google Trends 判定趋势下行（后半段均值较前半段 {trend_res.get('growth')}%），按业务规则提前终止后续阶段"
    elif fallback:
        # 趋势数据不可用不触发终止（业务说明：降级为稳定/低置信度）
        pass

    # 3 类目穿透
    if aborted_at:
        for k in remaining:
            stage_map[k] = _skipped(k, abort_reason)
            progress_mark_stage(progress_id, stage_map[k])
    else:
        progress_mark(progress_id, "category", "running")
        cat_stage = _category_step(keyword, products, selected, sample, sample_source == "amazon",
                                   fx_rate=fx_rate, force=force, category_node=category_node, depth=category_depth)
        stage_map["category"] = cat_stage
        progress_mark_stage(progress_id, cat_stage)

        # 4 竞品分析
        progress_mark(progress_id, "competitor", "running")
        comp_stage = _competitor_step(sample, sample_source)
        stage_map["competitor"] = comp_stage
        progress_mark_stage(progress_id, comp_stage)

        # 5 评论分析（FR-003：复用竞品阶段提取的 ASIN 列表）
        progress_mark(progress_id, "review", "running")
        comp_asins = ((comp_stage.get("data") or {}).get("asins") or [])
        rev_stage = _review_step(sample, sample_source, marketplace, asins=comp_asins or None, max_reviews=max_reviews)
        stage_map["review"] = rev_stage
        progress_mark_stage(progress_id, rev_stage)

        # 6 关键词研究
        progress_mark(progress_id, "keyword", "running")
        kw_stage = _keyword_step(keyword, marketplace, sample, sample_source, products, selected, max_keywords=max_keywords)
        stage_map["keyword"] = kw_stage
        progress_mark_stage(progress_id, kw_stage)

        # 7 利润测算
        progress_mark(progress_id, "profit", "running")
        profit = None
        if fx_rate:
            profit_stage, profit = _profit_step(price_usd, cost_cny, fx_rate, weight_kg, extra_freight,
                                                 (selected.get("category") if selected else config.RESEARCH["profit_category"]),
                                                 {"price_usd": price_usd, "cost_cny": cost_cny,
                                                  "price_source": price_source, "cost_source": cost_source, "weight_kg": weight_kg,
                                                  "extra_freight_cny": extra_freight, "fx_rate": fx_rate,
                                                  "length_cm": length_cm, "width_cm": width_cm, "height_cm": height_cm,
                                                  "import_duty_rate": import_duty_rate,
                                                  "marketplace": marketplace,
                                                  "fx_source": "ERP /api/v1/exchange-rates（USD→CNY）"}, marketplace=marketplace)
            stage_map["profit"] = profit_stage
            progress_mark_stage(progress_id, profit_stage)
            if not profit["meets_target"] and not aborted_at:
                aborted_at = "7 · 利润测算"
                abort_reason = f"净利率 {profit['net_margin'] * 100:.1f}% 低于目标 {profit['target_margin'] * 100:.0f}%，按业务规则提前终止后续阶段"
        else:
            stage_map["profit"] = _stage("profit", "failed", source="ERP 汇率", confidence="Low",
                                         summary="ERP 未提供 USD→CNY 汇率，无法完成利润测算；流程终止。",
                                         notes=["请检查 /api/v1/exchange-rates 是否包含 USD→CNY 生效汇率"], error="缺少 USD→CNY 汇率")
            progress_mark_stage(progress_id, stage_map["profit"])
            aborted_at = "7 · 利润测算"
            abort_reason = "缺少 USD→CNY 汇率，无法测算利润"

        # 8 供应商寻源
        if aborted_at:
            stage_map["supplier"] = _skipped("supplier", abort_reason)
            progress_mark_stage(progress_id, stage_map["supplier"])
            supplier_stage = None
        else:
            progress_mark(progress_id, "supplier", "running")
            supplier_stage = _supplier_step(keyword, sku, cost_cny, fx_rate, trial_qty, input_moq, quotes, suppliers, products,
                                            force=force, max_price_cny=max_price_cny, max_moq=max_moq, platform=platform_filter)
            stage_map["supplier"] = supplier_stage
            progress_mark_stage(progress_id, supplier_stage)

    # 9 综合评分
    progress_mark(progress_id, "score", "running")
    score_stage = _score_step(keyword, marketplace, sku, sample, sample_source, trend_stage["data"], market_stats,
                              ((stage_map.get("competitor") or {}).get("data") or {}).get("price") or {}, profit, stage_map.get("supplier"),
                              stage_map.get("category", {}).get("data") or {}, aborted_at, abort_reason,
                              assumptions={"price_source": price_source, "cost_source": cost_source})
    stage_map["score"] = score_stage
    progress_mark_stage(progress_id, score_stage)
    ordered = [stage_map[k] for k, _, _ in STAGE_NAMES]
    score = score_stage["data"]

    run_id = "RS" + datetime.now().strftime("%Y%m%d%H%M%S") + "".join(random.choice("abcdef0123456789") for _ in range(4))
    confs = [s["confidence"] for s in ordered if s["status"] in ("ok", "degraded", "missing") and s["confidence"] in ("High", "Medium", "Low")]
    low_n = sum(1 for c in confs if c == "Low"); high_n = sum(1 for c in confs if c == "High")
    data_conf = "高" if (low_n == 0 and high_n >= 2) else ("低" if low_n >= max(2, len(confs) / 2) else "中")
    result = {
        "run_id": run_id, "keyword": keyword, "marketplace": marketplace, "erp_sku": sku or None,
        "product_name": (selected or {}).get("name") if selected else None,
        "status": "aborted" if aborted_at else "completed", "aborted_at": aborted_at, "abort_reason": abort_reason,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "duration_ms": 0,
        "assumptions": assumptions, "stages": ordered, "score": score, "data_confidence": data_conf,
        "disclaimer": "本报告为选品调研辅助结论：Amazon/Google Trends 数据受采集样本与网络可用性影响；ERP 报价为线索而非资质审核；评分与利润为测算口径，正式投入前需人工复核真实需求、供应商资质、完整成本与合规要求。",
    }
    try:
        from contexts.selection.application import report as report_mod
        result["report_markdown"] = report_mod.build_markdown_report(result)
    except Exception:  # noqa: BLE001
        result["report_markdown"] = "（报告生成失败，请查看各阶段 JSON 数据）"
    _save_run(result)
    progress_finish(progress_id, result)
    return result


# --------------------------------------------------------------------------
# 存储与历史
# --------------------------------------------------------------------------
def _run_file(run_id: str) -> Path:
    RESEARCH_DIR.mkdir(parents=True, exist_ok=True)
    return RESEARCH_DIR / f"{run_id}.json"


def md_file(run_id: str) -> Path:
    """Markdown 报告落盘路径（output/research/<run_id>.md）。"""
    return config.OUTPUT_DIR / "research" / f"{run_id}.md"


def _save_run(result: dict) -> None:
    try:
        _run_file(result["run_id"]).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    # 单独落盘 Markdown 报告（FR-013：输出带来源/证据/置信度/更新时间的 md 报告）
    md = result.get("report_markdown")
    if md:
        try:
            md_file(result["run_id"]).parent.mkdir(parents=True, exist_ok=True)
            md_file(result["run_id"]).write_text(md, encoding="utf-8")
        except OSError:
            pass
    research_store.save_record(result)


def list_runs(limit: int = 12) -> list[dict]:
    return research_store.list_records(limit)


def get_run(run_id: str) -> dict | None:
    run_id = re.sub(r"[^A-Za-z0-9]", "", run_id or "")
    if not run_id:
        return None
    fp = _run_file(run_id)
    if fp.exists():
        try:
            return json.loads(fp.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            pass
    return research_store.get_record(run_id)
