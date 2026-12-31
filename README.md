# Enterprise AI Operations Platform (EAOP) `v4.2.0-ga`

**集团级企业 AI 智能运营平台（Python + Go 1.23 + Vue 3 双栈 Monorepo 架构）**

> **版本状态声明（`EAOP v4.2.0-ga` · 基线 `origin/develop@4f899b6`）**：EAOP 全集团 **三层产品架构、双栈 15+ 核心与业务服务、5 大垂直业务子系统前后端、Go 1.23 高并发数据面三驾马车（TaskFlow / DataSync / ModelGate Proxy）、20/20 GitHub Actions CI 门禁、QSR 40/40 与 BQR 31/31 质量安全整改闭环，以及 M8 全栈统一容器编排套件与四波次上线 Runbook 均已完整交付**。生产环境切换须在人工审批维护窗口并完成 W5 Slot 4 宿主机 4 项 L6 补测、磁盘评估与 PG16 连接预算核验后按 Runbook 受控执行。

---

## 1. 平台愿景与核心交付成果

**Enterprise AI Operations Platform（EAOP）** 将 **确定性业财精算内核**、**企业级可控 AI 平台（M3–M7）**、**Go 1.23 高并发数据面** 与 **金融级安全合规底座** 融为一体：

- **统一企业控制面与门户（Layer 1 & 2）**：
  - `apps/eaop-console/`（`:8092`）：集团统一智能运营中枢（Vue 3 + TS + Tailwind + ECharts，12 大模块聚合 8 路中台反代）。
  - `platform/iam/`（`:8090`）+ `apps/iam-admin/`（`:8091`）+ `shared/iam_sdk/`：RS256 JWKS 零信任认证、三级租户单向无感切换、RBAC/SoD 与人员调动审批。
  - `platform/workflow/` + `platform/approval/`（`:8094`）：版本化 FSM/DAG 工作流引擎与多币种 `Decimal(18,6)` 分级审批中心（SoD 禁自审、SHA-256 防篡改快照）。
  - `data/`（`:8093`）：企业统一数据平台（集成 / 元数据 / 治理 / DuckDB 数据质量 / 血缘图谱，PG16 13 表 `FORCE RLS`）。
- **统一 AI 平台（Phase 3 M3–M7）**：
  - `ai/model-gateway/`（`:8095`）：9 厂商适配器、MultiFernet 密钥保险库、8 种智能路由与熔断、多币种版本化计费、SSE 流式。
  - `ai/agent-engine/`（`:8096`）：LangGraph 单 Agent 运行引擎、PG16 Checkpoints、9 态 FSM、五层工具权限交集、HITL SoD 与 Lua 租约崩溃恢复。
  - `ai/orchestration/`（`:8097`）：多 Agent 编排引擎（`DAG_PIPELINE`/`SUPERVISOR`/`PLANNER_EXECUTOR`）、强类型脱敏 A2A、两级 HITL SoD、级联取消与预算熔断。
  - `ai/rag-engine/` + `knowledge-base/` + `memory/` + `tool-registry/`（`:8098`）：企业知识库、BM25+向量 RRF+Rerank 混合检索、五层受控记忆与隐私擦除、零信任统一工具目录。
  - `ai/observability/`（`:8099`）：跨 M3–M6 Trace/Span 聚合、不可变成本总账、SSRF 防护告警与 Golden Dataset Eval 基准看板。
- **Go 1.23 高并发数据面三驾马车**：
  - `platform/taskflow/`（`:8110`）：分布式 DAG/Cron 任务调度与执行引擎（非 root UID `10001`，PG16 `FORCE RLS` + Redis Lua 租约）。
  - `data/datasync/`（`:8111`）：高吞吐多协议连接器与数据同步管道（凭据加密 + SSRF 防护 + 分布式互斥锁）。
  - `ai/modelgate-proxy/`（`:8112`）：高并发 SSE 流式数据面代理（RS256 JWKS 验签 + Redis 7 原子 Lua RPM/并发槽位限流 + 上游熔断）。
