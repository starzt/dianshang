# -*- coding: utf-8 -*-
"""选品分析 Agent（问答窗口 + 九步选品调研流程，真实数据版）。

动作：
- ask：问答入口。用户输入自然语言问题 → 解析关键词/站点/SKU/售价/成本/重量/MOQ/试销/头程 →
  执行九步调研（市场概览 → 趋势分析 → 类目穿透 → 竞品分析 → 评论分析 → 关键词研究 → 利润测算 → 供应商寻源 → 综合评分）。
  支持多轮追问：缺信息主动追问、参数微调重跑、基于当前报告的回答。
- research：显式参数入口（兼容表单/程序化调用），同样执行九步流程；若仅传 question/message 则转 ask。
- history：最近调研记录；get_run：按 run_id 读取完整报告；options：示例提问与参数说明。
"""
from __future__ import annotations

from typing import Any

from shared.infrastructure import config
from contexts.selection.infrastructure import erp_repository as ds
from contracts.agent import AgentError, AgentResult
from shared.infrastructure.erp import ERPError
from contexts.selection.domain import intent as intent_mod
from contexts.selection.domain import query_parser
from contexts.selection.application import pipeline, tools as tools_mod
from contexts.selection.application import report as report_mod
from contexts.selection.application.qa import qna_reply

EXAMPLES = [
    {"label": "针织半身裙（有 ERP 报价与历史订单）", "keyword": "knit skirt", "marketplace": "US", "sku": "SKT-BK-M",
     "price_usd": 36.99, "weight_kg": 0.35, "moq": 50, "trial_qty": 100,
     "question": "帮我调研针织半身裙在美国站的机会，SKU 用 SKT-BK-M，售价 36.99 美元，重量 0.35kg，起订量 50，试销 100 件"},
    {"label": "纯棉圆领T恤（无 ERP 报价，展示缺失维度）", "keyword": "T恤", "marketplace": "US", "sku": "TS04-IV-2XL",
     "price_usd": 29.99, "weight_kg": 0.3, "moq": 20, "trial_qty": 100,
     "question": "帮我看看纯棉圆领T恤，SKU TS04-IV-2XL，售价 29.99 美元，重量 0.3kg，MOQ 20，试销 100 件"},
    {"label": "索尼耳机（高客单，报价 3 家）", "keyword": "wireless headphones", "marketplace": "US", "sku": "Sony-WH-1000",
     "price_usd": 249.0, "weight_kg": 0.6, "moq": 100, "trial_qty": 100,
     "question": "调研 wireless headphones，SKU Sony-WH-1000，售价 249 美元，重量 0.6kg，MOQ 100"},
    {"label": "碎花连衣裙", "keyword": "floral dress", "marketplace": "US", "sku": "DRS-BK-M",
     "price_usd": 42.99, "weight_kg": 0.3, "moq": 50, "trial_qty": 100,
     "question": "帮我分析碎花连衣裙在美国站能不能做，SKU DRS-BK-M，售价 42.99 美元，起订量 50"},
]
FOLLOWUP_EXAMPLES = [
    "如果售价改成 32 美元再算一次",
    "成本 55 元、MOQ 30 呢？",
    "为什么趋势分这么低？",
    "综合评分的依据是什么？",
    "供应商报价和资金占用情况怎么样？",
]
PARAM_LABELS = {
    "keyword": "关键词", "marketplace": "站点", "sku": "ERP SKU", "price_usd": "售价(USD)",
    "cost_cny": "采购成本(CNY)", "weight_kg": "重量(kg)", "moq": "起订量 MOQ",
    "trial_qty": "试销数量", "extra_freight_cny": "头程运费(CNY)", "timeframe": "趋势范围",
    "max_price_cny": "采购单价上限(CNY)", "max_moq": "起订量上限(件)",
}


def _params_text(params: dict[str, Any]) -> str:
    parts = []
    for k, label in PARAM_LABELS.items():
        if params.get(k) not in (None, ""):
            v = params[k]
            if k == "price_usd":
                parts.append(f"售价 ${v}")
            elif k == "cost_cny":
                parts.append(f"成本 ¥{v}")
            elif k == "extra_freight_cny":
                parts.append(f"头程 ¥{v}")
            elif k == "weight_kg":
                parts.append(f"重量 {v}kg")
            elif k == "trial_qty":
                parts.append(f"试销 {v} 件")
            elif k == "moq":
                parts.append(f"MOQ {v}")
            elif k == "max_price_cny":
                parts.append(f"采购单价上限 ¥{v}")
            elif k == "max_moq":
                parts.append(f"起订量上限 {v} 件")
            else:
                parts.append(f"{label} {v}")
    return "、".join(parts) or "未指定参数（将使用 ERP 与默认口径）"


