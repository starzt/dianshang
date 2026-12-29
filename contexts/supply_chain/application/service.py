# -*- coding: utf-8 -*-
"""智能供应链 Agent（真实数据版）。

数据来源（ERP OpenAPI，只读）：
- /api/v1/inventory（local / fba / overseas 三口径）
- /api/v1/stock/balances（批次质量：可用/次品/不可用）
- /api/v1/stock/transfers（调拨单）
- /api/v1/replenishment（ERP 补货建议：日均销量/在途/建议量/紧急度）
- /api/v1/products、/api/v1/shipments、/api/v1/purchase-orders、/api/v1/dashboard

所有输出均为「诊断 / 建议」，不创建采购单、不发起调拨、不修改任何 ERP 数据。
"""
from __future__ import annotations

import math
from datetime import datetime
from typing import Any

from shared.infrastructure import config
from shared.infrastructure.erp import ERPError
from contracts.agent import AgentError, AgentResult
from contexts.supply_chain.domain import control, planning, supplier as supplier_mod
from contexts.supply_chain.domain.classification import (
    GROUP_META, STOCK_META, DONE_SHIPMENT, URGENT_WORDS, WATCH_WORDS, HEALTHY_WORDS,
    classify_urgency, stock_health,
)
from contexts.supply_chain.domain.control import POLICY_VERSIONS
from contexts.supply_chain.application.orchestrator import SupplyOrchestrator
from contexts.supply_chain.infrastructure import repository as ds
from contexts.supply_chain.infrastructure import state_store

def _today() -> str:
    return config.today().isoformat()


def _num(v, default=0.0) -> float:
    try:
        if v is None or v == "":
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def _valid_date(value: Any) -> str | None:
    """接受 YYYY-MM-DD（或 ISO 前缀），非法返回 None。"""
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date().isoformat()
    except (TypeError, ValueError):
        return None


def _as_of(payload: dict[str, Any]) -> str:
    raw = payload.get("as_of")
    if raw in (None, ""):
        return config.today().isoformat()
    parsed = _valid_date(raw)
    if not parsed:
        raise AgentError("INVALID_PAYLOAD", "as_of 必须是合法的 YYYY-MM-DD 日期")
    return parsed


