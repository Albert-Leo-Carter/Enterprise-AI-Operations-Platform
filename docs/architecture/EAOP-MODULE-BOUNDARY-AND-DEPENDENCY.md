# EAOP 模块边界、依赖关系与未来扩展契约规范

**文档版本**：v1.0（Pre-M5 治理基线，`main = 4298f60`）  
**架构原则**：门户负责统一体验，共享平台负责标准化公共技术能力，业务系统负责独立业务闭环；严禁反向依赖与循环依赖。

---

## 1. 集团全局依赖拓扑（严格有向无环图 DAG）

```mermaid
flowchart TB
    subgraph L1["第一层：集团统一入口"]
        CON["apps/eaop-console 【已实现 · 待部署】"]
        IADM["apps/iam-admin 【已实现 · 已部署 :8091】"]
    end

    subgraph L3["第三层：独立业务应用"]
        RX["apps/reconcilex 【已实现 · 已部署 :8088】"]
        FUT["SupplyChainX / IndustrialX / FinanceX / AssetX 【规划中】"]
    end

    subgraph L2_AI["第二层：集团统一 AI 平台 (ai/)"]
        ORCH["ai/orchestration 【M5 规划中】"]
        AGT["ai/agent-engine 【M4 已实现 · 待部署 :8096】"]
        GW["ai/model-gateway 【M3 已实现 · 待部署 :8095】"]
        TOOL["ai/tool-registry 【M6 规划中】"]
        RAG["ai/rag-engine + knowledge-base 【M6 规划中】"]
        MEM["ai/memory 【M6 规划中】"]
        OBS["ai/observability 【M7 规划中】"]
    end

    subgraph L2_PLAT["第二层：集团共享基础与数据平台"]
        IAM["platform/iam 【Phase 2 已实现 · 已部署 :8090】"]
        SDK["shared/iam_sdk 【已实现】"]
        WF["platform/workflow + approval 【规划中】"]
        DATA["data/* (integration/governance/quality/lineage/metadata) 【规划中】"]
    end

    CON --> IAM & GW & AGT
    CON -. M5/M6 .-> ORCH & RAG & WF
    IADM --> IAM

    RX --> SDK
    RX -. 建议演进 .-> GW
    FUT -. 规划 .-> SDK & GW & AGT & ORCH & DATA

    ORCH -. M5 调度单 Agent .-> AGT
    ORCH -. M5 规划/汇总 .-> GW
    ORCH -. M5 审批 .-> WF
    AGT --> GW & SDK
    AGT -. M6 .-> TOOL & RAG & MEM
    RAG -. M6 向量/重排 .-> GW
    GW --> SDK
    SDK --> IAM
    OBS -. M7 采集指标/Trace .-> GW & AGT & ORCH & RAG
```

---

## 2. 跨模块依赖红线（强制约束）

1. **禁止业务反侵共享平台**：`platform/*`、`ai/*`、`data/*`、`shared/*` 严禁 import `apps/*` 任何代码或直连业务应用数据库（一次性离线迁移 CLI `sync_reconcilex.py` 除外，且仅按只读参数连接）。
2. **禁止绕过统一大模型网关**：`ai/agent-engine`、`ai/orchestration`、`ai/rag-engine` 及所有新业务应用必须通过 `ai/model-gateway` HTTP API 调用大模型与 Embedding/Rerank，严禁自建供应商 Adapter 或持有明文供应商 API Key。
3. **禁止绕过统一 IAM**：所有平台与业务服务必须复用 `shared/iam_sdk` 完成 RS256 验签与租户上下文绑定，严禁子系统自行签发跨系统通用 Token 或允许调用方伪造 `X-Tenant-Id`。
4. **严格分离 M4 与 M5 职责**：
   - **M4 (`ai/agent-engine`)**：单一 Agent 的注册中心、版本管理、9 态生命周期、LangGraph 单图执行、工具权限交集、检查点持久化、租约并发与单次运行成本归集。
   - **M5 (`ai/orchestration`)**：多 Agent 拓扑定义、Supervisor/Planner-Executor/DAG 调度、Agent 间结构化消息传递（A2A）、全局工作流状态与总预算控制；所有子 Agent 执行均通过标准 API 委托 M4，不在 M5 复制一套单 Agent 工具/模型运行时。

---

## 3. 服务间通信与鉴权契约表