class SelectionService:
    id = "selection"
    name = "选品调研 Agent"
    role = "问答式九步选品调研"
    tagline = "提问即调研 · 意图路由 · 市场 · 趋势 · 竞品 · 利润 · 供应商 · 综合评分"
    description = "V1.2 选品调研 Agent：意图识别与路由（完整调研 / 单工具查询 / 通用问答）、九步调研流程、结构化 Markdown 报告与五维加权评分；支持缺信息追问、参数微调重跑与基于报告的回答。外部数据来自 Amazon / Google Trends（失败即如实降级），成本、报价、汇率来自 ERP 真实数据。"
    icon = "compass"
    entry_action = "ask"
    actions = {
        "ask": {"label": "问答调研", "description": "输入自然语言问题，识别意图并路由到完整九步调研 / 单工具查询 / 通用问答",
                "params": {"message": "如：帮我调研针织半身裙在美国站的机会，SKU SKT-BK-M，售价 36.99 美元"}},
        "intent": {"label": "意图识别", "description": "仅分类意图并提取关键词、站点与附加参数（FR-001）",
                   "params": {"message": "用户输入"}},
        "tool": {"label": "单工具查询", "description": "执行单个选品分析工具并返回结构化结果（FR-002 / ACC-008）",
                 "params": {"intent": "market_overview|trend|competitor|profit|keyword|review|supplier|category|score", "keyword": "关键词", "marketplace": "US"}},
        "report": {"label": "Markdown 报告", "description": "按 run_id 输出含来源/证据/置信度/更新时间的结构化报告（FR-013）",
                   "params": {"run_id": "可选，默认最近一次调研"}},
        "research": {"label": "启动选品调研", "description": "显式参数执行九步流程，返回各阶段结果、综合评分与建议",
                     "params": {"keyword": "关键词", "marketplace": "US/UK/DE/JP/CA", "sku": "可选 ERP SKU", "price_usd": "售价 USD", "cost_cny": "采购成本 CNY（默认取 ERP 商品成本）", "weight_kg": "重量", "moq": "起订量（可选）", "trial_qty": "试销数量", "extra_freight_cny": "头程运费（可选）"}},
        "history": {"label": "调研历史", "description": "最近 12 次调研摘要"},
        "get_run": {"label": "读取报告", "description": "按 run_id 读取某次调研完整报告", "params": {"run_id": "如 RS20261224xxxx"}},
        "options": {"label": "演示示例", "description": "默认示例提问（真实 ERP SKU/类目/报价）与参数说明"},
        "progress": {"label": "调研阶段进度", "description": "按 progress_id 查询九步流程实时阶段状态（运行中/完成/失败/跳过，FR-017）",
                     "params": {"progress_id": "ask/research 传入的进度标识"}},
    }

    def __init__(self) -> None:
        self._sessions: dict[str, dict[str, Any]] = {}

    def handle(self, action: str, payload: dict[str, Any], session_id: str | None) -> AgentResult:
        if action == "ask":
            return self._ask(payload, session_id)
        if action == "intent":
            message = str(payload.get("message") or payload.get("question") or "").strip()
            if not message:
                raise AgentError("INVALID_PAYLOAD", "message 不能为空")
            try:
                products = ds.product_map()
            except ERPError:
                products = {}
            res = intent_mod.classify_intent(message, marketplace=payload.get("marketplace"), products=products)
            return AgentResult(agent=self.id, action="intent", summary=f"识别意图：{res['label']}（{res['keyword']}）",
                               data=res, meta={"engine": "intent-router"})
        if action == "tool":
            tool_intent = str(payload.get("intent") or "").strip()
            if tool_intent not in intent_mod.INTENTS or tool_intent in ("full_pipeline", "qna"):
                raise AgentError("INVALID_PAYLOAD", f"不支持的单工具意图：{tool_intent}")
            try:
                res = tools_mod.run_tool(tool_intent, payload)
            except tools_mod.ToolError as exc:
                # FR-002 / ACC-021：单工具失败降级为通用问答，不中断/不抛 503
                base_reply = qna_reply(str(payload.get("message") or payload.get("keyword") or ""), llm_enabled=config.llm_enabled())
                reply = base_reply + f"（单工具「{intent_mod.INTENT_LABELS.get(tool_intent, tool_intent)}」暂不可用：{str(exc)[:80]}，已降级为通用问答。）"
                return AgentResult(agent=self.id, action="tool", summary=reply,
                                   data={"qna": True, "reply": reply, "fallback_reason": str(exc)},
                                   warnings=[f"单工具失败已降级为通用问答：{str(exc)[:80]}"],
                                   meta={"engine": "selection-qa", "intent": "qna"})
            return AgentResult(agent=self.id, action="tool", summary=f"{res['tool']}：{res['keyword']}",
                               data=res, meta={"engine": "selection-tool", "cached": res.get("cached", False)})
        if action == "report":
            rid = str(payload.get("run_id") or "").strip()
            rec = pipeline.get_run(rid) if rid else None
            if not rec and not rid:
                runs = pipeline.list_runs(1)
                rec = pipeline.get_run(runs[0]["run_id"]) if runs else None
            if not rec:
                raise AgentError("NOT_FOUND", f"未找到调研报告：{rid}", 404)
            md = rec.get("report_markdown") or report_mod.build_markdown_report(rec)
            return AgentResult(agent=self.id, action="report", summary=f"调研报告 {rec['run_id']}",
                               data={"run_id": rec["run_id"], "markdown": md}, meta={"engine": "report-builder"})
        if action == "research":
            if not (payload.get("keyword") or "").strip() and (payload.get("message") or payload.get("question")):
                res = self._ask(payload, session_id)
                res.action = "research"
                return res
            return self._research(payload)
        if action == "history":
            runs = pipeline.list_runs(12)
            return AgentResult(agent=self.id, action="history", summary=f"最近 {len(runs)} 次选品调研记录",
                               data={"runs": runs}, meta={"engine": "research-pipeline"})
        if action == "get_run":
            rid = str(payload.get("run_id") or "").strip()
            if not rid:
                raise AgentError("INVALID_PAYLOAD", "run_id 不能为空")
            rec = pipeline.get_run(rid)
            if not rec:
                raise AgentError("NOT_FOUND", f"未找到调研记录：{rid}", 404)
            return AgentResult(agent=self.id, action="get_run", summary=f"调研报告 {rid}（{rec.get('keyword')}）",
                               data=rec, meta={"engine": "research-pipeline"})
        if action == "options":
            return self._options()
        if action == "progress":
            pid = str(payload.get("progress_id") or "").strip()
            if not pid:
                raise AgentError("INVALID_PAYLOAD", "progress_id 不能为空")
            prog = pipeline.get_progress(pid)
            return AgentResult(agent=self.id, action="progress",
                               summary=f"调研进度：{prog.get('status')}（当前阶段 {prog.get('current') or '—'}）",
                               data=prog, meta={"engine": "selection-progress"})
        raise AgentError("UNKNOWN_ACTION", action)

    def _options(self) -> AgentResult:
        defaults = {
            "marketplaces": [
                {"code": "US", "label": "美国 (US)"}, {"code": "UK", "label": "英国 (UK)"}, {"code": "DE", "label": "德国 (DE)"},
                {"code": "JP", "label": "日本 (JP)"}, {"code": "CA", "label": "加拿大 (CA)"},
            ],
            "timeframes": [{"code": "3m", "label": "近 3 个月"}, {"code": "6m", "label": "近 6 个月"}, {"code": "12m", "label": "近 12 个月"}],
            "default_price_usd": config.RESEARCH["profit_price_usd"],
            "default_cost_cny": config.RESEARCH["profit_cost_cny"],
            "default_cost_usd": config.RESEARCH["profit_cost_usd"],
            "default_currency": config.RESEARCH["default_currency"],
            "default_weight_kg": config.RESEARCH["profit_weight_kg"],
            "target_margin": config.RESEARCH["profit_target_margin"],
            "weights": config.RESEARCH["weights"],
            "grade_thresholds": config.RESEARCH["grade_thresholds"],
            "tool_cache_hours": config.RESEARCH["tool_cache_hours"],
            "intents": [{"code": k, "label": intent_mod.INTENT_LABELS[k]} for k in intent_mod.INTENTS],
            "examples": EXAMPLES,
            "followup_examples": FOLLOWUP_EXAMPLES,
            "steps": [{"key": k, "name": n, "question": q} for k, n, q in pipeline.STAGE_NAMES],
            "notes": [
                "输入一句自然语言问题即可进入九步流程：自动识别关键词、站点、SKU、售价、成本、重量、MOQ、试销数量与头程运费；未提及项按 ERP 商品资料或默认口径补齐。",
                "多轮对话支持：信息不足时主动追问；直接说「售价改成 32 美元再算一次」「成本 55 元、MOQ 30 呢？」会沿用上一轮参数重跑；「为什么趋势分这么低？」等基于当前报告回答。",
                "Amazon 搜索不可用时：若选择了 ERP SKU，市场/竞品阶段改用 ERP 同类目真实商品作为替代样本并标记 Low 置信度；否则该阶段记为失败。",
                "Google Trends 不可用时：按业务说明降级为「稳定」方向、Low 置信度，趋势分按中性 55 分计，不触发终止。",
                "评论分析：按最多 5 个竞品 ASIN 请求 Amazon 评论页，每个 ASIN 最多采集 10 条；遇到限流、验证或不可用时如实降级。",
            ],
            "erp": {"sku_count": None, "status": "ok"},
        }
        try:
            products = ds.product_map()
            quotes = ds.load_quotes()
            skus_with_quotes = {str(q.get("sku") or "").strip() for q in quotes if q.get("enabled")}
            defaults["erp"] = {"sku_count": len(products), "quoted_sku_count": len(skus_with_quotes),
                               "quote_count": len(quotes), "status": "ok"}
        except ERPError as exc:
            defaults["erp"] = {"status": "unavailable", "error": exc.message}
        return AgentResult(agent=self.id, action="options", summary="选品问答示例与九步流程参数说明（真实 ERP SKU）",
                           data=defaults, meta={"engine": "research-pipeline", "cache": ds.cache_info()})

    # ------------------------------------------------------------------
    # 问答入口
    # ------------------------------------------------------------------
    def _session(self, session_id: str | None, reset: bool = False) -> dict[str, Any]:
        sid = session_id or "default"
        if len(self._sessions) > 60:
            for k in list(self._sessions)[:20]:
                self._sessions.pop(k, None)
        if reset or sid not in self._sessions:
            self._sessions[sid] = {"params": {}, "result": None}
        return self._sessions[sid]

    def _ask(self, payload: dict[str, Any], session_id: str | None) -> AgentResult:
        message = str(payload.get("message") or payload.get("question") or "").strip()
        if not message:
            raise AgentError("INVALID_PAYLOAD", "请输入您想调研的问题")
        state = self._session(session_id, reset=bool(payload.get("reset")))
        try:
            products = ds.product_map()
            fx = ds.load_exchange_rates()
        except ERPError as exc:
            raise AgentError("DATA_UNAVAILABLE", f"ERP 数据暂不可用：{exc.message}", 503)
        fx_rate = 7.12
        for r in fx.get("items") or []:
            if (r.get("base_currency") or "").upper() == "USD" and (r.get("quote_currency") or "").upper() == "CNY" and r.get("rate"):
                fx_rate = float(r["rate"])
                break
        parsed = query_parser.parse_question(message, products=products, fx_rate=fx_rate)
        p = parsed["params"]

        # 1) 基于当前报告的追问（不含参数调整、无新关键词）
        if parsed["is_followup_question"] and state.get("result"):
            reply = self._answer_report_question(state["result"], message, state.get("params") or {})
            data = {"followup": True, "reply": reply, "run_id": state["result"]["run_id"],
                    "parsed_params": state.get("params") or {}, "question": message}
            return AgentResult(agent=self.id, action="ask", summary=reply, data=data,
                               evidence=[{"source": "当前调研报告", "ref": state["result"]["run_id"], "detail": "基于已生成的九步调研结果回答"}],
                               meta={"engine": "selection-qa", "run_id": state["result"]["run_id"], "cache": ds.cache_info()})

        # 2) 意图识别与路由（V1.2 FR-001 / FR-002）
        intent = intent_mod.classify_intent(message, products=products)
        if parsed["is_adjustment"] and state.get("params"):
            # 多轮参数微调（如「成本 55 元、MOQ 30 呢？」）沿用上一轮参数重跑九步，不进入单工具分类
            intent = {**intent, "intent": "full_pipeline", "label": intent_mod.INTENT_LABELS["full_pipeline"]}
        if state.get("awaiting_keyword") and parsed["params"].get("keyword"):
            intent = {**intent, "intent": "full_pipeline", "label": intent_mod.INTENT_LABELS["full_pipeline"]}
        tool_intent = intent["intent"]
        tool_params = {**intent["additional_params"], "keyword": intent["keyword"], "marketplace": intent["marketplace"]}
        if tool_intent == "qna" and not parsed["is_adjustment"]:
            # FR-002：通用问答分支不因附带价格/成本等额外词误入九步流程（参数微调除外）
            reply = qna_reply(message, llm_enabled=config.llm_enabled())
            data = {"qna": True, "reply": reply, "intent": intent, "question": message}
            return AgentResult(agent=self.id, action="ask", summary=reply, data=data,
                               meta={"engine": "selection-qa", "intent": "qna", "cache": ds.cache_info()})
        if tool_intent not in ("full_pipeline", "qna"):
            try:
                tr = tools_mod.run_tool(tool_intent, tool_params)
                reply = self._tool_reply(tr)
                data = {"tool_result": tr, "reply": reply, "intent": intent, "cached": tr.get("cached", False), "question": message}
                return AgentResult(agent=self.id, action="ask", summary=reply, data=data,
                                   meta={"engine": "selection-tool", "intent": tool_intent, "cached": tr.get("cached", False), "cache": ds.cache_info()})
            except tools_mod.ToolError as exc:
                # FR-002：单工具查询失败或无对应工具时降级为通用问答
                base = qna_reply(message, llm_enabled=config.llm_enabled())
                reply = base + f"（单工具「{intent['label']}」暂不可用：{str(exc)[:80]}，已按流程降级为通用问答。）"
                data = {"qna": True, "reply": reply, "intent": intent, "fallback_reason": str(exc), "question": message}
                return AgentResult(agent=self.id, action="ask", summary=reply, data=data,
                                   warnings=[f"单工具失败已降级为通用问答：{str(exc)[:80]}"],
                                   meta={"engine": "selection-qa", "intent": "qna", "cache": ds.cache_info()})

        # 3) 合并参数：新主题开启新参数（但补全上一轮追问中已记录的草稿）；仅参数微调则沿用上一轮参数
        last = dict(state.get("params") or {})
        draft = {k: v for k, v in last.items() if k != "keyword"} if not last.get("keyword") else {}
        new_topic = bool(p.get("keyword")) and not (parsed["is_adjustment"] and last)
        if new_topic:
            params = dict(draft)
            params.update(p)
            # 切换到完全不同的新主题时，不继承上一轮完成报告的 SKU
            if last.get("keyword") and last.get("sku") and not p.get("sku"):
                params.pop("sku", None)
        else:
            params = dict(last)
            params.update(p)
        # 允许显式覆盖字段
        for k in ("price_usd", "cost_cny", "weight_kg", "moq", "trial_qty", "extra_freight_cny", "marketplace", "sku", "timeframe",
                  "max_price_cny", "max_moq"):
            if payload.get(k) not in (None, ""):
                params[k] = payload[k]

        # 4) 缺关键词：主动追问，保留已解析参数
        if not params.get("keyword"):
            state["params"] = params
            state["awaiting_keyword"] = True
            got = _params_text(params) if params else "暂无"
            reply = ("请问您想调研哪个品类或关键词？可以直接说品类名称（如「针织半身裙」「T恤」「knit skirt」），"
                     "或提供 ERP SKU（如 SKT-BK-M）。"
                     + (f"我已记录：{got}。" if params else "")
                     + " 收到后我会立即进入市场概览 → 趋势分析 → … → 综合评分的九步流程。")
            data = {"need_clarify": True, "reply": reply, "parsed_params": params, "notes": parsed["notes"],
                    "missing": ["keyword"], "question": message}
            return AgentResult(agent=self.id, action="ask", summary=reply, data=data,
                               meta={"engine": "selection-qa", "cache": ds.cache_info()})

        # 5) 运行九步流程
        progress_id = str(payload.get("progress_id") or "").strip() or None
        try:
            result = pipeline.run_research(params, progress_id=progress_id)
        except ValueError as exc:
            pipeline.progress_fail(progress_id, str(exc))
            raise AgentError("INVALID_PAYLOAD", str(exc))
        except ERPError as exc:
            pipeline.progress_fail(progress_id, exc.message)
            raise AgentError("DATA_UNAVAILABLE", f"ERP 数据暂不可用：{exc.message}", 503)
        except Exception as exc:  # noqa: BLE001 - 确保进度不会停在运行中
            pipeline.progress_fail(progress_id, f"{type(exc).__name__}: {exc}")
            raise
        state["params"] = params
        state["result"] = result
        state["awaiting_keyword"] = False
        reply = self._run_reply(result, params, bool(parsed["is_adjustment"] and last))
        sc = result["score"]
        stages = result["stages"]
        ok_n = sum(1 for s in stages if s["status"] == "ok")
        deg_n = sum(1 for s in stages if s["status"] in ("degraded", "missing"))
        data = {**result, "reply": reply, "parsed_params": params, "parse_notes": parsed["notes"],
                "intent": intent, "question": message, "suggestions": FOLLOWUP_EXAMPLES[:3]}
        evidence = [{"source": s["name"], "ref": s["source"] or "—", "detail": (s["summary"] or "")[:80]} for s in stages]
        warnings = []
        for s in stages:
            if s["status"] in ("degraded", "missing", "failed"):
                warnings.append(f"{s['name']}：{s['status']}" + (f"（{str(s.get('error'))[:60]}）" if s.get("error") else ""))
            elif s["status"] == "skipped":
                warnings.append(f"{s['name']}：流程提前终止已跳过")
        return AgentResult(
            agent=self.id, action="ask", summary=reply, data=data, evidence=evidence, warnings=warnings,
            meta={"engine": "selection-qa", "intent": "full_pipeline", "run_id": result["run_id"],
                  "data_confidence": result["data_confidence"],
                  "stages_ok": ok_n, "stages_degraded": deg_n, "cache": ds.cache_info()},
        )

    @staticmethod
    def _tool_reply(tr: dict[str, Any]) -> str:
        head = f"已完成「{tr['tool']}」单工具查询（关键词：{tr['keyword']}，{tr['marketplace']} 站）"
        pf = tr.get("profit")
        if pf:
            body = (f"：售价 ${pf['price_usd']:.2f}、采购成本 ¥{pf['cost_cny']:.2f}、{pf['size_tier']} FBA 费用，"
                    f"总成本 ${pf['total_cost_usd']:.2f}，净利润 ${pf['net_profit_usd']:.2f}，净利率 {pf['net_margin'] * 100:.1f}%"
                    f"（目标 {pf['target_margin'] * 100:.0f}%，{'达标' if pf['meets_target'] else '未达标'}）。").replace("：", "：", 1)
            return head + body + (f" 数据来源：{tr['source']}；更新时间 {tr['updated_at']}。" + ("（命中 6 小时缓存）" if tr.get("cached") else ""))
        trend = tr.get("trend")
        if trend:
            d = {"up": "上升", "down": "下降", "stable": "稳定"}.get(trend.get("direction"), "稳定")
            return (f"{head}：趋势方向「{d}」，增长率 {trend.get('growth')}%，峰值月份 "
                    f"{'、'.join(str(p.get('label')) for p in (trend.get('peak_months') or [])[:3]) or '—'}；"
                    f"置信度 {trend.get('confidence', 'Low')}，来源 {tr['source']}；更新时间 {tr['updated_at']}。")
        stage = tr.get("stage") or {}
        return (f"{head}：{stage.get('summary') or '暂无数据'} 置信度 {tr.get('confidence', 'Low')}，"
                f"来源 {tr.get('source', '—')}；更新时间 {tr['updated_at']}。" + ("（命中 6 小时缓存）" if tr.get("cached") else ""))

    @staticmethod
    def _run_reply(result: dict[str, Any], params: dict[str, Any], is_adjustment: bool) -> str:
        sc = result["score"]
        head = "已按调整后的参数" if is_adjustment else "已按你的问题"
        desc = _params_text({k: params[k] for k in ("keyword", "marketplace", "sku", "price_usd", "cost_cny", "weight_kg", "moq",
                                                    "trial_qty", "extra_freight_cny", "max_price_cny", "max_moq") if k in params})
        body = (f"{head}解析参数（{desc}）并完成九步调研：综合 {sc['total']} 分 · {sc['grade']} 级 · {sc['recommendation']}。"
                f"数据置信度「{result['data_confidence']}」，阶段正常 {sum(1 for s in result['stages'] if s['status'] == 'ok')}/9。")
        if result.get("abort_reason"):
            body += f" 流程在第 {result['aborted_at']} 步提前终止：{result['abort_reason']}。"
        a = result.get("assumptions") or {}
        if result.get("erp_sku") and not params.get("sku"):
            body += f" 已按关键词自动匹配 ERP 商品「{result.get('product_name') or result['erp_sku']}」（SKU {result['erp_sku']}）。"
        if a.get("price_source") or a.get("cost_source"):
            body += (f" 售价 ${float(a.get('price_usd') or 0):.2f}（{a.get('price_source') or '—'}）、"
                     f"采购成本 ¥{float(a.get('cost_cny') or 0):.2f}（{a.get('cost_source') or '—'}）。")
        body += " 下方展示完整九步明细；可继续追问「为什么趋势分这么低？」「供应商报价怎么样？」，或说「售价改成 32 美元再算一次」重新测算。"
        return body

    @staticmethod
    def _answer_report_question(result: dict[str, Any], message: str, params: dict[str, Any]) -> str:
        """基于已生成的报告做确定性回答，不编造报告外数据。"""
        st = {s["key"]: s for s in result.get("stages") or []}
        sc = result.get("score") or {}
        dims = {d["key"]: d for d in (sc.get("dims") or [])}
        m = message.lower()
        rid = result.get("run_id") or "—"
        if "趋势" in m:
            t = st.get("trend", {})
            d = (t.get("data") or {})
            direction = {"up": "上升", "down": "下降", "stable": "稳定"}.get(d.get("direction"), "稳定（降级）")
            return (f"参考报告 {rid} 第 2 步「趋势分析」：Google Trends 判定为「{direction}」，"
                    f"后半段均值较前半段 {d.get('growth', '—')}%，置信度 {t.get('confidence', 'Low')}。{t.get('summary', '')}"
                    + (" 数据不可用时按业务规则降级为稳定中性分 55，不代表已证实需求稳定。" if d.get("fallback") else "")
                    + " 如想更换时间范围，可说「近 6 个月再算一次」。")
        if any(k in m for k in ("评分", "得分", "等级", "为什么", "依据", "能进吗", "建议", "结论")):
            lowest = sorted([d for d in (sc.get("dims") or []) if d.get("score") is not None], key=lambda x: x["score"])[:2]
            low_txt = "；".join(f"{d['name']} {d['score']} 分（{d.get('reason', '')[:60]}）" for d in lowest)
            return (f"参考报告 {rid}：综合 {sc.get('total')} 分（{sc.get('grade')} 级），建议「{sc.get('recommendation')}」。"
                    f"按市场需求30%、趋势15%、竞争25%、盈利20%、供应链10%加权；缺失维度已剔除并重新归一化。"
                    + (f" 主要低分项：{low_txt}。" if low_txt else "")
                    + (f" 提前终止原因：{result.get('abort_reason')}。" if result.get("abort_reason") else "")
                    + " 可继续针对某个维度追问或更换参数重跑。")
        if any(k in m for k in ("利润", "净利", "售价", "成本", "费用", "赚钱")):
            pf = (st.get("profit", {}).get("data") or {}).get("profit") or {}
            return (f"参考报告 {rid} 第 7 步「利润测算」：售价 ${pf.get('price_usd', '—')}、成本 ¥{pf.get('cost_cny', '—')}、"
                    f"总成本 ${pf.get('total_cost_usd', '—')}、单件净利润 ${pf.get('net_profit_usd', '—')}、"
                    f"净利率 {round(float(pf.get('net_margin') or 0) * 100, 1)}%（目标 25%）。"
                    + ("低于目标，按业务规则在第 7 步后提前终止。" if not pf.get("meets_target") else "达到目标净利率。")
                    + " 费用为估算模型；可说「售价改成 32 美元再算一次」重新测算。")
        if any(k in m for k in ("供应商", "报价", "货源", "moq", "起订", "交期", "资金", "占款")):
            sd = st.get("supplier", {}).get("data") or {}
            s = sd.get("summary") or {}
            cap = sd.get("capital") or {}
            ex = sd.get("external") or {}
            exs = ex.get("sources") or {}
            ex_bits = []
            for key, label in (("alibaba", "Alibaba.com"), ("1688", "1688")):
                src = exs.get(key)
                if src:
                    ex_bits.append(f"{label} " + (f"成功 {src.get('count', 0)} 条" if src.get("ok") else f"未获取（{src.get('status') or 'error'}）"))
            moq_txt = f"，最低 MOQ {s.get('moq_min')}" if s.get("moq_min") is not None else ""
            lead_txt = f"、最短交期 {s.get('lead_min')} 天" if s.get("lead_min") is not None else ""
            return (f"参考报告 {rid} 第 8 步「供应商寻源」：ERP 启用报价 {s.get('erp_count', s.get('count', 0))} 条"
                    + (f"、外部实时线索 {s.get('external_count', 0)} 条" if s.get("external_count") else "")
                    + (f"（{'；'.join(ex_bits)}）" if ex_bits else "")
                    + moq_txt + lead_txt + "。"
                    + (f" 首批货款 ¥{cap.get('first_order_capital_cny')}（MOQ {cap.get('moq')} 件 × ¥{cap.get('unit_cost_cny')}）；"
                       + (f"计划试销 {cap.get('trial_qty')} 件需多备 {cap.get('extra_qty')} 件，多占用 ¥{cap.get('extra_capital_cny')}。" if cap.get("extra_qty") else "")
                       if cap else "")
                    + " ERP 与外部实时报价均仅为线索，需另行核验资质与样品；1688 实时搜索需要登录 Cookie，平台不绕过登录/验证。")
        if any(k in m for k in ("竞争", "竞品", "市场", "价格带", "品牌")):
            c = dims.get("competition") or {}
            mk = st.get("market", {})
            return (f"参考报告 {rid}：第 1 步市场概览「{mk.get('summary', '')[:120]}」"
                    f"竞争格局得分 {c.get('score', '未计入')}（{c.get('reason', '缺样本')}）。"
                    + " 可以追问「为什么竞争分低？」或提供 ERP SKU 重跑以获取同类目替代样本。")
        if "评论" in m:
            review = st.get("review") or {}
            data = review.get("data") or {}
            count = int(data.get("reviews_collected") or 0)
            if count:
                sentiment = data.get("sentiment") or {}
                shares = sentiment.get("percentages") or {}
                return (f"参考报告 {rid} 第 5 步「评论分析」：本次从 Amazon 评论页采集 {count} 条正文，"
                        f"星级情感占比正面 {shares.get('positive', '—')}%、中性 {shares.get('neutral', '—')}%、负面 {shares.get('negative', '—')}%；"
                        f"识别卖点 {len(data.get('selling_points') or [])} 类、痛点 {len(data.get('pain_points') or [])} 类。结果是竞品评论样本，不代表全部买家。")
            return (f"参考报告 {rid} 第 5 步「评论分析」：Amazon 评论页本次未返回可解析正文，"
                    f"因此评论洞察仍为缺失/低置信度。{review.get('summary') or '搜索卡片上的评论数不是已采集正文。'}")
        return (f"参考报告 {rid}（{result.get('keyword')} · {result.get('marketplace')} 站）：综合 {sc.get('total')} 分 · "
                f"{sc.get('grade')} 级 · {sc.get('recommendation')}。您可以追问「趋势」「利润」「供应商」「评分依据」，"
                "或说「售价改成 32 美元再算一次」按新参数重新走九步流程。")

    # ------------------------------------------------------------------
    # 显式参数入口（兼容原表单/API）
    # ------------------------------------------------------------------
    def _research(self, payload: dict[str, Any]) -> AgentResult:
        keyword = str(payload.get("keyword") or "").strip()
        if not keyword:
            raise AgentError("INVALID_PAYLOAD", "keyword 不能为空")
        progress_id = str(payload.get("progress_id") or "").strip() or None
        try:
            result = pipeline.run_research(payload, progress_id=progress_id)
        except ValueError as exc:
            pipeline.progress_fail(progress_id, str(exc))
            raise AgentError("INVALID_PAYLOAD", str(exc))
        except ERPError as exc:
            pipeline.progress_fail(progress_id, exc.message)
            raise AgentError("DATA_UNAVAILABLE", f"ERP 数据暂不可用：{exc.message}", 503)
        except Exception as exc:  # noqa: BLE001
            pipeline.progress_fail(progress_id, f"{type(exc).__name__}: {exc}")
            raise
        sc = result["score"]
        stages = result["stages"]
        ok_n = sum(1 for s in stages if s["status"] == "ok")
        deg_n = sum(1 for s in stages if s["status"] in ("degraded", "missing"))
        summary = (f"选品调研「{result['keyword']}」（{result['marketplace']}）{'已完成' if result['status'] == 'completed' else '已提前终止'}："
                   f"综合 {sc['total']} 分 · {sc['grade']} 级 · {sc['recommendation']}；阶段正常 {ok_n}/9、降级/缺失 {deg_n}/9、数据置信度「{result['data_confidence']}」"
                   + (f"；终止原因：{result['abort_reason']}" if result.get("abort_reason") else "") + "。")
        evidence = [{"source": s["name"], "ref": s["source"] or "—", "detail": (s["summary"] or "")[:80]} for s in stages]
        warnings = []
        for s in stages:
            if s["status"] in ("degraded", "missing", "failed"):
                warnings.append(f"{s['name']}：{s['status']}" + (f"（{str(s.get('error'))[:60]}）" if s.get("error") else ""))
            elif s["status"] == "skipped":
                warnings.append(f"{s['name']}：流程提前终止已跳过")
        return AgentResult(
            agent=self.id, action="research", summary=summary, data=result, evidence=evidence, warnings=warnings,
            meta={"engine": "research-pipeline", "run_id": result["run_id"], "data_confidence": result["data_confidence"],
                  "cache": ds.cache_info()},
        )
