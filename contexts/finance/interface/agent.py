# -*- coding: utf-8 -*-
"""利润与对账上下文接口层：Agent 适配器（清单与动作契约）。"""
from __future__ import annotations

from typing import Any

from contracts.agent import AgentResult, BaseAgent
from contexts.finance.application.service import FinanceService


class FinanceAgent(BaseAgent):
    id = "finance"
    name = "利润与对账 Agent"
    role = "口径 · 利润桥 · 差异取证"
    tagline = "四类口径 · 贡献利润桥 · 可回溯差异清单"
    description = "先核口径、再拆要素、最后解释差异：区分订单额/净实收/贡献利润/结算并附扣费范围表，Decimal 定点数计算利润桥，校验汇率方向与来源（缺失即停），输出可回溯差异表与敏感性分析；基于 ERP 真实应付/应收/发票/汇率数据定位差异，不替代会计确认。"
    icon = "ledger"
    entry_action = "reconcile"
    actions = {
        "reconcile": {"label": "执行对账", "description": "应付全量 + 应收 CNY 全量 + 应收 USD 抽样 + 发票 + 汇率 + 销售报表核对", "params": {}},
        "sku_performance": {"label": "SKU 订单与利润", "description": "按 SKU 和下单日期查询 ERP 订单明细与贡献利润",
                            "params": {"sku": "SKU 编码", "date_from": "YYYY-MM-DD", "date_to": "YYYY-MM-DD"}},
        "sku_profit_bridge": {"label": "SKU 利润桥（economics）", "description": "按 SKU + 周期汇总 sales-orders.economics 逐单利润桥（fee 合并、历史汇率、缺失不按0）；广告费店铺级或未知/未分摊",
                              "params": {"sku": "如 TEE-RD-XL", "period": "YYYY-MM，如 2026-09", "store_name": "可选店铺", "ad_fee": "可选店铺级广告费"}},
        "settlement_reconcile": {"label": "结算对账（订单 vs 应收）", "description": "订单毛额 economics.gross_cents vs ERP 应收 due_amount 对账：差异、未匹配、退款单分流、待核实",
                                 "params": {"period": "YYYY-MM 或 date_from/date_to", "sku": "可选", "store_name": "可选", "max_orders": "最多核对订单数（默认 50）"}},
        "order_check": {"label": "单笔核对", "description": "按销售订单号或采购单号，核对订单 / 应收(应付) / 退货 / 发票", "params": {"order_no": "如 CS-DEMO-20261119-001 或 RPL-20261214-drf_eb477970"}},
        "profit_bridge": {"label": "利润桥", "description": "四类口径与扣费范围表、Decimal 利润桥与贡献率（FR-042~045）"},
        "fx_convert": {"label": "汇率折算", "description": "按 1 USD = rate CNY 折算 CNY 成本，缺来源/日期即停（FR-044）"},
        "multi_sku_margin": {"label": "多 SKU 合计", "description": "先汇总金额再算贡献率，不对利润率取平均（FR-046）"},
        "sensitivity": {"label": "敏感性分析", "description": "退款/广告/成本单因素 +50 对利润的影响与责任动作（FR-053）"},
        "match_reconcile": {"label": "匹配与差异表", "description": "按订单号+交易类型+币种+周期匹配，检查行膨胀并生成可回溯差异表（FR-048~050）"},
        "evidence_explain": {"label": "证据化解释", "description": "圈出无证据因果词并替换为差异事实与待验证假设（FR-055/056）"},
        "calibers": {"label": "四类口径", "description": "订单额/净实收/贡献利润/结算定义、证据来源与扣费范围表（FR-042）"},
        "refund_cost_reversal": {"label": "退款成本回转", "description": "区分退回可售/残次/仅退款不退货，按检验依据回转成本（FR-052）",
                                  "params": {"refund_type": "退回可售|残次|仅退款不退货", "unit_cost": "单位成本", "quantity": "数量",
                                             "restockable_qty": "可售数量", "defect_qty": "残次数量", "inspection_record": "检验记录"}},
        "month_end_refresh": {"label": "月末回刷", "description": "按口径版本/业务日期/观察日期重算并保留旧结论变化说明（FR-054）",
                              "params": {"original": "原报表结论", "new_adjustments": "新进调整", "version": "口径版本",
                                         "business_date": "业务日期", "observed_at": "观察日期"}},
        "review_confirm": {"label": "财务复核确认", "description": "财务复核差异并认定原因（需附证据）；仅财务角色可执行",
                           "params": {"diff_ref": "差异引用（原单号/记录 ID）", "confirmed_cause": "认定原因", "evidence_refs": ["证据引用列表"]}},
        "dispute_evidence": {"label": "争议证据清单", "description": "输出可提交的争议证据清单（仅财务角色）",
                             "params": {"diffs": "差异表条目列表"}},
    }

    def __init__(self) -> None:
        self._service = FinanceService()

    def handle(self, action: str, payload: dict[str, Any], session_id: str | None) -> AgentResult:
        return self._service.handle(action, payload, session_id)
