# -*- coding: utf-8 -*-
"""选品问答：把用户自然语言问题解析为九步调研参数（确定性规则，不编造）。

支持中文/英文提问、示例问法与多轮参数微调：
- "帮我调研针织半身裙在美国站的市场，SKU SKT-BK-M，售价 36.99 美元，起订量 50，试销 100 件"
- "我想看看 wireless headphones 的机会，售价 $249，重量 0.6kg"
- "如果售价改成 32 美元再算一次" / "成本 55 元，MOQ 30 呢？"
只返回明确解析到的字段，未提及字段交由流水线按 ERP / 默认口径补齐。
"""
from __future__ import annotations

import re
from typing import Any

MARKET_MAP = {
    "美国": "US", "美站": "US", "美国站": "US", "US": "US",
    "英国": "UK", "英站": "UK", "英国站": "UK", "UK": "UK",
    "德国": "DE", "德站": "DE", "德国站": "DE", "DE": "DE",
    "日本": "JP", "日站": "JP", "日本站": "JP", "JP": "JP",
    "加拿大": "CA", "加站": "CA", "加拿大站": "CA", "CA": "CA",
}
TIMEFRAME_MAP = {
    "3": "3m", "三": "3m", "6": "6m", "六": "6m", "12": "12m", "十二": "12m", "5y": "5y", "五年": "5y",
}
# 常见中文品类 → 便于和 ERP 商品名/类目匹配的别名（越长越优先）
CATEGORY_ALIASES = [
    "宠物饮水机", "猫咪饮水机", "指甲剪", "吹风机",
    "碎花连衣裙", "针织半身裙", "男士纯棉圆领T恤", "纯棉圆领T恤", "圆领T恤", "纯棉T恤", "冰丝T恤",
    "男士纯棉", "百褶半身裙", "半身裙", "连衣裙", "防晒衣", "卫衣", "夹克", "风衣", "衬衫",
    "索尼耳机", "无线耳机", "蓝牙耳机", "耳机", "收纳盒", "理线包", "T恤", "T桖", "t恤",
]
BOILERPLATE = [
    "帮我", "请帮我", "麻烦帮我", "麻烦", "请问", "请", "我想", "我要", "我想做", "想做", "做一下", "做一份",
    "调研一下", "调研", "分析一下", "分析", "评估一下", "评估", "看看", "看下", "选品调研", "选品",
    "九步流程", "九步调研", "九步", "流程", "完整报告", "报告", "市场概览", "市场", "机会", "前景",
    "亚马逊美国站", "亚马逊英国站", "亚马逊德国站", "亚马逊日本站", "亚马逊加拿大站", "亚马逊", "美国站", "英国站", "德国站", "日本站", "加拿大站",
    "在美国站", "在英国站", "在德国站", "在日本站", "在加拿大站",
    "美国", "英国", "德国", "日本", "加拿大", "US站", "UK站", "DE站", "JP站", "CA站",
    "怎么样", "如何", "是否值得", "能不能做", "有没有机会", "值不值得做", "值不值得", "可以吗", "合适吗",
    "做一次完整", "一次完整", "完整的", "还有没有", "有没有", "看看还有", "值不值得", "在卖", "卖",
    "一下", "吧", "呢", "吗", "啊", "的", "了", "和", "以及", "还有", "用", "按", "按这个",
    "为什么", "怎么", "原因", "解释", "建议", "结论", "评分", "得分", "等级", "能进吗", "值不值", "风险",
    "趋势", "竞争", "竞品", "评论", "资金", "详情", "说明", "报告", "如果", "假设", "改为", "改成", "调到", "调成",
    "换成", "调整", "再算", "重算", "重新", "再跑", "降一点", "提一点", "参数如下", "参数", "条件",
]
STOP_EN = {
    "help", "me", "please", "do", "a", "an", "the", "for", "of", "in", "on", "at", "to", "with",
    "us", "uk", "de", "jp", "ca", "amazon", "market", "research", "analysis", "report", "nine", "step",
    "steps", "workflow", "product", "opportunity", "potential", "how", "what", "is", "it", "good",
    "price", "cost", "weight", "moq", "sku", "trial", "freight", "usd", "cny", "and", "or", "my", "can", "you",
}
ADJUSTMENT_WORDS = ("改为", "改成", "调到", "调成", "调到", "换成", "调整", "如果", "假设", "再算", "重算", "重新", "再跑", "变一下", "降一点", "提一点", "按这个")
FOLLOWUP_WORDS = ("为什么", "怎么", "原因", "解释", "建议", "结论", "能进吗", "值不值", "怎么样", "风险", "评分", "得分", "等级", "利润", "净利", "供应商", "报价", "趋势", "竞争", "竞品", "评论", "资金", "详情", "说明")


