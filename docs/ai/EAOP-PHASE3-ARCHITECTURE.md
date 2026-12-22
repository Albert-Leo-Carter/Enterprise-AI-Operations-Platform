# EAOP Phase 3 集团级企业 AI 智能运营平台总体架构设计

- **文档版本**：v1.0（M1 架构评审稿）
- **所属项目**：Enterprise AI Operations Platform（EAOP）
- **GitHub 仓库**：`https://github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform.git`
- **生效约束**：严格遵循三层产品架构、模块化单体优先、零破坏既有资产、诚实标注建设状态。

---

## 一、M1 只读现状核查结果（本地仓库与虚拟机真实基线）

在任何新模块设计前，已对本地 Monorepo（`E:\Enterprise-AI-Operations-Platform`）及 CentOS 测试虚拟机执行纯只读盘点，以下事实构成 Phase 3 架构设计的硬约束输入：

### 1.1 本地 Monorepo 资产基线
| 路径 | 当前真实状态 | Phase 3 关系定位 |
| :--- | :--- | :--- |
| `apps/reconcilex/` | **已实现并实机运行（V1.2.1 + `AUTH_MODE=hybrid`）** | 第三层首个正式业务应用；严禁破坏，门户提供统一入口与只读运营摘要接入 |
| `apps/iam-admin/` | **已实现并实机运行（Phase 2.5，端口 `8091`）** | 集团 IAM 专属治理后台；保留独立运行能力，门户「集团管理中心」通过 IAM SSO 深度联动 |
| `platform/iam/` | **已实现并实机运行（Phase 2 / 2.5，17 表，11 表 FORCE RLS）** | 第二层统一身份认证与权限中枢；Phase 3 仅做增量权限码注册，不破坏现有契约 |
| `shared/iam_sdk/` | **已实现（RS256 JWKS + Redis 吊销 + 权限映射）** | Phase 3 所有新后端服务（AI Platform 等）强制复用此 SDK 零信任验签 |
| `apps/eaop-console/` | **尚未创建（Phase 3 M2 新建）** | 第一层集团统一运营门户（EAOP Enterprise Intelligence Center） |
| `ai/*` | **目录占位（Phase 3 M3–M7 建设）** | 第二层集团共享 AI 技术平台（7 大子域模块化单体） |
| `platform/workflow/`、`approval/`、`notification/`、`audit/` | **目录占位（Phase 3 轻量基础接口 + 后续扩展）** | 第二层集团工作流/审批/通知/审计共享层 |
| `data/*` | **目录占位（门户聚合 ReconcileX 真实连接器/数据源元数据 + 后续扩展）** | 第二层集团数据平台（不虚构未建设模块） |

