# EAOP M1–M4 全局架构审查报告

**审查基线**：`main = 4298f60`（Phase 1 + Phase 2 + Phase 2.5 + Phase 3 M1–M4）  
**审查日期**：2026-12-25  
**审查范围**：Monorepo 目录实况、三层总体架构（A1）、IAM（A2）、Model Gateway（A3）、Agent Engine（A4）、数据库架构（A5）、API 与服务边界（A6）及 EAOP Console 设计系统复核。

---

## 1. Monorepo 真实建设态全景矩阵

严格区分「已实现」「已测试」「已部署」「规划中」「待完善」，杜绝将占位目录夸大为已上线系统：

| 目录 / 子系统 | 架构层级 | 真实代码文件数 | 实现状态 | 测试状态 | 虚拟机部署状态 | 备注 |
|---|---|---:|---|---|---|---|
| `apps/reconcilex/` | 第三层：独立业务应用 | 175 | **已实现（V1.2.1 + Hybrid）** | **已测试** | **已部署（`:8088`，9 常驻容器）** | 首个正式业务系统，`AUTH_MODE=hybrid` 运行中 |
| `platform/iam/` | 第二层：集团基础平台 | 56 | **已实现（Phase 2）** | **已测试** | **已部署（`:8090` 内网，3 容器）** | 模块化单体，统一承接 Auth/RBAC/Tenant/Org/Audit |
| `shared/iam_sdk/` | 第二层：共享鉴权 SDK | 5 | **已实现（Phase 2）** | **已测试** | **已集成** | ReconcileX / Model Gateway / Agent Engine 三端共用 |
| `apps/iam-admin/` | 治理后台（IAM 专属） | 23 | **已实现（Phase 2.5）** | **已测试** | **已部署（`:8091`，1 容器）** | 安全团队专属 IAM 治理后台，由 Console 链接跳入 |
| `apps/eaop-console/` | 第一层：集团统一门户 | 60 | **已实现（M2–M4）** | **已测试（17 Vitest + 本地 E2E + CI）** | **未部署（待授权）** | 集团唯一门户，12 大模块，M3/M4 已接入真实 API |
| `ai/model-gateway/` | 第二层：统一 AI 平台 | 56 | **已实现（M3）** | **已测试（30 用例 + CI PG16/Redis7）** | **未部署（待授权）** | 9 适配器、MultiFernet、8 路由、Decimal 多币种核算 |
| `ai/agent-engine/` | 第二层：统一 AI 平台 | 47 | **已实现（M4）** | **已测试（18 用例 + CI PG16/Redis7）** | **未部署（待授权）** | LangGraph 单 Agent、PG16 检查点、HITL SoD、回执幂等 |
| `platform/{auth,rbac,tenant,organization,audit}/` | 历史 Phase 1 占位 | 0（仅 README） | **已由 `platform/iam/` 吸收** | N/A | N/A | 建议归档说明已合并至 `platform/iam/`，勿另起炉灶 |
| `platform/{workflow,approval}/` | 第二层：集团工作流/审批 | 0 | **规划中（PLANNED）** | 未测试 | 未部署 | 未来承接跨应用统一审批与流程引擎 |
| `ai/{orchestration,knowledge-base,rag-engine,memory}/` | 第二层：AI 扩展平台 | 0 | **规划中（PLANNED）** | 未测试 | 未部署 | M5 编排、M6 知识库/RAG/记忆 |
| `ai/{tool-registry,observability}/` | 第二层：AI 扩展平台 | 尚未建目录 | **规划中（PLANNED）** | 未测试 | 未部署 | M6/M7 阶段建立独立目录与契约 |
| `data/*`、`infrastructure/*`、`shared/{contracts,schemas,utils}`、`tests/` | 共享数据/基建/契约 | 0 | **规划中（PLANNED）** | 未测试 | 未部署 | 保持诚实规划态 |

---

## 2. 六大专项架构审查结论（A1–A6）

