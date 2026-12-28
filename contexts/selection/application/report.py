# -*- coding: utf-8 -*-
"""结构化选品调研报告生成（V1.2 FR-013 / ACC-007）。

每个结论必须附来源、证据、置信度、数据更新时间四个字段（表格呈现）；
生成失败时降级为各模块 JSON 数据的简单汇总。
"""
from __future__ import annotations

import json
from typing import Any

SECTIONS = [
    ("market", "市场概览"), ("trend", "趋势分析"), ("category", "类目穿透"),
    ("competitor", "竞品分析"), ("review", "评论洞察"), ("keyword", "关键词策略"),
    ("profit", "利润测算"), ("supplier", "供应商信息"), ("score", "综合评分与建议"),
]


def _stage_updated_at(stage: dict[str, Any], default: str) -> str:
    """FR-013：数据更新时间取各阶段真实抓取/缓存时间，不用报告生成时间冒充。"""
    data = stage.get("data") if isinstance(stage.get("data"), dict) else {}

    def _find(obj: Any, depth: int = 0) -> str | None:
        if depth > 3 or not isinstance(obj, dict):
            return None
        for key in ("data_timestamp", "fetched_at", "updated_at", "as_of"):
            val = obj.get(key)
            if val:
                return str(val)
        for key in ("stats", "trend", "external", "platforms", "inputs"):
            found = _find(obj.get(key), depth + 1)
            if found:
                return found
        return None

    return _find(data) or default


