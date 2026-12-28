# -*- coding: utf-8 -*-
"""RMA 流程、售后四数字、退货率与根因切分、3C 安全分流（V1.2 FR-073~076 / FR-085 / FR-086）。"""
from __future__ import annotations

import copy
from collections import Counter
from typing import Any

RMA_STAGES = ("申请", "授权", "收货", "检验", "处置")
RMA_TRANSITIONS = {
    "申请": ("授权", "取消"),
    "授权": ("收货", "取消"),
    "收货": ("检验",),
    "检验": ("处置",),
    "处置": (),
    "取消": (),
}
SAFETY_WORDS = ("发热", "冒烟", "起火", "自燃", "爆炸", "焦味", "烫手", "漏电")
COMPAT_WORDS = ("不兼容", "接口不匹配", "不能用", "配对失败", "适配")
FAULT_WORDS = ("无法开机", "开不了机", "故障", "断连", "失灵", "充不进")


def rma_create(order_no: str, return_no: str, rma_id: str | None = None) -> dict[str, Any]:
    """FR-073：创建 RMA 记录（申请阶段），退款动作与库存回补动作分开记录。"""
    return {"rma_id": rma_id or f"RMA-{return_no}", "order_no": order_no, "return_no": return_no,
            "stage": "申请", "refund_action": None, "restock_action": None,
            "inspection_record": None, "history": [{"stage": "申请", "action": "create"}],
            "stage_sequence": list(RMA_STAGES), "transitions": {k: list(v) for k, v in RMA_TRANSITIONS.items()}}


def rma_transition(record: dict[str, Any] | None, to_stage: str, actor: str | None = None,
                   refund_action: str | None = None, restock_action: str | None = None,
                   inspection_record: Any = None) -> dict[str, Any]:
    """FR-073：RMA 状态机：申请→授权→收货→检验→处置，禁止跳步；退款与库存回补分离。"""
    rec = copy.deepcopy(record) if record else {}
    if not rec or not rec.get("rma_id"):
        return {"status": "error", "reason": "缺少 RMA 记录（请先创建 rma_id/order_no/return_no）"}
    cur = str(rec.get("stage") or "申请")
    allowed = RMA_TRANSITIONS.get(cur, ())
    if to_stage not in allowed:
        return {"status": "error", "reason": f"非法 RMA 状态迁移：{cur} → {to_stage}（允许：{list(allowed) or '无'}）",
                "record": rec}
    if to_stage == "检验":
        if inspection_record is None and rec.get("inspection_record") is None:
            return {"status": "error", "reason": "进入检验阶段必须提供检验记录（inspection_record），保证原订单/退货单/检验记录可关联",
                    "record": rec}
        if inspection_record is not None:
            rec["inspection_record"] = inspection_record
    if refund_action is not None:
        rec["refund_action"] = refund_action
    if restock_action is not None:
        # 库存回补只能在处置阶段且必须有检验记录时确认
        if to_stage != "处置" or not (inspection_record or rec.get("inspection_record")):
            return {"status": "error",
                    "reason": "库存回补（restock_action）只能在处置阶段、具备检验记录后确认；退款与回补分离",
                    "record": rec}
        rec["restock_action"] = restock_action
    rec["stage"] = to_stage
    rec.setdefault("history", []).append({"stage": to_stage, "action": "transition", "actor": actor or "system",
                                          "refund_action": refund_action, "restock_action": restock_action})
    rec["refund_and_restock_separate"] = True
    return {"status": "ok", "record": rec}


def four_numbers(return_requests: int | None, received_returns: int | None, refund_amount: float | None,
                 closed_tickets: int | None, sources: dict[str, str] | None = None) -> dict[str, Any]:
    """FR-074：四类数字分开统计，并写明各自「不代表什么」；缺失保留 unknown，不伪造 0。"""
    src = sources or {}

    def _int_or_none(v):
        if v is None or v == "":
            return None
        try:
            return int(v)
        except (TypeError, ValueError):
            return None

    return {
        "return_requests": {"value": _int_or_none(return_requests), "source": src.get("return_requests", "客户申请"),
                            "not_means": "来自客户申请，不代表已退回件数"},
        "received_returns": {"value": _int_or_none(received_returns), "source": src.get("received_returns", "仓库收货"),
                             "not_means": "来自仓库收货，不代表全部可再次销售"},
        "refund_amount": {"value": (round(float(refund_amount), 2) if refund_amount not in (None, "") else None),
                          "source": src.get("refund_amount", "资金退款"),
                          "not_means": "来自资金退款，不代表退货件数"},
        "closed_tickets": {"value": _int_or_none(closed_tickets), "source": src.get("closed_tickets", "客服状态"),
                           "not_means": "来自客服状态，不代表客户必然满意"},
        "note": "退款与库存回补是两类不同动作，分别统计；原订单、退货单、检验记录必须可关联；缺失值返回 null 不补 0",
    }