### A1. 总体三层架构复核 — **PASS（附 2 项演进优化建议）**
- **业务独立性与零循环依赖**：静态跨模块扫描确认 `platform/iam`、`ai/model-gateway`、`ai/agent-engine`、`apps/reconcilex` 之间 **0 条循环导入**；Agent Engine 仅通过标准 HTTP 调用 Model Gateway，不依赖任何业务应用代码。
- **零厂商 SDK 泄漏**：扫描 `apps/`、`platform/`、`ai/agent-engine/` 非测试源码，确认 **0 处直连 OpenAI/Anthropic/DashScope/DeepSeek/Gemini SDK 或公网 API**。
- **演进项 #1（ReconcileX 历史 AI 模块收敛）**：`apps/reconcilex/backend/app/ai/`（`llm_gateway.py`/`graph.py`/`pii.py`/`guardrails.py`）建于 M3 之前。建议后续在不破坏 V1.2.1 确定性对账与既有测试前提下，为 ReconcileX `llm_gateway.py` 增加可选 `MODEL_GATEWAY_URL` 适配分支，使其异常归因调用统一经由 M3 网关计费与审计。
- **演进项 #2（Phase 1 冗余占位目录治理）**：`platform/{auth,rbac,tenant,organization,audit}` 已由 `platform/iam/` 统一实现，应在文档与目录 README 中明确标注“已整合至 `platform/iam/`”，防止后续开发者误建重复认证服务。

### A2. IAM 架构复核 — **PASS（附 1 项 SDK 提炼建议）**
- **三端统一接入**：`apps/reconcilex/backend/app/core/iam_bridge.py`、`ai/model-gateway/app/core/iam_auth.py`、`ai/agent-engine/app/core/iam_auth.py` 全部复用 `shared/iam_sdk/`，一致落实 RS256 JWKS 验签、Refresh 一次性轮换与重放熔断、PLATFORM/GROUP_HQ/SUBSIDIARY 三级租户隔离、总部只读监管、子公司零越权、`X-Tenant-Id` 伪造 403 拦截及人员变更审批 SoD。
- **后端最终鉴权**：所有受控操作与工具调用均在 FastAPI 后端执行权限与租户校验，前端菜单过滤仅作体验优化。
- **演进项 #3（SDK FastAPI 鉴权基类下沉）**：M3 与 M4 的 `iam_auth.py` 存在结构重复（15s RFC 7519 `iat` 漂移容忍、单飞 `/auth/me` 异步融合、`X-Tenant-Id` 防伪造）。建议在 M5 编码前将通用 FastAPI 鉴权依赖提炼入 `shared/iam_sdk/`，供 M3/M4/M5/M6 统一复用。

### A3. Model Gateway 复核 — **PASS**
- 已完整落地 9 适配器（OpenAI / OpenAI Compatible / Qwen / DeepSeek / Gemini / Claude / vLLM / Ollama / Mock）、模型能力与版本定价、8 种路由策略与熔断/账单安全超时（读超时禁止同模型盲重试）、Redis 滑动窗口限流（`eaop:ai:gateway:` 前缀、零 `FLUSHDB`/`FLUSHALL`）、`Decimal(18,6)` 银行家舍入多币种核算、MultiFernet 密钥加密轮换与脱敏、5 事件 SSE 流式及 PG16 `FORCE RLS` + Append-Only 审计。
- CI（Run `51739866217`）在真实 `postgres:16-bookworm` + `redis:7-alpine` 容器实测 `10 passed, 0 skipped`，M4 合并后零回归。

### A4. Agent Engine 复核 — **PASS（附 2 项透明边界与 P3 项）**
- **可靠性与检查点**：原生 `EAOPDatabaseCheckpointSaver` 持久化至 `agent_checkpoints`，CI 实测 PG16 `NOBYPASSRLS` + `FORCE RLS` 持久化与跨租户隔离通过；检查点摘要显式记录 `agent_version` 与 `completed_nodes`，恢复时跳过已完成节点（零重复推理）且拒绝恢复 `CANCELLED` 任务（`409`）。
- **并发、幂等与副作用**：请求级 `(tenant_id, idempotency_key)` 幂等 + Redis Lua 原子释放/续租与 TTL 自动过期（CI 实测 Redis 7 通过）+ 单调 `fencing_token` 防过期 Worker 覆盖 + `agent_tool_calls` 已有 `SUCCEEDED` 回执复放 + `INTERNAL_REST`/`MCP` 透传 `X-Idempotency-Key`。
- **最小权限**：执行前强制校验不可变 `tenant_id`、Agent 工具白名单与用户 IAM 权限交集、总部监管只读拒绝、高风险工具强制 HITL + SoD 禁自批。
- **透明风险与 P3**：① 外部不支持 `X-Idempotency-Key` 的非幂等写接口响应前崩溃存在固有分布式窗口（以强制 HITL + SoD 缓解）；② 未来版本可将 `AgentGraphState["status"]` 统一存为纯 `str` 或注册 `allowed_msgpack_modules` 消除 LangGraph 1.3.4 的 msgpack 提示。

### A5. 数据库架构复核 — **PASS**
系统严格划分三大独立逻辑库与清晰表归属（无跨域混表、零迁移历史篡改）：

