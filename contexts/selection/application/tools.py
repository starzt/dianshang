# -*- coding: utf-8 -*-
"""选品单工具查询与 6 小时结果缓存（V1.2 FR-002 / FR-016 / ACC-008 / ACC-023）。"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from shared.infrastructure import config
from contexts.selection.infrastructure import erp_repository as ds
from contexts.selection.domain import fees as fee_mod
from contexts.selection.application import pipeline
from contexts.selection.infrastructure import trends as trends_mod
from contexts.selection.domain.intent import INTENT_LABELS

TOOLS_DIR = config.CACHE_DIR / "research" / "tools"
_MEM_CACHE: dict[str, tuple[float, dict]] = {}


def _ttl() -> float:
    return float(config.RESEARCH.get("tool_cache_hours", 6.0)) * 3600


class ToolError(Exception):
    pass


def _cache_path(tool: str, params: dict[str, Any]) -> Path:
    key = hashlib.sha1(json.dumps({"tool": tool, "params": params}, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:24]
    return TOOLS_DIR / f"{tool}_{key}.json"


def _cache_get(tool: str, params: dict[str, Any]) -> dict | None:
    if not config.ERP["cache_enabled"]:
        return None
    mem_key = f"{tool}|{json.dumps(params, ensure_ascii=False, sort_keys=True, default=str)}"
    mem = _MEM_CACHE.get(mem_key)
    if mem and time.time() - mem[0] < _ttl():
        raw = dict(mem[1])
        raw["hit_count"] = int(raw.get("hit_count") or 0) + 1
        _MEM_CACHE[mem_key] = (mem[0], raw)
        out = dict(raw["data"])
        out["cached"] = True
        out["cache_entry"] = {k: raw.get(k) for k in ("key", "created_at", "ttl_hours", "hit_count")}
        return out
    fp = _cache_path(tool, params)
    if not fp.exists():
        return None
    try:
        raw = json.loads(fp.read_text(encoding="utf-8"))
        if time.time() - float(raw.get("fetched_at", 0)) < _ttl():
            raw["hit_count"] = int(raw.get("hit_count") or 0) + 1
            try:
                fp.write_text(json.dumps(raw, ensure_ascii=False, default=str), encoding="utf-8")
            except OSError:
                pass
            _MEM_CACHE[mem_key] = (float(raw.get("fetched_at") or time.time()), raw)
            out = dict(raw["data"])
            out["cached"] = True
            out["cache_entry"] = {k: raw.get(k) for k in ("key", "created_at", "ttl_hours", "hit_count")}
            return out
    except Exception:  # noqa: BLE001
        pass
    return None


def _cache_put(tool: str, params: dict[str, Any], data: dict[str, Any]) -> None:
    try:
        TOOLS_DIR.mkdir(parents=True, exist_ok=True)
        now = time.time()
        payload = {"fetched_at": now, "created_at": now, "key": _cache_path(tool, params).stem,
                   "ttl_hours": float(config.RESEARCH.get("tool_cache_hours", 6.0)), "hit_count": 0,
                   "tool": tool, "params": params, "data": data}
        _MEM_CACHE[f"{tool}|{json.dumps(params, ensure_ascii=False, sort_keys=True, default=str)}"] = (now, payload)
        _cache_path(tool, params).write_text(json.dumps(payload, ensure_ascii=False, default=str), encoding="utf-8")
    except OSError:
        pass


def clear_cache() -> int:
    _MEM_CACHE.clear()
    n = 0
    if TOOLS_DIR.exists():
        for p in TOOLS_DIR.glob("*.json"):
            try:
                p.unlink(); n += 1
            except OSError:
                pass
    return n


def _load_context(params: dict[str, Any]) -> tuple[dict[str, dict], dict[str, Any], float | None, dict | None]:
    products = ds.product_map()
    quotes = ds.load_quotes()
    suppliers = ds.load_suppliers()
    fx = ds.load_exchange_rates()
    fx_rate = None
    for r in fx.get("items") or []:
        if (r.get("base_currency") or "").upper() == "USD" and (r.get("quote_currency") or "").upper() == "CNY" and r.get("rate"):
            fx_rate = float(r["rate"])
            break
    keyword = str(params.get("keyword") or "").strip()
    sku = str(params.get("sku") or "").strip()
    selected, picked_sku, auto = pipeline.resolve_product(keyword, sku, products)
    return products, {"quotes": quotes, "suppliers": suppliers, "selected": selected,
                      "sku": picked_sku or sku, "sku_auto": auto}, fx_rate, selected


def _market_sample(keyword: str, marketplace: str, products: dict, selected: dict | None) -> tuple[list[dict], str]:
    stage, sample, src = pipeline._market_step(keyword, marketplace, products, selected)
    return sample, src


def run_tool(intent: str, params: dict[str, Any], use_cache: bool = True) -> dict[str, Any]:
    """执行单工具查询，返回结构化结果；失败抛 ToolError 由上层降级为 qna。"""
    if intent not in INTENT_LABELS or intent in ("full_pipeline", "qna"):
        raise ToolError(f"不支持的单工具意图：{intent}")
    keyword = str(params.get("keyword") or "").strip()
    marketplace = str(params.get("marketplace") or config.RESEARCH.get("default_marketplace", "US")).upper()
    if not keyword:
        raise ToolError("缺少关键词")
    cache_params = {"keyword": keyword, "marketplace": marketplace,
                    **{k: v for k, v in params.items() if k in ("sku", "price_usd", "cost_cny", "weight_kg", "moq", "trial_qty",
                                                               "extra_freight_cny", "timeframe", "max_price_cny", "max_moq",
                                                               "max_keywords", "length_cm", "width_cm", "height_cm", "import_duty_rate")}}
    # 寻源使用供应商采集层缓存，使登录态与数据源开关变更立即生效。
    if use_cache and intent != "supplier":
        hit = _cache_get(intent, cache_params)
        if hit:
            return hit
    updated = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        products, ctx, fx_rate, selected = _load_context(params)
        base = {"intent": intent, "tool": INTENT_LABELS[intent], "keyword": keyword, "marketplace": marketplace,
                "updated_at": updated, "cached": False}
        if intent == "profit":
            if not fx_rate:
                raise ToolError("缺少 USD→CNY 汇率，停止利润测算（不使用今天汇率或默认按 1）")
            erp_price, _price_src = pipeline.erp_price_usd(selected, fx_rate)
            price = float(params.get("price_usd") or erp_price or config.RESEARCH["profit_price_usd"])
            default_cost = round(config.RESEARCH["profit_cost_usd"] * fx_rate, 2)
            cost = float(params.get("cost_cny") or (selected.get("cost") if selected and selected.get("cost") not in (None, "") else default_cost))
            p = fee_mod.estimate_profit(price, cost, fx_rate, weight_kg=params.get("weight_kg"),
                                        extra_freight_cny=params.get("extra_freight_cny") or 0.0,
                                        category=(selected or {}).get("category") or config.RESEARCH["profit_category"],
                                        dimensions_cm=tuple(float(params.get(k) or config.RESEARCH[f"profit_{k}"])
                                                            for k in ("length_cm", "width_cm", "height_cm")),
                                        import_duty_rate=float(params["import_duty_rate"]) if params.get("import_duty_rate") not in (None, "") else None,
                                        marketplace=marketplace)
            base.update({"profit": p, "confidence": "Medium", "source": "ERP exchange-rates + FBA 费用测算模型"})
        elif intent == "trend":
            timeframe = str(params.get("timeframe") or config.RESEARCH["default_timeframe"])
            res = trends_mod.fetch(keyword, marketplace, timeframe)
            base.update({"trend": res, "confidence": res.get("confidence", "Low"), "source": res.get("source")})
        elif intent == "market_overview":
            stage, sample, src = pipeline._market_step(keyword, marketplace, products, selected)
            base.update({"stage": stage, "sample_size": len(sample), "confidence": stage.get("confidence", "Low"), "source": stage.get("source")})
        elif intent == "competitor":
            sample, src = _market_sample(keyword, marketplace, products, selected)
            stage = pipeline._competitor_step(sample, src)
            base.update({"stage": stage, "confidence": stage.get("confidence", "Low"), "source": stage.get("source"), "asins": [s.get("asin") for s in sample if s.get("asin")]})
        elif intent == "review":
            sample, src = _market_sample(keyword, marketplace, products, selected)
            # FR-003/FR-011：评论分析复用竞品阶段提取的 ASIN 列表
            comp = pipeline._competitor_step(sample, src)
            asins = [c.get("id") or c.get("asin") for c in (comp.get("data") or {}).get("competitors", [])]
            stage = pipeline._review_step(sample, src, marketplace, asins=asins,
                                          max_reviews=int(params["max_reviews"]) if params.get("max_reviews") not in (None, "") else None)
            stage.setdefault("data", {})["asins"] = [a for a in asins if a]
            base.update({"stage": stage, "confidence": stage.get("confidence", "Low"), "source": stage.get("source"),
                         "asins": [a for a in asins if a]})
        elif intent == "keyword":
            sample, src = _market_sample(keyword, marketplace, products, selected)
            stage = pipeline._keyword_step(keyword, marketplace, sample, src, products, selected,
                                           max_keywords=params.get("max_keywords"))
            base.update({"stage": stage, "confidence": stage.get("confidence", "Low"), "source": stage.get("source")})
        elif intent == "category":
            sample, src = _market_sample(keyword, marketplace, products, selected)
            stage = pipeline._category_step(keyword, products, selected, sample, src == "amazon", fx_rate=fx_rate,
                                            category_node=params.get("category_node") or params.get("category"),
                                            depth=int(params["depth"]) if params.get("depth") not in (None, "") else None)
            base.update({"stage": stage, "confidence": stage.get("confidence", "Low"), "source": stage.get("source")})
        elif intent == "supplier":
            max_price_cny = params.get("max_price_cny")
            max_moq = params.get("max_moq")
            stage = pipeline._supplier_step(keyword, str(ctx.get("sku") or params.get("sku") or ""), 0.0, fx_rate,
                                            params.get("trial_qty"), params.get("moq"),
                                            ctx["quotes"], ctx["suppliers"], products,
                                            max_price_cny=float(max_price_cny) if max_price_cny not in (None, "") else None,
                                            max_moq=int(max_moq) if max_moq not in (None, "") else None,
                                            platform=params.get("platform"))
            base.update({"stage": stage, "confidence": stage.get("confidence", "Low"), "source": stage.get("source")})
        elif intent == "score":
            mstage, sample, src = pipeline._market_step(keyword, marketplace, products, selected)
            timeframe = str(params.get("timeframe") or config.RESEARCH["default_timeframe"])
            try:
                trend_data = trends_mod.fetch(keyword, marketplace, timeframe)
            except Exception as exc:  # noqa: BLE001
                trend_data = trends_mod._fallback(keyword, marketplace, timeframe, f"{type(exc).__name__}: {str(exc)[:100]}")
            comp_stage = pipeline._competitor_step(sample, src)
            cat = pipeline._category_step(keyword, products, selected, sample, src == "amazon", fx_rate=fx_rate)
            profit, sup_stage = None, None
            if fx_rate:
                default_cost = round(config.RESEARCH["profit_cost_usd"] * fx_rate, 2)
                erp_price, _price_src = pipeline.erp_price_usd(selected, fx_rate)
                price_val = float(params.get("price_usd") or erp_price or config.RESEARCH["profit_price_usd"])
                cost_val = float(params.get("cost_cny") or (selected.get("cost") if selected and selected.get("cost") else default_cost))
                profit, _ = pipeline._profit_step(price_val, cost_val, fx_rate, params.get("weight_kg"),
                                                  params.get("extra_freight_cny") or 0.0,
                                                  (selected or {}).get("category") or config.RESEARCH["profit_category"],
                                                  {"marketplace": marketplace}, marketplace=marketplace)
                sup_stage = pipeline._supplier_step(
                    keyword, str(ctx.get("sku") or params.get("sku") or ""), cost_val, fx_rate,
                    params.get("trial_qty"), params.get("moq"), ctx["quotes"], ctx["suppliers"], products,
                    max_price_cny=float(params["max_price_cny"]) if params.get("max_price_cny") not in (None, "") else None,
                    max_moq=int(params["max_moq"]) if params.get("max_moq") not in (None, "") else None)
            assumptions = {
                "price_source": "用户输入" if params.get("price_usd") else ("ERP 商品售价" if selected and selected.get("price") else "默认示例售价"),
                "cost_source": "用户输入" if params.get("cost_cny") else ("ERP 商品采购成本" if selected and selected.get("cost") else "默认示例成本"),
            }
            stage = pipeline._score_step(keyword, marketplace, str(ctx.get("sku") or params.get("sku") or ""), sample, src,
                                         trend_data, (mstage.get("data") or {}).get("stats") or {},
                                         (comp_stage.get("data") or {}).get("price") or {},
                                         profit, sup_stage, cat.get("data") or {}, None, None, assumptions=assumptions)
            base.update({"stage": stage, "confidence": stage.get("confidence", "Low"), "source": stage.get("source")})
        if intent != "supplier":
            _cache_put(intent, cache_params, base)
        return base
    except ToolError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ToolError(f"工具 {INTENT_LABELS[intent]} 执行失败：{type(exc).__name__}: {str(exc)[:120]}") from exc
