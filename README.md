# Enterprise AI Operations Platform (EAOP)

**集团级企业 AI 智能运营平台（Monorepo 单仓库多项目架构）**

> **建设状态透明声明**：EAOP 严格采用**三层产品架构**分阶段演进，**Phase 3 M1–M7 全栈、集团通用工作流/多级审批中心以及 Phase 4 企业统一数据平台前后端均已完成**。当前已完成十一大核心交付：① **`apps/eaop-console/`（Phase 3 M2–M7 + Workflow/Approval + Phase 4 Data Platform 第一层集团统一运营门户，科技感暗色 Design System + 12 大模块 + Model Gateway 9 项治理面板 + Agent Engine 工作台 + Multi-Agent 编排工作台 `/orchestration` + M6 企业知识库 / Hybrid RAG / 五层记忆 / 统一工具目录工作台 `/knowledge` + Phase 4 统一数据平台五大数据子域工作台 `/data-assets` + M7 Observability 集团运营驾驶舱 `/dashboard` 与运营分析中心 `/analytics` + 集团通用工作流与多级审批工作台 `/workflows`）**；② **`data/`（Phase 4 第二层企业统一数据平台 `eaop-data-platform-api` 端口 `8093`，覆盖数据集成 / 统一元数据 / 数据治理 / DuckDB 数据质量 / 血缘图谱五大子域、PG16 `eaop_data` 13 表 `FORCE RLS` + 2 Append-Only 触发器、Redis `eaop:data:` Fail-Closed，已完成后端与 Console `/data-assets` 前端工作台对接）**；③ **`ai/model-gateway/`（Phase 3 M3 第二层集团统一大模型网关，9 大厂商适配器、MultiFernet 密钥保险库、8 种智能路由、Redis 滑动窗口限流、Decimal(18,6) 多币种版本化计费、5 事件 SSE 流式与 PG16 `eaop_ai` FORCE RLS 迁移）**；④ **`ai/agent-engine/`（Phase 3 M4 第二层集团统一单 Agent 运行引擎，LangGraph StateGraph、PG16 持久化检查点、9 态生命周期 FSM、五层工具权限交集与回执幂等、HITL SoD 审批、Redis Lua 租约与单调 fencing token 崩溃恢复）**；⑤ **`ai/orchestration/`（Phase 3 M5 第二层集团统一多 Agent 编排引擎，LangGraph `DAG_PIPELINE`/`SUPERVISOR`/`PLANNER_EXECUTOR` 三模式、强类型脱敏 A2A Envelope、6 表 PG16 `FORCE RLS` + 2 Append-Only 触发器 + `alembic_version_orch`、M4 确定性幂等调度、零提权权限交集与总部只读锁定、两级 HITL SoD、级联取消、Redis Lua 租约崩溃恢复与多币种 Decimal 预算熔断）**；⑥ **`ai/knowledge-base/` + `ai/rag-engine/` + `ai/memory/` + `ai/tool-registry/`（Phase 3 M6 第二层集团知识库、BM25+向量 RRF+Rerank 混合检索、五层受控记忆与隐私一键擦除、零信任统一工具目录，9 表 PG16 `FORCE RLS` + 3 Append-Only 审计表 + `alembic_version_rag_memory`）**；⑦ **`ai/observability/`（Phase 3 M7 第二层集团统一 AI Observability 引擎，7 表 PG16 `FORCE RLS` + 3 Append-Only 触发器 + `alembic_version_obs`、跨 M3/M4/M5/M6 Trace/Span 聚合、多币种 `Decimal(18,6)` 不可变成本总账与脱敏 CSV 导出、SSRF 防护阈值告警与 Redis 冷却去重、Golden Dataset 评测与 Eval Run 基准看板，已完成后端与 Console M7-UI 全栈验收）**；⑧ **`platform/workflow/` + `platform/approval/`（集团通用工作流引擎与多级审批中心 `:8094`，版本化 FSM/DAG、8 态受控状态机、PG16 8 表 FORCE RLS + 2 Append-Only 触发器、Decimal(18,6) 多币种金额分级、SoD 禁自审、SHA-256 快照防篡改、合规转审与 SSRF 防护回调 Webhook，已完成后端与 Console `/workflows` 前端工作台对接）**；⑨ **`platform/iam/` + `shared/iam_sdk/`（Phase 2/2.5 第二层集团统一身份认证、三级租户、组织树、RBAC/SoD 与人员变更审批中心）**；⑩ **`apps/iam-admin/`（Phase 2.5 集团 IAM 专属治理后台，独立 Nginx 容器运行于 `8091`）**；⑪ **`apps/reconcilex/`（第三层首个正式业务应用 V1.2.1，虚拟机实机运行于 `AUTH_MODE=hybrid` 端口 `8088`）**。其余规划业务应用（`SupplyChainX`/`IndustrialX`/`FinanceX`/`AssetX`）均按真实状态标注为规划中（`PLANNED`），虚拟机全栈上线部署（M8）待磁盘评估授权。