def _latest_repl_by_store(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """同一 SKU 的 ERP 补货建议按店铺取最新一行，避免历史版本重复累计。"""
    latest: dict[str, dict[str, Any]] = {}
    for r in rows or []:
        store = str(r.get("store_name") or "").strip()
        prev = latest.get(store)
        if prev is None or str(r.get("created_at") or "") > str(prev.get("created_at") or ""):
            latest[store] = r
    return list(latest.values())


def _row_inbound(r: dict[str, Any]) -> float:
    """ERP 补货建议在途：inbound 为总量时直接使用，缺失时回退分仓字段求和，避免重复累加。"""
    if r.get("inbound") not in (None, ""):
        return max(0.0, _num(r.get("inbound")))
    return sum(max(0.0, _num(r.get(k))) for k in ("local_inbound", "fba_inbound", "overseas_inbound"))


def _urgency_rank(u: Any) -> int:
    return GROUP_META[classify_urgency(u)]["priority"]


class SupplyChainService:
    """供应链计划应用服务（由 interface.agent.SupplyChainAgent 暴露）。"""
    id = "supply_chain"
    name = "供应链计划 Agent"
    role = "补货决策 · 供应商选择 · 采购审批与执行"
    tagline = "确定性补货 · 控制面审批 · 动作账本 · ERP 只读"
    description = "基于 ERP 实时库存、销量、在途与报价，按确定性公式计算补货数量、过滤并评分供应商、生成采购草稿经控制面审批与检查点恢复；所有写动作只生成草稿与打桩回执，不修改 ERP 数据。"
    icon = "supply"
    entry_action = "inventory_overview"
    actions = {
        "inventory_overview": {"label": "库存总览", "description": "SKU 库存健康、可用/锁定/次品、覆盖天数与 ERP 补货紧急度", "params": {"q": "可选，SKU/名称关键字"}},
        "replenishment_plan": {"label": "补货计划", "description": "ERP 补货建议 + MOQ 校验 + 独立口径复核 + 预计采购金额", "params": {"group": "可选 urgent/watch/healthy/other"}},
        "logistics_coordination": {"label": "物流协同", "description": "货件状态与超期 ETA、调拨单、采购单待到货与待审批"},
        "plan_replenishment": {"label": "补货数量计算", "description": "按 V1.2 确定性公式计算净缺口/建议量并检测停止条件（FR-019~023）",
                               "params": {"sku": "SKU", "idempotency_key": "幂等键", "as_of": "观察日", "budget_cny": "预算上限"}},
        "select_supplier": {"label": "供应商评分", "description": "合规过滤 + 价格/交期/质量/MOQ 加权评分（FR-024~026）", "params": {"sku": "可选 SKU"}},
        "run_pipeline": {"label": "端到端供应链运行", "description": "补货→采购→审批→ERP 打桩→到货跟踪并落检查点（FR-034）"},
        "approve_order": {"label": "审批采购单", "description": "按状态机批准/驳回并恢复续跑（FR-032/035）", "params": {"run_id": "运行 ID", "actor": "审批人", "action": "approve|reject"}},
        "pending_approvals": {"label": "待审批采购单", "description": "列出停在 PENDING_APPROVAL 的采购草稿，供审批人批准/驳回（FR-029/032/035）", "params": {}},
        "purchase_orders": {"label": "采购单列表", "description": "列出供应链计划生成的采购单及审批/回执状态", "params": {"status": "可选，按状态筛选", "q": "可选，采购单号/回执号/SKU/供应商关键字"}},
        "purchase_order_detail": {"label": "采购单详情", "description": "查看单张采购单完整详情（审批流转、ERP 回执、到货跟踪、补货计算与供应商理由）", "params": {"po_id": "采购单号 / 回执号 / 幂等键"}},
        "resume_run": {"label": "恢复运行", "description": "审批通过后从检查点恢复（仅 planner/admin，FR-036）"},
        "audit_ledger": {"label": "动作账本看板", "description": "多维过滤与聚合统计（FR-040）"},
        "policy_versions": {"label": "策略版本", "description": "查看策略版本与阈值（FR-039）"},
        "explain": {"label": "自然语言解释", "description": "只解释确定性结果，不改变数字或结论（FR-041）"},
    }

    def __init__(self, persist: bool = False) -> None:
        self._orch = SupplyOrchestrator(persist=persist)

    def handle(self, action: str, payload: dict[str, Any], session_id: str | None) -> AgentResult:
        if action == "inventory_overview":
            return self._inventory(payload)
        if action == "replenishment_plan":
            return self._replen(payload)
        if action == "logistics_coordination":
            return self._logistics(payload)
        if action == "plan_replenishment":
            return self._plan_replenishment(payload)
        if action == "select_supplier":
            return self._select_supplier(payload)
        if action == "run_pipeline":
            return self._run_pipeline(payload)
        if action == "approve_order":
            return self._approve_order(payload)
        if action == "pending_approvals":
            return self._pending_approvals()
        if action == "purchase_orders":
            return self._purchase_orders(payload)
        if action == "purchase_order_detail":
            return self._purchase_order_detail(payload)
        if action == "resume_run":
            return self._resume_run(payload)
        if action == "audit_ledger":
            return AgentResult(agent=self.id, action=action, summary="动作账本查询结果",
                               data=self._orch.ledger.query(**{k: payload.get(k) for k in ("action_type", "risk", "outcome", "object_ref", "date_from", "date_to") if payload.get(k)}),
                               meta={"engine": "control-plane"})
        if action == "policy_versions":
            active_default = str(config.PLATFORM.get("default_policy_version") or "v1")
            return AgentResult(agent=self.id, action=action, summary=f"策略版本 {', '.join(POLICY_VERSIONS)}（当前默认 {active_default}）",
                               data={"versions": POLICY_VERSIONS, "active_default": active_default},
                               meta={"engine": "control-plane"})
        if action == "explain":
            run_id = str(payload.get("run_id") or "")
            res = payload.get("result") or self._orch.runs.get(run_id) or {}
            text = control.explain_decision(res)
            engine = "explanation-only"
            use_llm = payload.get("use_llm")
            if use_llm is not False and config.llm_enabled():
                try:
                    from shared.infrastructure import llm
                    facts = {k: res.get(k) for k in ("run_id", "status", "replenishment", "purchase_order", "approval", "arrival", "recommended", "reasons", "calculation", "stop_reason", "stop_label", "approval_route") if k in res}
                    import json as _json
                    llm_text = llm.chat([
                        {"role": "system", "content": "你是供应链决策解释助手。只能复述给定 JSON 中已有数字与结论，不得重新计算或改变任何数字，不得编造，不超过 200 字。"},
                        {"role": "user", "content": _json.dumps(facts, ensure_ascii=False, default=str)[:3000]},
                    ], max_tokens=280)
                    if llm_text:
                        text, engine = llm_text, "llm-explanation"
                except Exception:  # noqa: BLE001 - LLM 不可用时回退确定性解释
                    pass
            return AgentResult(agent=self.id, action=action, summary=text,
                               data={"explanation": text, "deterministic_explanation": control.explain_decision(res)},
                               meta={"engine": engine})
        raise AgentError("UNKNOWN_ACTION", action)

    # ------------------------------------------------------------------
    # V1.2 供应链计划 / 控制面（基于 ERP 只读数据）
    # ------------------------------------------------------------------
    def _erp_inputs(self, sku: str, idempotency_key: str, as_of: str) -> dict[str, Any]:
        products = ds.product_map()
        if sku not in products:
            raise AgentError("NOT_FOUND", f"ERP 商品库未找到 SKU：{sku}", 404)
        prod = products[sku]
        inv_rows = [r for r in ds.load_inventory() if str(r.get("sku") or "").strip() == sku]
        repl_rows = [r for r in ds.load_replenishment() if str(r.get("sku") or "").strip() == sku]
        # 同一 SKU 可能有多店铺/多历史版本的补货建议：按店铺取最新行再汇总，避免历史版本重复累计
        latest_repl = _latest_repl_by_store(repl_rows)
        repl = max(latest_repl, key=lambda r: str(r.get("created_at") or "")) if latest_repl else {}
        daily_vals = [r.get("daily_sales") for r in latest_repl if r.get("daily_sales") not in (None, "")]
        daily = sum(_num(v) for v in daily_vals) if daily_vals else None
        # 与库存总览保持一致：统一使用 available（可用库存）；FBA 单独列示，其余仓库计入现存
        on_hand = sum(float(r.get("available") or 0) for r in inv_rows if (r.get("_scope") or "local") != "fba")
        fba = sum(float(r.get("available") or 0) for r in inv_rows if (r.get("_scope") or "local") == "fba")
        # FR-021 在途：ERP 货件接口仅返回货件级字段（无 SKU 明细与数量），无法逐货件抵扣；
        # 若接口返回 sku + quantity + expected_arrival_date 则按货件读取，否则回退 ERP 补货建议的 inbound 聚合。
        shipments: list[dict[str, Any]] = []
        # ERP 货件接口当前无 sku/quantity 字段：先从 shipment_name（如「FBA补货 SKU」）提取 SKU 关联货件
        # 有数量但缺 ETA/确认的货件仍保留为未验证在途，交由计算结果显式提示，不静默当作有效抵扣。
        for s in ds.load_shipments():
            sku_field = str(s.get("sku") or "").strip()
            shipment_name = str(s.get("shipment_name") or "")
            matched = (sku_field == sku) if sku_field else (sku and sku in shipment_name)
            if not matched:
                continue
            qty = s.get("quantity") if s.get("quantity") is not None else s.get("qty")
            if qty in (None, ""):
                qty = s.get("received_qty")
            status_text = str(s.get("status_text") or "").strip()
            eta = str(s.get("expected_arrival_date") or s.get("eta") or "")[:10]
            confirmed = status_text in ("运输中", "待发货")
            try:
                qty_num = int(float(qty)) if qty not in (None, "") else 0
            except (TypeError, ValueError):
                qty_num = 0
            shipments.append({
                "shipment_id": str(s.get("shipment_id") or s.get("id")), "qty": qty_num,
                "confirmed": confirmed and qty_num > 0 and bool(eta),
                "eta_available": eta, "status_text": status_text,
                "sku_match": "field" if sku_field else "shipment_name",
                "unverified_shipment": not (confirmed and qty_num > 0 and bool(eta)),
            })
        in_transit_source = "ERP 货件接口按 SKU 明细" if shipments else "ERP 货件接口未匹配到 SKU 货件"
        inbound = sum(_row_inbound(r) for r in latest_repl)
        if not shipments:
            if inbound > 0:
                # FR-021：聚合 inbound 缺少货件确认与 ETA，不能伪装为已确认货件抵扣；
                # 保留数量作为未验证线索，但不参与有效在途抵扣（effective_in_transit 严格过滤 confirmed+ETA）。
                shipments = [{"shipment_id": f"ERP-INBOUND-{repl.get('recommendation_no') or sku}",
                              "qty": inbound, "confirmed": False, "eta_available": "",
                              "unverified_inbound": True, "unverified_shipment": True}]
                in_transit_source = "ERP 补货建议 inbound 聚合（货件接口无 SKU/数量明细，缺少确认与 ETA，按未验证线索不计入有效在途）"
            else:
                in_transit_source = "无在途（货件接口无 SKU/数量明细且 ERP 补货建议 inbound=0）"
        lead_vals = [_num(r.get("lead_days")) for r in latest_repl if r.get("lead_days") not in (None, "")]
        lead_vals = [v for v in lead_vals if v > 0]
        safety_vals = [_num(r.get("safety_days")) for r in latest_repl if r.get("safety_days") not in (None, "")]
        moq_vals = [_num(r.get("moq")) for r in latest_repl if r.get("moq") not in (None, "")]
        moq_vals = [v for v in moq_vals if v > 0]
        rule = {
            # 缺省规则不臆造默认值：缺失时交由 calculate_replenishment 按停止条件处理
            "lead_time_days": max(lead_vals) if lead_vals else float(prod.get("procurement_lead_days") or 0),
            "safety_days": max(safety_vals) if safety_vals else 0.0,
            "moq": int(max(moq_vals)) if moq_vals else int(float(prod.get("moq") or 0)),
            "carton": int(float(prod.get("default_carton_qty") or 0)),
            "unit_cost": float(prod.get("cost") or 0),
        }
        return {
            "sku_key": sku, "as_of": as_of, "idempotency_key": idempotency_key,
            "sales_window": {"qty_sold": daily, "days": 1, "is_promo": False,
                             "source": "ERP 补货建议各店铺最新行 daily_sales 汇总（日均净销量）"},
            "inventory": {"on_hand": on_hand, "fba": fba, "reserved": 0, "unavailable": 0},
            "in_transit": shipments, "in_transit_source": in_transit_source, "rule": rule,
        }

    @staticmethod
    def _usd_cny_rate() -> float:
        """ERP 汇率（USD→CNY），缺失时回退 7.12（与选品/财务口径一致）。"""
        try:
            res = ds.load_exchange_rates()
            rows = res.get("items") if isinstance(res, dict) else res
            for it in rows or []:
                if str(it.get("base_currency") or "").upper() == "USD" and \
                        str(it.get("quote_currency") or "").upper() == "CNY":
                    rate = float(it.get("rate") or 0)
                    if rate > 0:
                        return rate
        except Exception:  # noqa: BLE001 - 汇率不可用不阻断供应商评分
            pass
        return 7.12

    def _erp_suppliers(self, sku: str, as_of: str | None = None) -> list[dict[str, Any]]:
        """ERP 供应商 + 启用且在有效期内的报价单：按供应商去重取最优报价；MOQ 用 minimum_quantity；合规取主数据 status_text。"""
        products = ds.product_map()
        suppliers = {str(s.get("id") or s.get("supplier_id")): s for s in ds.load_suppliers()}
        usd_cny = self._usd_cny_rate()
        as_of_date = _valid_date(as_of) or _today()
        best: dict[str, dict[str, Any]] = {}
        for q in ds.load_quotes():
            if str(q.get("sku") or "").strip() != sku or not q.get("enabled"):
                continue
            # 只接受状态为 effective 且观察日在有效起止日期内的报价；过期/未生效报价不能参与推荐
            if str(q.get("status") or "").strip().lower() != "effective":
                continue
            valid_from = _valid_date(q.get("valid_from"))
            valid_to = _valid_date(q.get("valid_to"))
            if not valid_from or not valid_to or valid_from > as_of_date or valid_to < as_of_date:
                continue
            moq_raw = q.get("minimum_quantity")
            if moq_raw in (None, ""):
                moq_raw = q.get("moq")
            if moq_raw in (None, ""):
                moq_raw = (products.get(sku) or {}).get("moq")
            if moq_raw in (None, ""):
                moq_raw = 1
            orig_price = float(q.get("unit_price_cny") or q.get("unit_price") or 0)
            currency = str(q.get("currency") or "CNY").upper()
            price_cny = round(orig_price * usd_cny, 2) if currency == "USD" else orig_price
            lead = int(float(q.get("lead_days") or 15))
            sid = str(q.get("supplier_id") or "").strip()
            sup = suppliers.get(sid, {})
            status_text = str(sup.get("status_text") or sup.get("status") or "").strip()
            # ERP 供应商主数据无 compliance 字段，以业务状态判定：启用/合作中/正常 视为合规，其余（含缺失）不合规
            compliance = "ok" if status_text in ("启用", "合作中", "正常", "合作") else "blocked"
            row = {
                "supplier_id": sid, "name": sup.get("name") or q.get("supplier_name"),
                "price": price_cny, "currency": currency, "orig_price": orig_price,
                "lead_time_days": lead, "moq": int(float(moq_raw)),
                "compliance": compliance, "supplier_status": status_text or None,
                "quality_note": sup.get("quality_note"), "quote_no": q.get("quote_no"),
            }
            prev = best.get(sid)
            if prev is None or (row["price"], row["lead_time_days"]) < (prev["price"], prev["lead_time_days"]):
                best[sid] = row
        return list(best.values())

    def _plan_replenishment(self, payload: dict[str, Any]) -> AgentResult:
        sku = str(payload.get("sku") or "").strip()
        if not sku:
            raise AgentError("INVALID_PAYLOAD", "sku 不能为空")
        as_of = _as_of(payload)
        key = str(payload.get("idempotency_key") or f"{sku}|{as_of}")
        inp = self._erp_inputs(sku, key, as_of)
        try:
            res = planning.calculate_replenishment(inp["sales_window"], inp["inventory"], inp["in_transit"], inp["rule"],
                                                   as_of=as_of, idempotency_key=key, drafts=self._orch.drafts,
                                                   budget_cny=payload.get("budget_cny"),
                                                   policy_version=str(payload.get("policy_version") or config.PLATFORM.get("default_policy_version", "v1")),
                                                   suppliers=self._erp_suppliers(sku, as_of=as_of))
        except ValueError as exc:
            raise AgentError("INVALID_PAYLOAD", str(exc), 400) from exc
        if res.get("status") == "ok" and (res.get("calculation") or {}).get("suggested_qty") is not None:
            # FR-022：补货计算入口也写入幂等草稿，同键换数量后续可触发 idempotency_conflict
            self._orch.drafts.setdefault(key, int(res["calculation"]["suggested_qty"]))
        text = control.explain_decision(res)
        calc = res.get("calculation") or {}
        warnings = []
        if calc.get("unverified_inbound_qty"):
            warnings.append(calc.get("in_transit_note") or "存在未验证在途，建议量可能偏高")
        return AgentResult(agent=self.id, action="plan_replenishment", summary=text,
                           data={**res, "sku": sku, "explanation": text,
                                 "in_transit_source": inp["in_transit_source"],
                                 "sales_window_source": inp["sales_window"].get("source")},
                           warnings=warnings,
                           meta={"engine": "deterministic-replenishment", "requires_confirmation": True})

    def _select_supplier(self, payload: dict[str, Any]) -> AgentResult:
        sku = str(payload.get("sku") or "").strip()
        if not sku:
            raise AgentError("INVALID_PAYLOAD", "sku 不能为空")
        as_of = _as_of(payload)
        res = supplier_mod.select_supplier(self._erp_suppliers(sku, as_of=as_of), demand_qty=payload.get("demand_qty"))
        text = control.explain_decision(res)
        return AgentResult(agent=self.id, action="select_supplier", summary=text,
                           data={**res, "sku": sku, "explanation": text},
                           meta={"engine": "supplier-scoring", "requires_confirmation": True})

    def _purchase_orders(self, payload: dict[str, Any]) -> AgentResult:
        status = str(payload.get("status") or "").strip()
        q = str(payload.get("q") or "").strip().lower()
        pos = self._orch.purchase_orders(limit=500, status=status or None)
        if q:
            pos = [p for p in pos if q in str(p.get("po_id") or "").lower()
                   or q in str(p.get("erp_po_no") or "").lower()
                   or q in str(p.get("sku_key") or "").lower()
                   or q in str(p.get("supplier_name") or "").lower()
                   or q in str(p.get("supplier_id") or "").lower()]
        counts: dict[str, int] = {}
        for p in pos:
            st = str(p.get("status") or "unknown")
            counts[st] = counts.get(st, 0) + 1
        return AgentResult(
            agent=self.id, action="purchase_orders",
            summary=f"共 {len(pos)} 张采购单（待审批 {counts.get('PENDING_APPROVAL', 0)}、已确认 {counts.get('confirmed', 0)}、已驳回 {counts.get('rejected', 0)}）",
            data={"purchase_orders": pos, "total": len(pos), "status_counts": counts,
                  "note": "采购单保存在系统数据库，记录审批与回执状态。"},
            meta={"engine": "control-plane"},
        )

    def _purchase_order_detail(self, payload: dict[str, Any]) -> AgentResult:
        po_id = str(payload.get("po_id") or payload.get("order_no") or "").strip()
        if not po_id:
            raise AgentError("INVALID_PAYLOAD", "po_id 不能为空")
        order = state_store.get_purchase_order(po_id)
        if not order:
            raise AgentError("NOT_FOUND", f"未找到采购单：{po_id}", 404)
        detail: dict[str, Any] = dict(order)
        run = self._orch.runs.get(str(order.get("run_id") or ""))
        if run:
            repl = run.get("replenishment") if isinstance(run.get("replenishment"), dict) else {}
            detail.update({
                "run_id": run.get("run_id") or detail.get("run_id"),
                "as_of": run.get("as_of"),
                "role": run.get("role"),
                "run_status": run.get("status"),
                "checkpoint": run.get("checkpoint"),
                "stop_reason": run.get("stop_reason"),
                "approval": run.get("approval"),
                "supplier": run.get("supplier"),
                "replenishment": repl,
                "calculation": repl.get("calculation"),
                "arrival": run.get("arrival") or detail.get("payload", {}).get("arrival"),
                "policy_version": repl.get("policy_version"),
            })
        else:
            detail.setdefault("arrival", (detail.get("payload") or {}).get("arrival"))
        return AgentResult(
            agent=self.id, action="purchase_order_detail",
            summary=f"采购单 {detail.get('po_id')}（{detail.get('sku_key') or '—'}）状态 {detail.get('status') or '—'}，审批 {detail.get('approval_status') or '—'}",
            data=detail,
            meta={"engine": "control-plane"},
        )

    def _pending_approvals(self) -> AgentResult:
        runs = self._orch.pending()
        return AgentResult(agent=self.id, action="pending_approvals",
                           summary=f"待审批采购单 {len(runs)} 张",
                           data={"total": len(runs), "runs": runs,
                                 "note": "待审批记录已保存，服务重启后可继续审批；批准/驳回后即离开待审批队列"},
                           meta={"engine": "control-plane", "requires_confirmation": True})

    def _run_pipeline(self, payload: dict[str, Any]) -> AgentResult:
        sku = str(payload.get("sku") or "").strip()
        if not sku:
            raise AgentError("INVALID_PAYLOAD", "sku 不能为空")
        as_of = _as_of(payload)
        key = str(payload.get("idempotency_key") or f"{sku}|{as_of}")
        role = str(payload.get("role") or "planner")
        try:
            inp = self._erp_inputs(sku, key, as_of)
            # FR-028：ERP 写入的权威校验以 ERP 供应商主数据为准（id 集合），每次运行前注入
            self._orch.supplier_master = [{"supplier_id": str(s.get("id") or s.get("supplier_id"))}
                                          for s in ds.load_suppliers()]
            res = self._orch.run(sku_key=sku, as_of=as_of, idempotency_key=key, role=role,
                                 sales_window=inp["sales_window"], inventory=inp["inventory"],
                                 in_transit=inp["in_transit"], rule=inp["rule"],
                                 suppliers=self._erp_suppliers(sku, as_of=as_of), budget_cny=payload.get("budget_cny"),
                                 autonomy=str(payload.get("autonomy") or "semi_auto"),
                                 policy_version=str(payload.get("policy_version") or config.PLATFORM.get("default_policy_version", "v1")))
            res.setdefault("in_transit_source", inp["in_transit_source"])
        except control.PermissionDenied as exc:
            raise AgentError("PERMISSION_DENIED", str(exc), 403)
        except ValueError as exc:
            raise AgentError("INVALID_PAYLOAD", str(exc), 400)
        calc = ((res.get("replenishment") or {}).get("calculation") or {}) if isinstance(res, dict) else {}
        warnings = []
        if calc.get("unverified_inbound_qty"):
            warnings.append(calc.get("in_transit_note") or "存在未验证在途，建议量可能偏高")
        return AgentResult(agent=self.id, action="run_pipeline", summary=f"供应链运行 {res['run_id']}：{res['status']}",
                           data=res, warnings=warnings,
                           meta={"engine": "supply-orchestrator", "requires_confirmation": True})

    def _approve_order(self, payload: dict[str, Any]) -> AgentResult:
        run_id = str(payload.get("run_id") or "").strip()
        actor = str(payload.get("actor") or "采购经理")
        action = str(payload.get("action") or "approve").strip().lower()
        if not run_id:
            raise AgentError("INVALID_PAYLOAD", "run_id 不能为空")
        if action not in ("approve", "reject"):
            raise AgentError("INVALID_PAYLOAD", "action 只能是 approve 或 reject")
        try:
            res = self._orch.approve(run_id, actor, action)
        except control.PermissionDenied as exc:
            raise AgentError("PERMISSION_DENIED", str(exc), 403)
        except (control.ApprovalStateError, KeyError, ValueError) as exc:
            raise AgentError("APPROVAL_STATE_ERROR", str(exc), 400)
        return AgentResult(agent=self.id, action="approve_order", summary=f"审批结果：{res['status']}",
                           data=res, meta={"engine": "approval-state-machine"})

    def _resume_run(self, payload: dict[str, Any]) -> AgentResult:
        run_id = str(payload.get("run_id") or "").strip()
        if not run_id:
            raise AgentError("INVALID_PAYLOAD", "run_id 不能为空")
        raw_as_of = payload.get("as_of")
        as_of = None
        if raw_as_of not in (None, ""):
            as_of = _valid_date(raw_as_of)
            if not as_of:
                raise AgentError("INVALID_PAYLOAD", "as_of 必须是合法的 YYYY-MM-DD 日期")
        try:
            res = self._orch.resume(run_id, str(payload.get("role") or "planner"), as_of=as_of)
        except control.PermissionDenied as exc:
            raise AgentError("PERMISSION_DENIED", str(exc), 403)
        except KeyError as exc:
            raise AgentError("NOT_FOUND", str(exc), 404)
        return AgentResult(agent=self.id, action="resume_run", summary=f"恢复运行 {run_id}：{res['status']}",
                           data=res, meta={"engine": "checkpoint-resume"})

    # ==================================================================
    def _build(self, force: bool = False) -> dict:
        products = ds.product_map(force)
        inv = ds.load_inventory(force)
        balances = ds.load_balances(force)
        repl = ds.load_replenishment(force)
        today = _today()
        repl_by: dict[str, list[dict]] = {}
        for r in repl:
            repl_by.setdefault(str(r.get("sku") or "").strip(), []).append(r)

        agg: dict[str, dict] = {}

        def ensure(sku: str) -> dict:
            if sku not in agg:
                p = products.get(sku) or {}
                agg[sku] = {
                    "sku": sku, "name": p.get("name") or sku, "category": p.get("category") or "",
                    "brand": p.get("brand") or "", "material": p.get("material") or "",
                    "cost": _num(p.get("cost")), "price": _num(p.get("price")),
                    "product_moq": int(_num(p.get("moq"))), "product_lead_days": int(_num(p.get("procurement_lead_days"))),
                    "supplier_name": p.get("supplier_name") or "", "product_status": p.get("status") or "",
                    "stock": 0.0, "available": 0.0, "local": 0.0, "fba": 0.0, "overseas": 0.0, "other": 0.0,
                    "reserved": 0.0, "defective": 0.0, "unavailable_other": 0.0,
                    "warehouses": [], "rows": 0, "_seen_wh": set(),
                }
            return agg[sku]

        for it in inv:
            sku = str(it.get("sku") or "").strip()
            if not sku:
                continue
            a = ensure(sku)
            qty = _num(it.get("quantity"))
            av = _num(it.get("available"))
            a["stock"] += qty
            a["available"] += av
            a["reserved"] += max(0.0, qty - av)
            sc = it.get("_scope") or "local"
            a[sc] = a.get(sc, 0.0) + qty
            a["rows"] += 1
            wh = it.get("warehouse_name") or ("FBA仓" if sc == "fba" else "海外仓" if sc == "overseas" else "本地仓" if sc == "local" else "其他仓")
            if wh not in a["_seen_wh"]:
                a["_seen_wh"].add(wh)
                a["warehouses"].append({"name": wh, "scope": sc})

        for b in balances:
            sku = str(b.get("sku") or "").strip()
            if not sku:
                continue
            a = ensure(sku)
            a["defective"] += _num(b.get("defective"))
            a["unavailable_other"] += _num(b.get("unavailable_other"))

        for sku, lst in repl_by.items():
            a = ensure(sku)
            # 同 SKU 多店铺/多历史版本：按店铺取最新行后再聚合，避免历史版本重复累计或只取单店铺
            latest = _latest_repl_by_store(lst)
            rep = sorted(latest, key=lambda r: (-_urgency_rank(r.get("urgency")), -_num(r.get("suggested_qty"))))[0]
            a["urgency"] = rep.get("urgency")
            a["urgency_group"] = classify_urgency(rep.get("urgency"))
            a["urgency_label"] = GROUP_META[a["urgency_group"]]["label"]
            a["urgency_tone"] = GROUP_META[a["urgency_group"]]["tone"]
            a["repl_suggested_qty"] = int(sum(_num(r.get("suggested_qty")) for r in latest))
            a["repl_count"] = len(latest)
            a["daily_sales"] = round(sum(_num(r.get("daily_sales")) for r in latest
                                         if r.get("daily_sales") not in (None, "")), 3)
            lead_vals = [int(_num(r.get("lead_days"))) for r in latest if r.get("lead_days") not in (None, "")]
            safety_vals = [int(_num(r.get("safety_days"))) for r in latest if r.get("safety_days") not in (None, "")]
            moq_vals = [int(_num(r.get("moq"))) for r in latest if r.get("moq") not in (None, "")]
            moq_vals = [v for v in moq_vals if v > 0]
            a["lead_days"] = max(lead_vals) if lead_vals else 0
            a["safety_days"] = max(safety_vals) if safety_vals else 0
            a["moq"] = max(moq_vals) if moq_vals else 0
            a["inbound"] = sum(_row_inbound(r) for r in latest)
            a["status_text"] = rep.get("status_text") or ""
            a["stockout_date"] = rep.get("stockout_date")
            a["suggested_purchase_date"] = rep.get("suggested_purchase_date")
            a["store_name"] = rep.get("store_name") or ""
            a["repl_recommendation_no"] = rep.get("recommendation_no")
            a["stockout_overdue"] = bool(a["stockout_date"] and str(a["stockout_date"])[:10] < today and a["repl_suggested_qty"] > 0)
            a["urgent_rank"] = _urgency_rank(rep.get("urgency"))

        skus = []
        for sku, a in agg.items():
            a.pop("_seen_wh", None)
            daily = a.get("daily_sales", 0.0)
            inbound = a.get("inbound", 0.0)
            position = a["available"] + inbound
            coverage = round(position / daily, 1) if daily and daily > 0 else None
            lead = a.get("lead_days") or a.get("product_lead_days") or 0
            safety = a.get("safety_days") or 0
            health = stock_health(daily, coverage, lead, safety)
            a["position"] = round(position, 1)
            a["coverage_days"] = coverage
            a["health"] = health
            a["health_label"] = STOCK_META[health]["label"]
            a["health_tone"] = STOCK_META[health]["tone"]
            a["stock_value"] = round(a["stock"] * a["cost"], 2)
            a["stock"] = int(a["stock"]); a["available"] = int(a["available"]); a["local"] = int(a["local"])
            a["fba"] = int(a["fba"]); a["overseas"] = int(a["overseas"]); a["other"] = int(a["other"]); a["reserved"] = int(a["reserved"])
            a["defective"] = int(a["defective"]); a["unavailable_other"] = int(a["unavailable_other"])
            a["urgency_group"] = a.get("urgency_group", "other")
            a["urgency_label"] = a.get("urgency_label", "未分级")
            a["urgency_tone"] = a.get("urgency_tone", "neutral")
            a["repl_suggested_qty"] = a.get("repl_suggested_qty", 0)
            a["urgent_rank"] = a.get("urgent_rank", 0)
            a["warehouse_count"] = len(a.get("warehouses", []))
            skus.append(a)
        skus.sort(key=lambda x: (-x["urgent_rank"], -(x.get("repl_suggested_qty") or 0), -(x.get("stock_value") or 0)))
        return {"skus": skus, "repl": repl, "repl_by": repl_by, "products": products, "today": today}

    # ==================================================================
    def _inventory(self, payload: dict[str, Any]) -> AgentResult:
        q = str(payload.get("q") or "").strip().lower()
        try:
            ctx = self._build()
        except ERPError as exc:
            raise AgentError("DATA_UNAVAILABLE", f"ERP 库存数据暂不可用：{exc.message}", 503)
        skus = ctx["skus"]
        if q:
            skus = [s for s in skus if q in s["sku"].lower() or q in s["name"].lower() or q in s["category"].lower()]
        counts_health = {k: 0 for k in STOCK_META}
        counts_group = {k: 0 for k in GROUP_META}
        for s in skus:
            counts_health[s["health"]] += 1
            counts_group[s["urgency_group"]] += 1
        total_qty = sum(s["stock"] for s in skus)
        total_available = sum(s["available"] for s in skus)
        total_reserved = sum(s["reserved"] for s in skus)
        total_defective = sum(s["defective"] for s in skus)
        total_value = round(sum(s["stock_value"] for s in skus), 2)
        urgent = [s for s in skus if s["urgency_group"] == "urgent"]
        risk = [s for s in skus if s["health"] == "stockout_risk"]
        high = [s for s in skus if s["health"] == "high"]
        alerts = []
        for s in sorted(risk, key=lambda x: (x["coverage_days"] if x["coverage_days"] is not None else 999, -(x.get("repl_suggested_qty") or 0)))[:6]:
            alerts.append({"sku": s["sku"], "name": s["name"], "level": "high", "label": "断货风险",
                           "detail": f"可用+在途 {s['position']:.0f} 件，日均 {s['daily_sales']} 件，仅可支撑 {s['coverage_days']} 天（交期 {s['lead_days'] or s['product_lead_days']} 天）"})
        for s in sorted([x for x in urgent if x["health"] != "stockout_risk"], key=lambda x: -(x.get("repl_suggested_qty") or 0))[:4]:
            alerts.append({"sku": s["sku"], "name": s["name"], "level": "medium", "label": "ERP 紧急补货建议",
                           "detail": f"紧急度「{s.get('urgency')}」，建议补货 {s['repl_suggested_qty']} 件，状态：{s.get('status_text') or '—'}"})
        if len(alerts) < 8:
            for s in high[:3]:
                alerts.append({"sku": s["sku"], "name": s["name"], "level": "low", "label": "库存偏高",
                               "detail": f"可用+在途 {s['position']:.0f} 件，可支撑 {s['coverage_days']} 天，建议控制补货"})
        inv_all = ds.load_inventory()
        inv_rows = len(inv_all)
        scope_qty = {"local": int(sum(s["local"] for s in skus)), "fba": int(sum(s["fba"] for s in skus)),
                     "overseas": int(sum(s["overseas"] for s in skus)), "other": int(sum(s["other"] for s in skus))}
        summary = {
            "sku_count": len(skus), "total_qty": int(total_qty), "available": int(total_available),
            "reserved": int(total_reserved), "defective": int(total_defective),
            "stock_value": total_value, "inventory_rows": inv_rows, "scope_qty": scope_qty,
            "health_counts": counts_health, "group_counts": counts_group,
            "urgent_count": counts_group["urgent"], "risk_count": counts_health["stockout_risk"],
            "health_labels": {k: v["label"] for k, v in STOCK_META.items()},
            "group_labels": {k: v["label"] for k, v in GROUP_META.items()},
        }
        text = (f"共 {summary['sku_count']} 个 SKU、库存 {summary['total_qty']:,} 件（可用 {summary['available']:,} 件，锁定/预留 {summary['reserved']:,} 件，"
                f"次品 {summary['defective']:,} 件），库存货值约 {summary['stock_value']:,.0f} 元；ERP 紧急补货建议 {summary['urgent_count']} 个 SKU，"
                f"断货风险 {summary['risk_count']} 个。")
        return AgentResult(
            agent=self.id, action="inventory_overview", summary=text,
            data={"skus": skus, "summary": summary, "alerts": alerts,
                  "meta": {"scope": "local + fba + overseas", "as_of": config.now().strftime("%Y-%m-%d %H:%M"),
                           "data_source": "ERP /api/v1/inventory + stock/balances + replenishment + products"}},
            evidence=[{"source": "ERP 库存", "ref": "/api/v1/inventory", "detail": f"local+fba+overseas 共 {inv_rows} 条批次记录"},
                      {"source": "ERP 批次质量", "ref": "/api/v1/stock/balances", "detail": f"{len(ctx['repl'])} 条补货建议参与健康度计算"},
                      {"source": "ERP 补货建议", "ref": "/api/v1/replenishment", "detail": "日均销量 / 交期 / 安全天数 / 建议量"}],
            meta={"engine": "erp-data", "cache": ds.cache_info()},
            warnings=["可用天数按 ERP 补货建议的日均销量与「可用库存 + 在途」估算，不含未同步的销售波动"] if skus else [],
        )

    # ==================================================================
    def _replen(self, payload: dict[str, Any]) -> AgentResult:
        group_filter = str(payload.get("group") or "").strip().lower() or None
        try:
            ctx = self._build()
        except ERPError as exc:
            raise AgentError("DATA_UNAVAILABLE", f"ERP 补货数据暂不可用：{exc.message}", 503)
        products = ctx["products"]
        today = ctx["today"]
        plan = []
        # 同一 SKU 可能保留多天历史补货建议：按店铺取最新一行，避免把历史版本当当前建议展示/累计
        grouped: dict[str, list[dict[str, Any]]] = {}
        for r0 in ctx["repl"]:
            grouped.setdefault(str(r0.get("sku") or "").strip(), []).append(r0)
        current_rows: list[dict[str, Any]] = []
        for rows in grouped.values():
            current_rows.extend(_latest_repl_by_store(rows))
        for r in current_rows:
            sku = str(r.get("sku") or "").strip()
            p = products.get(sku) or {}
            grp = classify_urgency(r.get("urgency"))
            if group_filter and grp != group_filter:
                continue
            daily = _num(r.get("daily_sales"))
            lead = int(_num(r.get("lead_days")))
            safety = int(_num(r.get("safety_days")))
            moq = int(_num(r.get("moq"))) or int(_num(p.get("moq")))
            available = sum(_num(r.get(k)) for k in ("local_available", "fba_available", "overseas_available"))
            inbound = _row_inbound(r)
            position = available + inbound
            target = daily * (lead + safety) if (daily > 0 and (lead + safety) > 0) else None
            domain_qty = None
            if target is not None and moq > 0:
                gap = target - position
                domain_qty = int(max(0, math.ceil(gap / moq) * moq))
            erp_qty = int(_num(r.get("suggested_qty")))
            moq_ok = None if (moq <= 0 or erp_qty <= 0) else (erp_qty % moq == 0)
            diff = (erp_qty - domain_qty) if domain_qty is not None else None
            coverage = round(position / daily, 1) if daily > 0 else None
            stockout_overdue = bool(r.get("stockout_date") and str(r.get("stockout_date"))[:10] < today and erp_qty > 0)
            cost = _num(p.get("cost"))
            est_cost = round(erp_qty * cost, 2)
            if grp == "urgent":
                advice = "紧急：交期前存在断货风险，建议立即确认供应商并下单（需人工确认）"
            elif grp == "watch":
                advice = "关注：库存接近安全线，建议结合在途与交期安排采购"
            elif grp == "healthy":
                advice = "充足：当前库存可覆盖交期与安全天数，无需补货"
            else:
                advice = "未分级：ERP 紧急度字段非标准值，建议人工复核"
            if stockout_overdue:
                advice += "；预计断货日已早于今天，需优先处理"
            if moq_ok is False:
                advice += f"；ERP 建议量 {erp_qty} 不是 MOQ {moq} 的整数倍"
            plan.append({
                "recommendation_no": r.get("recommendation_no"), "sku": sku, "name": p.get("name") or sku,
                "category": p.get("category") or "", "store_name": r.get("store_name") or "",
                "urgency": r.get("urgency") or "", "urgency_group": grp, "urgency_label": GROUP_META[grp]["label"],
                "urgency_tone": GROUP_META[grp]["tone"], "status_text": r.get("status_text") or "",
                "daily_sales": round(daily, 3), "lead_days": lead, "safety_days": safety, "moq": moq,
                "local_available": r.get("local_available"), "fba_available": r.get("fba_available"),
                "overseas_available": r.get("overseas_available"), "inbound": inbound, "position": round(position, 1),
                "coverage_days": coverage, "erp_suggested_qty": erp_qty, "domain_suggested_qty": domain_qty,
                "suggested_diff": diff, "moq_ok": moq_ok, "stockout_date": r.get("stockout_date"),
                "suggested_purchase_date": r.get("suggested_purchase_date"), "stockout_overdue": stockout_overdue,
                "unit_cost": cost, "estimated_cost": est_cost, "advice": advice,
            })
        plan.sort(key=lambda x: (-{"urgent": 4, "watch": 3, "healthy": 2, "other": 1}[x["urgency_group"]],
                                 -(x["erp_suggested_qty"] or 0)))
        counts = {k: sum(1 for x in plan if x["urgency_group"] == k) for k in GROUP_META}
        positive = [x for x in plan if x["erp_suggested_qty"] > 0]
        moq_bad = [x for x in plan if x["moq_ok"] is False]
        overdue = [x for x in plan if x["stockout_overdue"]]
        calc_diff = [x for x in plan if x["suggested_diff"] not in (None, 0)]
        summary = {
            "total": len(plan), "by_group": counts,
            "suggested_skus": len(positive), "total_suggested_qty": sum(x["erp_suggested_qty"] for x in positive),
            "estimated_cost": round(sum(x["estimated_cost"] for x in positive), 2),
            "moq_mismatch": len(moq_bad), "stockout_overdue": len(overdue), "calc_diff": len(calc_diff),
            "status_counts": _count(plan, "status_text"),
            "coverage_known": sum(1 for x in plan if x["coverage_days"] is not None),
            "requires_confirmation": True,
        }
        text = (f"共 {summary['total']} 条 ERP 补货建议：紧急 {counts['urgent']} 条、关注 {counts['watch']} 条、充足 {counts['healthy']} 条、未分级 {counts['other']} 条；"
                f"{summary['suggested_skus']} 个 SKU 有建议补货量，合计 {summary['total_suggested_qty']:,} 件、预计采购金额 {summary['estimated_cost']:,.0f} 元；"
                f"MOQ 不匹配 {summary['moq_mismatch']} 条、断货日已过 {summary['stockout_overdue']} 条。全部为建议，需人工确认后下单。")
        return AgentResult(
            agent=self.id, action="replenishment_plan", summary=text,
            data={"plan": plan, "summary": summary,
                  "formula": "独立复核口径：目标库存 = 日均销量 ×（采购交期 + 安全天数）；参考补货量 = 按 MOQ 向上取整(目标库存 − 可用库存 − 在途)；同时校验 ERP 建议量是否为 MOQ 整数倍",
                  "as_of": today},
            evidence=[{"source": "ERP 补货建议", "ref": "/api/v1/replenishment", "detail": f"{len(current_rows)} 条当前建议（按店铺最新行）"},
                      {"source": "ERP 商品主数据", "ref": "/api/v1/products", "detail": "采购成本 / MOQ / 交期"}],
            warnings=["「独立复核口径」为本系统按 ERP 字段重算的参考值，仅用于发现 ERP 建议量与 MOQ/覆盖天数的偏差；不替代 ERP 建议",
                      "系统不会创建采购单或修改 ERP 数据"],
            meta={"engine": "erp-data", "requires_confirmation": True, "cache": ds.cache_info()},
        )

    # ==================================================================
    def _logistics(self, payload: dict[str, Any]) -> AgentResult:
        today = _today()
        try:
            shipments = ds.load_shipments()
            transfers = ds.load_transfers()
            pos = ds.load_purchase_orders()
            dash = ds.load_dashboard()
        except ERPError as exc:
            raise AgentError("DATA_UNAVAILABLE", f"ERP 物流/采购数据暂不可用：{exc.message}", 503)

        ship_counts = _count(shipments, "status_text")
        pending_ships = [s for s in shipments if (s.get("status_text") or "") not in DONE_SHIPMENT]
        overdue_eta = []
        for s in shipments:
            eta = s.get("expected_arrival_date")
            if not eta or (s.get("status_text") or "") in DONE_SHIPMENT:
                continue
            if str(eta)[:10] < today:
                overdue_eta.append(s)
        overdue_eta.sort(key=lambda s: str(s.get("expected_arrival_date") or ""))
        eta_rows = [{
            "shipment_id": s.get("shipment_id"), "shipment_name": s.get("shipment_name") or "",
            "shipment_type": s.get("shipment_type") or "", "warehouse_name": s.get("warehouse_name") or "",
            "destination": s.get("destination") or "", "carrier": s.get("carrier") or "",
            "status_text": s.get("status_text") or "", "amazon_status": s.get("amazon_status") or "",
            "tracking_no": s.get("tracking_no") or "", "expected_ship_date": _date_only(s.get("expected_ship_date")),
            "expected_arrival_date": _date_only(s.get("expected_arrival_date")), "received_qty": int(_num(s.get("received_qty"))),
            "overdue_days": _days_between(str(s.get("expected_arrival_date"))[:10], today),
        } for s in overdue_eta[:12]]

        transfer_states = _count(transfers, "state")
        in_transit_transfers = [t for t in transfers if (t.get("state") not in ("received", "cancelled")) or _num(t.get("in_transit_quantity")) > 0]
        transfer_rows = [{"order_sn": t.get("order_sn"), "warehouse_name": t.get("warehouse_name"),
                          "destination_name": t.get("destination_name"), "state": t.get("state"),
                          "quantity": int(_num(t.get("quantity"))), "in_transit_quantity": int(_num(t.get("in_transit_quantity"))),
                          "created_at": t.get("created_at"), "received_at": t.get("received_at")} for t in in_transit_transfers[:10]]

        po_counts = _count(pos, "status_text")
        po_overdue = []
        for p in pos:
            if (p.get("status_text") or "") != "待到货":
                continue
            arr = p.get("planned_arrival")
            if arr and str(arr)[:10] < today:
                po_overdue.append(p)
        po_overdue.sort(key=lambda p: str(p.get("planned_arrival") or ""))
        po_rows = [{"order_sn": p.get("order_sn"), "supplier_name": p.get("supplier_name") or "",
                    "status_text": p.get("status_text") or "", "amount": _num(p.get("amount")),
                    "purchase_currency": p.get("purchase_currency") or "", "planned_arrival": _date_only(p.get("planned_arrival")),
                    "overdue_days": _days_between(str(p.get("planned_arrival"))[:10], today),
                    "pending_qty": int(_num(p.get("pending_qty"))), "received_qty": int(_num(p.get("received_qty"))),
                    "warehouse_name": p.get("warehouse_name") or ""} for p in po_overdue[:12]]
        pending_receive = [p for p in pos if (p.get("status_text") or "") in ("待到货", "部分入库")]
        cards = dash.get("cards") or {}
        summary = {
            "shipment_total": len(shipments), "shipment_status_counts": ship_counts,
            "pending_shipments": len(pending_ships), "in_transit_shipments": ship_counts.get("运输中", 0),
            "overdue_eta_count": len(overdue_eta), "eta_known": sum(1 for s in shipments if s.get("expected_arrival_date")),
            "transfer_total": len(transfers), "transfer_states": transfer_states, "in_transit_transfers": len(in_transit_transfers),
            "po_total": len(pos), "po_status_counts": po_counts, "po_pending_receive": len(pending_receive),
            "po_waiting_arrival": po_counts.get("待到货", 0), "po_overdue_count": len(po_overdue),
            "po_pending_approval": po_counts.get("待审核", 0), "po_pending_submit": po_counts.get("待提交", 0),
            "pending_approvals": cards.get("pending_approvals"), "as_of": today,
        }
        text = (f"货件 {summary['shipment_total']} 个：待配货/待发货 {summary['pending_shipments']} 个、运输中 {summary['in_transit_shipments']} 个、"
                f"ETA 已超期 {summary['overdue_eta_count']} 个；调拨单 {summary['transfer_total']} 张（在途 {summary['in_transit_transfers']} 张）；"
                f"采购单 {summary['po_total']} 张：待到货 {summary['po_waiting_arrival']} 张（其中计划到货日已过 {summary['po_overdue_count']} 张）、"
                f"待审核 {summary['po_pending_approval']} 张、待提交 {summary['po_pending_submit']} 张。")
        return AgentResult(
            agent=self.id, action="logistics_coordination", summary=text,
            data={"summary": summary, "shipment_status": _status_breakdown(ship_counts),
                  "overdue_shipments": eta_rows, "transfers": transfer_rows,
                  "po_status": _status_breakdown(po_counts), "overdue_purchase_orders": po_rows},
            evidence=[{"source": "ERP 货件", "ref": "/api/v1/shipments", "detail": f"{len(shipments)} 个货件"},
                      {"source": "ERP 调拨", "ref": "/api/v1/stock/transfers", "detail": f"{len(transfers)} 张调拨单"},
                      {"source": "ERP 采购单", "ref": "/api/v1/purchase-orders", "detail": f"{len(pos)} 张采购单"},
                      {"source": "ERP 仪表盘", "ref": "/api/v1/dashboard", "detail": "待审批数量"}],
            warnings=["「超期」按系统当前日期与货件预计到达日 / 采购单计划到货日比较；货件状态与 ETA 由 ERP 账套维护",
                      "协同建议不自动催货、不改期、不创建采购单"],
            meta={"engine": "erp-data", "requires_confirmation": True, "cache": ds.cache_info()},
        )


def _count(items: list[dict], key: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for it in items:
        k = str(it.get(key) or "未填写")
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def _status_breakdown(counts: dict[str, int]) -> list[dict]:
    total = sum(counts.values()) or 1
    return [{"status": k, "count": v, "share": round(v / total * 100, 1)} for k, v in counts.items()]


def _date_only(v):
    return str(v)[:10] if v else None


def _days_between(d_from: str, d_to: str) -> int:
    try:
        return (datetime.fromisoformat(d_to).date() - datetime.fromisoformat(d_from).date()).days
    except Exception:  # noqa: BLE001
        return 0
