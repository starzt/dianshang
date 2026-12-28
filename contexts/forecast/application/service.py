# -*- coding: utf-8 -*-
"""销量预测 Agent（真实数据版）。

数据来源：ERP /api/v1/sales-orders（按日期窗口分页拉取真实订单，最多近两个月；不含已取消订单）。
预测对象：日订单量（单/天）。全店 = 每日订单数；单品 = 每日包含该 SKU 的订单数。
方法：周内季节性（乘法）+ 阻尼线性趋势 + 80% 预测区间；回测最近 14 天计算 MAPE。
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from shared.infrastructure import config
from shared.infrastructure.erp import ERPError
from contracts.agent import AgentError, AgentResult
from contexts.forecast.domain.model import _linreg, _weekday_factors, _predict, WEEKDAY_CN, METHOD_NAME, CANCEL
from contexts.forecast.infrastructure import repository as ds

class ForecastService:
    """销量预测应用服务（由 interface.agent.ForecastAgent 暴露）。"""
    id = "forecast"
    name = "销量预测 Agent"
    role = "真实订单趋势预测"
    tagline = "ERP 真实订单 · 周内季节性 · 置信区间"
    description = "基于 ERP 销售订单（近两个月真实订单，剔除已取消），以日订单量为预测对象，采用周内季节性与阻尼线性趋势模型预测未来 7/14/30 天，并回测最近 14 天给出 MAPE / 准确度与置信度。"
    icon = "trend"
    entry_action = "forecast"
    actions = {
        "forecast": {"label": "销量预测", "description": "全店或指定 SKU 未来 7/14/30 天日订单量预测", "params": {"product_id": "ALL 或 SKU，如 SKT-BK-M", "horizon": "7 | 14 | 30"}},
    }

    def handle(self, action: str, payload: dict[str, Any], session_id: str | None) -> AgentResult:
        if action != "forecast":
            raise AgentError("UNKNOWN_ACTION", action)
        return self._forecast(payload)

    # ------------------------------------------------------------------
    def _window(self) -> tuple[str, str, str]:
        return ds.recent_window()

    def _orders(self) -> list[dict]:
        w_from, w_to, _ = self._window()
        res = ds.load_orders_window(w_from, w_to)
        return res["items"]

    def _build_series(self, orders: list[dict], sku: str | None) -> tuple[list[date], list[float], dict]:
        w_from, w_to, _ = self._window()
        d0, d1 = date.fromisoformat(w_from), date.fromisoformat(w_to)
        days = [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1)]
        counts = {d: 0.0 for d in days}
        active_orders = 0
        for o in orders:
            if (o.get("status_text") or "").strip() in CANCEL:
                continue
            if sku:
                if not any(str(it.get("sku") or "").strip() == sku for it in (o.get("item_list") or [])):
                    continue
            od = str(o.get("order_time") or o.get("created_at") or "")[:10]
            try:
                d = date.fromisoformat(od)
            except ValueError:
                continue
            if d in counts:
                counts[d] += 1.0
                active_orders += 1
        dates = days
        vals = [counts[d] for d in days]
        active_days = sum(1 for v in vals if v > 0)
        return dates, vals, {"active_days": active_days, "active_orders": active_orders, "days": len(days)}

    def _sku_options(self, orders: list[dict]) -> list[dict]:
        w_from, w_to, _ = self._window()
        d1 = date.fromisoformat(w_to)
        recent_start = (d1 - timedelta(days=13)).isoformat()
        counter: dict[str, int] = {}
        recent: dict[str, int] = {}
        for o in orders:
            if (o.get("status_text") or "").strip() in CANCEL:
                continue
            od = str(o.get("order_time") or o.get("created_at") or "")[:10]
            seen = set()
            for it in (o.get("item_list") or []):
                sku = str(it.get("sku") or "").strip()
                if sku and sku not in seen:
                    seen.add(sku)
                    counter[sku] = counter.get(sku, 0) + 1
                    if od >= recent_start:
                        recent[sku] = recent.get(sku, 0) + 1
        pmap = ds.product_map()
        ranked = sorted(counter.items(), key=lambda kv: (-recent.get(kv[0], 0), -kv[1]))
        opts = []
        for sku, n in ranked[:10]:
            p = pmap.get(sku) or {}
            opts.append({"id": sku, "name": p.get("name") or sku, "orders": n, "recent_orders": recent.get(sku, 0)})
        return opts

    # ------------------------------------------------------------------
    def _forecast(self, payload: dict[str, Any]) -> AgentResult:
        try:
            horizon = int(payload.get("horizon", 7))
        except (TypeError, ValueError):
            raise AgentError("INVALID_PAYLOAD", "horizon 必须为整数（7 / 14 / 30）")
        if horizon not in (7, 14, 30):
            raise AgentError("INVALID_PAYLOAD", "horizon 仅支持 7 / 14 / 30 天")
        product_id = str(payload.get("product_id") or "ALL").strip()
        is_all = product_id.upper() == "ALL"
        try:
            orders = self._orders()
            options = self._sku_options(orders)
        except ERPError as exc:
            raise AgentError("DATA_UNAVAILABLE", f"ERP 订单数据暂不可用：{exc.message}", 503)
        w_from, w_to, latest_month = self._window()
        if not is_all:
            valid = {o["id"] for o in options}
            pmap = ds.product_map()
            if product_id not in pmap and product_id not in valid:
                # 支持按 SKU 精确查找，即使不在 Top 列表中也允许尝试
                pass
        dates, vals, meta = self._build_series(orders, None if is_all else product_id)
        if meta["active_orders"] == 0:
            raise AgentError("DATA_UNAVAILABLE", f"{product_id} 在统计窗口 {w_from} ~ {w_to} 内没有有效订单，无法预测", 404)
        # 若历史太短（有效天数过少）说明数据不足
        future = [dates[-1] + timedelta(days=i) for i in range(1, horizon + 1)]
        fc = _predict(dates, vals, future)
        # 回测：最近 14 天
        bt_days = 14 if len(dates) > 21 else max(0, len(dates) - 14)
        mape_val = None
        if bt_days >= 7:
            train_d, train_v = dates[:-bt_days], vals[:-bt_days]
            test_v = vals[-bt_days:]
            bt = _predict(train_d, train_v, dates[-bt_days:])
            errs = [abs(a - p) / max(a, 1.0) for a, p in zip(test_v, bt["yhat"])]
            mape_val = min(1.0, sum(errs) / len(errs))
        prev7 = sum(vals[-8:-1]) if len(vals) >= 8 else sum(vals)
        next7 = sum(fc["yhat"][: min(7, len(fc["yhat"]))])
        # 趋势方向采用模型"近期动量"（近 7 天日均 vs 前 7 天日均，截断 ±20%），避免单日/周内结构噪声误判
        growth = float(fc.get("momentum", 0.0))
        trend_label = "上升" if growth > 0.05 else ("下降" if growth < -0.05 else "平稳")
        weekday_avg = []
        for i in range(7):
            xs = [v for d, v in zip(dates[-56:], vals[-56:]) if d.weekday() == i]
            weekday_avg.append(round(sum(xs) / len(xs), 2) if xs else 0.0)
        peak_i = max(range(7), key=lambda i: weekday_avg[i])
        total_fc = round(sum(fc["yhat"]), 1)
        accuracy = round((1 - mape_val) * 100, 1) if mape_val is not None else None
        if meta["active_days"] < 15:
            conf = "低（有效订单日过少）"
        elif mape_val is None:
            conf = "中"
        elif mape_val <= 0.20:
            conf = "高"
        elif mape_val <= 0.40:
            conf = "中"
        else:
            conf = "低"
        pmap = ds.product_map()
        product = None if is_all else (pmap.get(product_id) or {"sku": product_id, "name": product_id})
        name = "全店" if is_all else (product.get("name") or product_id)
        unit = "单 / 天" if is_all else "单 / 天（含该 SKU 的订单）"
        history = [{"date": dates[i].isoformat(), "qty": round(vals[i], 1)} for i in range(len(dates))]
        forecast = [{"date": future[i].isoformat(), "yhat": fc["yhat"][i], "lower": fc["lower"][i], "upper": fc["upper"][i]} for i in range(len(future))]
        summary = {
            "forecast_total": total_fc, "avg_daily": round(total_fc / max(1, horizon), 2),
            "prev_7d_total": round(prev7, 1), "next_7d_total": round(next7, 1),
            "growth_rate": round(growth, 4), "trend": trend_label, "momentum": round(growth, 4), "recent_level": round(fc.get("level", 0.0), 2),
            "mape": round(mape_val, 4) if mape_val is not None else None, "accuracy": accuracy, "confidence": conf,
            "weekday_peak": WEEKDAY_CN[peak_i], "weekday_avg": weekday_avg, "history_days": len(dates),
            "active_days": meta["active_days"], "active_orders": meta["active_orders"],
            "unit": unit, "target": "日订单量（剔除已取消订单）", "method": METHOD_NAME,
        }
        insights = [
            f"{name} 未来 {horizon} 天预计日均 {summary['avg_daily']:.1f} 单（合计 {total_fc:.0f} 单），趋势判断「{trend_label}」；近期动量（近 7 天日均 vs 前 7 天日均）{growth * 100:+.1f}%，未来 7 天预测合计 {next7:.1f} 单（此前 7 个完整日实际 {prev7:.0f} 单）。",
            f"统计窗口 {w_from} ~ {w_to} 共 {len(dates)} 天，其中 {meta['active_days']} 天有有效订单，参与建模订单 {meta['active_orders']} 单。",
        ]
        if accuracy is not None:
            insights.append(f"最近 14 天回测 MAPE {mape_val * 100:.1f}%（准确度 {accuracy}%），置信度「{conf}」。")
        if mape_val is not None and mape_val > 0.5:
            insights.append("回测误差偏高：统计窗口内订单存在明显冲高回落（如批量下单/活动脉冲），模型以近期水平为基准，预测结果请结合业务计划人工修正。")
        if is_all:
            insights.append(f"周内规律：{WEEKDAY_CN[peak_i]}订单最多（日均 {max(weekday_avg):.1f} 单），可优先在高峰期前安排客服与履约资源。")
        elif meta["active_days"] < 15:
            insights.append("该 SKU 订单较稀疏，预测不确定性高，建议仅作参考并结合补货建议与活动计划判断。")
        if not is_all and summary["recent_level"] == 0:
            insights.append("该 SKU 近 14 天没有新订单，模型以近期水平 0 为基准；历史订单集中在更早日期。")
        text = (f"{name} 未来 {horizon} 天预计日均 {summary['avg_daily']:.1f} 单（合计 {total_fc:.0f} 单），趋势「{trend_label}」"
                + (f"，回测准确度 {accuracy}%" if accuracy is not None else "") + f"，置信度「{conf}」。")
        return AgentResult(
            agent=self.id, action="forecast", summary=text,
            data={"product_id": "ALL" if is_all else product_id, "product_name": name, "product": product,
                  "unit": unit, "horizon": horizon, "window": {"date_from": w_from, "date_to": w_to, "latest_month": latest_month},
                  "options": options, "history": history, "forecast": forecast, "summary": summary, "insights": insights,
                  "generated_at": config.now().strftime("%Y-%m-%d %H:%M")},
            evidence=[{"source": "ERP 销售订单", "ref": "/api/v1/sales-orders", "detail": f"{w_from} ~ {w_to} 共 {len(orders)} 笔订单（已剔除取消单）"},
                      {"source": "ERP 销售报表", "ref": "/api/v1/sales-report", "detail": "用于确定最近有数据的月份窗口"},
                      {"source": "预测模型", "ref": METHOD_NAME, "detail": f"未来 {horizon} 天，80% 预测区间"}],
            warnings=["预测对象为日订单量（非件数/金额），基于历史订单规律，不包含未发生的促销与突发事件"] +
                     (["该 SKU 有效订单日较少，预测置信度低"] if meta["active_days"] < 15 else []),
            meta={"engine": "forecast-model", "cache": ds.cache_info()},
        )