| 逻辑库 | 实例与角色 | Alembic 版本表与当前头 | 核心表与安全策略 |
|---|---|---|---|
| `reconcilex` | `reconcilex-postgres`（PG16） | `alembic_version` → `0005_add_iam_identity_mapping`（5 修订） | 业务对账/账单/挂账/连接器/归档；29 表 `FORCE RLS` + 5 Append-Only 触发器 |
| `eaop_iam` | `eaop-iam-postgres`（PG16） | `alembic_version` → `0001_init_eaop_iam`（1 修订） | 17 表（租户/组织/用户/角色/权限/SoD/人员调动/会话/审计）；11 表 `FORCE RLS` + 2 Append-Only 触发器 |
| `eaop_ai`（共享 AI 库） | 逻辑独立库，非超管 `eaop_ai_owner` / `eaop_ai_app`（`NOBYPASSRLS`） | M3：`alembic_version` → `0001_init_model_gateway`<br/>M4：`alembic_version_agent` → `0002_init_agent_engine` | M3 8 表 + M4 9 表（单库 19 表实测 PG16 共存零冲突）；全量 `FORCE RLS` + 4 Append-Only 触发器 |

Redis 亦严格按实例与前缀隔离：`reconcilex-redis`（Celery/业务）、`eaop-iam-redis`（IAM 会话/吊销）、AI 平台键前缀 `eaop:ai:gateway:` 与 `eaop:ai:agent:`，严禁 `FLUSHDB`/`FLUSHALL`。

### A6. API 与服务边界复核 — **PASS（附 2 项契约演进建议）**
- **统一规范**：4 大后端均采用 `/api/v1` 前缀、统一 `ApiResponse[T]`（`code`/`message`/`data`/`trace_id`）、统一 `X-Trace-Id` 透传、统一 `Authorization: Bearer <RS256 JWT>`。
- **演进项 #4（OpenAPI 强类型响应完善）**：`ai/agent-engine` 部分路由当前使用 `ApiResponse[dict[str, object]]`，后续可逐个升级为显式 Pydantic v2 响应模型以提升 OpenAPI 自动文档质量。
- **演进项 #5（统一入口路径规划）**：Model Gateway 与 Agent Engine 均挂载于 `/api/v1/ai/*`（子路径无冲突，由 Nginx `/ai-api` 与 `/agent-api` 分流）；M5 编排服务固定预留 `/api/v1/ai/orchestrations/*` 与 `/api/v1/ai/multi-agent-runs/*`，确保未来接入统一 API Gateway 时零路径冲突。

---

## 3. 集团级前端设计系统复核（EAOP Console）

对 `apps/eaop-console/`（60 代码文件）执行全面检查，结论为 **PASS（附 2 项体验打磨建议）**：

1. **唯一门户定位清晰**：`apps/eaop-console/` 为唯一集团统一门户；`apps/iam-admin/` 定位于安全运维团队的 IAM 专属后台，通过顶部菜单与 `/administration` 卡片跳转衔接，未重复建设第二套门户。
2. **Design System 完备**：[tokens.css](../../apps/eaop-console/src/styles/tokens.css) 完整定义 11 类设计令牌（深空蓝 `#060d1f` / 午夜黑 `#030712` / 电光蓝 `#38bdf8` / 科技青 `#22d3ee` / 星云紫 `#8b5cf6` / 玻璃拟态 / 4px 间距 / 动画 / Element Plus 暗色对齐），[echartsTheme.ts](../../apps/eaop-console/src/styles/echartsTheme.ts) 注册 `eaop-command-dark` 统一主题。
3. **性能与响应式合规**：顶部内置「节能静态模式（`reducedMotion`）」开关并响应系统 `prefers-reduced-motion`；13 个核心视图均配置 `@media` 响应式断点；图表采用 `v-if`/按需加载与分页，无大面积装饰动画。
4. **数据真实性严格守线**：所有 Dashboard/AI Platform/Agents 指标均来自真实 API，离线或未建设模块（如 M5 多 Agent、M6 知识库、PLANNED 业务应用）均显示诚实未接入/规划态，零伪造随机数据。
5. **待打磨项（低优先级 P3，不阻塞 M5 设计）**：
   - 视图层（`views/*.vue`）存在 **54 处内联十六进制色值**（主要集中在 `AnalyticsCostPanel.vue`、`DashboardChartsGrid.vue` 的 ECharts Series 配置及两处提示色），后续可统一引用 `EAOP_CHART_PALETTE` 与 CSS 变量消除硬编码。
   - `/ai-platform` 标签切换时偶发 1 条 Element Plus/ECharts 良性 `ResizeObserver` 提示，后续可通过图表容器防抖监听优化。
