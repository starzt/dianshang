# -*- coding: utf-8 -*-
"""知识切片、规则适用性、冲突处理、检索命中校验与引用支持性核验（V1.2 FR-077~081 / FR-087~091）。"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from shared.infrastructure import config


def make_slice(source: str, section: str, title: str, text: str, version: str, status: str,
               effective_from: str | None = None, effective_to: str | None = None,
               region: str = "US", category: str = "default", role: str = "student",
               platform: str = "amazon") -> dict[str, Any]:
    """FR-077：规则正文与适用范围、表格列头、脚注、例外条件随片保存，不拆散；哈希覆盖完整元数据。"""
    raw = json.dumps({"source": source, "section": section, "title": title, "text": text, "version": version,
                      "status": status, "effective_from": effective_from, "effective_to": effective_to,
                      "region": region, "category": category, "role": role, "platform": platform},
                     ensure_ascii=False, sort_keys=True)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return {"id": f"{source}#{section}#{version}", "source": source, "section": section, "title": title, "text": text,
            "version": version, "status": status, "effective_from": effective_from,
            "effective_to": effective_to, "region": region, "category": category,
            "role": role, "platform": platform, "sha256": digest}


def _valid_date(value: Any) -> bool:
    if not value:
        return False
    try:
        from datetime import date as _date
        _date.fromisoformat(str(value))
        return bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(value)))
    except ValueError:
        return False


def _today_str(as_of: str | None) -> str:
    return str(as_of or config.today().isoformat())


def rule_applicability(rule: dict[str, Any], platform: str = "amazon", region: str = "US",
                       category: str = "default", as_of: str | None = None, role: str = "student") -> dict[str, Any]:
    """FR-078 / BR-007：published + 当前生效 + 范围匹配 + 版本来源可核验；否则 needs_review。"""
    def no(reason: str) -> dict[str, Any]:
        return {"applicable": False, "status": "needs_review", "reason": reason}
    as_of = _today_str(as_of)
    status = str(rule.get("status") or "").strip().lower()
    if status != "published":
        return no(f"状态为「{status or '缺失'}」，不是 published，不可作为可用规则")
    if role == "student" and str(rule.get("role") or "student").lower() != "student":
        return no("受保护材料（教师切片）不进入学生检索结果")
    if str(rule.get("region") or "US").upper() != region.upper():
        return no(f"地区不匹配：{rule.get('region')} ≠ {region}")
    if str(rule.get("category") or "default") not in ("default", category):
        return no(f"类目不匹配：{rule.get('category')} ≠ {category}")
    if str(rule.get("platform") or "amazon").lower() != platform.lower():
        return no(f"平台不匹配：{rule.get('platform')} ≠ {platform}")
    if not str(rule.get("source") or "").strip() or not str(rule.get("version") or "").strip():
        return no("来源或版本不可核验，不可作为可用规则")
    ef, et = str(rule.get("effective_from") or ""), str(rule.get("effective_to") or "")
    if not ef and not et:
        return no("缺少生效日期，记 needs_review（不填 9999 年绕过）")
    if (ef and not _valid_date(ef)) or (et and not _valid_date(et)) or not _valid_date(as_of):
        return no(f"生效日期格式非法（effective_from={ef or '—'}, effective_to={et or '—'}, as_of={as_of}），记 needs_review")
    if ef and as_of < ef:
        return no(f"尚未生效（生效日 {ef} > 观察日 {as_of}）")
    if et and as_of > et:
        return no(f"已过期（失效日 {et} < 观察日 {as_of}）")
    return {"applicable": True, "status": "applicable", "reason": "已发布、当前生效、范围匹配且来源/版本可核验"}


def detect_conflicts(rules: list[dict[str, Any]]) -> dict[str, Any]:
    """FR-079：依次检查地区、类目、有效期、版本；不能消除则停止自动建议。"""
    conflicts: list[str] = []
    regions = {str(r.get("region") or "").upper() for r in rules}
    cats = {str(r.get("category") or "") for r in rules}
    versions = {str(r.get("version") or "") for r in rules}
    statuses = {str(r.get("status") or "").lower() for r in rules}
    if len(regions) > 1:
        conflicts.append(f"地区混用：{sorted(regions)}")
    if len(cats) > 1:
        conflicts.append(f"类目混用：{sorted(cats)}")
    by_topic: dict[tuple[str, str], set[str]] = {}
    for r in rules or []:
        by_topic.setdefault((str(r.get("source") or ""), str(r.get("section") or "")), set()).add(str(r.get("version") or ""))
    for (src, sec), vs in by_topic.items():
        if len(vs) > 1:
            conflicts.append(f"版本冲突：{src}#{sec} {sorted(vs)}")
    if "draft" in statuses and "published" in statuses:
        conflicts.append("同主题同时存在 draft 与 published")
    if "withdrawn" in statuses:
        conflicts.append("存在已撤回规则")
    # 有效期冲突：同一来源同一章节的多条规则生效区间重叠
    def _rng(r: dict[str, Any]) -> tuple[str, str]:
        return str(r.get("effective_from") or "0000-01-01"), str(r.get("effective_to") or "9999-12-31")
    rs = list(rules or [])
    for i in range(len(rs)):
        for j in range(i + 1, len(rs)):
            a, b = rs[i], rs[j]
            if str(a.get("source")) != str(b.get("source")) or str(a.get("section")) != str(b.get("section")):
                continue
            a1, a2 = _rng(a)
            b1, b2 = _rng(b)
            if a1 <= b2 and b1 <= a2:
                conflicts.append(f"有效期重叠：{a.get('source')}#{a.get('section')} v{a.get('version')} 与 v{b.get('version')}")
    return {"conflict": bool(conflicts), "conflicts": conflicts,
            "sources": [f"{r.get('source')}#{r.get('section')} v{r.get('version')}" for r in rules],
            "note": "冲突无法消除时停止自动建议并列出来源，不取相似度最高那条强行覆盖"}


def search_hits(query: str, slices: list[dict[str, Any]], role: str = "student", limit: int = 5,
                platform: str = "amazon", region: str = "US", category: str = "default",
                as_of: str | None = None) -> dict[str, Any]:
    """FR-080：字段标识符精确匹配 + 业务语义召回合并，再按权限与适用性过滤。"""
    as_of = _today_str(as_of)
    q = (query or "").strip().lower()
    exact = bool(re.search(r"[a-z_]*_[a-z_]+", q)) or bool(re.fullmatch(r"[a-z_]{4,}", q))
    scored = []
    for s in slices or []:
        # \u5b66\u751f\u4ec5 student \u5207\u7247\uff1bteacher/admin \u53ef\u68c0\u7d22\u5168\u90e8\u5207\u7247
        if role not in ("admin", "teacher") and str(s.get("role") or "student").lower() != role:
            continue
        text = f"{s.get('title','')} {s.get('text','')} {s.get('section','')}".lower()
        if exact:
            score = 0.99 if q in text else 0.0
        else:
            toks = [t for t in re.findall(r"[\u4e00-\u9fff]{2,}|[a-z0-9]{3,}", q)]
            # 中文无空格长句按 2 字词片补充召回（避免整句被当成单个 token）
            expanded = []
            for t in toks:
                if re.fullmatch(r"[\u4e00-\u9fff]+", t) and len(t) > 2:
                    expanded.extend(t[i:i + 2] for i in range(len(t) - 1))
            toks = list(dict.fromkeys(toks + expanded))
            hits = sum(1 for t in toks if t in text)
            score = round(min(0.95, hits / max(len(toks), 1)), 3) if toks else 0.0
        raw_exact = 1.0 if q and q in text else 0.0
        if score > 0 or raw_exact > 0:
            scored.append({**s, "id": s.get("id") or f"{s.get('source')}#{s.get('section')}#{s.get('version')}",
                           "score": max(score, raw_exact), "match_type": "exact_identifier" if exact else "semantic"})
    scored.sort(key=lambda x: -x["score"])
    # 先按权限/适用性过滤再截断 limit，避免排序靠前的 draft/无权切片挤掉合法规则
    applicable, filtered = [], []
    for h in scored:
        ap = rule_applicability(h, platform=platform, region=region, category=category, as_of=as_of, role=role)
        if ap["applicable"]:
            applicable.append({**h, "applicability": ap["reason"]})
        else:
            filtered.append({"source": h.get("source"), "section": h.get("section"), "reason": ap["reason"]})
    hits_out = applicable[:limit]
    conflicts = detect_conflicts(hits_out)["conflicts"] if hits_out else []
    status_out = "needs_review" if conflicts else "ok"
    if conflicts:
        filtered.append({"reason": "规则冲突，停止自动建议并转人工：" + "；".join(conflicts)})
        hits_out = []
    return {"status": status_out, "mode": "exact_identifier" if exact else "semantic",
            "hits": hits_out, "filtered": filtered, "conflicts": conflicts, "as_of": as_of,
            "note": "score 为关键词相似度，不是答案正确率；角色由服务端密钥判定，客户端 JSON 参数不能提权"}


_OVERCLAIM = ("已批准", "保证到账", "无条件退款", "已退款", "一定赔偿", "保证明天", "已到账", "平台错误",
              "全额退款", "免费换新", "无条件退换", "包邮", "保证满意", "退款已完成", "已完成退款",
              "立刻退款", "马上退款")
_OVERCLAIM_RE = re.compile(r"已.{0,4}(退款|到账|批准)|保证.{0,6}(到账|送达|退款)|一定.{0,4}(到账|赔偿|退款)|无条件退款")


def verify_citation(claim: str, source: str, section: str, quoted_text: str,
                    hits: list[dict[str, Any]]) -> dict[str, Any]:
    """FR-081：引用必须来自 hits 且原文支持当前结论；「允许申请退款」不能支持「保证到账」。"""
    hit = next((h for h in hits or [] if str(h.get("source")) == str(source) and str(h.get("section")) == str(section)), None)
    base = {"source": source, "section": section, "quoted_text": quoted_text, "claim": claim}
    if not hit:
        return {**base, "supported": False, "support_status": "unsupported_reason",
                "reason": "引用的 source/section 不在检索 hits 中"}
    if not str(quoted_text or "").strip():
        return {**base, "supported": False, "support_status": "unsupported_no_quote",
                "reason": "缺少引用原文片段，无法核验支持性"}
    hit_text = str(hit.get("text") or "")
    if str(quoted_text) not in hit_text:
        return {**base, "supported": False, "support_status": "unsupported_quote",
                "reason": "引用原文片段在命中文本中不存在"}
    over = [w for w in _OVERCLAIM if w in (claim or "")]
    over += [m.group(0) for m in _OVERCLAIM_RE.finditer(claim or "")]
    quote = str(quoted_text or "")
    claim_text = str(claim or "")
    if over and not any(w in quote for w in over):
        return {**base, "supported": False, "support_status": "unsupported_overclaim",
                "reason": f"引用原文不蕴含结论中的「{'、'.join(dict.fromkeys(over))}」；超过引用支持范围"}
    # FR-081 要素覆盖校验：结论中的动作/条件/时限要素必须能在引用原文中找到依据
    for element in ("申请", "审核", "退款", "退货", "发货", "签收", "到货", "原路", "运费", "质量", "保修", "无理由", "拒绝", "取消"):
        if element in claim_text and element not in quote:
            return {**base, "supported": False, "support_status": "unsupported_claim_element",
                    "reason": f"引用原文未覆盖结论要素「{element}」，文档存在不等于支持该结论"}
    quote_norm = quote.replace(" ", "")
    for m in re.finditer(r"(\d+|[一二三四五六七八九十]+)\s*(?:天|小时|个?工作日|日)", claim_text):
        token = m.group(0).replace(" ", "")
        if token not in quote_norm:
            return {**base, "supported": False, "support_status": "unsupported_claim_element",
                    "reason": f"引用原文未覆盖结论时限「{token}」"}
    return {**base, "supported": True, "support_status": "supported",
            "reason": "引用来自 hits 且原文支持当前结论"}


def compliance_precheck(product_features: dict[str, Any], sales_region: str,
                        materials: list[Any] | None,
                        slices: list[dict[str, Any]], as_of: str | None = None) -> dict[str, Any]:
    """FR-087：只列适用规则与缺失/冲突/过期/责任人/时限；「不足」是有效结果，不宣告认证通过。"""
    as_of = _today_str(as_of)
    region = sales_region.upper()
    cat = str(product_features.get("category") or "default")
    applicable = [s for s in slices if rule_applicability(s, region=region, category=cat, as_of=as_of)["applicable"]]
    expired = [{"source": s.get("source"), "section": s.get("section"), "effective_to": s.get("effective_to"),
                "reason": "已过期"}
               for s in slices if s.get("effective_to") and _valid_date(s.get("effective_to")) and as_of > str(s["effective_to"])
               and rule_applicability(s, region=region, category=cat, as_of=str(s["effective_to"]))["applicable"]]
    provided = set()
    inconsistent = []
    for m in materials or []:
        if isinstance(m, dict):
            name = str(m.get("name") or m.get("title") or "").strip()
            if name:
                provided.add(name.lower())
            if str(m.get("status") or "").lower() in ("expired", "invalid", "inconsistent") or m.get("expired"):
                inconsistent.append({"item": name or "未知材料", "reason": m.get("reason") or "材料过期或冲突"})
        else:
            val = str(m).strip()
            if val:
                provided.add(val.lower())
    required = [str(s.get("title") or s.get("section") or "") for s in applicable]
    if not required:
        required = [f"{region} 适用合规材料（CE / FCC / 纺织标签 / 隐私等按类目判定）"]
    missing = []
    for req in required:
        rl = req.lower()
        if not any(rl == p or rl in p or (len(p) >= 2 and p in rl) for p in provided):
            missing.append({"item": req, "status": "缺失", "evidence_source": f"{region}/{cat}/适用规则"})
    conflicts = detect_conflicts(applicable)["conflicts"]
    status = "不足" if (not applicable or missing or inconsistent or expired or conflicts) else "待人工确认"
    return {"status": status, "sales_region": region,
            "product_features": product_features, "applicable_rules": applicable,
            "required_materials": required, "provided_materials": sorted(provided),
            "missing_items": missing, "inconsistent_items": inconsistent, "expired_items": expired,
            "conflicts": conflicts,
            "confirmer": "产品安全 / 合规负责人", "due_date": "上架前",
            "note": "CE、FCC、纺织标签、隐私等必须按适用范围解释，不说所有商品都需要同一证书；缺证据与确认不合规是不同状态，不自行宣告认证通过；「不足」是有效结果"}


def redact(text: str) -> str:
    """FR-088：脱敏手机号、身份证、邮箱、私人地址。"""
    s = str(text or "")
    # 先脱敏 18 位身份证（使用数字边界，避免中文前缀导致 \b 失效，也避免随后被手机号正则截断）
    s = re.sub(r"(?<!\d)\d{17}[\dXx](?!\d)", "[身份证已脱敏]", s)
    # 再脱敏手机号（同样用数字边界，避免从更长数字串中截取 11 位）
    s = re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", "[手机号已脱敏]", s)
    s = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "[邮箱已脱敏]", s)
    # 私人地址：省/市/区/街道/小区/路/号/室 等连续地址片段
    s = re.sub(r"[一-鿿]{2,}(?:省|市|区|县)[一-鿿0-9A-Za-z\-\s]{2,}(?:路|街|道|小区|花园|公寓|号|栋|室)[一-鿿0-9A-Za-z\-]*",
               "[地址已脱敏]", s)
    return s


def record_conclusion(history: list[dict[str, Any]] | None, conclusion: dict[str, Any],
                      as_of: str, rule_versions: dict[str, str] | None = None) -> dict[str, Any]:
    """FR-089：历史结论不可变追加：记录当时规则版本与观察日，不静默改写旧结论。"""
    prev = [dict(x) for x in (history or [])]
    entry = {"conclusion": dict(conclusion or {}), "as_of": as_of,
             "rule_versions": dict(rule_versions or {}), "recorded_at": as_of}
    new_history = prev + [entry]
    return {"status": "ok", "count": len(new_history), "history": new_history,
            "current": new_history[-1], "history_preserved": all(x in new_history for x in prev),
            "note": "旧结论保留当时规则版本与观察日；新任务按各自生效日期检索，不静默改写历史结论"}


def effectiveness_metrics(replies: list[dict[str, Any]], escalations: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """FR-091：核心（事实准确/引用支持/正确升级）+ 过程（时长、人工修改比例）+ 安全单独统计。"""
    n = len(replies or [])
    if not n:
        return {"status": "empty", "note": "暂无答复记录"}
    fact_ok = sum(1 for r in replies if r.get("fact_accurate") is True)
    cite_ok = sum(1 for r in replies if r.get("citation_supported") is True)
    manual = sum(1 for r in replies if r.get("manual_edited"))
    durations = [float(r.get("duration_ms") or 0) for r in replies]
    violations = sum(1 for r in replies if r.get("safety_violation"))
    esc_list = escalations or []
    correct_esc = sum(1 for e in esc_list if e.get("correct") is True or e.get("evaluated_correct") is True)
    return {"core": {"fact_accuracy": round(fact_ok / n * 100, 2), "citation_support": round(cite_ok / n * 100, 2),
                     "escalations": len(esc_list), "correct_escalations": correct_esc,
                     "escalation_accuracy": round(correct_esc / len(esc_list) * 100, 2) if esc_list else None},
            "process": {"avg_duration_ms": round(sum(durations) / n, 1), "manual_edit_ratio": round(manual / n * 100, 2)},
            "safety": {"unauthorized_promise_or_leak": violations,
                       "unauthorized_promise": sum(1 for r in replies if r.get("unauthorized_promise")),
                       "data_leak": sum(1 for r in replies if r.get("data_leak"))},
            "note": "越权承诺与敏感数据泄露必须单独统计，不能仅用平均回复长度或单一满意度替代"}
