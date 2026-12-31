# EAOP `v4.2.0-ga` 全栈架构全景总览

> **文档编号**：`EAOP-V420-GA-ARCHITECTURE-OVERVIEW`  
> **版本基线**：`EAOP v4.2.0-ga`（`origin/develop@4f899b6`）  
> **适用范围**：EAOP 全集团三层产品架构、Python + Go 1.23 + Vue 3 双栈 15+ 核心与业务服务、PG16 独立逻辑库与 `NOBYPASSRLS` 角色矩阵、Redis 7 Key 前缀隔离及 M8 全栈统一容器编排拓扑。

---

## 1. 三层产品架构与双栈全景拓扑

EAOP `v4.2.0-ga` 严格遵循 **三层产品架构（统一门户层 → 集团共享中台与 Go 数据面层 → 多业务智能应用层）**，以 **Python（控制面 / AI 编排 / 确定性精算）+ Go 1.23（高并发数据面 / 分布式调度 / 流式代理）+ Vue 3（企业工作台）** 双栈协同运行：

```mermaid
flowchart TB
    subgraph L1["第一层：集团统一门户与接入层（Vue 3 + Nginx 1.27 非 root）"]
        CONSOLE["eaop-console :8092<br/>集团智能运营中枢（12 模块）"]
        IAMADMIN["eaop-iam-admin :8091<br/>IAM 专属治理台"]
        RXFE["reconcilex-nginx :8088<br/>ReconcileX 工作台"]
        P4FE["Phase 4 四大子系统前端<br/>SCX :8121 · FINX :8122 · INDX :8123 · ASSETX :8124"]
    end

    subgraph L2_PY["第二层 A：集团共享控制面与 AI 平台（Python 3.11 + FastAPI + LangGraph）"]
        IAM["eaop-iam-api :8090<br/>RS256 JWKS · 三级租户 · RBAC/SoD"]
        WF["eaop-workflow-approval-api :8094<br/>FSM/DAG 工作流 · Decimal 分级审批"]
        DATA["eaop-data-platform-api :8093<br/>集成 · 元数据 · 治理 · DuckDB 质量 · 血缘"]
        M3["eaop-ai-api :8095<br/>M3 大模型网关 · MultiFernet · 计费"]
        M4["eaop-agent-api :8096<br/>M4 单 Agent 引擎 · LangGraph · HITL"]
        M5["eaop-orch-api :8097<br/>M5 多 Agent 编排 · A2A · 预算熔断"]
        M6["eaop-rag-memory-api :8098<br/>M6 知识库 · Hybrid RAG · 五层记忆 · 工具目录"]
        M7["eaop-observability-api :8099<br/>M7 Trace/Span · 成本总账 · 告警 · Eval"]
    end

    subgraph L2_GO["第二层 B：高并发数据面三驾马车（Go 1.23 · UID 10001 distroless/alpine）"]
        TF["eaop-taskflow-api :8110<br/>分布式任务调度与执行引擎"]
        DS["eaop-datasync-api :8111<br/>高吞吐多协议连接器与数据同步"]
        MGP["eaop-modelgate-proxy :8112<br/>高并发 SSE 数据面代理与 Lua 限流"]
    end

    subgraph L3["第三层：五大垂直业务子系统（apps/ · 全栈已交付）"]
        RX["ReconcileX :8088 (API :8000)<br/>跨系统业财智能对账 V1.2.1 + Celery 4 队列"]
        SCX["SupplyChainX :8101<br/>供应链采购/三单匹配/库龄分析"]
        FINX["FinanceX :8102<br/>集团财资/预算/风控合规"]
        INDX["IndustrialX :8103<br/>设备运维/工单/IoT 告警"]
        ASSETX["AssetX :8104<br/>全生命周期资产/折旧/盘点"]
    end

    subgraph INFRA["基础设施与数据内核（PG16 FORCE RLS + Redis 7 ACL + DuckDB）"]
        PG_CORE["eaop-iam-postgres :5433→5432<br/>PG16（10 个集团与业务逻辑库）"]
        PG_RX["reconcilex-postgres :5432<br/>PG16（reconcilex 独立实例）"]
        RD_CORE["eaop-iam-redis :6380→6379<br/>Redis 7（ACL 前缀隔离 + Fail-Closed）"]
        RD_RX["reconcilex-redis :6379(内网)<br/>Redis 7（ReconcileX Celery Broker/Backend）"]
    end

    CONSOLE --> IAM & WF & DATA & M3 & M4 & M5 & M6 & M7
    IAMADMIN --> IAM
    RXFE --> RX
    P4FE --> SCX & FINX & INDX & ASSETX
    MGP --> M3
    M5 --> M4 --> M3
    M6 --> M3
    SCX & FINX & INDX & ASSETX --> IAM & WF & M3
    RX --> IAM
    L2_PY --> PG_CORE & RD_CORE
    L2_GO --> PG_CORE & RD_CORE
    SCX & FINX & INDX & ASSETX --> PG_CORE & RD_CORE
    RX --> PG_RX & RD_RX
```