- **五大垂直业务智能子系统（Layer 3 · 全栈已交付）**：
  - `apps/reconcilex/`（`:8088`）：跨系统业财智能对账与异常处理平台 V1.2.1（确定性 `Decimal(18,4)` 精算、50.6 万行实测 `144.14s` 差额守恒 `0.0000`、ZSTD Parquet 冷归档、4 队列 Celery + Beat、Hybrid IAM 实机运行）。
  - `apps/supplychainx/`（API `:8101` / GA 前端 `:8121`）：供应链采购、三单匹配、库龄与呆滞分析全栈工作台。
  - `apps/financex/`（API `:8102` / GA 前端 `:8122`）：集团财资、预算控制与金融风控合规全栈工作台。
  - `apps/industrialx/`（API `:8103` / GA 前端 `:8123`）：工业设备运维、工单调度与 IoT 告警全栈工作台。
  - `apps/assetx/`（API `:8104` / GA 前端 `:8124`）：企业固定资产全生命周期、折旧精算与盘点全栈工作台。

---

## 2. 双栈总体架构图

```mermaid
flowchart TB
    subgraph L1["第一层：集团统一门户与业务前端（Vue 3 + TS + Nginx 1.27）"]
        CON["EAOP Console :8092<br/>12 模块统一门户"]
        IAMA["IAM Admin :8091"]
        RXUI["ReconcileX UI :8088"]
        P4UI["SCX :8121 · FINX :8122 · INDX :8123 · ASSETX :8124"]
    end

    subgraph L2["第二层：Python 控制面 / AI M3–M7 + Go 1.23 高并发数据面"]
        IAM["IAM :8090<br/>RS256 JWKS · RBAC/SoD"]
        WF["Workflow/Approval :8094"]
        DP["Data Platform :8093<br/>DuckDB 质量 · 血缘"]
        AI["AI 平台 M3–M7<br/>:8095 / :8096 / :8097 / :8098 / :8099"]
        GO["Go 1.23 数据面三驾马车<br/>TaskFlow :8110 · DataSync :8111 · ModelGate Proxy :8112"]
    end

    subgraph L3["第三层：五大垂直业务子系统（apps/）"]
        RX["ReconcileX V1.2.1<br/>API :8000 + 4 Celery Workers + Beat"]
        BIZ["SupplyChainX :8101 · FinanceX :8102<br/>IndustrialX :8103 · AssetX :8104"]
    end

    subgraph INFRA["基础设施与数据内核（M8 GA 统一编排）"]
        PG["PostgreSQL 16（11 独立逻辑库）<br/>全业务表 FORCE RLS · NOBYPASSRLS · Append-Only"]
        RD["Redis 7（ACL 前缀隔离 + AOF + Fail-Closed）"]
        DK["DuckDB + ZSTD Parquet 冷归档与质量内核"]
    end

    CON --> IAM & WF & DP & AI
    IAMA --> IAM
    RXUI --> RX
    P4UI --> BIZ
    GO --> AI & DP & IAM
    BIZ --> IAM & WF & AI
    RX --> IAM
    L2 & L3 --> PG & RD & DK
```

完整拓扑、端口分配表、PG16 11 库 `NOBYPASSRLS` 角色矩阵、Redis Key 前缀隔离及双栈边界详见：
- **[EAOP `v4.2.0-ga` 全栈架构全景总览](docs/architecture/EAOP-V420-GA-ARCHITECTURE-OVERVIEW.md)**
- **[M8 四波次受控上线与回滚 Runbook](docs/ops/EAOP-V420-GA-DEPLOYMENT-RUNBOOK.md)**

---

## 3. 服务端口与逻辑库清单（GA 统一编排口径）

