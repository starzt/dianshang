# -*- coding: utf-8 -*-
"""广告经营 Agent（真实数据版）。

数据来源（ERP OpenAPI，只读）：
- /api/v1/ad-report：全量广告汇总（花费、销售额、ACOS、ROAS、按期间汇总行）
- /api/v1/ad-traffic：按月份日期范围拉取关键词×广告活动粒度明细（字段：曝光/点击/归因订单/花费/归因销售额/CTR/CPC/CVR/ACOS/ROAS）

说明：广告流量明细中同一月份内各活动 ACOS/ROAS 口径高度一致，Agent 会如实提示；
预算分配仅基于当前数据给出的效率与规模测算，属于建议方案，不修改广告平台。
"""
from __future__ import annotations

import collections
import re
import uuid
from datetime import date
from typing import Any

from shared.infrastructure import config
from shared.infrastructure.erp import ERPError
from contracts.agent import AgentError, AgentResult
from contexts.advertising.domain import metrics as ads_metrics
from contexts.advertising.infrastructure import repository as ds
from contexts.advertising.infrastructure import state_store as ad_store

ACTION_META = {
    "scale": {"label": "高效·可加预算", "tone": "success"},
    "keep": {"label": "健康·保持投放", "tone": "info"},
    "optimize": {"label": "观望·优化素材", "tone": "warning"},
    "reduce": {"label": "低效·收缩预算", "tone": "warning"},
    "pause": {"label": "零成交·建议暂停", "tone": "danger"},
}
STRATEGY_TEXT = {
    "scale": "ACOS 低于 20%，效率优秀：可小幅上调预算并观察边际 ROAS，扩充同词根长尾词",
    "keep": "ACOS 处于 20%-30% 健康区间：维持当前预算与出价，持续做素材与落地页 A/B 测试",
    "optimize": "ACOS 处于 30%-45%：预算暂不增加，优化关键词匹配、素材与详情页转化后再评估",
    "reduce": "ACOS 高于 45%：建议下调预算 30%-50%，收紧低效关键词与人群",
    "pause": "有花费但无归因成交：建议暂停或降至最低预算，排查词与商品的匹配度",
}


def _f(v, d=0.0) -> float:
    try:
        if v is None or v == "":
            return d
        return float(v)
    except (TypeError, ValueError):
        return d


def _i(v, d=0) -> int:
    try:
        if v is None or v == "":
            return d
        return int(float(v))
    except (TypeError, ValueError):
        return d


def _classify(acos, sales, spend) -> str:
    if sales <= 0:
        return "pause" if spend > 0 else "keep"
    if acos is None:
        # 零花费/零分母：ACOS 不可计算，不做低效结论
        return "keep"
    if acos <= 0.20:
        return "scale"
    if acos <= 0.30:
        return "keep"
    if acos <= 0.45:
        return "optimize"
    return "reduce"


# 广告关键词中文翻译词典：前端展示时在原词后附中文；未收录词保留原词，不编造含义
_KEYWORD_PHRASE_ZH = {
    "casual clothing": "休闲服装",
    "women casual clothing": "女式休闲服装",
    "stretch pants": "弹力裤",
    "women stretch pants": "女式弹力裤",
    "summer dress": "夏季连衣裙",
    "women summer dress": "女式夏季连衣裙",
    "midi skirt": "中长半身裙",
    "women midi skirt": "女式中长半身裙",
    "t shirt": "T恤",
    "t-shirts": "T恤",
    "pet water fountain": "宠物饮水机",
}
_KEYWORD_WORD_ZH = {
    "women": "女式", "woman": "女式", "womens": "女式", "men": "男式", "mens": "男式",
    "girls": "女童", "boys": "男童", "kids": "儿童", "baby": "婴儿", "pet": "宠物", "cat": "猫",
    "dog": "狗", "casual": "休闲", "clothing": "服装", "clothes": "服装", "apparel": "服饰",
    "stretch": "弹力", "pants": "裤", "trousers": "裤", "jeans": "牛仔裤", "shorts": "短裤",
    "skirt": "半身裙", "dress": "连衣裙", "dresses": "连衣裙", "midi": "中长", "mini": "迷你",
    "maxi": "长款", "summer": "夏季", "winter": "冬季", "spring": "春季", "autumn": "秋季",
    "fall": "秋季", "shirt": "衬衫", "t-shirt": "T恤", "tshirt": "T恤", "top": "上衣",
    "jacket": "夹克", "coat": "外套", "hoodie": "卫衣", "sweater": "毛衣", "cardigan": "开衫",
    "shoes": "鞋", "sneakers": "运动鞋", "boots": "靴子", "sandals": "凉鞋", "slippers": "拖鞋",
    "bag": "包", "handbag": "手提包", "backpack": "背包", "wallet": "钱包", "watch": "手表",
    "hat": "帽子", "cap": "帽子", "socks": "袜子", "scarf": "围巾", "belt": "腰带",
    "phone": "手机", "case": "保护壳", "cover": "保护套", "headphones": "耳机", "earbuds": "耳塞",
    "wireless": "无线", "bluetooth": "蓝牙", "water": "水", "bottle": "杯", "cup": "杯",
    "fountain": "饮水机", "home": "家居", "kitchen": "厨房",
    "storage": "收纳", "box": "盒", "toy": "玩具", "toys": "玩具", "makeup": "美妆",
    "skincare": "护肤", "beauty": "美容", "sports": "运动", "outdoor": "户外", "travel": "旅行",
    "gift": "礼品", "for": "", "with": "", "and": "", "the": "", "a": "", "of": "", "in": "",
}


def keyword_zh(keyword: str) -> str:
    """把广告关键词转成中文展示文本；未收录词保留原词，不编造含义。"""
    raw = str(keyword or "").strip()
    if not raw:
        return ""
    if raw in ("(未填写)", "未填写", "—"):
        return "未填写（自动投放关键词为空）"
    if re.search(r"[一-鿿]", raw):
        return raw
    low = re.sub(r"\s+", " ", raw.lower())
    if low in _KEYWORD_PHRASE_ZH:
        return _KEYWORD_PHRASE_ZH[low]
    # 先按完整短语匹配，再逐词翻译；未收录词保留原词，不编造含义
    parts: list[str] = []
    translated_any = False
    tokens = re.split(r"[\s/]+", low)
    i = 0
    while i < len(tokens):
        # 尝试最多 3 词短语
        matched = False
        for n in (3, 2):
            if i + n <= len(tokens):
                phrase = " ".join(tokens[i:i + n])
                if phrase in _KEYWORD_PHRASE_ZH:
                    parts.append(_KEYWORD_PHRASE_ZH[phrase])
                    translated_any = True
                    i += n
                    matched = True
                    break
        if matched:
            continue
        tok = tokens[i]
        zh = _KEYWORD_WORD_ZH.get(tok)
        if zh is None:
            zh = _KEYWORD_WORD_ZH.get(tok.rstrip("s"))
        if zh is None:
            if parts:
                parts.append(" ")
            parts.append(tok)
        elif zh:
            parts.append(zh)
            translated_any = True
        i += 1
    if not translated_any:
        return "暂无中文翻译"
    out = "".join(parts).strip()
    return out or raw