---

## 2. 全量服务拓扑与端口分配表

为消除单机多应用联调时的端口冲突，M8 统一容器编排（`infrastructure/docker/ga-release/`）将 **后端 API 统一收敛至回环 `127.0.0.1`（或内网隔离网络）**，并将 Phase 4 四大业务前端在统一编排中映射至无冲突端口段 `8121–8124`（独立单模块开发模式仍兼容各模块自带 `docker-compose.yml` 默认值）。

| 分类 | 服务名（Docker DNS） | 技术栈 | 容器端口 | GA 统一宿主机绑定 | 逻辑库 / 数据面 | 健康探针 | 所属编排 |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- | :--- |
| **底座** | `eaop-iam-postgres` | PostgreSQL 16 | `5432` | `127.0.0.1:5433` | 10 个核心与业务逻辑库 | `pg_isready` | `ga-core` |
| **底座** | `eaop-iam-redis` | Redis 7 Alpine | `6379` | `127.0.0.1:6380` | 集团共享 Redis（前缀隔离） | `redis-cli ping` | `ga-core` |
| **控制面** | `eaop-iam-api` | Python 3.11 / FastAPI | `8090` | `127.0.0.1:8090` | `eaop_iam` | `GET /health/ready` | `ga-core` |
| **门户** | `eaop-iam-admin` | Vue 3 / Nginx 1.27 | `80` | `${IAM_ADMIN_BIND_HOST:-127.0.0.1}:8091` | 代理 `eaop-iam-api` | `GET /healthz` | `ga-core` |
| **门户** | `eaop-console` | Vue 3 / Nginx 1.27 | `80` | `${EAOP_CONSOLE_BIND_HOST:-127.0.0.1}:8092` | 聚合 8 路 `/xxx-api/` 反代 | `GET /healthz` | `ga-core` |
| **数据中台** | `eaop-data-platform-api` | Python 3.11 / FastAPI + DuckDB | `8093` | `127.0.0.1:8093` | `eaop_data` | `GET /health/ready` | `ga-core` |
| **工作流** | `eaop-workflow-approval-api`（别名 `eaop-workflow-api`） | Python 3.11 / FastAPI | `8094` | `127.0.0.1:8094` | `eaop_workflow` | `GET /health/ready` | `ga-core` |
| **AI M3** | `eaop-ai-api`（别名 `eaop-ai-gateway`） | Python 3.11 / FastAPI | `8095` | `127.0.0.1:8095` | `eaop_ai` | `GET /health/ready` | `ga-core` |
| **AI M4** | `eaop-agent-api` | Python 3.11 / LangGraph | `8096` | `127.0.0.1:8096` | `eaop_ai` | `GET /health/ready` | `ga-core` |
| **AI M5** | `eaop-orch-api` | Python 3.11 / LangGraph | `8097` | `127.0.0.1:8097` | `eaop_ai` | `GET /health/ready` | `ga-core` |
| **AI M6** | `eaop-rag-memory-api` | Python 3.11 / FastAPI | `8098` | `127.0.0.1:8098` | `eaop_ai` | `GET /health/ready` | `ga-core` |
| **AI M7** | `eaop-observability-api` | Python 3.11 / FastAPI | `8099` | `127.0.0.1:8099` | `eaop_ai` | `GET /health/ready` | `ga-core` |
| **Go 数据面** | `eaop-taskflow-api` | Go 1.23 | `8110` | `127.0.0.1:8110` | `eaop_taskflow` | `GET /health/ready` | `ga-core` |
| **Go 数据面** | `eaop-datasync-api` | Go 1.23 | `8111` | `127.0.0.1:8111` | `eaop_datasync` | `GET /health/ready` | `ga-core` |
| **Go 数据面** | `eaop-modelgate-proxy` | Go 1.23 | `8112` | `127.0.0.1:8112` | 无库（代理 `eaop-ai-api:8095` + Redis Lua） | `GET /health/ready` | `ga-core` |
| **业务 1** | `reconcilex-nginx` + `reconcilex-api` + 4 Celery Workers + Beat + PG16 + Redis 7 | Python 3.11 / Vue 3 / DuckDB / Celery 5 | `80` / `8000` | `${RECONCILEX_BIND_HOST:-127.0.0.1}:8088`（PG `127.0.0.1:5432`） | `reconcilex`（独立 PG/Redis） | `GET /health/ready` + Beat 进程探针 | `ga-apps` |
| **业务 2** | `eaop-supplychainx-api` / `eaop-supplychainx-frontend` | Python 3.11 / Vue 3 非 root Nginx | `8101` / `8080` | `127.0.0.1:8101` / `${SCX_FRONTEND_BIND_HOST:-127.0.0.1}:8121` | `eaop_supplychainx` | `GET /health/ready` / `GET /healthz` | `ga-apps` |
| **业务 3** | `eaop-financex-api` / `eaop-financex-frontend` | Python 3.11 / Vue 3 非 root Nginx | `8102` / `8080` | `127.0.0.1:8102` / `${FINX_FRONTEND_BIND_HOST:-127.0.0.1}:8122` | `eaop_financex` | `GET /health/ready` / `GET /healthz` | `ga-apps` |
| **业务 4** | `eaop-industrialx-api` / `eaop-industrialx-frontend` | Python 3.11 / Vue 3 非 root Nginx | `8103` / `8080` | `127.0.0.1:8103` / `${INDX_FRONTEND_BIND_HOST:-127.0.0.1}:8123` | `eaop_industrialx` | `GET /health/ready` / `GET /healthz` | `ga-apps` |
| **业务 5** | `eaop-assetx-api` / `eaop-assetx-frontend` | Python 3.11 / Vue 3 非 root Nginx | `8104` / `8080` | `127.0.0.1:8104` / `${ASSETX_FRONTEND_BIND_HOST:-127.0.0.1}:8124` | `eaop_assetx` | `GET /health/ready` / `GET /healthz` | `ga-apps` |