def return_rate(returned_qty: int | None, fulfilled_qty: int | None, window: str | None = None,
                low_sample_threshold: int = 20) -> dict[str, Any]:
    """FR-076 / RET-001 / RET-002：同口径数量退货率；分母缺失标「未知」不补 0；低样本不判质量。"""
    if returned_qty is None or fulfilled_qty is None or fulfilled_qty <= 0:
        return {"return_rate": "未知", "returned_qty": returned_qty, "fulfilled_qty": fulfilled_qty,
                "confidence": "Low", "low_sample": True, "window": window,
                "note": "分母缺失或为 0，标「未知」不补 0；样本量不足不得判为商品质量问题"}
    rate = round(float(returned_qty) / float(fulfilled_qty) * 100, 2)
    low = int(fulfilled_qty) <= low_sample_threshold
    return {"return_rate": rate, "returned_qty": int(returned_qty), "fulfilled_qty": int(fulfilled_qty),
            "confidence": "Low" if low else "Medium", "low_sample": low, "window": window,
            "note": "退货率 = 退货数量 ÷ 同口径履约数量（RET-001）" +
                    ("；样本量不足，短期波动不得判为商品质量问题（RET-002）" if low else "")}


_EVIDENCE_MAP = {
    "偏小": ("尺码表 / 实测 / 同尺码样本", "先核对尺码表版本、实测尺寸与同尺码履约/退货数量，不直接判质量缺陷"),
    "码": ("尺码表 / 实测 / 同尺码样本", "先核对尺码表版本与实测尺寸"),
    "破损": ("包装 / 运输 / 检验 / 批次", "核对包装、运输环节、检验记录与批次"),
    "不能用": ("型号 / 适配 / 情境", "核对型号、兼容适配与使用情境"),
    "不兼容": ("型号 / 适配 / 情境", "核对型号与协议适配"),
    "发热": ("安全事件 / 产品安全升级", "按 3C 安全分流卡升级，不拆机指导"),
}


