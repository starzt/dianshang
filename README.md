# 电商智能运营中枢 · 跨境电商 Agent 平台（V1.2 · 真实 ERP 数据版）

依据《跨境电商 Agent 平台需求规格说明书 V1.2》与《选品调研九步流程业务说明》实现的跨境电商智能体平台：**选品调研、供应链计划、利润与对账、广告与经营、客服 / 退货与合规知识** 五个 Agent 统一接入只读 ERP 数据层，配套运营总览、V1.2 验收（ACC-001~046）与原生 Web 控制台。

- **数据真实**：业务数字全部来自 ERP 只读接口；本地只存应用状态与接口缓存；爬虫失败按业务规则降级，不编造。
- **大模型可选**：识别 `DEEPSEEK_API_KEY` / `QWEN_API_KEY` / `LLM_API_KEY` / `ANTHROPIC_API_KEY` 即启用，输出经护栏与事实一致性校验，未通过自动回退规则引擎。
- **选品问答**：`#/selection` 用自然语言提问，自动解析关键词 / 站点 / SKU / 售价 / 成本 / 重量 / MOQ / 试销 / 头程，进入九步调研；支持缺信息追问、参数微调重跑与基于报告的追问。
- **利润与对账（ERP economics）**：按 `03_profit_recon_erp_mapping.md` 接入 `sales-orders.economics`，页面按「输入订单/结算/汇率 → 口径核对 → 利润桥 → 对账匹配 → 差异表（可回溯+排序） → 证据化解释（财务确认后成结论）」组织；缺失 economics / 汇率 / AR 字段不按 0 处理。 
- **演示数据**：前端可填写的演示字段与正常结果见 [`docs/demo-data.md`](docs/demo-data.md)。

---

## 快速开始

环境：Python 3.10+。核心服务（后端 / 前端 / 五个 Agent / ERP 客户端）不依赖任何第三方库，可选安装 `requirements.txt` 中的爬虫依赖（`httpx`、`beautifulsoup4`、`pytrends`、`numpy`）。

```bash
pip install -r requirements.txt        # 可选：启用 Amazon / Trends / 供应商爬虫
python run.py                          # 启动 http://127.0.0.1:8000 并打开浏览器
# 常用参数：--port 9000 --no-browser --host 0.0.0.0 --reset-state --warm
```

首次冷启动从 ERP 同步数据约 20–60 秒，之后命中 `data/cache/erp` 缓存；页面右上角「同步」可重新拉取。ERP 地址、账号通过 `ERP_BASE_URL`、`ERP_APP_ID`、`ERP_APP_SECRET` 配置（见 `.env.example`）。

```bash
python -m unittest discover -s tests -v    # 169 项自动化测试
python scripts/accept_v12.py               # V1.2 验收 ACC-001~046（46 项）
python scripts/research_cli.py             # 选品调研 CLI（/help /tools /clear /cache /exit）
python scripts/test_ecommerce_model.py --model both   # 客服验收评测（18 条用例）
```

---

## 架构

**DDD 限界上下文 + 分层**：每个 Agent 是一个上下文，互不导入；API 只做协议与错误映射，组合根装配跨上下文能力。架构约束由 `tests/test_architecture.py` 做零依赖 AST 校验。

```
dianshang/
├── api/                 # HTTP 入口（main.py + routes/: agents/chat/overview/admin/maintenance/datalab/...）
├── composition/         # registry（Agent 注册与 dispatch）、overview（总览读模型）、acceptance（客服验收）
├── contracts/           # BaseAgent / AgentResult / AgentError 统一契约
├── shared/              # common（guardrails、textutil）、infrastructure（config/erp/datasets/llm/database/access_control）
├── contexts/            # 五个限界上下文，各含 domain / application / infrastructure / interface
│   ├── customer_service/  selection/  supply_chain/  finance/  advertising/
├── web/                 # 原生 SPA 控制台（无构建）
├── tests/               # 169 项测试
├── scripts/             # accept_v12 / research_cli / test_ecommerce_model
├── docs/                # users-roles / business-glossary / demo-data / architecture
├── data/                # knowledge_slices.json、runtime_config.json、状态库、缓存
├── output/              # 验收报告与 output/research/*.md
└── run.py
```