> **网络安全原则**：
> - `eaop-console` 与四大 Phase 4 前端 Nginx 均采用 Docker 内嵌 DNS（`resolver 127.0.0.11 valid=30s ipv6=off`），避免上游重启后 IP 缓存失效。
> - 所有前端网关统一封堵 `/metrics`、`/internal`、`/api/v1/internal`（含无尾斜杠路径，返回 `403`）。
> - 所有后端 Uvicorn 服务显式配置 `--proxy-headers --forwarded-allow-ips "${TRUSTED_PROXY_IPS}"`，严禁信任公网伪造 `X-Forwarded-For`。

---

## 3. PostgreSQL 16 独立逻辑库与 `NOBYPASSRLS` 角色矩阵

全集团严格执行 **“一域一逻辑库 + Owner/App 双角色最小权限分离 + 全业务表 `FORCE RLS` + 审计表 Append-Only 触发器”** 契约（一键初始化脚本见 [`infrastructure/docker/ga-release/init_all_databases.sql`](../../infrastructure/docker/ga-release/init_all_databases.sql)）：

| # | 逻辑数据库 | 承载 PG16 实例 | 迁移角色（`NOBYPASSRLS`） | 应用角色（`NOBYPASSRLS`） | 归属服务 | 迁移版本表 / 引擎 | 安全隔离特征 |
|---:| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `eaop_iam` | `eaop-iam-postgres` | `eaop_iam_owner` | `eaop_iam_app` | `eaop-iam-api` | `alembic_version`（`0002_session_token_version`） | 11 表 `FORCE RLS` + 2 Append-Only 触发器 |
| 2 | `eaop_ai` | `eaop-iam-postgres` | `eaop_ai_owner` | `eaop_ai_app` | M3 / M4 / M5 / M6 / M7（5 服务共库分表） | `alembic_version`（M3）、`alembic_version_agent`（M4）、`alembic_version_orch`（M5）、`alembic_version_rag_memory`（M6）、`alembic_version_obs`（M7） | 5 条独立 Alembic 链；全业务表 `FORCE RLS` + 多条 Append-Only 审计/成本总账触发器 |
| 3 | `eaop_workflow` | `eaop-iam-postgres` | `eaop_wf_owner` | `eaop_wf_app` | `eaop-workflow-approval-api` | `alembic_version_workflow` | 8 表 `FORCE RLS` + 2 Append-Only + SHA-256 快照防篡改 |
| 4 | `eaop_data` | `eaop-iam-postgres` | `eaop_data_owner` | `eaop_data_app` | `eaop-data-platform-api` | `alembic_version_data` | 13 表 `FORCE RLS` + 2 Append-Only 触发器 |
| 5 | `eaop_taskflow` | `eaop-iam-postgres` | `eaop_tf_owner` | `eaop_tf_app` | `eaop-taskflow-api`（Go） | Go SQL 迁移（`0001_init_taskflow.sql`） | 租户隔离 `FORCE RLS` + 租约 Fencing Token |
| 6 | `eaop_datasync` | `eaop-iam-postgres` | `eaop_ds_owner` | `eaop_ds_app` | `eaop-datasync-api`（Go） | Go SQL 迁移（`0001_init_datasync.sql`） | 租户隔离 `FORCE RLS` + 凭据 AES-GCM/Fernet 加密 |
| 7 | `reconcilex` | `reconcilex-postgres`（独立实例） | `reconcilex_owner` | `reconcilex_app` | ReconcileX API + 4 Celery Workers + Beat | `alembic_version`（`0005_add_iam_identity_mapping`） | 29 表 `FORCE RLS` + 5 Append-Only 触发器 |
| 8 | `eaop_supplychainx` | `eaop-iam-postgres` | `eaop_scx_owner` | `eaop_scx_app` | `eaop-supplychainx-api` | `alembic_version_scx` | 全业务表 `FORCE RLS` + Decimal(18,6) 精算 + Append-Only |
| 9 | `eaop_financex` | `eaop-iam-postgres` | `eaop_finx_owner` | `eaop_finx_app` | `eaop-financex-api` | `alembic_version_finx` | 全业务表 `FORCE RLS` + 预算/资金风控不可篡改审计 |
| 10 | `eaop_industrialx` | `eaop-iam-postgres` | `eaop_indx_owner` | `eaop_indx_app` | `eaop-industrialx-api` | `alembic_version_indx` | 全业务表 `FORCE RLS` + 工单/告警状态机审计 |
| 11 | `eaop_assetx` | `eaop-iam-postgres` | `eaop_assetx_owner` | `eaop_assetx_app` | `eaop-assetx-api` | `alembic_version_assetx` | 全业务表 `FORCE RLS` + 折旧/盘点 Append-Only 审计 |

