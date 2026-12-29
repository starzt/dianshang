# 用户与角色（需求文档 §5 / §12.2 实现说明）

本平台不做登录。角色由前端顶部「角色切换器」选择并保存在浏览器 `localStorage`，每个请求通过请求头携带身份：

- `X-Role: <role_key>` — 当前角色；
- `X-Approver-Identity: <purchasing_manager | finance_approver | lead>` — 仅审批人角色需要（采购经理 / 财务 / 负责人）。

未携带请求头时使用 `DEFAULT_ROLE` 环境变量（默认 `admin` 管理员，兼容内部调用/既有接口）。

> 口径：**所有角色全模块只读可见；业务动作按角色授权；越权后端返回 403 `FORBIDDEN`**。
> 管理员（`admin`）为全权限超级管理员；维护人员（`maintainer`）仅可执行维护与维护类配置，不能修改利润目标等管理员配置。

## 1. 11 类用户角色（§5.1）

| 角色 key | 名称 | 所属模块 | 权限能力 | 说明 / 主要需求 |
|---|---|---|---|---|
| `seller_operator` | 卖家 / 运营 | 选品调研 | `selection.use` + `read` | 输入关键词获取市场分析、选品建议（完整调研 / 工具查询 / 问答） |
| `planner` | 计划员（planner） | 供应链计划 | `supply_chain.run`、`supply_chain.resume` + `read` | 运行补货/采购/执行全流程，审批通过后恢复续跑 |
| `buyer` | 采购员（buyer） | 供应链计划 | `supply_chain.run` + `read` | 运行供应链流程，但不能恢复审批流程（`resume_run` 403） |
| `viewer` | 查看者（viewer） | 供应链计划 | `read` | 只读查看决策、审计与看板结果 |
| `approver` | 审批人（采购经理 / 财务 / 负责人） | 供应链计划 / 广告经营 | `supply_chain.approve`、`advertising.approve_l2` + `read` | 按审批链批准/驳回采购单，并审批广告 L2 实验单；子身份参与审批链校验 |
| `finance` | 财务（finance） | 利润与对账 | `finance.review` + `read` | 复核差异、认定原因（必须附证据）、输出可提交的争议证据清单 |
| `ads_operator` | 广告运营（ads operator） | 广告与经营 | `advertising.experiment` + `read` | 核算漏斗/加权指标、诊断、设计单变量实验单（L2 须审批，平台不自动调参） |
| `cs_agent` | 客服专员（cs_agent） | 客服退货合规 | `customer_service.chat`、`customer_service.rma`、`customer_service.safety` + `read` | 生成客服草稿、处理 RMA/售后四数字/退货率/根因取证、3C 首问分流 |
| `safety_compliance` | 产品安全 / 合规负责人 | 客服退货合规 | `customer_service.safety`、`customer_service.compliance`、`customer_service.rma` + `read` | 处理 3C 安全升级（发热冒烟立即升级）、确认合规适用性与合规预审 |
| `admin` | 管理员 | 平台通用 | `*`（全部） | 配置模型、利润目标、缓存/爬虫参数、默认站点/策略版本等；API Key 仅环境变量只读 |
| `maintainer` | 维护人员 | 平台通用 | `system.maintain` + `read` | 监控运行、清缓存、查看工具清单、切换默认策略版本、维护爬虫/Trends/模型/工具缓存配置 |

## 2. 动作权限映射（61 个 Agent 动作）

完整矩阵仅管理员与维护人员可通过 `GET /api/roles` 获取（`actions[].roles` 为允许角色列表），前端「用户与角色」页仅管理员与维护人员可见并可按 Agent 展开；其他角色只能通过公开精简接口 `GET /api/role-options` 获取角色切换器所需的角色名称列表。摘要：