### 1.2 CentOS 虚拟机基础设施真实盘点（纯只读）
| 资源项 | 实测现状 | Phase 3 架构与部署约束 |
| :--- | :--- | :--- |
| **主机算力** | 4 vCPU / 15 GB RAM（可用 9.9 GB）/ **无 GPU（`GPU=NONE`）** | 不在虚拟机部署重型本地 GPU 大模型，通过 Model Gateway 对接云端/局域网模型 API，同时提供确定性 Mock 与 Ollama/vLLM 协议适配器 |
| **磁盘空间（关键告警）** | 根分区 `/` 共 `35 GB`，已用 `31 GB`，**仅剩余 `2.6 GB`（使用率 `93%`）** | **红线约束**：Phase 3 严禁拉取多 GB 重型新镜像或重复部署数据库/Redis；优先复用已缓存基础镜像（`python:3.12-slim-bookworm` 124 MB、`node:22-alpine` 168 MB、`nginx:1.27-alpine` 48 MB），并在上线部署前征求授权清理无标签悬空旧层或扩容磁盘 |
| **运行中 EAOP 容器（13 个）** | `eaop-iam-admin` (`8091`)、`eaop-iam-api` (`127.0.0.1:8090`)、`eaop-iam-postgres` (`127.0.0.1:5433`, PG16)、`eaop-iam-redis` (`127.0.0.1:6380`, Redis 7) + ReconcileX 9 容器（`8088` / `5432` / `6379`） | 全部保持健康运行，零重启非必要容器，零修改数据卷，持续保留 `AUTH_MODE=hybrid` |
| **Milvus / Qdrant / 向量库** | 镜像 `milvusdb/milvus:v2.6.25`、`milvusdb/minio`、`etcd` 已本地缓存但**未启动运行**；无 Qdrant 容器；存在非 EAOP 的 Dify `weaviate`（不可复用避免业务污染） | RAG Engine 采用 **可插拔 VectorStore 抽象**：默认运行于 PG16 混合检索引擎（FTS BM25 + 稠密向量余弦相似度，零额外内存/磁盘增量），内置标准 `MilvusAdapter`（就绪后零代码切换至已缓存的 `milvusdb/milvus:v2.6.25`） |
| **Prometheus / Grafana** | **当前未部署容器与镜像** | `eaop-ai-api` 原生暴露内网 `/metrics` 指标并在 PG16 持久化结构化 AI 可观测数据，门户「运营分析中心」直接通过 API + ECharts 展示真实实时监控，不强依赖额外部署 Grafana 耗尽磁盘 |
| **端口占用盘点** | 已占用：`22`, `80`, `443`, `3306`, `5432`, `5433`, `6379`, `6380`, `8080`, `8088`, `8090`, `8091`, `8443` | Phase 3 新分配零冲突端口：`eaop-console` → **`8092`**；`eaop-ai-api` → **`127.0.0.1:8095`**（仅内网，禁止公网直连） |

---

## 二、不可变更的三层产品总体架构

EAOP 严格遵守 **“门户负责统一体验，公共平台负责共享技术能力，业务系统负责具体业务闭环”** 的三层架构红线：

```mermaid
flowchart TB
    subgraph L1["第一层：集团统一门户（EAOP Console — apps/eaop-console/ · 端口 8092）"]
        direction LR
        C_DASH["集团运营驾驶舱<br/>ECharts 科技感大屏"]
        C_APPS["业务系统中心<br/>ReconcileX(已上线)<br/>4大规划系统(PLANNED)"]
        C_AI["AI 平台 / Agent 工作空间<br/>多 Agent 可视化监控"]
        C_KNOW["企业知识库 / 数据资产<br/>工作流 / 运营分析 / 通知"]
        C_GW["Nginx 统一门户网关<br/>/iam-api -> IAM · /ai-api -> AI Platform<br/>/rx-api -> ReconcileX · /metrics 403"]
    end

    subgraph L2["第二层：集团共享技术平台（Enterprise Shared Platform）"]
        direction TB
        subgraph IAM_BOX["IAM 身份权限中枢（platform/iam/ · 已实现 · 127.0.0.1:8090）"]
            IAM_SVC["统一认证 RS256/JWKS · 三级租户 · 组织树 · RBAC/SoD · 人员审批 · Append-Only 审计"]
        end

        subgraph AI_BOX["AI 共享技术平台（ai/ · Phase 3 模块化单体 · 127.0.0.1:8095）"]
            AI_MG["model-gateway<br/>多厂商适配/路由/限流/计费"]
            AI_AG["agent-engine & orchestration<br/>LangGraph 状态机/检查点/多 Agent/HITL"]
            AI_RAG["knowledge-base & rag-engine<br/>解析/切分/BM25+向量/RRF/溯源"]
            AI_MEM["memory & tool-registry<br/>5 层记忆隔离 · Function Calling / MCP"]
            AI_OBS["observability<br/>Token/成本/延迟/Trace/Prometheus"]
        end

        subgraph WF_DATA["Workflow & Data 平台层（platform/workflow · data/ · 演进底座）"]
            WF_SVC["统一审批事件桥接 · 任务中心 · 统一通知（Phase 3 轻量落地）"]
            DATA_SVC["数据资产目录（聚合真实数据源与元数据 · 治理/血缘规划演进）"]
        end
    end

    subgraph L3["第三层：集团独立业务应用（Business Applications — apps/）"]
        direction LR
        APP_RX["ReconcileX 跨系统对账平台<br/>【已实现 · V1.2.1 · AUTH_MODE=hybrid · 端口 8088】"]
        APP_SCM["SupplyChainX 供应链智能<br/>【PLANNED】"]
        APP_IND["IndustrialX 工业智能运维<br/>【PLANNED】"]
        APP_FIN["FinanceX 金融风控<br/>【PLANNED】"]
        APP_AST["AssetX 企业资产管理<br/>【PLANNED】"]
    end

    subgraph INFRA["共享基础设施底座（复用零重复部署）"]
        PG["PostgreSQL 16 (eaop-iam-postgres)<br/>库1: eaop_iam · 库2: eaop_ai（独立角色 FORCE RLS）"]
        RD["Redis 7 (eaop-iam-redis)<br/>DB0: IAM 吊销 · DB1: AI 限流/队列/记忆缓存"]
        VEC["可插拔向量后端<br/>默认 PG16 Hybrid · 可选 Milvus 2.6.25"]
    end

    L1 --> C_GW
    C_GW --> IAM_SVC
    C_GW --> AI_BOX
    C_GW -. 只读聚合 .-> APP_RX
    AI_BOX -->|shared/iam_sdk 验签与工具鉴权| IAM_SVC
    APP_RX -->|shared/iam_sdk Hybrid| IAM_SVC
    APP_RX -. 可选统一大模型网关 .-> AI_MG
    APP_SCM & APP_IND & APP_FIN & APP_AST -. 未来统一接入 .-> L2
    IAM_SVC --> PG & RD
    AI_BOX --> PG & RD & VEC
```