> **关键安全硬规约**：
> - 所有 `*_owner` 与 `*_app` 角色均强制 `NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`，彻底杜绝 `BYPASSRLS` 绕过租户行级策略。
> - `eaop-iam-postgres` 承载 10 个逻辑库时，**严禁沿用 PG16 默认 `max_connections=100`**；须按 Runbook 连接预算将 `max_connections` 调整至 `300`（单机 GA 最小配置）或在生产启用 **PgBouncer（Transaction Pooling）** 控制实际后端连接数（详见 [`EAOP-V420-GA-DEPLOYMENT-RUNBOOK.md`](../ops/EAOP-V420-GA-DEPLOYMENT-RUNBOOK.md)）。

---

## 4. Redis 7 Key 前缀与 DB 索引隔离表

集团共享 `eaop-iam-redis` 启用 **AOF 持久化（`appendonly yes`）、`noeviction` 淘汰策略、独立 Key 前缀命名空间与 Fail-Closed 保护**；ReconcileX 异步对账队列独占 `reconcilex-redis` 实例避免长计算任务挤占集团认证/限流通道：

| Redis 实例 | DB 索引 | Key 前缀 | 所属服务 | 核心用途 | Fail-Closed 策略 |
| :--- | :---: | :--- | :--- | :--- | :--- |
| `eaop-iam-redis` | `0` | `eaop:iam:` | `eaop-iam-api` + 各业务 `iam_sdk` | Token 黑名单、Refresh 重放熔断、登录限流 | `IAM_FAIL_CLOSED_ON_REDIS_ERROR=true` |
| `eaop-iam-redis` | `1` | `eaop:ai:gateway:` | `eaop-ai-api`（M3） | 滑动窗口 RPM/TPM 限流、熔断器状态 | `COORDINATOR_FAIL_CLOSED_ON_REDIS_ERROR=true` |
| `eaop-iam-redis` | `1` | `eaop:ai:agent:` | `eaop-agent-api`（M4） | Lua 租约、单调 Fencing Token、租户并发控制 | `COORDINATOR_FAIL_CLOSED_ON_REDIS_ERROR=true` |
| `eaop-iam-redis` | `1` | `eaop:ai:orch:` | `eaop-orch-api`（M5） | 多 Agent 编排租约、级联取消信号 | `COORDINATOR_FAIL_CLOSED_ON_REDIS_ERROR=true` |
| `eaop-iam-redis` | `1` | `eaop:ai:rag:` | `eaop-rag-memory-api`（M6） | 工具调用 Lua 限流、检索协调缓存 | `REDIS_FAIL_CLOSED=true` |
| `eaop-iam-redis` | `1` | `eaop:ai:obs:` | `eaop-observability-api`（M7） | 阈值告警冷却去重窗口 | `REDIS_FAIL_CLOSED=true` |
| `eaop-iam-redis` | `4` | `eaop:wf:` | `eaop-workflow-approval-api` | 审批幂等锁、状态迁移防并发 | `COORDINATOR_FAIL_CLOSED_ON_REDIS_ERROR=true` |
| `eaop-iam-redis` | `5` | `eaop:data:` | `eaop-data-platform-api` | 数据连接器并发锁、质量任务协调 | `COORDINATOR_FAIL_CLOSED_ON_REDIS_ERROR=true` |
| `eaop-iam-redis` | `5` | `eaop:taskflow:` | `eaop-taskflow-api`（Go） | 分布式调度租约、租户/Job 并发槽位 | `TASKFLOW_REDIS_FAIL_CLOSED=true` |
| `eaop-iam-redis` | `6` | `eaop:datasync:` | `eaop-datasync-api`（Go） | 同步管道分布式互斥锁 | `DATASYNC_REDIS_FAIL_CLOSED=true` |
| `eaop-iam-redis` | `6` | `eaop:modelgate:` | `eaop-modelgate-proxy`（Go） | 原子 Lua RPM/并发流槽位、上游熔断 | `MODELGATE_REDIS_FAIL_CLOSED=true` |
| `eaop-iam-redis` | `7` | `eaop:scx:` | `eaop-supplychainx-api` | 采购审批幂等协调、防重提交 | `COORDINATOR_FAIL_CLOSED_ON_REDIS_ERROR=true` |
| `eaop-iam-redis` | `7` | `eaop:finx:` | `eaop-financex-api` | 资金/预算锁、风控限流 | `COORDINATOR_FAIL_CLOSED_ON_REDIS_ERROR=true` |
| `eaop-iam-redis` | `8` | `eaop:indx:` | `eaop-industrialx-api` | 工单派发锁、IoT 告警抑制 | `COORDINATOR_FAIL_CLOSED_ON_REDIS_ERROR=true` |
| `eaop-iam-redis` | `8` | `eaop:assetx:` | `eaop-assetx-api` | 资产盘点/折旧批次互斥锁 | `COORDINATOR_FAIL_CLOSED_ON_REDIS_ERROR=true` |
| `reconcilex-redis` | `0 / 1 / 2` | `rx:` / Celery 队列 | `reconcilex-api` + 4 Workers + Beat | `0`=缓存/限流/任务锁、`1`=Celery Broker（4 队列）、`2`=Result Backend | `IAM_FAIL_CLOSED_ON_REDIS_ERROR=true` |