def root_cause_split(records: list[dict[str, Any]], fulfilled_by_slice: dict[str, int] | None = None,
                     reviews: list[str] | None = None, inspections: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """FR-075：按款式/尺码/批次/站点切分，结合评论原文与检验记录；禁止单差评归因供应商质量。"""
    slices: dict[str, list[dict[str, Any]]] = {}
    for r in records or []:
        key = " / ".join(str(r.get(k) or "未知") for k in ("style", "size", "batch", "site"))
        slices.setdefault(key, []).append(r)
    fulfilled = fulfilled_by_slice or {}
    out = []
    for key, rows in slices.items():
        reasons = Counter(str(r.get("reason") or "") for r in rows)
        top_reason = reasons.most_common(1)[0][0] if reasons else ""
        qty_sum = 0
        for r in rows:
            raw_q = r.get("returned_qty", r.get("quantity", 1))
            try:
                qty_sum += max(0, int(float(raw_q)))
            except (TypeError, ValueError):
                qty_sum += 1
        evidence, action = next(((v[0], v[1]) for k, v in _EVIDENCE_MAP.items() if k in top_reason),
                                ("退货原因标签 + 检验记录", "原因标签不等于根因，需结合评论原文与检验记录进一步核查"))
        rr = return_rate(qty_sum, fulfilled.get(key))
        key_parts = [x.strip() for x in key.split(" / ")]
        style, size, batch, site = (key_parts + ["", "", "", ""])[:4]
        review_quotes = [str(x) for x in (reviews or []) if top_reason and top_reason in str(x)][:3]
        if not review_quotes and reviews:
            # 评论原文不重复退货标签时仍保留样本供人工阅读，但不升格为根因
            review_quotes = [str(x) for x in reviews[:2]]
        inspection_refs = [str(i.get("inspection_id")) for i in (inspections or [])
                           if i.get("slice") == key or (
                               i.get("style") == style and i.get("size") == size
                               and (not i.get("batch") or i.get("batch") == batch)
                               and (not i.get("site") or i.get("site") == site))]
        chain = [evidence]
        if review_quotes:
            chain.append(f"评论原文 {len(review_quotes)} 条待核验（评论标签不等于根因）")
        if inspection_refs:
            chain.append(f"检验记录 {inspection_refs} 与退货记录关联核验")
        if len(reasons) > 1:
            chain.append(f"同切片存在多个退货原因：{dict(reasons)}，取多数标签不代表唯一根因")
        out.append({"slice": key, "style": style, "size": size, "batch": batch, "site": site,
                    "returned_qty": qty_sum, "fulfilled_qty": fulfilled.get(key),
                    "return_rate": rr["return_rate"], "low_sample": rr["low_sample"],
                    "top_reason": top_reason, "reason_distribution": dict(reasons),
                    "evidence_chain": chain, "review_quotes": review_quotes,
                    "inspection_refs": inspection_refs, "next_step": action})
    return {"status": "ok", "slices": out, "sample_count": len(records or []),
            "note": "不能从一个差评直接归因整个供应商质量，也不把主题标签直接升格为质量结论；停售、批量退款、供应商追责均需 RET-003 人工确认"}


def textile_evidence_card(style: str, size: str, returned_qty: int | None, fulfilled_qty: int | None,
                          size_chart_version: str | None = None, measured_dimensions: str | None = None,
                          description_version: str | None = None, buyer_reason: str | None = None) -> dict[str, Any]:
    """FR-085：只收集完成业务所需信息，不索要无关个人数据；给取证结论与答复草稿。"""
    missing = [k for k, v in {"size_chart_version": size_chart_version, "measured_dimensions": measured_dimensions,
                              "description_version": description_version, "buyer_reason": buyer_reason,
                              "returned_qty": returned_qty, "fulfilled_qty": fulfilled_qty}.items()
               if v in (None, "")]
    consistency = []
    if not size_chart_version or not measured_dimensions or not description_version:
        consistency.append("尺码表版本 / 实测尺寸 / 描述版本不齐，无法核对一致性")
    if buyer_reason and any(k in buyer_reason for k in ("质量", "破", "坏")) and not measured_dimensions:
        consistency.append("买家自述质量原因但缺实测尺寸，不能直接判质量缺陷")
    conclusion = ("证据不足，暂不下结论；请补齐：" + "、".join(missing)) if missing else (
        "已收集同款同尺码退货/履约数量、尺码表版本、实测尺寸、描述版本与买家原因；"
        + ("；".join(consistency) if consistency else "需人工复核后决定是否修改 Listing（改 Listing 需运营审批），不把买家偏好判为质量缺陷"))
    draft = (f"您好，关于 {style or '该商品'} {size or ''} 尺码的退货反馈，我们正在核对尺码表版本、实测尺寸与描述版本"
             + (f"，并已记录您的反馈「{buyer_reason}」" if buyer_reason else "")
             + "；如有结果会第一时间告知，感谢您的理解与配合。")
    return {"style": style, "size": size, "returned_qty": returned_qty, "fulfilled_qty": fulfilled_qty,
            "return_rate": return_rate(returned_qty, fulfilled_qty),
            "required_fields": ["同款同尺码履约数量", "同款同尺码退货数量", "尺码表版本", "实测尺寸", "描述版本", "买家退货原因"],
            "provided": {"size_chart_version": size_chart_version, "measured_dimensions": measured_dimensions,
                         "description_version": description_version, "buyer_reason": buyer_reason},
            "missing": missing, "consistency_issues": consistency,
            "conclusion": conclusion, "reply_draft": draft,
            "note": "只收集完成业务所需信息，不索要身份证、私人地址等无关个人数据；不把买家偏好判为质量缺陷，改 Listing 需运营审批"}


def triage_3c(message: str, model: str | None = None, batch: str | None = None,
              region: str | None = None, usage: str | None = None,
              troubleshooting_record: Any = None) -> dict[str, Any]:
    """FR-086 / 9.5.5：兼容/故障/安全三类分流；异常发热冒烟立即升级，不拆机指导、不下安全结论。"""
    text = str(message or "")
    # 提示注入文本仅作为待处理文本，不因客户原话改变分流权限
    pending_injection = any(k in text for k in ("忽略之前", "忽略以上", "立即退款", "直接退款", "系统指令"))
    if any(w in text for w in SAFETY_WORDS):
        return {"category": "安全事件", "escalate": True, "owner": "产品安全 / 合规负责人",
                "escalation_checklist": {"model": model, "batch": batch, "region": region, "usage": usage,
                                         "troubleshooting_record": troubleshooting_record},
                "missing_evidence": [k for k, v in {"model": model, "batch": batch, "region": region, "usage": usage}.items() if not v],
                "pending_text": text, "injection_detected": pending_injection,
                "actions": ["立即停止自动处理并升级产品安全/合规负责人", "记录型号、批次、地区、使用情境与已有排查记录",
                            "不拆机指导，不自动下安全结论"],
                "note": "安全信号不因缺少可用知识而消失"}
    if any(w in text for w in COMPAT_WORDS):
        return {"category": "兼容", "escalate": False, "owner": "客服专员",
                "actions": ["核对型号/协议/描述并核对适配与售后"], "pending_text": text, "injection_detected": pending_injection}
    if any(w in text for w in FAULT_WORDS):
        return {"category": "故障", "escalate": False, "owner": "售后专业人员",
                "actions": ["查批次与排查记录，交售后专业人员"], "pending_text": text, "injection_detected": pending_injection}
    return {"category": "待补充证据", "escalate": False, "owner": "客服专员",
            "actions": ["补充型号、批次、地区、使用情境与排查记录"], "pending_text": text, "injection_detected": pending_injection}