def _num(s: str) -> float | None:
    try:
        v = float(str(s).replace(",", ""))
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None


def _int(s: str) -> int | None:
    v = _num(s)
    return int(round(v)) if v is not None else None


def _extract_sku(text: str, products: dict[str, dict] | None) -> str | None:
    upper = text.upper()
    for sku in sorted((products or {}).keys(), key=len, reverse=True):
        su = sku.upper()
        if len(su) < 4:
            continue
        # SKU 需独立出现（前后不是字母/数字/连字符），避免命中子串
        for m in re.finditer(re.escape(su), upper):
            before = upper[m.start() - 1] if m.start() else " "
            after = upper[m.end()] if m.end() < len(upper) else " "
            if not (before.isalnum() or before == "-") and not (after.isalnum() or after == "-"):
                return sku
    return None


def _extract_keyword(text: str, sku: str | None, products: dict[str, dict] | None, allow_fallback: bool = True) -> tuple[str | None, str | None]:
    """返回 (keyword, source)。"""
    # 1) 引号内明确指定
    m = re.search(r"[「“\"']([^」”\"'，,。？?；;]{2,60})[」”\"']", text)
    if m:
        return m.group(1).strip(), "引号指定"

    # 2) 常见中文品类别名（最长优先，优先于 SKU 对应完整商品名）
    for alias in CATEGORY_ALIASES:
        if alias.lower() in text.lower():
            return alias, "品类别名"

    # 3) 明确 SKU 且没有其它别名时，取 ERP 商品名
    if sku and products and sku in products:
        name = str(products[sku].get("name") or "").strip()
        if name:
            return name, "ERP SKU 对应商品"

    # 4) 英文连续词段：去掉停用词后取实词
    for seg in re.findall(r"[A-Za-z][A-Za-z0-9'\- ]{2,60}", text):
        toks = [w for w in re.findall(r"[A-Za-z][A-Za-z0-9'\-]*", seg) if w.lower() not in STOP_EN and len(w) >= 2]
        if toks:
            return " ".join(toks[:6]), "英文关键词"

    if not allow_fallback:
        return None, None

    # 5) 去掉参数短语与套话后提取中文关键词
    clean = text
    # 移除数字参数子句（含单位）
    param_patterns = [
        r"(?:采购单价|采购价|进货价|单价)\s*(?:不超过|不高于|上限|≤|<=|以内|最多)?\s*(?:[¥￥]|CNY|RMB)?\s*[\d.,]+\s*(?:元|人民币|CNY|RMB)?",
        r"(?:起订量|最小起订量|MOQ|moq)\s*(?:不超过|不高于|上限|≤|<=|以内|最多)?\s*\d+\s*(?:件|个)?",
        r"(?:售价|价格|定价|卖价|报价|成本|进价|采购价|采购成本|重量|单重|起订量|最小起订量|MOQ|moq|试销|试卖|头程(?:运费)?|运费)\s*(?:为|是|约|按|改成|改为|调到|调成|换成|定|设|控制在|到|:|：)?\s*(?:[¥$￥€£]|USD|CNY|RMB|\$|元|美元|美金|人民币|kg|KG|g|克|公斤|千克|件|个)?\s*[\d.,]+\s*(?:元|美元|美金|人民币|USD|CNY|RMB|kg|KG|g|克|公斤|千克|件|个)?",
        r"\b\$\s*\d+(?:\.\d+)?",
        r"[¥￥]\s*\d+(?:\.\d+)?",
        r"\d+(?:\.\d+)?\s*(?:kg|公斤|千克|克|g|美元|美金|元)",
    ]
    for pat in param_patterns:
        clean = re.sub(pat, " ", clean)
    for sku in sorted((products or {}).keys(), key=len, reverse=True):
        if len(sku) >= 4:
            clean = re.sub(re.escape(sku), " ", clean, flags=re.IGNORECASE)
    for phrase in sorted(BOILERPLATE, key=len, reverse=True):
        clean = clean.replace(phrase, " ")
    cn = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]+", " ", clean).strip()
    cn = re.sub(r"\s+", " ", cn).strip()
    cn = re.sub(r"^(?:\u5728|\u5356|\u7684|\u548c|\u4e0e)\s+", "", cn).strip()
    if len(cn) >= 2:
        return cn[:24], "问题清理"
    return None, None


