# -*- coding: utf-8 -*-
"""全局配置（真实数据版）。

- 业务数据全部来自 ERP OpenAPI（只读：仅 GET + 取 token 的 POST）；
- 本地 SQLite 仅保存应用状态（客服会话、验收记录、选品调研快照），不保存任何模拟业务数据；
- 客服业务规则（如 7 天无理由、48 小时发货）属于平台规则配置，来自需求文档，不是业务数据。
"""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]


def _load_dotenv(path: Path) -> None:
    """加载项目根目录 .env（不覆盖已存在的进程环境变量；.env 已被 .gitignore 忽略）。"""
    if not path.is_file():
        return
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].strip()
        os.environ.setdefault(key, value)


_load_dotenv(BASE_DIR / ".env")

DATA_DIR = BASE_DIR / "data"
CACHE_DIR = DATA_DIR / "cache"
WEB_DIR = BASE_DIR / "web"
OUTPUT_DIR = BASE_DIR / "output"
# 仅应用状态（chat_messages / acceptance_runs / research_runs），不含模拟业务数据
STATE_DB_PATH = Path(os.environ.get("DIANSHANG_STATE_DB", str(DATA_DIR / "app_state.db")))

# --------------------------------------------------------------------------
# ERP 接口（来源：ERP接口测试记录.xlsx，账号 admin / admin，只读使用，不修改任何数据）
# --------------------------------------------------------------------------
ERP = {
    "base_url": os.environ.get("ERP_BASE_URL", "https://47.107.76.124/lingxing-erp").rstrip("/"),
    # §12.3：ERP 凭据从进程环境变量或本地 .env 读取，不在代码中硬编码默认账号密码
    "app_id": os.environ.get("ERP_APP_ID", ""),
    "app_secret": os.environ.get("ERP_APP_SECRET", ""),
    "verify_ssl": os.environ.get("ERP_VERIFY_SSL", "0") in ("1", "true", "True"),
    "timeout": float(os.environ.get("ERP_TIMEOUT", "90")),
    "cache_enabled": os.environ.get("ERP_CACHE", "1") not in ("0", "false", "False"),
    "page_size": int(os.environ.get("ERP_PAGE_SIZE", "100")),
}

# 只读白名单：仅允许对这些路径发起 GET；除取 token 外不发送任何写请求
ERP_GET_PATHS = {
    "/api/health", "/api/v1/me",
    "/api/v1/inventory", "/api/v1/stock/balances", "/api/v1/stock/transfers", "/api/v1/inventory-aging",
    "/api/v1/products", "/api/v1/suppliers", "/api/v1/supplier-quotes",
    "/api/v1/replenishment", "/api/v1/sales-orders", "/api/v1/sales-report", "/api/v1/dashboard",
    "/api/v1/shipments", "/api/v1/purchase-orders", "/api/v1/approvals", "/api/v1/audit-logs",
    "/api/v1/exchange-rates", "/api/v1/exchange-rates/history",
    "/api/v1/commercial-invoices", "/api/v1/accounts-receivable", "/api/v1/accounts-payable",
    "/api/v1/ad-traffic", "/api/v1/ad-report", "/api/v1/sales-returns",
}
ERP_TOKEN_PATH = "/api/auth-server/oauth/access-token"