---

## 1. 项目介绍与愿景

**Enterprise AI Operations Platform（EAOP）** 致力于打造集团统一的企业级智能运营中枢，将 **确定性业务精算引擎**、**可控只读 AI Agent 能力** 与 **金融级安全合规底座** 融为一体，最终形成：

- **统一企业基础能力**（身份认证、RBAC/SoD、多租户、组织、工作流、分级审批、不可篡改审计）
- **统一 AI 平台**（可控 Agent 引擎、多 Agent 编排、模型统一接入网关、企业知识库、记忆架构、RAG 检索）
- **统一数据平台**（多协议数据接入、数据治理、数据质量、数据血缘、元数据管理）
- **多业务智能应用矩阵**：以 **ReconcileX** 为起点，逐步拓展至供应链智能、工业智能、金融风控与企业资产管理平台。

---

## 2. 总体架构图

```mermaid
flowchart TB
    subgraph WEB["集团接入与交互层"]
        FE["业务工作台<br/>ReconcileX Vue3+TS 【已实现】 · 集团门户 【未来规划】"]
        NGX["Nginx 反向代理与隔离网关<br/>SPA 托管 · /api 反代 · /metrics 外网 403 【已实现】"]
    end

    subgraph APPS["多业务应用层（apps/）"]
        RX["ReconcileX 跨系统对账平台 V1.2.1<br/>【已实现】"]
        FUTURE["供应链智能 · 工业智能 · 金融风控 · 企业资产管理<br/>【未来规划】"]
    end

    subgraph CORE["集团共享能力层（未来规划抽离）"]
        PLAT["企业基础能力 platform/<br/>Auth · RBAC · Tenant · Org · Workflow · Approval · Audit"]
        AI["统一 AI 平台 ai/<br/>Agent Engine · Orchestration · Model Gateway · KB · Memory · RAG"]
        DATA["统一数据平台 data/<br/>Integration · Governance · Quality · Lineage · Metadata"]
    end

    subgraph INFRA["基础设施与数据内核（infrastructure/）"]
        PG["PostgreSQL 16<br/>29 张 FORCE RLS · 5 个 Append-Only 触发器 【已实现】"]
        RD["Redis 7 + Celery 4 队列 + Beat<br/>限流 · 吊销 · 异步调度 【已实现】"]
        DK["DuckDB + ZSTD Parquet<br/>确定性引擎 · 冷归档三方校验 【已实现】"]
        OBS["Prometheus /metrics + 运维观测台 【已实现】"]
    end

    FE --> NGX --> RX
    NGX -.-> FUTURE
    RX --> PG & RD & DK & OBS
    RX -. 能力沉淀 .-> PLAT & AI & DATA
    FUTURE -.-> PLAT & AI & DATA
```

完整架构文档见 [`docs/architecture/`](docs/architecture/)：
- [总体架构设计](docs/architecture/overall-architecture.md)
- [集团统一身份与权限中心架构（Phase 2）](docs/architecture/iam-architecture.md)
- [系统模块划分](docs/architecture/system-modules.md)
- [统一 AI 平台架构](docs/architecture/ai-platform-architecture.md)
- [统一数据平台架构](docs/architecture/data-platform-architecture.md)
- [安全与合规架构](docs/architecture/security-architecture.md)
- [部署与运维架构](docs/architecture/deployment-architecture.md)

