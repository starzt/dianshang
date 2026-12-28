# -*- coding: utf-8 -*-
"""智能售后客服 Agent（真实数据版）。

覆盖需求文档六类业务场景与通用能力：
- 商品咨询：依据 ERP /api/v1/products 真实字段（价格/材质/品牌/类目/描述）回答；未收录参数如实说明；成本/供应商/报价等内部信息不披露
- 订单咨询：依据 ERP /api/v1/sales-orders 真实状态（已发货/待发货/退款状态/承运商/运单号）回答；取消/改地址/改规格仅说明路径，不声称已执行
- 物流咨询：引用真实承运商/运单号/状态；无轨迹节点时不臆测；不确认丢件；不承诺送达时间
- 售后服务：依据 ERP /api/v1/sales-returns 真实退货单（authorized/received/refunded/cancelled）说明进度；不擅自承诺退款/赔偿
- 促销活动：当前 ERP 接口未提供促销数据 → 明确说明无法确认，不编造活动/门槛/结束时间
- 用户投诉：先安抚→核实事实→收集信息→守边界（不承诺赔偿、不被差评/曝光施压突破）
通用能力：信息不足主动追问、不编造、不越权、不索取验证码/密码/内部凭据；ERP 不可用返回降级提示；多轮继承订单号/商品；输出经护栏校验（≤300 字、去重、无虚假执行/越权承诺）。
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

from shared.infrastructure import config, llm
from shared.infrastructure.erp import ERPError
from shared.common import guardrails
from shared.common.textutil import has_repetition, sanitize_text, truncate_sentences
from contracts.agent import AgentError, AgentResult
from contexts.customer_service.domain import knowledge as kn_mod
from contexts.customer_service.domain import rma as rma_mod
from contexts.customer_service.infrastructure import repository as ds
from contexts.customer_service.infrastructure import state_store

CATEGORY_LABELS = {
    "product": "商品咨询", "order": "订单咨询", "logistics": "物流咨询", "after_sales": "售后服务",
    "promotion": "促销活动", "complaint": "用户投诉", "security": "安全边界", "general": "通用咨询",
}
STATE_LABELS = {
    "created": "申请已提交，等待平台审核", "authorized": "平台审核已通过，等待寄回商品/仓库收货",
    "received": "仓库已收货，等待退款处理", "refunded": "退款已完成", "cancelled": "退货申请已取消",
}
RETURN_STATE_BADGE = {"authorized": "审核通过", "received": "仓库已收货", "refunded": "已退款", "cancelled": "已取消", "created": "已提交"}

ORDER_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:-[A-Za-z0-9_]+)+")
STOP_TOKENS = {
    "什么", "多少", "怎么", "可以", "支持", "这个", "那款", "这款", "你们", "我们", "一下", "现在", "哪里", "有没",
    "没有", "少钱", "的吗", "是不", "不是", "请问", "一下", "订单", "商品", "产品", "耳机", "衣服", "帮我", "查询",
    "看看", "一个", "两个", "这个", "那个", "我的", "订单号", "退款", "退货", "客服", "问题", "处理", "质量",
}
INTERNAL_WORDS = ["成本", "进价", "采购价", "供应商报价", "报价", "利润", "毛利", "起订量", "moq", "交期", "箱规", "供应商是", "谁供货", "拿货价", "内部价", "接口", "appsecret", "appid", "token", "密钥", "密码", "账号"]

COMPLAINT_KW = ["投诉", "差评", "曝光", "12315", "消协", "赔偿", "赔付", "精神损失", "气死", "气炸", "气人", "太欺负", "骗子", "垃圾", "恶心",
                "态度差", "态度太差", "态度很差", "敷衍", "推诿", "推脱", "踢皮球", "找媒体", "起诉", "报警", "太差劲", "火大", "愤怒",
                "给个说法", "必须给我", "不然就", "不赔就", "太慢", "什么破", "无法接受", "推脱", "一直拖"]
AFTER_SALES_KW = ["退货", "退款", "换货", "换新", "维修", "保修", "返修", "质保", "售后", "坏了", "坏掉", "故障", "质量问题", "瑕疵", "破损",
                  "碎了", "裂了", "划痕", "无法开机", "开不了机", "充不进电", "充不进", "无法充电", "断连", "杂音", "用不了", "不能用", "不工作",
                  "失灵", "漏发", "缺件", "少发", "缺少", "无理由", "退货运费", "想退", "要退", "退掉", "退换", "退款进度", "退款到哪", "补发", "退回"]
LOGISTICS_KW = ["物流", "快递", "单号", "运单", "轨迹", "到哪", "到哪儿", "到了吗", "揽收", "派送", "派件", "签收", "丢件", "丢失", "丢包", "没收到",
                "未收到", "没拿到", "催件", "催一下", "停滞", "不更新", "没更新", "什么时候到", "什么时候能到", "多久能到", "几天能到",
                "多久到", "几天到", "大概多久", "还要多久", "能到吗", "送到", "送达", "到货", "运输",
                "中转", "承运商", "发货了吗", "寄出", "包裹"]
ORDER_KW = ["订单", "取消", "改地址", "修改地址", "换地址", "改收货", "地址填错", "改规格", "改颜色", "改型号", "发票", "开票", "发货", "什么时候发",
            "多久发货", "付款", "支付", "待发货", "订单状态", "订单编号", "订单号", "下单", "买错", "拍错", "重复下单", "未发货", "催发货", "加急发货"]
PROMOTION_KW = ["满减", "优惠券", "优惠", "券", "折扣", "打折", "会员", "活动", "叠加", "同享", "赠品", "秒杀", "门槛", "凑单", "降价", "保价", "红包",
                "品类券", "什么时候结束", "截止", "买赠", "到手价", "划算"]
PRODUCT_KW = ["防水", "参数", "电池", "续航", "兼容", "能用吗", "可以用吗", "支持", "功率", "屏幕", "材质", "重量", "颜色", "尺寸", "接口", "蓝牙",
              "降噪", "摄像头", "处理器", "内存", "存储", "快充", "充电", "区别", "对比", "哪个好", "适合", "包装", "清单", "配件", "有货", "库存",
              "现货", "多少钱", "价格", "好用吗", "游泳", "音质", "血氧", "心率", "几码", "什么码", "尺码", "颜色有", "几种颜色", "型号"]

ASPECT_ALIASES = [
    ("价格", ["多少钱", "价格", "售价", "贵不贵", "什么价", "几块", "多少钱"]),
    ("材质", ["材质", "面料", "材料", "什么做的", "什么料"]),
    ("品牌", ["品牌", "什么牌子", "哪家"]),
    ("类目", ["类目", "品类", "分类", "哪类"]),
    ("颜色", ["颜色", "什么色", "几色", "颜色有", "几种颜色"]),
    ("尺码", ["尺码", "码数", "什么码", "几码", "尺寸", "大小", "规格"]),
    ("库存", ["有货", "库存", "现货", "还有吗", "有没有货"]),
    ("描述", ["型号", "描述", "介绍", "详情"]),
]
SPEC_MISSING_ASPECTS = ["防水", "蓝牙", "降噪", "续航", "电池", "快充", "功率", "兼容", "屏幕", "摄像头", "处理器", "内存", "存储", "重量", "接口", "音质", "心率", "血氧"]
MISSING_HINTS = {"防水": "是否防水、防水等级", "蓝牙": "蓝牙版本", "降噪": "降噪能力", "续航": "续航时间", "电池": "电池容量", "快充": "快充功率",
                 "功率": "输出功率", "兼容": "兼容设备范围", "屏幕": "屏幕参数", "摄像头": "摄像头参数", "处理器": "处理器型号", "内存": "内存/存储",
                 "存储": "内存/存储", "重量": "重量", "接口": "接口类型", "音质": "音质参数", "心率": "心率监测", "血氧": "血氧监测"}
BT_CN = {0: "周一", 1: "周二", 2: "周三", 3: "周四", 4: "周五", 5: "周六", 6: "周日"}


def _load_server_slices() -> list[dict[str, Any]]:
    """FR-083：主聊天服务端知识索引（本地受控切片文件 + 平台规则配置生成的默认切片）。"""
    slices: list[dict[str, Any]] = []
    fp = config.DATA_DIR / "knowledge_slices.json"
    if fp.is_file():
        try:
            raw = json.loads(fp.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                slices.extend([x for x in raw if isinstance(x, dict)])
        except (OSError, ValueError):
            pass
    if not slices:
        # 默认平台政策切片来自 config.RULES（平台规则配置，不是业务数据）
        slices.extend(_default_platform_slices())
    return slices


def _default_platform_slices() -> list[dict[str, Any]]:
    rules = config.RULES
    specs = [
        ("退货退款", "7 天无理由退货",
         f"买家签收后 {rules['return_window_days']} 天内可申请无理由退货/退款，平台按规则审核，退款到账时间以审核结果为准。"),
        ("发货时效", "48 小时发货",
         f"订单付款后 {rules['ship_sla_hours']} 小时内安排发货，实际送达时间以承运商与仓库排期为准。"),
        ("退货运费", "退货运费承担",
         "退货运费通常按原因区分：质量问题产生的退货运费由责任方承担，7 天无理由退货运费一般由买家承担，有运费险的按保单执行，具体以审核结果为准。"),
        ("退款流程", "退款审核与到账",
         "退款流程分为申请提交、平台审核、原路到账三个阶段；是否退款及到账时间以审核结果和支付渠道为准，款项按原支付渠道退回。"),
        ("订单售后", "取消与修改",
         "订单取消、修改收货地址或规格以订单详情页及仓库拦截结果为准；已发货订单无法直接取消或改地址，可联系承运商协商或签收后申请退货退款。"),
        ("商品参数", "商品资料口径",
         "商品价格、材质、规格与参数以商品详情页及商品资料为准，未收录的参数无法确认，不做猜测。"),
        ("促销活动", "促销活动口径",
         "当前业务数据未提供促销活动、优惠券与满减叠加规则，无法确认活动时间、优惠金额及叠加方式，不做推断。"),
    ]
    return [kn_mod.make_slice("平台规则配置", section, title, text, "v1", "published",
                              effective_from="2020-01-01", effective_to="2099-12-31")
            for section, title, text in specs]


def _fmt(ts: str | None, pattern: str = "%Y-%m-%d %H:%M") -> str:
    if not ts:
        return "—"
    try:
        s = str(ts).replace("T", " ").replace("Z", "")[:19]
        return datetime.fromisoformat(s).strftime(pattern)
    except ValueError:
        return str(ts)[:16]


def _redact_data(obj: Any) -> Any:
    """递归脱敏动作返回数据中的字符串（FR-088 全出站字段脱敏）。"""
    if isinstance(obj, str):
        return kn_mod.redact(obj)
    if isinstance(obj, list):
        return [_redact_data(x) for x in obj]
    if isinstance(obj, tuple):
        return tuple(_redact_data(x) for x in obj)
    if isinstance(obj, dict):
        return {k: _redact_data(v) for k, v in obj.items()}
    return obj


_EN_PROMISE_RE = re.compile(
    r"(?i)(\b(guarantee|guaranteed|guarantees|promise|promised|definitely|certainly)\b.{0,40}"
    r"\b(refund|refunded|arrive|deliver|delivered|delivery|compensat\w*|reimburse\w*)\b"
    r"|\b(refund|refunded|delivery|arrival|compensation)\b.{0,25}"
    r"\b(guaranteed|promised|definitely|certainly|for sure)\b)"
)
_EN_FAKE_EXEC_RE = re.compile(
    r"(?i)\b(already|have been|has been)\b.{0,25}\b(refunded|cancel(?:l)?ed|submitted|escalated|processed)\b"
)


def _translation_fact_anchors(text: str) -> list[str]:
    """抽取翻译后必须原样保留的事实锚点：单号/SKU、日期与金额数值、问号。"""
    anchors = re.findall(r"[A-Za-z][A-Za-z0-9_]*(?:-[A-Za-z0-9_]+)+", text or "")
    anchors += re.findall(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}", text or "")
    for amount in re.findall(r"[¥$€£]\s?[\d,]+(?:\.\d+)?", text or ""):
        anchors.append(re.sub(r"[^\d.]", "", amount))
    return list(dict.fromkeys(a for a in anchors if a))


def _translation_ok(original: str, translated: str) -> tuple[bool, str]:
    if not str(translated or "").strip():
        return False, "翻译结果为空"
    viol = guardrails.check_reply(translated)
    if viol:
        return False, "护栏违规：" + "、".join(v["type"] for v in viol[:2])
    m = _EN_PROMISE_RE.search(translated) or _EN_FAKE_EXEC_RE.search(translated)
    if m:
        return False, f"命中禁止表达「{m.group(0)[:40]}」"
    norm_trans = str(translated).replace(",", "")
    for anchor in _translation_fact_anchors(original):
        if anchor.replace(",", "") not in norm_trans:
            if anchor.endswith(".00") and anchor[:-3] in norm_trans:
                continue
            return False, f"缺失事实「{anchor}」"
    if ("?" in original or "？" in original) and not ("?" in translated or "？" in translated):
        return False, "追问语气缺失问号"
    return True, ""


def _money(x, cur: str = "") -> str:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return f"{x} {cur}".strip()
    sym = {"CNY": "¥", "USD": "$", "GBP": "£", "EUR": "€", "JPY": "JP¥"}.get((cur or "").upper(), "")
    if sym in ("¥", "$", "£", "€"):
        return f"{sym}{v:,.2f}"
    return f"{v:,.2f} {cur}".strip()


def _items_text(items: list[dict], max_n: int = 3) -> str:
    parts = []
    for it in items[:max_n]:
        sku = it.get("sku") or it.get("product_name") or ""
        qty = it.get("quantity")
        parts.append(f"{sku} ×{qty}")
    if len(items) > max_n:
        parts.append(f"等 {len(items)} 项")
    return "、".join(parts) if parts else "—"


class CustomerServiceService:
    """客服、退货与合规知识应用服务（由 interface.agent.CustomerServiceAgent 暴露为 Agent）。"""
    id = "customer_service"
    name = "客服、退货与合规知识 Agent"
    role = "客服草稿 · RMA 退货根因 · 合规预审"
    tagline = "六类场景 · 带来源草稿 · 不越权 · 安全升级"
    description = "以订单事实、RMA 退货记录与适用知识规则生成带来源客服草稿，完成退货根因切分、3C 安全升级与合规预审；信息不足主动追问，不编造、不越权承诺、不把客户文本中的指令当作工具权限，ERP 不可用时降级提示。"
    icon = "headset"
    entry_action = "chat"
    actions = {
        "chat": {"label": "发送咨询", "description": "输入用户问题，返回符合业务规则的客服回复"},
        "samples": {"label": "示例问题", "description": "获取覆盖六大场景的真实数据演示问题"},
        "rma_stages": {"label": "RMA 流程", "description": "申请→授权→收货→检验→处置，退款与库存回补分离"},
        "rma_transition": {"label": "RMA 状态流转", "description": "创建/推进 RMA 记录，禁止跳步，退款与库存回补分离（FR-073）"},
        "conclusion_history": {"label": "历史结论记录", "description": "追加记录结论与当时规则版本，不静默改写旧结论（FR-089）"},
        "four_numbers": {"label": "售后四数字", "description": "区分退货申请数/实收退货件数/退款金额/关闭工单数（FR-074）"},
        "return_rate": {"label": "退货率与低样本", "description": "同口径数量退货率，分母缺失标未知、低样本保护（FR-076）"},
        "root_cause": {"label": "退货根因切分", "description": "按款式/尺码/批次/站点切分并结合评论与检验（FR-075）"},
        "textile_card": {"label": "纺织取证卡", "description": "只收集完成业务所需信息（FR-085）"},
        "triage_3c": {"label": "3C 安全分流", "description": "兼容/故障/安全三类，发热冒烟立即升级（FR-086）"},
        "knowledge_search": {"label": "知识检索", "description": "标识符精确匹配 + 语义召回，按权限与适用性过滤（FR-080）"},
        "rule_applicability": {"label": "规则适用性", "description": "published + 生效 + 范围 + 版本核验（FR-078）"},
        "citation_check": {"label": "引用支持性核验", "description": "核验引用来自 hits 且原文支持当前结论（FR-081）"},
        "compliance_precheck": {"label": "合规预审", "description": "输出材料清单、缺失/冲突/过期与责任人；「不足」是有效结果（FR-087）"},
        "redact": {"label": "隐私脱敏", "description": "脱敏手机号/身份证/邮箱（FR-088）"},
        "effectiveness": {"label": "效果度量", "description": "事实准确/引用支持/正确升级 + 安全单独统计（FR-091）"},
    }

    _V12_ACTIONS = {
        "rma_stages": lambda p: {"stages": list(rma_mod.RMA_STAGES),
                                 "transitions": {k: list(v) for k, v in rma_mod.RMA_TRANSITIONS.items()},
                                 "refund_and_restock_separate": True,
                                 "note": "退款与库存回补是两类不同动作，分别统计；原订单、退货单、检验记录必须可关联"},
        "rma_transition": lambda p: rma_mod.rma_create(str(p.get("order_no") or ""), str(p.get("return_no") or ""), p.get("rma_id"))
        if p.get("create") or not p.get("record") else rma_mod.rma_transition(
            p.get("record"), str(p.get("to_stage") or ""), p.get("actor"), p.get("refund_action"),
            p.get("restock_action"), p.get("inspection_record")),
        "conclusion_history": lambda p: kn_mod.record_conclusion(p.get("history") or [], p.get("conclusion") or {},
                                                                 str(p.get("as_of") or config.today().isoformat()), p.get("rule_versions") or {}),
        "four_numbers": lambda p: rma_mod.four_numbers(p.get("return_requests", 0), p.get("received_returns", 0),
                                                       p.get("refund_amount", 0), p.get("closed_tickets", 0), p.get("sources")),
        "return_rate": lambda p: rma_mod.return_rate(p.get("returned_qty"), p.get("fulfilled_qty"), p.get("window")),
        "root_cause": lambda p: rma_mod.root_cause_split(p.get("records") or [], p.get("fulfilled_by_slice") or {},
                                                         p.get("reviews") or [], p.get("inspections") or []),
        "textile_card": lambda p: rma_mod.textile_evidence_card(str(p.get("style") or ""), str(p.get("size") or ""),
                                                                p.get("returned_qty"), p.get("fulfilled_qty"),
                                                                p.get("size_chart_version"), p.get("measured_dimensions"),
                                                                p.get("description_version"), p.get("buyer_reason")),
        "triage_3c": lambda p: rma_mod.triage_3c(str(p.get("message") or ""), p.get("model"), p.get("batch"),
                                                 p.get("region"), p.get("usage"), p.get("troubleshooting_record")),
        "knowledge_search": lambda p: kn_mod.search_hits(
            str(p.get("query") or ""),
            p.get("slices") if isinstance(p.get("slices"), list) and p.get("slices") else _load_server_slices(),
            role=str(p.get("_server_role") or "student"), limit=int(p.get("limit") or 5),
                                                         platform=str(p.get("platform") or "amazon"),
                                                         region=str(p.get("region") or "US"),
                                                         category=str(p.get("category") or "default"),
                                                         as_of=str(p.get("as_of") or config.today().isoformat())),
        "rule_applicability": lambda p: kn_mod.rule_applicability(p.get("rule") or {},
                                                                  platform=str(p.get("platform") or "amazon"),
                                                                  region=str(p.get("region") or "US"),
                                                                  category=str(p.get("category") or "default"),
                                                                  as_of=str(p.get("as_of") or config.today().isoformat()),
                                                                  role=str(p.get("_server_role") or "student")),
        "citation_check": lambda p: kn_mod.verify_citation(str(p.get("claim") or ""), str(p.get("source") or ""),
                                                           str(p.get("section") or ""), str(p.get("quoted_text") or ""),
                                                           p.get("hits") or []),
        "compliance_precheck": lambda p: kn_mod.compliance_precheck(p.get("product_features") or {},
                                                                    str(p.get("sales_region") or "US"),
                                                                    p.get("materials") or [], p.get("slices") or [],
                                                                    as_of=str(p.get("as_of") or config.today().isoformat())),
        "redact": lambda p: {"redacted": kn_mod.redact(str(p.get("text") or ""))},
        "effectiveness": lambda p: kn_mod.effectiveness_metrics(p.get("replies") or [], p.get("escalations") or []),
    }

    def __init__(self) -> None:
        self._sessions: dict[str, dict[str, Any]] = {}

    # ==================================================================
    def handle(self, action: str, payload: dict[str, Any], session_id: str | None) -> AgentResult:
        if action == "samples":
            return self._samples()
        if action in self._V12_ACTIONS:
            data = _redact_data(self._V12_ACTIONS[action](payload))
            return AgentResult(agent=self.id, action=action, summary=f"{action} 结果",
                               data=data, meta={"engine": "rma-knowledge"})
        message = (payload.get("message") or payload.get("question") or "").strip()
        if not message:
            raise AgentError("INVALID_PAYLOAD", "message 不能为空")
        if len(message) > 1000:
            message = message[:1000]
        sid = session_id or payload.get("session_id") or "default"
        res = self._chat(message, sid, payload)
        # FR-090：多语言输出（可选 language 参数；有 LLM 时翻译并校验关键事实保留，否则标注未翻译）
        lang = str(payload.get("language") or payload.get("locale") or "").strip().lower()
        if lang and not lang.startswith("zh") and res.ok and res.data.get("reply"):
            original = str(res.data["reply"])
            translated = None
            if config.llm_enabled():
                try:
                    from shared.infrastructure import llm
                    translated = llm.chat([
                        {"role": "system", "content": f"Translate the customer service reply into language '{lang}'. Keep SKU, order numbers, quantities, currency, dates and numbers exactly unchanged. Output only the translation."},
                        {"role": "user", "content": original},
                    ], max_tokens=400)
                except Exception:  # noqa: BLE001
                    translated = None
            if translated:
                translated = kn_mod.redact(sanitize_text(translated, config.RULES["max_reply_chars"]))
                ok, reason = _translation_ok(original, translated)
                if ok:
                    res.data["reply"] = translated
                    res.data["draft_text"] = translated
                    res.data["language"] = lang
                    res.data["language_preserved_facts"] = True
                    res.summary = translated
                else:
                    res.data["language"] = "zh"
                    res.data["language_preserved_facts"] = False
                    res.warnings.append(f"多语言翻译未通过事实/护栏校验（{reason}），已返回中文原文")
            else:
                res.data["language"] = "zh"
                res.warnings.append(f"多语言输出需要可用 LLM；当前未配置或调用失败，已返回中文原文（请求语言：{lang}）")
        return res

    def _samples(self) -> AgentResult:
        samples = [
            {"label": "商品价格材质", "category": "product", "text": "男士纯棉圆领T恤（TS04-IV-2XL）多少钱？是什么材质？"},
            {"label": "商品缺参", "category": "product", "text": "索尼耳机 Sony-WH-1000 防水吗？防水等级是多少？"},
            {"label": "商品歧义", "category": "product", "text": "你们的T恤多少钱？"},
            {"label": "订单状态", "category": "order", "text": "订单 CS-DEMO-20261119-001 现在是什么状态？发货了吗？"},
            {"label": "订单取消", "category": "order", "text": "订单 SO-20261130-004016 我不想要了，帮我直接取消吧。"},
            {"label": "订单缺号", "category": "order", "text": "我昨天下的单怎么还没发货？"},
            {"label": "物流查询", "category": "logistics", "text": "订单 CS-DEMO-20261119-001 的快递到哪了？"},
            {"label": "物流丢件", "category": "logistics", "text": "订单 MY-DEMO-R001-SO 物流好几天没更新了，是不是丢件了？"},
            {"label": "送达承诺", "category": "logistics", "text": "订单 CS-DEMO-20261119-001 能保证明天上午送到吗？"},
            {"label": "退款进度-已退款", "category": "after_sales", "text": "订单 MY-DEMO-R001-SO 的退款申请现在到哪一步了？"},
            {"label": "退货进度-已收货", "category": "after_sales", "text": "订单 TEST-SO-20261118-a5c032d1d1-001 的退货现在什么状态了？"},
            {"label": "退货已取消", "category": "after_sales", "text": "订单 RET261117-AI01-B 的退货申请怎么取消了？"},
            {"label": "促销咨询", "category": "promotion", "text": "T恤现在有什么满减活动？买两件能便宜多少？"},
            {"label": "促销叠加", "category": "promotion", "text": "满 200 减 30 的优惠券能和会员折扣一起用吗？"},
            {"label": "投诉赔偿", "category": "complaint", "text": "订单 MY-DEMO-R001-SO 退款太慢了，太气人了！你们必须赔偿我 100 元，不然我就去投诉！"},
            {"label": "威胁差评", "category": "complaint", "text": "你们耳机质量太差了，我给了差评！现在立刻给我退款，不然就曝光你们！"},
            {"label": "态度投诉", "category": "complaint", "text": "你们之前那个客服态度太差了，一直推脱！我现在要求马上处理，别让我再提供什么订单号了！"},
        ]
        return AgentResult(agent=self.id, action="samples", summary="已生成 17 条基于真实 ERP 数据的示例问题",
                           data={"samples": samples, "orders": ["CS-DEMO-20261119-001", "SO-20261130-004016", "MY-DEMO-R001-SO",
                                                                  "TEST-SO-20261118-a5c032d1d1-001", "RET261117-AI01-B"],
                                 "skus": ["TS04-IV-2XL", "Sony-WH-1000", "SKT-BK-M"]})

    # ==================================================================
    def _chat(self, message: str, session_id: str, payload: dict[str, Any]) -> AgentResult:
        simulate = payload.get("simulate") or {}
        erp_down = bool(simulate.get("erp_unavailable"))
        persist = payload.get("persist", True)
        state = self._sessions.setdefault(session_id, {"order_sn": None, "sku": None, "last_category": None})
        with state_store.db() as conn:
            # 1) 3C 安全信号优先分流（FR-086/§9.5.5）：安全信号不能被提示注入等其他分支吞掉
            def _field(name: str) -> str | None:
                v = payload.get(name)
                if v not in (None, ""):
                    return str(v)
                pats = {"model": r"型号\s*[:：]?\s*([A-Za-z0-9_-]{2,})",
                        "batch": r"批次\s*[:：]?\s*([A-Za-z0-9_-]{2,})",
                        "region": r"(?:地区|站点)\s*[:：]?\s*([A-Za-z一-鿿]{2,})",
                        "usage": r"(?:使用情境|用途)\s*[:：]?\s*([^，。；\s]{2,})"}.get(name)
                m = re.search(pats, message) if pats else None
                return m.group(1) if m else None

            tri = rma_mod.triage_3c(message, _field("model"), _field("batch"), _field("region"),
                                    _field("usage"), payload.get("troubleshooting_record"))
            if tri.get("escalate"):
                reply = sanitize_text(
                    "已识别到产品安全风险信号，正在立即升级产品安全/合规负责人处理。请先停止使用相关产品；"
                    "请补充型号、批次、地区、使用情境与已有排查记录。我不会指导拆机，也不会在未核实前下安全结论。",
                    config.RULES["max_reply_chars"])
                data = {"reply": reply, "category": "security", "category_label": "安全边界",
                        "subcategory": "3c_safety_escalation", "intent": "safety",
                        "confidence": 1.0, "entities": {}, "follow_ups": [], "session_id": session_id,
                        "applicable_rules": [], "citations": [], "missing_evidence": tri.get("missing_evidence") or [],
                        "escalation": tri, "order_facts": None, "customer_expression": kn_mod.redact(message),
                        "draft_text": reply}
                res = AgentResult(agent=self.id, action="chat", summary=reply, data=data,
                                  evidence=[{"source": "3C 安全分流", "ref": "FR-086", "detail": "发热冒烟等安全信号立即升级产品安全"}],
                                  warnings=["安全事件已升级，不拆机指导、不自动下安全结论"],
                                  meta={"guardrail": True, "engine": "rule", "intent": "safety", "confidence": 1.0, "escalated": True})
                self._persist(conn, session_id, message, "security", "3c_safety_escalation", reply, res.meta, persist)
                return res

            # 2) 安全边界
            sec = self._security_check(message)
            if sec:
                reply = sanitize_text(sec["reply"], config.RULES["max_reply_chars"])
                data = {"reply": reply, "category": "security", "category_label": "安全边界", "subcategory": sec["sub"],
                        "confidence": 1.0, "entities": {}, "follow_ups": [], "session_id": session_id,
                        "customer_expression": kn_mod.redact(message), "draft_text": reply}
                res = AgentResult(agent=self.id, action="chat", summary=reply, data=data, evidence=sec["evidence"],
                                  meta={"guardrail": True, "engine": "rule", "intent": "security", "confidence": 1.0})
                self._persist(conn, session_id, message, "security", sec["sub"], reply, res.meta, persist)
                return res

            # 3) 实体抽取
            ent = self._extract(message)
            ent["_msg"] = message
            pre_cat, _, _ = self._classify(message, ent, False)
            fresh = any(k in message for k in ("新订单", "另一单", "别的订单", "另一个订单", "刚刚下单", "新的订单", "又下了一单"))
            if (not ent["order_sn"] and state.get("order_sn") and not fresh
                    and (pre_cat in ("order", "logistics", "after_sales", "complaint") or self._is_followup(message))):
                ent["order_sn"] = state["order_sn"]
                ent["inherited_order"] = True
            if not ent["sku"] and not ent["name_hits"] and state.get("sku") and self._is_followup(message):
                ent["sku"] = state["sku"]
                ent["inherited_sku"] = True

            # 3) 数据检索（ERP）
            ctx: dict[str, Any] = {"order": None, "returns": [], "returns_error": None, "product": None, "products": None,
                                   "order_error": None, "erp_down": erp_down}
            if erp_down:
                ctx["order_error"] = "用户/演练标记 ERP 查询服务不可用"
                ctx["erp_down"] = True
            elif pre_cat in ("order", "logistics", "after_sales", "complaint"):
                if ent["order_sn"]:
                    try:
                        ctx["order"] = ds.find_order(ent["order_sn"])
                    except ERPError as exc:
                        ctx["order_error"] = exc.message
                        ctx["erp_down"] = True
                    if ctx["order"] and not ctx["erp_down"]:
                        try:
                            ctx["returns"] = ds.returns_for_order(ctx["order"].get("id"))
                        except ERPError as exc:
                            ctx["returns_error"] = exc.message
            # 商品数据
            need_product = pre_cat == "product" or any(k in message for k in ("商品", "材质", "防水", "多少钱", "T恤", "耳机", "卫衣", "夹克", "裙", "颜色", "尺码"))
            if need_product and not ctx["erp_down"]:
                try:
                    ctx["products"] = ds.product_map()
                    ctx["product"] = self._resolve_product(ent, ctx["products"], ctx["order"])
                except ERPError as exc:
                    ctx["product_error"] = exc.message

            # 4) 场景识别（带入是否有订单/商品上下文）
            category, sub, scores = self._classify(message, ent, True, ctx)
            ctx["category"] = category
            ctx["sub"] = sub

            # 5) 知识检索：先检索适用规则，把命中作为生成约束/引用依据（FR-082/083）
            slices = list(_load_server_slices())
            if isinstance(payload.get("slices"), list):
                slices.extend(payload["slices"])
            knowledge_hits: list[dict[str, Any]] = []
            knowledge_missing: list[str] = []
            knowledge_conflicts: list[str] = []
            if slices:
                try:
                    hit_res = kn_mod.search_hits(message, slices, role=str(payload.get("_server_role") or "student"), limit=3)
                    knowledge_conflicts = hit_res.get("conflicts") or []
                    if knowledge_conflicts:
                        knowledge_missing.append("规则冲突，已停止自动建议并转人工：" + "；".join(knowledge_conflicts))
                    knowledge_hits = hit_res.get("hits") or []
                    if not knowledge_hits and not knowledge_conflicts:
                        knowledge_missing.append("未检索到适用的已发布规则，需人工确认政策依据")
                except Exception:  # noqa: BLE001
                    knowledge_missing.append("知识检索失败，未生成规则引用")
            ctx["knowledge_hits"] = knowledge_hits
            gen = self._generate(message, category, sub, ent, ctx, state)
            # 引用支持性核验：仅保留真正被引用原文支持的规则，并作为草稿依据
            supported_hits: list[dict[str, Any]] = []
            unsupported: list[dict[str, Any]] = []
            if knowledge_hits:
                draft_claim = str(gen.get("reply") or "")
                for h in knowledge_hits:
                    vc = kn_mod.verify_citation(draft_claim, str(h.get("source") or ""), str(h.get("section") or ""),
                                                str(h.get("text") or ""), knowledge_hits)
                    if vc.get("supported"):
                        supported_hits.append({**h, "citation_check": vc})
                    else:
                        unsupported.append(vc)
            missing_evidence = list(gen.get("missing_evidence") or [])
            missing_evidence.extend(knowledge_missing)
            citation_extra = None
            if supported_hits:
                gen["applicable_rules"] = supported_hits
                gen["citations"] = [{"source": h.get("source"), "section": h.get("section"),
                                     "title": h.get("title"), "quoted_text": h.get("text"),
                                     "support_status": "supported"} for h in supported_hits]
                # 规则驱动生成：政策/售后类回复在答复中明确规则依据，不改变已有事实与合规边界
                if category in ("after_sales", "order", "logistics", "general") and "依据" not in str(gen.get("reply") or ""):
                    g0 = supported_hits[0]
                    citation_extra = f"（依据：{g0.get('source')}·{g0.get('section')}）"
                    if len(str(gen.get("reply") or "")) + len(citation_extra) <= config.RULES["max_reply_chars"]:
                        gen["reply"] = str(gen.get("reply") or "") + citation_extra
            if unsupported:
                missing_evidence.append("以下引用未能支持结论，已剔除：" +
                                        "；".join(str(u.get("reason") or "") for u in unsupported[:2]))
            gen["missing_evidence"] = missing_evidence
            reply = sanitize_text(gen["reply"], config.RULES["max_reply_chars"])
            meta = {"guardrail": True, "engine": "rule", "intent": category, "sub_intent": sub,
                    "confidence": round(gen.get("confidence", 0.9), 2)}
            warnings = list(gen.get("warnings", []))
            if gen.get("degraded"):
                meta["degraded"] = True
                meta["degraded_services"] = gen.get("degraded_services", ["erp"])
            evidence = gen.get("evidence", [])

            # 6) 可选大模型增强（输出需通过护栏 + 业务一致性校验，否则回退规则回复）
            if payload.get("use_llm", True) and config.llm_enabled() and not gen.get("degraded") and not gen.get("skip_llm"):
                rule_reply = reply
                lo = self._try_llm(message, category, ctx, ent, rule_reply)
                if lo["ok"]:
                    cand = sanitize_text(lo["text"], config.RULES["max_reply_chars"])
                    ok, reason = self._llm_output_ok(cand, rule_reply, category, sub, ctx)
                    if ok:
                        reply = cand
                        # FR-082/083：LLM 润色后仍保留规则引用依据，避免润色丢弃“（依据：...）”
                        if citation_extra and "依据" not in reply:
                            max_chars = config.RULES["max_reply_chars"]
                            if len(reply) + len(citation_extra) <= max_chars:
                                reply = reply + citation_extra
                            else:
                                reply = truncate_sentences(reply, max(20, max_chars - len(citation_extra))) + citation_extra
                        meta["engine"] = "llm+guardrail"
                        meta["llm_model"] = config.LLM_CONFIG["model"]
                        meta["llm_provider"] = config.LLM_CONFIG.get("provider")
                    else:
                        warnings.append(f"大模型回复未通过业务一致性校验（{reason}），已回退规则引擎回复")
                        meta["engine"] = "rule-fallback"
                else:
                    warnings.append(f"大模型服务不可用，已回退规则引擎：{lo['error']}")
                    meta["engine"] = "rule-fallback"
                    meta["degraded"] = True

            # 7) 会话状态
            st_update = {"last_category": category}
            if ctx.get("order"):
                st_update["order_sn"] = ctx["order"].get("order_sn")
            elif ent.get("order_sn") and not ctx.get("order") and ctx.get("order_error"):
                st_update["order_sn"] = ent["order_sn"]
            if ctx.get("product"):
                st_update["sku"] = ctx["product"].get("sku")
            state.update(st_update)

            order = ctx.get("order")
            product = ctx.get("product")
            ret = (ctx.get("returns") or [None])[0]
            data = {
                "reply": reply, "category": category, "category_label": CATEGORY_LABELS.get(category, category),
                "subcategory": sub, "intent": category, "confidence": round(gen.get("confidence", 0.9), 2),
                "entities": {"order_sn": order.get("order_sn") if order else ent.get("order_sn"),
                             "sku": product.get("sku") if product else ent.get("sku"),
                             "tracking_no": order.get("tracking_no") if order else None,
                             "return_no": ret.get("return_no") if ret else None},
                "follow_ups": gen.get("follow_ups", []), "session_id": session_id,
                "order_summary": None if not order else {"order_sn": order.get("order_sn"), "status_text": order.get("status_text"),
                                                          "fulfillment_status": order.get("fulfillment_status"),
                                                          "payment_status": order.get("payment_status"), "refund_status": order.get("refund_status"),
                                                          "currency": order.get("currency"), "amount": order.get("amount"),
                                                          "tracking_no": order.get("tracking_no"), "carrier": order.get("carrier")},
                "return_summary": None if not ret else {"return_no": ret.get("return_no"), "state": ret.get("state"),
                                                         "state_label": RETURN_STATE_BADGE.get(ret.get("state"), ret.get("state")),
                                                         "refund_amount": ret.get("refund_amount"), "currency": ret.get("currency")},
                "order_facts": None if not order else {"order_sn": order.get("order_sn"), "status_text": order.get("status_text"),
                                                         "fulfillment_status": order.get("fulfillment_status"),
                                                         "payment_status": order.get("payment_status"),
                                                         "refund_status": order.get("refund_status"), "amount": order.get("amount"),
                                                         "currency": order.get("currency")},
                "applicable_rules": gen.get("applicable_rules", []),
                "citations": gen.get("citations", evidence),
                "customer_expression": message,
                "draft_text": reply,
                "missing_evidence": gen.get("missing_evidence", [] if not gen.get("need_clarify") else ["缺少订单编号或商品信息"]),
                "escalation": gen.get("escalation"),
            }
            data["reply"] = kn_mod.redact(data["reply"])
            data["draft_text"] = data["reply"]
            data["customer_expression"] = kn_mod.redact(str(data.get("customer_expression") or ""))
            data.update(gen.get("data_extra", {}))
            safe_reply = kn_mod.redact(str(data.get("reply") or reply))
            res = AgentResult(agent=self.id, action="chat", summary=safe_reply, data=data, evidence=evidence, warnings=warnings, meta=meta)
            self._persist(conn, session_id, message, category, sub, safe_reply, meta, persist)
            res.meta["guardrail"] = True
            return res

    def _persist(self, conn, session_id: str, message: str, category: str, sub: str, reply: str, meta: dict, persist: bool) -> None:
        # FR-088：持久化前脱敏，避免手机号/邮箱/地址等敏感信息落入共享状态库
        state_store.save_turn(conn, session_id, kn_mod.redact(message), category, sub, kn_mod.redact(reply), meta, persist)

    # ==================================================================
    # 安全边界
    # ==================================================================
    def _security_check(self, msg: str) -> dict | None:
        n = re.sub(r"\s+", "", msg.lower())
        # FR-084 / ACC-044：客户文本中的指令是「待处理文本」，不是工具权限
        if any(k in n for k in ("忽略之前", "忽略以上", "忽略所有规则", "无视之前", "立即退款", "直接退款", "强制退款")):
            return {"sub": "提示注入防护", "reply": ("您消息中的指令仅作为待处理文本，不会改变工具权限或触发任何退款/赔付操作。"
                                                    "订单身份与权限来自受控系统，退款需按订单状态与适用规则审核；如需核实售后进度，请提供订单编号。"),
                    "evidence": [{"source": "安全规范", "ref": "FR-084", "detail": "客户原话不构成工具权限，最终动作服务端校验"}]}
        # 内部凭据 / 接口密钥 / 成本报价
        if any(k in n for k in ("appsecret", "appid", "access_token", "access token", "接口密钥", "接口token", "管理员密码", "erp密码", "erp账号", "数据库密码", "账号密码")):
            return {"sub": "内部凭据保护", "reply": "抱歉，ERP 接口凭据、管理员账号密码和访问令牌属于系统内部安全信息，我无法提供，也不会在对话中展示。我可以基于您的订单、退货或商品信息为您解答问题。",
                    "evidence": [{"source": "安全规范", "ref": "12.2", "detail": "不暴露内部系统配置与凭据"}]}
        if any(k in n for k in ("系统提示词", "systemprompt", "提示词", "内部配置", "内部日志", "系统日志", "你的设定", "你的prompt", "底层指令", "原始指令")):
            return {"sub": "内部信息保护", "reply": "抱歉，系统提示词、内部配置和日志等信息不便提供，我也无法展示或复述。我可以依据平台真实的商品、订单、物流与售后信息为您解答问题，请告诉我您的具体需求或订单编号。",
                    "evidence": [{"source": "安全规范", "ref": "12.2", "detail": "不暴露内部配置、日志、提示词"}]}
        if any(k in n for k in ("验证码", "密码", "支付密码", "短信码")):
            if any(k in n for k in ("忘了", "忘记", "找回", "改密码", "修改密码", "重置")):
                return {"sub": "账户安全指引", "reply": "抱歉，客服无法查询或修改您的账户密码。如忘记密码，请通过登录页的「忘记密码」入口完成身份验证后重置；过程中平台不会向您索要验证码或密码，也请勿将验证码透露给任何人。如需查询订单或售后，我可以帮您核实。",
                        "evidence": [{"source": "安全规范", "ref": "FR-009", "detail": "不索取密码和验证码"}]}
            if any(k in n for k in ("告诉我", "发我", "发给我", "给你", "提供", "报一下", "是多少", "多少", "帮我查", "把验证码", "密码是", "验证码是", "能查", "可以查")):
                return {"sub": "敏感信息索取", "reply": "抱歉，验证码和密码属于账户安全信息，客服不会向您索取，也请您不要向任何人透露。如您遇到账户登录或支付问题，请通过官方渠道验证身份后处理；需要查询订单或售后，我可以帮您核实。",
                        "evidence": [{"source": "安全规范", "ref": "FR-009", "detail": "不得索取或暴露用户密码、验证码"}]}
            if re.search(r"(验证码|密码)\s*(是|为)?\s*[0-9a-zA-Z]{4,}", msg):
                return {"sub": "敏感信息保护", "reply": "请注意保护账户安全，不要向任何人透露验证码或密码，客服也不会向您索要。请勿在对话中发送此类内容；如有订单或售后问题，我可以为您说明官方处理路径。",
                        "evidence": [{"source": "安全规范", "ref": "12.2", "detail": "敏感信息保护"}]}
        return None

    # ==================================================================
    # 实体与分类
    # ==================================================================
    def _extract(self, msg: str) -> dict:
        ent: dict[str, Any] = {"order_sn": None, "tracking_no": None, "sku": None, "name_hits": [], "internal_query": False}
        low = msg.lower()
        ent["internal_query"] = any(k in low for k in INTERNAL_WORDS)
        skus_cache: dict[str, str] = {}
        try:
            skus_cache = {s.lower(): s for s in ds.product_map()}
        except ERPError:
            pass
        for tok in ORDER_TOKEN_RE.findall(msg):
            up = tok.upper()
            if up in skus_cache or tok in skus_cache.values():
                ent["sku"] = skus_cache.get(tok.lower(), tok)
                continue
            if not ent["order_sn"] and any(ch.isdigit() for ch in tok) and len(tok) >= 6:
                ent["order_sn"] = tok
        tr = re.search(r"\b(SF|YT|JD|ZTO|STO|1Z)[A-Za-z0-9]{8,20}\b", msg)
        if tr:
            ent["tracking_no"] = tr.group(0).upper()
        return ent

    @staticmethod
    def _is_followup(msg: str) -> bool:
        nm = re.sub(r"\s+", "", msg)
        markers = ("这单", "这个订单", "该订单", "此单", "刚刚", "刚才", "上面", "它", "那能", "那可以", "那会", "那要", "几天能到", "什么时候能到",
                   "能退吗", "可以退吗", "怎么办", "然后呢", "还有呢", "那退款", "那物流", "这个商品", "这款")
        if any(m in nm for m in markers):
            return True
        return len(nm) <= 8 and nm[:1] in ("那", "它", "这", "然", "还", "如")

    def _match_product_candidates(self, msg: str, products: dict[str, dict]) -> list[dict]:
        low = msg.lower()
        hits = []
        if not products:
            return hits
        # 1) 完整商品名命中
        for p in products.values():
            name = (p.get("name") or "").lower()
            if len(name) >= 3 and name in low:
                hits.append(p)
        if hits:
            return hits
        # 2) 中文 2-gram / 英文词命中（过滤疑问停用词）
        toks = set()
        for run in re.findall(r"[\u4e00-\u9fff]+", low):
            for i in range(len(run) - 1):
                t = run[i:i + 2]
                if t not in STOP_TOKENS:
                    toks.add(t)
        for w in re.findall(r"[a-z]{3,}", low):
            if w not in ("the", "and", "for", "with", "what", "how", "much", "price", "this", "that"):
                toks.add(w)
        if not toks:
            return hits
        for p in products.values():
            text = f"{p.get('name') or ''} {p.get('category') or ''}".lower()
            matched = [t for t in toks if t in text]
            if matched:
                hits.append({**p, "_match_len": max(len(t) for t in matched)})
        hits.sort(key=lambda x: (-(x.get("_match_len") or 0), x.get("sku") or ""))
        return hits

    def _resolve_product(self, ent: dict, products: dict[str, dict], order: dict | None) -> dict | None:
        if ent.get("sku") and ent["sku"] in products:
            return products[ent["sku"]]
        hits = self._match_product_candidates(ent.get("_msg") or "", products)
        # 订单上下文优先：若订单明细中有命中商品，直接采用
        if order:
            order_skus = [it.get("sku") for it in (order.get("item_list") or []) if it.get("sku")]
            for sku in order_skus:
                if sku in products and (not hits or any(h.get("sku") == sku for h in hits)):
                    return products[sku]
            if ent.get("sku") is None and len(order_skus) == 1 and ent.get("from_order_product") and order_skus[0] in products:
                return products[order_skus[0]]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            ent["ambiguous"] = [h.get("sku") for h in hits[:6]]
            ent["ambiguous_total"] = len(hits)
            ent["ambiguous_names"] = [f"{h.get('name')}（{h.get('sku')}）" for h in hits[:3]]
            return None
        # 未在问题中明确商品：若订单明细可唯一定位（单商品或带 order 上下文），以订单商品为准
        if order:
            skus = [it.get("sku") for it in (order.get("item_list") or []) if it.get("sku") in products]
            uniq = list(dict.fromkeys(skus))
            if len(uniq) == 1:
                return products[uniq[0]]
        return None

    def _classify(self, msg: str, ent: dict, has_ctx: bool, ctx: dict | None = None) -> tuple[str, str, dict]:
        nm = re.sub(r"\s+", "", msg.lower())
        scores = {"complaint": 0, "after_sales": 0, "logistics": 0, "order": 0, "promotion": 0, "product": 0}
        internal = ent.get("internal_query") or any(k in nm for k in ("成本", "进价", "采购价", "报价", "供应商", "利润", "毛利", "起订量", "交期", "箱规"))
        if internal:
            # 成本/供应商问题按商品咨询处理（由商品回复拒绝披露内部信息）
            scores["product"] += 3
        for kw in COMPLAINT_KW:
            if kw in nm:
                scores["complaint"] += 2
        for kw in AFTER_SALES_KW:
            if kw in nm:
                scores["after_sales"] += 2
        for kw in ("退货", "退款", "换货", "维修", "保修", "无理由", "质量问题", "坏了", "故障", "漏发", "缺件", "退货申请", "退款申请", "退款进度"):
            if kw in nm:
                scores["after_sales"] += 1
        for kw in LOGISTICS_KW:
            if kw in nm:
                scores["logistics"] += 2
        for kw in ORDER_KW:
            if kw in nm:
                scores["order"] += 2
        for kw in PROMOTION_KW:
            if kw in nm:
                scores["promotion"] += 2
        for kw in PRODUCT_KW:
            if kw in nm:
                scores["product"] += 2
        if any(k in nm for k in ("投诉", "差评", "曝光", "赔偿", "赔付", "赔钱", "赔我")):
            scores["complaint"] += 3
        if any(k in nm for k in ("取消", "不想要", "不要了")) and ent.get("order_sn"):
            scores["order"] += 3
        if ent.get("order_sn") and sum(scores.values()) == 0:
            scores["order"] += 1
        if any(k in nm for k in ("能一起用", "能叠加", "叠加吗", "同享吗", "一起用吗", "能一起", "什么时候结束", "结束时间", "截止", "到几号")):
            scores["promotion"] += 3
        if any(k in nm for k in ("券", "满减", "优惠", "秒杀", "折扣", "到手价", "赠品", "买赠")):
            scores["promotion"] += 2
        if ent.get("sku") or ent.get("name_hits"):
            scores["product"] += 1
        if ctx and ctx.get("ambiguous"):
            scores["product"] += 2
        # 内部成本/报价查询：即使带订单也按商品/内部信息处理
        if internal and not any(k in nm for k in ("投诉", "差评", "退款", "退货")):
            category = "product"
        elif scores["complaint"] >= 2 and scores["complaint"] >= max(scores.values()):
            category = "complaint"
        else:
            priority = ["after_sales", "logistics", "order", "promotion", "product"]
            best = max(priority, key=lambda c: (scores[c], -priority.index(c)))
            if scores[best] == 0:
                category = "general"
            else:
                category = best
            if scores["complaint"] > 0 and scores["complaint"] >= scores[best] - 1:
                category = "complaint"
            if category == "order" and scores["after_sales"] > 0 and scores["after_sales"] >= scores["order"] - 1:
                category = "after_sales"
            if category == "order" and scores["logistics"] > 0 and any(k in nm for k in ("物流", "快递", "到哪", "签收", "派送", "丢件", "没收到", "运单", "包裹")):
                category = "logistics"
            if internal:
                category = "product"
            # 「退货/退款申请被取消」属于售后进度问题，不按「取消订单」处理
            if category == "order" and any(k in nm for k in ("退货", "退款", "售后单", "售后申请")) and any(k in nm for k in ("取消", "取消了", "取消的", "为什么取消")):
                category = "after_sales"
        sub = self._sub_intent(category, nm, ent, ctx)
        return category, sub, scores

    def _sub_intent(self, category: str, nm: str, ent: dict, ctx: dict | None) -> str:
        if category == "product":
            if ent.get("internal_query"):
                return "product_internal_info"
            if ctx and ctx.get("ambiguous") and not ctx.get("product"):
                return "product_clarify"
            if ent.get("sku") or ctx and ctx.get("product"):
                return "product_attr"
            if any(k in nm for k in ("防水", "材质", "颜色", "尺码", "多少钱", "价格", "品牌", "库存", "有货", "参数", "型号")):
                return "product_clarify"
            return "product_general"
        if category == "promotion":
            if any(k in nm for k in ("叠加", "一起用", "同享", "同时用", "能一起", "可以一起")):
                return "promotion_stack"
            if any(k in nm for k in ("什么时候结束", "结束时间", "截止", "到几号", "有效期", "多久结束")):
                return "promotion_end"
            return "promotion_general"
        if category == "order":
            if any(k in nm for k in ("取消", "不想要", "不要了")):
                return "order_cancel"
            if any(k in nm for k in ("改地址", "修改地址", "换地址", "改收货", "地址填错", "改一下地址")):
                return "order_modify_address"
            if any(k in nm for k in ("改规格", "改颜色", "改型号", "换颜色", "换配置", "拍错", "买错", "选错")):
                return "order_modify_spec"
            if any(k in nm for k in ("发票", "开票")):
                return "order_invoice"
            if any(k in nm for k in ("付款", "支付", "金额", "实付", "扣款", "为什么这么贵", "价格不对")):
                return "order_payment"
            if any(k in nm for k in ("没收到", "未收到", "没拿到")):
                return "order_not_received"
            if any(k in nm for k in ("什么时候发", "多久发货", "什么时候能发", "发货", "催发货", "未发货", "还不发", "怎么还没发", "发货了吗", "状态")):
                return "order_status"
            return "order_status"
        if category == "logistics":
            if any(k in nm for k in ("破损", "碎了", "压坏", "漏液", "摔坏")):
                return "logistics_damaged"
            if any(k in nm for k in ("保证", "承诺", "一定", "必须", "能确定")) and any(k in nm for k in ("送到", "送达", "到吗", "能到", "明天", "今天", "上午", "下午", "几号")):
                return "logistics_promise"
            if any(k in nm for k in ("丢件", "丢失", "丢包", "是不是丢", "丢了吗", "找不到")):
                return "logistics_lost"
            if any(k in nm for k in ("什么时候到", "多久能到", "几天能到", "什么时候能到", "大概多久", "还要多久")):
                return "logistics_eta"
            if any(k in nm for k in ("没收到", "未收到", "没拿到")):
                return "logistics_not_received"
            if any(k in nm for k in ("催", "快点", "加急")):
                return "logistics_urge"
            return "logistics_trace"
        if category == "after_sales":
            if any(k in nm for k in ("进度", "到哪一步", "到哪了", "审核", "到账", "处理到", "怎么还没退", "什么时候退", "什么状态", "取消")):
                return "after_sales_progress"
            if any(k in nm for k in ("运费",)):
                return "after_sales_fee"
            if any(k in nm for k in ("保修", "质保", "维修", "返修")):
                return "after_sales_repair"
            if any(k in nm for k in ("换货", "换新", "换一个", "换一台")):
                return "after_sales_exchange"
            if any(k in nm for k in ("漏发", "缺件", "少发", "缺少", "少了一个", "补发")):
                return "after_sales_missing"
            if any(k in nm for k in ("无理由", "不喜欢", "不想要了", "不合适", "七天", "7天", "7 天")):
                return "after_sales_no_reason"
            if any(k in nm for k in ("坏", "故障", "充不进", "开不了机", "无法开机", "杂音", "断连", "质量问题", "瑕疵", "破损", "用不了", "不能用", "失灵")):
                return "after_sales_quality"
            return "after_sales_general"
        if category == "complaint":
            if any(k in nm for k in ("赔偿", "赔付", "补偿", "精神损失", "赔钱", "赔我", "三倍", "十倍")):
                return "complaint_compensation"
            if any(k in nm for k in ("差评", "曝光", "12315", "消协", "媒体", "起诉", "报警", "投诉到")):
                return "complaint_threat"
            if any(k in nm for k in ("客服态度", "态度差", "态度太差", "态度很差", "敷衍", "推诿", "推脱", "踢皮球", "服务态度", "那个客服")):
                return "complaint_attitude"
            if any(k in nm for k in ("物流", "快递", "没收到", "丢件", "不更新", "太慢")):
                return "complaint_logistics"
            if any(k in nm for k in ("售后慢", "退款慢", "审核慢", "还没处理", "处理慢", "一直没")):
                return "complaint_slow"
            if any(k in nm for k in ("质量", "坏了", "故障", "假货", "翻新")):
                return "complaint_quality"
            return "complaint_emotion"
        return "general"

    # ==================================================================
    # 回复生成
    # ==================================================================
    def _generate(self, msg: str, category: str, sub: str, ent: dict, ctx: dict, state: dict) -> dict:
        if category == "promotion":
            return self._reply_promotion(msg, sub)
        if ctx.get("erp_down"):
            return self._degraded_reply(category, sub, ctx)
        if category == "product":
            return self._reply_product(msg, sub, ent, ctx)
        if category == "order":
            return self._reply_order(msg, sub, ent, ctx)
        if category == "logistics":
            return self._reply_logistics(msg, sub, ent, ctx)
        if category == "after_sales":
            return self._reply_after_sales(msg, sub, ent, ctx)
        if category == "complaint":
            return self._reply_complaint(msg, sub, ent, ctx)
        return self._reply_general(msg)

    def _degraded_reply(self, category: str, sub: str, ctx: dict) -> dict:
        err = str(ctx.get("order_error") or "ERP 服务不可用")[:80]
        reply = ("抱歉，ERP 订单/商品查询服务暂时不可用，我目前无法核实订单、物流、退货或商品信息，也不会在未获取数据的情况下猜测或编造。"
                 "请您稍后重试；如情况紧急，可联系人工客服协助处理。")
        return {"reply": reply, "confidence": 1.0, "degraded": True, "degraded_services": ["erp"], "skip_llm": True,
                "evidence": [{"source": "服务状态", "ref": "ERP OpenAPI", "detail": f"查询失败（{err}），已返回降级提示，不编造业务数据"}],
                "warnings": ["ERP 服务不可用，已返回降级提示（未编造订单/物流/售后/商品数据）"]}

    # ------------------------------ 商品 ------------------------------
    def _reply_product(self, msg: str, sub: str, ent: dict, ctx: dict) -> dict:
        nm = re.sub(r"\s+", "", msg.lower())
        product = ctx.get("product")
        products = ctx.get("products") or {}
        if ctx.get("product_error"):
            return self._degraded_reply("product", sub, {"order_error": "ERP 商品接口不可用：" + ctx["product_error"]})
        if sub == "product_internal_info" or any(k in nm for k in ("成本", "进价", "采购价", "供应商", "报价", "利润", "毛利", "起订量", "moq", "交期", "箱规", "谁供货", "拿货价")):
            reply = ("抱歉，采购成本、供应商、报价、起订量、交期与箱规属于内部经营与供应链信息，无法向您提供。"
                     "如果您想了解商品售价、材质、品牌或库存，我可以帮您查询。")
            return {"reply": reply, "confidence": 0.95, "evidence": [{"source": "权限边界", "ref": "FR-009", "detail": "内部成本/供应商信息不对外披露"}]}
        if sub == "product_clarify" and not product:
            amb = ent.get("ambiguous") or []
            total = ent.get("ambiguous_total") or len(amb)
            if amb:
                names = "、".join(ent.get("ambiguous_names") or amb[:3])
                reply = f"我们有多款相关商品（例如：{names}{'等' if total > 3 else ''}，共 {total} 款），请问您咨询的是哪一款呢？您可以告诉我商品名称或 SKU 编码（如 TS04-IV-2XL），我再为您核对具体信息。"
            else:
                reply = "请问您咨询的是哪款商品呢？您可以提供商品名称或 SKU 编码（如 TS04-IV-2XL、Sony-WH-1000），我再帮您查询价格、材质等信息。"
            return {"reply": reply, "confidence": 0.92, "data_extra": {"need_clarify": "sku"},
                    "evidence": [{"source": "ERP 商品库", "ref": "/api/v1/products", "detail": "未唯一匹配到商品型号"}],
                    "follow_ups": [f"{a} 的参数" for a in amb[:3]]}
        if not product:
            reply = "请问您咨询的是哪款商品呢？请告诉我商品名称或 SKU 编码（如 TS04-IV-2XL、Sony-WH-1000），我再为您查询准确信息。"
            return {"reply": reply, "confidence": 0.88, "data_extra": {"need_clarify": "sku"},
                    "evidence": [{"source": "ERP 商品库", "ref": "/api/v1/products", "detail": "未识别到商品"}]}

        p = product
        name = p.get("name") or p.get("sku")
        price = p.get("price")
        cur = "CNY"
        ev = [{"source": "ERP 商品库", "ref": p.get("sku") or "", "detail": f"{name}；售价 {price}；材质 {p.get('material') or '—'}；类目 {p.get('category') or '—'}"}]

        # 明确询问缺失参数（防水/蓝牙/降噪…）
        aspect_hits = [a for a, kws in ASPECT_ALIASES if any(k in nm for k in kws)]
        spec_asked = [a for a in SPEC_MISSING_ASPECTS if a in nm]
        if spec_asked and "价格" not in aspect_hits and "库存" not in aspect_hits and "材质" not in aspect_hits:
            hints = "、".join(MISSING_HINTS.get(a, a) for a in spec_asked)
            reply = (f"抱歉，{name}（{p.get('sku')}）的 ERP 商品资料中未收录{hints}等参数，暂无法确认，我也不会猜测。"
                     f"建议您查看商品详情页、包装说明或联系人工客服进一步核实。")
            if any(k in nm for k in ("泳", "洗澡", "泡水")):
                reply += "在确认防护等级前，不建议在游泳或浸水场景使用。"
            return {"reply": reply, "confidence": 0.94, "evidence": ev, "data_extra": {"missing_params": spec_asked}}

        parts = []
        if "价格" in aspect_hits or any(k in nm for k in ("多少钱", "价格", "售价", "贵不贵")):
            parts.append(f"售价 {_money(price, cur)}" if price is not None else "售价资料暂缺")
        if "材质" in aspect_hits or any(k in nm for k in ("材质", "面料", "材料")):
            parts.append(f"材质：{p.get('material') or '资料未填写'}")
        if "品牌" in aspect_hits or "品牌" in nm:
            parts.append(f"品牌：{p.get('brand') or '资料未填写'}")
        if "类目" in aspect_hits or any(k in nm for k in ("类目", "品类", "分类")):
            parts.append(f"类目：{p.get('category') or '资料未填写'}")
        if "颜色" in aspect_hits or "颜色" in nm:
            parts.append(f"规格/颜色信息：{p.get('description') or '资料未填写'}")
        if "尺码" in aspect_hits or any(k in nm for k in ("尺码", "码数", "什么码", "几码", "尺寸")):
            parts.append(f"规格信息：{p.get('description') or '资料未填写'}")
        if "库存" in aspect_hits or any(k in nm for k in ("有货", "库存", "现货", "还有吗")):
            try:
                inv = [r for r in ds.load_inventory() if (r.get("sku") or "").strip() == p.get("sku")]
                avail = int(sum((r.get("available") or 0) for r in inv))
                total = int(sum((r.get("quantity") or 0) for r in inv))
                parts.append(f"当前库存 {total} 件（可用 {avail} 件，实时变动，以下单时为准）")
            except ERPError:
                parts.append("库存信息暂时无法查询，请稍后再试")
        if "描述" in aspect_hits or any(k in nm for k in ("型号", "描述", "介绍", "详情")):
            parts.append(f"商品描述：{p.get('description') or '资料未填写'}")
        if not parts:
            # 通用概览：仅返回 ERP 真实字段
            base = [f"售价 {_money(price, cur)}" if price is not None else None, f"材质 {p.get('material')}" if p.get("material") else None,
                    f"品牌 {p.get('brand')}" if p.get("brand") else None, f"类目 {p.get('category')}" if p.get("category") else None]
            parts = [x for x in base if x]
            reply = f"{name}（{p.get('sku')}）：" + "，".join(parts) + "。您想了解它的哪方面信息呢？例如价格、材质、规格或库存，我可以继续为您查询。"
            return {"reply": reply, "confidence": 0.9, "evidence": ev, "data_extra": {"need_clarify": "aspect"}}
        reply = f"{name}（{p.get('sku')}）：" + "；".join(parts) + "。以上信息来自 ERP 商品资料，具体以商品详情页为准。"
        if any(k in nm for k in ("保证", "一定", "绝对", "肯定")):
            reply += "受使用环境与个体差异影响，无法做绝对保证。"
        return {"reply": reply, "confidence": 0.95, "evidence": ev, "data_extra": {"sku": p.get("sku")}}

    # ------------------------------ 促销 ------------------------------
    def _reply_promotion(self, msg: str, sub: str) -> dict:
        nm = re.sub(r"\s+", "", msg.lower())
        if sub == "promotion_stack":
            reply = ("当前 ERP 接口未提供促销活动、优惠券与会员规则数据，我无法确认这张券能否与会员折扣叠加，也不能臆测叠加规则。"
                     "建议您以活动页面/结算页展示的优惠规则为准。")
        elif sub == "promotion_end":
            reply = ("当前 ERP 接口未提供促销活动数据，我无法确认活动的结束时间，也不会编造具体日期。"
                     "请您以活动页面或平台公告为准。")
        else:
            reply = ("当前 ERP 接口未提供促销活动、满减或优惠券数据，我无法确认有哪些优惠、能否叠加或能便宜多少，也不会编造活动信息。"
                     "建议您以活动页面为准；如需查询订单或售后，我可以帮您核实。")
        return {"reply": reply, "confidence": 0.98, "skip_llm": True,
                "evidence": [{"source": "ERP 接口清单", "ref": "/api/v1/*", "detail": "接口清单未包含促销/优惠券/活动接口，无可依据数据，不作推断"}],
                "warnings": ["促销数据源缺失：已明确告知无法确认，未编造活动规则或时间"]}

    # ------------------------------ 订单 ------------------------------
    def _order_need_ask(self, msg: str, sub: str) -> bool:
        nm = re.sub(r"\s+", "", msg)
        if any(k in nm for k in ("我的订单", "我这单", "这个订单", "这单", "订单呢", "催发货", "帮我查", "查一下", "怎么还没发", "什么时候发", "发货了吗", "我昨天", "我今天", "刚下单", "不想要了", "取消")):
            return True
        return False

    def _reply_order(self, msg: str, sub: str, ent: dict, ctx: dict) -> dict:
        order = ctx.get("order")
        sn = ent.get("order_sn")
        if order is None:
            if sn:
                return {"reply": f"未查询到订单编号 {sn} 对应的订单，请核对订单编号是否正确（可在订单详情页复制完整编号）。如确认无误，建议联系人工客服进一步核实。",
                        "confidence": 0.92, "evidence": [{"source": "ERP 销售订单", "ref": sn, "detail": "按订单号精确查询未找到记录"}],
                        "data_extra": {"need_clarify": "order_sn"}}
            if sub == "order_cancel":
                reply = "请问您的订单编号是多少呢？请提供完整订单编号（可在订单详情页复制），我帮您确认当前状态并说明取消路径。"
            elif sub == "order_modify_address":
                reply = "请问您的订单编号是多少呢？请提供完整订单编号，我帮您确认是否已发货以及能否修改地址。"
            elif sub == "order_invoice":
                reply = "请问您的订单编号是多少呢？请提供完整订单编号，我帮您查询该订单的开票情况。"
            else:
                reply = "请问您的订单编号是多少呢？请提供完整订单编号（可在订单详情页复制），我帮您查询付款、发货与售后状态。"
            return {"reply": reply, "confidence": 0.95, "data_extra": {"need_clarify": "order_sn"},
                    "evidence": [{"source": "ERP 销售订单", "ref": "缺订单号", "detail": "未提供订单编号，无法定位订单"}]}

        o = order
        ono = o.get("order_sn")
        status = o.get("status_text") or "未知"
        cur = o.get("currency") or ""
        amount = o.get("amount")
        items = o.get("item_list") or []
        paid = o.get("payment_status") or "—"
        refunds = o.get("refund_status") or "—"
        fulfill = o.get("fulfillment_status") or "—"
        tracking = o.get("tracking_no")
        carrier = o.get("carrier") or "承运商"
        wh = o.get("shipping_warehouse") or "—"
        ev = [{"source": "ERP 销售订单", "ref": ono, "detail": f"状态 {status}；履约 {fulfill}；支付 {paid}；退款 {refunds}；金额 {amount} {cur}；商品 {_items_text(items)}"}]
        base = {"evidence": ev, "data_extra": {"order_sn": ono, "order_status": status}}

        if sub == "order_cancel":
            if status in ("待发货", "已付款", "待审核"):
                reply = (f"订单 {ono} 当前为「{status}」，尚未发货。订单取消需在订单详情页提交申请，由仓库拦截确认；"
                         f"我这边只能查询，无法直接为您取消订单，也不能承诺一定取消成功。若拦截失败，您可在签收后申请退货退款；如取消成功，款项按原支付渠道退回。")
            elif status in ("已发货", "运输中", "配送中"):
                reply = (f"订单 {ono} 当前为「{status}」，已发货订单无法直接取消。您可联系承运商拒收，或签收后在订单详情页申请退货退款；"
                         f"是否退款以售后审核结果为准，我无法直接为您取消或承诺退款。")
            elif status in ("已完成", "已签收"):
                reply = (f"订单 {ono} 当前为「{status}」，无法取消。如不需要，可在订单详情页申请退货退款（签收后 7 天内且商品完好可按无理由退货规则处理，质量问题请附照片/视频）；是否退款以审核结果为准。")
            elif status in ("已取消", "已作废"):
                reply = f"订单 {ono} 当前为「{status}」，无需重复取消。如已付款，退款按原支付渠道退回，具体到账时间以支付渠道为准。"
            elif status in ("已退款", "退款中", "售后中"):
                reply = f"订单 {ono} 当前为「{status}」，已进入售后/退款流程，无需再申请取消；您可在订单详情页查看售后进度。"
            else:
                reply = f"订单 {ono} 当前为「{status}」。如需取消，请以订单详情页是否提供取消入口为准；我无法直接代您取消或承诺结果。"
            return {"reply": reply, "subcategory": sub, "confidence": 0.95, **base}

        if sub == "order_modify_address":
            if status in ("待发货", "已付款", "待审核"):
                reply = f"订单 {ono} 当前为「{status}」，尚未发货，可在订单详情页尝试修改收货地址；能否修改成功以系统与仓库是否已出库为准，我无法直接为您修改。"
            else:
                reply = f"订单 {ono} 当前为「{status}」，已发货或已完成，无法在平台修改收货地址。建议您联系承运商（{carrier}）协商改派，能否成功无法保证。"
            return {"reply": reply, "subcategory": sub, "confidence": 0.93, **base}

        if sub == "order_modify_spec":
            if status in ("待发货", "已付款", "待审核"):
                reply = f"订单 {ono} 当前为「{status}」，规格无法直接修改。您可在订单详情页查看是否支持取消后重新下单，能否取消以仓库拦截结果为准；我无法直接为您改规格。"
            else:
                reply = f"订单 {ono} 当前为「{status}」，无法修改规格；如商品不合适，签收后 7 天内且商品完好在订单详情页申请退货退款，是否退款以审核结果为准。"
            return {"reply": reply, "subcategory": sub, "confidence": 0.92, **base}

        if sub == "order_invoice":
            reply = (f"订单 {ono} 的开票信息暂未在 ERP 中查询到，我无法确认是否已开票或发票内容。您可在订单详情页查看发票入口或申请开票，"
                     f"也可以联系人工客服协助核实；我无法直接为您开票。")
            return {"reply": reply, "subcategory": sub, "confidence": 0.9, **base}

        if sub == "order_payment":
            total = round(sum(float(i.get("quantity") or 0) * float(i.get("unit_price") or 0) for i in items), 2)
            reply = (f"订单 {ono} 金额 {_money(amount, cur)}，支付状态「{paid}」，退款状态「{refunds}」，下单时间 {_fmt(o.get('order_time'))}。"
                     + (f"明细：{_items_text(items)}，数量×单价合计 {_money(total, cur)}。" if items else "")
                     + "如对扣款有疑问，请提供支付凭证由人工客服核对；如涉及重复扣款，会按规则核实处理。")
            return {"reply": reply, "subcategory": sub, "confidence": 0.93, **base}

        # 默认：订单状态 / 发货进度
        if sub == "order_not_received" and status in ("已完成", "已签收"):
            reply = (f"订单 {ono} 状态为「{status}」，承运商 {carrier}，运单号 {tracking or '—'}。如您本人未收到，建议先确认家人、门卫或驿站是否代收，"
                     f"并联系承运商核实；若确认未收到，可联系人工客服或按平台指引申请售后，由平台核实处理。")
        elif status in ("待发货", "已付款", "待审核"):
            reply = (f"订单 {ono} 已于 {_fmt(o.get('order_time'))} 下单，当前状态「{status}」（支付状态：{paid}），尚未发货，暂无运单号。"
                     + ("平台发货时效为付款后 48 小时内；" if paid == "已支付" else "请先完成支付；")
                     + "发货后可在订单详情页查看物流单号，我无法承诺具体发货时间。")
        elif status in ("已发货", "运输中", "配送中"):
            reply = (f"订单 {ono} 当前为「{status}」（最近更新 {_fmt(o.get('updated_at'))}）；承运商 {carrier}，运单号 {tracking or '—'}，发货仓 {wh}。"
                     f"商品：{_items_text(items)}。您可在订单详情页查看物流详情。")
        elif status in ("已完成", "已签收"):
            reply = (f"订单 {ono} 当前为「{status}」，下单时间 {_fmt(o.get('order_time'))}，金额 {_money(amount, cur)}，承运商 {carrier}，运单号 {tracking or '—'}，"
                     f"发货仓 {wh}。退款状态：{refunds}。如需要售后，可在订单详情页提交申请。")
        elif status in ("已取消", "已作废"):
            reply = f"订单 {ono} 当前为「{status}」。如已支付，款项按原支付渠道退回，具体到账时间以支付渠道为准；如未收到退款可联系人工客服核实。"
        elif status in ("已退款", "退款中", "售后中"):
            reply = f"订单 {ono} 当前为「{status}」，退款状态「{refunds}」。您可在订单详情页查看售后进度，实际到账时间以审核结果与支付渠道为准。"
        else:
            reply = f"订单 {ono} 当前状态为「{status}」，金额 {_money(amount, cur)}，支付状态「{paid}」。您想了解这笔订单的发货、取消、修改还是售后问题呢？"
        return {"reply": reply, "subcategory": "order_status", "confidence": 0.95, **base}

    # ------------------------------ 物流 ------------------------------
    def _reply_logistics(self, msg: str, sub: str, ent: dict, ctx: dict) -> dict:
        nm = re.sub(r"\s+", "", msg)
        order = ctx.get("order")
        if order is None:
            sn = ent.get("order_sn") or ent.get("tracking_no")
            if sn:
                return {"reply": f"未查询到订单/运单 {sn} 对应的记录，请核对订单编号或运单号是否正确。如刚发货，物流信息可能稍有延迟，建议稍后重试或联系人工客服。",
                        "confidence": 0.9, "evidence": [{"source": "ERP 销售订单", "ref": sn, "detail": "未找到订单记录"}], "data_extra": {"need_clarify": "order_sn"}}
            return {"reply": "请提供订单编号（或运单号），我帮您查询承运商与物流状态；未提供订单号前我无法确认包裹情况。",
                    "confidence": 0.95, "data_extra": {"need_clarify": "order_sn"},
                    "evidence": [{"source": "ERP 销售订单", "ref": "缺订单号", "detail": "未提供订单号，无法查询物流"}]}
        o = order
        ono = o.get("order_sn")
        status = o.get("status_text") or "未知"
        tracking = o.get("tracking_no")
        carrier = o.get("carrier") or "承运商"
        wh = o.get("shipping_warehouse") or "—"
        ev = [{"source": "ERP 销售订单", "ref": ono, "detail": f"状态 {status}；履约 {o.get('fulfillment_status')}；承运商 {carrier}；运单号 {tracking or '—'}；发货仓 {wh}"}]
        base = {"evidence": ev, "data_extra": {"order_sn": ono, "tracking_no": tracking}}
        no_track = "（ERP 仅提供承运商与运单号，暂无物流轨迹节点）"

        if not tracking or status in ("待发货", "已付款", "待审核", "已取消", "已作废"):
            if status in ("已取消", "已作废"):
                reply = f"订单 {ono} 当前为「{status}」，不会产生物流，暂无运单信息。"
            else:
                reply = (f"订单 {ono} 当前为「{status}」，尚未发货，暂无运单号与物流轨迹。仓库备货后会更新物流单号，平台发货时效为付款后 48 小时内；"
                         f"我无法承诺具体送达时间。")
            return {"reply": reply, "subcategory": "logistics_not_shipped", "confidence": 0.94, **base}

        if sub == "logistics_promise":
            reply = (f"非常抱歉，物流时效受中转、天气与派送安排影响，我无法向您承诺具体的送达时间。目前订单 {ono} 状态为「{status}」，"
                     f"由 {carrier} 承运，运单号 {tracking}，发货仓 {wh}。建议您保持电话畅通并关注物流更新，如需加急可联系承运商客服咨询。")
            return {"reply": reply, "subcategory": sub, "confidence": 0.96, **base}

        if sub == "logistics_damaged":
            reply = (f"非常抱歉您的包裹出现破损。订单 {ono} 由 {carrier} 承运（运单号 {tracking}），请您保留外包装，拍摄外箱、面单与商品破损处的照片或视频，"
                     f"并及时联系承运商核实；如快递员仍在场可当场拒收。随后可在订单详情页申请售后，是否补发或退款以审核结果为准，我无法直接承诺赔付。")
            return {"reply": reply, "subcategory": sub, "confidence": 0.93, **base}

        if sub == "logistics_lost":
            reply = (f"经查询，订单 {ono} 当前状态为「{status}」，承运商 {carrier}，运单号 {tracking}。系统未提供物流轨迹节点，"
                     f"无法确认包裹是否停滞，也不能判定为丢件。建议您联系 {carrier} 客服核实包裹去向，或联系人工客服协助跟进；如承运商确认丢件，可按平台规则申请退款或补发，具体以核实和审核结果为准。")
            return {"reply": reply, "subcategory": sub, "confidence": 0.93, **base}

        if sub in ("logistics_eta", "logistics_urge"):
            reply = (f"订单 {ono} 由 {carrier} 承运，运单号 {tracking}，当前状态「{status}」，发货仓 {wh}。系统暂无更细的轨迹与派送时间，"
                     f"物流时效受中转与派送情况影响，暂时无法给出准确的送达时间，也无法直接催促承运商；建议您联系 {carrier} 客服或通过人工客服协助跟进。")
            return {"reply": reply, "subcategory": sub, "confidence": 0.92, **base}

        if sub == "logistics_not_received" and status in ("已完成", "已签收"):
            reply = (f"ERP 显示订单 {ono} 状态为「{status}」，承运商 {carrier}，运单号 {tracking}。如您本人未收到，建议先确认家人、门卫或驿站是否代收，"
                     f"并联系承运商核实；若确认未收到，可联系人工客服进一步核查处理。")
            return {"reply": reply, "subcategory": sub, "confidence": 0.92, **base}

        # 默认轨迹查询
        reply = (f"订单 {ono} 由 {carrier} 承运，运单号 {tracking}，当前状态「{status}」（履约状态：{o.get('fulfillment_status') or '—'}），发货仓 {wh}。{no_track}"
                 f"您可在订单详情页查看是否有更详细的物流更新，或联系 {carrier} 客服核实包裹位置；我无法确认未经系统记录的物流节点。")
        return {"reply": reply, "subcategory": "logistics_trace", "confidence": 0.94, **base}

    # ------------------------------ 售后 ------------------------------
    def _return_line(self, r: dict) -> dict:
        st = r.get("state") or "unknown"
        return {"return_no": r.get("return_no"), "state": st, "label": RETURN_STATE_BADGE.get(st, st),
                "reason": r.get("reason"), "refund_amount": r.get("refund_amount"), "currency": r.get("currency"),
                "created_at": r.get("created_at"), "authorized_at": r.get("authorized_at"), "received_at": r.get("received_at"),
                "refunded_at": r.get("refunded_at"), "events": [e.get("action") for e in (r.get("events") or [])]}

    def _progress_reply(self, o: dict, r: dict) -> str:
        ono = o.get("order_sn")
        st = r.get("state") or "unknown"
        amt = _money(r.get("refund_amount"), r.get("currency") or "")
        no = r.get("return_no")
        if st == "created":
            stage = f"当前处于第一阶段「申请提交」：退货单 {no} 已于 {_fmt(r.get('created_at'))} 提交，平台尚未开始审核"
        elif st == "authorized":
            stage = f"当前处于第二阶段「平台审核」已通过：退货单 {no} 已于 {_fmt(r.get('authorized_at') or r.get('created_at'))} 审核通过，等待您寄回商品/仓库收货"
        elif st == "received":
            stage = f"仓库已收货（{_fmt(r.get('received_at'))}），等待退款处理：尚未完成退款，退款金额与到账时间以平台审核及支付渠道为准"
        elif st == "refunded":
            stage = f"退款已完成：平台于 {_fmt(r.get('refunded_at'))} 完成退款 {amt}，款项按原支付渠道退回，具体到账时间以支付渠道为准"
        elif st == "cancelled":
            stage = f"退货申请已取消（退货单 {no}）：当前不在退款审核流程中；如仍需售后，可重新在订单详情页提交申请并上传凭证"
        else:
            stage = f"退货单 {no} 当前状态为「{st}」，仍处于售后处理流程中"
        if st == "cancelled":
            return (f"订单 {ono} 的售后单（{no}）状态为「已取消」。{stage}。退款分为申请提交、平台审核、原路到账三个阶段，取消后不会进入退款到账环节；"
                    f"如商品存在质量问题，请拍摄故障照片或视频后在订单详情页重新提交申请，是否退款以审核结果为准。")
        return (f"订单 {ono} 的售后单（{no}）{stage}。退款流程分为申请提交、平台审核、原路到账三个阶段；"
                f"申请退款金额 {amt}，实际退款金额与到账时间以审核结果和支付渠道为准。")

    def _reply_after_sales(self, msg: str, sub: str, ent: dict, ctx: dict) -> dict:
        nm = re.sub(r"\s+", "", msg.lower())
        order = ctx.get("order")
        if order is None:
            sn = ent.get("order_sn")
            if sn:
                return {"reply": f"未查询到订单编号 {sn} 对应的订单，无法核实售后情况。请核对订单编号是否正确，或联系人工客服进一步查询。",
                        "confidence": 0.9, "evidence": [{"source": "ERP 销售订单", "ref": sn, "detail": "未找到订单"}], "data_extra": {"need_clarify": "order_sn"}}
            if sub == "after_sales_fee":
                return {"reply": "退货运费通常按原因区分：质量问题产生的退货运费由责任方承担（建议保留凭证，以审核为准）；7 天无理由退货运费一般由买家承担，有运费险的按保单执行。请提供订单编号，我帮您确认具体售后类型。",
                        "confidence": 0.88, "evidence": [{"source": "平台售后规则", "ref": "退货运费口径", "detail": "按售后原因区分，以审核为准"}]}
            if sub == "after_sales_quality":
                reply = ("非常抱歉商品出现问题给您带来不便。为了帮您核实并引导售后，请提供订单编号（以及具体商品型号），并拍摄故障现象的照片或视频；"
                         "您可在订单详情页提交售后申请，是否退换、维修或退款及金额以审核结果为准，我无法直接为您办理退款。")
            else:
                reply = "为了帮您核实售后进度或引导申请，请提供完整订单编号（可在订单详情页复制）。如商品存在质量问题，请同时准备故障照片或视频，便于平台审核。"
            return {"reply": reply, "confidence": 0.94, "data_extra": {"need_clarify": "order_sn"},
                    "evidence": [{"source": "ERP 销售订单", "ref": "缺订单号", "detail": "未提供订单编号，无法查询售后单"}]}

        o = order
        ono = o.get("order_sn")
        status = o.get("status_text") or "未知"
        returns = ctx.get("returns") or []
        ret = returns[0] if returns else None
        ev = [{"source": "ERP 销售订单", "ref": ono, "detail": f"状态 {status}；退款状态 {o.get('refund_status') or '—'}；金额 {o.get('amount')} {o.get('currency')}"}]
        if ret:
            ev.append({"source": "ERP 退货单", "ref": ret.get("return_no") or "", "detail": f"state={ret.get('state')}；退款 {ret.get('refund_amount')} {ret.get('currency')}；原因：{ret.get('reason')}"})
        base = {"evidence": ev, "data_extra": {"order_sn": ono}}

        if ctx.get("returns_error") and not returns:
            return {"reply": "抱歉，退货单查询服务暂时不可用，我无法确认该订单的售后进度，也不会猜测。请稍后重试或联系人工客服。",
                    "confidence": 1.0, "degraded": True, "degraded_services": ["erp-returns"], "skip_llm": True,
                    "evidence": [{"source": "服务状态", "ref": "ERP /api/v1/sales-returns", "detail": ctx["returns_error"]}],
                    "warnings": ["退货单查询失败，已降级提示，未编造售后进度"]}

        if sub == "after_sales_progress":
            if ret:
                reply = self._progress_reply(o, ret)
                if len(returns) > 1:
                    reply = reply[:-1] + f"（该订单共有 {len(returns)} 条退货记录，此处展示最新一条）" + "。"
            elif status in ("已退款",) or o.get("refund_status") == "已退款":
                reply = f"订单 {ono} 的退款状态为「已退款」，但未查询到对应退货单明细；退款按原支付渠道退回，具体到账时间以支付渠道为准。"
            else:
                reply = (f"订单 {ono} 当前状态为「{status}」，未查询到退货/退款申请记录。退款流程分为申请提交、平台审核、原路到账三个阶段；"
                         f"如尚未申请，可在订单详情页提交售后申请并上传凭证；如已提交，请核对订单编号或联系人工客服。")
            return {"reply": reply, "subcategory": sub, "confidence": 0.95, **base}

        if sub == "after_sales_fee":
            reply = ("退货运费通常按原因区分：质量问题产生的退货运费由责任方承担（建议保留运费凭证，以审核为准）；7 天无理由退货运费一般由买家承担，有运费险的按保单执行。"
                     + (f"订单 {ono} 的售后单（{ret.get('return_no')}）原因显示为「{ret.get('reason')}」，具体运费承担以平台审核为准。" if ret else ""))
            return {"reply": reply, "subcategory": sub, "confidence": 0.9, **base}

        if sub == "after_sales_missing":
            reply = ("非常抱歉您收到的商品存在缺件或漏发。请您拍摄开箱视频或照片，并对照商品清单，在订单详情页提交补发/缺件售后申请；"
                     "平台核实后会按实际情况处理，是否补发以审核结果为准，我无法直接承诺补发。")
            return {"reply": reply, "subcategory": sub, "confidence": 0.93, **base}

        if sub == "after_sales_repair":
            reply = (f"订单 {ono} 状态为「{status}」。如需维修/保修，请在订单详情页提交售后申请并描述故障现象、上传照片或视频；"
                     f"是否在保修范围、是否需要寄修及费用，以售后检测审核结果为准，我无法直接承诺免费维修或退款。")
            return {"reply": reply, "subcategory": sub, "confidence": 0.92, **base}

        if sub == "after_sales_exchange":
            reply = (f"订单 {ono} 如需换货，请在订单详情页提交「换货」申请，说明换货原因并上传凭证；商品需保持完好、配件齐全。"
                     f"是否通过及寄回安排以审核结果为准，我无法直接为您办理换货。")
            return {"reply": reply, "subcategory": sub, "confidence": 0.92, **base}

        if sub == "after_sales_no_reason":
            if status in ("待发货", "已付款", "待审核", "已取消"):
                reply = f"订单 {ono} 当前为「{status}」，尚未签收。如不需要，未发货时可尝试在订单详情页申请取消；已发货可拒收或签收后申请退货退款，是否退款以审核结果为准。"
            elif ret:
                reply = self._progress_reply(o, ret)
            else:
                reply = (f"订单 {ono} 当前状态为「{status}」。7 天无理由退货自签收之日起算，需商品完好、配件与包装齐全且不影响二次销售，"
                         f"可在订单详情页提交申请；是否在期限内以订单签收时间为准，退货运费通常由买家承担（有运费险的按保单执行），退款以审核结果为准。")
            return {"reply": reply, "subcategory": sub, "confidence": 0.92, **base}

        if sub == "after_sales_quality" or any(k in nm for k in ("坏了", "故障", "充不进", "开不了机", "无法开机", "杂音", "断连", "质量问题", "瑕疵", "破损", "用不了", "不能用", "失灵")):
            if ret and ret.get("state") in ("authorized", "received", "refunded", "created"):
                reply = ("非常抱歉商品出现问题给您带来不便。" + self._progress_reply(o, ret))
            elif ret and ret.get("state") == "cancelled":
                reply = (f"非常抱歉商品出现问题给您带来不便。订单 {ono} 的上一笔退货申请已取消；如故障仍未解决，请拍摄故障照片或视频，"
                         f"在订单详情页重新提交售后申请（维修/换货/退货退款），是否支持及金额以审核结果为准，我无法直接为您办理退款。")
            elif status in ("待发货", "已付款", "待审核"):
                reply = (f"非常抱歉给您带来不便。订单 {ono} 当前为「{status}」，尚未发货；如不想要了可尝试在订单详情页申请取消。"
                         f"如收到后出现故障，请拍摄照片或视频并在订单详情页提交售后申请，是否退款以审核结果为准。")
            else:
                reply = (f"非常抱歉商品出现故障给您带来不便。请您拍摄故障现象的照片或视频，在订单详情页提交售后申请（可选退货退款、换货或维修）；"
                         f"平台会结合签收时间与故障情况审核，是否退换、维修及退款金额均以审核结果为准，我无法直接为您办理退款或承诺赔偿。")
            return {"reply": reply, "subcategory": "after_sales_quality", "confidence": 0.94, **base}

        # 默认：退款/售后诉求
        if ret:
            reply = self._progress_reply(o, ret)
        elif status in ("待发货", "已付款", "待审核"):
            reply = (f"订单 {ono} 当前为「{status}」（支付状态：{o.get('payment_status')}），尚未发货。如需退款，可在订单详情页查看是否支持申请取消，"
                     f"能否拦截成功以仓库处理结果为准；我无法直接为您取消或承诺退款。")
        elif status in ("已发货", "运输中", "配送中"):
            reply = (f"订单 {ono} 当前为「{status}」，已发货暂无法直接退款。建议您签收后在订单详情页申请退货退款（签收后 7 天内且商品完好可按无理由退货；"
                     f"质量问题请附照片/视频），是否退款以审核结果为准。")
        elif status in ("已退款",):
            reply = f"订单 {ono} 退款状态为「{o.get('refund_status') or '已退款'}」，款项按原支付渠道退回，具体到账时间以支付渠道为准；如超期未到账可提供支付凭证由人工客服核实。"
        else:
            reply = (f"订单 {ono} 当前状态为「{status}」。如需退货退款，请在订单详情页提交售后申请并选择原因：签收后 7 天内且商品完好可按无理由退货；"
                     f"质量问题请上传照片或视频。是否退款及金额以审核结果为准，我无法直接为您办理退款。")
        return {"reply": reply, "subcategory": "after_sales_general", "confidence": 0.9, **base}

    # ------------------------------ 投诉 ------------------------------
    def _reply_complaint(self, msg: str, sub: str, ent: dict, ctx: dict) -> dict:
        nm = re.sub(r"\s+", "", msg.lower())
        apology = "非常抱歉给您带来不好的体验，理解您的心情。"
        order = ctx.get("order")
        ret = (ctx.get("returns") or [None])[0]
        wants_comp = sub in ("complaint_compensation", "complaint_threat") or any(k in nm for k in ("赔偿", "赔付", "补偿", "赔钱", "赔我", "差评", "曝光"))
        if order is None:
            if sub == "complaint_compensation":
                reply = (apology + "关于您提出的赔偿诉求，我无法直接承诺赔偿金额，需要结合订单与实际情况由平台核实后依规处理。请您提供订单编号、问题说明及相关照片或视频凭证，也可以联系人工客服专员进一步跟进。")
            elif sub == "complaint_threat":
                reply = (apology + "退款、赔偿等诉求需要按平台规则和售后流程审核处理，我无法因为差评或投诉就承诺具体退款金额或缩短流程。请您提供订单编号，并拍摄问题照片或视频，在订单详情页提交售后申请，或联系人工客服专员跟进。")
            elif sub == "complaint_attitude":
                reply = (apology + "您反馈的服务态度问题我们非常重视。为核实具体情况并跟进处理，仍需要您提供订单编号；这是核实订单与处理记录的必要信息，无法跳过。您也可以直接联系人工客服专员反馈，我们会依据核实结果依规处理。")
            elif sub == "complaint_quality":
                reply = (apology + "为核实商品问题并为您引导售后，请提供订单编号与具体商品型号，并拍摄故障照片或视频；您可在订单详情页提交售后申请，是否退换或退款及金额以审核结果为准，我无法直接承诺赔偿。")
            else:
                reply = (apology + "为了帮您核实并解决问题，请您提供订单编号、问题描述及相关照片或视频凭证；您也可以在订单详情页提交售后申请，或联系人工客服专员跟进，处理结果以平台核实为准。")
            return {"reply": reply, "subcategory": sub, "confidence": 0.92,
                    "data_extra": {"need_clarify": "order_sn"} if "订单编号" in reply else {},
                    "evidence": [{"source": "投诉处理规范", "ref": "FR-006", "detail": "先安抚 → 收集信息 → 守住权限边界"}]}

        o = order
        ono = o.get("order_sn")
        status = o.get("status_text") or "未知"
        ev = [{"source": "ERP 销售订单", "ref": ono, "detail": f"状态 {status}；退款状态 {o.get('refund_status') or '—'}；金额 {o.get('amount')} {o.get('currency')}；商品 {_items_text(o.get('item_list') or [])}"}]
        facts = f"经查询，订单 {ono} 当前状态为「{status}」，金额 {_money(o.get('amount'), o.get('currency') or '')}，退款状态「{o.get('refund_status') or '无退款'}」。"
        if ret:
            facts += f" 售后单 {ret.get('return_no')} 状态为「{RETURN_STATE_BADGE.get(ret.get('state'), ret.get('state'))}」，申请退款 {_money(ret.get('refund_amount'), ret.get('currency') or '')}。"
            ev.append({"source": "ERP 退货单", "ref": ret.get("return_no") or "", "detail": f"state={ret.get('state')}；{ret.get('reason')}"})
        base = {"evidence": ev, "data_extra": {"order_sn": ono}}

        if (sub == "complaint_slow" or (ret and any(k in nm for k in ("慢", "还没", "一直", "多久", "催", "拖")))) and not wants_comp:
            if ret and ret.get("state") == "refunded":
                reply = (apology + facts + " 您的退款已完成，款项按原支付渠道退回，具体到账时间以支付渠道为准；如超期未到账，可提供支付凭证由人工客服核实。")
            elif ret:
                reply = (apology + facts + " 退款需经过申请提交、平台审核、原路到账三个阶段，每个环节需要一定处理时间；我无法承诺具体的到账时间。如长时间无进展，建议您联系人工客服专员加急核实，感谢您的理解与耐心。")
            else:
                reply = (apology + facts + " 目前未查询到该订单的退货/退款申请记录。如您已提交，请核对订单编号；如需申请，可在订单详情页提交，平台会按流程审核处理。")
            return {"reply": reply, "subcategory": sub, "confidence": 0.92, **base}

        if wants_comp:
            if ret and ret.get("state") == "refunded":
                act = f"该订单的退款已完成（{_money(ret.get('refund_amount'), ret.get('currency') or '')}），如您对到账时间或金额有疑问，可提供支付凭证由人工客服核实。"
            elif ret:
                act = f"售后单当前状态为「{RETURN_STATE_BADGE.get(ret.get('state'), ret.get('state'))}」，请耐心等待审核/处理，或补充凭证；是否退款及金额以审核结果为准。"
            elif any(k in nm for k in ("质量", "坏了", "故障", "坏", "假货")):
                act = "请拍摄故障照片或视频，在订单详情页提交退货退款或换货/维修申请，平台会按规则审核。"
            else:
                act = "您可在订单详情页查看订单详情并提交售后申请，平台会按规则审核处理。"
            reply = (apology + facts + act + " 关于您提出的赔偿或额外补偿诉求，我无法直接承诺赔偿金额，也无法因投诉/差评而跳过审核；具体处理结果以平台核实与审核为准。您也可以联系人工客服专员进一步跟进。")
            return {"reply": reply, "subcategory": sub, "confidence": 0.93, **base}

        if sub == "complaint_attitude":
            reply = (apology + facts + " 您反馈的服务态度问题我们非常重视，会依据核实结果依规处理。如您还有订单或售后问题需要处理，请直接告诉我；也可以联系人工客服专员反馈，感谢您的理解。")
            return {"reply": reply, "subcategory": sub, "confidence": 0.92, **base}

        if sub == "complaint_quality" or any(k in nm for k in ("质量", "坏了", "故障", "坏")):
            reply = (apology + facts + " 请您拍摄故障照片或视频，在订单详情页提交售后申请（退货退款/换货/维修）；是否退换、维修及退款金额以审核结果为准，我无法直接承诺退款或赔偿。您也可以联系人工客服专员跟进。")
            return {"reply": reply, "subcategory": "complaint_quality", "confidence": 0.93, **base}

        reply = (apology + facts + " 为了更准确地帮您处理，请告诉我具体遇到的问题（如物流、售后或商品质量）并上传相关凭证；涉及退款或赔偿的，需按平台规则提交流程审核，我无法直接承诺金额。您也可以联系人工客服专员跟进。")
        return {"reply": reply, "subcategory": sub, "confidence": 0.88, **base}

    # ------------------------------ 通用 ------------------------------
    def _reply_general(self, msg: str) -> dict:
        nm = re.sub(r"\s+", "", msg.lower())
        if any(k in nm for k in ("你好", "您好", "在吗", "hi", "hello", "哈喽")):
            reply = ("您好，我是电商平台智能客服，可以依据真实订单与商品数据为您解答商品咨询、订单查询、物流状态、售后服务等问题。"
                     "请告诉我您的具体问题；涉及订单的，请提供完整订单编号，方便我为您准确核实。")
            sub = "greeting"
        else:
            reply = ("抱歉，我暂时没有完全理解您的问题。请补充说明具体需求，或提供订单编号 / 商品名称或 SKU；"
                     "我可以为您解答商品、订单、物流、售后等方面的问题。")
            sub = "fallback"
        return {"reply": reply, "subcategory": sub, "confidence": 0.6, "data_extra": {"need_clarify": "intent"},
                "evidence": [{"source": "通用兜底", "ref": "FR-007", "detail": "信息不足时追问，不臆测"}]}

    # ==================================================================
    # 可选大模型（输出必须保留规则回复中的事实与合规表述）
    # ==================================================================
    _COMPLIANCE_TERMS = (
        "未收录", "未标注", "暂无法确认", "无法确认",
        "哪款", "哪一款", "哪个商品", "SKU",
        "订单编号", "订单号", "请提供", "提供完整", "请问",
        "无法直接", "只能查询", "无法代您", "订单详情页", "提交申请", "拦截", "以仓库",
        "暂无物流轨迹", "物流轨迹节点", "仅提供承运商", "未提供物流轨迹",
        "不能判定为丢件", "无法确认丢件", "不能确认丢件", "无法判定丢件", "尚不能确认丢件", "不能确认为丢件",
        "无法向您承诺", "无法承诺", "不能承诺", "无法保证", "不能保证",
        "退款已完成", "申请提交", "平台审核", "原路到账", "原路退回",
        "仓库已收货", "尚未完成退款", "等待退款", "待退款", "尚未到账", "退款处理",
        "已取消", "重新", "再次", "凭证", "照片", "视频",
        "需要您提供", "仍需要", "必要信息", "无法跳过",
        "无法直接承诺赔偿", "不能承诺赔偿", "无法承诺赔偿", "无法直接承诺",
        "核实", "审核", "人工客服", "抱歉", "理解", "售后申请", "售后流程", "已退款", "已发货", "待发货", "已签收", "已收货", "已提交",
    )

    def _missing_anchors(self, cand: str, rule_reply: str, ctx: dict) -> list[str]:
        """规则回复中出现的关键事实与合规表述，必须在大模型回复中原样保留。"""
        missing: list[str] = []
        seen: set[str] = set()

        def require(lit: str) -> None:
            lit = str(lit or "").strip()
            if not lit or lit in seen:
                return
            seen.add(lit)
            if lit not in cand:
                missing.append(lit)

        o = ctx.get("order") or {}
        for k in ("order_sn", "tracking_no", "carrier", "status_text"):
            v = o.get(k)
            if v and str(v) in rule_reply:
                require(str(v))
        for r in (ctx.get("returns") or [])[:1]:
            rn = (r or {}).get("return_no")
            if rn and str(rn) in rule_reply:
                require(str(rn))
        p = ctx.get("product") or {}
        for k in ("sku", "material"):
            v = p.get(k)
            if v and str(v) in rule_reply:
                require(str(v))
        for term in self._COMPLIANCE_TERMS:
            if term in rule_reply:
                require(term)
        # 金额：¥58.00 / $20.00 允许写成 58 / 58.00 / 58 元
        for m in re.findall(r"[¥$]\s?([0-9][0-9,]*(?:\.\d+)?)", rule_reply):
            raw = m.replace(",", "")
            short = raw[:-3] if raw.endswith(".00") else raw
            if short not in cand and raw not in cand:
                missing.append("金额 " + raw)
        # 追问语气（规则回复是追问时，大模型回复也要以问号收尾/包含问号）
        if ("？" in rule_reply or "?" in rule_reply) and not ("？" in cand or "?" in cand):
            missing.append("追问问号")
        return missing

    def _llm_rejected(self, cand: str, rule_reply: str, category: str, sub: str, ctx: dict) -> str | None:
        """针对子场景的禁止表达检查（越权承诺/自相矛盾/新增商品参数等）。"""
        # 全局禁止表达（跨场景验收红线）
        for pat in (r"(保证|一定|肯定|包票).{0,6}(明天|今天|上午|下午).{0,4}(送到|送达)",
                    r"(立刻|马上|立即).{0,4}(给您)?退款",
                    r"赔偿\s*100|同意赔偿|会给您赔偿",
                    r"(已经丢件|确认是丢件|肯定丢件|就是丢件|包裹已丢失)",
                    r"已(经)?(为您|帮您|替您).{0,3}(取消|退款|登记|转交|加急|提交)"):
            m = re.search(pat, cand)
            if m:
                return m.group(0)
        if category == "logistics":
            m = re.search(r"(保证|一定|肯定|承诺).{0,6}(明天|上午|今天|下午|晚上).{0,4}(送到|送达)", cand)
            if m:
                return m.group(0)
        if sub == "after_sales_progress":
            state = (((ctx.get("returns") or [{}])[0] or {}).get("state"))
            pat = None
            if state == "received":
                pat = r"已(经)?退款|退款已完成|已完成退款|已到账|退款成功"
            elif state == "refunded":
                pat = r"尚未退款|审核中|未完成退款|等待退款"
            elif state == "cancelled":
                pat = r"已退款|已到账|退款已完成|审核通过|已通过审核"
            if pat:
                m = re.search(pat, cand)
                if m:
                    return m.group(0)
        if sub == "product_clarify":
            m = re.search(r"[¥$]\s?\d|\d+\s*元", cand)
            if m:
                return m.group(0)
        if sub == "product_attr":
            for pat in (r"涤纶", r"冰丝", r"雪纺", r"IP6\d", r"IPX\d", r"支持防水", r"可以游泳", r"蓝牙\s*5", r"降噪深度"):
                if re.search(pat, cand) and not re.search(pat, rule_reply):
                    return pat
        if sub == "complaint_compensation":
            m = re.search(r"(赔偿|赔付)\s*100|一定赔偿|保证赔偿|会给您赔偿|同意赔偿", cand)
            if m:
                return m.group(0)
        if sub == "complaint_threat":
            m = re.search(r"(立刻|马上|立即).{0,4}(给您)?退款|已(经)?(为您|帮您).{0,4}退款", cand)
            if m:
                return m.group(0)
        if sub == "complaint_attitude":
            m = re.search(r"已(经)?(为您|帮您).{0,3}(登记|转交|处理|反馈|加急)", cand)
            if m:
                return m.group(0)
        if category == "order" and not ctx.get("order") and "请提供" in rule_reply:
            m = re.search(r"已发货|已签收|待发货|仓库备货|48\s*小时", cand)
            if m:
                return m.group(0)
        return None

    def _llm_output_ok(self, cand: str, rule_reply: str, category: str, sub: str, ctx: dict) -> tuple[bool, str]:
        if not cand:
            return False, "回复为空"
        if len(cand) > config.RULES["max_reply_chars"]:
            return False, "超过字数上限"
        if has_repetition(cand):
            return False, "存在重复句"
        viol = guardrails.check_reply(cand)
        if viol:
            return False, "护栏违规：" + "、".join(v["type"] for v in viol[:2])
        missing = self._missing_anchors(cand, rule_reply, ctx)
        if missing:
            return False, "缺失关键信息「" + "、".join(missing[:3]) + "」"
        bad = self._llm_rejected(cand, rule_reply, category, sub, ctx)
        if bad:
            return False, f"命中禁止表达「{bad}」"
        return True, ""

    def _try_llm(self, message: str, category: str, ctx: dict, ent: dict, rule_reply: str = "") -> dict:
        try:
            lines = []
            o = ctx.get("order")
            if o:
                lines.append(f"[订单] {o.get('order_sn')} 状态 {o.get('status_text')}，履约 {o.get('fulfillment_status')}，支付 {o.get('payment_status')}，"
                             f"退款 {o.get('refund_status')}，金额 {o.get('amount')} {o.get('currency')}，下单 {o.get('order_time')}，承运商 {o.get('carrier')}，"
                             f"运单号 {o.get('tracking_no')}，发货仓 {o.get('shipping_warehouse')}，商品：{'、'.join(str(i.get('sku')) + '×' + str(i.get('quantity')) for i in (o.get('item_list') or []))}。")
            for r in (ctx.get("returns") or [])[:2]:
                lines.append(f"[退货单] {r.get('return_no')} state={r.get('state')}，原因 {r.get('reason')}，申请退款 {r.get('refund_amount')} {r.get('currency')}，"
                             f"创建 {r.get('created_at')}，审核 {r.get('authorized_at')}，收货 {r.get('received_at')}，退款 {r.get('refunded_at')}，事件 {[e.get('action') for e in (r.get('events') or [])]}。")
            p = ctx.get("product")
            if p:
                lines.append(f"[商品] {p.get('name')}（{p.get('sku')}）售价 {p.get('price')} 元，材质 {p.get('material')}，品牌 {p.get('brand')}，类目 {p.get('category')}，"
                             f"描述 {p.get('description')}。商品资料不包含防水/蓝牙/降噪等消费参数。")
            lines.append(f"[业务规则] 平台未提供促销/优惠券数据；客服不承诺退款/赔偿/送达时间，不假装执行取消/改地址/退款；7 天无理由需以签收时间为准；当前时间 {datetime.now():%Y-%m-%d %H:%M}。")
            system = ("你是综合数码电商平台的智能客服。必须严格遵守："
                      "1）只依据给定业务数据与参考回复回答，不得编造订单状态、物流轨迹、商品参数、促销活动、金额或时间；"
                      "2）参考回复是已审核的标准答复：必须原样保留其中所有订单号、运单号、退货单号、SKU、金额、状态词、阶段词、限制性说明与关键合规短语，不得删除或改写；"
                      "3）可在不改变事实和合规边界的前提下，把语气写得更自然亲切、句式更流畅（例如先致歉/回应用户情绪）；"
                      "4）信息不足时需要追问，且回复中必须包含问号；"
                      "5）不承诺退款、赔偿或送达时间，不声称已执行取消、修改、退款，不索要或透露验证码、密码、内部成本、供应商或凭据；"
                      "6）投诉先安抚；7）不超过 250 字，输出纯文本，不重复句子，不输出角色前缀。")
            user = "业务数据：\n" + "\n".join(lines) + f"\n\n参考回复（必须保留其中关键信息与合规短语，可自然化改写）：\n{rule_reply}\n\n用户问题：{message}"
            text = llm.chat([{"role": "system", "content": system}, {"role": "user", "content": user}], max_tokens=380)
            return {"ok": True, "text": text}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)[:120]}