# 缓存 TTL（秒）：真实数据快照缓存，避免重复请求与慢查询；页面「刷新数据」可强制拉取
ERP_CACHE_TTL = {
    "/api/health": 20,
    "/api/v1/me": 3600,
    "/api/v1/dashboard": 120,
    "/api/v1/products": 21600,
    "/api/v1/suppliers": 21600,
    "/api/v1/supplier-quotes": 21600,
    "/api/v1/inventory": 900,
    "/api/v1/stock/balances": 900,
    "/api/v1/stock/transfers": 900,
    "/api/v1/inventory-aging": 1800,
    "/api/v1/replenishment": 900,
    "/api/v1/sales-orders": 1800,
    "/api/v1/sales-report": 21600,
    "/api/v1/shipments": 900,
    "/api/v1/purchase-orders": 900,
    "/api/v1/approvals": 900,
    "/api/v1/audit-logs": 600,
    "/api/v1/exchange-rates": 21600,
    "/api/v1/exchange-rates/history": 21600,
    "/api/v1/commercial-invoices": 1800,
    "/api/v1/accounts-receivable": 1800,
    "/api/v1/accounts-payable": 1800,
    "/api/v1/ad-traffic": 1800,
    "/api/v1/ad-report": 1800,
    "/api/v1/sales-returns": 900,
}
DEFAULT_CACHE_TTL = 900

# 平台运行期参数（由 runtime_config 热更新）
PLATFORM = {"default_policy_version": os.environ.get("DEFAULT_POLICY_VERSION", "v1")}

# --------------------------------------------------------------------------
# 平台业务规则（客服口径，来自需求文档）
# --------------------------------------------------------------------------
RULES = {
    "return_window_days": 7,          # 签收后 7 天无理由
    "ship_sla_hours": 48,             # 付款后 48 小时内发货
    "refund_stages": ["申请提交", "平台审核", "原路到账"],
    "max_reply_chars": 300,           # 客服回复长度上限（约 200 token 级）
    "overdue_shipment_days": 7,       # 货件预计到港超过 X 天未收货视为超期（供应链告警）
}

# --------------------------------------------------------------------------
# 选品调研九步流程参数
# --------------------------------------------------------------------------
def _env_float(name: str, default: float) -> float:
    try:
        v = os.environ.get(name)
        return float(v) if v not in (None, "") else default
    except (TypeError, ValueError):
        return default


RESEARCH = {
    "default_marketplace": os.environ.get("DEFAULT_MARKETPLACE", "US").upper(),
    "default_currency": os.environ.get("DEFAULT_CURRENCY", "USD").upper(),  # FR-018 默认币种
    "default_timeframe": os.environ.get("DEFAULT_TIMEFRAME", "12m"),
    "profit_price_usd": _env_float("DEFAULT_PRICE_USD", 29.99),
    "profit_cost_usd": _env_float("DEFAULT_COST_USD", 8.50),  # V1.2 文档默认成本 $8.50（无 ERP 成本时按汇率折 CNY）
    "profit_cost_cny": _env_float("DEFAULT_COST_CNY", 40.0),  # 兼容旧配置的兜底示例成本
    "profit_weight_kg": _env_float("DEFAULT_WEIGHT_KG", 0.6),
    "profit_length_cm": 25.0,
    "profit_width_cm": 18.0,
    "profit_height_cm": 12.0,
    "profit_category": "default",
    "profit_target_margin": _env_float("PROFIT_TARGET_MARGIN", 0.25),  # 低于目标利润率提前终止
    "trend_abort_direction": "down",
    "weights": {"market": 0.30, "trend": 0.15, "competition": 0.25, "profit": 0.20, "supply": 0.10},
    "grade_thresholds": {"A": 80, "B": 65, "C": 50},  # FR-012：A≥80 / B≥65 / C≥50 / D<50
    "amazon_max_products": 60,         # 单次市场概览最多解析商品数
    "tool_cache_hours": _env_float("TOOL_CACHE_HOURS", 6.0),  # FR-016 工具结果缓存默认 TTL 6 小时
    "trend_fallback_direction": "stable",
    "trend_fallback_confidence": "Low",
    "fee_table": {
        # 亚马逊美国站参考费率（测算用，界面会标注为估算口径）
        "referral_rate": 0.15, "referral_min": 0.30, "fba_base": 4.75, "fba_per_kg": 0.85,
        "storage_per_unit": 0.35, "return_rate": 0.03, "return_loss_rate": 0.5,
        # FR-010 尺寸档位与关税
        "fba_small_standard": 3.22, "fba_oversize_base": 6.85,
        "small_weight_kg": 0.45, "small_max_cm": [25.0, 18.0, 10.0],
        "oversize_weight_kg": 0.9, "oversize_max_cm": [35.0, 25.0, 18.0],
        "import_duty_rate": 0.0,
    },
}