| Agent | 只读动作（所有角色） | 授权动作（角色） |
|---|---|---|
| `customer_service` | `samples` `rma_stages` `knowledge_search` `rule_applicability` `citation_check` `redact` `effectiveness` | `chat` → 客服专员；`four_numbers` `return_rate` `root_cause` `textile_card` → 客服专员 / 安全合规；`triage_3c` → 客服专员 / 安全合规；`compliance_precheck` → 安全合规 |
| `selection` | `intent` `report` `history` `get_run` `options` | `ask` `tool` `research` → 卖家/运营 |
| `supply_chain` | `inventory_overview` `replenishment_plan` `logistics_coordination` `audit_ledger` `policy_versions` `explain` | `plan_replenishment` `select_supplier` `run_pipeline` → 计划员 / 采购员；`resume_run` → 计划员；`approve_order` → 审批人 |
| `finance` | `reconcile` `order_check` `profit_bridge` `fx_convert` `multi_sku_margin` `sensitivity` `match_reconcile` `evidence_explain` | `review_confirm` `dispute_evidence` → 财务 |
| `advertising` | `overview` `strategy` `budget_plan` `funnel` `weighted_aggregate` `group_check` `dimension` `drill_down` `diagnose` `breakeven` `joint_card` `mode_decision` `brand_split` `search_term_review` `data_quality` `refuse_check` | `experiment` → 广告运营；`approve_experiment` → 审批人 |

审批人子身份默认 `purchasing_manager`（采购经理）；调用 `supply_chain.approve_order` 时，注册中心会把子身份对应的审批 actor（采购经理 / 财务 / 负责人）注入 `payload.actor`，由供应链控制面审批链校验（例如要求采购经理的审批单，财务子身份会得到 403 `PERMISSION_DENIED`）。

## 3. 平台治理接口

| 方法与路径 | 所需角色 | 说明 |
|---|---|---|
| `GET /api/roles` | 管理员 / 维护人员 | 角色目录、权限标签、动作矩阵、用户关系流程、审批子身份（「用户与角色」页数据） |
| `GET /api/role-options` | 公开 | 精简角色选项（角色 key / 名称 / 模块、审批子身份、默认角色），仅供顶部角色切换器使用 |
| `GET /api/admin/config` | 管理员 | 读取当前运行配置与 API Key 只读状态（`***`、来源、不可写） |
| `POST /api/admin/config` | 管理员 | `{settings:{...}}` 白名单配置热更新并持久化 `data/runtime_config.json`；`api_key/secret/token` 字段会被 400 拒绝 |
| `GET /api/maintenance/status` | 维护人员 / 管理员 | 版本、Agent/工具清单、缓存统计、LLM/爬虫状态、策略版本、运行配置快照 |
| `POST /api/maintenance/actions` | 维护人员 / 管理员 | `clear_crawler_cache` / `clear_erp_cache` / `refresh_all_cache` / `list_tools` / `set_policy_version` / `set_config`（维护人员仅可改维护项）/ `reload_runtime_config` |

管理员配置项（15 项）：`profit_target_margin`、`profit_price_usd`、`profit_cost_usd`、`profit_weight_kg`、`tool_cache_hours`、`default_marketplace`、`default_timeframe`、`crawler_timeout`、`crawler_max_retries`、`crawler_delay`、`trends_timeout`、`trends_cache_hours`、`trends_proxy`、`llm_model`、`default_policy_version`。

**API Key**：按 §12.1 仅从环境变量（`LLM_API_KEY` / `DEEPSEEK_API_KEY` / `QWEN_API_KEY` / `ANTHROPIC_API_KEY`）读取，页面只展示是否已配置、来源与 `***`，任何写入请求都会被拒绝，不写入代码、日志或运行期配置文件。

## 4. 财务复核 / 争议证据与广告 L2 审批

- `finance.review_confirm`：`{diff_ref, confirmed_cause, evidence_refs:[...]}` → 生成复核编号与确认记录；要求至少一条证据引用，仅财务角色可调用。
- `finance.dispute_evidence`：`{diffs:[...]}` → 输出可提交的争议证据清单；缺费率版本/原记录 ID 的条目标「待补齐证据」，不认定平台收费错误。
- `advertising.experiment`：广告运营生成单变量实验单（状态 `PENDING_APPROVAL`）。
- `advertising.approve_experiment`：审批人 L2 审批（`decision: approve|reject`），记录审批人子身份；通过后由外部执行，平台不自动改广告账户；重复审批返回 400 `APPROVAL_STATE_ERROR`。

## 5. 无登录说明与默认角色

- 顶部切换器选择角色即时生效，后续请求按新角色校验，刷新页面后保持选择（`localStorage`）。
- `DEFAULT_ROLE` 未设置时默认 `admin`（方便直接体验与内部脚本调用）；生产使用时建议将 `DEFAULT_ROLE` 设为 `viewer` 或 `seller_operator`，由使用人在顶部切换。
- 角色校验在 `composition.registry.dispatch` 与服务端路由统一执行；前端的按钮不禁用，但越权调用会被后端 403 拒绝并在界面提示所需角色。
