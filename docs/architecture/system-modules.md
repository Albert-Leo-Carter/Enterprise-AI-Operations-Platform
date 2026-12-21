# EAOP 系统模块划分与能力矩阵（System Modules）

> 本文档定义 EAOP Monorepo 中每个顶层目录与子模块的职责边界、与 ReconcileX 的演进关系以及真实建设状态。

---

## 1. 业务应用域（`apps/`）

| 模块路径 | 模块名称 | 当前状态 | 核心业务能力与价值 |
| :--- | :--- | :--- | :--- |
| `apps/reconcilex/` | **ReconcileX 跨系统业财对账平台（V1.2.1）** | **已实现** | 面向电商订单（OMS）、第三方支付与 ERP 系统的自动化数据接入、标准化清洗、1:1/1:N/N:1/三方联合确定性对账、T+N 跨期滚存挂账、异常聚类、LangGraph 只读 AI 归因、L1/L2 分级审批与 SoD 隔离、ZSTD 冷归档与系统观测 |
| `apps/supply-chain/`（待建） | 供应链智能平台 | **未来规划** | 采购、库存、履约异常预测与供应商协同对账 |
| `apps/industrial-ai/`（待建） | 工业智能平台 | **未来规划** | 设备监控、质量异常根因分析与预测性维护 |
| `apps/fin-risk/`（待建） | 金融风控平台 | **未来规划** | 资金流实时风控、异常交易监测与反欺诈规则编排 |
| `apps/asset-mgmt/`（待建） | 企业资产管理平台 | **未来规划** | 固定资产全生命周期台账、折旧核对与盘点稽核 |

---

## 2. 集团企业基础能力域（`platform/`）

> 注：以下能力目前已在 `apps/reconcilex/backend/` 内以应用内模块完整运行，作为集团共享独立服务抽离至 `platform/` 属于**未来规划**。

| 模块路径 | 模块名称 | 当前状态 | 规划职责（及 ReconcileX 现有参考实现） |
| :--- | :--- | :--- | :--- |
| `platform/auth/` | 统一身份认证 | **未来规划** | 企业 SSO / OIDC / OAuth2 / JWT 颁布与 Redis 共享吊销、Argon2id 密码策略、登录限流（参考 `apps/reconcilex/backend/app/core/security.py`） |
| `platform/rbac/` | 统一权限管理 | **未来规划** | 角色权限矩阵（RBAC）、ABAC 数据域策略与全局 SoD 冲突检测引擎 |
| `platform/tenant/` | 统一多租户管理 | **未来规划** | 租户生命周期、租户审批风控策略配置、PostgreSQL RLS 上下文标准中间件 |
| `platform/organization/` | 组织架构管理 | **未来规划** | 集团-子公司-法人主体-成本中心树形结构与人员隶属关系 |
| `platform/workflow/` | 通用工作流引擎 | **未来规划** | 长周期业务流程状态机、断点恢复（Checkpoint）与异步任务编排模板 |
| `platform/approval/` | 集团分级审批中心 | **未来规划** | 跨应用金额分级审批路由、双人异人复核（SoD）、SHA-256 审批快照防篡改 |
| `platform/audit/` | 集团不可篡改审计中心 | **未来规划** | 统一全链路 Trace ID、数据库 Append-Only 只追加审计存储、操作主体实名解析与合规导出 |

---

## 3. 统一 AI 平台域（`ai/`）