| 域 / 层级 | 服务名称（Docker DNS） | 技术栈 | 宿主机端口（GA 统一） | PG16 逻辑库（`NOBYPASSRLS`） | Redis 前缀 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **集团控制面** | `eaop-iam-api` / `eaop-iam-admin` | Python / Vue 3 | `127.0.0.1:8090` / `:8091` | `eaop_iam` | `eaop:iam:` |
| **集团门户** | `eaop-console` | Vue 3 / Nginx | `:8092` | —（聚合 8 路反代） | — |
| **数据与工作流** | `eaop-data-platform-api` / `eaop-workflow-approval-api` | Python + DuckDB | `127.0.0.1:8093` / `:8094` | `eaop_data` / `eaop_workflow` | `eaop:data:` / `eaop:wf:` |
| **AI 平台 M3–M7** | `eaop-ai-api` / `eaop-agent-api` / `eaop-orch-api` / `eaop-rag-memory-api` / `eaop-observability-api` | Python + LangGraph | `127.0.0.1:8095`–`:8099` | `eaop_ai`（5 条独立 Alembic 链） | `eaop:ai:{gateway,agent,orch,rag,obs}:` |
| **Go 1.23 数据面** | `eaop-taskflow-api` / `eaop-datasync-api` / `eaop-modelgate-proxy` | Go 1.23 | `127.0.0.1:8110`–`:8112` | `eaop_taskflow` / `eaop_datasync` / 无库 | `eaop:{taskflow,datasync,modelgate}:` |
| **对账业务** | `reconcilex-nginx` + `reconcilex-api` + Celery 4 队列 + Beat | Python + Vue 3 + DuckDB | `:8088`（独立 PG `:5432`） | `reconcilex`（独立实例） | `reconcilex-redis`（DB `0/1/2`） |
| **供应链业务** | `eaop-supplychainx-api` / `eaop-supplychainx-frontend` | Python / Vue 3 | `127.0.0.1:8101` / `:8121` | `eaop_supplychainx` | `eaop:scx:` |
| **财资风控** | `eaop-financex-api` / `eaop-financex-frontend` | Python / Vue 3 | `127.0.0.1:8102` / `:8122` | `eaop_financex` | `eaop:finx:` |
| **工业智能** | `eaop-industrialx-api` / `eaop-industrialx-frontend` | Python / Vue 3 | `127.0.0.1:8103` / `:8123` | `eaop_industrialx` | `eaop:indx:` |
| **资产管理** | `eaop-assetx-api` / `eaop-assetx-frontend` | Python / Vue 3 | `127.0.0.1:8104` / `:8124` | `eaop_assetx` | `eaop:assetx:` |

---

## 4. 质量安全闭环与 20/20 CI 门禁矩阵

### 4.1 QSR 40/40 与 BQR 31/31 闭环成果
- **QSR Phase 3.5 安全与工程质量专项（40/40 收口）**：4/4 Critical 100% 闭环（`T-01` 假阳性、`IAM-CLI-01`、`M4-01` 多工具门控、`MGW-01` 密钥短事务无行锁），33/36 High 闭环 + 2/36 基线吸收验真 + 1/36（`CON-02` `HttpOnly` Cookie 双模切换按审批排期），7 项历史验收偏差（`COR-01`–`COR-07`）全部代码修复并接入 CI，**0 Critical / 0 High 阻断遗留**（详见 [`docs/audit/EAOP-QSR-PHASE35-FINAL-ACCEPTANCE.md`](docs/audit/EAOP-QSR-PHASE35-FINAL-ACCEPTANCE.md)）。
- **BQR 业务正确性专项整改（31/31 收口）**：
  - **BQR-A（ReconcileX 账务与冷归档）**：`RX01`–`RX09` + `UI03`（无回执禁平账、子集多解单次计入恒等式、全链路币种隔离、账期边界、部分调账防锁死、先提交后删热文件、51+ 批次游标归档），详见 [`docs/audit/EAOP-BQR-A-RECONCILEX.md`](docs/audit/EAOP-BQR-A-RECONCILEX.md)。
  - **BQR-B（IAM 生命周期与后台治理）**：`IAM01`–`IAM08` + `UI01`/`UI03`（人员状态机、跨租户同步隔离与权限边界），详见 [`docs/audit/EAOP-BQR-B-IAM.md`](docs/audit/EAOP-BQR-B-IAM.md)。
  - **BQR-C（AI 平台与 Console 一致性）**：`AI01`/`AI03`/`AI05`/`AI08`–`AI11` + `UI01`–`UI03`（同租户跨用户记忆隔离、取消任务原子关闭审批、SSE 零输出零计费、重试清空旧错、前端竞态防串显），详见 [`docs/audit/EAOP-BQR-C-AI-CONSOLE.md`](docs/audit/EAOP-BQR-C-AI-CONSOLE.md)。

### 4.2 20/20 GitHub Actions CI 门禁矩阵

