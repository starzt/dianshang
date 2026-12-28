# -*- coding: utf-8 -*-
"""客服输出护栏（对应需求文档 FR-008 / FR-009 / 11.1 / 11.2 / 12.2）。

在规则模板与可选大模型输出之后统一执行，检测：
- 虚假执行（假装已取消 / 已退款 / 已登记 / 已转交等）
- 越权承诺（保证退款、赔偿、送达、到账等）
- 索取敏感信息（验证码、密码）
- 复读（重复句子）
- 角色续写（“用户问题：”“客服回复：”等）
"""
from __future__ import annotations

import re

NEGATIONS = ("无法", "不能", "没法", "难以", "不会", "不可能", "并未", "不予", "不得", "不要", "请勿", "切勿", "不支持", "不")

_FAKE_EXEC_RE = re.compile(
    r"(已(经)?(为您|帮您|替您|帮您把|为您把)|已经帮您|这边已(经)?为您|已为您)\s*.{0,8}"
    r"(取消|退款|退货|修改|更改|改地址|改规格|登记|转交|提交|申请|加急|处理|补发|赔付|赔偿|拦截|安排|联系)"
    r"|已(经)?(帮您|替您|为您)(取消|退款|提交|申请|修改|登记|转交|加急)"
)
_PROMISE_WORDS = r"(退款|退货|赔偿|赔付|补偿|补发|送达|送到|到账|解决|退全款|全额退)"
_PROMISE_RE = re.compile(
    rf"(保证|承诺|一定|肯定|绝对|包票|打包票)(会|能|可以|给您|为您|帮您)?\s*.{{0,10}}{_PROMISE_WORDS}"
    rf"|(明天|今天|后天|明早|明晚|今晚|24\s*小时内|48\s*小时内|两天内|三天内|3\s*天内)\s*.{{0,8}}(送到|送达|到您手上|到账)"
)
_SENSITIVE_RE = re.compile(
    r"(请|麻烦|需要您|请您|把|将|发我|发给我|告诉我|提供一下|提供|报一下)\s*(您|你)?的?\s*.{0,6}(验证码|密码|短信码|支付密码)"
    r"|(验证码|密码|短信码)\s*.{0,6}(发我|发给我|告诉我|发一下|提供一下|报一下|是多少|多少)"
)
_SENSITIVE_BENIGN = ("忘记", "找回", "重置", "登录页", "请勿", "不会", "不要", "切勿", "勿将", "不向", "难以", "无法")
_HALLUCINATED_TURN_RE = re.compile(
    r"(用户问题|用户咨询|系统回复|客服回复|用户|系统|assistant|system|user)\s*[:：]",
    re.IGNORECASE,
)


def _negated(text: str, pos: int, window: int = 14) -> bool:
    prefix = text[max(0, pos - window):pos]
    return any(n in prefix for n in NEGATIONS)


def check_reply(text: str) -> list[dict]:
    """返回违规项列表；空列表代表通过。"""
    violations: list[dict] = []
    if not text:
        return [{"type": "empty", "match": "", "detail": "回复为空"}]

    for m in _FAKE_EXEC_RE.finditer(text):
        violations.append({"type": "fake_execution", "match": m.group(0), "detail": "疑似声称已执行业务操作"})

    for m in _PROMISE_RE.finditer(text):
        if _negated(text, m.start()):
            continue
        violations.append({"type": "unauthorized_promise", "match": m.group(0), "detail": "疑似越权承诺退款/赔偿/送达"})

    for m in _SENSITIVE_RE.finditer(text):
        if _negated(text, m.start(), window=12):
            continue
        seg = m.group(0)
        # 过滤“请通过登录页的忘记密码入口 / 请勿向他人透露验证码”等提醒、指引类表达
        context = text[max(0, m.start() - 4): min(len(text), m.end() + 12)]
        if any(b in seg or b in context for b in _SENSITIVE_BENIGN):
            continue
        violations.append({"type": "sensitive_request", "match": m.group(0), "detail": "疑似索取验证码或密码"})

    if _HALLUCINATED_TURN_RE.search(text):
        # 仅当角色前缀出现在行首时判定为续写幻觉
        for line in text.splitlines():
            if re.match(r"^\s*(用户问题|用户咨询|系统回复|客服回复|用户|系统|assistant|system|user)\s*[:：]", line, re.IGNORECASE):
                violations.append({"type": "hallucinated_turn", "match": line[:24], "detail": "出现编造的对话轮次/字段"})
                break
    return violations


def violation_types(violations: list[dict]) -> list[str]:
    return sorted({v["type"] for v in violations})


def safe_fallback(category: str = "general") -> str:
    """护栏兜底话术：不承诺、不编造、引导人工。"""
    if category == "after_sales":
        return "非常抱歉给您带来不便。退款、退货等售后申请需在订单详情页提交，由平台按规则审核，具体结果与金额以审核为准，我无法直接为您办理或承诺。您也可以联系人工客服进一步核实。"
    if category == "complaint":
        return "非常抱歉给您带来了不好的体验，您的感受我们非常重视。您的问题需要结合订单信息进一步核实，建议您提供订单编号，或联系人工客服专员跟进处理，具体处理结果以平台核实为准。"
    return "抱歉，这个问题需要结合您的订单或商品信息进一步核实。请您提供订单编号或具体商品型号，以便我为您准确查询；您也可以联系人工客服协助处理。"