def build_markdown_report(result: dict[str, Any]) -> str:
    try:
        sc = result.get("score") or {}
        stages = {s["key"]: s for s in (result.get("stages") or [])}
        updated = result.get("generated_at") or "—"
        lines = [
            f"# 选品调研报告 · {result.get('keyword', '—')}（{result.get('marketplace', 'US')} 站）",
            "",
            "## 执行摘要",
            "",
            f"- 综合得分：**{sc.get('total', '—')} / 100**（{sc.get('grade', '—')} 级 · {sc.get('recommendation', '—')}）",
            f"- 数据置信度：{result.get('data_confidence', '—')} · 生成时间：{updated} · 报告编号：{result.get('run_id', '—')}",
            f"- 流程状态：{'完成' if result.get('status') == 'completed' else '提前终止'}",
            *([f"- 终止原因：第 {result.get('aborted_at')} 步 · {result.get('abort_reason')}"] if result.get("abort_reason") else []),
            "",
            *(["## 测算假设与口径", "",
                *[f"- **{k}**：{v}" for k, v in (result.get("assumptions") or {}).items()
                  if k in ("price_usd", "price_source", "cost_cny", "cost_source", "fx_rate_usd_cny",
                           "profit_target_margin", "marketplace", "keyword", "erp_sku", "sku_source",
                           "dimensions_cm", "import_duty_rate", "max_price_cny", "max_moq")],
                "", "> 售价、成本、汇率、尺寸与费率均为本次测算假设；缺数据时按业务规则标注未知或停止，不按 0 当完整结果。",
                ""] if result.get("assumptions") else []),
            "## 结论证据表（来源 / 证据 / 置信度 / 数据更新时间）",
            "",
            "| 结论 / 阶段 | 来源 | 证据 | 置信度 | 数据更新时间 |",
            "|------|------|------|--------|--------------|",
        ]
        conf_label = {"High": "高", "Medium": "中", "Low": "低"}
        for s in result.get("stages") or []:
            if s.get("status") == "skipped":
                continue
            summary = (s.get("summary") or "").replace("|", "｜").replace("\n", " ")[:110]
            ev = "；".join(f"{h.get('label')}={h.get('value')}" for h in (s.get("highlights") or [])[:3]) or (s.get("source") or "—")
            ev = ev.replace("|", "｜").replace("\n", " ")[:110]
            stage_updated = _stage_updated_at(s, updated)
            lines.append(f"| {s['index']}. {s['name']}：{summary} | {str(s.get('source') or '—').replace('|', '｜')} | {ev} | {conf_label.get(s.get('confidence'), s.get('confidence') or '—')} | {stage_updated} |")
        lines += ["", "## 各阶段明细", ""]
        for key, title in SECTIONS:
            s = stages.get(key)
            if not s:
                continue
            lines += [f"### {title}", "", f"- 状态：{s.get('status')} · 置信度：{s.get('confidence', '—')} · 来源：{s.get('source', '—')}",
                      "", str(s.get("summary") or "—"), ""]
            for h in (s.get("highlights") or [])[:6]:
                lines.append(f"- **{h.get('label')}**：{h.get('value')}" + (f"（{h.get('sub')}）" if h.get("sub") else ""))
            for note in (s.get("notes") or [])[:3]:
                lines.append(f"> 说明：{note}")
            lines.append("")
            if key == "supplier":
                candidates = (s.get("data") or {}).get("candidates") or []
                if candidates:
                    lines += ["| 来源 | 供应商 | 商品 | 原币报价 | 折合人民币 | MOQ | 商品链接 | 店铺链接 | 采集时间 |",
                              "|------|--------|------|----------|------------|-----|----------|----------|----------|"]
                    for c in candidates:
                        cells = [c.get("source_label") or c.get("source") or "ERP 报价库",
                                 c.get("supplier_name"), c.get("product_name"),
                                 c.get("price_text") or (f"{c.get('unit_price')} {c.get('currency') or ''}" if c.get("unit_price") is not None else None),
                                 c.get("unit_price_cny"), c.get("moq"), c.get("product_url"),
                                 c.get("supplier_url"), c.get("fetched_at")]
                        lines.append("| " + " | ".join(str(v if v is not None and v != "" else "—").replace("|", "｜").replace("\n", " ").replace("\r", " ") for v in cells) + " |")
                    lines.append("")
            if key == "category":
                plats = (s.get("data") or {}).get("platforms") or {}
                if plats:
                    lines += ["", "| 平台 | 状态 | 搜索词 | 商品数 | 价格区间（折合人民币） | 细分方向 |",
                              "|------|------|--------|--------|------------------------|----------|"]
                    for pk in ("1688", "alibaba"):
                        p = plats.get(pk)
                        if not p:
                            continue
                        pr = p.get("price") or {}
                        price_txt = (f"¥{pr.get('min_cny')}~¥{pr.get('max_cny')}" if pr.get("min_cny") is not None else "—")
                        nodes_txt = "、".join(n.get("name", "") for n in (p.get("nodes") or [])[:6]) or "—"
                        lines.append(f"| {p.get('label') or pk} | {p.get('status') or '—'} | {p.get('term') or '—'} | "
                                     f"{p.get('item_count', 0)} | {price_txt} | {nodes_txt} |")
                    lines.append("")
                    lines.append(f"> 说明：{(s.get('data') or {}).get('platform_note') or '平台节点来自公开搜索页商品标题分词聚合（启发式），非平台官方类目路径。'}")
                    lines.append("")
        lines += [
            "## 下一步行动建议",
            "",
            "1. 核对低置信度与缺失阶段（如评论正文、Google Trends、搜索量），必要时补充 ERP SKU 或调整参数重跑；",
            "2. 对高分项进入打样与供应商资质核验，对低分项先小批量试销或重新议价；",
            "3. 趋势下行或净利率低于目标时按业务规则放弃 / 调整定价，所有采购与上架动作保留人工确认。",
            "",
            f"> 免责声明：{result.get('disclaimer', '数据为估算 / 代理指标，仅供参考，不替代人工决策。')}",
        ]
        return "\n".join(lines)
    except Exception as exc:  # noqa: BLE001 - FR-013 降级：JSON 简单汇总
        return "# 选品调研报告（降级汇总）\n\n" + json.dumps(
            {"keyword": result.get("keyword"), "marketplace": result.get("marketplace"),
             "score": result.get("score"), "stages": [s.get("summary") for s in result.get("stages") or []],
             "fallback_reason": f"{type(exc).__name__}: {str(exc)[:120]}"},
            ensure_ascii=False, indent=2, default=str)
