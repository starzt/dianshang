# 架构说明（DDD 限界上下文 + 分层）

参考 `ai-assistant-platform` 的模块化单体结构，本项目把所有业务能力拆为六个限界上下文，
每个上下文内部严格分层，上下文之间不互相导入，跨上下文通过 `contracts/` 与 `composition/` 装配。

## 1. 模块地图

```
api/            HTTP 协议适配（标准库 ThreadingHTTPServer）：只做路由、错误映射、静态资源
composition/    组合根：Agent 注册中心、跨上下文总览读模型、验收评测编排
contracts/      跨上下文契约：BaseAgent / AgentResult / AgentError（统一输入输出与护栏兜底）
shared/         共享叶子：common（护栏、文本清洗）、infrastructure（配置/ERP/数据集/状态库/LLM）
contexts/       六个限界上下文（每个均含 domain / application / infrastructure / interface）
```

## 2. 限界上下文

| 上下文 | 职责 | 领域规则（domain） | 应用服务（application） | 适配器（infrastructure） | 接口（interface） |
|---|---|---|---|---|---|
| `customer_service` | 客服、退货与合规知识 | `rma.py`（RMA 五阶段、四数字、退货率与低样本、根因切分、3C 分流）；`knowledge.py`（知识切片、适用性、冲突、检索命中、引用核验、合规预审） | `chat.py`（六类场景应答、护栏、LLM 一致性校验、动作分派） | `repository.py`（ERP 订单/退货/商品）、`state_store.py`（会话持久化） | `agent.py` → `CustomerServiceAgent` |
| `selection` | 选品调研 | `query_parser.py`（自然语言参数）、`intent.py`（11 类意图）、`fees.py`（FBA 尺寸档/关税/资金占用） | `pipeline.py`（九步流程）、`tools.py`（单工具+6h 缓存）、`service.py`（问答编排）、`report.py`（Markdown 结论证据表）、`qa.py` | `amazon.py`、`trends.py`（爬虫适配）、`erp_repository.py`、`research_store.py` | `agent.py` → `SelectionAgent` |
| `supply_chain` | 供应链计划 | `planning.py`（补货公式/停止条件）、`supplier.py`（合规过滤+加权评分）、`control.py`（风险分级/审批状态机/账本/RBAC/策略版本）、`classification.py`、`gold.py`（测试金样） | `orchestrator.py`（检查点编排）、`service.py`（ERP 诊断+计划动作） | `repository.py`（ERP 库存/补货/货件/采购/报价） | `agent.py` → `SupplyChainAgent` |
| `finance` | 利润与对账 | `profit.py`（四类口径、扣费范围表、Decimal 利润桥、汇率方向、多 SKU、敏感性与差异表、证据化解释） | `service.py`（对账/单笔核对/利润动作） | `repository.py`（应付/应收/发票/汇率/订单） | `agent.py` → `FinanceAgent` |
| `advertising` | 广告与经营 | `metrics.py`（漏斗指标、加权合计、归因/币种分组、诊断、盈亏线、联合决策卡、实验单、拒绝阻断） | `service.py`（总览/策略/预算/新能力动作） | `repository.py`（ad-report/ad-traffic） | `agent.py` → `AdvertisingAgent` |
| `forecast` | 销量预测（附加） | `model.py`（周内因子、EW 水平、动量、区间） | `service.py`（窗口构建、回测、置信度） | `repository.py`（订单窗口/商品） | `agent.py` → `ForecastAgent` |

## 3. 依赖规则

- `shared` 是叶子层，不得依赖 `api/composition/contracts/contexts`；
- `contracts` 不得依赖 `api/composition/contexts`；
- `contexts.<A>` 与 `contexts.<B>` 相互独立，不得互相导入；上下文不得依赖 `api/composition`；
- 每上下文内：`interface → application → domain`；`domain` 不依赖 `application/interface/infrastructure`；`application` 不依赖 `interface`；
- `domain` / `application` 不直接访问 `shared.infrastructure.database`，状态库只能经由 `infrastructure` 适配器；
- 规则同时写入 `.importlinter` 与 `tests/test_architecture.py`（零依赖 AST 校验，无需安装 import-linter）。

## 4. 新增一个上下文

1. 在 `contexts/<name>/` 建 `domain/application/infrastructure/interface` 四层；
2. `domain` 放纯规则与值对象，不导入任何外层；
3. `application` 放用例编排（依赖 domain 与 infrastructure 适配器/仓储）；
4. `infrastructure` 放 ERP 仓储、爬虫、状态库、LLM 等适配器；
5. `interface/agent.py` 定义 `XxxAgent(BaseAgent)`（`id/name/actions` 清单），`handle` 委托 application 服务；
6. 在 `composition/registry.py` 的 `_load()` 注册，必要时在 `composition/overview.py` 增加读模型聚合；
7. 运行 `python -m unittest tests.test_architecture` 与全量测试。