| 调用方 | 被调用方 | 协议与端点前缀 | 鉴权与上下文传递 | 隔离策略 |
|---|---|---|---|---|
| `apps/eaop-console` | `platform/iam` | HTTP `/iam-api/api/v1/*` | RS256 Bearer + HttpOnly/Refresh | IAM `eaop_iam` PG16 FORCE RLS |
| `apps/eaop-console` | `ai/model-gateway` | HTTP/SSE `/ai-api/api/v1/ai/*` | 原样透传用户 RS256 Bearer + `X-Trace-Id` | `eaop_ai` PG16 FORCE RLS + `eaop:ai:gateway:` |
| `apps/eaop-console` | `ai/agent-engine` | HTTP `/agent-api/api/v1/ai/*` | 原样透传用户 RS256 Bearer + `X-Trace-Id` | `eaop_ai` PG16 FORCE RLS + `eaop:ai:agent:` |
| `ai/agent-engine` | `ai/model-gateway` | HTTP `POST /api/v1/ai/chat/completions` | 透传用户 RS256 Bearer + `X-Trace-Id` + `X-EAOP-App-Id` | 不可篡改 `tenant_id`，不提升超管权 |
| `ai/orchestration`（M5 规划） | `ai/agent-engine` | HTTP `POST /api/v1/ai/runs` | 透传用户 RS256 Bearer + `Idempotency-Key` + `X-Parent-Workflow-Id` | 子 Agent 权限 ≤ 发起人权限交集 |
| `ai/agent-engine` | 内部 REST / MCP 工具 | HTTP + JSON-RPC 2.0 | Bearer + `X-Trace-Id` + 确定性 `X-Idempotency-Key` | SSRF 拦截 + 5 层权限校验 + HITL SoD |
| `apps/reconcilex` | `platform/iam` | HTTP `/.well-known/jwks.json` + `/api/v1/auth/*` | `shared/iam_sdk` Hybrid 双轨验签 | 保留原 UUIDv7 与 Argon2id 零破坏 |

---

## 4. 未来扩展模块边界规划（均标注为 `PLANNED`）

> 以下模块**尚未实现**，当前仅确立职责边界、数据归属与接口契约，严禁在后续文档或界面中标注为已上线。

| 规划目录 | 目标阶段 | 核心职责 | 数据库 / 存储规划 | 对外核心契约前缀 | 强制复用底座 |
|---|---|---|---|---|---|
| `ai/orchestration/` | **Phase 3 M5** | 多 Agent 编排引擎（Supervisor / Planner-Executor / DAG / A2A） | 共享 `eaop_ai`，独立版本表 `alembic_version_orch`，`eaop:ai:orch:` | `/api/v1/ai/orchestrations/*` | IAM SDK + M3 Gateway + M4 Agent Engine |
| `ai/tool-registry/` | **Phase 3 M6** | 集团统一工具目录、OpenAPI/MCP 自动发现、多租户工具授权市场、限流与沙箱 | 共享 `eaop_ai`（平滑承接 M4 `agent_tools` 契约） | `/api/v1/ai/tool-registry/*` | IAM SDK + SSRF 防护策略 |
| `ai/knowledge-base/` & `ai/rag-engine/` | **Phase 3 M6** | 多租户文档解析、Chunk、Embedding、BM25+向量混合检索、RRF 与 Rerank、引用溯源 | PG16 元数据/权限 + 独立评估后的向量引擎（待部署评估） | `/api/v1/ai/knowledge-bases/*`、`/api/v1/ai/rag/*` | IAM SDK + M3 Embedding/Rerank |
| `ai/memory/` | **Phase 3 M6** | 五层受控记忆（情景/语义/实体长期记忆、隐私擦除、TTL 与租户隔离） | 共享 `eaop_ai` + 向量索引（实现 M4 `LongTermMemoryInterface`） | `/api/v1/ai/memories/*` | IAM SDK + M3 Embedding |
| `ai/observability/` | **Phase 3 M7** | 统一 Trace 聚合、Token/成本总账看板、评估基准（Eval）、幻觉与延迟告警 | Prometheus + OTel Collector + PG16 聚合视图 | `/api/v1/ai/observability/*` | M3/M4/M5/M6 OTel Trace |
| `platform/workflow/` & `platform/approval/` | **Phase 3 后期 / Phase 4** | 跨应用通用状态流与集团多级审批中心（承接 ReconcileX、IAM、Agent/M5 HITL 审批） | 独立逻辑库 `eaop_workflow`（PG16 FORCE RLS） | `/api/v1/workflows/*`、`/api/v1/approvals/*` | IAM SDK + SoD 规则引擎 |
| `data/`（5 子域） | **Phase 4** | 跨系统数据集成（SFTP/CDC/API）、治理规则、数据质量探查、血缘图谱与统一元数据 | 独立数据治理库 + DuckDB / 可选 ClickHouse 扩展 | `/api/v1/data/*` | IAM SDK + ReconcileX 连接器沉淀 |