依赖规则：`shared` 为叶子层；`contracts` 不依赖上下文；上下文之间互不导入且不依赖 `api/composition`；每上下文严格 `interface → application → domain`；domain / application 不直接访问状态库。

---

## 五个模块

统一契约：输入 `(action, payload, session_id)`，输出 `{ok, agent, action, request_id, elapsed_ms, summary, data, evidence, warnings, meta, error}`；错误统一 `AgentError(code, message, http_status)`。

| Agent | 主要动作 | 数据来源与要点 |
|------|----------|----------------|
| **客服、退货与合规知识** `customer_service` | `chat` / `samples` / `rma_transition` / `four_numbers` / `return_rate` / `root_cause` / `textile_card` / `triage_3c` / `knowledge_search` / `rule_applicability` / `citation_check` / `compliance_precheck` / `redact` / `effectiveness` 等 | ERP 订单、退货单、商品。六类场景应答；不编造、不承诺送达 / 赔偿、不声称已执行；护栏 + 一致性校验 + 多语言；RMA、四数字、根因切分、3C 安全升级、规则适用性 / 引用核验、合规预审、脱敏。 |
| **供应链计划** `supply_chain` | `inventory_overview` / `replenishment_plan` / `logistics_coordination` / `plan_replenishment` / `select_supplier` / `run_pipeline` / `approve_order` / `pending_approvals` / `purchase_orders` / `purchase_order_detail` / `resume_run` / `audit_ledger` / `policy_versions` / `explain` | ERP 库存、补货建议、货件、采购单、供应商与报价、汇率。确定性补货公式与 8 类停止条件、合规过滤与加权评分、控制面（风险分级 / 自治矩阵 / 审批状态机 / 动作账本 / 策略版本）、检查点恢复、ERP 写入打桩；采购动作均需人工审批。 |
| **选品调研** `selection` | `ask` / `intent` / `tool` / `research` / `report` / `history` / `get_run` / `options` / `progress` | Amazon / Google Trends / 1688 / Alibaba.com + ERP 商品、报价、库存、汇率。九步流程、单工具与 6 小时缓存、11 类意图路由、带「来源 / 证据 / 置信度 / 更新时间」的 Markdown 报告、五维加权评分。 |
| **利润与对账** `finance` | `reconcile` / `sku_profit_bridge` / `settlement_reconcile` / `order_check` / `sku_performance` / `profit_bridge` / `fx_convert` / `multi_sku_margin` / `sensitivity` / `match_reconcile` / `evidence_explain` / `calibers` / `refund_cost_reversal` / `month_end_refresh` / `review_confirm` / `dispute_evidence` | ERP 应付 / 应收 / 发票 / 汇率 / 销售报表 / 销售订单 economics / 本地采购单。按业务流程完成口径核对 → 利润桥 → 对账匹配 → 差异表 → 证据化解释：economics 逐单利润桥（fee 合并行、历史汇率、广告费店铺级/未分摊）、订单毛额 `gross_cents` vs 应收 `due_amount` 对账（差异=预期−实际、退款单分流、行膨胀、未匹配双向、AR 缺失/mismatch 待核实）、可回溯差异与财务复核。 |
| **广告与经营** `advertising` | `overview` / `strategy` / `budget_plan` / `funnel` / `weighted_aggregate` / `group_check` / `dimension` / `drill_down` / `diagnose` / `breakeven` / `joint_card` / `mode_decision` / `experiment` / `list_experiments` / `brand_split` / `search_term_review` / `data_quality` / `refuse_check` / `approve_experiment` | ERP 广告汇总与投放明细、库存 / 补货。归因窗口与币种分组、金额加权指标、零分母 null、维度下钻、诊断与联合决策卡、单变量实验与 L2 审批、拒绝阻断；前端「经营决策工具」按需求合并为 4 个组合工具：维度读取与下钻、经营决策（盈亏线/联合卡/模式）、品牌词与搜索词审核、数据质量与拒绝阻断，每个结果附「结果解释」；**只出建议单，不自动调参**。 |

**运营总览**（`/api/overview`）：聚合真实 KPI、月度订单趋势、品类库存货值、五个 Agent 状态与待处理事项。

---

## 选品调研九步流程

严格按《业务说明》固定顺序执行：