### 三层架构职责红线（禁止越界）
1. **第一层（`apps/eaop-console/`）严禁承载领域核心业务代码**：门户只做统一导航、集团级运营驾驶舱聚合、AI 控制台与单点跳转；不把 ReconcileX 对账逻辑或未来 ERP/SCM 业务表单搬进门户。
2. **第二层（`platform/`、`ai/`、`data/`）严禁重复建设与过度拆服务**：
   - 公共能力全集团仅维护一套标准服务；
   - **模块化单体优先**：`ai/` 下的 7 个子目录（`model-gateway`、`agent-engine`、`orchestration`、`knowledge-base`、`rag-engine`、`memory`、`tool-registry`、`observability`）均作为清晰边界的 Python 领域模块组织在统一 FastAPI 运行时（`eaop-ai-api`）+ 独立后台 Worker（`eaop-ai-worker`）内，避免拆成 8 个空壳微服务造成运维复杂度与内存爆炸；当单模块吞吐成为瓶颈时可按领域包无损拆出。
3. **第三层（`apps/*`）保持独立自治与诚实状态**：
   - ReconcileX 继续独立部署在 `8088` 与独立数据库 `reconcilex-postgres`，通过 `AUTH_MODE=hybrid` 共享集团 IAM；
   - `SupplyChainX`、`IndustrialX`、`FinanceX`、`AssetX` 在架构和门户中统一明确标注 **`PLANNED`（规划中）**，严禁伪装为已上线系统。

---

## 三、目录结构规划（Monorepo 增量演进）

