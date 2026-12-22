# EAOP 集团级总体架构设计（Overall Architecture）

> **文档状态说明**：本文档严格区分 **已实现（Implemented）**、**正在建设（In Progress）** 与 **未来规划（Planned）** 三类能力边界。当前 EAOP 集团级平台中，仅 **ReconcileX（`apps/reconcilex/`）** 为已完成开发并经过生产级联调验收的正式业务子系统；其余集团公共底座模块与业务线均处于架构规划与演进路线中，不虚构实现状态。

---

## 1. 平台定位与顶层愿景

**Enterprise AI Operations Platform（EAOP）** 是面向集团级多业务线的企业智能运营平台，目标是构建：

- **统一企业基础能力层（`platform/`）**：身份认证、权限、多租户、组织、工作流、分级审批与不可篡改审计；
- **统一 AI 平台能力层（`ai/`）**：可控 Agent 运行时、多 Agent 编排、统一模型网关、企业知识库、记忆架构与 RAG 检索引擎；
- **统一数据平台层（`data/`）**：自动化数据接入与交换、数据治理、质量校验、血缘追踪与元数据管理；
- **多业务应用矩阵（`apps/`）**：以 **ReconcileX** 为首个落地标杆，逐步扩展至供应链智能、工业智能、金融风控与企业资产管理。

---

## 2. 集团级分层总体架构图

```mermaid
flowchart TB
    subgraph L1["接入与展现层（Web / API Gateway）"]
        UI["集团门户 / 业务工作台<br/>ReconcileX Vue3+TS 【已实现】 · 集团统一门户 【未来规划】"]
        GW["Nginx / API Gateway<br/>TLS · 路由隔离 · /metrics 外网阻断 【已实现于 ReconcileX】"]
    end

    subgraph L2["业务应用层（apps/）"]
        RX["ReconcileX 业财智能对账平台<br/>V1.2.1 【已实现】"]
        SCM["供应链智能平台 【未来规划】"]
        IND["工业智能平台 【未来规划】"]
        FIN["金融风控平台 【未来规划】"]
        EAM["企业资产管理平台 【未来规划】"]
    end

    subgraph L3["集团共享能力层（platform/ · ai/ · data/）"]
        PLAT["企业基础能力 platform/<br/>Auth · RBAC · Tenant · Org · Workflow · Approval · Audit<br/>（ReconcileX 内已独立闭环；集团抽离中 【未来规划】）"]
        AI["统一 AI 平台 ai/<br/>Agent Engine · Orchestration · Model Gateway · KB · Memory · RAG<br/>（ReconcileX 含 LangGraph 只读归因雏形；集团化 【未来规划】）"]
        DATA["统一数据平台 data/<br/>Integration · Governance · Quality · Lineage · Metadata<br/>（ReconcileX 含 SFTP/API/Webhook/ZSTD 雏形；集团化 【未来规划】）"]
    end

    subgraph L4["基础设施与运行时层（infrastructure/）"]
        PG["PostgreSQL 16<br/>FORCE RLS · Append-Only 触发器 【已实现】"]
        RD["Redis 7 + Celery 4 队列<br/>限流 · 令牌吊销 · 异步编排 【已实现】"]
        DK["DuckDB + ZSTD Parquet<br/>确定性引擎 · 冷热分层归档 【已实现】"]
        OBS["Prometheus / 监控日志<br/>/metrics 指标采集 【已实现】 · 集团观测大盘 【未来规划】"]
    end

    UI --> GW
    GW --> RX
    GW -.-> SCM
    GW -.-> IND
    GW -.-> FIN
    GW -.-> EAM

    RX --> PG
    RX --> RD
    RX --> DK
    RX --> OBS

    RX -. 能力沉淀抽象 .-> PLAT
    RX -. 能力沉淀抽象 .-> AI
    RX -. 能力沉淀抽象 .-> DATA

    SCM -.-> PLAT
    SCM -.-> AI
    SCM -.-> DATA
    IND -.-> PLAT
    FIN -.-> PLAT
    EAM -.-> PLAT
```

---

## 3. 核心架构原则（集团级工程红线）

1. **确定性计算与 AI 推理硬隔离**：涉及金额核算、清分对账、库存扣减、资产折旧等关键计算必须由确定性引擎（SQL / DuckDB / Python `Decimal` 银行家舍入）执行，**严禁将大语言模型作为计算引擎**。
2. **人机权责硬边界（Human-in-the-Loop）**：AI Agent 仅拥有只读取证与草案生成权限；所有写账、调账、外呼履约等敏感操作必须经人工分级审批与职责分离（SoD）授权。
3. **纵深多租户隔离**：应用层租户上下文 + 数据库级 `FORCE ROW LEVEL SECURITY` + 缓存键租户前缀 + 存储路径租户分桶四重防御。
4. **演进式沉淀（Strangler & Extract）**：先以 `apps/reconcilex/` 保持业务独立稳定运行，再将已验证的 Auth/RBAC/Approval/Audit、LangGraph Guardrail、SFTP/Webhook 连接器与 ZSTD 冷归档能力逐步抽离至 `platform/`、`ai/`、`data/` 与 `shared/`，避免“空中楼阁式”过早抽象。

---

## 4. 能力成熟度总览表

| 架构域 | 对应目录 | 当前状态 | 说明 |
| :--- | :--- | :--- | :--- |
| 跨系统业财对账平台（ReconcileX V1.2.1 + 双轨 IAM） | `apps/reconcilex/` | **已实现** | 完整前后端、PG16 FORCE RLS、DuckDB 对账引擎、跨期挂账、LangGraph 只读归因、分级审批、自动化连接器、ZSTD 冷归档、双轨 `AUTH_MODE=local/hybrid/iam` 接入 |
| 集团统一身份认证与权限中心（EAOP IAM） | `platform/iam/`、`shared/iam_sdk/` | **已实现（Phase 2）** | 模块化单体聚合 Auth/RBAC/Tenant/Org/Audit：RS256 JWKS 轮换、Refresh 重放熔断、集团总部无感切换与子公司绝对隔离、集团↔子公司人员调动审批流、11 表 PG16 FORCE RLS + 2 Append-Only 触发器 |
| 集团工作流与跨应用审批底座 | `platform/workflow/`、`platform/approval/` | **未来规划** | 后续演进抽离通用审批与长周期工作流引擎 |
| 集团统一 AI 平台 | `ai/*` | **未来规划** | 统一 Model Gateway（多模型路由/限流/计费）、企业知识库、RAG 引擎、Agent 编排与长期记忆 |
| 集团统一数据平台 | `data/*` | **未来规划** | 跨应用数据交换总线、统一元数据目录、数据质量规则库与字段级血缘图谱 |
| 集团公共运维与可观测基建 | `infrastructure/*` | **未来规划** | 统一 Docker/K8s 部署基线、Grafana+Prometheus 大盘、集中日志（Loki/ELK）与 Flower/告警联动 |
| 集团共享契约与公共库 | `shared/*` | **未来规划** | 跨应用统一事件契约（CloudEvents/Protobuf）、通用 Decimal/UUIDv7 Schema 与多语言 SDK |
| 其他集团业务子系统 | `apps/*`（除 `reconcilex`） | **未来规划** | 供应链智能、工业智能、金融风控、企业资产管理 |
