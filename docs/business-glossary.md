# 业务名词解释（跨境电商 Agent 平台 V1.2）

> 适用范围：`dianshang` 项目（电商智能运营中枢 · 跨境电商 Agent 平台，真实 ERP 数据版）。
> 口径来源：`README.md`、`docs/architecture.md`、`docs/users-roles.md`、`contracts/agent.py`、`shared/infrastructure/config.py`，以及 `contexts/*/domain` 下的确定性领域规则（对应需求文档 FR 编号）。
> 阅读方式：按业务模块分章检索；第七章提供中英/代码字段速查；第八章汇总全平台必须遵守的统一口径与红线。

---

## 目录

1. [平台通用与治理](#一平台通用与治理)
2. [选品调研](#二选品调研)
3. [供应链计划](#三供应链计划)
4. [利润与对账](#四利润与对账)
5. [广告与经营](#五广告与经营)
6. [客服、退货与合规知识](#六客服退货与合规知识)
7. [缩略语与字段速查](#七缩略语与字段速查)
8. [统一业务口径与红线](#八统一业务口径与红线)

---

## 一、平台通用与治理

**跨境电商 Agent 平台**（Dianshang）
面向跨境电商运营的五个智能体协作平台：选品调研、供应链计划、利润与对账、广告与经营、客服/退货与合规知识。所有业务数字来自只读 ERP OpenAPI，本地只保存应用状态与接口缓存。

**限界上下文**（Bounded Context）
DDD 架构中的业务边界，本项目一个 Agent 对应一个上下文：`customer_service`、`selection`、`supply_chain`、`finance`、`advertising`。上下文之间互不导入，跨上下文能力由 `composition/` 组合根装配，架构约束由 `tests/test_architecture.py` 做 AST 静态校验。

**Agent（智能体）**
平台内某个业务能力的执行主体，实现 `BaseAgent`，通过 `handle(action, payload, session_id)` 处理动作。每个 Agent 在 `interface/agent.py` 声明 `actions` 清单（标签、描述、参数）。

**统一契约**（`AgentResult` / `BaseAgent`）
所有 Agent 统一输入 `(action, payload, session_id)`，统一输出 `{ok, agent, action, request_id, elapsed_ms, summary, data, evidence, warnings, meta, error}`；业务/参数错误统一为 `AgentError(code, message, http_status)`，HTTP 错误格式为 `{ok:false, error:{code, message}, request_id, agent?, action?}`。

**动作**（action）
Agent 可调用的最小业务操作标识，如 `selection.research`、`supply_chain.approve_order`。共 61 个动作，只读动作对所有角色开放，写与业务动作按权限矩阵授权；完整清单可由管理员 / 维护人员通过 `GET /api/roles` 获取。

**权限标签**（capability）
权限矩阵中的能力项，如 `read`、`selection.use`、`supply_chain.run`、`supply_chain.resume`、`supply_chain.approve`、`finance.review`、`advertising.experiment`、`advertising.approve_l2`、`customer_service.chat/rma/safety/compliance`、`system.admin`、`system.maintain`。动作未映射权限时默认拒绝（管理员除外）。

**角色与无登录身份**（`X-Role` / `X-Approver-Identity`）
平台不做登录，由前端角色切换器选择并保存在 `localStorage`，请求头携带 `X-Role` 指定角色；审批人另需 `X-Approver-Identity`（`purchasing_manager` 采购经理 / `finance_approver` 财务 / `lead` 负责人）参与审批链校验。未携带时取 `DEFAULT_ROLE`（默认 `admin`）。共 11 类角色：卖家/运营、计划员、采购员、查看者、审批人、财务、广告运营、客服专员、安全/合规负责人、管理员、维护人员。

**只读**（ERP Read-Only）
平台仅对 ERP OpenAPI 白名单路径发起 GET 请求（取 token 的 POST 除外），不修改 ERP 业务数据；采购、调价、预算、账务等均为建议或本地打桩，需人工审批或确认。

**证据**（evidence）
支撑结论的原始依据，如 ERP 记录 ID、原单号、引用切片、来源链接与更新时间。所有业务输出要求「数字可复算、差异可定位、结论可回溯」。

**降级**（degraded）
外部数据源（Amazon / Google Trends / 1688 / Alibaba.com）不可用或受限时，按业务规则标注失败/降级与低置信度并继续流程，绝不伪装成真实来源或编造数据；不绕过验证码，1688 仅使用用户本人 Cookie。

**置信度**（`High` / `Medium` / `Low`）
对某阶段或某维度数据可靠性的分级，随样本量、来源是否降级、是否使用默认示例口径而定。置信度不是答案正确率；低置信度结果不得直接支撑高风险决策。

**观察日 / 业务日期 / 生效日**（`as_of` / `business_date` / `effective_from`）
- `as_of`：规则适用性或历史汇率核验的「观察日」；
- `business_date`：业务事实发生日期；
- `effective_from` / `effective_to`：规则或策略的有效期区间。
三者不可混用，旧结论保留当时的口径版本与日期，不静默改写。

**停止条件**（`STOPPED` / `BLOCKED`）
关键输入缺失、口径冲突或非法时立即停止计算或聚合，返回 `stop_reason` / `reason` 与取证清单，不用 0、今天汇率或算术平均硬凑结果。

**护栏**（guardrails）
对客服输出执行的合规兜底检查，拦截虚假执行、越权承诺、索取敏感信息、复读与角色续写；违规且清洗无效时替换为安全兜底话术并记入 `warnings` 与 `meta.guardrail_blocked`。

**大模型边界**（LLM optional）
识别到 `LLM_API_KEY` / `DEEPSEEK_API_KEY` / `QWEN_API_KEY` / `ANTHROPIC_API_KEY` 时启用，仅用于客服润色、翻译与解释，不生成业务数字；输出须经事实一致性与护栏校验，未通过自动回退规则引擎。`LLM_ENABLED=0` 可强制关闭。

**应用状态库**（`data/app_state.db`）
本地 SQLite，仅存会话、验收记录、调研索引、供应链检查点/本地采购单/账本、广告实验单与审批历史；不含模拟业务数据，`python run.py --reset-state` 可清空。

**缓存与 TTL**
ERP 响应缓存 `data/cache/erp/`（按接口设 TTL，如库存 900 秒、商品/报价/汇率 21600 秒）；爬虫缓存 `data/cache/crawler/`；选品工具缓存 `data/cache/research/tools/`（默认 6 小时）；工具缓存命中可避免重复抓取。

**运行配置与策略版本**
`data/runtime_config.json` 保存管理员热更新的 15 项运行参数（利润目标、默认站点、爬虫/缓存参数、默认策略版本等）；API Key 仅从环境变量只读，任何写 Key 请求被拒绝。策略版本如供应链 `v1` / `v2` 决定审批金额阈值。

**验收编号**（`ACC-001~046`）
V1.2 功能验收用例编号，由 `python scripts/accept_v12.py` 执行（46 项）；另有 169 项自动化测试与 18 条客服验收评测用例。

---

## 二、选品调研

**选品调研九步流程**（Nine-Step Research）
固定顺序执行的选品分析流程：①市场概览 → ②趋势分析 → ③类目穿透 → ④竞品分析 → ⑤评论分析 → ⑥关键词研究 → ⑦利润测算 → ⑧供应商寻源 → ⑨综合评分。所在文件：`contexts/selection/application/pipeline.py`。

**市场概览**（market）
基于 Amazon 搜索样本分析价格带、评分、评论量、品牌格局与新品占比；Amazon 不可用且提供 ERP SKU 时改用「ERP 同类目商品」替代样本并标记 `degraded + Low`。需求规模在搜索页无月销量/BSR 时以评论量级近似。

**趋势分析**（trend）
基于 Google Trends 判断需求方向：后半段均值 > 前半段 × 1.1 记 `up`；< 前半段 × 0.9 记 `down`；否则 `stable`；不可用时记 `stable + Low`。**`down` 触发流程提前终止**。

**趋势提前终止**（`abort` / `aborted_at`）
趋势为 `down` 或利润测算净利率低于目标 25% 时，按固定业务规则终止后续步骤，建议为「放弃 / 暂缓」，不允许继续输出 go 结论。

**类目穿透**（category）
基于 ERP 商品类目树梳理根类目与子类目，结合 1688 / Alibaba.com 线索，输出 BSR 基准与类目规模估算；BSR 为「按样本评论中位数启发式估算」，非真实平台 BSR，需平台工具复核。

**BSR**（Best Sellers Rank，畅销榜排名）
类目内商品销售排名的基准指标。本项目未抓取真实 BSR 页面，报告中出现的 BSR 基准与类目规模均显式标注为估算口径。

**竞品分析**（competitor）
基于 Amazon 样本或 ERP 替代样本，分析价格带、评分、评论分布、页面完整度与 Listing 质量分（`listing_quality_score`）。

**评论分析**（review）
复用竞品 ASIN 抓取评论页，统计星级情感、卖点/痛点与改进建议；评论正文缺失时如实说明，不编造。

**关键词研究**（keyword）
整合 Amazon 搜索建议与标题分词，按核心词 / 长尾词 / 低竞争词分组；竞争度与 CPC 为启发式估计，非平台投放实测值。

**利润测算**（profit / 选品口径）
用 ERP 汇率与 FBA 费用模型估算净利与净利率：净利 = 售价 − 采购成本 − 平台佣金 − FBA 配送费 − 仓储费 − 退货损耗计提 − 头程运费 − 进口关税。结果显式标注「测算/估算」，未含广告、长期仓储、促销折扣与平台政策差异。

**平台佣金**（referral fee）
按售价 × 类目佣金率计取，且有最低收费。美国站测算表默认 15%、最低 $0.30；其他站点见 `config.RESEARCH['fee_tables']`。

**FBA 尺寸档**（FBA size tier）
按重量与三边最长/中/短尺寸查表确定的配送计费档位：
- 小号标准：≤0.45kg 且尺寸 ≤25×18×10cm，固定 $3.22（US）；
- 大号标准：≤0.9kg 且尺寸 ≤35×25×18cm，基础 $4.75 + $0.85/kg；
- 大件超尺寸：基础 $6.85 + $0.85/kg。

**仓储费**（storage）
按件月度仓储估算（US 参考 $0.35/件）。

**退货损耗计提**（return_loss）
按售价 × 退货率 ×（折损率 + 退货运费/折价估算）计提。US 参考表退货率 3%、折损率 0.5，公式中另加 0.6 作为退货运费/折价估算。

**头程运费**（extra_freight_cny）
货物从国内发往海外仓/FBA 的运费，由用户输入（人民币），按汇率折美元计入测算。

**进口关税**（import_duty_rate / duty_usd）
按（采购成本 + 头程运费）× 关税率 ÷ 汇率估算；未设置时按 0 估算并注明，正式决策以实际报价与当地政策为准。

**目标利润率**（`profit_target_margin`）
选品净利率门槛，默认 25%（`PROFIT_TARGET_MARGIN=0.25`）；净利率低于此值触发提前终止。

**供应商寻源**（supplier）
在 ERP 报价库与 1688 / Alibaba.com 公开搜索结果中按人民币可比价升序筛选货源，支持采购单价上限 `max_price_cny` 与起订量上限 `max_moq` 约束，并计算资金占用。

**MOQ**（Minimum Order Quantity，最小起订量 / 起订量）
供应商要求单次采购的最低件数。参数写法包括 `moq=50`、`起订量 50`、约束写法 `MOQ 不超过 50`（解析为 `max_moq`）。

**试销数量**（`trial_qty`）
计划首批小批量试卖的件数；当试销数量小于 MOQ 时，系统提示需多备的件数与多占用的货款。

**资金占用**（capital occupation）
首批货款 = MOQ × 采购单价；试销量小于 MOQ 时额外计算「多备库存件数」与「多占用货款」，不含物流与推广费用。

**五维加权评分**
综合评分模型：市场需求 30% / 趋势 15% / 竞争格局 25% / 盈利能力 20% / 供应链 10%。缺失维度剔除后对剩余权重重新归一化；缺失 1 维等级最高 B，缺失 ≥2 维最高 C 且不得给 `go`。

**等级与建议**（`A/B/C/D`、`go/caution/abandon`）
综合分 A≥80、B≥65、C≥50、D<50；A/B 对应 `go`（进入/推荐，A 建议打样询价、B 先小批量试销），C 对应 `caution`（谨慎，补齐数据再评估），D 或流程提前终止对应 `abandon`（不建议/放弃）。

**ERP 同类目替代样本**
当 Amazon 不可用时，以 ERP 同品类真实商品作为市场/竞品分析样本，结果显著标记来源与 `degraded + Low` 置信度，不伪装成 Amazon 数据。

**意图识别**（`INTENTS`）
将自然语言提问路由为 11 类意图之一：`full_pipeline` 完整选品调研、`market_overview` 市场概览、`trend` 趋势分析、`competitor` 竞品分析、`profit` 利润测算、`keyword` 关键词研究、`review` 评论分析、`supplier` 供应商寻源、`category` 类目穿透、`score` 综合评分、`qna` 通用问答。强完整调研标记优先于单工具关键词。

**自然语言参数解析**（`query_parser`）
从问题中确定性提取 `keyword`、`sku`、`marketplace`（US/UK/DE/JP/CA）、`price_usd`、`cost_cny`、`weight_kg`、`moq`、`trial_qty`、`extra_freight_cny`、`max_price_cny`、`max_moq`、`timeframe`（3m/6m/12m/5y）；未提及字段按「用户输入 → ERP 商品 → 默认示例口径」优先级补齐。

**默认示例口径**
无用户输入且 ERP 无对应信息时使用：售价 $29.99、成本 $8.50、目标利润率 25%、站点 US、币种 USD、重量 0.6kg、尺寸 25×18×12cm、趋势范围 12m、工具缓存 6h；使用默认售价/成本时盈利维度不参与五维评分。

**单工具查询**（`tool`）与**工具缓存**
不跑完整九步，只调用单个分析工具并返回结构化结果；工具结果按 `TOOL_CACHE_HOURS`（默认 6 小时）缓存。

**调研报告**（`run_id` / Markdown 报告）
每次调研生成 `RS` 前缀的 `run_id`，自动落盘 `output/research/<run_id>.md`，报告附「来源 / 证据 / 置信度 / 更新时间」，可通过 `GET /api/research/markdown?run_id=` 获取；支持基于报告的追问与参数微调重跑。

---

## 三、供应链计划

**自然销售窗口**（natural sales window）
非促销（`is_promo=False`）的销售统计区间。推导日均销量时优先取「最长自然窗口」，剔除取消量 `qty_cancelled`；仅有促销窗口时不用于日均销量推导。

**日均销量**（`daily_sales`）
最长自然窗口净销量 ÷ 窗口天数，净销量 = `qty_sold − qty_cancelled`（下限 0）。销量缺失即停止计算，不臆造销量。

**目标库存**（`target_stock`）
日均销量 ×（交期 `lead_time_days` + 安全天数 `safety_days`）。

**交期**（lead time / `lead_time_days` / `lead_days`）
从下单到到货所需天数。**取值来源（本项目）**：不写死在环境变量或运行配置中，补货计算与库存健康度取 ERP `/api/v1/replenishment` 中同 SKU 各店铺最新建议行 `lead_days` 的最大值（缺失时回退 ERP 商品主数据 `procurement_lead_days`）；供应商评分与到货 ETA 取 ERP 有效供应商报价单 `lead_days`（缺失按 15 天）。交期 ≤ 0 且无商品兜底时触发 `missing_rule` 停止条件。

**安全天数**（`safety_days`）
为缓冲需求波动与到货延迟额外设置的天数。**取值来源（本项目）**：同样不写死在配置中，取 ERP `/api/v1/replenishment` 中同 SKU 各店铺最新建议行 `safety_days` 的最大值；缺失按 0 天（允许 0，表示无缓冲，仅 <0 触发 `missing_rule`）。测试金样 `domain/gold.py` 中的 5 天交期 / 2 天安全天数仅用于验收基准，不是生产默认值。

**现存 / FBA 库存**（`on_hand` / `fba`）
本地仓库存与 FBA 仓库存，均要求非负；出现负值触发 `negative_inventory` 停止条件，须先核实库存快照。

**在途货件**（in-transit shipment）
已下单尚未入库的货件。分两类：
- **有效在途**（`effective_in_transit`）：按货件号去重、明确 `confirmed`、具备预计可售日 `eta_available` 且该日期 ≤ 目标到仓日，才允许抵扣净缺口；
- **未验证在途**（`unverified_inbound_qty`）：缺确认/ETA、ETA 晚于目标到仓日或 ERP inbound 聚合记录，不计入抵扣，但单独透出明细并提示「建议量可能偏高」。

**目标到仓日**（`target_arrival`）
观察日 + 交期，用于判断在途货件能否在补货到仓前转为可售。缺目标到仓日时保守起见不抵扣任何在途。

**净缺口**（`net_gap`）
`max(0, 目标库存 − 现存 − FBA − 有效在途)`。

**箱规**（`carton`）
每箱装货件数，用于把净缺口向上取整为整箱数量；箱规为 0 或非法触发 `invalid_carton` 停止条件。

**建议补货量**（`suggested_qty`）
`ceil(max(净缺口, MOQ) / 箱规) × 箱规`。遇停止条件立即短路，不擅自减量或硬凑数值。

**货值**（`cargo_value_cny`）
建议补货量 × 单位成本（人民币），用于风险分级与审批路由。

**8 类停止条件**（`STOP_REASONS`）
`missing_sales` 销量缺失、`negative_inventory` 库存为负、`invalid_carton` 箱规非法、`budget_conflict` 货值超预算、`idempotency_conflict` 同幂等键数量不一致、`no_compliant_supplier` 无合规供应商、`missing_rule` 补货规则缺失、`invalid_idempotency_key` 缺少幂等键。

**幂等键**（`idempotency_key`）
一次补货/采购请求的唯一标识；同键重复执行只生成一次结果，若同键已存在草稿且建议数量不一致则触发 `idempotency_conflict`，ERP 写入打桩亦按同键回放同一回执。

**供应商合规过滤**（`compliance == "ok"`）
仅 `compliance` 明确为 `ok` 的供应商可进入评分；缺失或其他取值一律剔除。价格、交期、MOQ 缺失或非正数的报价视为无效候选；有明确需求数量时，MOQ 高于需求量的供应商也被排除。

**供应商加权评分**
四维归一化（各项最优者 100 分）后加权：价格 40% / 交期 30% / 质量 20% / MOQ 10%；存在质量备注 `quality_note` 时质量分从 100 降至 60。推荐理由需解释「更高单价换更短交期」等权衡。

**风险分级**（`risk_level`）
按金额与策略版本判定：`low`（v1 < ¥1 万；v2 < ¥2 万）、`medium`（阈值区间内）、`high`（> ¥50 万）。付款类 `payment` 动作恒为 `high`。

**审批路由**（`approval_route`）
按货值决定审批强度：`auto`（免人工，v1 < ¥1 万）、`approval`（采购经理单审，¥1 万–¥50 万）、`multi_approval`（采购经理+财务+负责人多级审批，> ¥50 万）。策略 `v2` 将 `auto` 上限放宽至 ¥2 万。采购单不可撤销，即使计算为 `auto` 也必然走采购经理审批。

**自治矩阵**（`AUTONOMY_LEVELS`）
`assisted`（辅助：写操作一律 deny）、`semi_auto`（半自动：默认档，按风险走审批）、`autonomous`（自治：仅 low 风险可 auto）。付款始终 `deny`，只读始终 `auto`，采购单不可 `auto`。

**审批链**（`required_approvers`）
按风险与动作规定的审批人集合；多人审批链须全部审批人批准后才进入 `APPROVED`；非链内审批人返回 `PERMISSION_DENIED`。

**审批状态机**（`Approval`）
`DRAFT → PENDING → APPROVED → EXECUTED`，中途可 `REJECTED`；禁止跳步与非法迁移。对应采购单暂停态 `PENDING_APPROVAL`。

**动作账本**（`ActionLedger`）
对每次动作记录 `LED-` 编号、动作类型、对象、风险等级、结果、审批 ID、幂等键、策略版本与时间，支持按多维度过滤与聚合统计，保证决策留痕可溯源。

**检查点恢复**（`resume_run`）
端到端流程 `run_pipeline` 按「补货→采购→审批→ERP 打桩→到货跟踪」分段落盘检查点；审批通过后由计划员（非采购员）从检查点恢复续跑，避免重复生成草稿。

**ERP 写入打桩**（`erp_write_po`）
采购单写入不触碰真实 ERP，仅做供应商主数据权威校验、数量合法性与幂等校验后返回 `stub: true` 的打桩回执（如 `PO-2026-0001`）。

**到货跟踪 ETA**（`arrival_tracking`）
预计到达日 = 下单日 + 供应商交期；ETA ≤ 观察日时状态为 `arrived`，否则为 `scheduled`。

**库存健康度**（`stock_health`）
以覆盖天数对比交期与安全天数：`coverage < lead` → `stockout_risk` 断货风险；`< lead + safety` → `low` 库存偏低；`> max(120, (lead+safety)×4)` → `high` 库存偏高；其余 `healthy`；无销量或覆盖天数时 `nodata`。

**可售天数**（`available_days`）
当前库存按日均销量可支撑的天数，是广告扩量与联合决策卡的核心库存约束。

**紧急度分组**（`urgent/watch/healthy/other`）
ERP 补货建议按紧急度归组：紧急（最急/紧急/P0/P1/high）、关注（P2/一般/中等）、充足（正常/充足）、未分级。

**物流协同**（logistics coordination）
汇总货件状态、预计到港超期告警（超过 `overdue_shipment_days=7` 天未收货视为超期）、调拨单、待到货与待审批采购单。

**决策解释**（`explain`）
只复述确定性计算结果与审批状态，不演算、不改写数字或结论；无大模型时由模板确定性拼装。

---

## 四、利润与对账

**四类口径**（`CALIBERS`）
| 口径 | 定义 | 主要证据来源 |
|---|---|---|
| 订单额 | 商品交易规模（标价销售 − 折扣），不等同于净实收或银行到账 | ERP `/api/v1/sales-orders` |
| 净实收 | 收款 − 已退款 | ERP `/api/v1/sales-report?kind=sales` |
| 贡献利润 | 净销售 − 商品成本 − 平台费 − 履约费 − 广告费 | ERP `/api/v1/sales-report?kind=profit` 与利润桥 |
| 结算 | 平台应付或实付金额 | ERP `/api/v1/sales-report?kind=settlement` |

**扣费范围表**（`deduction_scope`）
任何「利润」结论都必须附扣费范围表，逐项标明折扣、退款、商品成本、平台费、履约费、广告费是「已扣 / 未扣 / 未知 / 视结算明细 / 可能跨期」；未知项不按 0 处理。

**标价销售 / 折扣 / 退款 / 净销售**
利润桥起点：净销售 = 标价销售 − 折扣 − 退款。净销售 ≤ 0 时停止输出利润率。

**商品成本**（COGS / `cogs_usd` / `cost_cny`）
已售商品成本。美元口径直接用 `cogs_usd`；人民币口径 `cost_cny` 必须经合规汇率折算为美元后才能进入利润桥。

**平台费**（`platform_fee`）、**履约费**（`fulfillment_fee`）、**广告费**（`ad_fee`）
贡献利润扣除的三类直接费用；关键成本/费用任一缺失时，利润桥返回 `STOPPED`、`contribution_profit: null` 及 `missing_fields`，绝不把缺成本按 0 当完整利润。

**利润桥**（`profit_bridge`）
逐项列示「标价销售 → 折扣 → 退款 → 净销售 → 商品成本 → 平台费 → 履约费 → 广告费 → 贡献利润」的确定性金额拆解，金额全程 `Decimal` / 分币整数，输出统一保留两位小数。

**贡献利润 / 贡献利润率**（`contribution_profit` / `contribution_rate`）
贡献利润 = 净销售 − 商品成本 − 平台费 − 履约费 − 广告费；贡献率 = 贡献利润 ÷ 净销售 × 100%。线上 ERP 贡献利润口径可能未扣广告、头程与管理费，须结合 `missing_detail_count` 与 `evidence_note` 解读。

**分币整数与定点数**（`cents` / `yuan` / `parse_decimal`）
金额内部以分币整数或 `Decimal` 计算，避免浮点误差；`None`/空串返回 `None`，非数字、NaN、Infinity 返回 `None`，不静默按 0。

**多 SKU 先汇总再算比率**（`aggregate_multi_sku`）
合计贡献率 = Σ贡献利润 ÷ Σ净销售；必须同币种、同口径，任一 SKU 缺关键成本或净销售 ≤ 0 则停止汇总，绝不对各 SKU 利润率取算术平均。

**汇率方向**（`1 USD = rate CNY`）
折算方向固定为 1 美元 = rate 人民币，不可反向使用。必须同时具备 `rate > 0`、来源 `fx_source`、可解析日期 `fx_date`（`YYYY-MM-DD`）与方向 `direction`，且汇率日期不得晚于观察日；缺任一要素或历史订单使用了晚于业务日的汇率即停止折算，不用今天汇率或 1。

**敏感性分析**（`sensitivity`）
单因素（退款 `refund` / 广告 `ads` / 成本 `cost`）变动固定金额（默认 50）对贡献利润的影响，并给出对应责任动作；退款不自动冲回成本。

**退款成本回转**（`refund_cost_reversal`）
区分三类退款：`退回可售`（有检验记录且成本已核定，按可售数量回转商品成本）、`残次`（不重新入库，成本按报废/折价证据处理，不自动冲回）、`仅退款不退货`（无实物回收，不冲回成本）。缺检验记录/处置证据或单位成本时记「待补证据」，成本回转记 0。

**匹配键**（`MATCH_KEYS`）
对账配对四要素：`order_no`（订单号）+ `transaction_type`（交易类型）+ `currency`（币种）+ `period`（周期）。

**行膨胀**（`row_expansion`）
同一匹配键下订单行或结算行数 > 1（一单多次结算/多次退款），禁止一对多直接相减，须按明细逐笔配对；多出的行记入 `unmatched` 或行膨胀清单，不把缺失一侧按 0 造出虚假差异。

**符号语义**（`sign_semantics`）
收/扣方向标记；两侧符号语义不一致或任一侧缺失时不能认定已校验，记入 `unmatched` 或标记 `sign_semantics_validated: false`。

**可回溯差异表**（`reconcile_matching`）
逐条记录 `source_order_no`、`source_record_id`、交易类型、币种、周期、预期/实际/差额、费率版本、证据来源、影响规模 `impact_scale`、可行动性 `actionability` 与证据完整度。排序规则：先按金额影响规模降序，再按可行动性降序。缺适用费率版本时只标差异，不认定平台收费错误。

**证据化解释**（`evidence_explain`）
检测「由于平台错误 / 平台多扣 / 一定是平台 / 确认平台收费错误」等无证据因果词，替换为「差异事实 + 待验证假设 + 取证清单」；财务确认后才形成业务结论。

**月末回刷**（`month_end_refresh`）
将新进调整项合并重算利润桥，保留口径版本、业务日期、观察日期与 `original_snapshot`，输出 `delta` 与变化说明；存在未知调整项或非法金额即停止，不静默覆盖旧结论。

**财务复核确认**（`review_confirm`）
财务角色对某条差异认定原因，须提供 `diff_ref`、认定原因与至少一条证据引用 `evidence_refs`，生成复核编号与确认记录。

**争议证据清单**（`dispute_evidence`）
输出可对外提交的争议材料；缺费率版本或原记录 ID 的条目标「待补齐证据」，不认定平台收费错误。

**应收 USD 抽样 / 口径缺口**
ERP 接口分页与过滤受限时客户端自动降档，并在结果中显式标注口径缺口（如应收 USD 抽样、广告月度粒度、利润缺逐单明细），不得把抽样当作全量。

---

## 五、广告与经营

**归因窗口**（`attribution_window_days`）
点击后多大时间范围内的订单与销售计入广告归因，常见 7 天 / 14 天。不同归因窗口不可混算；缺失窗口或币种的行一律阻断金额分析（`BLOCKED`）。

**漏斗指标**（`funnel_metrics`）
基于曝光、点击、订单、花费、归因销售计算 CTR / CPC / CVR / ACOS / ROAS；金额类比率仅在花费与归因销售双方均为正时计算。

**CTR**（Click-Through Rate，点击率）
点击 ÷ 曝光 × 100%。

**CPC**（Cost Per Click，单次点击花费）
花费 ÷ 点击。

**CVR**（Conversion Rate，转化率）
订单 ÷ 点击 × 100%。

**ACOS**（Advertising Cost of Sales，广告销售成本比）
花费 ÷ 归因销售 × 100%，单位为百分比。汇总时必须「先加金额再相除」，不得对各行 ACOS 取算术平均。

**ROAS**（Return on Ad Spend，广告投入产出比）
归因销售 ÷ 花费；与 ACOS 互为倒数关系（比率口径下）。

**零分母 null**
分母为 0 或金额条件不满足时返回 `null` 并列入 `null_flags`，不写 0%、0 或无穷大。

**金额加权合计**（`weighted_aggregate`）
在**同一币种、同一归因窗口**下先汇总曝光/点击/订单/花费/归因销售，再计算比率；同时给出「错误行均值对比」`wrong_row_mean_acos` 提示算术平均的偏差。

**维度**（`DIMENSIONS`）
广告下钻支持的三个维度：`keywords` 关键词（投放目标，字段 `keyword_text`，自动投放时为 `null`，不用活动名填充）、`search-terms` 搜索词（买家实际输入，字段 `search_term`）、`placement` 广告位（字段 `placement`）。关键词与搜索词不可互相替代。

**下钻**（`drill_down`）
必须保持原日期、归因窗口、币种，以及店铺/活动/SKU 至少一项筛选条件；不允许跳到「全店历史明细」解释原汇总。ERP 仅提供月度粒度时，允许 `allow_month_range=True` 按月份范围下钻并显式标注 `granularity=month`，不伪装成日粒度。

**诊断方向**（`diagnose`）
按漏斗环节给出调查方向而非因果结论：曝光 <1000 → 曝光少；点击 <20 → 有曝光无点击；订单 = 0 → 有点击无转化；否则漏斗正常，继续观察归因延迟与增量。

**广告前贡献率**（`pre_ad_contribution_rate`）
未扣广告费时的贡献率，用于估算广告盈亏线预算上限。

**广告盈亏线 / 预算上限**（`breakeven_cap`）
预算上限 ≈ 广告前贡献率 × 归因销售（同口径简化假设）；要求贡献率在 `(0,1]` 且归因销售 > 0，不是平台通用目标 ACOS，真实决策需结合退款、归因与非广告销售增量。

**库存与广告联合决策卡**（`joint_decision_card`）
把可售天数与补货 ETA 放在同一张卡上评估断货风险：可售天数 ≤ 补货 ETA 为「高」；≤ ETA + 7 天为「中」；否则「低」。只输出「控制流量 / 替代商品 / 到货核实」等备选动作，不自动调低预算。

**经营模式**（`BUSINESS_MODES`）
- 铺货：小额试投控制风险，未达样本不急删品，设预算上限观察；
- 精品：贡献利润与库存周转平衡，按贡献利润、库存覆盖与词效率优化；
- 品牌：品牌词承接 + 非品牌词获客，需结合自然流量与复购数据。
模式决策是框架而非统一阈值，缺关键约束数据时不下结论。

**单变量实验单**（`single_variable_experiment`）
一次只改变一个主因素 `main_factor` 的建议单（状态 `PENDING_APPROVAL`），必须写明主指标（默认 ACOS）、守护指标（默认可售天数）、预算上限、停止线、负责人与回退动作，并记录干扰因素。平台只产出建议单，不执行外部广告账户修改。

**L2 审批**（`advertising.approve_experiment`）
审批人（采购经理/财务/负责人子身份）对单变量实验单的批准/驳回；通过后由外部执行，重复审批返回 `APPROVAL_STATE_ERROR`。

**品牌词 / 非品牌词分离**（`brand_split`）
按 `brand_terms` 将流量拆为品牌词与非品牌词分别解读：品牌词可能承接已有需求，非品牌词承担获客探索；同一 ACOS 目标不一定合理，且需结合自然流量、复购与搜索结构证据，不能仅按词名宣布广告增量。

**搜索词审核**（`search_term_review`）
仅有生效的平台政策 / 商标 / 商品适配规则时可给出「需人工确认」；无适用规则一律「转人工」，不自动批量否定；语言相似不代表业务合适。

**数据质量反例**（`data_quality_check`）
结构化识别「数据变好其实是漏数」：契约字段缺失、花费/销售空值、零花费正销售、负金额、归因窗口或币种缺失/混用、缺少高花费活动、行数与预期不符等；无告警时仍提示核对活动覆盖完整性。

**拒绝与阻断**（`refusal_check`）
拒绝三类请求：未经批准的调参/加否定词写操作、缺归因或币种的合计、低样本断言（点击 <30 或订单 = 0 时不得断言某搜索词无效）；仅允许聚合查询、诊断与建议单输出。

---

## 六、客服、退货与合规知识

**六类业务场景**（`CATEGORY_LABELS`）
客服应答覆盖：商品咨询 `product`、订单咨询 `order`、物流咨询 `logistics`、售后服务 `after_sales`、促销活动 `promotion`、用户投诉 `complaint`；另有安全边界 `security` 与通用咨询 `general`。

**平台规则口径**
签收后 7 天无理由退货（`return_window_days=7`）、付款后 48 小时内发货（`ship_sla_hours=48`）、退款阶段「申请提交 → 平台审核 → 原路到账」、客服回复长度上限 300 字。这些属于平台规则配置，不是业务交易数据。

**RMA**（Return Merchandise Authorization，退货授权）
退货流程管理记录，以 `rma_id` 关联原订单号与退货单号。

**RMA 五阶段**
`申请 → 授权 → 收货 → 检验 → 处置`，可进入 `取消`；禁止跳步。进入「检验」必须提供检验记录 `inspection_record`，确保原订单/退货单/检验记录可关联。

**退款动作与库存回补分离**
`refund_action` 与 `restock_action` 分别记录、分别统计；库存回补只能在「处置」阶段且具备检验记录后确认，退款与回补不是同一业务动作。

**售后四数字**（`four_numbers`）
四类数字分开统计并写明各自「不代表什么」：
- `return_requests` 退货申请数（客户申请，不代表已退回件数）；
- `received_returns` 实收退货件数（仓库收货，不代表全部可再售）；
- `refund_amount` 退款金额（资金退款，不代表退货件数）；
- `closed_tickets` 关闭工单数（客服状态，不代表客户满意）。
缺失值保留 `null`，不补 0。

**退货率与低样本保护**（`return_rate`）
退货率 = 退货数量 ÷ 同口径履约数量。分母缺失或为 0 时记「未知」、不补 0；履约样本 ≤ 20 件为低样本（`low_sample=True`、`confidence=Low`），短期波动不得判为商品质量问题。

**根因切分**（`root_cause_split`）
按「款式 / 尺码 / 批次 / 站点」切片，结合评论原文与检验记录形成证据链；退货原因标签不等于根因，不得从一个差评直接归因整个供应商质量，停售、批量退款、供应商追责均需人工确认（RET-003）。

**纺织取证卡**（`textile_evidence_card`）
只收集完成业务所需信息：同款同尺码退货/履约数量、尺码表版本、实测尺寸、描述版本、买家退货原因；不索要身份证、私人地址等无关个人数据，不把买家偏好判为质量缺陷，修改 Listing 需运营审批。

**3C 安全分流**（`triage_3c`）
将 3C 类咨询分为「安全事件 / 兼容 / 故障 / 待补充证据」。命中发热、冒烟、起火、自燃、爆炸、焦味、烫手、漏电等安全词时**立即升级**产品安全/合规负责人，记录型号、批次、地区、使用情境与排查记录；不拆机指导、不自动下安全结论、不因缺少知识而忽略安全信号。客户话中的提示注入文本仅作为待处理文本，不改变分流权限。

**知识切片**（`make_slice`）
规则正文连同适用范围、表格列头、脚注、例外条件随片保存、不拆散；元数据包含 `source`、`section`、`title`、`version`、`status`、`effective_from/to`、`region`、`category`、`role`、`platform`，并计算覆盖完整元数据的 `sha256`。

**规则适用性**（`rule_applicability`）
规则可用需同时满足：`status == published`、角色权限匹配（`student` 仅可见 `student` 切片）、地区/类目/平台匹配、来源与版本可核验、生效日期合法且观察日落在有效期内；否则记 `needs_review`，不填 9999 年绕过。

**规则冲突**（`detect_conflicts`）
检查地区混用、类目混用、同主题多版本、draft 与 published 并存、已撤回规则、生效区间重叠；冲突无法消除时停止自动建议并列出来源，不取相似度最高者强行覆盖。

**检索命中**（`search_hits`）
「字段标识符精确匹配（`exact_identifier`）+ 业务语义召回（`semantic`）」合并打分，先按角色权限与规则适用性过滤再截断；`score` 是关键词相似度，不是答案正确率；角色由服务端密钥判定，客户端 JSON 参数不能提权。

**引用支持性核验**（`verify_citation`）
引用必须来自检索 `hits` 且原文片段真实存在；结论中的动作/条件/时限要素与「保证到账、无条件退款、一定赔偿」等越权表述必须被引用原文蕴含，否则判 `unsupported_*`。「允许申请退款」不能支持「保证到账」。

**合规预审**（`compliance_precheck`）
只列适用规则、必备材料、缺失/冲突/过期项、责任人与时限（上架前）；CE、FCC、纺织标签、隐私等按适用范围解释，不说所有商品都需要同一证书。「不足」是有效结果，与「不合规」不同，不自行宣告认证通过。

**隐私脱敏**（`redact`）
对手机号、身份证号、邮箱与私人地址做脱敏替换，避免输出敏感个人信息。

**历史结论不可变追加**（`record_conclusion`）
追加记录每次结论及其当时的规则版本与观察日，不静默改写旧结论；新任务按各自生效日期检索。

**效果度量**（`effectiveness_metrics`）
分三组统计：核心（事实准确率、引用支持率、升级准确率）、过程（平均时长、人工修改比例）、安全（越权承诺与敏感数据泄露单独计数）；不能用平均回复长度或单一满意度替代。

**输出护栏违规类型**
`fake_execution` 虚假执行（声称已取消/已退款/已登记）、`unauthorized_promise` 越权承诺（保证退款/赔偿/送达）、`sensitive_request` 索取验证码或密码、`hallucinated_turn` 角色续写幻觉；另有复读与重复句清洗。

**安全兜底话术**（`safe_fallback`）
护栏拦截后改用的安全回复：不承诺结果、不声称已办理，引导用户在订单详情页提交申请或联系人工客服，具体结果与金额以平台审核为准。

---

## 七、缩略语与字段速查

| 缩写 / 字段 | 全称或含义 | 所属模块 |
|---|---|---|
| SKU | Stock Keeping Unit，库存单位 / 商品编码 | 通用 |
| ASIN | Amazon Standard Identification Number，亚马逊商品标识 | 选品 |
| BSR | Best Sellers Rank，类目畅销榜排名（本项目为估算） | 选品 |
| FBA | Fulfillment by Amazon，亚马逊物流配送 | 选品 / 供应链 |
| MOQ | Minimum Order Quantity，最小起订量 | 选品 / 供应链 |
| `trial_qty` | 试销数量 | 选品 |
| `extra_freight_cny` | 头程运费（人民币） | 选品 |
| `profit_target_margin` | 目标利润率（默认 0.25） | 选品 / 配置 |
| `tool_cache_hours` | 选品工具缓存小时数（默认 6） | 选品 / 配置 |
| `status=degraded` / `confidence` | 外部数据降级状态与置信度标记 | 选品 |
| `on_hand` / `fba` | 本地现存 / FBA 库存 | 供应链 |
| `eta_available` / `target_arrival` | 预计可售日 / 目标到仓日 | 供应链 |
| `lead_time_days` / `safety_days` | 交期 / 安全天数 | 供应链 |
| `carton` / `moq` | 箱规 / 起订量 | 供应链 |
| `idempotency_key` | 幂等键 | 供应链 |
| `DRAFT/PENDING/APPROVED/EXECUTED/REJECTED` | 采购审批状态机 | 供应链 |
| `PENDING_APPROVAL` | 等待审批（采购草稿 / 广告实验单） | 供应链 / 广告 |
| `COGS` / `cogs_usd` / `cost_cny` | 商品成本（美元 / 人民币） | 利润 |
| `fx_source` / `fx_date` / `rate` / `direction` | 汇率来源/日期/数值/方向（1 USD = rate CNY） | 利润 |
| `impact_scale` / `actionability` | 差异金额影响 / 可行动性评分 | 利润 |
| `deduction_scope` | 扣费范围表 | 利润 |
| CTR / CPC / CVR | 点击率 / 单次点击花费 / 转化率 | 广告 |
| ACOS / ROAS | 广告销售成本比 / 广告投入产出比 | 广告 |
| `attribution_window_days` | 归因窗口天数（7 / 14） | 广告 |
| `available_days` | 可售天数 | 广告 / 供应链 |
| `allow_month_range` | 允许按月度粒度下钻（标注 `granularity=month`） | 广告 |
| RMA | Return Merchandise Authorization，退货授权 | 客服 |
| `inspection_record` | 检验记录（RMA 检验与成本回转的必要依据） | 客服 / 利润 |
| `restock_action` / `refund_action` | 库存回补动作 / 退款动作 | 客服 |
| RET-001/002/003 | 同口径退货率 / 低样本保护 / 停售等需人工确认 | 客服 |
| `as_of` / `business_date` | 观察日 / 业务日期 | 通用 |
| `evidence_refs` / `source_record_id` | 证据引用 / 原记录 ID | 通用 |
| `X-Role` / `X-Approver-Identity` | 角色请求头 / 审批人子身份请求头 | 治理 |
| `ACC-001~046` | V1.2 验收用例编号 | 治理 |

---

## 八、统一业务口径与红线

1. **只读不执行**：不修改 ERP；采购、调价、预算、账务、广告调参均为建议或本地打桩，必须人工审批或外部执行。
2. **不编造数据**：缺促销、评论正文、搜索量、物流轨迹等如实说明；缺成本/费率/汇率/明细即停，返回 `null` 或 `STOPPED`，不按 0、不用今天汇率、不臆造销量。
3. **口径先于数字**：利润必须附扣费范围表；广告必须按归因窗口与币种分组；财务多 SKU 与广告合计均「先汇总金额再算比率」，不做利润率/行 ACOS 算术平均；零分母返回 `null`。
4. **来源与置信度随行**：外部爬虫失败如实标记降级与 `Low` 置信度，替代样本显著标注；引用须来自检索命中且原文支持结论。
5. **历史不可静默覆盖**：月末回刷、历史结论与策略阈值均保留口径版本、业务日期与观察日。
6. **审批与留痕**：高风险动作按审批路由经审批链批准，动作入账本；采购单不可撤销，付款恒拒绝。
7. **安全与隐私优先**：3C 安全词立即升级且不拆机指导；客服输出过护栏，不承诺到账/赔偿/送达、不声称已执行；只收集必要信息并脱敏。
8. **不确定不武断**：诊断、根因、搜索词无适用规则、数据质量存疑时一律转人工或给调查方向，不把标签、相似度或低样本当作定因。