| # | 阶段 | 数据来源 | 要点 |
|---|------|----------|------|
| 1 | 市场概览 | Amazon 搜索；失败且有 ERP SKU 时用 ERP 同类目样本替代 | 价格 / 评分 / 评论 / 品牌 / 新品占比；替代样本标记 `degraded + Low` |
| 2 | 趋势分析 | Google Trends | 后半均值 > 前半 × 1.1 为 `up`，< × 0.9 为 `down`；不可用时 `stable + Low`；**`down` 提前终止** |
| 3 | 类目穿透 | ERP 类目树；1688 / Alibaba.com 线索 | 根类目树、BSR 基准与规模（估算） |
| 4 | 竞品分析 | Amazon 样本或 ERP 替代样本 | 价格带、评分、页面完整度与 Listing 质量 |
| 5 | 评论分析 | Amazon 评论页（复用竞品 ASIN） | 星级情感、卖点 / 痛点、改进建议；缺失不编造 |
| 6 | 关键词研究 | Amazon 搜索建议 + 标题分词 | 核心词 / 长尾词 / 低竞争词分组；竞争度与 CPC 为启发式 |
| 7 | 利润测算 | ERP 汇率 + 费用模型 | 佣金 15%（最低 $0.30）、FBA 尺寸档位、仓储、运费、关税；**净利率 < 目标 25% 提前终止** |
| 8 | 供应商寻源 | ERP 报价库 + Alibaba.com / 1688 | 按人民币可比价升序，支持价格 / MOQ 约束，输出资金占用 |
| 9 | 综合评分 | 五维：需求 30% / 趋势 15% / 竞争 25% / 盈利 20% / 供应链 10% | 缺失维度剔除并重新归一化；A≥80 / B≥65 / C≥50 / D<50，对应 go / caution / abandon |

- 售价 / 成本优先级：用户输入 → ERP 商品 → 默认示例口径（默认售价 $29.99、成本 $8.50、目标利润率 25%、站点 US、缓存 TTL 6h）。
- 外部失败不中断流程，如实标记降级与置信度；不绕过 Amazon 验证码；1688 仅使用用户本人 Cookie。
- 每次调研自动落盘 `output/research/<run_id>.md`，可通过 `GET /api/research/markdown?run_id=` 获取。

---

## 利润与对账业务流程

按《00 需求规格说明书》§7.3/§8.3 与《03 利润与对账 ERP 接口字段映射》实现，前端 `#/finance` 按以下顺序展示：

```
输入订单 / 结算 / 汇率
        ↓
口径核对 → 利润桥 → 对账匹配
        ↓
差异表（可回溯 + 排序）
        ↓
证据化解释（财务确认后成结论）
```

- **口径核对**：四类口径（订单额 / 净实收 / 贡献利润 / 结算）与扣费范围表；汇率折算（方向固定 `1 USD = rate CNY`，缺来源/日期/汇率即停）；退款成本回转。
- **利润桥**：`sku_profit_bridge` 读取 `sales-orders.economics`（`gross_cents` / `fee_cents` 合并 / `refund_cents` / `settlement_cents` / `cogs_cny_cents` / `fx_cny_per_usd`），按 SKU + 时间区间汇总；缺少 economics / 历史汇率或 settlement 恒等式不符时单独列出、不按 0 计算；广告费为店铺/活动级，未提供时标记未知/未分摊。另含通用利润桥与多 SKU 合计。
- **对账匹配**：`settlement_reconcile` 以订单毛额 `gross_cents` 对比 ERP 应收 `due_amount`（差异 = 预期 − 实际，正 = 应收少记），含退款单分流、一单多应收行膨胀检查、`unmatched_expected` / `unmatched_actual` 双向未匹配、AR 字段 null 或 `evidence_status=mismatch` 保留待核实；手工明细对账支持符号语义（收/扣）校验、明细键匹配与行膨胀待核实。
- **差异表**：按金额影响排序、可回溯到原单号与原记录 ID；展示分类（已证实 / 假设）、费率版本、证据来源、待验证假设与下一步取证；支持生成争议证据清单。
- **证据化解释**：识别并改写无证据因果词；财务复核确认（差异引用 + 原因 + 至少一条证据）后形成业务结论。
- 需求 19.3 中「月末回刷」属于 P2，后端动作 `month_end_refresh` 保留，前端入口已按展示要求移除。
- 前端可填写的演示字段与正常结果见 [`docs/demo-data.md`](docs/demo-data.md)。