| # | 工作流文件 | 覆盖域与核心门禁 |
|---:| :--- | :--- |
| 1 | `ci-shared-core.yml` | `shared/platform_core` + `shared/iam_sdk` 公共安全/SSRF/脱敏/JWKS 单测 |
| 2 | `ci-iam.yml` | Platform IAM + IAM Admin Vitest + Live PG16 `FORCE RLS` & Redis 7 |
| 3 | `ci-eaop-console.yml` | EAOP Console TypeScript、Vitest 与 Vite 生产构建 |
| 4 | `ci-workflow-approval.yml` | Workflow Engine & Multi-Level Approval Center（Live PG16 & Redis 7） |
| 5 | `ci-data-platform.yml` | Phase 4 企业统一数据平台（集成/元数据/治理/DuckDB 质量/血缘 + Live PG16） |
| 6 | `ci-model-gateway.yml` | M3 Model Gateway 16 类安全/路由/无行锁并发 + Live PG16/Redis 7 |
| 7 | `ci-agent-engine.yml` | M4 Agent Engine 21 类安全/HITL/崩溃恢复 + M3/M4 共存回归 |
| 8 | `ci-orchestration.yml` | M5 Multi-Agent Orchestration 三模式/A2A/两级 SoD/预算熔断 + Live PG16/Redis 7 |
| 9 | `ci-rag-memory.yml` | M6 Knowledge Base / Hybrid RAG / 5-Layer Memory / Tool Registry + Live PG16/Redis 7 |
| 10 | `ci-observability.yml` | M7 Unified AI Observability Trace/Cost/Alert/Eval + Live PG16/Redis 7 |
| 11 | `ci-taskflow-go.yml` | Go 1.23 TaskFlow 分布式调度引擎（`go test -race` + PG16/Redis 7） |
| 12 | `ci-datasync-go.yml` | Go 1.23 DataSync 多协议同步引擎（`go test -race` + PG16/Redis 7） |
| 13 | `ci-modelgate-proxy-go.yml` | Go 1.23 ModelGate Proxy SSE 数据面与原子 Lua 限流（`go test -race` + Redis 7） |
| 14 | `ci-reconcilex.yml` | ReconcileX Unit/SQLite + Live PG16 `FORCE RLS`/Redis 7 + Frontend Build |
| 15 | `ci-supplychainx.yml` | SupplyChainX 全栈（Backend Live PG16/Redis 7 + Vue 3 Frontend Build/Test） |
| 16 | `ci-financex.yml` | FinanceX 全栈（Backend Live PG16/Redis 7 + Vue 3 Frontend Build/Test） |
| 17 | `ci-industrialx.yml` | IndustrialX 全栈（Backend Live PG16/Redis 7 + Vue 3 Frontend Build/Test） |
| 18 | `ci-assetx.yml` | AssetX 全栈（Backend Live PG16/Redis 7 + Vue 3 Frontend Build/Test） |
| 19 | `ci-deploy-readiness.yml` | Docker 构建、非 root 审计、Nginx `/metrics` & `/internal` 403 封堵与 SSE 端到端验证 |
| 20 | `ci-pg16-dr-scripts.yml` | `tests/scripts/` 71+ 项基础设施门禁 + 真实 `postgres:16-bookworm` 备份→恢复断言 |

---

## 5. 仓库目录结构

```text
Enterprise-AI-Operations-Platform/
├── apps/
│   ├── eaop-console/            # 第一层集团统一智能运营门户（Vue 3 + TS · :8092）
│   ├── iam-admin/               # 集团 IAM 专属治理控制台（Vue 3 · :8091）
│   ├── reconcilex/              # 跨系统业财智能对账平台 V1.2.1（:8088）
│   ├── supplychainx/            # 供应链智能平台前后端（API :8101 / UI :8121）
│   ├── financex/                # 集团财资与风控平台前后端（API :8102 / UI :8122）
│   ├── industrialx/             # 工业智能运维平台前后端（API :8103 / UI :8123）
│   └── assetx/                  # 企业资产管理平台前后端（API :8104 / UI :8124）
├── platform/
│   ├── iam/                     # 集团统一身份认证与权限中心（:8090）
│   ├── workflow/ & approval/    # 通用工作流引擎与多级审批中心（:8094）
│   └── taskflow/                # Go 1.23 分布式任务调度与执行引擎（:8110）
├── ai/
│   ├── model-gateway/           # M3 集团统一大模型网关（:8095）
│   ├── modelgate-proxy/         # Go 1.23 高并发 SSE 数据面代理（:8112）
│   ├── agent-engine/            # M4 单 Agent 运行引擎（:8096）
│   ├── orchestration/           # M5 多 Agent 编排引擎（:8097）
│   ├── knowledge-base/ · rag-engine/ · memory/ · tool-registry/  # M6 知识库/RAG/记忆/工具目录（:8098）
│   └── observability/           # M7 统一 AI 可观测性、成本总账与 Eval（:8099）
├── data/                        # Phase 4 企业统一数据平台（:8093） + Go DataSync（:8111）
├── shared/                      # shared/iam_sdk（RS256 JWKS）+ shared/platform_core（SSRF/RLS/脱敏/探针）
├── infrastructure/
│   ├── docker/ga-release/       # M8 全栈统一部署编排套件（ga-core / ga-apps / .env.ga.example / init_all_databases.sql）
│   ├── docker/c2-remediation/   # Phase 3.5 C2R 容器加固与回滚脚本
│   ├── compose/                 # C3 PG16 备份/恢复/崩溃/PITR 隔离演练编排
│   └── scripts/                 # PG16 统一备份、隔离恢复验真与 WAL PITR 核验脚本
├── docs/
│   ├── architecture/            # 含 EAOP-V420-GA-ARCHITECTURE-OVERVIEW.md 及各子系统实现文档
│   ├── ops/                     # 含 EAOP-V420-GA-DEPLOYMENT-RUNBOOK.md 及 PG16/Redis/C2R SOP
│   └── audit/                   # QSR 40/40、BQR 31/31 与各模块全栈验收报告
├── tests/scripts/               # PG16 DR / C2R / 运维镜像契约自动化测试套件
└── .github/workflows/           # 20 条全栈 CI 门禁工作流
```