---

## 3. 子系统与模块总览

| 目录 | 定位 | 当前状态 |
| :--- | :--- | :--- |
| [`apps/eaop-console/`](apps/eaop-console/) | **EAOP 集团统一运营门户（Enterprise Intelligence Center · 12 大模块 + M3 模型网关 + M4/M5 Agent 编排 + M6 知识库/RAG/五层记忆/工具目录 + M7 Observability + `/workflows` 工作流审批 + `/data-assets` Phase 4 统一数据平台工作台）** | **已实现（Phase 3 M2–M7 + Workflow/Approval + Phase 4 Data Platform UI 完成 · 本地单测与隔离浏览器 E2E 通过）** |
| [`ai/model-gateway/`](ai/model-gateway/) | **集团统一大模型网关（多厂商适配、MultiFernet 密钥库、8 种路由熔断、Redis 限流、Decimal 多币种核算与 SSE 流式）** | **已实现（Phase 3 M3 · 本地 28/30 测试通过；虚拟机部署待授权）** |
| [`ai/agent-engine/`](ai/agent-engine/) | **集团统一单 Agent 运行引擎（LangGraph、PG16 检查点、9 态 FSM、工具权限交集与回执幂等、HITL SoD、租约崩溃恢复）** | **已实现（Phase 3 M4 · 本地测试与三服务联调通过；虚拟机部署待授权）** |
| [`ai/orchestration/`](ai/orchestration/) | **集团统一多 Agent 编排引擎（LangGraph 三模式、强类型脱敏 A2A、PG16 6 表 FORCE RLS + Append-Only、两级 HITL SoD、级联取消与预算熔断）** | **已实现（Phase 3 M5 · `feature/multi-agent` 全栈验证通过；虚拟机部署待授权）** |
| [`apps/reconcilex/`](apps/reconcilex/) | **ReconcileX 跨系统业财智能对账与异常处理平台（V1.2.1 + Hybrid 实机接入）** | **已实现（已实机部署验证）** |
| [`apps/iam-admin/`](apps/iam-admin/) | **EAOP 集团 IAM 可视化管理控制台（Vue 3 + Element Plus + 独立容器部署）** | **已实现（Phase 2.5 · 已实机部署）** |
| [`platform/iam/`](platform/iam/) & [`shared/iam_sdk/`](shared/iam_sdk/) | **集团统一身份认证、三级租户（集团总部↔子公司）、组织树、RBAC/SoD 与安全审计中心** | **已实现（Phase 2 / 2.5 · 已实机部署）** |
| `docs/architecture/`、`docs/iam/`、`docs/ai/` & `docs/audit/` | 集团架构文档体系、Phase 2.5/Phase 3 M1–M4 专题设计/实现文档、验收报告与 CI 流水线 | **持续完善** |
| [`platform/workflow/`](platform/workflow/) & [`platform/approval/`](platform/approval/) | **集团通用工作流引擎（FSM/DAG + 8 态状态机 + Checkpoint）与多级审批中心（Decimal 分级 + SoD + SHA-256 防篡改）** | **已实现（后端已合入 `develop`，Console `/workflows` 前端工作台验收通过）** |
| [`ai/knowledge-base/`](ai/knowledge-base/)、`ai/rag-engine/`、`ai/memory/`、`ai/tool-registry/` | **企业知识库、BM25+向量 RRF+Rerank 混合检索、五层受控记忆与零信任统一工具目录（M6）** | **已实现（Phase 3 M6 · 后端已合入 `develop`，M6-UI 验收通过）** |
| [`ai/observability/`](ai/observability/) | **集团统一 AI Observability 引擎（跨 M3–M6 Trace/Span、多币种 Decimal(18,6) 成本总账、阈值告警与 Golden Dataset Eval）** | **已实现（Phase 3 M7 · 后端已合入 `develop`，M7-UI 验收通过）** |
| [`data/`](data/) | **Phase 4 企业统一数据平台（`eaop-data-platform-api` `:8093` · 数据集成/统一元数据/数据治理/DuckDB 数据质量/血缘图谱，PG16 13 表 FORCE RLS）** | **已实现（Phase 4 后端已合入 `develop`，Console `/data-assets` 前端工作台验收通过）** |
| `infrastructure/` | 集团统一 Docker、Nginx、监控观测、集中日志与运维脚本 | **未来规划** |
| `shared/` | 跨应用契约（Contracts）、共享 Schema 与公共工具库 | **未来规划** |
| `apps/*`（供应链/工业/金融风控/资产管理） | 集团后续扩展业务应用 | **未来规划** |