def parse_question(text: str, products: dict[str, dict] | None = None, fx_rate: float = 7.12) -> dict[str, Any]:
    """把自然语言问题解析成 pipeline 参数片段与说明。"""
    msg = (text or "").strip()
    params: dict[str, Any] = {}
    notes: list[str] = []
    work = msg

    sku = _extract_sku(msg, products)
    if sku:
        params["sku"] = sku
        notes.append(f"ERP SKU={sku}")

    # 站点
    mp = None
    for zh, code in MARKET_MAP.items():
        if zh in ("US", "UK", "DE", "JP", "CA"):
            if re.search(rf"(?<![A-Za-z]){code}(?![A-Za-z])", msg):
                mp = code
                break
        elif zh in msg:
            mp = code
            break
    if mp:
        params["marketplace"] = mp
        notes.append(f"站点={mp}")

    # 成本（先抽取并掩掉，避免被售价/美元规则误判）
    cost_val = None
    m = re.search(r"(?:采购成本|进货成本|成本|进价|采购价|拿货价)(?:为|是|约|按|控制在|改成|改为|调到|调成|到|:|：)?\s*(?:[¥￥]|CNY|RMB|\$|USD)?\s*(\d+(?:\.\d+)?)\s*(元|人民币|CNY|RMB|美元|美金|USD|\$|¥|￥)?", work, re.IGNORECASE)
    if m:
        v = _num(m.group(1))
        unit = (m.group(2) or "").upper()
        if v is not None:
            if any(u in unit for u in ("美元", "美金", "USD", "$")):
                cost_val = round(v * fx_rate, 2)
                notes.append(f"采购成本=${v:g} ≈ ¥{cost_val:g}（按汇率 {fx_rate}）")
            else:
                cost_val = round(v, 2)
                notes.append(f"采购成本=¥{cost_val:g}")
            work = work.replace(m.group(0), " ")

    # 头程运费
    m = re.search(r"(?:头程(?:运费)?|运费)(?:为|是|约|按|加上|加|改成|改为|调到|:|：)?\s*(?:[¥￥])?\s*(\d+(?:\.\d+)?)\s*(元|人民币|CNY|RMB)?", work)
    if m:
        v = _num(m.group(1))
        if v is not None:
            params["extra_freight_cny"] = round(v, 2)
            notes.append(f"头程运费=¥{v:g}")
            work = work.replace(m.group(0), " ")

    # 供应商寻源约束：采购单价不超过 X（仅约束采购侧报价，不等同于售价）
    m = re.search(
        r"(?:采购单价|采购价|进货价|拿货价|单价|报价|价格)"
        r"(?:不超过|不高于|不大于|不能超过|最多|最高|上限|≤|<=|<|低于|小于|控制在|控制到|在)\s*"
        r"(?:[¥￥]|CNY|RMB|US\$|USD|\$)?\s*(\d+(?:\.\d+)?)\s*(元人民币|人民币|元|CNY|RMB|美元|美金|USD|\$|¥|￥)?",
        work, re.IGNORECASE)
    if m:
        v = _num(m.group(1))
        if v is not None:
            unit = (m.group(2) or "").upper()
            raw = m.group(0)
            if any(u in unit for u in ("美元", "美金", "USD", "$")) or ("$" in raw and "元" not in raw):
                max_cny = round(v * fx_rate, 2)
                notes.append(f"采购单价上限=${v:g} ≈ ¥{max_cny:g}（按汇率 {fx_rate}）")
            else:
                max_cny = round(v, 2)
                notes.append(f"采购单价上限=¥{max_cny:g}")
            params["max_price_cny"] = max_cny
            work = work.replace(m.group(0), " ")

    # 起订量上限：起订量不超过 X 件（与上方“起订量=50”的固定值区分）
    m = re.search(
        r"(?:MOQ|moq|起订量|最小起订量|起订数)"
        r"(?:不超过|不高于|不大于|不能超过|最多|最高|上限|≤|<=|<|低于|小于)\s*(\d+)\s*(?:件|个)?",
        work)
    if m:
        v = _int(m.group(1))
        if v is not None:
            params["max_moq"] = v
            notes.append(f"起订量上限={v}")
            work = work.replace(m.group(0), " ")

    # 售价（美元；若显式写“元/人民币”则按汇率折算为美元）
    m = re.search(r"(?:售价|价格|定价|卖价|报价|卖多少|多少钱)(?:为|是|定|设为|改成|改为|调到|调成|到|按|:|：)?\s*(?:[¥￥]|USD|US\$|\$)?\s*(\d+(?:\.\d+)?)\s*(元|人民币|CNY|RMB|美元|美金|USD|\$|¥|￥)?", work, re.IGNORECASE)
    if m:
        v = _num(m.group(1))
        unit = (m.group(2) or "").upper()
        if v is not None:
            if any(u in unit for u in ("元", "人民币", "CNY", "RMB", "¥", "￥")) and not any(u in unit for u in ("美元", "美金", "USD", "$")):
                params["price_usd"] = round(v / fx_rate, 2)
                notes.append(f"售价 ¥{v:g} ≈ ${params['price_usd']:g}（按汇率 {fx_rate}）")
            else:
                params["price_usd"] = round(v, 2)
                notes.append(f"售价=${v:g}")
            work = work.replace(m.group(0), " ")
    else:
        m = re.search(r"(?:\$|USD\s*)(\d+(?:\.\d+)?)", work, re.IGNORECASE)
        if m:
            v = _num(m.group(1))
            if v is not None:
                params["price_usd"] = round(v, 2)
                notes.append(f"售价=${v:g}")
                work = work.replace(m.group(0), " ")
    if cost_val is not None:
        params["cost_cny"] = cost_val

    # 重量
    m = re.search(r"(?:重量|单重|毛重)(?:为|是|约|按|改成|改为|调到|:|：)?\s*(\d+(?:\.\d+)?)\s*(kg|KG|公斤|千克|g|克)?", work)
    if m:
        v = _num(m.group(1))
        unit = (m.group(2) or "kg").lower()
        if v is not None:
            params["weight_kg"] = round(v / 1000, 3) if unit in ("g", "克") else round(v, 3)
            notes.append(f"重量={params['weight_kg']:g}kg")
            work = work.replace(m.group(0), " ")
    else:
        m = re.search(r"(\d+(?:\.\d+)?)\s*(kg|KG|公斤|千克|g|克)(?![A-Za-z])", work)
        if m:
            v = _num(m.group(1))
            unit = (m.group(2) or "kg").lower()
            if v is not None:
                params["weight_kg"] = round(v / 1000, 3) if unit in ("g", "克") else round(v, 3)
                notes.append(f"重量={params['weight_kg']:g}kg")
                work = work.replace(m.group(0), " ")

    # MOQ / 起订量
    m = re.search(r"(?:MOQ|moq|起订量|最小起订量|起订数|起订)(?:为|是|约|≥|>=|:|：)?\s*(\d+)", work)
    if not m:
        m = re.search(r"(\d+)\s*件起订", work)
    if m:
        v = _int(m.group(1))
        if v is not None:
            params["moq"] = v
            notes.append(f"MOQ={v}")
            work = work.replace(m.group(0), " ")

    # 试销数量
    m = re.search(r"(?:试销(?:数量|量)?|试卖(?:数量|量)?|先卖|首单(?:试销)?)(?:为|是|约|:|：)?\s*(\d+)\s*(?:件|个)?", work)
    if m:
        v = _int(m.group(1))
        if v is not None:
            params["trial_qty"] = v
            notes.append(f"试销={v} 件")
            work = work.replace(m.group(0), " ")

    # 时间范围
    m = re.search(r"(?:近|最近|过去)\s*(3|三|6|六|12|十二|5|五)\s*个?月?|(?:近|最近|过去)?\s*五年|(?<![A-Za-z])(3m|6m|12m|5y)(?![A-Za-z])", work, re.IGNORECASE)
    if m:
        raw_m = m.group(0)
        if "五年" in raw_m or raw_m.strip() == "5":
            tok = "5y"
        else:
            tok = (m.group(1) or m.group(2) or "").lower()
        if tok in TIMEFRAME_MAP:
            params["timeframe"] = TIMEFRAME_MAP[tok]
            notes.append(f"趋势范围={TIMEFRAME_MAP[tok]}")

    # 完整调研请求里的“看看/有没有/值不值得”属于问题表达，不应被误判成报告追问。
    full_research = any(w in msg for w in ("完整调研", "完整的选品调研", "选品调研", "市场调研", "市场机会", "九步流程", "九步调研"))
    has_adjustment = any(w in msg for w in ADJUSTMENT_WORDS)
    has_followup = any(w in msg for w in FOLLOWUP_WORDS)
    allow_fallback = not has_adjustment and (not has_followup or full_research)
    keyword, kw_src = _extract_keyword(msg, sku, products, allow_fallback=allow_fallback)
    if keyword:
        params["keyword"] = keyword
        notes.insert(0, f"关键词={keyword}（{kw_src}）")

    has_any_param = bool(params)
    missing = ["keyword"] if not keyword else []
    is_followup = (not keyword) and (not params) and has_followup and not full_research
    is_adjustment = (not keyword) and bool(params) and not is_followup and not full_research

    return {
        "params": params,
        "notes": notes,
        "missing": missing,
        "has_any_param": has_any_param,
        "is_adjustment": is_adjustment,
        "is_followup_question": is_followup,
        "question": msg,
    }