---

## 6. 快速启动指南（M8 全栈统一容器编排）

> **生产上线须知**：生产环境严禁直接一键全量拉起，必须严格遵循 [`docs/ops/EAOP-V420-GA-DEPLOYMENT-RUNBOOK.md`](docs/ops/EAOP-V420-GA-DEPLOYMENT-RUNBOOK.md) 执行维护窗口前置检查与四波次受控上线。以下为测试/预发环境全栈启动步骤：

```bash
cd infrastructure/docker/ga-release

# 1. 复制并填写生产/预发环境变量（严禁提交真实 .env）
cp .env.ga.example .env.ga
# 请将所有 <REPLACE_WITH_*> 占位符替换为高强度随机密钥与实际业务域名

# 2. 校验编排配置语法与变量完整性
docker compose --env-file .env.ga -f docker-compose.ga-core.yml config -q
docker compose --env-file .env.ga -f docker-compose.ga-core.yml -f docker-compose.ga-apps.yml config -q

# 3. 启动集团核心底座（PG16 + Redis 7 + IAM + Workflow + Data + AI M3–M7 + Go 三驾马车 + Console）
docker compose --env-file .env.ga -f docker-compose.ga-core.yml up -d --build

# 4. 幂等初始化 PG16 全逻辑库与 NOBYPASSRLS 角色（在核心 PG16 healthy 后执行，需传入强密码变量）
# 详见 init_all_databases.sql 头部 psql -v 调用示例

# 5. 启动五大业务子系统（ReconcileX + SupplyChainX + FinanceX + IndustrialX + AssetX）
docker compose --env-file .env.ga -f docker-compose.ga-core.yml -f docker-compose.ga-apps.yml up -d --build
```

核心入口：
- EAOP Console 集团运营门户：`http://127.0.0.1:8092`（就绪探针 `/healthz`）
- IAM Admin 治理台：`http://127.0.0.1:8091`
- ReconcileX 对账平台：`http://127.0.0.1:8088`
- Phase 4 业务工作台：SupplyChainX `:8121` · FinanceX `:8122` · IndustrialX `:8123` · AssetX `:8124`

---

## 7. 演进里程碑（Milestone History）

- **Phase 1–2.5（已完成）**：ReconcileX V1.2.1 业财精算内核 + Platform IAM（RS256 JWKS / 三级租户 / `AUTH_MODE=hybrid`）+ IAM Admin 治理台实机验收。
- **Phase 3 M1–M7 & Phase 3.5（已完成）**：EAOP Console 门户、AI 平台 M3–M7 全栈、C1 Redis / C2R Docker / C3 PG16 可靠性加固、QSR 40/40 与 BQR 31/31 全闭环。
- **Phase 4 & Go 双栈（已完成）**：Workflow/Approval 中心、企业统一数据平台（DuckDB 质量 + 血缘）、Go 1.23 三驾马车（TaskFlow / DataSync / ModelGate Proxy）与 4 大垂直业务子系统（SupplyChainX / FinanceX / IndustrialX / AssetX）前后端全栈交付，达成 **20/20 CI 门禁绿灯**。
- **M8 GA 部署交付（`v4.2.0-ga` · 本阶段）**：交付全栈统一容器编排套件（`infrastructure/docker/ga-release/`）、全景架构总览文档与四波次受控上线 Runbook，待维护窗口审批后分波次切流上线。