---

## 4. 技术栈（基于 ReconcileX 已验证基线）

- **前端**：Vue 3、TypeScript、Vite 6、Pinia、Vue Router、Axios
- **后端 API 与 ORM**：FastAPI、Pydantic v2、SQLAlchemy 2.0（Async + Sync）、Alembic
- **数据与精算引擎**：PostgreSQL 16（`FORCE RLS` + Append-Only 触发器 + `COPY` 批量入库）、DuckDB、Pandas、PyArrow（ZSTD Parquet）、Python `Decimal`（`ROUND_HALF_EVEN` 银行家舍入）
- **异步与缓存**：Redis 7、Celery 5（4 队列隔离 + Celery Beat 周期调度）
- **AI 工作流**：LangGraph（只读取证状态机 + 确定性安全护栏 + 可插拔 LLM Gateway）
- **安全与观测**：Argon2id、JWT + Redis 吊销、MultiFernet 凭据加密、HMAC-SHA256 防重放 Webhook、Prometheus `/metrics`
- **容器化部署**：Docker、Docker Compose、Nginx 1.27

---

## 5. 首个正式业务子系统：ReconcileX（V1.2.1）

[`apps/reconcilex/`](apps/reconcilex/) 面向电商订单系统（OMS）、第三方支付系统与 ERP 业财系统之间的高频复杂对账场景，已完整交付以下生产级能力：

- **确定性对账核心（严禁 AI 算账）**：支持 `ORDER_PAYMENT`、`ORDER_ERP`、`PAYMENT_ERP` 独立两方及 `THREE_WAY` 三方联合对账；支持 `1:1`、`1:N` 拆单、`N:1` 合并及受限子集和匹配；全链路 `Decimal(18,4)` 银行家舍入；50.6 万行实测 `144.14s`（< 3 分钟），差额守恒 `0.0000`。
- **自动化数据接入（V1.2）**：支持 CSV/XLSX/JSON 手工上传（前 50 行试跑 + SHA-256 防重）、SFTP 定时拉取、HTTP API 分页同步（SSRF 防护）与 HMAC-SHA256 签名 Webhook（±300s 防重放），凭据由 MultiFernet 加密存储。
- **跨期挂账与异常聚类闭环（V1.1）**：T+N 跨期滚存挂账池自动冲销与超期预警；同类异常自动聚类与批量处置；LangGraph 只读取证归因（默认 Mock 网关，预留大模型无缝接入）。
- **金融级风控与多租户隔离**：默认低风险 `≤ ¥10,000` L1 初审、中风险 L1+凭证、高风险 `> ¥50,000` 或补推 ERP 强制 L1+L2 双人异人复核（SoD）；PG16 29 张表 `FORCE RLS` 与 5 个不可篡改只追加触发器。
- **冷归档与运维观测（V1.2.1）**：闭环守卫 + ZSTD Parquet 冷归档 + DuckDB `0.0000` 三重校验；Nginx 外网 `/metrics` `403` 隔离与前端「冷归档与系统观测」控制台。

---

## 6. 仓库目录结构

