# -*- coding: utf-8 -*-
"""财务对账 Agent（真实数据版）。

数据来源（ERP OpenAPI，只读）：
- /api/v1/accounts-payable（应付账款，全量 1565 笔）+ /api/v1/purchase-orders（全量 1565 张）
- /api/v1/accounts-receivable（应收账款：CNY 全量 95 笔 + USD 最新 300 笔抽样；全量约 115 万笔不拉取）
- /api/v1/commercial-invoices（商业发票 547 张）
- /api/v1/exchange-rates、/api/v1/exchange-rates/history（汇率与逐单汇率证据抽样）
- /api/v1/sales-report（kind=sales / profit，服务端汇总口径）

所有核对结果仅为差异定位与处理建议，不调账、不修改任何 ERP 数据。
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from concurrent.futures import ThreadPoolExecutor
import re
import uuid
from typing import Any

from shared.infrastructure import config
from shared.infrastructure.erp import ERPError
from contracts.agent import AgentError, AgentResult
from contexts.finance.domain import profit as profit_mod
from contexts.finance.infrastructure import repository as ds

AR_SAMPLE_SIZE = 300
_TOL = Decimal("0.01")


def _f(v, default=0.0) -> float:
    try:
        if v is None or v == "":
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def _D(v) -> Decimal:
    """FR-045：金额运算统一 Decimal（无效值不静默当完整金额，按 0 仅用于容错展示）。"""
    return profit_mod.D(v)


def _close(a, b, tol: Decimal = _TOL) -> bool:
    return abs(_D(a) - _D(b)) <= tol


def _fsum(items: list[dict], key: str) -> float:
    return float(round(sum((_D(x.get(key)) for x in (items or [])), Decimal("0")), 2))


def _money(v) -> float:
    return float(round(_D(v), 2))


def _dec_opt(v) -> Decimal | None:
    return profit_mod.parse_decimal(v)


def _money_opt(v) -> float | None:
    d = _dec_opt(v)
    return float(d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) if d is not None else None


def _period_range(payload: dict[str, Any], default_recent: bool = True) -> tuple[str, str, str | None]:
    """解析 period(YYYY-MM) 或 date_from/date_to；缺省时取最近有数据月份。"""
    period = str(payload.get("period") or "").strip()
    if period:
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period):
            raise AgentError("INVALID_PAYLOAD", "period 格式必须为 YYYY-MM")
        y, m = int(period[:4]), int(period[5:7])
        start = date(y, m, 1)
        end = (date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)) - timedelta(days=1)
        return start.isoformat(), end.isoformat(), period
    df = str(payload.get("date_from") or "").strip()
    dt = str(payload.get("date_to") or "").strip()
    if df or dt:
        try:
            start = date.fromisoformat(df)
            end = date.fromisoformat(dt)
        except ValueError as exc:
            raise AgentError("INVALID_PAYLOAD", "date_from / date_to 必须为 YYYY-MM-DD") from exc
        if start > end:
            raise AgentError("INVALID_PAYLOAD", "date_from 不能晚于 date_to")
        return start.isoformat(), end.isoformat(), None
    if default_recent:
        try:
            _, _, latest = ds.recent_window()
            y, m = int(latest[:4]), int(latest[5:7])
            start = date(y, m, 1)
            end = (date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)) - timedelta(days=1)
            return start.isoformat(), end.isoformat(), latest
        except Exception:  # noqa: BLE001
            pass
    raise AgentError("INVALID_PAYLOAD", "需要 period(YYYY-MM) 或 date_from/date_to")


class FinanceService:
    """利润与对账应用服务（由 interface.agent.FinanceAgent 暴露）。"""
    id = "finance"
    name = "利润与对账 Agent"
    role = "口径 · 利润桥 · 差异取证"
    tagline = "四类口径 · 贡献利润桥 · 可回溯差异清单"
    description = "先核口径、再拆要素、最后解释差异：区分订单额/净实收/贡献利润/结算并附扣费范围表，Decimal 定点数计算利润桥，校验汇率方向与来源（缺失即停），输出可回溯差异表与敏感性分析；基于 ERP 真实应付/应收/发票/汇率数据定位差异，不替代会计确认。"
    icon = "ledger"
    entry_action = "reconcile"
    actions = {
        "reconcile": {"label": "执行对账", "description": "应付全量 + 应收 CNY 全量 + 应收 USD 抽样 + 发票 + 汇率 + 销售报表核对", "params": {}},
        "sku_performance": {"label": "SKU 订单与利润", "description": "按 SKU 和下单日期查询 ERP 订单明细与贡献利润"},
        "sku_profit_bridge": {"label": "SKU 利润桥（economics）", "description": "按 SKU + 周期读取 sales-orders.economics 逐单经济快照汇总利润桥（fee 合并、历史汇率、缺失不按0）", "params": {"sku": "如 TEE-RD-XL", "period": "YYYY-MM，如 2026-09", "store_name": "可选", "ad_fee": "可选店铺级广告费"}},
        "settlement_reconcile": {"label": "结算对账（订单 vs 应收）", "description": "订单毛额 economics.gross_cents vs ERP 应收 due_amount 对账，差异/未匹配/退款单分流/待核实", "params": {"period": "YYYY-MM 或 date_from/date_to", "sku": "可选", "store_name": "可选", "max_orders": "最多核对订单数"}},
        "order_check": {"label": "单笔核对", "description": "按销售订单号或采购单号，核对订单 / 应收(应付) / 退货 / 发票", "params": {"order_no": "如 CS-DEMO-20261119-001 或 RPL-20261214-drf_eb477970"}},
        "profit_bridge": {"label": "利润桥", "description": "四类口径与扣费范围表、Decimal 利润桥与贡献率；传 order_no 时读取该订单 economics（FR-042~045）"},
        "fx_convert": {"label": "汇率折算", "description": "按 1 USD = rate CNY 折算 CNY 成本，缺来源/日期即停（FR-044）"},
        "multi_sku_margin": {"label": "多 SKU 合计", "description": "先汇总金额再算贡献率，不对利润率取平均（FR-046）"},
        "sensitivity": {"label": "敏感性分析", "description": "退款/广告/成本单因素 +50 对利润的影响与责任动作（FR-053）"},
        "match_reconcile": {"label": "匹配与差异表", "description": "按订单号+交易类型+币种+周期匹配，检查行膨胀并生成可回溯差异表（FR-048~050）"},
        "evidence_explain": {"label": "证据化解释", "description": "圈出无证据因果词并替换为差异事实与待验证假设（FR-055/056）"},
        "calibers": {"label": "四类口径", "description": "订单额/净实收/贡献利润/结算定义、证据来源与扣费范围表（FR-042）"},
        "refund_cost_reversal": {"label": "退款成本回转", "description": "区分退回可售/残次/仅退款不退货，按检验依据回转成本（FR-052）"},
        "month_end_refresh": {"label": "月末回刷", "description": "按口径版本/业务日期/观察日期重算并保留旧结论变化说明（FR-054）"},
    }

    def handle(self, action: str, payload: dict[str, Any], session_id: str | None) -> AgentResult:
        if action == "reconcile":
            return self._reconcile(payload)
        if action == "sku_performance":
            return self._sku_performance(payload)
        if action == "sku_profit_bridge":
            return self._sku_profit_bridge(payload)
        if action == "settlement_reconcile":
            return self._settlement_reconcile(payload)
        if action == "order_check":
            return self._order_check(payload)
        if action == "profit_bridge":
            return self._profit_bridge(payload)
        if action == "fx_convert":
            return self._fx_convert(payload)
        if action == "multi_sku_margin":
            res = profit_mod.aggregate_multi_sku(payload.get("items") or [])
            return AgentResult(agent=self.id, action=action, summary=f"多 SKU 合计：{res.get('contribution_rate')}%",
                               data=res, meta={"engine": "decimal-profit"})
        if action == "sensitivity":
            base = payload.get("base") or {}
            if not isinstance(base, dict) or base.get("contribution_profit") in (None, ""):
                return AgentResult(agent=self.id, action=action, summary="缺少基准贡献利润，停止敏感性分析",
                                   data={"status": "STOPPED", "stop_reason": "缺少基准贡献利润 contribution_profit",
                                         "items": []}, meta={"engine": "decimal-profit"})
            rows = profit_mod.sensitivity(base, payload.get("delta", 50), payload.get("direction", 1))
            return AgentResult(agent=self.id, action=action, summary="单因素敏感性对比（责任动作不同）",
                               data={"status": "ok", "items": rows}, meta={"engine": "decimal-profit"})
        if action == "match_reconcile":
            res = profit_mod.reconcile_matching(payload.get("orders") or [], payload.get("settlements") or [],
                                                fee_rate_version=payload.get("fee_rate_version"))
            return AgentResult(agent=self.id, action=action, summary=f"匹配 {res['matched_keys']} 组 · 差异 {res['diff_count']} 条",
                               data=res, meta={"engine": "traceable-reconciliation"})
        if action == "evidence_explain":
            res = profit_mod.evidence_explanation(str(payload.get("text") or ""), payload.get("diffs") or [])
            return AgentResult(agent=self.id, action=action, summary="证据化解释校验",
                               data=res, meta={"engine": "evidence-check"})
        if action == "calibers":
            rows = profit_mod.caliber_table(payload.get("sources") if isinstance(payload.get("sources"), dict) else None)
            return AgentResult(agent=self.id, action=action, summary="四类口径定义、证据来源与扣费范围表",
                               data={"items": rows, "calibers": profit_mod.CALIBERS},
                               meta={"engine": "decimal-profit"})
        if action == "refund_cost_reversal":
            res = profit_mod.refund_cost_reversal(
                payload.get("refund_type") or payload.get("type") or "", payload.get("unit_cost"),
                payload.get("quantity", 1), payload.get("restockable_qty"), payload.get("defect_qty"),
                payload.get("inspection_record"), bool(payload.get("cost_approved", True)))
            return AgentResult(agent=self.id, action=action, summary="退款成本回转：" + str(res.get("status")),
                               data=res, warnings=[] if res.get("status") == "ok" else [str(res.get("reason") or "待补证据")],
                               meta={"engine": "decimal-profit", "requires_confirmation": True})
        if action == "month_end_refresh":
            res = profit_mod.month_end_refresh(
                payload.get("original") or payload.get("base") or {}, payload.get("new_adjustments") or payload.get("adjustments") or {},
                str(payload.get("version") or payload.get("caliber_version") or "v1"),
                payload.get("business_date"), payload.get("observed_at"))
            return AgentResult(agent=self.id, action=action, summary=f"月末回刷（{res['caliber_version']}）：{res['change_explanation'][:80]}",
                               data=res, meta={"engine": "decimal-profit", "requires_confirmation": True})
        if action == "review_confirm":
            return self._review_confirm(payload)
        if action == "dispute_evidence":
            return self._dispute_evidence(payload)
        raise AgentError("UNKNOWN_ACTION", action)

    def _sku_performance(self, payload: dict[str, Any]) -> AgentResult:
        sku = str(payload.get("sku") or "").strip()
        if not sku:
            raise AgentError("INVALID_PAYLOAD", "请输入 SKU")
        try:
            start, end = (date.fromisoformat(str(payload.get(key) or "")) for key in ("date_from", "date_to"))
        except ValueError as exc:
            raise AgentError("INVALID_PAYLOAD", "请输入有效的开始和结束日期") from exc
        if start > end:
            raise AgentError("INVALID_PAYLOAD", "开始日期不能晚于结束日期")
        date_from, date_to = start.isoformat(), end.isoformat()
        try:
            window = ds.load_orders_window(date_from, date_to)
        except ERPError as exc:
            raise AgentError("DATA_UNAVAILABLE", f"ERP 订单查询失败：{exc.message}", 503) from exc
        if not window.get("complete"):
            raise AgentError("DATA_UNAVAILABLE", "ERP 未返回该时段的完整订单，请缩小日期范围后重试", 503)
        orders = []
        for order in window["items"]:
            order_date = str(order.get("order_time") or "")[:10]
            if not date_from <= order_date <= date_to:
                continue
            lines = [line for line in order.get("item_list") or [] if line.get("sku") == sku]
            if not lines:
                continue
            quantity = sum((profit_mod.D(line.get("quantity")) for line in lines), Decimal(0))
            subtotal = None
            if all(line.get("unit_price") not in (None, "") for line in lines):
                subtotal = sum((profit_mod.D(line["unit_price"]) * profit_mod.D(line.get("quantity")) for line in lines), Decimal(0))
            orders.append({
                "order_no": order.get("order_sn"), "order_date": order_date,
                "store": order.get("store_name"), "status": order.get("status_text"),
                "currency": order.get("currency"), "quantity": float(quantity),
                "sku_subtotal": profit_mod.fmt(subtotal) if subtotal is not None else None,
            })
        orders.sort(key=lambda order: order["order_date"], reverse=True)

        profit = {"currency": "USD", "amount": None, "order_count": None,
                  "missing_detail_count": None, "status": "unavailable", "message": "ERP 利润报表未提供完整的口径或金额"}
        try:
            report = ds.load_sku_profit(sku, date_from, date_to)
        except ERPError:
            profit["message"] = "ERP 利润报表暂不可用，可重新查询"
        else:
            profit["order_count"] = report.get("source_count")
            for metric in report.get("metrics") or []:
                if not isinstance(metric, (list, tuple)) or len(metric) < 3 or metric[0] != "贡献利润（USD）":
                    continue
                _, value, note = metric[:3]
                missing = re.search(r"缺明细\s*(\d+)\s*单", str(note))
                if missing:
                    profit["missing_detail_count"] = int(missing[1])
                if profit["order_count"] == 0:
                    profit.update(status="empty", message="该时段利润报表暂无订单")
                elif profit["missing_detail_count"]:
                    profit.update(status="incomplete", message=f"ERP 有 {profit['missing_detail_count']} 单缺少利润明细")
                elif profit["missing_detail_count"] == 0 and profit["order_count"]:
                    try:
                        amount = Decimal(str(value).replace(",", ""))
                        if amount.is_finite():
                            profit.update(status="ok", amount=profit_mod.fmt(amount), message="")
                    except InvalidOperation:
                        pass
                break
        summary = f"{sku} 在 {date_from} 至 {date_to} 共匹配 {len(orders)} 笔订单"
        return AgentResult(
            agent=self.id, action="sku_performance", summary=summary,
            data={"sku": sku, "date_from": date_from, "date_to": date_to, "orders": orders,
                  "order_count": len(orders), "profit": profit,
                  "missing_order_range": ({"sku": sku, "date_from": date_from, "date_to": date_to,
                                           "missing_detail_count": profit.get("missing_detail_count")}
                                          if profit.get("missing_detail_count") else None)},
            evidence=[{"source": "ERP 销售订单", "ref": "/api/v1/sales-orders", "detail": "按下单日期取数并精确匹配商品行 SKU"},
                      {"source": "ERP 利润报表", "ref": "/api/v1/sales-report", "detail": "按 SKU 和日期汇总，含退款与平台费用，未扣广告、头程和管理费"}],
            meta={"engine": "erp-reports"},
        )

    def _sku_profit_bridge(self, payload: dict[str, Any]) -> AgentResult:
        sku = str(payload.get("sku") or "").strip()
        if not sku:
            raise AgentError("INVALID_PAYLOAD", "sku 不能为空")
        date_from, date_to, period = _period_range(payload)
        store_name = str(payload.get("store_name") or "").strip()
        max_items = int(payload.get("max_items") or 2000)
        if isinstance(payload.get("orders"), list):
            res = {"items": list(payload["orders"]), "total": len(payload["orders"]),
                   "matched_total": len(payload["orders"]), "source_total": len(payload["orders"]),
                   "complete": True, "source": "payload(demo)"}
            orders = [o for o in res["items"] if any(
                str(i.get("sku") or "").strip().casefold() == sku.casefold() for i in (o.get("item_list") or []))]
            res["items"] = orders
            res["matched_total"] = len(orders)
        else:
            try:
                res = ds.load_sales_orders_for_sku(sku, date_from, date_to, max_items=max_items)
            except ERPError as exc:
                raise AgentError("DATA_UNAVAILABLE", f"ERP 销售订单暂不可用：{exc.message}", 503) from exc
            orders = list(res.get("items") or [])
        if store_name:
            orders = [o for o in orders if store_name.casefold() in str(o.get("store_name") or "").casefold()]
        ad_fee = payload.get("ad_fee")
        ad_basis = payload.get("ad_fee_basis")
        ad_status = payload.get("ad_fee_status")
        if ad_fee in (None, "") and orders:
            stores = sorted({str(o.get("store_name") or "").strip() for o in orders if str(o.get("store_name") or "").strip()})
            months: list[str] = []
            try:
                sy, sm = int(date_from[:4]), int(date_from[5:7])
                ey, em = int(date_to[:4]), int(date_to[5:7])
                while (sy, sm) <= (ey, em):
                    months.append(f"{sy:04d}-{sm:02d}")
                    sm += 1
                    if sm > 12:
                        sy += 1
                        sm = 1
            except (ValueError, TypeError):
                months = []
            if len(stores) == 1 and months:
                try:
                    currencies = {str(o.get("currency") or "").upper() for o in orders if o.get("currency")}
                    total = Decimal("0")
                    matched_rows = 0
                    currency_mismatch = False
                    for month in months:
                        traffic = ds.load_ad_traffic(month, dimension="keywords")
                        for row in traffic.get("items") or []:
                            cname = str(row.get("campaign_name") or "")
                            if stores[0].casefold() not in cname.casefold():
                                continue
                            rcur = str(row.get("currency") or "").upper()
                            if currencies and rcur and rcur not in currencies:
                                currency_mismatch = True
                                continue
                            if row.get("spend_cents") not in (None, ""):
                                total += _D(row.get("spend_cents")) / Decimal("100")
                                matched_rows += 1
                            elif row.get("spend") not in (None, ""):
                                total += _D(row.get("spend"))
                                matched_rows += 1
                    if matched_rows and not currency_mismatch:
                        ad_fee = float(total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
                        ad_basis = (f"店铺级：{stores[0]} {date_from}~{date_to} 广告花费合计"
                                    f"（{', '.join(months)}，campaign 名称匹配，非单 SKU 精确分摊）")
                        ad_status = "已扣（店铺级）"
                    else:
                        ad_basis = f"店铺 {stores[0]} {date_from}~{date_to} 未匹配到同币种广告花费，标记未知/未分摊"
                except ERPError:
                    ad_basis = "ERP 广告明细接口暂不可用，广告费标记未知/未分摊"
        if ad_fee in (None, ""):
            ad_status = ad_status or ad_basis or "未知（未分摊，不按 0 计入完整利润）"
        result = profit_mod.aggregate_sku_profit_bridge(
            orders, sku, period or f"{date_from}~{date_to}", ad_fee=ad_fee,
            ad_fee_basis=ad_basis, ad_fee_status=ad_status, as_of=payload.get("as_of"))
        result.update({
            "date_from": date_from, "date_to": date_to, "store_name": store_name or None,
            "fetch_total": res.get("source_total", len(orders)), "fetch_complete": res.get("complete"),
            "source_total": res.get("source_total", len(orders)),
            "source": res.get("source", "erp"),
        })
        summary = (f"SKU {sku}（{period or date_from + '~' + date_to}）：订单 {result.get('checked_orders', 0)} 笔"
                   f"（缺失 economics {result.get('missing_count', 0)} 笔），净销售 {result.get('net_sales')} · "
                   f"贡献利润 {result.get('contribution_profit')} · 贡献率 {result.get('contribution_rate')}%"
                   + ("" if result.get("profit_complete") else "（含未知/未分摊项，非完整利润）"))
        return AgentResult(agent=self.id, action="sku_profit_bridge", summary=summary, data=result,
                           warnings=([f"{result.get('missing_count')} 笔订单缺少/无法解析 economics，未按 0 计入"] if result.get("missing_count") else []),
                           meta={"engine": "decimal-economics"})

    def _settlement_reconcile(self, payload: dict[str, Any]) -> AgentResult:
        date_from, date_to, period = _period_range(payload)
        sku = str(payload.get("sku") or "").strip()
        store_name = str(payload.get("store_name") or "").strip()
        try:
            max_orders = max(1, min(int(payload.get("max_orders") or 50), 300))
        except (TypeError, ValueError) as exc:
            raise AgentError("INVALID_PAYLOAD", "max_orders 必须为整数") from exc
        scan_limit = min(max(max_orders * 10, 300), 2000)
        if isinstance(payload.get("orders"), list):
            res = {"items": list(payload["orders"]), "total": len(payload["orders"]),
                   "source_total": len(payload["orders"]), "complete": True, "source": "payload(demo)"}
            orders_all = list(res["items"])
            if sku:
                orders_all = [o for o in orders_all if any(
                    str(i.get("sku") or "").strip().casefold() == sku.casefold() for i in (o.get("item_list") or []))]
            res["items"] = orders_all
            res["total"] = len(orders_all)
            res["source_total"] = len(orders_all)
        else:
            try:
                if sku:
                    res = ds.load_sales_orders_for_sku(sku, date_from, date_to, max_items=scan_limit)
                else:
                    res = ds.load_orders_window(date_from, date_to, max_items=scan_limit)
            except ERPError as exc:
                raise AgentError("DATA_UNAVAILABLE", f"ERP 销售订单暂不可用：{exc.message}", 503) from exc
            orders_all = list(res.get("items") or [])
        if store_name:
            orders_all = [o for o in orders_all if store_name.casefold() in str(o.get("store_name") or "").casefold()]
        fetch_total = res.get("source_total", res.get("total")) if sku else res.get("total")
        # 优先选取带 economics 的订单进行对账（避免最近订单批量缺 economics 时页面没有可核对样本）；
        # 不足 max_orders 时再补入缺失 economics 的订单以显式暴露缺失。
        with_econ = [o for o in orders_all
                     if isinstance(o.get("economics"), dict) and o["economics"].get("gross_cents") not in (None, "")]
        missing_econ_all = [o for o in orders_all
                            if not (isinstance(o.get("economics"), dict) and o["economics"].get("gross_cents") not in (None, ""))]
        if with_econ:
            orders = with_econ[:max_orders]
            if len(orders) < max_orders:
                orders += missing_econ_all[:max_orders - len(orders)]
        else:
            orders = missing_econ_all[:max_orders]
        scan_meta = {
            "scan_limit": scan_limit, "scanned_orders": len(orders_all),
            "scanned_with_economics": len(with_econ),
            "scanned_missing_economics": len(missing_econ_all),
            "missing_examples": [{"order_sn": str(o.get("order_sn") or ""),
                                  "reason": "缺少 economics 经济快照（gross_cents），不按 0 计算预期"}
                                 for o in missing_econ_all[:10]],
        }
        ar_records_payload = payload.get("ar_records")
        ar_map_provided: dict[str, list[dict]] = {}
        if isinstance(ar_records_payload, list):
            for row in ar_records_payload:
                if isinstance(row, dict) and row.get("order_sn"):
                    ar_map_provided.setdefault(str(row.get("order_sn")), []).append(row)
        records: list[dict[str, Any]] = []
        if ar_map_provided:
            for o in orders:
                sn = str(o.get("order_sn") or "")
                records.append({"order": o, "ar_rows": ar_map_provided.get(sn, [])})
        else:
            def _fetch(sn: str):
                try:
                    return sn, ds.ar_rows_for_order(sn), None
                except ERPError as exc:
                    return sn, [], exc.message

            sNs = [str(o.get("order_sn") or "") for o in orders]
            ar_results: dict[str, tuple[list[dict], str | None]] = {}
            if sNs:
                with ThreadPoolExecutor(max_workers=6) as pool:
                    for sn, ar_rows, err in pool.map(_fetch, sNs):
                        ar_results[sn] = (ar_rows or [], err)
            for o in orders:
                sn = str(o.get("order_sn") or "")
                ar_rows, err = ar_results.get(sn, ([], None))
                records.append({"order": o, "ar_rows": ar_rows, "ar_error": err})
        extra_settlements = payload.get("settlements") or payload.get("ar_rows") or []
        if not isinstance(extra_settlements, list):
            extra_settlements = []
        if isinstance(ar_records_payload, list):
            extra_settlements = list(extra_settlements) + list(ar_records_payload)
        result = profit_mod.reconcile_orders_with_ar(
            records, extra_settlements=extra_settlements, period_label=period or f"{date_from}~{date_to}")
        result.update({
            "date_from": date_from, "date_to": date_to, "sku": sku or None,
            "store_name": store_name or None, "fetch_total": fetch_total,
            "fetch_complete": res.get("complete"), "max_orders": max_orders,
            "orders_returned": len(orders),
            "truncated": bool(fetch_total and len(orders_all) < int(fetch_total or 0)),
            "source": res.get("source", "erp"),
            **scan_meta,
        })
        if not extra_settlements:
            result["unmatched_actual_note"] = "未提供额外应收/结算记录集合时，仅能识别「有预期无结算」；「有结算无预期」需提供 settlements/ar_records"
        summary = (f"结算对账 {period or date_from + '~' + date_to}：核对订单 {result.get('checked_orders', 0)} 笔，"
                   f"匹配对平 {result.get('matched_count', 0)}，差异 {result.get('diff_count', 0)}，"
                   f"有预期无结算 {result.get('unmatched_expected_count', 0)}，有结算无预期 {result.get('unmatched_actual_count', 0)}，"
                   f"退款单分流 {result.get('refund_order_count', 0)}，待核实 {result.get('pending_review_count', 0)}，"
                   f"缺 economics {result.get('missing_economics_count', 0)}")
        return AgentResult(agent=self.id, action="settlement_reconcile", summary=summary, data=result,
                           warnings=([result["unmatched_actual_note"]] if result.get("unmatched_actual_note") else []),
                           meta={"engine": "order-ar-reconciliation"})

    def _review_confirm(self, payload: dict[str, Any]) -> AgentResult:
        """财务复核差异并认定原因：必须差异引用 + 原因 + 至少一条证据（不替代会计确认）。"""
        diff_ref = str(payload.get("diff_ref") or "").strip()
        cause = str(payload.get("confirmed_cause") or "").strip()
        evidence_refs = [str(x).strip() for x in (payload.get("evidence_refs") or []) if str(x).strip()]
        if not diff_ref or not cause:
            raise AgentError("INVALID_PAYLOAD", "diff_ref 与 confirmed_cause 不能为空")
        if not evidence_refs:
            raise AgentError("INVALID_PAYLOAD", "认定原因至少需要一条证据引用 evidence_refs")
        data = {"status": "confirmed", "review_id": "FR-" + uuid.uuid4().hex[:10], "diff_ref": diff_ref,
                "confirmed_cause": cause, "evidence_refs": evidence_refs, "confirmed_by_role": "finance",
                "note": "财务复核认定需附证据；数字可复算、差异可定位，结论以财务核实为准，不替代会计确认"}
        return AgentResult(agent=self.id, action="review_confirm", summary=f"财务已复核 {diff_ref}：{cause}",
                           data=data, meta={"engine": "finance-review", "requires_confirmation": True})

    def _dispute_evidence(self, payload: dict[str, Any]) -> AgentResult:
        """输出可提交的争议证据清单（基于可回溯差异表，不新增未证实结论）。"""
        diffs = payload.get("diffs") or []
        if not diffs:
            raise AgentError("INVALID_PAYLOAD", "diffs 不能为空")
        items = []
        for d in diffs:
            items.append({"source_order_no": d.get("source_order_no"), "source_record_id": d.get("source_record_id"),
                          "transaction_type": d.get("transaction_type"), "currency": d.get("currency"), "period": d.get("period"),
                          "difference": d.get("difference"), "unit": d.get("unit"), "fee_rate_version": d.get("fee_rate_version") or "缺失",
                          "fee_type": d.get("transaction_type") or "待补充",
                          "fee_date": d.get("fee_date") or d.get("period") or "待补充",
                          "region": d.get("region") or d.get("marketplace") or "待补充",
                          "product_spec": d.get("product_spec") or "待补充",
                          "difference_amount": d.get("difference"),
                          "attachment": d.get("attachment") or "待补充",
                          "owner": d.get("owner") or "财务",
                          "evidence_source": d.get("evidence_source") or f"order:{d.get('source_order_no')} / record:{d.get('source_record_id')}",
                          "next_evidence": d.get("next_evidence") or ["补齐适用费率版本与商品尺寸重量", "核对跨期调整明细"],
                          "status": "待补齐证据" if (d.get("fee_rate_version") in (None, "", "缺失") or not d.get("source_record_id")) else "可提交",
                          "claim_note": "仅陈述差异与取证需求，不认定平台收费错误"})
        return AgentResult(agent=self.id, action="dispute_evidence", summary=f"可提交争议证据清单：{len(items)} 条",
                           data={"status": "ready", "count": len(items), "evidence_list": items,
                                 "note": "可提交的争议证据清单（财务确认后提交）；缺费率版本/记录的条目标为待补齐证据，不含无证据因果"},
                           meta={"engine": "finance-evidence", "requires_confirmation": True})

    def _fx_convert(self, payload: dict[str, Any]) -> AgentResult:
        val, meta = profit_mod.fx_convert(payload.get("amount_cny"), payload.get("fx"), as_of=payload.get("as_of"))
        if val is None:
            return AgentResult(agent=self.id, action="fx_convert", summary=meta["stop_reason"],
                               data={"status": "STOPPED", "stop_reason": meta["stop_reason"], "fx": meta},
                               warnings=[meta["stop_reason"]], meta={"engine": "decimal-profit"})
        return AgentResult(agent=self.id, action="fx_convert", summary=f"¥{payload.get('amount_cny')} ÷ {meta['rate']} = ${val} USD",
                           data={"status": "ok", "amount_usd": float(val), "fx": meta}, meta={"engine": "decimal-profit"})

    def _profit_bridge(self, payload: dict[str, Any]) -> AgentResult:
        keys = ("gross_sales", "discount", "refund", "cogs_usd", "platform_fee", "fulfillment_fee", "ad_fee")
        if not any(k in payload for k in keys) and payload.get("order_no"):
            order = ds.find_order(str(payload["order_no"]))
            if not order:
                raise AgentError("NOT_FOUND", f"未找到订单：{payload['order_no']}", 404)
            res = profit_mod.profit_bridge_from_economics(
                order, ad_fee=payload.get("ad_fee"), ad_fee_basis=payload.get("ad_fee_basis"),
                ad_fee_status=payload.get("ad_fee_status"), as_of=payload.get("as_of"))
            if res.get("status") == "STOPPED":
                return AgentResult(agent=self.id, action="profit_bridge",
                                   summary=res.get("stop_reason") or "停止输出完整贡献利润",
                                   data=res, warnings=[res.get("stop_reason") or "未提供完整 economics"],
                                   meta={"engine": "decimal-economics"})
            return AgentResult(
                agent=self.id, action="profit_bridge",
                summary=(f"订单 {res.get('order_sn')}（economics）：净销售 {res.get('net_sales')} · "
                         f"贡献利润 {res.get('contribution_profit')} · 贡献率 {res.get('contribution_rate')}%"
                         + ("" if res.get("profit_complete") else "（广告费未知/未分摊，非完整利润）")),
                data=res, meta={"engine": "decimal-economics"})
        res = profit_mod.profit_bridge(
            gross_sales=payload.get("gross_sales", 0), discount=payload.get("discount", 0),
            refund=payload.get("refund", 0), cogs_usd=payload.get("cogs_usd"),
            platform_fee=payload.get("platform_fee"), fulfillment_fee=payload.get("fulfillment_fee"),
            ad_fee=payload.get("ad_fee"), cost_cny=payload.get("cost_cny"), fx=payload.get("fx"),
            as_of=payload.get("as_of"), missing_detail_count=int(payload.get("missing_detail_count") or 0))
        summary = (f"净销售 ${res['net_sales']} · 贡献利润 ${res['contribution_profit']} · 贡献率 {res['contribution_rate']}%"
                   if res["status"] == "ok" else res["stop_reason"])
        return AgentResult(agent=self.id, action="profit_bridge", summary=summary, data=res,
                           warnings=[] if res["status"] == "ok" else [res["stop_reason"]],
                           meta={"engine": "decimal-profit"})

    # ==================================================================
    def _reconcile(self, payload: dict[str, Any]) -> AgentResult:
        try:
            ap = ds.load_ap()
            pos = ds.load_purchase_orders()
            ar_cny_res = ds.load_ar_cny()
            ar_sample_res = ds.load_ar_sample(AR_SAMPLE_SIZE)
            invoices = ds.load_invoices()
            fx = ds.load_exchange_rates()
            fx_hist = ds.load_exchange_history_sample(100)
            sales_monthly = ds.load_sales_monthly(12)
        except ERPError as exc:
            raise AgentError("DATA_UNAVAILABLE", f"ERP 财务数据暂不可用：{exc.message}", 503)
        try:
            local_pos = ds.local_purchase_orders(limit=200)
        except Exception:  # noqa: BLE001
            local_pos = []

        anomalies: list[dict] = []
        today = config.today().isoformat()

        def add_anomaly(atype: str, label: str, severity: str, ref: str, amount, detail: str, suggestion: str, scope: str = "AP"):
            anomalies.append({"type": atype, "type_label": label, "severity": severity, "ref": ref,
                              "amount": float(round(_D(amount), 2)), "detail": detail, "suggestion": suggestion, "scope": scope})

        # ---------------- 应付 vs 采购单（全量） ----------------
        po_by = {p.get("order_sn"): p for p in pos}
        ap_by = {a.get("order_sn"): a for a in ap}
        ap_amount_diff, ap_status_diff, ap_bal_bad = [], [], []
        completed_with_balance, void_with_balance, due_mismatch = [], [], []
        evidence_counts: dict[str, int] = {}
        ap_status_summary: dict[str, dict] = {}
        for a in ap:
            sn = a.get("order_sn") or ""
            ev = a.get("evidence_status") or "未知"
            evidence_counts[ev] = evidence_counts.get(ev, 0) + 1
            st = a.get("order_status") or "未知"
            blk = ap_status_summary.setdefault(st, {"status": st, "count": 0, "ordered": Decimal("0"), "due": Decimal("0"),
                                                    "paid": Decimal("0"), "balance": Decimal("0"), "reversed": Decimal("0")})
            blk["count"] += 1
            blk["ordered"] += _D(a.get("ordered_amount")); blk["due"] += _D(a.get("due_amount"))
            blk["paid"] += _D(a.get("recorded_paid")); blk["balance"] += _D(a.get("balance")); blk["reversed"] += _D(a.get("reversed_amount"))
            p = po_by.get(sn)
            if p is None:
                add_anomaly("ap_missing_po", "应付无对应采购单", "high", sn, _f(a.get("balance")),
                            f"应付账款 {sn} 在采购单接口中不存在", "核对采购单是否已删除或跨账套，确认后补录或冲销")
            else:
                if abs(_D(a.get("ordered_amount")) - _D(p.get("amount"))) > _TOL:
                    ap_amount_diff.append({"order_sn": sn, "ap_amount": _money(a.get("ordered_amount")), "po_amount": _money(p.get("amount"))})
                    add_anomaly("ap_amount_diff", "应付金额与采购单不一致", "high", sn, _f(a.get("ordered_amount")) - _f(p.get("amount")),
                                f"应付 ordered_amount={a.get('ordered_amount')}，采购单 amount={p.get('amount')}", "以采购单为准核对付款申请与发票金额")
                if (a.get("order_status") or "") != (p.get("status_text") or ""):
                    ap_status_diff.append({"order_sn": sn, "ap_status": a.get("order_status"), "po_status": p.get("status_text")})
                    add_anomaly("ap_status_diff", "应付状态与采购单不一致", "medium", sn, 0,
                                f"应付状态={a.get('order_status')}，采购单状态={p.get('status_text')}", "核对采购单流转状态与应付立账时机")
            has_values = a.get("due_amount") is not None and a.get("recorded_paid") is not None and a.get("balance") is not None
            if has_values:
                if abs((_D(a.get("due_amount")) - _D(a.get("recorded_paid"))) - _D(a.get("balance"))) > _TOL:
                    ap_bal_bad.append({"order_sn": sn, "due": _money(a.get("due_amount")), "paid": _money(a.get("recorded_paid")),
                                       "balance": _money(a.get("balance")), "status": a.get("order_status")})
                    add_anomaly("ap_balance_bad", "应付余额勾稽不符", "high", sn, _f(a.get("balance")) - (_f(a.get("due_amount")) - _f(a.get("recorded_paid"))),
                                f"due={a.get('due_amount')} − paid={a.get('recorded_paid')} ≠ balance={a.get('balance')}", "核对付款核销明细，确认余额计算口径")
                if st == "已完成" and _D(a.get("balance")) > _TOL:
                    completed_with_balance.append({"order_sn": sn, "supplier": a.get("counterparty"), "balance": _money(a.get("balance")),
                                                   "due": _money(a.get("due_amount")), "paid": _money(a.get("recorded_paid")),
                                                   "evidence": ev})
                if st in ("已作废", "已驳回") and _D(a.get("balance")) > _TOL:
                    void_with_balance.append({"order_sn": sn, "status": st, "balance": _money(a.get("balance"))})
                    add_anomaly("ap_void_balance", f"{st}采购单仍有应付余额", "high", sn, _f(a.get("balance")),
                                f"采购单状态为{st}，但应付余额仍为 {a.get('balance')}", "核对应付是否应关闭或冲销")
                if st not in ("已作废", "已驳回") and abs(_D(a.get("due_amount")) - _D(a.get("ordered_amount"))) > _TOL:
                    due_mismatch.append({"order_sn": sn, "ordered": _money(a.get("ordered_amount")), "due": _money(a.get("due_amount")), "status": st})
                    add_anomaly("ap_due_diff", "应付应付额与订单金额不一致", "medium", sn, _f(a.get("due_amount")) - _f(a.get("ordered_amount")),
                                f"ordered={a.get('ordered_amount')}，due={a.get('due_amount')}（状态 {st}）", "核对应付调整/折让依据")
        for x in completed_with_balance:
            add_anomaly("ap_completed_balance", "已完成采购单仍有应付余额", "medium", x["order_sn"], x["balance"],
                        f"采购单已完成，但应付余额为 {x['balance']:.2f} 元（due={x['due']:.2f}，paid={x['paid']:.2f}，evidence={x['evidence']}）",
                        "核对付款核销是否遗漏或尚在付款审批中；确认后完成核销或调整状态")
        unverified = [a for a in ap if (a.get("evidence_status") or "") != "verified"]

        # ---------------- 应收 CNY 全量（95 笔） ----------------
        ar_cny = ar_cny_res.get("items") or []
        ar_cny_status: dict[str, dict] = {}
        ar_bal_bad, ar_outstanding, ar_paid_over, ar_cancel_due = [], [], [], []
        ar_evidence: dict[str, int] = {}
        for a in ar_cny:
            st = a.get("order_status") or "未知"
            ev = a.get("evidence_status") or "未知"
            ar_evidence[ev] = ar_evidence.get(ev, 0) + 1
            blk = ar_cny_status.setdefault(st, {"status": st, "count": 0, "ordered": Decimal("0"), "due": Decimal("0"),
                                                "paid": Decimal("0"), "balance": Decimal("0"), "reversed": Decimal("0")})
            blk["count"] += 1
            blk["ordered"] += _D(a.get("ordered_amount")); blk["due"] += _D(a.get("due_amount")); blk["paid"] += _D(a.get("recorded_paid"))
            blk["balance"] += _D(a.get("balance")); blk["reversed"] += _D(a.get("reversed_amount"))
            due, paid, bal, ordered, rev = _D(a.get("due_amount")), _D(a.get("recorded_paid")), _D(a.get("balance")), _D(a.get("ordered_amount")), _D(a.get("reversed_amount"))
            if abs((due - paid) - bal) > _TOL:
                ar_bal_bad.append({"order_sn": a.get("order_sn"), "due": _money(due), "paid": _money(paid), "balance": _money(bal), "status": st})
                add_anomaly("ar_balance_bad", "应收余额勾稽不符", "high", a.get("order_sn") or "", bal - (due - paid),
                            f"due={a.get('due_amount')} − paid={a.get('recorded_paid')} ≠ balance={a.get('balance')}", "核对应收核销明细与余额口径", "AR-CNY")
            if bal > _TOL:
                ar_outstanding.append({"order_sn": a.get("order_sn"), "currency": a.get("currency"), "balance": _money(bal), "due": _money(due),
                                       "paid": _money(paid), "status": st})
            if st == "已取消" and due > _TOL:
                ar_cancel_due.append({"order_sn": a.get("order_sn"), "due": _money(due)})
                add_anomaly("ar_cancel_due", "已取消订单仍有应收", "high", a.get("order_sn") or "", due,
                            f"订单已取消但应收金额仍为 {a.get('due_amount')}", "核对应收回款/冲销处理，避免继续催收", "AR-CNY")
            if paid > due + _TOL and due > _TOL:
                ar_paid_over.append({"order_sn": a.get("order_sn"), "paid": _money(paid), "due": _money(due)})
                add_anomaly("ar_paid_over", "实收超过应收", "medium", a.get("order_sn") or "", paid - due,
                            f"paid={a.get('recorded_paid')} 大于 due={a.get('due_amount')}", "核对是否预收/重复回款，确认差额归属", "AR-CNY")
            if ev != "verified":
                add_anomaly("ar_evidence", "应收凭证未验证", "low", a.get("order_sn") or "", bal,
                            f"evidence_status={ev}", "补充回款凭证或对账依据", "AR-CNY")

        # ---------------- 应收 USD 抽样 ----------------
        ar_usd = ar_sample_res.get("items") or []
        ar_usd_status: dict[str, int] = {}
        ar_usd_evidence: dict[str, int] = {}
        ar_usd_bal_bad = ar_usd_paid_over = ar_usd_outstanding = 0
        ar_usd_sum = {"ordered": Decimal("0"), "due": Decimal("0"), "paid": Decimal("0"), "balance": Decimal("0")}
        for a in ar_usd:
            st = a.get("order_status") or "未知"
            ar_usd_status[st] = ar_usd_status.get(st, 0) + 1
            ev = a.get("evidence_status") or "未知"
            ar_usd_evidence[ev] = ar_usd_evidence.get(ev, 0) + 1
            due, paid, bal = _D(a.get("due_amount")), _D(a.get("recorded_paid")), _D(a.get("balance"))
            ar_usd_sum["ordered"] += _D(a.get("ordered_amount")); ar_usd_sum["due"] += due
            ar_usd_sum["paid"] += paid; ar_usd_sum["balance"] += bal
            if abs((due - paid) - bal) > _TOL:
                ar_usd_bal_bad += 1
            if paid > due + _TOL and due > _TOL:
                ar_usd_paid_over += 1
            if bal > _TOL:
                ar_usd_outstanding += 1
            if ev != "verified":
                add_anomaly("ar_usd_evidence", "应收凭证未验证（USD 抽样）", "low", a.get("order_sn") or "", bal,
                            f"evidence_status={ev}", "补充回款凭证或对账依据", "AR-USD 抽样")

        # ---------------- 商业发票 ----------------
        inv_dir_status: dict[str, int] = {}
        inv_amt_bad = []
        inv_seen: dict[tuple, int] = {}
        inv_dup = []
        for inv in invoices:
            key = f"{inv.get('direction')}/{inv.get('status')}"
            inv_dir_status[key] = inv_dir_status.get(key, 0) + 1
            items = inv.get("item_list") or []
            if items:
                s = sum((_D(x.get("amount")) for x in items), Decimal("0"))
                if abs(s - _D(inv.get("amount"))) > _TOL:
                    inv_amt_bad.append({"invoice_no": inv.get("invoice_no"), "amount": _money(inv.get("amount")), "items_sum": float(round(s, 2))})
                    add_anomaly("invoice_amount_bad", "发票金额与明细合计不一致", "high", inv.get("invoice_no") or "", _D(inv.get("amount")) - s,
                                f"发票金额 {inv.get('amount')}，明细合计 {s}", "核对发票行项目与金额", "发票")
            k2 = (inv.get("source_order_no"), inv.get("direction"))
            inv_seen[k2] = inv_seen.get(k2, 0) + 1
        for (so, direction), n in inv_seen.items():
            if n > 1:
                inv_dup.append({"source_order_no": so, "direction": direction, "count": n})
        draft_void = [i for i in invoices if (i.get("status") or "") in ("draft", "void")]
        for inv in draft_void[:20]:
            add_anomaly("invoice_not_confirmed", "发票未确认/已作废", "low", inv.get("invoice_no") or "", _f(inv.get("amount")),
                        f"发票 {inv.get('invoice_no')} 状态为 {inv.get('status')}，方向 {inv.get('direction')}，来源单号 {inv.get('source_order_no')}",
                        "确认是否需要重新开具或从对账口径剔除", "发票")

        # ---------------- 汇率 ----------------
        rates = fx.get("items") or []
        fx_hist_items = fx_hist.get("items") or []
        fx_missing = sum(1 for x in fx_hist_items if not x.get("rate"))
        fx_total_sample = len(fx_hist_items)

        # ---------------- 销售 / 利润报表口径 ----------------
        monthly_rows: dict[str, dict] = {}
        for r in sales_monthly.get("rows") or []:
            m = r["period"][:7]
            blk = monthly_rows.setdefault(m, {"month": m, "orders": 0, "currencies": set()})
            blk["orders"] += r["orders"]
            if r.get("currency"):
                blk["currencies"].add(r["currency"])
        recent_months = sorted(monthly_rows)[-3:]
        sales_recent = [{"month": m, "orders": monthly_rows[m]["orders"], "currencies": sorted(monthly_rows[m]["currencies"])} for m in recent_months]
        profit_report = None
        try:
            w_from, w_to, _ = ds.recent_window()
            profit_report = ds.client().get("/api/v1/sales-report", {"kind": "profit", "granularity": "month",
                                                                     "date_from": w_from, "date_to": w_to}, ttl=21600)
        except ERPError:
            profit_report = None
        profit_metrics = profit_report.get("metrics") if profit_report else None

        # ---------------- 汇总 ----------------
        by_type: dict[str, dict] = {}
        for a in anomalies:
            t = by_type.setdefault(a["type"], {"type": a["type"], "label": a["type_label"], "count": 0, "amount_abs": 0.0, "severity": a["severity"]})
            t["count"] += 1
            t["amount_abs"] = round(t["amount_abs"] + abs(a["amount"]), 2)
        anomalies.sort(key=lambda x: ({"high": 0, "medium": 1, "low": 2}.get(x["severity"], 3), -abs(x["amount"]), x["ref"]))
        ap_totals = {
            "count": len(ap), "po_count": len(pos), "matched_po": len(ap) - sum(1 for a in ap if a.get("order_sn") not in po_by),
            "ordered": _fsum(ap, "ordered_amount"),
            "due": _fsum(ap, "due_amount"),
            "paid": _fsum(ap, "recorded_paid"),
            "balance": _fsum(ap, "balance"),
            "reversed": _fsum(ap, "reversed_amount"),
            "evidence_counts": evidence_counts, "unverified_count": len(unverified),
            "amount_diff": len(ap_amount_diff), "status_diff": len(ap_status_diff), "balance_bad": len(ap_bal_bad),
            "completed_with_balance": completed_with_balance[:10], "completed_with_balance_count": len(completed_with_balance),
            "completed_with_balance_amount": round(sum(x["balance"] for x in completed_with_balance), 2),
            "void_with_balance": void_with_balance[:5], "due_mismatch": due_mismatch[:10], "due_mismatch_count": len(due_mismatch),
        }
        ar_totals = {
            "cny_count": len(ar_cny), "cny_ordered": _fsum(ar_cny, "ordered_amount"),
            "cny_due": _fsum(ar_cny, "due_amount"),
            "cny_paid": _fsum(ar_cny, "recorded_paid"),
            "cny_balance": _fsum(ar_cny, "balance"),
            "cny_reversed": _fsum(ar_cny, "reversed_amount"),
            "cny_status": [{**v, "ordered": float(round(v["ordered"], 2)), "due": float(round(v["due"], 2)),
                            "paid": float(round(v["paid"], 2)), "balance": float(round(v["balance"], 2)),
                            "reversed": float(round(v["reversed"], 2))} for v in ar_cny_status.values()],
            "cny_evidence": ar_evidence,
            "cny_balance_bad": len(ar_bal_bad), "cny_outstanding_count": len(ar_outstanding),
            "cny_outstanding_top": sorted(ar_outstanding, key=lambda x: -x["balance"])[:8],
            "cny_cancel_due": ar_cancel_due[:5], "cny_paid_over": ar_paid_over[:5],
            "cny_balance_bad_rows": ar_bal_bad[:10],
            "usd_total": ar_sample_res.get("total"), "usd_sample": len(ar_usd), "usd_status": ar_usd_status,
            "usd_evidence": ar_usd_evidence, "usd_balance_bad": ar_usd_bal_bad, "usd_paid_over": ar_usd_paid_over,
            "usd_outstanding": ar_usd_outstanding, "usd_sum": {k: float(round(v, 2)) for k, v in ar_usd_sum.items()},
        }
        inv_totals = {"count": len(invoices), "by_dir_status": inv_dir_status, "amount_bad": len(inv_amt_bad),
                      "dup_source": inv_dup[:5], "draft_or_void": len(draft_void),
                      "amount_total": _fsum(invoices, "amount")}
        fx_evidence_counts: dict[str, int] = {}
        for x in fx_hist_items:
            ev = str(x.get("evidence_status") or "未知")
            fx_evidence_counts[ev] = fx_evidence_counts.get(ev, 0) + 1
        fx_summary = {"rates": [{"base": r.get("base_currency"), "quote": r.get("quote_currency"), "rate": _f(r.get("rate")),
                                 "effective_date": r.get("effective_date"), "reason": r.get("reason")} for r in rates],
                      "history_total": fx_hist.get("total"), "history_sample": fx_total_sample,
                      "history_missing_rate": fx_missing, "history_missing_share": round(fx_missing / fx_total_sample * 100, 1) if fx_total_sample else 0.0,
                      "history_evidence_counts": fx_evidence_counts,
                      "historical_fx_policy": "历史订单按 ERP 保存的逐单汇率核算；缺失返回 null/停止折算，不使用当前汇率替代",
                      "history_sample_rows": [{k: x.get(k) for k in ("order_id", "order_sn", "date", "base_currency", "quote_currency", "rate", "source", "evidence_status")} for x in fx_hist_items[:20]]}
        # ---------------- 真实报表：日粒度净销售 vs 净结算（按 期间+币种 匹配，FR-048） ----------------
        sales_settlement = None
        try:
            w_from, w_to, _ = ds.recent_window()
            sales_daily = ds.client().get("/api/v1/sales-report", {"kind": "sales", "granularity": "day",
                                                                    "date_from": w_from, "date_to": w_to}, ttl=21600)
            profit_daily = ds.client().get("/api/v1/sales-report", {"kind": "profit", "granularity": "day",
                                                                     "date_from": w_from, "date_to": w_to}, ttl=21600)
            sales_rows = ds.parse_sales_rows((sales_daily.get("summary") or {}).get("rows") or [])
            profit_rows = ds.parse_sales_rows((profit_daily.get("summary") or {}).get("rows") or [])
            rec_orders, rec_settles = [], []
            for r in sales_rows:
                cur = str(r.get("currency") or "").upper()
                if not cur:
                    continue
                rec_orders.append({"order_no": f"DAY-{r['period']}", "transaction_type": "sales_report_day",
                                   "currency": cur, "period": r["period"], "expected_amount": r["net_sales"],
                                   "record_id": f"SALES-{r['period']}-{cur}", "sign_semantics": "sales"})
            for r in profit_rows:
                cur = str(r.get("currency") or "").upper()
                if not cur:
                    continue
                rec_settles.append({"order_no": f"DAY-{r['period']}", "transaction_type": "sales_report_day",
                                    "currency": cur, "period": r["period"], "actual_amount": r["net_sales"],
                                    "record_id": f"PROFIT-{r['period']}-{cur}", "sign_semantics": "sales"})
            sales_settlement = profit_mod.reconcile_matching(rec_orders, rec_settles, fee_rate_version="ERP_REPORT_CONFIG")
            sales_settlement["window"] = {"date_from": w_from, "date_to": w_to}
            sales_settlement["scope"] = "ERP sales-report(kind=sales) 净销售 vs kind=profit 净结算，按日+币种汇总匹配"
        except ERPError as exc:
            sales_settlement = {"status": "unavailable", "reason": f"ERP 销售/利润报表暂不可用：{exc.message}", "diffs": [], "diff_count": 0}
        summary = {
            "ap_checked": len(ap), "ar_cny_checked": len(ar_cny), "ar_usd_sampled": len(ar_usd), "invoices_checked": len(invoices),
            "anomaly_count": len(anomalies),
            "high_count": sum(1 for a in anomalies if a["severity"] == "high"),
            "medium_count": sum(1 for a in anomalies if a["severity"] == "medium"),
            "low_count": sum(1 for a in anomalies if a["severity"] == "low"),
            "anomaly_types": sorted(by_type.values(), key=lambda x: -x["count"]),
            "ap": ap_totals, "ar": ar_totals, "invoices": inv_totals, "fx": fx_summary,
            "sales_recent": sales_recent, "profit_metrics": profit_metrics,
            "sales_settlement_reconcile": {"diff_count": (sales_settlement or {}).get("diff_count", 0),
                                           "matched_keys": (sales_settlement or {}).get("matched_keys", 0),
                                           "status": (sales_settlement or {}).get("status")},
            "local_purchase_orders": {"count": len(local_pos), "items": local_pos[:20]},
            "as_of": today,
        }
        text = (f"本次核对应付 {len(ap)} 笔（与采购单逐笔比对：金额差异 {len(ap_amount_diff)}、状态差异 {len(ap_status_diff)}、余额勾稽不符 {len(ap_bal_bad)}、"
                f"凭证未验证 {len(unverified)}）；应收 CNY {len(ar_cny)} 笔全量 + USD {len(ar_usd)} 笔抽样；发票 {len(invoices)} 张。"
                f"共识别 {len(anomalies)} 项需关注事项（高 {summary['high_count']} / 中 {summary['medium_count']} / 低 {summary['low_count']}）。")
        return AgentResult(
            agent=self.id, action="reconcile", summary=text,
            data={"summary": summary, "anomalies": anomalies, "sales_settlement_reconcile": sales_settlement,
                  "local_purchase_orders": local_pos,
                  "scope_notes": [
                      f"应付账款与采购单：全量 {len(ap)} 笔逐笔核对（采购单 {len(pos)} 张）",
                      f"系统生成采购单：{len(local_pos)} 张（保存在系统数据库）",
                      f"应收账款 CNY：全量 {len(ar_cny)} 笔核对；USD 共 {ar_sample_res.get('total')} 笔，仅抽样最新 {len(ar_usd)} 笔（接口不支持按日期/状态聚合，全量拉取成本过高）",
                      f"商业发票：全量 {len(invoices)} 张；订单未关联发票（发票为历史批次数据，source_order_no 与近期订单不对应）",
                      f"汇率为 ERP 配置汇率；逐单汇率历史仅抽样 {fx_total_sample} 条检查缺失率",
                  ]},
            evidence=[{"source": "ERP 应付账款", "ref": "/api/v1/accounts-payable", "detail": f"{len(ap)} 笔；验证状态 {evidence_counts}"},
                      {"source": "ERP 采购单", "ref": "/api/v1/purchase-orders", "detail": f"{len(pos)} 张"},
                      {"source": "ERP 应收账款", "ref": "/api/v1/accounts-receivable", "detail": f"CNY {len(ar_cny)} 笔全量 + USD 抽样 {len(ar_usd)} 笔"},
                      {"source": "ERP 商业发票", "ref": "/api/v1/commercial-invoices", "detail": f"{len(invoices)} 张"},
                      {"source": "ERP 汇率", "ref": "/api/v1/exchange-rates", "detail": f"{len(rates)} 条生效汇率"},
                      {"source": "系统状态库", "ref": "supply_purchase_orders", "detail": f"系统生成采购单 {len(local_pos)} 张（未写入 ERP）"}],
            warnings=["对账结果仅用于定位差异，不自动调账、不修改 ERP 数据；涉及调账需财务人员复核确认",
                      "USD 应收为抽样核对，抽样结论不代表全量 115 万笔应收的整体异常率",
                      "系统生成采购单仅保存在系统数据库，不纳入 ERP 应付对账口径"],
            meta={"engine": "reconciliation", "requires_confirmation": True, "cache": ds.cache_info()},
        )

    # ==================================================================
    def _order_check(self, payload: dict[str, Any]) -> AgentResult:
        order_no = (payload.get("order_no") or "").strip()
        if not order_no:
            raise AgentError("INVALID_PAYLOAD", "order_no 不能为空")
        try:
            order = ds.find_order(order_no)
        except ERPError as exc:
            raise AgentError("DATA_UNAVAILABLE", f"ERP 订单查询暂不可用：{exc.message}", 503)
        if order:
            return self._sales_order_check(order_no, order)
        try:
            po = ds.order_by_sn_for_po(order_no)
        except ERPError as exc:
            raise AgentError("DATA_UNAVAILABLE", f"ERP 采购单查询暂不可用：{exc.message}", 503)
        if po:
            return self._po_order_check(order_no, po)
        try:
            local_po = ds.local_purchase_order(order_no)
        except Exception:  # noqa: BLE001
            local_po = None
        if local_po:
            return self._local_purchase_check(order_no, local_po)
        raise AgentError("NOT_FOUND", f"未在销售订单或采购单中找到：{order_no}", 404)

    def _local_purchase_check(self, order_no: str, lp: dict) -> AgentResult:
        po_id = str(lp.get("po_id") or order_no)
        receipt = lp.get("erp_receipt") if isinstance(lp.get("erp_receipt"), dict) else {}
        approval_status = str(lp.get("approval_status") or "")
        po_status = str(lp.get("status") or "")
        status_map = {"PENDING_APPROVAL": "待审批", "confirmed": "已确认", "rejected": "已驳回",
                      "failed": "失败", "DENIED": "已拒绝"}
        status_text = status_map.get(po_status, po_status or "—")
        approval_map = {"PENDING": "待审批", "APPROVED": "已批准", "EXECUTED": "已执行", "REJECTED": "已驳回", "DRAFT": "草稿"}
        amount = _D(lp.get("total"))
        checks: list[dict] = []
        anomalies: list[dict] = []

        def chk(name: str, passed: bool, detail: str, severity: str = "medium"):
            checks.append({"name": name, "passed": bool(passed), "detail": detail})
            if not passed:
                anomalies.append({"name": name, "severity": severity, "detail": detail})

        chk("采购单记录存在", bool(lp.get("po_id")), f"系统状态库记录 {po_id}（运行 {lp.get('run_id') or '—'}）", "high")
        chk("审批已完成", approval_status == "EXECUTED",
            f"审批状态={approval_map.get(approval_status, approval_status or '—')}（approval_id={lp.get('approval_id') or '—'}）", "medium")
        chk("回执已生成", bool(receipt.get("po_no")) and receipt.get("status") == "confirmed",
            f"回执号={receipt.get('po_no') or '—'}，状态={receipt.get('status') or '—'}", "medium")
        checks.append({"name": "ERP 应付记录", "passed": True,
                       "detail": "采购单保存在系统数据库"})
        items = [{"sku": lp.get("sku_key"), "product_name": lp.get("sku_key"), "quantity": lp.get("qty"),
                  "price": _money(lp.get("unit_price")), "amount": _money(amount)}]
        result = {
            "order_no": po_id, "kind": "purchase", "source": "local_db", "is_local": True,
            "status_key": "local", "status_label": "采购单（未写入 ERP）",
            "po": {"order_sn": po_id, "status_text": status_text, "supplier_name": lp.get("supplier_name") or lp.get("supplier_id") or "—",
                   "amount": _money(amount), "purchase_currency": lp.get("currency") or "CNY",
                   "order_time": lp.get("created_at"), "planned_arrival": (lp.get("arrival") or {}).get("eta") if isinstance(lp.get("arrival"), dict) else None,
                   "received_qty": 0, "pending_qty": lp.get("qty"), "warehouse_name": "采购单草稿",
                   "erp_po_no": lp.get("erp_po_no") or "", "approval_status": approval_map.get(approval_status, approval_status or "—"),
                   "items": items},
            "ap": None, "checks": checks, "anomalies": anomalies, "local_purchase": lp,
            "summary_text": (f"采购单 {po_id} 保存在系统数据库，当前状态「{status_text}」，审批状态「{approval_map.get(approval_status, approval_status or '—')}」；"
                             f"回执号：{receipt.get('po_no') or '—'}。"),
            "suggestion": "如需进入 ERP 应付对账，需要将采购单真实写入 ERP 并完成应付入账。",
        }
        return AgentResult(
            agent=self.id, action="order_check", summary=result["summary_text"], data=result,
            evidence=[{"source": "系统状态库", "ref": po_id, "detail": f"{status_text}，金额 {amount:.2f} {lp.get('currency') or 'CNY'}"},
                      {"source": "供应链计划运行", "ref": lp.get("run_id") or "—", "detail": f"审批 {lp.get('approval_status') or '—'}"}],
            warnings=[],
            meta={"engine": "reconciliation", "source": "local_db"},
        )

    def _sales_order_check(self, order_no: str, order: dict) -> AgentResult:
        order_sn = order.get("order_sn") or order_no
        try:
            ar = ds.ar_for_order(order_sn)
            returns = ds.returns_for_order(order.get("id")) if order.get("id") is not None else []
            invoices = [i for i in ds.load_invoices() if i.get("source_order_no") == order_sn and i.get("direction") == "sales"]
        except ERPError as exc:
            raise AgentError("DATA_UNAVAILABLE", f"ERP 对账数据查询暂不可用：{exc.message}", 503)
        amount = _D(order.get("amount"))
        currency = order.get("currency") or ""
        item_list = order.get("item_list") or []
        items_total = sum((_D(i.get("quantity")) * _D(i.get("unit_price")) for i in item_list), Decimal("0"))
        checks: list[dict] = []
        anomalies: list[dict] = []

        def chk(name: str, passed: bool, detail: str, severity: str = "medium"):
            checks.append({"name": name, "passed": bool(passed), "detail": detail})
            if not passed:
                anomalies.append({"name": name, "severity": severity, "detail": detail})

        chk("订单金额与商品明细合计一致", abs(amount - items_total) <= _TOL,
            f"订单金额 {amount:.2f} {currency}，明细数量×单价合计 {items_total:.2f} {currency}", "high")

        pending_review: list[dict[str, Any]] = []

        def pend_check(name: str, detail: str) -> None:
            checks.append({"name": name, "passed": False, "pending_review": True, "detail": detail})
            pending_review.append({"name": name, "detail": detail})

        def _return_actual_refund(r: dict[str, Any]) -> tuple[Decimal | None, str | None]:
            rv = r.get("refund_view") if isinstance(r.get("refund_view"), dict) else None
            if rv:
                actual = rv.get("actual") if isinstance(rv.get("actual"), dict) else {}
                return _dec_opt(actual.get("amount")), rv.get("evidence_status")
            # 兼容没有 refund_view 的旧数据：仅已退款状态取顶层 refund_amount
            if (r.get("state") or "") == "refunded":
                return _dec_opt(r.get("refund_amount")), None
            return Decimal("0"), None

        refund_total = Decimal("0")
        refund_actual_rows = []
        for r in returns:
            amt, ev = _return_actual_refund(r)
            if amt is not None and amt > 0:
                refund_total += amt
                refund_actual_rows.append({"return_no": r.get("return_no"), "actual_refund": float(amt), "evidence_status": ev})
        ar_info = None
        if ar:
            ordered_d = _dec_opt(ar.get("ordered_amount"))
            due_d = _dec_opt(ar.get("due_amount"))
            paid_d = _dec_opt(ar.get("recorded_paid"))
            rev_d = _dec_opt(ar.get("reversed_amount"))
            bal_d = _dec_opt(ar.get("balance"))
            unknown = [k for k, v in (("due_amount", due_d), ("recorded_paid", paid_d),
                                      ("reversed_amount", rev_d), ("balance", bal_d)) if v is None]
            ar_info = {"order_sn": ar.get("order_sn"), "currency": ar.get("currency"),
                       "ordered_amount": _money_opt(ar.get("ordered_amount")),
                       "due_amount": _money_opt(ar.get("due_amount")),
                       "recorded_paid": _money_opt(ar.get("recorded_paid")),
                       "reversed_amount": _money_opt(ar.get("reversed_amount")),
                       "balance": _money_opt(ar.get("balance")),
                       "evidence_status": ar.get("evidence_status"), "order_status": ar.get("order_status"),
                       "unknown_fields": unknown}
            if ordered_d is None or due_d is None:
                pend_check("应收订单金额与销售订单一致", "应收 ordered_amount/due_amount 缺失，保留待核实（不按 0 处理）")
            else:
                chk("应收订单金额与销售订单一致",
                    abs(ordered_d - amount) <= _TOL and (ar.get("currency") or "") == currency,
                    f"应收 ordered_amount={ar.get('ordered_amount')} {ar.get('currency')}，订单金额={amount:.2f} {currency}", "high")
            if due_d is not None and paid_d is not None and bal_d is not None:
                chk("应收余额勾稽（balance = due − paid）", abs((due_d - paid_d) - bal_d) <= _TOL,
                    f"due={due_d:.2f}，paid={paid_d:.2f}，balance={bal_d:.2f}")
            else:
                pend_check("应收余额勾稽（balance = due − paid）",
                           f"应收字段缺失（{', '.join(unknown) or 'due_amount/recorded_paid/balance'}），保留待核实，不按 0 处理")
            if due_d is not None and paid_d is not None:
                chk("已收金额不超过应收", paid_d <= due_d + _TOL, f"paid={paid_d:.2f}，due={due_d:.2f}")
            else:
                pend_check("已收金额不超过应收", "应收 due_amount/recorded_paid 缺失，保留待核实")
            ev_status = str(ar.get("evidence_status") or "")
            if ev_status == "verified":
                checks.append({"name": "应收凭证已验证", "passed": True, "detail": f"evidence_status={ev_status}"})
            elif ev_status in ("mismatch", "", "unknown", "待核实"):
                pend_check("应收凭证已验证", f"evidence_status={ev_status or '缺失'}，应收记录保留待核实（不代表订单已收款）")
            else:
                chk("应收凭证已验证", False, f"evidence_status={ev_status}", "low")
            if rev_d is not None:
                chk("应收冲减与已退款退货金额一致", abs(rev_d - refund_total) <= _TOL,
                    f"应收 reversed_amount={ar.get('reversed_amount')}，已完成退款退货合计 {refund_total:.2f} {currency}")
            else:
                pend_check("应收冲减与已退款退货金额一致", "应收 reversed_amount 缺失，保留待核实（不按 0 处理）")
            chk("应收状态与订单状态一致", (ar.get("order_status") or "") == (order.get("status_text") or ""),
                f"应收状态={ar.get('order_status')}，订单状态={order.get('status_text')}")
        else:
            chk("存在对应应收记录", False, "未查询到该订单的应收记录", "medium")

        refund_status = order.get("refund_status") or ""
        if refund_total > 0 and refund_status not in ("已退款", "部分退款"):
            chk("退款状态与退货单一致", False,
                f"存在已完成退款退货 {refund_total:.2f} {currency}，但订单 refund_status=「{refund_status or '空'}」", "medium")
        else:
            chk("退款状态与退货单一致", True,
                f"订单 refund_status=「{refund_status or '空'}」，已完成退款退货合计 {refund_total:.2f} {currency}")

        historical_fx = None
        fx_lookup_error = None
        try:
            historical_fx = ds.find_exchange_history_for_order(order_sn=order_sn, order_id=order.get("id"))
        except ERPError as exc:
            fx_lookup_error = exc.message
        warnings = []
        if historical_fx is None:
            warnings.append(f"未查询到订单 {order_sn} 的历史汇率记录（按单保存汇率缺失），不做汇率折算、不使用当前汇率替代"
                            + (f"；查询失败：{fx_lookup_error[:80]}" if fx_lookup_error else ""))
        elif not historical_fx.get("rate"):
            warnings.append(f"历史订单 {order_sn} 保存汇率缺失（evidence_status={historical_fx.get('evidence_status')}），不做汇率折算、不使用当前汇率替代")

        inv_info = [{"invoice_no": i.get("invoice_no"), "amount": _money(i.get("amount")), "status": i.get("status"),
                     "currency": i.get("currency")} for i in invoices]
        if not invoices:
            checks.append({"name": "商业发票", "passed": True, "detail": "该订单未关联商业发票（发票为历史批次数据，不影响订单/应收核对）"})

        status_key = "anomaly" if anomalies else ("pending_review" if pending_review else "consistent")
        result = {
            "order_no": order_sn, "kind": "sales", "status_key": status_key,
            "status_label": "存在差异" if anomalies else ("待核实" if pending_review else "核对一致"),
            "order": {"order_sn": order_sn, "id": order.get("id"), "status_text": order.get("status_text"),
                      "fulfillment_status": order.get("fulfillment_status"), "payment_status": order.get("payment_status"),
                      "refund_status": refund_status, "currency": currency, "amount": _money(amount),
                      "order_time": order.get("order_time"), "store_name": order.get("store_name"),
                      "platform": order.get("platform"), "tracking_no": order.get("tracking_no"), "carrier": order.get("carrier"),
                      "items": [{"sku": i.get("sku"), "quantity": i.get("quantity"), "unit_price": _money(i.get("unit_price")),
                                 "product_id": i.get("product_id")} for i in item_list]},
            "ar": ar_info,
            "returns": [{"return_no": r.get("return_no"), "state": r.get("state"), "refund_amount": _money_opt(r.get("refund_amount")),
                         "currency": r.get("currency"), "reason": r.get("reason"), "created_at": r.get("created_at"),
                         "refunded_at": r.get("refunded_at"), "received_at": r.get("received_at"),
                         "refund_view": r.get("refund_view")} for r in returns],
            "refund_actual": refund_actual_rows,
            "refund_total_actual": _money(refund_total),
            "invoices": inv_info, "checks": checks, "anomalies": anomalies,
            "pending_review": pending_review,
            "historical_fx": historical_fx,
            "summary_text": (f"订单 {order_sn}（{order.get('status_text')}，{amount:.2f} {currency}）与应收、退货三方核对："
                             f"{'发现 ' + str(len(anomalies)) + ' 项差异' if anomalies else ('待核实 ' + str(len(pending_review)) + ' 项' if pending_review else '一致')}；"
                             f"已完成退款退货(actual) {refund_total:.2f} {currency}，应收冲减 {(_money_opt(ar.get('reversed_amount')) if ar else 0) if ar else 0}。"),
            "suggestion": "存在差异时请按应收账款明细与退货单人工复核；如需调账，由财务在 ERP 中按流程处理。" if anomalies else "无需处理。",
        }
        return AgentResult(
            agent=self.id, action="order_check", summary=result["summary_text"], data=result, warnings=warnings,
            evidence=[{"source": "ERP 销售订单", "ref": order_sn, "detail": f"{order.get('status_text')}，{amount:.2f} {currency}"},
                      {"source": "ERP 应收", "ref": order_sn, "detail": "有应收记录" if ar else "无应收记录"},
                      {"source": "ERP 退货单", "ref": f"order_id={order.get('id')}", "detail": f"{len(returns)} 条退货记录"}],
            meta={"engine": "reconciliation", "cache": ds.cache_info()},
        )

    def _po_order_check(self, order_no: str, po: dict) -> AgentResult:
        sn = po.get("order_sn") or order_no
        try:
            ap = ds.ap_for_order(sn)
        except ERPError as exc:
            raise AgentError("DATA_UNAVAILABLE", f"ERP 应付账款查询暂不可用：{exc.message}", 503)
        amount = _D(po.get("amount"))
        items = po.get("item_list") or []
        checks: list[dict] = []
        anomalies: list[dict] = []

        def chk(name: str, passed: bool, detail: str, severity: str = "medium"):
            checks.append({"name": name, "passed": bool(passed), "detail": detail})
            if not passed:
                anomalies.append({"name": name, "severity": severity, "detail": detail})

        ap_info = None
        if ap:
            ap_info = {"order_sn": ap.get("order_sn"), "currency": ap.get("currency"), "ordered_amount": _money(ap.get("ordered_amount")),
                       "due_amount": _money(ap.get("due_amount")), "recorded_paid": _money(ap.get("recorded_paid")),
                       "reversed_amount": _money(ap.get("reversed_amount")), "balance": _money(ap.get("balance")),
                       "evidence_status": ap.get("evidence_status"), "order_status": ap.get("order_status")}
            chk("应付金额与采购单金额一致", abs(_D(ap.get("ordered_amount")) - amount) <= _TOL,
                f"应付 ordered_amount={ap.get('ordered_amount')}，采购单 amount={amount:.2f}", "high")
            chk("应付状态与采购单状态一致", (ap.get("order_status") or "") == (po.get("status_text") or ""),
                f"应付状态={ap.get('order_status')}，采购单状态={po.get('status_text')}")
            if ap.get("due_amount") is not None and ap.get("recorded_paid") is not None and ap.get("balance") is not None:
                due_d, paid_d, bal_d = _D(ap.get("due_amount")), _D(ap.get("recorded_paid")), _D(ap.get("balance"))
                chk("应付余额勾稽（balance = due − paid）", abs((due_d - paid_d) - bal_d) <= _TOL,
                    f"due={ap.get('due_amount')}，paid={ap.get('recorded_paid')}，balance={ap.get('balance')}")
                if (po.get("status_text") or "") == "已完成" and bal_d > _TOL:
                    chk("已完成采购单无剩余应付余额", False, f"采购单已完成但应付余额仍为 {ap.get('balance')}", "high")
            else:
                checks.append({"name": "应付明细完整性", "passed": False,
                               "detail": f"evidence_status={ap.get('evidence_status')}，应付未提供 due/paid/balance 明细，无法完成余额勾稽"})
                anomalies.append({"name": "应付明细缺失", "severity": "medium",
                                  "detail": f"evidence_status={ap.get('evidence_status')}，无法完成余额勾稽"})
            if (ap.get("evidence_status") or "") != "verified":
                chk("应付凭证已验证", False, f"evidence_status={ap.get('evidence_status')}", "low")
        else:
            chk("存在对应应付记录", False, "未查询到该采购单的应付记录", "medium")
        items_total = sum((_D(i.get("amount")) for i in items), Decimal("0"))
        if items:
            chk("采购单金额与明细合计一致", abs(items_total - amount) <= _TOL,
                f"采购单金额 {amount:.2f}，明细合计 {items_total:.2f}", "high")
        status_key = "anomaly" if anomalies else "consistent"
        result = {
            "order_no": sn, "kind": "purchase", "status_key": status_key,
            "status_label": "存在差异" if anomalies else "核对一致",
            "po": {"order_sn": sn, "status_text": po.get("status_text"), "supplier_name": po.get("supplier_name"),
                   "amount": _money(amount), "purchase_currency": po.get("purchase_currency"), "order_time": po.get("order_time"),
                   "planned_arrival": po.get("planned_arrival"), "received_qty": po.get("received_qty"), "pending_qty": po.get("pending_qty"),
                   "warehouse_name": po.get("warehouse_name"),
                   "items": [{"sku": i.get("sku"), "product_name": i.get("product_name"), "quantity": i.get("quantity"),
                              "price": _money(i.get("price")), "amount": _money(i.get("amount"))} for i in items]},
            "ap": ap_info, "checks": checks, "anomalies": anomalies,
            "summary_text": (f"采购单 {sn}（{po.get('status_text')}，{amount:.2f} {po.get('purchase_currency') or ''}）与应付账款核对："
                             f"{'发现 ' + str(len(anomalies)) + ' 项差异/提示' if anomalies else '一致'}。"),
            "suggestion": "存在差异时请核对采购单状态、入库验收与付款核销记录。" if anomalies else "无需处理。",
        }
        return AgentResult(
            agent=self.id, action="order_check", summary=result["summary_text"], data=result,
            evidence=[{"source": "ERP 采购单", "ref": sn, "detail": f"{po.get('status_text')}，{amount:.2f}"},
                      {"source": "ERP 应付账款", "ref": sn, "detail": "有应付记录" if ap else "无应付记录"}],
            meta={"engine": "reconciliation", "cache": ds.cache_info()},
        )