RESEARCH["fee_tables"] = {
    "US": RESEARCH["fee_table"],
    # 以下为非美站点测算参考表（估算口径，正式决策须以对应站点费率与当地政策为准）
    "UK": {**RESEARCH["fee_table"], "referral_rate": 0.15, "referral_min": 0.25, "fba_base": 3.50, "fba_per_kg": 0.60,
           "storage_per_unit": 0.30, "fba_small_standard": 2.50, "fba_oversize_base": 5.50, "import_duty_rate": 0.20},
    "DE": {**RESEARCH["fee_table"], "referral_rate": 0.15, "referral_min": 0.25, "fba_base": 3.40, "fba_per_kg": 0.60,
           "storage_per_unit": 0.30, "fba_small_standard": 2.30, "fba_oversize_base": 5.20, "import_duty_rate": 0.19},
    "JP": {**RESEARCH["fee_table"], "referral_rate": 0.10, "referral_min": 0.30, "fba_base": 2.50, "fba_per_kg": 0.40,
           "storage_per_unit": 0.25, "fba_small_standard": 1.80, "fba_oversize_base": 4.00, "import_duty_rate": 0.10},
    "CA": {**RESEARCH["fee_table"], "referral_rate": 0.15, "referral_min": 0.30, "fba_base": 4.20, "fba_per_kg": 0.70,
           "storage_per_unit": 0.30, "fba_small_standard": 2.80, "fba_oversize_base": 6.00, "import_duty_rate": 0.05},
}

# 爬虫配置（沿用爬虫脚本默认值，可由环境变量覆盖）
CRAWLER = {
    "timeout": float(os.environ.get("CRAWLER_TIMEOUT", "10")),
    "max_retries": int(os.environ.get("CRAWLER_MAX_RETRIES", "3")),
    "delay": float(os.environ.get("CRAWLER_DELAY", "1.0")),
    "amazon_enabled": os.environ.get("AMAZON_CRAWL", "1") not in ("0", "false", "False"),
    "trends_enabled": os.environ.get("TRENDS_CRAWL", "1") not in ("0", "false", "False"),
    "trends_cache_hours": float(os.environ.get("TRENDS_CACHE_HOURS", "12")),
    "trends_timeout": float(os.environ.get("TRENDS_TIMEOUT", "30")),
    "trends_proxy": os.environ.get("TRENDS_PROXY", ""),
    # 供应商实时寻源（1688 / Alibaba.com 公开搜索页；1688 需要用户本人登录 Cookie，不绕过验证）
    "supplier_enabled": os.environ.get("SUPPLIER_CRAWL", "1") not in ("0", "false", "False"),
    "supplier_alibaba_enabled": os.environ.get("ALIBABA_CRAWL", "1") not in ("0", "false", "False"),
    "supplier_1688_enabled": os.environ.get("ALIBABA_1688_CRAWL", "1") not in ("0", "false", "False"),
    "supplier_timeout": float(os.environ.get("SUPPLIER_CRAWL_TIMEOUT", "15")),
    "supplier_cache_minutes": float(os.environ.get("SUPPLIER_CACHE_MINUTES", "30")),
    "supplier_limit": int(os.environ.get("SUPPLIER_CRAWL_LIMIT", "8")),
    "supplier_1688_cookie": os.environ.get("SUPPLIER_1688_COOKIE", ""),
    "supplier_1688_cookie_file": os.environ.get("SUPPLIER_1688_COOKIE_FILE", ""),
    "supplier_proxy": os.environ.get("SUPPLIER_CRAWL_PROXY", ""),
}

