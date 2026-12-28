# -*- coding: utf-8 -*-
"""选品调研意图识别与路由（V1.2 FR-001 / FR-002）。

意图集合：full_pipeline / market_overview / trend / competitor / profit / keyword /
review / supplier / category / score / qna。
- 无法识别具体意图时默认 qna；
- 未提取到关键词时，按 FR-001 使用用户原始输入作为 keyword（并标记 keyword_fallback=True，
  便于交互式窗口按 FR-008/9.6 追问补充更精确的品类词）；
- 提取站点与附加参数（售价、成本、重量、MOQ、试销、头程、时间范围）。
"""
from __future__ import annotations

import re
from typing import Any

from contexts.selection.domain import query_parser
from shared.infrastructure import config

INTENTS = (
    "full_pipeline", "market_overview", "trend", "competitor", "profit", "keyword",
    "review", "supplier", "category", "score", "qna",
)
INTENT_LABELS = {
    "full_pipeline": "完整选品调研", "market_overview": "市场概览", "trend": "趋势分析",
    "competitor": "竞品分析", "profit": "利润测算", "keyword": "关键词研究",
    "review": "评论分析", "supplier": "供应商寻源", "category": "类目穿透",
    "score": "综合评分", "qna": "通用问答",
}
# 单工具意图关键词（按优先级从高到低匹配）
_INTENT_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("profit", ("利润", "净利", "利润率", "fba 费用", "佣金", "测算一下卖", "cost", "profit")),
    ("supplier", ("供应商", "1688", "寻源", "货源", "报价", "supplier")),
    ("review", ("评论", "差评", "好评", "痛点", "情感", "review")),
    ("keyword", ("关键词", "搜索词", "长尾词", "cpc", "keyword")),
    ("trend", ("趋势", "季节性", "热度", "峰值", "trend", "google trends")),
    ("competitor", ("竞品", "竞争对手", "listing", "competitor")),
    ("category", ("类目", "类目树", "bsr", "子类目", "category")),
    ("score", ("评分", "打分", "综合分", "等级", "score")),
    ("market_overview", ("市场概览", "市场容量", "市场规模", "市场分析", "市场有多大", "月销量",
                         "平均售价", "平均价格", "价格带", "品牌集中度", "market")),
]
# 单独的 "asin" 只在明确的竞品查询语境下才判为竞品意图，
# 避免「ASIN 和 SKU 有什么区别」这类概念问答被误分类（文档第 11 题）。
_COMPETITOR_ASIN_RE = re.compile(
    r"(?:查|查询|看|看看|分析|找|寻找|调研|比较|监控)\s*[^，。？?]{0,12}\basin\b"
    r"|\basin\b\s*[^，。？?]{0,12}(?:竞品|竞争对手|对手|listing|销量|价格|详情|评论|排名|bsr)",
    re.IGNORECASE,
)
_FULL_PIPELINE_MARKERS = (
    "完整调研", "九步", "全流程", "全流程调研", "选品调研", "调研一下", "帮我调研", "调研",
    "市场机会", "能不能做", "有没有机会", "帮我分析", "帮我看看", "分析一下", "选品",
    "full research", "full pipeline", "complete research", "9-step", "nine-step", "research ",
)
# 强完整调研标记优先于单工具关键词（避免请求里带 MOQ/售价等参数被误判成 supplier/profit 单工具）
_STRONG_FULL_MARKERS = (
    "完整调研", "九步", "全流程", "全流程调研", "选品调研", "调研一下", "帮我调研", "调研",
    "市场机会", "能不能做", "有没有机会", "帮我分析", "帮我看看", "分析一下",
    "full research", "full pipeline", "complete research", "9-step", "nine-step", "research ",
)
_QNA_MARKERS = ("你好", "您好", "在吗", "什么是", "是什么", "怎么理解", "解释一下", "区别", "含义", "help", "规则是什么", "如何使用")


def classify_intent(text: str, marketplace: str | None = None, products: dict[str, dict] | None = None) -> dict[str, Any]:
    """返回 {intent, label, keyword, marketplace, additional_params, keyword_fallback}。"""
    msg = (text or "").strip()
    low = msg.lower()
    parsed = query_parser.parse_question(msg, products=products)
    p = parsed["params"]
    extra = {k: v for k, v in p.items() if k not in ("keyword", "marketplace")}

    intent = "qna"
    # 完整调研请求优先（例如「帮我调研…售价…MOQ…」/「调研 wireless headphones…」），避免先命中单工具或把 MOQ 判成 supplier
    full_priority = (any(k in low for k in _STRONG_FULL_MARKERS)
                     or low.strip().startswith("research ")
                     or low.startswith("调研"))
    if full_priority:
        intent = "full_pipeline"
    # 明确单工具意图优先（例如「计算一下卖 $29.99 的利润」）
    if intent != "full_pipeline":
        for name, kws in _INTENT_RULES:
            matched = False
            for k in kws:
                if k == "cost":
                    # 英文 cost 必须整词匹配，避免 costume 等误判为利润意图
                    if re.search(r"\bcost\b", low):
                        matched = True
                elif k in low:
                    matched = True
                if matched:
                    break
            if name == "competitor" and not matched:
                matched = bool(_COMPETITOR_ASIN_RE.search(low))
            if matched:
                # 「供应商报价和资金占用」等报告追问已在 SelectionAgent 层处理，这里不误判
                intent = name
                break
    if intent == "qna" and any(k in low for k in _FULL_PIPELINE_MARKERS):
        intent = "full_pipeline"
    # 带明确商品关键词与售价/SKU 等参数、且不是概念问答的请求，进入完整调研
    if intent == "qna" and extra and p.get("keyword") and not any(k in low for k in _QNA_MARKERS):
        intent = "full_pipeline"
    if intent == "qna" and any(k in low for k in _QNA_MARKERS):
        intent = "qna"
    # 全部是通用问答套话且无参数 → qna
    if intent == "qna" and not extra and not p.get("keyword"):
        intent = "qna"

    keyword = p.get("keyword")
    fallback = False
    if not keyword:
        keyword = msg if msg else ""
        fallback = True
    return {
        "intent": intent,
        "label": INTENT_LABELS[intent],
        "keyword": keyword,
        "marketplace": p.get("marketplace") or (marketplace or config.RESEARCH.get("default_marketplace", "US")).upper(),
        "additional_params": extra,
        "keyword_fallback": fallback,
        "parse_notes": parsed["notes"],
        "question": msg,
    }