---

## 用户与角色（无登录）

共 11 类角色：卖家 / 运营、计划员、采购员、查看者、审批人（采购经理 / 财务 / 负责人）、财务、广告运营、客服专员、安全 / 合规负责人、管理员、维护人员。前端顶部切换器随请求头 `X-Role` / `X-Approver-Identity` 发送，未携带时取 `DEFAULT_ROLE`（默认 `admin`）。

- 所有角色全模块只读可见；写与业务动作按 `shared/infrastructure/access_control.py` 的权限矩阵授权，越权返回 403。动作未映射权限时默认拒绝（管理员除外）。
- **「用户与角色」仅管理员与维护人员可见**：侧栏入口仅这两类角色显示；其他角色访问 `#/roles` 或 `GET /api/roles` 返回无权限提示 / 403；所有角色通过公开的精简 `/api/role-options` 渲染顶部角色切换器。
- **管理员**：`GET/POST /api/admin/config` 热更新运行配置（利润目标、模型、默认站点、爬虫 / 缓存参数、默认策略版本）并持久化 `data/runtime_config.json`；API Key 只读、不返回明文。
- **维护人员**：`GET /api/maintenance/status`、`POST /api/maintenance/actions` 查看状态、清理缓存、切换策略版本、更新维护类配置。
- 更多说明见 `docs/users-roles.md`。

---