```text
Enterprise-AI-Operations-Platform/
├── apps/
│   ├── eaop-console/                  # 【Phase 3 M2 新建】集团统一运营门户（Vue3+TS+ECharts+Tailwind）
│   │   ├── src/
│   │   │   ├── styles/tokens.css      # Futuristic Enterprise Intelligence Center Design System
│   │   │   ├── components/            # GlassCard、TechGridBg、StatusPulse、EChartCanvas、NodeGraphMonitor
│   │   │   ├── layouts/ConsoleLayout.vue
│   │   │   ├── api/                   # iam.ts / ai.ts / console.ts / client.ts (Single-Flight Refresh)
│   │   │   ├── stores/                # auth.ts / console.ts
│   │   │   ├── router/index.ts
│   │   │   └── views/                 # 12 大功能模块页面 + 登录页
│   │   ├── Dockerfile / nginx.conf / docker-compose.yml
│   ├── iam-admin/                     # 【已实现 · 保留不变】IAM 治理后台（8091）
│   └── reconcilex/                    # 【已实现 · 保留不变】业财对账应用（8088）
├── platform/
│   ├── iam/                           # 【已实现 · 仅增量补充 eaop_ai / eaop_console 权限目录】
│   ├── workflow/                      # 【Phase 3】统一任务/审批桥接契约与轻量引擎
│   ├── approval/                      # 【Phase 3】高风险 AI 动作人工审批抽象
│   └── notification/                  # 【Phase 3】集团统一通知聚合
├── ai/                                # 【Phase 3 M3–M7 核心建设】集团统一 AI 技术平台（模块化单体）
│   ├── runtime/                       # 统一 FastAPI 主入口、Alembic 迁移、PG16 RLS 底座、Celery Worker、Docker Compose
│   │   ├── app/main.py
│   │   ├── app/core/                  # config.py / db.py / rls.py / crypto.py / iam_auth.py / celery_app.py
│   │   ├── alembic/                   # eaop_ai 独立数据库迁移（全表 FORCE RLS + Append-Only）
│   │   ├── Dockerfile / docker-compose.yml / requirements.txt
│   ├── model-gateway/                 # M3: 多厂商模型适配、路由、MultiFernet 密钥、限流、降级、计费
│   ├── agent-engine/                  # M4: Agent 注册表、LangGraph 引擎、持久化检查点、超时/取消、审计
│   ├── orchestration/                 # M5: Supervisor / Planner-Executor / ReAct / HITL 审批门控
│   ├── knowledge-base/                # M6: 知识库管理、文档解析、Chunk 管理、权限控制
│   ├── rag-engine/                    # M6: Embedding、BM25、向量检索、RRF、Reranker、引用溯源
│   ├── memory/                        # M6: 5 层企业记忆模型、租户/用户过滤、TTL 清理、PII 脱敏
│   ├── tool-registry/                 # M6: Function Calling、MCP 协议客户端、企业 REST 工具、IAM 二次鉴权
│   └── observability/                 # M7: 模型/Agent/工具/Token/成本/延迟聚合与 Prometheus /metrics
├── data/                              # 集团数据平台（Phase 3 通过只读联邦适配器呈现 ReconcileX 真实数据源/连接器，治理/血缘规划演进）
├── shared/
│   ├── iam_sdk/                       # 【已实现】零信任 RS256 验签 SDK（eaop-ai-api 直接复用）
│   └── contracts/                     # Phase 3 补充：跨模块标准响应信封、Trace ID、AI 调用契约
└── docs/
    ├── ai/                            # 【Phase 3 M1 输出的 6 篇架构规范文档】
    └── audit/                         # 【Phase 3 M8 输出验收报告】
```

---

## 四、统一服务依赖、API 边界与数据流

### 4.1 API 网关路由契约（`apps/eaop-console/nginx.conf`）
| 网关前缀 | 上游内部目标 | 安全策略 |
| :--- | :--- | :--- |
| `/` | `eaop-console` 静态 SPA | `X-Frame-Options: DENY`、`nosniff`、`try_files` |
| `/iam-api/` | `http://eaop-iam-api:8090/` | 复用 IAM 登录/切换/组织/租户/审批接口；显式拦截 `/metrics` & `/api/v1/internal/` 返回 `403` |
| `/ai-api/` | `http://eaop-ai-api:8095/` | 接入 Model Gateway、Agent、Orchestration、KB/RAG、Memory、Tool、Observability；显式拦截 `/metrics` & `/api/v1/internal/` 返回 `403` |
| `/rx-api/`（只读桥接） | `http://reconcilex-api:8000/`（可选同网或仅跳转 `8088`） | 默认门户直接提供 `ReconcileX` 单点跳转与基于 IAM 租户授权的健康/汇总查询，不破坏 ReconcileX 网络隔离 |