| 模块路径 | 模块名称 | 当前状态 | 规划职责 |
| :--- | :--- | :--- | :--- |
| `ai/agent-engine/` | Agent 运行引擎 | **未来规划** | 标准化可控 Agent 执行沙箱、只读工具注册表、输出护栏（Guardrail）校验与人机确认中断点（参考 ReconcileX LangGraph 只读归因实现） |
| `ai/orchestration/` | 多 Agent 编排 | **未来规划** | 跨领域多 Agent 任务拆解、DAG/状态图编排、并行取证与结果聚合 |
| `ai/model-gateway/` | 模型统一接入网关 | **未来规划** | 统一接入国内外主流 LLM/Embedding 模型、API Key 托管加密、租户级配额限流、降级熔断与 Token 成本核算 |
| `ai/knowledge-base/` | 企业知识库 | **未来规划** | 财务制度、业务 SOP、历史异常案例库的版本化管理与多租户权限隔离 |
| `ai/memory/` | 记忆架构 | **未来规划** | 短期会话上下文、长期业务实体记忆与可审计记忆清理策略 |
| `ai/rag-engine/` | RAG 检索引擎 | **未来规划** | 文档切片、混合检索（向量 + 全文）、重排与强引用溯源（防幻觉） |

---

## 4. 统一数据平台域（`data/`）

| 模块路径 | 模块名称 | 当前状态 | 规划职责 |
| :--- | :--- | :--- | :--- |
| `data/integration/` | 数据接入与交换 | **未来规划** | 统一 SFTP / HTTP API / HMAC Webhook / CDC 接入框架、MultiFernet 凭据保管与断点续拉（参考 ReconcileX V1.2 连接器） |
| `data/governance/` | 数据治理 | **未来规划** | 数据分类分级、冷热分层生命周期（ZSTD Parquet 归档）、合规留存与脱敏策略 |
| `data/quality/` | 数据质量 | **未来规划** | 入库前字段映射试跑、Decimal 精度/净额守恒校验、去重与错误行隔离审计 |
| `data/lineage/` | 数据血缘 | **未来规划** | 从源系统文件/事件到标准流水、匹配结果、异常单与归档文件的端到端血缘追踪 |
| `data/metadata/` | 元数据管理 | **未来规划** | 集团统一主数据字典、标准财务与业务模型 Schema 注册中心 |

---

## 5. 基础设施、共享契约与质量保障

| 模块路径 | 模块名称 | 当前状态 | 说明 |
| :--- | :--- | :--- | :--- |
| `infrastructure/docker/` | 容器化基线 | **未来规划** | 集团统一基础镜像、Compose 公共片段与多环境覆盖模板（ReconcileX 独立编排已位于 `apps/reconcilex/docker-compose.yml`） |
| `infrastructure/nginx/` | 网关与反向代理 | **未来规划** | 集团统一边缘网关配置、TLS 终止、速率限制与内网端点隔离 |
| `infrastructure/monitoring/` | 监控与可观测 | **未来规划** | Prometheus 抓取配置、Grafana 指标面板与 Celery/Flower 监控模板 |
| `infrastructure/logging/` | 集中日志 | **未来规划** | 结构化 JSON 日志采集、Trace ID 关联与脱敏管道 |
| `infrastructure/scripts/` | 运维脚本库 | **未来规划** | 数据库备份恢复、密钥轮换与巡检脚本 |
| `shared/contracts/` | 跨服务契约 | **未来规划** | OpenAPI 公共规范、异步事件 Envelope 与错误码字典 |
| `shared/schemas/` | 共享数据模型 | **未来规划** | 统一金额 `MoneyDecimal`、分页 `PaginatedData`、租户上下文模型 |
| `shared/utils/` | 共享工具库 | **未来规划** | UUIDv7 生成器、银行家舍入工具、MultiFernet 封装与脱敏辅助 |
| `docs/` | 集团文档中心 | **正在建设** | `architecture/`（已完成初版）、`standards/`、`api/`、`deployment/` |
| `tests/` | 集团跨系统集成测试 | **未来规划** | 跨子系统契约测试与端到端回归框架（ReconcileX 21 个测试套件位于 `apps/reconcilex/backend/tests/`） |
| `.github/workflows/` | CI/CD 流水线 | **正在建设** | 已提供 ReconcileX 自动化检查与构建工作流模板 |
