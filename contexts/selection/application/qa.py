# -*- coding: utf-8 -*-
"""选品通用问答应用服务（FR-014）：可调用大模型增强，失败回退确定性说明。"""
from __future__ import annotations

import re

def qna_reply(question: str, llm_enabled: bool = False) -> str:
    """FR-014 通用问答：回复语言跟随用户；无 LLM 时给出确定性、不编造的说明。"""
    if llm_enabled:
        from shared.infrastructure import llm
        try:
            system = ("你是跨境电商选品调研助手，只依据已提供的数据与业务规则回答。"
                      "回复语言跟随用户提问语言；不编造搜索量、BSR、销量或未提供的费率；"
                      "信息不足时说明需要补充什么，并给出可执行的下一步建议；不超过 250 字。")
            return llm.chat([{"role": "system", "content": system}, {"role": "user", "content": question}], max_tokens=320)
        except Exception:  # noqa: BLE001
            pass
    if re.search(r"[\u4e00-\u9fff]", question or ""):
        return ("我可以帮您完成选品调研，支持完整九步流程以及单维度查询（市场概览、趋势、类目、竞品、评论、关键词、利润、供应商、综合评分）。"
                "请直接输入品类关键词或一句话问题，例如「帮我调研针织半身裙在美国站的机会，售价 36.99 美元」；"
                "也可以问「计算一下卖 $29.99 的利润」。当前未接入大模型或模型暂不可用，以上为确定性说明，不会编造未获取的数据。")
    return ("I can help with product research: the full 9-step workflow or a single tool "
            "(market overview, trend, category, competitor, reviews, keywords, profit, supplier, scoring). "
            "Please enter a category keyword or a question such as 'research knit skirt in the US at $36.99'. "
            "No fabricated metrics will be returned when data is unavailable.")