### 4.2 统一 AI 平台核心 API 前缀（`eaop-ai-api:8095`）
| 领域模块 | REST / SSE 路由前缀 | 核心能力 |
| :--- | :--- | :--- |
| **Model Gateway** | `/api/v1/ai/providers`, `/api/v1/ai/models`, `/api/v1/ai/routing-policies`, `/api/v1/ai/chat/completions` | 供应商/模型注册、加密 API Key、健康检查、OpenAI 兼容推理入口、路由/重试/降级 |
| **Agent Engine** | `/api/v1/ai/agents`, `/api/v1/ai/runs`, `/api/v1/ai/runs/{id}/stream` (SSE), `/api/v1/ai/runs/{id}/cancel` | Agent CRUD、异步/同步运行、LangGraph 节点级状态流、检查点恢复、取消 |
| **Orchestration** | `/api/v1/ai/workflows`, `/api/v1/ai/runs/{id}/graph`, `/api/v1/ai/approvals` | Supervisor/Planner-Executor/ReAct 拓扑执行图快照、HITL 人工审批同意/驳回 |
| **Knowledge Base & RAG** | `/api/v1/ai/knowledge-bases`, `/api/v1/ai/knowledge-bases/{id}/documents`, `/api/v1/ai/rag/query` | 文档上传/异步解析切分、BM25+向量混合检索、RRF 重排、引用溯源测试 |
| **Memory** | `/api/v1/ai/memories`, `/api/v1/ai/memories/cleanup` | 5 层记忆查询、租户/用户隔离检索、TTL 过期清理、敏感信息脱敏 |
| **Tool Registry** | `/api/v1/ai/tools`, `/api/v1/ai/tools/{id}/invoke`, `/api/v1/ai/mcp-servers` | Function Calling / REST / MCP 工具注册、Schema 校验、租户授权与 IAM 二次校验 |
| **Observability** | `/api/v1/ai/observability/overview`, `/trends`, `/costs`, `/traces`, `/health` | 按集团/租户/应用/Agent/模型多维统计 Token、Decimal 成本、P95 延迟与成功率 |
| **Console Aggregation** | `/api/v1/console/overview`, `/api/v1/console/applications`, `/api/v1/console/data-assets`, `/api/v1/console/notifications` | 集团门户驾驶舱真实数据聚合（无伪造数据，明确区分已上线与 `PLANNED`） |

### 4.3 数据库与 Redis 复用隔离策略
- **PostgreSQL 16 隔离**：在现有 `eaop-iam-postgres` 实例内新建独立逻辑库 `eaop_ai`，配备独立非超管账号：
  - `eaop_ai_owner`（仅 Alembic 迁移建表使用，`NOSUPERUSER NOBYPASSRLS`）
  - `eaop_ai_app`（运行期读写账号，`NOSUPERUSER NOBYPASSRLS`，强制受全部 `ai_*` 表 `FORCE RLS` 约束）
  - 零影响 `eaop_iam` 库与 `reconcilex` 库。
- **Redis 7 隔离**：复用 `eaop-iam-redis` 独立逻辑库 `DB 1`（IAM 占用 `DB 0`），用于模型限流滑动窗口、Celery Broker/Result（`q_ai_ingest` / `q_ai_agent`）、短期会话记忆缓存与取消信号。

---

## 五、技术选型基线（零冗余依赖）