```text
Enterprise-AI-Operations-Platform/
├── apps/
│   ├── eaop-console/            # 【已实现 · Phase 3 M2–M7】第一层集团统一运营门户（Vue3+TS+ECharts+Tailwind）
│   ├── iam-admin/               # 【已实现 · Phase 2.5】集团 IAM 可视化管理控制台（端口 8091）
│   └── reconcilex/              # 【已实现 · V1.2.1】第三层首个独立业务应用（AUTH_MODE=hybrid · 端口 8088）
│       ├── backend/             # FastAPI + Alembic + Celery + DuckDB + LangGraph + 21 个测试套件
│       ├── frontend/            # Vue3 + TypeScript + Vite 14 页面工作台
│       ├── nginx/               # Nginx 反向代理与静态托管配置
│       ├── infra/vm-infra/      # PG16 + Redis 7 独立隔离基础编排与角色初始化脚本
│       ├── docs/                # ReconcileX PRD、技术架构与 AI 开发规范
│       ├── samples/             # 订单/支付/ERP 样例账单
│       ├── docker-compose.yml   # ReconcileX 9 常驻容器完整编排
│       ├── docker-compose.iam-hybrid.yml  # ReconcileX API 接入 eaop_iam_net 覆盖编排
│       └── .env.example         # 环境变量模板（严禁提交真实 .env）
├── platform/
│   ├── iam/                     # 【已实现】集团统一身份认证与权限中心（17 表 · 11 表 PG16 FORCE RLS）
│   └── workflow/ & approval/    # 【已实现】通用工作流引擎与集团跨应用多级审批中心（端口 8094）
├── shared/
│   └── iam_sdk/                 # 【已实现】跨子系统 RS256 JWKS 零信任验签与吊销 SDK
├── ai/
│   ├── model-gateway/           # 【已实现 · Phase 3 M3】集团统一大模型网关（FastAPI + MultiFernet + PG16 FORCE RLS + Redis ACL）
│   ├── agent-engine/            # 【已实现 · Phase 3 M4】集团统一单 Agent 运行引擎（LangGraph + PG16 Checkpoints + HITL SoD）
│   ├── orchestration/           # 【已实现 · Phase 3 M5】集团统一多 Agent 编排引擎（LangGraph 三模式 + A2A + 两级 HITL SoD）
│   ├── knowledge-base/          # 【已实现 · Phase 3 M6】知识库解析、切片与前置 ACL 领域包
│   ├── rag-engine/              # 【已实现 · Phase 3 M6】M6 统一 FastAPI 运行时（端口 8098 · Hybrid RAG + Memory + Tool Registry）
│   ├── memory/                  # 【已实现 · Phase 3 M6】五层受控记忆、PII 脱敏与隐私擦除领域包
│   ├── tool-registry/           # 【已实现 · Phase 3 M6】零信任统一工具目录、SSRF 防护与 Redis Lua 限流领域包
│   └── observability/           # 【已实现 · Phase 3 M7】AI 平台统一可观测性、多币种成本总账、告警与 Eval 引擎（端口 8099）
├── data/                        # 【已实现 · Phase 4】企业统一数据平台（端口 8093 · 集成/元数据/治理/DuckDB 质量/血缘）
├── infrastructure/              # 【未来规划】集团统一 Docker/Nginx/监控/日志/运维脚本
├── docs/
│   ├── architecture/            # 【已实现】集团级 7 篇核心架构文档
│   ├── iam/                     # 【已实现】Phase 2.5 Hybrid 接入、管理控制台架构/接口/部署/安全文档
│   ├── ai/                      # 【已实现】Phase 3 M1 三层总体架构、Console 设计系统与 AI 平台 6 篇设计规范
│   ├── audit/                   # 【已实现】Phase 1、Phase 2.5 与 Phase 3 M2 验收报告
│   ├── standards/               # 【未来规划】编码、安全、API 与 AI 开发规范
│   ├── api/                     # 【未来规划】集团统一 API 契约文档
│   └── deployment/              # 【未来规划】集团多环境部署与灾备手册
├── tests/                       # 【未来规划】集团跨子系统集成测试
├── .github/workflows/           # 【正在建设】GitHub Actions CI 工作流
├── README.md
├── CONTRIBUTING.md
├── LICENSE
└── .gitignore
```

---

## 7. 快速部署方式（ReconcileX）

### Docker Compose 一键部署（推荐）

```bash
cd apps/reconcilex
cp .env.example .env
# 编辑 .env：填写高强度随机 SECRET_KEY、CREDENTIALS_ENCRYPTION_KEY、数据库及 Redis 密码
docker compose up -d --build
```

- Web 控制台：`http://localhost:8088`
- 就绪探针：`GET http://localhost:8088/health/ready`
- 生产环境初始化首个租户（安全禁用在线自助注册）：