---

## 5. Python 与 Go 1.23 双栈职责边界

EAOP `v4.2.0-ga` 并非简单堆砌多语言，而是严格按 **I/O 并发特征、长连接开销与生态优势** 划定双栈边界：

| 维度 | Python 3.11 栈（FastAPI / SQLAlchemy 2.0 / LangGraph / DuckDB） | Go 1.23 栈（`taskflow` / `datasync` / `modelgate-proxy`） | 跨栈共享契约 |
| :--- | :--- | :--- | :--- |
| **核心定位** | 业务控制面、AI 认知编排、确定性财务/业财精算与数据质量引擎 | 高并发数据面代理、低内存常驻分布式调度、大吞吐多协议同步管道 | 统一 REST/JSON + SSE 协议、统一 `X-Trace-Id` 透传 |
| **典型负载** | IAM RBAC/SoD、LangGraph 状态机与 Checkpoints、MultiFernet 密钥治理、DuckDB Parquet 精算、5 大业务 CRUD 与 `Decimal(18,6)` 核算 | 万级并发 SSE 流式透传（`modelgate-proxy`）、低延迟高扇出 DAG/Cron 派发（`taskflow`）、多协议批量连接器流控（`datasync`） | 统一通过 `eaop-iam-api` `/.well-known/jwks.json` 执行 RS256 零信任验签 |
| **数据与隔离** | `shared/platform_core` + `shared/iam_sdk`；SQLAlchemy `Session.after_begin` 注入 `app.current_tenant_id` | `pgxpool` 连接池在每个事务显式 `SET LOCAL app.current_tenant_id`；原子 Redis Lua 脚本 | 同样遵守 PG16 `NOBYPASSRLS` + `FORCE RLS` 与 Redis Fail-Closed |
| **容器运行规范** | 非 root `appuser` / `10001:10001`、只读安全基线、`no-new-privileges` | 多阶段静态编译、非 root `10001:10001`、极简镜像体积与毫秒级冷启动 | 统一 `/health/live`（200）与 `/health/ready`（依赖异常返回 503） |