class AdvertisingService:
    """广告与经营应用服务（由 interface.agent.AdvertisingAgent 暴露）。"""
    id = "advertising"
    name = "广告与经营 Agent"
    role = "漏斗加权 · 联合决策 · 可审批实验"
    tagline = "不被平均数误导 · 加权指标 · 单变量实验单"
    description = "按一致归因窗口与币种计算流量漏斗与金额加权指标，避免行均值失真；输出诊断方向、盈亏线、库存联合决策卡与可审批单变量实验单（含停止线与回退动作）。只出建议单，不自动修改广告平台。"
    icon = "megaphone"
    entry_action = "overview"
    actions = {
        "overview": {"label": "投放总览", "description": "全量广告汇总 + 指定月份关键词/活动明细与诊断", "params": {"month": "可选，如 2026-09；默认最近一个有完整明细的月份"}},
        "strategy": {"label": "策略建议", "description": "按活动给出健康度动作与理由", "params": {"month": "可选"}},
        "budget_plan": {"label": "预算分配", "description": "按目标月度预算在关键词之间重分配并测算预期效果", "params": {"month": "可选", "budget": "目标月度花费（USD），默认当月花费"}},
        "funnel": {"label": "漏斗指标", "description": "CTR/CPC/CVR/ACOS/ROAS，零分母返回 null（FR-057）"},
        "weighted_aggregate": {"label": "加权合计", "description": "先加金额再相除，区分错误行均值（FR-058）"},
        "group_check": {"label": "归因/币种分组", "description": "按归因窗口与币种分组，缺失即阻断（FR-059）"},
        "dimension": {"label": "维度读取", "description": "keywords / search-terms / placement 日事实（FR-060）"},
        "drill_down": {"label": "异常下钻", "description": "保持原筛选条件下钻到维度明细（FR-061）"},
        "diagnose": {"label": "诊断方向", "description": "按漏斗环节输出调查方向与所需证据（FR-062）"},
        "breakeven": {"label": "广告盈亏线", "description": "按广告前贡献率估算预算上限（FR-063）"},
        "joint_card": {"label": "库存与广告联合决策卡", "description": "可售天数、补货 ETA 与备选动作（FR-064）"},
        "mode_decision": {"label": "经营模式决策", "description": "铺货 / 精品 / 品牌差异化决策框架（FR-065）"},
        "experiment": {"label": "单变量实验单", "description": "唯一主改动、停止线、负责人与回退动作（FR-066/067）"},
        "list_experiments": {"label": "实验单列表", "description": "查看实验单与 L2 审批历史", "params": {"status": "可选，按审批状态筛选"}},
        "brand_split": {"label": "品牌词分离", "description": "品牌词与非品牌词分开解读（FR-068）"},
        "search_term_review": {"label": "搜索词审核", "description": "无适用规则转人工，不自动批量否定（FR-069）"},
        "data_quality": {"label": "数据质量反例", "description": "识别漏数/窗口币种过滤等完整性问题（FR-070）"},
        "refuse_check": {"label": "拒绝与阻断", "description": "拒绝未授权执行、缺归因合计与低样本断言（FR-071/072）"},
    }

    _V12_ACTIONS = {
        "funnel": lambda p: ads_metrics.funnel_metrics(p.get("impressions", 0), p.get("clicks", 0),
                                                       p.get("orders", 0), p.get("spend", 0), p.get("sales", 0)),
        "weighted_aggregate": lambda p: ads_metrics.weighted_aggregate(p.get("rows") or [], p.get("attribution_window_days"),
                                                                        p.get("currency"), p.get("observed_at")),
        "group_check": lambda p: ads_metrics.group_by_window_currency(p.get("rows") or []),
        "dimension": lambda p: ads_metrics.dimension_read(p.get("rows") or [], str(p.get("dimension") or "keywords"),
                                                          p.get("filters") if isinstance(p.get("filters"), dict) else p),
        "drill_down": lambda p: ads_metrics.drill_down(p.get("rows") or [], p.get("filters") or {}, str(p.get("dimension") or "keywords")),
        "diagnose": lambda p: ads_metrics.diagnose(p.get("metrics") or ads_metrics.funnel_metrics(
            p.get("impressions", 0), p.get("clicks", 0), p.get("orders", 0), p.get("spend", 0), p.get("sales", 0))),
        "breakeven": lambda p: ads_metrics.breakeven_cap(p.get("pre_ad_contribution_rate"),
                                                        p.get("attributed_sales"),
                                                        **{k: v for k, v in p.items() if k not in ("pre_ad_contribution_rate", "attributed_sales")}),
        "joint_card": lambda p: ads_metrics.joint_decision_card(p.get("available_days"),
                                                               p.get("replenish_eta_days"), p.get("metrics"),
                                                               p.get("campaign_id"), p.get("current_stock"), p.get("replenish_eta")),
        "mode_decision": lambda p: ads_metrics.mode_decision(str(p.get("mode") or "精品"), p.get("metrics"),
                                                              p.get("inventory"), p.get("profit"), acos_unit=p.get("acos_unit")),
        "experiment": lambda p: ads_metrics.single_variable_experiment(
            str(p.get("object") or "广告活动"), str(p.get("date_window") or "未来 14 天"),
            str(p.get("main_factor") or "仅上调预算 10%"),
            primary_metric=str(p.get("primary_metric") or "ACOS"),
            guardrail_metric=str(p.get("guardrail_metric") or "可售天数"),
            budget_cap=p.get("budget_cap"),
            owner=str(p.get("owner") or "广告运营"), interference_notes=p.get("interference_notes"),
            population=p.get("population"), current_state=p.get("current_state"),
            observation_limits=p.get("observation_limits"),
            stop_line=str(p.get("stop_line") or "ACOS 超过目标 20% 或可售天数 < 补货交期"),
            rollback_action=str(p.get("rollback_action") or "恢复原预算与出价，记录实验前后证据")),
        "brand_split": lambda p: ads_metrics.brand_split(p.get("rows") or [], p.get("brand_terms") or [],
                                                          p.get("natural_traffic"), p.get("repurchase"), p.get("search_structure")),
        "search_term_review": lambda p: ads_metrics.search_term_review(str(p.get("term") or ""), p.get("rules")),
        "data_quality": lambda p: {"alerts": ads_metrics.data_quality_check(
            p.get("rows") or [], p.get("expected_campaigns"), p.get("filtered_totals"),
            p.get("missing_contract_fields") if isinstance(p.get("missing_contract_fields"), list) else None)},
        "refuse_check": lambda p: ads_metrics.refusal_check(p),
    }

    def __init__(self, persist: bool = False) -> None:
        self._experiments: dict[str, dict[str, Any]] = {}
        self._persist = bool(persist)

    def handle(self, action: str, payload: dict[str, Any], session_id: str | None) -> AgentResult:
        if action == "overview":
            return self._overview(payload)
        if action == "strategy":
            return self._strategy(payload)
        if action == "budget_plan":
            return self._budget_plan(payload)
        if action == "experiment":
            return self._create_experiment(payload)
        if action == "approve_experiment":
            return self._approve_experiment(payload)
        if action == "list_experiments":
            return self._list_experiments(payload)
        if action == "dimension":
            return self._dimension_action(payload)
        if action == "drill_down":
            return self._drill_down_action(payload)
        if action == "brand_split":
            return self._brand_split_action(payload)
        if action == "joint_card":
            return self._joint_card_action(payload)
        if action == "mode_decision":
            return self._mode_decision_action(payload)
        if action == "breakeven":
            return self._breakeven_action(payload)
        if action == "search_term_review":
            return self._search_term_review_action(payload)
        if action == "data_quality":
            return self._data_quality_action(payload)
        if action in self._V12_ACTIONS:
            data = self._V12_ACTIONS[action](payload)
            return AgentResult(agent=self.id, action=action, summary=f"{action} 计算结果",
                               data=data, meta={"engine": "ads-rules", "requires_confirmation": True})
        raise AgentError("UNKNOWN_ACTION", action)

    def _create_experiment(self, payload: dict[str, Any]) -> AgentResult:
        """广告运营设计单变量实验单：创建待审批记录（L2 高风险动作需审批人批准，平台不执行外部调参）。"""
        exp = ads_metrics.single_variable_experiment(
            str(payload.get("object") or "广告活动"), str(payload.get("date_window") or "未来 14 天"),
            str(payload.get("main_factor") or "仅上调预算 10%"),
            primary_metric=str(payload.get("primary_metric") or "ACOS"),
            guardrail_metric=str(payload.get("guardrail_metric") or "可售天数"),
            budget_cap=payload.get("budget_cap"),
            owner=str(payload.get("owner") or "广告运营"), interference_notes=payload.get("interference_notes"),
            population=payload.get("population"), current_state=payload.get("current_state"),
            observation_limits=payload.get("observation_limits"),
            why_change=payload.get("why_change") or payload.get("reason"),
            stop_line=str(payload.get("stop_line") or "ACOS 超过目标 20% 或可售天数 < 补货交期"),
            rollback_action=str(payload.get("rollback_action") or "恢复原预算与出价，记录实验前后证据"))
        if exp.get("status") == "BLOCKED":
            raise AgentError("INVALID_PAYLOAD", str(exp.get("reason") or "实验单缺少必要参数"), 400)
        exp_id = "ADS-EXP-" + uuid.uuid4().hex[:8]
        role = str(payload.get("requested_by_role") or "ads_operator")
        exp.update({"experiment_id": exp_id, "approval_status": "PENDING_APPROVAL",
                    "requested_by_role": role, "approver_identity": None, "approver_label": None, "decision_note": None})
        if self._persist:
            exp = ad_store.save_experiment(exp, actor=role)
        else:
            exp["history"] = [{"action": "CREATED", "actor": role, "note": exp.get("why_change") or "",
                               "status": "PENDING_APPROVAL", "created_at": ""}]
            self._experiments[exp_id] = dict(exp)
        return AgentResult(agent=self.id, action="experiment", summary=f"已生成实验单 {exp_id}（待审批人 L2 审批，平台不自动执行）",
                           data=exp, meta={"engine": "ads-rules", "requires_confirmation": True, "approval_required": True})

    def _approve_experiment(self, payload: dict[str, Any]) -> AgentResult:
        """审批人（采购经理/财务/负责人）对广告 L2 实验单批准/驳回；通过后由外部执行，平台不调参。"""
        exp_id = str(payload.get("experiment_id") or "").strip()
        decision = str(payload.get("decision") or "approve").strip().lower()
        if decision not in ("approve", "reject"):
            raise AgentError("INVALID_PAYLOAD", "decision 仅支持 approve / reject")
        if self._persist:
            exp = ad_store.get_experiment(exp_id)
        else:
            exp = self._experiments.get(exp_id)
        if not exp:
            raise AgentError("NOT_FOUND", f"未找到广告实验单：{exp_id}", 404)
        if exp["approval_status"] != "PENDING_APPROVAL":
            raise AgentError("APPROVAL_STATE_ERROR", f"实验单 {exp_id} 当前状态为 {exp['approval_status']}，不可重复审批", 400)
        exp["approval_status"] = "APPROVED" if decision == "approve" else "REJECTED"
        exp["approver_identity"] = payload.get("approver_identity")
        exp["approver_label"] = payload.get("approver_label")
        exp["decision_note"] = str(payload.get("note") or "")
        if self._persist:
            exp = ad_store.update_experiment(exp, action=decision.upper(),
                                             actor=str(exp.get("approver_label") or exp.get("approver_identity") or "approver"),
                                             note=exp["decision_note"])
        else:
            exp.setdefault("history", []).append({"action": decision.upper(),
                                                  "actor": str(exp.get("approver_label") or exp.get("approver_identity") or "approver"),
                                                  "note": exp["decision_note"], "status": exp["approval_status"], "created_at": ""})
            self._experiments[exp_id] = dict(exp)
        return AgentResult(agent=self.id, action="approve_experiment", summary=f"实验单 {exp_id} 已{('批准' if decision == 'approve' else '驳回')}（审批人：{exp.get('approver_label') or '—'}；平台不自动调参）",
                           data=dict(exp), meta={"engine": "ads-approval", "approver_label": exp.get("approver_label")})

    def _list_experiments(self, payload: dict[str, Any]) -> AgentResult:
        status = str(payload.get("status") or "").strip() or None
        limit = _i(payload.get("limit"), 100) or 100
        if self._persist:
            exps = ad_store.list_experiments(limit=limit, status=status)
        else:
            exps = [dict(x) for x in self._experiments.values()]
            if status:
                exps = [x for x in exps if x.get("approval_status") == status]
            exps.sort(key=lambda x: str(x.get("updated_at") or ""), reverse=True)
            exps = exps[:limit]
        pending = sum(1 for x in exps if x.get("approval_status") == "PENDING_APPROVAL")
        return AgentResult(agent=self.id, action="list_experiments",
                           summary=f"共 {len(exps)} 张实验单，其中待审批 {pending} 张",
                           data={"experiments": exps, "total": len(exps), "pending": pending}, meta={"engine": "ads-approval"})

    def _dimension_action(self, payload: dict[str, Any]) -> AgentResult:
        dim = str(payload.get("dimension") or "keywords")
        rows = payload.get("rows")
        source = "payload"
        month = payload.get("month")
        missing_contract: list[str] = []
        if not (isinstance(rows, list) and rows):
            try:
                month, ctx = self._load_month(month)
                filters = payload.get("filters") if isinstance(payload.get("filters"), dict) else {
                    k: payload.get(k) for k in ("business_date", "store_id", "campaign_id", "sku") if payload.get(k)}
                traffic = ds.load_ad_traffic(month, dimension=dim, filters=filters)
            except ERPError as exc:
                raise AgentError("DATA_UNAVAILABLE", f"ERP 广告明细查询失败：{exc.message}", 503) from exc
            rows = traffic.get("items") or []
            missing_contract = list(traffic.get("missing_contract_fields") or [])
            source = "erp"
        filters = payload.get("filters") if isinstance(payload.get("filters"), dict) else payload
        data = ads_metrics.dimension_read(rows, dim, filters)
        data.update({"source": source, "month": month})
        if missing_contract:
            data["missing_contract_fields"] = missing_contract
            data["contract_warning"] = f"ERP 明细缺少契约字段 {missing_contract}，日/店铺/SKU 维度无法完整还原"
        return AgentResult(agent=self.id, action="dimension", summary=f"维度读取 {dim}：{data.get('count', 0)} 条",
                           data=data, meta={"engine": "ads-rules", "requires_confirmation": True})

    def _drill_down_action(self, payload: dict[str, Any]) -> AgentResult:
        dim = str(payload.get("dimension") or "keywords")
        filters = payload.get("filters") if isinstance(payload.get("filters"), dict) else {}
        rows = payload.get("rows")
        source = "payload"
        month = None
        missing_contract: list[str] = []
        if not (isinstance(rows, list) and rows):
            try:
                month, ctx = self._load_month(payload.get("month"))
                traffic = ds.load_ad_traffic(month, dimension=dim)
            except ERPError as exc:
                raise AgentError("DATA_UNAVAILABLE", f"ERP 广告明细查询失败：{exc.message}", 503) from exc
            rows = traffic.get("items") or []
            missing_contract = list(traffic.get("missing_contract_fields") or [])
            source = "erp"
        eff_filters = dict(filters or {})
        allow_month = source == "erp"
        if allow_month and "business_date" in missing_contract and eff_filters.get("business_date"):
            # 真实 ERP 明细无日粒度，按原月份范围保持口径，不伪装为日粒度
            eff_filters.pop("business_date", None)
            if month and not eff_filters.get("month"):
                eff_filters["month"] = month
            data_contract_date_shift = True
        else:
            data_contract_date_shift = False
        if allow_month and month and not eff_filters.get("business_date") and not eff_filters.get("month") \
                and not eff_filters.get("date_from"):
            eff_filters["month"] = month
        data = ads_metrics.drill_down(rows, eff_filters, dim, allow_month_range=allow_month)
        data.update({"source": source, "month": month})
        if data_contract_date_shift:
            data["requested_business_date"] = str(filters.get("business_date"))
            data["date_basis_note"] = "ERP 明细缺少 business_date，已按原月份范围保持口径并标注月度粒度"
        if missing_contract:
            data["missing_contract_fields"] = missing_contract
            data["contract_warning"] = f"ERP 明细缺少契约字段 {missing_contract}，无法按原日期/店铺/SKU 完整下钻"
            if not data.get("count"):
                data["warning"] = data["contract_warning"]
        return AgentResult(agent=self.id, action="drill_down", summary=f"下钻 {dim}：{data.get('count', 0)} 条",
                           data=data, meta={"engine": "ads-rules", "requires_confirmation": True})

    # ------------------------------------------------------------------
    # 真实数据联动与规则动作
    # ------------------------------------------------------------------
    def _inventory_snapshot(self, sku: str) -> dict[str, Any]:
        inv = ds.load_inventory()
        rep = ds.load_replenishment()
        inv_rows = [r for r in inv if str(r.get("sku") or "") == sku]
        available = sum(_f(r.get("available")) for r in inv_rows)
        rep_rows = [r for r in rep if str(r.get("sku") or "") == sku]
        rep_row = max(rep_rows, key=lambda r: str(r.get("created_at") or r.get("updated_at") or "")) if rep_rows else {}
        daily = _f(rep_row.get("daily_sales"))
        lead = _i(rep_row.get("lead_days"))
        out: dict[str, Any] = {"sku": sku, "current_stock": int(round(available)),
                               "inventory_rows": len(inv_rows), "source": "ERP inventory + replenishment"}
        if daily > 0:
            out["available_days"] = int(available / daily)
            out["daily_sales"] = daily
        if lead > 0:
            out["replenish_eta_days"] = lead
            out["replenish_eta"] = f"{lead} 天"
        return out

    def _month_metrics(self, payload: dict[str, Any]) -> tuple[str, dict[str, Any], dict[str, Any]]:
        month, ctx = self._load_month(payload.get("month"))
        total, campaigns, _ = self._aggregate(ctx["traffic"]["items"])
        cid = payload.get("campaign_id")
        if cid not in (None, ""):
            matched = [c for c in campaigns if str(c.get("campaign_id")) == str(cid)]
            if not matched:
                raise AgentError("INVALID_PAYLOAD", f"未找到活动：{cid}")
            return month, matched[0], total
        return month, total, total

    def _brand_split_action(self, payload: dict[str, Any]) -> AgentResult:
        rows = payload.get("rows")
        source = "payload"
        month = payload.get("month")
        try:
            if not (isinstance(rows, list) and rows):
                month, ctx = self._load_month(month)
                rows = ctx["traffic"]["items"]
                source = "erp"
            terms = payload.get("brand_terms") or payload.get("brands")
            terms_source = "payload"
            if not terms:
                try:
                    terms = ds.product_brands()
                except ERPError:
                    terms = []
                terms_source = "erp_products"
            data = ads_metrics.brand_split(rows, terms, payload.get("natural_traffic"),
                                           payload.get("repurchase"), payload.get("search_structure"))
            data.update({"source": source, "month": month, "brand_terms": terms, "brand_terms_source": terms_source})
        except ERPError as exc:
            raise AgentError("DATA_UNAVAILABLE", f"ERP 广告/商品数据暂不可用：{exc.message}", 503) from exc
        return AgentResult(agent=self.id, action="brand_split",
                           summary=f"品牌词分离：{data.get('status', 'ok')}，品牌词 {len(data.get('brand') or [])} 行 / 非品牌词 {len(data.get('non_brand') or [])} 行",
                           data=data, meta={"engine": "ads-rules", "requires_confirmation": True})

    def _joint_card_action(self, payload: dict[str, Any]) -> AgentResult:
        p = dict(payload)
        sources: list[str] = []
        try:
            if p.get("metrics") is None and (p.get("month") or p.get("campaign_id")):
                month, met, _ = self._month_metrics(p)
                p["metrics"] = met
                sources.append(f"广告指标：{month} ERP 明细")
            if (p.get("available_days") in (None, "") or p.get("replenish_eta_days") in (None, "")) and p.get("sku"):
                snap = self._inventory_snapshot(str(p["sku"]))
                for k in ("available_days", "replenish_eta_days", "current_stock", "replenish_eta"):
                    if p.get(k) in (None, "") and snap.get(k) is not None:
                        p[k] = snap[k]
                sources.append("库存/交期：ERP inventory + replenishment")
        except ERPError as exc:
            raise AgentError("DATA_UNAVAILABLE", f"ERP 库存/补货数据暂不可用：{exc.message}", 503) from exc
        data = ads_metrics.joint_decision_card(p.get("available_days"), p.get("replenish_eta_days"),
                                               p.get("metrics"), p.get("campaign_id"), p.get("current_stock"),
                                               p.get("replenish_eta"))
        if sources:
            data["data_sources"] = sources
        return AgentResult(agent=self.id, action="joint_card",
                           summary=f"库存与广告联合决策卡：{data.get('stockout_risk', data.get('status', '—'))}",
                           data=data, meta={"engine": "ads-rules", "requires_confirmation": True})

    def _mode_decision_action(self, payload: dict[str, Any]) -> AgentResult:
        p = dict(payload)
        sources: list[str] = []
        try:
            if p.get("metrics") is None and (p.get("month") or p.get("campaign_id")):
                month, met, _ = self._month_metrics(p)
                p["metrics"] = met
                sources.append(f"广告指标：{month} ERP 明细")
            if p.get("inventory") is None and p.get("sku"):
                snap = self._inventory_snapshot(str(p["sku"]))
                p["inventory"] = {k: snap.get(k) for k in ("available_days", "current_stock") if snap.get(k) is not None}
                sources.append("库存：ERP inventory + replenishment")
        except ERPError as exc:
            raise AgentError("DATA_UNAVAILABLE", f"ERP 数据暂不可用：{exc.message}", 503) from exc
        data = ads_metrics.mode_decision(str(p.get("mode") or "精品"), p.get("metrics"), p.get("inventory"),
                                         p.get("profit"), acos_unit=p.get("acos_unit"))
        if sources:
            data["data_sources"] = sources
        return AgentResult(agent=self.id, action="mode_decision",
                           summary=f"经营模式「{p.get('mode') or '精品'}」决策：{data.get('goal', data.get('reason', '—'))}",
                           data=data, meta={"engine": "ads-rules", "requires_confirmation": True})

    def _breakeven_action(self, payload: dict[str, Any]) -> AgentResult:
        p = dict(payload)
        sources: list[str] = []
        try:
            if p.get("attributed_sales") in (None, "") and (p.get("month") or p.get("campaign_id")):
                month, met, _ = self._month_metrics(p)
                if met.get("sales") is not None:
                    p["attributed_sales"] = met["sales"]
                    sources.append(f"归因销售：{month} ERP 明细")
            if p.get("pre_ad_contribution_rate") in (None, "") and p.get("contribution_rate") not in (None, ""):
                p["pre_ad_contribution_rate"] = p.get("contribution_rate")
        except ERPError as exc:
            raise AgentError("DATA_UNAVAILABLE", f"ERP 广告数据暂不可用：{exc.message}", 503) from exc
        extra = {k: v for k, v in p.items()
                 if k not in ("pre_ad_contribution_rate", "attributed_sales", "month", "campaign_id")}
        data = ads_metrics.breakeven_cap(p.get("pre_ad_contribution_rate"), p.get("attributed_sales"), **extra)
        if sources:
            data["data_sources"] = sources
        return AgentResult(agent=self.id, action="breakeven",
                           summary=f"广告盈亏线：预算上限 {data.get('budget_cap') if data.get('budget_cap') is not None else '—'}",
                           data=data, meta={"engine": "ads-rules", "requires_confirmation": True})

    def _search_term_review_action(self, payload: dict[str, Any]) -> AgentResult:
        term = str(payload.get("term") or "").strip()
        data = ads_metrics.search_term_review(term, payload.get("rules"))
        month = str(payload.get("month") or "").strip()
        if month and term:
            try:
                traffic = ds.load_ad_traffic(month, dimension="search-terms")
                rows = traffic.get("items") or []
                matched = [r for r in rows if str(r.get("search_term") or "") == term]
                data["real_data_evidence"] = {
                    "month": month, "matched_rows": len(matched),
                    "spend": round(sum(_f(r.get("spend")) for r in matched), 2),
                    "sales": round(sum(_f(r.get("attributed_sales")) for r in matched), 2),
                    "data_granularity": "month",
                }
            except ERPError as exc:
                data["real_data_evidence"] = {"month": month, "unavailable": exc.message}
        return AgentResult(agent=self.id, action="search_term_review",
                           summary=f"搜索词审核：{data.get('decision', data.get('status', '—'))}",
                           data=data, meta={"engine": "ads-rules", "requires_confirmation": True})

    def _data_quality_action(self, payload: dict[str, Any]) -> AgentResult:
        rows = payload.get("rows")
        month = payload.get("month")
        source = "payload"
        missing = payload.get("missing_contract_fields") if isinstance(payload.get("missing_contract_fields"), list) else []
        if not (isinstance(rows, list) and rows):
            try:
                dim = str(payload.get("dimension") or "keywords")
                dim = dim if dim in ads_metrics.DIMENSIONS else "keywords"
                traffic = ds.load_ad_traffic(str(month), dimension=dim)
                rows = traffic.get("items") or []
                missing = list(traffic.get("missing_contract_fields") or [])
                source = "erp"
            except ERPError as exc:
                raise AgentError("DATA_UNAVAILABLE", f"ERP 广告明细查询失败：{exc.message}", 503) from exc
        alerts = ads_metrics.data_quality_check(rows or [], payload.get("expected_campaigns"),
                                                payload.get("filtered_totals"), missing or None)
        return AgentResult(agent=self.id, action="data_quality",
                           summary=f"数据质量检查：发现 {len(alerts)} 项告警",
                           data={"alerts": alerts, "source": source, "month": month,
                                 "missing_contract_fields": missing},
                           meta={"engine": "ads-rules", "requires_confirmation": True})

    # ------------------------------------------------------------------
    def _report(self) -> dict:
        rep = ds.load_ad_report()
        metrics = rep.get("metrics") or []
        metric_map = {str(m[0]): {"value": m[1], "note": m[2] if len(m) > 2 else ""} for m in metrics if m}
        rows = (rep.get("summary") or {}).get("rows") or []
        monthly, recent = [], []
        for r in rows:
            if not isinstance(r, (list, tuple)) or len(r) < 3:
                continue
            period = str(r[0])
            item = {"period": period, "records": _i(r[1]), "attributed_sales": _f(str(r[2]).replace(",", "")), "stores": str(r[3]) if len(r) > 3 else ""}
            if re.match(r"^\d{4}-\d{2}-01$", period):
                monthly.append(item)
            else:
                recent.append(item)
        monthly.sort(key=lambda x: x["period"])
        recent.sort(key=lambda x: x["period"], reverse=True)
        monthly_total = round(sum(x["attributed_sales"] for x in monthly), 2)
        recent_total = round(sum(x["attributed_sales"] for x in recent), 2)
        last_month = monthly[-1]["period"] if monthly else None
        # 若 recent 中存在晚于最后一个月度行的期间，最后一个月度可能不完整
        partial = bool(last_month and any(str(x.get("period") or "") > str(last_month) for x in recent))
        if partial:
            monthly[-1] = {**monthly[-1], "is_partial": True,
                           "note": f"存在晚于 {last_month} 的非月度期间，最后一个月度可能不完整"}
        all_periods = [str(x.get("period") or "") for x in monthly + recent if x.get("period")]
        return {"source_count": rep.get("source_count"), "metrics": metric_map, "monthly": monthly, "recent": recent,
                "monthly_total": monthly_total, "recent_total": recent_total,
                "monthly_count": len(monthly), "recent_count": len(recent),
                "last_monthly_period": last_month,
                "latest_data_period": max(all_periods) if all_periods else None,
                "partial_last_month": partial}

    def _load_month(self, month: str | None) -> tuple[str, dict]:
        try:
            rep = self._report()
        except ERPError as exc:
            raise AgentError("DATA_UNAVAILABLE", f"ERP 广告汇总暂不可用：{exc.message}", 503) from exc
        months = [m["period"][:7] for m in rep["monthly"] if m["records"] >= 100]
        months = sorted(set(months), reverse=True)
        if not months:
            raise AgentError("DATA_UNAVAILABLE", "ad-report 未返回可用的月度明细", 503)
        m = (month or months[0]).strip()
        if not re.match(r"^\d{4}-\d{2}$", m):
            raise AgentError("INVALID_PAYLOAD", "month 格式应为 YYYY-MM")
        try:
            traffic = ds.load_ad_traffic(m)
        except ERPError as exc:
            raise AgentError("DATA_UNAVAILABLE", f"ERP 广告明细查询失败：{exc.message}", 503)
        if not traffic.get("items"):
            raise AgentError("DATA_UNAVAILABLE", f"{m} 没有广告明细记录；可选月份：{', '.join(months[:8])}", 404)
        return m, {"report": rep, "available_months": months[:8], "traffic": traffic}

    def _aggregate(self, items: list[dict]) -> tuple[dict, list[dict], list[dict]]:
        # FR-059：按币种与归因窗口分组；真实数据若混合币种/窗口或缺失则阻断金额分析
        if items:
            missing_grp = [x.get("campaign_id") for x in items
                           if not str(x.get("currency") or "").strip() or not str(x.get("attribution_window_days") or "").strip()]
            if missing_grp:
                raise AgentError("DATA_QUALITY_BLOCKED", "部分广告明细缺少币种或归因窗口，已阻断金额汇总", 422)
            curs = {str(x.get("currency") or "").upper() for x in items}
            wins = {str(x.get("attribution_window_days") or "") for x in items}
            if len(curs) > 1 or len(wins) > 1:
                raise AgentError("DATA_QUALITY_BLOCKED",
                                 f"广告明细存在多币种/多归因窗口（币种 {sorted(curs)}，窗口 {sorted(wins)}），不能直接汇总", 422)
        camp: dict[Any, dict] = {}
        kw: dict[str, dict] = {}
        row_cur = str(items[0].get("currency") or "").upper() if items else None
        row_win = str(items[0].get("attribution_window_days") or "") if items else None
        for x in items:
            sp, sa = _f(x.get("spend")), _f(x.get("attributed_sales"))
            cl, im, od = _i(x.get("clicks")), _i(x.get("impressions")), _i(x.get("attributed_orders"))
            kw_key = x.get("keyword_text") if x.get("keyword_text") not in (None, "") else None
            for bucket, key in ((camp, (x.get("campaign_id"), x.get("campaign_name") or "")), (kw, kw_key)):
                b = bucket.get(key)
                if b is None:
                    b = {"spend": 0.0, "sales": 0.0, "clicks": 0, "impressions": 0, "orders": 0, "rows": 0, "match_types": set(), "keywords": set(), "campaigns": set()}
                    bucket[key] = b
                b["spend"] += sp; b["sales"] += sa; b["clicks"] += cl; b["impressions"] += im; b["orders"] += od; b["rows"] += 1
                b["match_types"].add(str(x.get("match_type") or ""))
                b["keywords"].add(str(x.get("keyword_text") or ""))
                b["campaigns"].add(str(x.get("campaign_id")))
        rows = []
        for (cid, cname), b in camp.items():
            sp, sa = b["spend"], b["sales"]
            fm = ads_metrics.funnel_metrics(b["impressions"], b["clicks"], b["orders"], sp, sa)
            acos = round(fm["acos"] / 100, 4) if fm["acos"] is not None else None
            roas = fm["roas"]
            cpc = fm["cpc"]
            cvr = round(fm["cvr"] / 100, 4) if fm["cvr"] is not None else None
            ctr = round(fm["ctr"] / 100, 4) if fm["ctr"] is not None else None
            cpa = round(sp / b["orders"], 2) if b["orders"] else None
            action = _classify(acos, sa, sp)
            rows.append({"campaign_id": cid, "campaign_name": cname, "spend": round(sp, 2), "sales": round(sa, 2),
                         "clicks": b["clicks"], "impressions": b["impressions"], "orders": b["orders"],
                         "ctr": ctr, "cpc": cpc, "cvr": cvr, "cpa": cpa, "acos": acos, "roas": roas,
                         "acos_unit": "ratio", "null_flags": fm["null_flags"],
                         "currency": row_cur, "attribution_window_days": row_win,
                         "keywords": sorted(b["keywords"]), "action_key": action, "action_label": ACTION_META[action]["label"],
                         "action_tone": ACTION_META[action]["tone"], "suggestion": STRATEGY_TEXT[action],
                         "reasons": self._reasons(acos, roas, sp, sa, b["orders"])})
        rows.sort(key=lambda x: -x["spend"])
        kw_rows = []
        for name, b in kw.items():
            sp, sa = b["spend"], b["sales"]
            fm = ads_metrics.funnel_metrics(b["impressions"], b["clicks"], b["orders"], sp, sa)
            acos = round(fm["acos"] / 100, 4) if fm["acos"] is not None else None
            roas = fm["roas"]
            action = _classify(acos, sa, sp)
            kw_rows.append({"keyword": name or "(未填写)", "keyword_zh": keyword_zh(name or "(未填写)"),
                            "spend": round(sp, 2), "sales": round(sa, 2), "clicks": b["clicks"],
                            "impressions": b["impressions"], "orders": b["orders"], "rows": b["rows"], "campaigns": len(b["campaigns"]),
                            "ctr": round(fm["ctr"] / 100, 4) if fm["ctr"] is not None else None,
                            "cpc": fm["cpc"],
                            "cvr": round(fm["cvr"] / 100, 4) if fm["cvr"] is not None else None,
                            "acos": acos, "roas": roas, "acos_unit": "ratio", "null_flags": fm["null_flags"],
                            "currency": row_cur, "attribution_window_days": row_win,
                            "spend_share": 0.0, "action_key": action, "action_label": ACTION_META[action]["label"]})
        total_spend = sum(x["spend"] for x in kw_rows) or 1.0
        for x in kw_rows:
            x["spend_share"] = round(x["spend"] / total_spend * 100, 1)
        kw_rows.sort(key=lambda x: -x["spend"])
        total = {
            "spend": round(sum(x["spend"] for x in kw_rows), 2), "sales": round(sum(x["sales"] for x in kw_rows), 2),
            "clicks": sum(x["clicks"] for x in kw_rows), "impressions": sum(x["impressions"] for x in kw_rows),
            "orders": sum(x["orders"] for x in kw_rows), "campaigns": len(rows), "keywords": len(kw_rows),
            "rows": sum(x["rows"] for x in kw_rows), "currency": row_cur, "attribution_window_days": row_win,
        }
        ts, tsa, tcl, tim, tod = total["spend"], total["sales"], total["clicks"], total["impressions"], total["orders"]
        tfm = ads_metrics.funnel_metrics(tim, tcl, tod, ts, tsa)
        total["acos"] = round(tfm["acos"] / 100, 4) if tfm["acos"] is not None else None
        total["roas"] = tfm["roas"]
        total["ctr"] = round(tfm["ctr"] / 100, 4) if tfm["ctr"] is not None else None
        total["cpc"] = tfm["cpc"]
        total["cvr"] = round(tfm["cvr"] / 100, 4) if tfm["cvr"] is not None else None
        total["cpa"] = round(ts / tod, 2) if tod else None
        total["acos_unit"] = "ratio"
        total["null_flags"] = tfm["null_flags"]
        return total, rows, kw_rows

    @staticmethod
    def _reasons(acos, roas, spend, sales, orders) -> list[str]:
        if sales <= 0:
            return [f"花费 ${spend:,.2f} 但无归因成交", "建议暂停并排查关键词/商品匹配度"]
        if acos is None or roas is None:
            return [f"花费 ${spend:,.2f} / 归因销售 ${sales:,.2f}，零分母指标为空", f"归因订单 {orders} 单"]
        return [f"ACOS {acos * 100:.1f}%（花费 ${spend:,.2f} / 归因销售 ${sales:,.2f}）",
                f"ROAS {roas:.2f}，归因订单 {orders} 单"]

    # ------------------------------------------------------------------
    def _overview(self, payload: dict[str, Any]) -> AgentResult:
        try:
            month, ctx = self._load_month(payload.get("month"))
        except ERPError as exc:
            raise AgentError("DATA_UNAVAILABLE", f"ERP 广告数据暂不可用：{exc.message}", 503)
        traffic = ctx["traffic"]
        items = traffic["items"]
        total, campaigns, keywords = self._aggregate(items)
        rep = ctx["report"]
        metrics = rep["metrics"]
        # 效率分布洞察
        acos_vals = [x["acos"] for x in campaigns if x["acos"] is not None]
        uniform = False
        if acos_vals:
            uniform = (max(acos_vals) - min(acos_vals)) < 0.005
        action_counts = collections.Counter(x["action_key"] for x in campaigns)
        insights = []
        if uniform:
            dominant_action = action_counts.most_common(1)[0][0] if action_counts else "keep"
            insights.append(f"当前月份 {len(campaigns)} 个广告活动的 ACOS 全部约为 {acos_vals[0] * 100:.1f}%、ROAS 均约 {(total['roas'] if total['roas'] is not None else 0):.2f}，效率高度一致：策略动作全部落在「{ACTION_META[dominant_action]['label']}」，预算分配按规模等比例缩放。建议结合真实业务目标（毛利率/目标 ACOS）设定差异化阈值后再做加减预算决策。")
        else:
            lo = sorted(acos_vals)[0]
            hi = sorted(acos_vals)[-1]
            insights.append(f"ACOS 分布区间 {lo * 100:.1f}% ~ {hi * 100:.1f}%，已按绝对阈值识别高效 / 健康 / 观望 / 低效 / 零成交活动。")
        top_kw = keywords[0] if keywords else None
        if top_kw:
            insights.append(f"花费最高的关键词为「{top_kw['keyword']}」，占当月花费 {top_kw['spend_share']}%，贡献归因销售 ${top_kw['sales']:,.2f}（ROAS {('%.2f' % top_kw['roas']) if top_kw['roas'] is not None else '—'}）。")
        top_c = campaigns[0] if campaigns else None
        if top_c:
            insights.append(f"花费最高的活动为「{top_c['campaign_name']}」，花费 ${top_c['spend']:,.2f}、归因销售 ${top_c['sales']:,.2f}。")
        today_iso = config.today().isoformat()
        try:
            y, m = int(month[:4]), int(month[5:7])
            window_mature = (y, m) < (int(today_iso[:4]), int(today_iso[5:7]))
        except (TypeError, ValueError):
            window_mature = False
        missing_contract = list(traffic.get("missing_contract_fields") or [])
        quality_alerts = ads_metrics.data_quality_check(items, missing_contract_fields=missing_contract)
        out = {
            "month": month, "available_months": ctx["available_months"],
            "month_summary": total, "acos_unit": "ratio", "insights": insights,
            "diagnosis": ads_metrics.diagnose(total),
            "data_quality": quality_alerts,
            "observation": {"observed_at": today_iso, "attribution_window_days": total.get("attribution_window_days"),
                            "window_mature": window_mature,
                            "maturity_note": "归因窗口已跨月，仍建议结合观察截点与退款/延迟归因复核" if window_mature
                                             else "归因窗口尚未成熟，仅作方向参考，不急于下结论"},
            # 前端「活动表现」按花费降序分页浏览全部活动；不再截断前 30 条
            "keywords": keywords, "campaigns": campaigns, "campaign_total": len(campaigns),
            "action_counts": {k: action_counts.get(k, 0) for k in ACTION_META},
            "report": {"metrics": metrics, "source_count": rep["source_count"], "monthly": rep["monthly"],
                       "recent": rep["recent"][:6],
                       "monthly_total": rep.get("monthly_total"), "recent_total": rep.get("recent_total"),
                       "monthly_count": rep.get("monthly_count"), "recent_count": rep.get("recent_count"),
                       "last_monthly_period": rep.get("last_monthly_period"),
                       "latest_data_period": rep.get("latest_data_period"),
                       "partial_last_month": rep.get("partial_last_month", False)},
            "data_scope": {"month_rows": len(items), "month_total_rows": traffic.get("total"), "complete": traffic.get("complete", True),
                           "date_from": traffic.get("date_from"), "date_to": traffic.get("date_to"),
                           "missing_contract_fields": missing_contract},
        }
        text = (f"全量广告（ad-report）：花费 {metrics.get('广告花费', {}).get('value', '—')}、归因销售 {metrics.get('广告销售额', {}).get('value', '—')}、"
                f"ACOS {metrics.get('整体 ACOS', {}).get('value', '—')}、ROAS {metrics.get('ROAS', {}).get('value', '—')}。"
                f"{month} 明细：{len(campaigns)} 个活动、{len(keywords)} 个关键词，花费 ${total['spend']:,.2f}、归因销售 ${total['sales']:,.2f}、"
                f"ROAS {('%.2f' % total['roas']) if total['roas'] is not None else '—'}、"
                f"ACOS {(('%.1f%%' % (total['acos'] * 100)) if total['acos'] is not None else '—')}、订单 {total['orders']}。")
        return AgentResult(
            agent=self.id, action="overview", summary=text, data=out,
            evidence=[{"source": "ERP 广告汇总", "ref": "/api/v1/ad-report", "detail": f"source_count={rep['source_count']}，按期间/店铺汇总"} ,
                      {"source": "ERP 广告明细", "ref": "/api/v1/ad-traffic", "detail": f"{month} 共 {len(items)} 条关键词×活动记录"}],
            warnings=(["广告明细各活动 ACOS/ROAS 高度一致，预算与策略建议仅作测算参考，不构成效果保证"] if uniform else []) +
                     (["数据质量告警：" + "；".join(a.get("message", "") for a in quality_alerts[:3])]
                      if any(a.get("code") != "coverage_check" for a in quality_alerts) else []) +
                     ["所有预算与出价建议均不会自动同步到广告平台"],
            meta={"engine": "erp-data", "requires_confirmation": True, "cache": ds.cache_info()},
        )

    # ------------------------------------------------------------------
    def _strategy(self, payload: dict[str, Any]) -> AgentResult:
        month, ctx = self._load_month(payload.get("month"))
        total, campaigns, keywords = self._aggregate(ctx["traffic"]["items"])
        cid = payload.get("campaign_id")
        if cid:
            campaigns = [c for c in campaigns if str(c["campaign_id"]) == str(cid)]
            if not campaigns:
                raise AgentError("INVALID_PAYLOAD", f"未找到活动：{cid}")
        cards = [{"campaign_id": c["campaign_id"], "campaign_name": c["campaign_name"], "spend": c["spend"], "sales": c["sales"],
                  "orders": c["orders"], "acos": c["acos"], "roas": c["roas"], "action_key": c["action_key"],
                  "action_label": c["action_label"], "action_tone": c["action_tone"], "reasons": c["reasons"],
                  "suggestion": c["suggestion"]} for c in campaigns[:30]]
        counts = collections.Counter(c["action_key"] for c in campaigns)
        text = f"{month} 共 {len(campaigns)} 个活动：" + "、".join(f"{ACTION_META[k]['label']} {counts.get(k, 0)} 个" for k in ACTION_META) + "。"
        return AgentResult(agent=self.id, action="strategy", summary=text,
                           data={"month": month, "cards": cards, "total_campaigns": len(campaigns),
                                 "action_counts": {k: counts.get(k, 0) for k in ACTION_META}},
                           evidence=[{"source": "ERP 广告明细", "ref": "/api/v1/ad-traffic", "detail": f"{month} 关键词×活动明细"}],
                           meta={"engine": "erp-data", "requires_confirmation": True, "cache": ds.cache_info()})

    # ------------------------------------------------------------------
    def _budget_plan(self, payload: dict[str, Any]) -> AgentResult:
        month, ctx = self._load_month(payload.get("month"))
        total, campaigns, keywords = self._aggregate(ctx["traffic"]["items"])
        if not keywords:
            raise AgentError("DATA_UNAVAILABLE", f"{month} 无广告明细数据，无法生成预算方案", 503)
        base_spend = total["spend"]
        try:
            budget = float(payload.get("budget", base_spend))
        except (TypeError, ValueError):
            raise AgentError("INVALID_PAYLOAD", "budget 必须为数字（USD）")
        if budget <= 0:
            raise AgentError("INVALID_PAYLOAD", "budget 必须大于 0")
        if budget > base_spend * 3:
            raise AgentError("INVALID_PAYLOAD", f"目标预算过高（当前月花费 ${base_spend:,.2f}，最多建议 3 倍以内测算）")
        # 效率系数（当前数据全部 24% ACOS → 1.0，按规模等比例分配）
        def mult_for(k: dict) -> float:
            if k["sales"] <= 0:
                return 0.3
            if k["acos"] is None:
                return 1.0
            if k["acos"] <= 0.20:
                return 1.25
            if k["acos"] <= 0.30:
                return 1.0
            if k["acos"] <= 0.45:
                return 0.85
            return 0.6
        raw = {k["keyword"]: k["spend"] * mult_for(k) for k in keywords}
        raw_total = sum(raw.values()) or 1.0
        items = []
        before = {"spend": 0.0, "sales": 0.0, "clicks": 0, "orders": 0}
        after = {"spend": 0.0, "sales": 0.0, "clicks": 0.0, "orders": 0.0}
        for k in keywords:
            new_spend = budget * raw[k["keyword"]] / raw_total
            ratio = new_spend / k["spend"] if k["spend"] > 0 else 0.0
            eff = 1.0 if ratio <= 1.0 else max(0.85, 1.0 - 0.15 * (ratio - 1.0))
            new_sales = k["sales"] * ratio * eff if k["spend"] > 0 else 0.0
            new_clicks = k["clicks"] * ratio
            new_orders = k["orders"] * ratio * eff
            before["spend"] += k["spend"]; before["sales"] += k["sales"]; before["clicks"] += k["clicks"]; before["orders"] += k["orders"]
            after["spend"] += new_spend; after["sales"] += new_sales; after["clicks"] += new_clicks; after["orders"] += new_orders
            items.append({"keyword": k["keyword"], "acos": k["acos"], "roas": k["roas"], "action_key": k["action_key"],
                          "current_spend": k["spend"], "new_spend": round(new_spend, 2),
                          "delta": round(new_spend - k["spend"], 2), "delta_pct": round((ratio - 1) * 100, 1),
                          "share": round(new_spend / budget * 100, 1), "efficiency_factor": mult_for(k),
                          "expected": {"sales": round(new_sales, 2), "clicks": int(round(new_clicks)), "orders": int(round(new_orders)),
                                       "roas": round(new_sales / new_spend, 3) if new_spend > 0 else 0.0}})
        items.sort(key=lambda x: -x["new_spend"])
        before = {"spend": round(before["spend"], 2), "sales": round(before["sales"], 2), "clicks": int(before["clicks"]),
                  "orders": int(before["orders"]), "roas": round(before["sales"] / before["spend"], 3) if before["spend"] else 0.0}
        after = {"spend": round(after["spend"], 2), "sales": round(after["sales"], 2), "clicks": int(round(after["clicks"])),
                 "orders": int(round(after["orders"])), "roas": round(after["sales"] / after["spend"], 3) if after["spend"] else 0.0}
        summary = {"month": month, "current_spend": base_spend, "target_budget": round(budget, 2),
                   "before": before, "after": after,
                   "sales_lift": round(after["sales"] - before["sales"], 2),
                   "sales_lift_pct": round((after["sales"] / before["sales"] - 1) * 100, 2) if before["sales"] else 0.0,
                   "roas_change": round(after["roas"] - before["roas"], 3),
                   "constraints": ["目标预算按关键词当前花费 × 效率系数（ACOS≤20%:1.25，20-30%:1.0，30-45%:0.85，>45%:0.6，零成交:0.3）加权分配",
                                   "加预算按边际递减折减（超出部分每 +100% 效率折减 15%，最低 0.85）", "结果为测算，不构成效果保证，也不会自动修改广告平台"],
                   "requires_confirmation": True}
        text = (f"{month} 目标月度花费 ${budget:,.2f}（当前 ${base_spend:,.2f}）：预计归因销售由 ${before['sales']:,.2f} 变为 ${after['sales']:,.2f}"
                f"（{summary['sales_lift_pct']:+.1f}%），ROAS {before['roas']:.2f} → {after['roas']:.2f}，订单 {before['orders']} → {after['orders']}。")
        return AgentResult(
            agent=self.id, action="budget_plan", summary=text,
            data={"items": items, "summary": summary, "keywords": keywords},
            evidence=[{"source": "ERP 广告明细", "ref": "/api/v1/ad-traffic", "detail": f"{month} {total['rows']} 条关键词×活动明细"}],
            warnings=["预算分配为测算建议，不会自动修改广告平台", "当前明细各关键词 ACOS/ROAS 一致时，分配结果与当前花费结构等比例"],
            meta={"engine": "erp-data", "requires_confirmation": True, "cache": ds.cache_info()},
        )