| 层次 | 选型 | 选型依据 |
| :--- | :--- | :--- |
| **门户前端** | Vue 3.5 + TypeScript 5.7 + Vite 6 + Element Plus 2.9 + Pinia 2.3 + Vue Router 4.5 + Axios 1.7 + **ECharts 5** + **@vueuse/core** + **Tailwind CSS 3** | 100% 沿用 `apps/iam-admin` 验证栈，仅精准增补 ECharts（科技感驾驶舱与拓扑图表）、VueUse（轻量交互/响应式）、Tailwind CSS（原子化暗色科技布局），避免引入重型低代码或 WebGL 臃肿框架 |
| **AI 平台后端** | Python 3.12 + FastAPI + Pydantic v2 + SQLAlchemy 2.0 (Async) + Alembic + **LangGraph** + **httpx** + **cryptography (MultiFernet)** + **Celery 5** | 与 `platform/iam` 和 `apps/reconcilex` 保持完全一致的工程规范，直接复用 `python:3.12-slim-bookworm` 镜像与 `shared/iam_sdk` |
| **检索与文档解析** | `pypdf` / `python-docx` / `openpyxl` / Markdown 解析 + BM25（`rank-bm25` / PG16 `tsvector`）+ 可插拔 Embedding（OpenAI/BGE/Deterministic Hash-Fallback 测试模式）+ 可插拔 VectorStore（PG16 Hybrid 默认 + `pymilvus` 适配） | 兼顾离线/无 GPU 环境稳定运行与生产级 Milvus + BGE 平滑切换 |
| **金额与成本计算** | 严格 Python `Decimal(18, 6)`（银行家舍入 `ROUND_HALF_EVEN`） | 杜绝浮点误差污染 AI 成本账单 |

---

## 六、Phase 3 分阶段实施计划与分支路线（M1–M8）

严格遵循 **先评审后编码、一阶段一验证一汇报** 的工程纪律：

| 里程碑 | 分支 | 核心交付物 | 退出验收标准 |
| :---: | :--- | :--- | :--- |
| **M1（当前）** | `main`（只读设计） | 6 篇 `docs/ai/*.md` 架构设计文档 + 虚拟机只读盘点报告 | 人工评审确认三层架构、门户设计规范、AI 模块边界与 VM 磁盘策略 |
| **M2** | `feature/eaop-console` | `apps/eaop-console/` 科技感 Design System + 12 大页面 + IAM 登录/切换/权限联调 + Nginx/Docker 配置 | `vue-tsc` 0 错误、`vite build` 通过、IAM 实机登录与 12 页面实机可运行（零伪造数据） |
| **M3** | `feature/model-gateway` | `ai/runtime` 底座（PG16 `eaop_ai` + FORCE RLS）+ `ai/model-gateway/`（多厂商适配、加密密钥、路由/限流/降级、Token 与 Decimal 成本计费）+ 对接门户「AI 智能平台」 | 单元测试 + 跨租户隔离测试 + 实机 API 联调全部 PASS |
| **M4** | `feature/agent-engine` | `ai/agent-engine/`（Agent 注册、LangGraph 运行引擎、PG 检查点、超时/取消、审计）+ 对接门户「Agent 工作空间」 | Agent 全生命周期 + 断点恢复 + 取消 + 审计测试 PASS |
| **M5** | `feature/multi-agent` | `ai/orchestration/`（Supervisor / Planner-Executor / ReAct / HITL 人工审批门控）+ 门户「多 Agent 可视化监控」实时拓扑与检查点追踪 | 3 种编排模式 + HITL 挂起与异人审批恢复 + 门户可视化图谱联动 PASS |
| **M6** | `feature/rag-memory` | `ai/knowledge-base/` + `ai/rag-engine/` + `ai/memory/` + `ai/tool-registry/`（Function Calling / MCP / REST + IAM 二次鉴权）+ 对接门户知识库/数据资产/工作流页 | 混合检索 RRF 溯源 + 5 层记忆隔离/TTL + 工具越权 403 拦截测试 PASS |
| **M7** | `feature/rag-memory` / `develop` | `ai/observability/` 统一成本/Token/延迟/异常指标 + `/metrics` + 对接门户「集团运营驾驶舱」与「运营分析中心」实时 ECharts | 真实 API 驱动全部图表 + 零敏感日志泄露审计 PASS |
| **M8** | `develop` → `main` | 独立容器部署至 VM（`8092` / `127.0.0.1:8095`）、全量自动化与浏览器 E2E 回归、输出 `EAOP-PHASE3-ACCEPTANCE.md` & `EAOP-CONSOLE-ACCEPTANCE.md`、安全推送 GitHub | 全部实机验收 PASS，无 `--force`，`local main == origin/main`，ReconcileX/IAM 零退化 |