---

## 6. 关联权威文档索引

- 根目录总览与快速启动：[`README.md`](../../README.md)
- M8 全栈统一编排套件：[`infrastructure/docker/ga-release/`](../../infrastructure/docker/ga-release/)
- M8 四波次受控上线与回滚 Runbook：[`docs/ops/EAOP-V420-GA-DEPLOYMENT-RUNBOOK.md`](../ops/EAOP-V420-GA-DEPLOYMENT-RUNBOOK.md)
- PG16 集团数据可靠性集成契约：[`docs/architecture/EAOP-PG16-MODULE-INTEGRATION-CONTRACT.md`](EAOP-PG16-MODULE-INTEGRATION-CONTRACT.md)
- QSR Phase 3.5 总验收报告：[`docs/audit/EAOP-QSR-PHASE35-FINAL-ACCEPTANCE.md`](../audit/EAOP-QSR-PHASE35-FINAL-ACCEPTANCE.md)
- BQR 专项整改验收报告：[`EAOP-BQR-A-RECONCILEX.md`](../audit/EAOP-BQR-A-RECONCILEX.md) / [`EAOP-BQR-B-IAM.md`](../audit/EAOP-BQR-B-IAM.md) / [`EAOP-BQR-C-AI-CONSOLE.md`](../audit/EAOP-BQR-C-AI-CONSOLE.md)
