# -*- coding: utf-8 -*-
"""销量预测领域模型（纯函数：周内因子、EW 水平与动量、预测区间）。"""
from __future__ import annotations

import math
from datetime import date
from typing import Any

WEEKDAY_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
METHOD_NAME = "近 14 天指数加权水平 × 周内因子 × 近期动量 + 80% 预测区间"
CANCEL = {"已取消", "取消", "cancelled", "已作废"}


def _linreg(ys: list[float]) -> tuple[float, float]:
    n = len(ys)
    if n == 0:
        return 0.0, 0.0
    if n == 1:
        return ys[0], 0.0
    mx = (n - 1) / 2.0
    my = sum(ys) / n
    denom = sum((x - mx) ** 2 for x in range(n))
    if denom == 0:
        return my, 0.0
    b = sum((x - mx) * (y - my) for x, y in enumerate(ys)) / denom
    return my - b * mx, b


def _weekday_factors(dates: list[date], vals: list[float], window: int = 28) -> list[float]:
    """近 window 天周内因子（相对均值），向 1 收缩 40%，限制在 0.75~1.3 并归一化。"""
    n = len(vals)
    start = max(0, n - window)
    seg_d, seg_v = dates[start:], vals[start:]
    overall = sum(seg_v) / max(1, len(seg_v))
    factors = []
    for i in range(7):
        xs = [v for d, v in zip(seg_d, seg_v) if d.weekday() == i]
        if xs and overall > 0:
            f = (sum(xs) / len(xs)) / overall
            f = 1.0 + (f - 1.0) * 0.6
            f = min(1.3, max(0.75, f))
        else:
            f = 1.0
        factors.append(f)
    mean_f = sum(factors) / 7.0 or 1.0
    return [f / mean_f for f in factors]


def _predict(dates: list[date], vals: list[float], future_dates: list[date]) -> dict[str, Any]:
    """稳健预测：近 14 天指数加权水平 × 周内因子 × 近期动量（±20% 截断），80% 区间由近 28 天残差估计。"""
    n = len(vals)
    if n == 0:
        return {"yhat": [0.0] * len(future_dates), "lower": [0.0] * len(future_dates), "upper": [0.0] * len(future_dates),
                "factors": [1.0] * 7, "slope": 0.0, "level": 0.0, "momentum": 0.0}
    factors = _weekday_factors(dates, vals)
    win = min(14, n)
    recent = vals[-win:]
    weights = [0.9 ** (win - 1 - i) for i in range(win)]
    level = sum(v * w for v, w in zip(recent, weights)) / sum(weights)
    last7 = sum(vals[-7:]) / min(7, n) if n >= 1 else 0.0
    prev7 = sum(vals[-14:-7]) / 7.0 if n >= 14 else last7
    momentum = (last7 / prev7 - 1.0) if prev7 > 0 else 0.0
    momentum = max(-0.20, min(0.20, momentum))
    sigma = 0.0
    res = []
    for j in range(max(0, n - 28), n):
        res.append(vals[j] - level * factors[dates[j].weekday()])
    if res:
        sigma = math.sqrt(sum(r * r for r in res) / len(res))
    yhat, lower, upper = [], [], []
    for h, fd in enumerate(future_dates, start=1):
        trend_adj = 1.0 + momentum * min(1.0, h / 14.0)
        val = max(0.0, level * trend_adj * factors[fd.weekday()])
        band = 1.2816 * sigma * factors[fd.weekday()]
        yhat.append(round(val, 1))
        lower.append(round(max(0.0, val - band), 1))
        upper.append(round(val + band, 1))
    return {"yhat": yhat, "lower": lower, "upper": upper, "factors": factors, "slope": 0.0, "level": level, "momentum": momentum}