def _resolve_llm_config() -> dict:
    """解析大模型配置（OpenAI 兼容 /chat/completions 或 Anthropic /messages）。

    优先级：
      1. 显式 LLM_BASE_URL + LLM_API_KEY（可配 LLM_MODEL / LLM_TIMEOUT）；
      2. LLM_PROVIDER=anthropic 且提供 ANTHROPIC_API_KEY；
      3. 系统环境 DEEPSEEK_API_KEY（可选 DEEPSEEK_API_BASE，默认 https://api.deepseek.com）；
      4. 系统环境 QWEN_API_KEY（可选 QWEN_BASE_URL，默认阿里云百炼 DashScope 兼容模式）；
      5. 仅 ANTHROPIC_API_KEY（默认 https://api.anthropic.com/v1）。
    未配置任何 Key 时自动禁用，客服 Agent 使用离线规则引擎。
    """
    explicit_base = (os.environ.get("LLM_BASE_URL") or "").strip().rstrip("/")
    explicit_key = (os.environ.get("LLM_API_KEY") or "").strip()
    anthropic_key = (os.environ.get("ANTHROPIC_API_KEY") or "").strip()
    provider_override = (os.environ.get("LLM_PROVIDER") or "").strip().lower()
    base, key, provider, default_model = explicit_base, explicit_key, "openai-compatible", "qwen2.5-3b-instruct"
    if provider_override == "anthropic" and anthropic_key:
        base = explicit_base or (os.environ.get("ANTHROPIC_BASE_URL") or "https://api.anthropic.com/v1").strip().rstrip("/")
        key = explicit_key or anthropic_key
        provider, default_model = "anthropic", "claude-3-5-sonnet-latest"
    elif not (base and key):
        ds_key = (os.environ.get("DEEPSEEK_API_KEY") or "").strip()
        qw_key = (os.environ.get("QWEN_API_KEY") or "").strip()
        if ds_key:
            base = explicit_base or (os.environ.get("DEEPSEEK_API_BASE") or "https://api.deepseek.com").strip().rstrip("/")
            key = explicit_key or ds_key
            provider, default_model = "deepseek", "deepseek-chat"
        elif qw_key:
            base = explicit_base or (os.environ.get("QWEN_BASE_URL") or "https://dashscope.aliyuncs.com/compatible-mode/v1").strip().rstrip("/")
            key = explicit_key or qw_key
            provider, default_model = "qwen", "qwen-plus"
        elif anthropic_key:
            base = explicit_base or (os.environ.get("ANTHROPIC_BASE_URL") or "https://api.anthropic.com/v1").strip().rstrip("/")
            key = explicit_key or anthropic_key
            provider, default_model = "anthropic", "claude-3-5-sonnet-latest"
    model = (os.environ.get("LLM_MODEL") or "").strip() or default_model
    return {
        "base_url": base, "api_key": key, "model": model, "provider": provider,
        "timeout": float(os.environ.get("LLM_TIMEOUT", "20")),
    }


# 可选大模型接入（OpenAI 兼容协议）。未配置时客服 Agent 使用离线规则引擎。
LLM_CONFIG = _resolve_llm_config()


def llm_enabled() -> bool:
    """是否启用大模型增强。设置 LLM_ENABLED=0 或 LLM_DISABLED=1 可强制关闭（保留系统环境 Key 时仍回退规则引擎）。"""
    if (os.environ.get("LLM_DISABLED") or "").strip().lower() in ("1", "true", "on", "yes"):
        return False
    if (os.environ.get("LLM_ENABLED") or "").strip().lower() in ("0", "false", "off", "no"):
        return False
    return bool(LLM_CONFIG["base_url"] and LLM_CONFIG["api_key"])


def now() -> datetime:
    """系统当前时间（用于账期、超期等真实时间计算）。"""
    return datetime.now()


def today():
    return datetime.now().date()