```bash
docker compose exec api python -m app.cli.init_tenant \
  --tenant-code acme_corp \
  --tenant-name "Acme Corp" \
  --admin-email admin@acme.com \
  --admin-name "Tenant Admin" \
  --admin-password "<STRONG_PASSWORD>"
```

### 本地开发与测试

```bash
# 后端测试
cd apps/reconcilex/backend
python -m venv .venv
# Windows: .venv\Scripts\activate  |  Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
pytest -q

# 前端类型检查与构建
cd ../frontend
npm install
npm run build
```

---

## 8. 集团演进路线图（Roadmap）

- **Phase 1（已完成）**：完成 ReconcileX V1.0 → V1.2.1 全栈交付（确定性对账、跨期滚存、聚类批量处置、自动化连接器、ZSTD 冷归档与运维观测），完成 EAOP 集团 Monorepo 仓库初始化与工程质量审计。
- **Phase 2（已完成）**：在 `platform/iam/` 落地集团统一身份认证与权限中心（模块化单体：RS256 JWKS 轮换、Refresh 重放熔断、三级租户单向无感切换、子公司零越权隔离、集团↔子公司人员调动审批流、11 表 PG16 `FORCE RLS` + 2 个 Append-Only 触发器），沉淀 `shared/iam_sdk/`。
- **Phase 2.5（已完成）**：完成 CentOS 虚拟机全量一致性备份、Alembic `0005` 增量迁移、主业务租户精准身份同步（16 历史账号 UUIDv7 与 Argon2id 零改动、重名邮箱 Fail-Closed 拦截）、`AUTH_MODE=hybrid` 实机联调与回滚演练后正式切流保留；完成集团级 IAM 可视化管理控制台 [`apps/iam-admin/`](apps/iam-admin/) 10 大模块建设、独立容器部署与全栈实机验收（详见 [`docs/audit/EAOP-PHASE2.5-ACCEPTANCE.md`](docs/audit/EAOP-PHASE2.5-ACCEPTANCE.md)）。
- **Phase 3（M1–M7 全栈已完成；M8 生产部署待授权）**：已完成 **M1**（6 篇三层总体架构、科技感门户 Design System 与 AI 平台设计规范）、**M2**（第一层集团统一门户 [`apps/eaop-console/`](apps/eaop-console/) 12 大模块建设与真实 IAM E2E 验收，详见 [`docs/audit/EAOP-CONSOLE-ACCEPTANCE.md`](docs/audit/EAOP-CONSOLE-ACCEPTANCE.md)）、**M3**（第二层集团统一大模型网关 [`ai/model-gateway/`](ai/model-gateway/) 全栈实现与验收）、**M4**（第二层集团统一单 Agent 运行引擎 [`ai/agent-engine/`](ai/agent-engine/) 全栈实现与 Console 集成验收）、**M5**（第二层集团统一多 Agent 编排引擎 [`ai/orchestration/`](ai/orchestration/) 全栈实现与 Console `/orchestration` 验收）、**M6**（企业知识库 / Hybrid RAG / 五层受控记忆 / 统一工具目录全栈实现与 Console M6-UI 验收，详见 [`docs/audit/EAOP-M6-CONSOLE-UI-ACCEPTANCE.md`](docs/audit/EAOP-M6-CONSOLE-UI-ACCEPTANCE.md)）及 **M7**（集团统一 AI Observability 引擎 [`ai/observability/`](ai/observability/) 后端与 Console M7-UI 驾驶舱/运营分析中心实时图表全栈验收，详见 [`docs/ai/EAOP-OBSERVABILITY-IMPLEMENTATION.md`](docs/ai/EAOP-OBSERVABILITY-IMPLEMENTATION.md) 与 [`docs/audit/EAOP-M7-CONSOLE-UI-ACCEPTANCE.md`](docs/audit/EAOP-M7-CONSOLE-UI-ACCEPTANCE.md)）；下一阶段为 M8（磁盘评估授权后的虚拟机全栈部署验收）。
- **Phase 4（规划中）**：基于 EAOP 共享底座孵化第二、第三业务子系统（供应链智能、金融风控、工业智能与企业资产管理），并按需通过 `AnalyticsRepository` 抽象接入 ClickHouse 千万级分析能力。