## 接口一览

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/health` / `/api/llm/status` | 服务状态、ERP 连通性、LLM / 爬虫状态（不暴露凭据与内部配置） |
| GET | `/api/roles` | 角色目录与权限矩阵（**仅管理员 / 维护人员**；「用户与角色」页同样仅这两类角色可见） |
| GET | `/api/role-options` | 角色切换器精简选项（公开，不含权限矩阵） |
| GET | `/api/agents` / `/api/overview` | Agent 清单、运营总览 |
| GET | `/api/chat/history?session_id=` | 客服会话历史 |
| GET | `/api/research/markdown?run_id=` | 选品 Markdown 报告 |
| GET | `/api/acceptance/last` | 最近验收结果 |
| POST | `/api/agent/<agent_id>` | 调用 Agent `{action, payload, session_id}`（按角色鉴权） |
| GET / POST | `/api/admin/config` | 管理员配置读取 / 更新 |
| GET / POST | `/api/maintenance/status` / `/actions` | 维护状态与操作 |
| POST | `/api/acceptance/run` / `/api/refresh` | 重跑验收 / 清除缓存（`scope: soft\|erp\|crawler\|all`） |
| POST | `/data-lab/knowledge/search` | 知识检索（`X-API-Key` 判定角色；并发 2，排队 5 秒返回 429 + `Retry-After`） |
| GET | `/data-lab/knowledge/status` / `/documents` / `/warehouse/tables` | 索引状态、资料列表与下载、状态库表结构 |
| GET | `/`、`/static/*` | 前端控制台 |

错误格式：`{ok:false, error:{code, message}, request_id, agent?, action?}`。

---

## 本地缓存与状态

- ERP 响应缓存 `data/cache/erp/`（TTL 按接口区分）；爬虫缓存 `data/cache/crawler/`；工具缓存 `data/cache/research/tools/`（默认 6h）。
- 调研快照 `data/cache/research/`；知识切片 `data/knowledge_slices.json`；运行配置 `data/runtime_config.json`。
- 应用状态库 `data/app_state.db`（`DIANSHANG_STATE_DB` 可覆盖）：会话、验收、调研索引、供应链检查点 / 本地采购单 / 账本、广告实验单与审批历史；`python run.py --reset-state` 可清空。

---

## 测试与验收

```bash
python -m unittest discover -s tests -v   # 169 项
python scripts/accept_v12.py              # ACC-001~046，46/46 通过
```

| 测试文件 | 项数 | 内容 |
|----------|------|------|
| `tests/test_acceptance.py` | 121 | 功能 / 契约 / 数据口径 / 降级 / HTTP API |
| `tests/test_architecture.py` | 6 | DDD 分层与导入依赖约束 |
| `tests/test_p0_p1_fixes.py` | 33 | P0 / P1 修复与边界回归 |
| `tests/test_roles.py` | 9 | 角色权限矩阵与治理接口 |

客服验收评测 `scripts/test_ecommerce_model.py`：18 条六类场景用例 + 通用能力探针 + 基座对比，输出 `output/test_results_*.md`。

前端 7 个页面：运营总览、客服退货合规、供应链计划、选品调研、利润与对账、广告与经营、用户与角色。

---

## 常用配置（完整列表见 `.env.example`）

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `ERP_BASE_URL` / `ERP_APP_ID` / `ERP_APP_SECRET` | 见 `.env.example` | ERP 地址与账号 |
| `AMAZON_CRAWL` / `TRENDS_CRAWL` / `SUPPLIER_CRAWL` | `1` | 外部爬虫开关（`0` 禁用，按规则降级） |
| `TRENDS_TIMEOUT` / `TOOL_CACHE_HOURS` | `30` / `6.0` | Trends 超时（秒）/ 选品工具缓存（小时） |
| `DEFAULT_MARKETPLACE` / `DEFAULT_CURRENCY` / `PROFIT_TARGET_MARGIN` | `US` / `USD` / `0.25` | 选品默认口径 |
| `DIANSHANG_STATE_DB` / `DEFAULT_ROLE` / `DEFAULT_POLICY_VERSION` | `data/app_state.db` / `admin` / `v1` | 状态库、默认角色、供应链策略版本 |
| `LLM_BASE_URL` + `LLM_API_KEY`（或 `DEEPSEEK_API_KEY` / `QWEN_API_KEY` / `ANTHROPIC_API_KEY`） | 空 | 大模型接入；`LLM_ENABLED=0` 可强制关闭 |
| `DATA_LAB_ADMIN_API_KEY` / `_TEACHER_` / `_STUDENT_` | 空 | `/data-lab/*` 接口密钥与角色 |

---

## 设计边界与限制

1. **只读**：不修改 ERP；采购、调价、预算、账务处理等均为建议，需人工审批或确认。
2. **不编造**：缺数据（促销、未收录参数、评论正文、搜索量、物流轨迹等）如实说明；缺汇率 / 费率 / 明细时停止认定并给出取证清单。
3. **外部依赖**：Amazon / Google Trends / 1688 可能受限，均按业务规则降级，不阻塞流程；不绕过验证码。
4. **ERP 接口限制**：部分接口分页 / 过滤受限，客户端自动降档并在结果中标注口径缺口（如应收 USD 抽样、广告月度粒度）；销售订单缺少 `economics` 时阻断利润桥预期计算、不按 0 处理；部分 AR 记录 `recorded_paid/reversed_amount/balance` 为空或 `evidence_status=mismatch` 时保留待核实。
5. **大模型边界**：仅用于客服润色 / 翻译与解释，不生成业务数字；输出须保留关键事实与合规表述，否则回退规则引擎。
6. 需求文档 V2 规划（FR-092~095）不在当前版本验收范围内。

---

## 常见问题

**Q：启动后首次打开很慢？** 首次需从 ERP 分页拉取数据（约 20–60 秒），之后走本地缓存；可用 `python run.py --warm` 预热或点「同步」。

**Q：怎么用问答窗口做选品调研？** 在「选品调研」页直接输入问题（如「帮我调研针织半身裙，SKU SKT-BK-M，售价 36.99 美元」），系统进入九步流程并展示报告；可追问「为什么趋势分这么低？」或说「售价改成 32 美元再算一次」。显式入口 `POST /api/agent/selection {action:"research", payload:{keyword,...}}` 仍兼容。

**Q：选品结果总是降级 / 低置信度？** 这是如实反映外部数据可用性：Amazon / Trends 不可用时标记降级，提供 ERP SKU 时改用 ERP 同类目替代样本并显著标注，不伪装成 Amazon 数据。

**Q：大模型怎么配置？** 设置对应环境变量即可自动启用；可用 `GET /api/llm/status` 或侧栏查看状态，Key 不会写入代码或接口返回。`LLM_ENABLED=0` 可一键回退纯规则引擎。
