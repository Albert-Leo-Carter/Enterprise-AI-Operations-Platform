# ReconcileX 产品需求文档（PRD）与技术架构设计方案

> [!IMPORTANT]
> **项目定位**：ReconcileX —— AI 驱动的跨系统数据对账与异常处理平台  
> **核心场景**：电商订单系统（OMS） ↔ 支付系统（Payment） ↔ ERP 系统三方数据核对与异常闭环  
> **文档状态**：已审核定稿（Approved）—— 已确认采用银行家舍入（`ROUND_HALF_EVEN`）、V1.0 同步支持 `Payment ↔ ERP` 独立核对、AI 层先开发后接入真实 LLM、审批阈值 `10,000 / 50,000` 元，项目根目录：`E:\ReconcileX`。

---

## 核心设计铁律（Architecture Invariants）

在整个 ReconcileX 架构中，以下 6 条原则为不可突破的工程与合规底线：

1. **计算与推理严格分离**：严禁把 AI / LLM 当作对账计算引擎。所有数据清洗、汇总、匹配与差异计算 100% 由确定性引擎（DuckDB SQL + Python `Decimal` + Pandas 结构化预处理）完成；AI 仅负责异常根因分析、证据链归集与处置建议生成。
2. **金融级数值精度**：全链路金额计算严禁使用 `float` / `DOUBLE`。PostgreSQL 统一 `NUMERIC(18, 4)`，DuckDB 统一 `DECIMAL(18, 4)`，Python 统一 `decimal.Decimal`，REST API JSON 统一以字符串（如 `"1299.5000"`）传输。
3. **人机权限硬边界**：AI 仅拥有只读取证与“生成建议草案”权限；任何调账、挂账、强制核销、补单触发等敏感操作均须经人工分级审批授权（大额/高危动作强制双人复核）。
4. **全场景差异与复杂匹配**：完整覆盖数据重复、缺失（单边账）、金额差异、状态差异、跨期差异，并原生支持 `1:1`、`1:N`、`N:1` 匹配模型。
5. **幂等与断点可恢复**：重复导入拦截、对账任务防重与阶段级 Checkpoint 断点恢复，确保 Worker 故障重启不丢账、不重账。
6. **纵深多租户隔离**：应用层 JWT 租户绑定 + PostgreSQL 行级安全策略（RLS） + Redis Key 租户前缀 + DuckDB 单任务临时沙箱隔离 + AI 检索与记忆租户隔离。

---

## 1. 完整 PRD（产品需求文档）

### 1.1 项目背景与业务痛点

在中大型电商与零售企业的日常运营中，一笔交易往往横跨**电商订单系统（OMS/商城）**、**支付渠道系统（微信/支付宝/银联/聚合支付）**与**ERP 系统（财务/仓储/供应链）**。由于网络超时、异步回调丢失、人工改价、部分退款、拆单发货、合单支付、清结算周期差（T+1）等原因，三方账目长期存在以下痛点：

- **人工核对低效易错**：财务依赖导出多份数十万行 Excel 手工 VLOOKUP，耗时数小时至数天，且难以处理 `1:N` 拆单与 `N:1` 合单场景。
- **异常定位成本极高**：发现差异后，需跨 3 个系统翻查订单日志、退款流水与出库单才能判断原因，80% 的时间消耗在“找原因”而非“做决策”。
- **合规与资金风险大**：缺乏标准化审批流与完整审计链，随意手工调账易引发资金漏损与内控审计不通过。
- **闭环缺失**：异常线下微信沟通处理后，缺乏系统化的“重新复核”机制，导致月底关账仍出现历史遗留坏账。

### 1.2 核心业务场景

| 业务对账链路 | 核对核心内容 | 典型复杂场景 |
| :--- | :--- | :--- |
| **订单系统 ↔ 支付系统** | 实收金额完整性、支付状态一致性、手续费与净额、退款冲抵 | 购物车合单支付（N 订单 : 1 支付单）、组合/分期/部分退款（1 订单 : N 支付/退款流水）、跨零点支付（T+1 跨期） |
| **订单系统 ↔ ERP 系统** | 订单履约完整性、发货/退货状态一致性、商品应收金额核对 | 1 订单拆分为多仓多张出库单（1:N）、批量合并推单/开票（N:1）、已支付漏推 ERP、已取消未拦截发货 |
| **支付系统 ↔ ERP 系统** | 资金实际入账与财务应收/实收凭证核销（三方闭环校验） | 渠道批量结算入账（N 笔支付 : 1 笔银行/ERP 收款单）、手续费差额归集 |

### 1.3 目标用户画像

- **财务对账专员（Operator）**：每日执行数据导入、运行对账任务、查看异常列表、调用 AI 辅助排查、发起处置申请与复核。
- **财务主管 / 财务总监（Approver）**：审核异常处置方案，对大额调账、强制核销等高风险操作进行分级审批或双人复核。
- **业务运营 / 客服（Ops Viewer）**：受限查看与自身业务相关的履约异常（如漏推单、重复发货），补充业务说明与凭证。
- **租户管理员（Tenant Admin）**：配置数据源、字段映射模板、对账规则、审批阈值、租户内成员与角色。
- **审计员（Auditor）**：全局只读访问对账结果、差异处置证据与不可篡改审计日志，用于内控与外部审计。

### 1.4 功能需求清单（区分 V1.0 与后续扩展，注明业务价值）

| 模块 | 功能点 | 版本划分 | 实际业务价值 |
| :--- | :--- | :--- | :--- |
| **多租户与安全** | 租户管理、RBAC 角色权限、PostgreSQL RLS 数据隔离、操作审计日志 | **V1.0 必须实现** | 保障不同企业/子公司财务数据绝对隔离，满足企业级安全合规与财务内控审计要求 |
| **数据源管理** | 定义订单/支付/ERP 数据源，支持 CSV / Excel / JSON 批量文件导入及批次追踪 | **V1.0 必须实现** | 零开发成本快速接入异构系统账单，当天即可替代手工 Excel 对账 |
| **数据源管理** | API / Webhook 实时接入、SFTP 定时拉取、主流 ERP/支付渠道原生连接器 | 后续扩展（V1.1+） | 消除人工导出上传动作，实现每日凌晨无人值守自动取数与对账 |
| **数据标准化** | 可视化字段映射模板、金额 Decimal 清洗、时区归属归一化、状态字典映射、映射预览 | **V1.0 必须实现** | 统一各系统异构字段与状态口径，避免因口径不一致产生大量假阳性差异 |
| **去重与幂等** | 文件级 SHA-256 重复导入拦截、行级业务去重检测与重复异常留痕 | **V1.0 必须实现** | 防止误重复上传账单导致虚增流水或误判差异，保证原始账务可追溯 |
| **对账规则引擎** | 配置两两/三方对账关系、容差阈值（如手续费 ±0.01）、时间窗口、1:1 / 1:N / N:1 规则 | **V1.0 必须实现** | 将财务经验沉淀为可复用、确定性的机器规则，覆盖电商拆合单真实业务形态 |
| **对账规则引擎** | 多币种实时汇率换算、自然语言辅助生成规则草案 | 后续扩展（V1.2+） | 支撑跨境电商多币种核对，进一步降低复杂规则配置门槛 |
| **确定性对账引擎** | DuckDB + Pandas 自动化执行、差异分类（缺失/重复/金额差/状态差/跨期）、三方联合视图、断点恢复 | **V1.0 必须实现** | 分钟级完成百万级账单精确核对，资金计算零误差，异常分类清晰准确 |
| **AI 归因分析** | LangGraph 多步只读取证、根因分类、证据链引用、置信度评分、标准化处置建议生成 | **V1.0 必须实现** | 将单条异常人工排查时间从 15~30 分钟压缩至 30 秒内，显著降低财务人力成本 |
| **AI 归因分析** | 租户专属 RAG 历史案例库自动学习、同类异常批量归因聚类 | 后续扩展（V1.1+） | 随着历史数据沉淀持续提升归因准确率，一键批量处理系统性故障引发的成百上千条异常 |
| **审批与异常处理** | 异常处置单发起、基于金额与操作类型的分级审批、高危动作双人复核、状态机留痕 | **V1.0 必须实现** | 严格落实“AI 提建议、人工做授权”的资金内控机制，杜绝越权调账与操作风险 |
| **审批与异常处理** | 外部通知集成（企微/钉钉/邮件审批卡片）、自动调用 ERP/财务接口执行补单或生成凭证 | 后续扩展（V1.1+） | 打通线上审批与下游系统自动回写，实现异常处理端到端自动化 |
| **重新复核与报表** | 异常处置后一键触发增量重新复核（Re-verification）、对账汇总报表与差异明细导出 | **V1.0 必须实现** | 形成“发现→分析→审批→处置→复核验证”完整闭环，确保账实相符后安全关账 |
| **跨期滚存管理** | 跨期未达账项（T+1 挂账）自动结转至下一周期参与自动核销 | 后续扩展（V1.1+） | 解决跨月/跨日清结算挂账堆积问题，减少财务人工跟踪跨期账项负担 |

### 1.5 非功能性需求

- **计算精确性**：所有金额字段精确到小数点后 4 位（`NUMERIC(18, 4)`），对账汇总总额守恒（`匹配总额 + 异常差额 == 账单原始总额`）。
- **性能指标**：V1.0 单次对账支持单侧 50 万行（三方合计 150 万行）在 3 分钟内完成确定性核对；API P95 响应时间 < 300ms（非计算型接口）。
- **可用性与可靠性**：异步任务具备幂等重试与 Stage 级断点恢复，Worker 异常退出后可在 60 秒内由监控任务接管恢复。
- **合规与审计**：财务原始流水、匹配结果、审批记录与审计日志严禁物理删除；所有变更保留操作者、时间、前后快照与追踪 ID。

---

## 2. 用户角色与权限设计

### 2.1 租户与角色体系

系统采用 **多租户 + RBAC（基于角色的访问控制）+ ABAC（基于金额/操作风险属性的动态审批约束）** 混合模型。

| 角色标识 | 角色名称 | 职责定位 | 数据范围 |
| :--- | :--- | :--- | :--- |
| `PLATFORM_ADMIN` | 平台运维管理员 | 创建/停用租户、监控系统资源与任务队列 | 仅平台元数据，**严禁直接读取租户明文交易流水** |
| `TENANT_ADMIN` | 租户管理员 | 管理租户成员角色、配置数据源、映射模板、对账规则与审批阈值 | 本租户全部配置与业务数据（默认不含财务高额审批权，贯彻职责分离 SoD） |
| `RECON_OPERATOR` | 财务对账专员 | 导入账单、发起对账、触发 AI 归因分析、提交异常处置申请、发起重新复核 | 本租户内授权业务主体/店铺数据 |
| `FINANCE_APPROVER` | 财务审批人（主管） | 审批中低风险异常处置单（如金额差异 ≤ 阈值、标记跨期、普通调账） | 本租户内全部待审批单据与关联证据 |
| `SENIOR_APPROVER` | 高级审批人（财务总监） | 审批高风险/大额异常处置单，承担双人复核的第二审批节点 | 本租户内全部高风险单据与关联证据 |
| `OPS_VIEWER` | 业务运营 | 查看履约/订单类异常明细，补充业务说明或上传佐证附件 | 本租户内受限业务视图（脱敏敏感财务账户字段） |
| `AUDITOR` | 审计员 | 全局只读查看对账报告、异常处置链路、审批记录及系统审计日志 | 本租户全局只读（零写权限） |
| `SYSTEM_AI_AGENT` | AI 智能体虚拟主体 | 执行只读取证工具、写入归因分析报告与 `DRAFT` 状态建议草案 | 严格绑定单次任务所属 `tenant_id`，**硬编码禁止任何写账与审批权限** |

### 2.2 功能权限矩阵

| 权限编码 | 操作描述 | Tenant Admin | Operator | Approver | Senior Approver | Ops Viewer | Auditor | AI Agent |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `datasource:manage` | 配置数据源与字段映射 | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ |
| `import:execute` | 上传导入账单数据 | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| `rule:manage` | 配置对账规则与容差 | ✅ | ❌ | ✅ | ❌ | ❌ | ❌ | ❌ |
| `recon_job:run` | 发起/恢复对账与复核 | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |
| `exception:read` | 查看异常详情与三方流水 | ✅ | ✅ | ✅ | ✅ | 受限 | ✅ | 仅当前单 |
| `exception:ai_analyze` | 触发 AI 异常归因分析 | ✅ | ✅ | ✅ | ✅ | ❌ | ❌ | 执行主体 |
| `resolution:propose` | 创建/提交异常处置申请 | ❌ | ✅ | ✅ | ❌ | 仅补充备注 | ❌ | 仅草案 |
| `approval:approve_l1` | 一级审批（中低风险） | ❌ | ❌ | ✅ | ✅ | ❌ | ❌ | ❌ |
| `approval:approve_l2` | 二级审批（大额/高危） | ❌ | ❌ | ❌ | ✅ | ❌ | ❌ | ❌ |
| `audit_log:read` | 查看与导出审计日志 | ✅ | ❌ | ✅ | ✅ | ❌ | ✅ | ❌ |

### 2.3 敏感操作分级授权与职责分离（SoD）规则

1. **职责分离铁律**：异常处置单的**申请人（`proposer_id`）绝对不能担任该单据的任何一级审批人**，后端接口与数据库约束双重校验。
2. **风险分级审批矩阵**（阈值支持租户级自定义，以下为 V1.0 默认策略）：
   - **低风险（L1 单级审批）**：标记为“跨期挂账待下期核销”、标记“重复数据忽略（已确认原始单正常入账）”、金额差异 ≤ 10,000.00 元的容差/手续费核销 → 需 `FINANCE_APPROVER` 审批。
   - **中风险（L1 审批 + 必传凭证）**：金额差异在 10,000.01 ~ 50,000.00 元之间的手工调账、状态强制修正 → 需 `FINANCE_APPROVER` 审批且必须附带佐证说明。
   - **高风险（L1 + L2 双人复核）**：金额差异 > 50,000.00 元的调账、强制核销单边账、触发外部补单/退款指令 → 必须依次通过 `FINANCE_APPROVER` 与 `SENIOR_APPROVER` 两名不同人员审批。
3. **AI 权限硬限制**：AI 输出的任何处置建议在落库时状态强制为 `AI_SUGGESTED`，不可直接进入审批通过态，必须由具备 `resolution:propose` 权限的人类操作员审核确认（可修改参数）后正式提交审批流。

---

## 3. 核心业务流程

### 3.1 端到端对账与异常闭环主流程

```mermaid
flowchart TD
    A["1. 多数据源接入\n(OMS / Payment / ERP 文件或接口)"] --> B["2. 幂等校验与数据标准化\n(SHA-256防重 / 字段映射 / Decimal清洗)"]
    B --> C["3. 确定性对账引擎执行\n(DuckDB 1:1 / 1:N / N:1 匹配)"]
    C --> D{"是否存在差异或异常?"}
    D -- "完全匹配" --> J["9. 生成对账报告与关账归档"]
    D -- "存在异常" --> E["4. 异常分类入库\n(缺失/重复/金额差/状态差/跨期)"]
    E --> F["5. LangGraph AI 归因分析\n(只读取证 -> 根因定位 -> 处置建议草案)"]
    F --> G["6. 人类操作员审阅并提交处置单\n(采纳/修正 AI 建议)"]
    G --> H["7. 分级审批与双人复核\n(权限校验 + 职责分离检查)"]
    H -- "驳回" --> G
    H -- "审批通过" --> I["8. 执行确定性处置动作\n(调账/挂账/忽略/重新导入补充账单)"]
    I --> K["9. 触发增量重新复核\n(Re-verification 校验差异归零)"]
    K -- "复核不通过" --> E
    K -- "复核通过" --> J
```

### 3.2 关键子流程说明

#### 子流程 A：数据导入与重复导入防控
1. 用户选择数据源、业务日期范围与映射模板，上传账单文件。
2. 服务端流式计算文件 `SHA-256`，查询 `(tenant_id, data_source_id, file_sha256)`：
   - 若已存在成功批次：默认直接拦截并返回 `409 Conflict`（告知历史批次 ID）；仅当管理员显式指定 `import_mode=FORCE_REIMPORT` 时，作废旧批次（仅限未关联已关账对账任务）并创建新版本批次。
3. 异步解析阶段：逐行按映射模板清洗并生成行级去重指纹 `dedup_hash = SHA256(source_id + business_key + amount + biz_time + trans_type)`：
   - 同一批次或跨批次发现完全一致的 `dedup_hash`：标记 `duplicate_flag = EXACT_DUP` 并隔离，避免重复参与汇总计算，同时在批次摘要中明示。
   - 若 `business_key` 相同但金额或状态不同：不自动丢弃，标记 `duplicate_flag = KEY_CONFLICT`，交由对账引擎抛出 `DUPLICATE_DATA` 异常供核查。

#### 子流程 B：异常 AI 归因与人工审批交互时序

```mermaid
sequenceDiagram
    participant Op as 财务对账专员
    participant API as FastAPI 后端
    participant LG as LangGraph Worker
    participant DB as PostgreSQL/DuckDB
    participant App as 财务审批人

    Op->>API: 1. 触发异常 AI 归因 (exception_id)
    API->>LG: 2. 投递 ai_queue 任务
    LG->>DB: 3. 只读工具取证 (查三方明细/跨日流水/历史同类案例)
    DB-->>LG: 4. 返回脱敏确定性数据
    LG->>LG: 5. LLM 推理根因 + 生成建议 + 确定性安全护栏校验
    LG->>DB: 6. 持久化归因报告 & Checkpoint 挂起 (WAITING_HUMAN)
    LG-->>API: 7. 推送分析完成状态
    Op->>API: 8. 审阅 AI 证据链，确认或修改建议并提交处置单
    API->>DB: 9. 规则引擎判定审批级别 (L1 / L1+L2)，生成待办
    App->>API: 10. 审核证据与建议，执行批准 (校验 SoD)
    API->>DB: 11. 记录不可篡改审批记录与签名，更新处置单为 APPROVED
    API->>DB: 12. 执行确定性账务处置并触发 Re-verification 任务
```

#### 子流程 C：重新复核（Re-verification）闭环
- 异常处理并非“人工点了忽略或调账即结束”。系统在处置单审批通过并执行后，必须进入 `PENDING_REVERIFY` 状态。
- 重新复核任务由确定性引擎执行：
  - 若处置方式为**补充导入缺失数据 / 修正状态重新同步**：重新拉取关联业务键下的三方最新流水执行局部确定性重算，校验原差异金额归零且状态一致。
  - 若处置方式为**财务调账 / 手续费核销 / 跨期挂账**：校验 `原差异金额 + 审批通过的调账/挂账抵消金额 == Decimal("0.0000")`，且对应审批记录完整有效。
- 复核通过后，异常状态变更为 `CLOSED_VERIFIED`，并实时刷新对账任务的“净对账一致率”与“最终差异额”。

---

## 4. 系统整体架构

### 4.1 逻辑架构图

```mermaid
flowchart TB
    subgraph Client["前端层 (Vue3 + TypeScript + Pinia)"]
        UI["对账工作台 / 映射配置器 / 异常与AI分析视图 / 审批中心"]
    end

    subgraph Gateway["接入层"]
        NGX["Nginx (HTTPS / 路由分发 / 上传限流)"]
    end

    subgraph AppLayer["应用服务层 (FastAPI Async)"]
        AUTH["认证鉴权 & RBAC/SoD 中间件"]
        TENANT["多租户上下文拦截器 (SET LOCAL RLS)"]
        REST["RESTful API 服务 (导入/规则/任务/审批/审计)"]
    end

    subgraph AsyncLayer["异步计算与智能体层 (Celery + Redis)"]
        BROKER["Redis (Broker / 分布式锁 / 缓存)"]
        W_INGEST["Worker: q_ingest\n(Pandas/DuckDB 清洗与标准化)"]
        W_RECON["Worker: q_reconcile\n(DuckDB 确定性对账引擎)"]
        W_AI["Worker: q_ai_analysis\n(LangGraph 编排 + 只读工具 + 护栏)"]
        W_VERIFY["Worker: q_reverify\n(增量复核 + Watchdog 恢复)"]
    end

    subgraph Storage["存储与外部模型层"]
        PG["PostgreSQL 16\n(RLS多租户业务库 + LangGraph Checkpointer)"]
        OBJ["对象存储 / 共享卷\n(原始账单 + 标准化 Parquet)"]
        LLM["外部 / 私有 LLM Gateway"]
    end

    UI --> NGX --> AUTH --> TENANT --> REST
    REST --> PG
    REST --> BROKER
    REST --> OBJ
    BROKER --> W_INGEST & W_RECON & W_AI & W_VERIFY
    W_INGEST --> OBJ & PG
    W_RECON --> OBJ & PG
    W_VERIFY --> PG & OBJ
    W_AI --> PG & LLM
```

### 4.2 关键技术选型说明

| 组件 | 技术栈 | 核心职责与选型理由 |
| :--- | :--- | :--- |
| **前端** | Vue3 + TypeScript + Vite + Pinia | 强类型保障复杂财务表单与大表格渲染稳定性；支持字符串精度金额格式化组件与虚拟滚动 |
| **后端 API** | FastAPI + Pydantic v2 + SQLAlchemy 2.0 (Async) | 高性能异步 I/O，原生强 Schema 校验（强制 Decimal 序列化规范），自动生成 OpenAPI 契约 |
| **关系型主库** | PostgreSQL 16 | 支持 `NUMERIC(18,4)`、原生 RLS 多租户行级隔离、`JSONB` 存储原始负载与证据链，同时兼任 LangGraph Checkpointer |
| **计算引擎** | DuckDB + Pandas | Pandas 负责灵活读取 Excel/CSV 与复杂文本清洗；DuckDB 负责列式 Parquet 读取与百万级 `DECIMAL(18,4)` 向量化 Join/GroupBy 对账，性能远超纯 Python 循环，且无须引入重型 Spark 集群 |
| **异步调度** | Celery + Redis | 实现长耗时导入、对账、AI 调用与 Web 请求解耦；多队列隔离避免慢 LLM 调用阻塞核心对账任务 |
| **AI 编排** | LangGraph | 提供显式有向图状态机、原生持久化 Checkpointer 与 Human-in-the-Loop 中断机制，天然适配“AI 分析 + 人工审批”流程 |

### 4.3 多租户纵深隔离设计

| 隔离层级 | 实现机制 | 防护目标 |
| :--- | :--- | :--- |
| **身份与请求层** | JWT 签名中绑定 `tenant_id` 与 `user_id`；API 请求参数不信任客户端传入的 `tenant_id`，统一从服务端鉴权上下文提取 | 防止参数篡改导致的水平越权 |
| **PostgreSQL 数据层** | 全业务表强制包含 `tenant_id UUID NOT NULL`；开启 **Row-Level Security (RLS)**，所有会话通过连接池事务前置 `SET LOCAL app.current_tenant_id = '<uuid>'` | 即使业务代码或 ORM 漏写 `WHERE tenant_id = ?`，数据库内核层也彻底阻断跨租户读写 |
| **Redis 缓存/锁层** | 封装统一 Key Builder，强制格式 `rx:{tenant_id}:{domain}:{key}` | 杜绝不同租户缓存串数据或分布式锁冲突 |
| **DuckDB 与文件层** | 原始文件与 Parquet 按 `/data/{tenant_id}/{batch_id}/` 目录物理隔离；每个对账任务启动独立临时 DuckDB 实例（内存或专属临时目录），任务结束即销毁 | 杜绝分析引擎临时表与磁盘溢出文件跨租户泄露 |
| **LangGraph 与 AI 层** | `thread_id` 强制包含 `{tenant_id}:{exception_id}`；所有只读工具自动继承当前事务 `tenant_id`；相似历史案例检索严格过滤本租户 | 防止 Prompt 注入诱导 AI 跨租户检索账单或泄露他方业务规律 |

---

## 5. 数据库 ER 设计

```mermaid
erDiagram
    tenants ||--o{ users : "owns"
    tenants ||--o{ data_sources : "configures"
    tenants ||--o{ reconciliation_rules : "defines"
    tenants ||--o{ reconciliation_jobs : "executes"

    users ||--o{ user_roles : "assigned"
    roles ||--o{ user_roles : "maps"

    data_sources ||--o{ field_mapping_templates : "has"
    data_sources ||--o{ import_batches : "receives"
    field_mapping_templates ||--o{ import_batches : "parses_with"
    import_batches ||--o{ standardized_transactions : "produces"

    reconciliation_rules ||--o{ reconciliation_jobs : "governs"
    reconciliation_jobs ||--o{ reconciliation_matches : "generates"
    reconciliation_matches ||--o{ reconciliation_match_items : "contains"
    standardized_transactions ||--o{ reconciliation_match_items : "participates_in"

    reconciliation_jobs ||--o{ reconciliation_exceptions : "detects"
    reconciliation_matches |o--o{ reconciliation_exceptions : "links_when_diff"
    reconciliation_exceptions ||--o{ ai_analysis_runs : "analyzed_by"
    reconciliation_exceptions ||--o{ exception_resolutions : "resolved_by"
    exception_resolutions ||--o{ approval_records : "approved_by"
    reconciliation_jobs ||--o{ reverification_runs : "reverified_by"
    exception_resolutions ||--o{ reverification_runs : "verified_in"
```

### ER 核心建模亮点

- **`1:1` / `1:N` / `N:1` 统一抽象**：不采用在单表写死 `left_tx_id` / `right_tx_id` 的僵化外键，而是采用 `reconciliation_matches`（匹配组头表） + `reconciliation_match_items`（匹配明细子表，含 `side` 角色与 `allocated_amount` 分摊金额）的主子结构，原生平滑支撑 `1:1`、`1:N`、`N:1` 以及未来 `N:M` 匹配。
- **单边与双边异常统一承接**：`reconciliation_exceptions` 通过可选关联 `match_id`（金额差/状态差/多对一总额差）以及 `related_tx_ids JSONB`（单边缺失/重复数据），同时覆盖双边差异与单边缺失场景。
- **账务不可变原则**：`standardized_transactions`、`approval_records`、`audit_logs` 为只追加表（Append-only），任何修正均通过新批次或 `exception_resolutions` 调账冲正记录实现，满足财务可审计要求。

---

## 6. 数据库完整表结构

> **通用设计规范**：
> - 数据库引擎：PostgreSQL 16+，字符集 UTF-8，时间统一 `TIMESTAMPTZ`（UTC）。
> - 主键：推荐使用应用层生成的时间有序 `UUID`（UUIDv7），兼顾全局唯一与 B-Tree 索引局部性。
> - 金额字段：全局统一 `NUMERIC(18, 4)`，禁止 `FLOAT`/`REAL`/`DOUBLE PRECISION`。
> - 所有业务表均开启 PostgreSQL RLS 策略（见 6.2 节）。

### 6.1 核心表定义

#### 1. `tenants`（租户表）
| 字段名 | 类型 | 约束 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | 租户唯一标识 |
| `tenant_code` | `VARCHAR(64)` | `UNIQUE NOT NULL` | 租户编码（用于路由与日志） |
| `name` | `VARCHAR(128)` | `NOT NULL` | 企业/租户名称 |
| `status` | `VARCHAR(20)` | `NOT NULL DEFAULT 'ACTIVE'` | `ACTIVE` / `SUSPENDED` |
| `approval_policy` | `JSONB` | `NOT NULL DEFAULT '{}'` | 租户级审批金额阈值与双人复核配置 |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | 创建时间 |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | 更新时间 |

#### 2. `users`（用户表）
| 字段名 | 类型 | 约束 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | 用户 ID |
| `tenant_id` | `UUID` | `FK -> tenants.id, NOT NULL` | 所属租户 |
| `email` | `VARCHAR(255)` | `NOT NULL` | 登录邮箱 |
| `full_name` | `VARCHAR(100)` | `NOT NULL` | 姓名 |
| `password_hash` | `VARCHAR(255)` | `NOT NULL` | Argon2id 密码哈希 |
| `is_active` | `BOOLEAN` | `NOT NULL DEFAULT TRUE` | 是否启用 |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | 创建时间 |
| **索引** | `UNIQUE (tenant_id, email)` | | 租户内邮箱唯一 |

#### 3. `roles` & `user_roles`（角色与绑定表）
- `roles`: `id (UUID PK)`, `code (VARCHAR(50) UNIQUE NOT NULL)`, `name (VARCHAR(64))`, `permissions (JSONB NOT NULL)`
- `user_roles`: `id (UUID PK)`, `tenant_id (UUID NOT NULL)`, `user_id (UUID FK)`, `role_id (UUID FK)`, `scope_filter (JSONB)`（可选数据范围，如指定店铺列表）；唯一索引 `UNIQUE (tenant_id, user_id, role_id)`。

#### 4. `data_sources`（数据源配置表）
| 字段名 | 类型 | 约束 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | 数据源 ID |
| `tenant_id` | `UUID` | `NOT NULL` | 租户 ID |
| `code` | `VARCHAR(64)` | `NOT NULL` | 数据源编码（如 `OMS_TMALL`, `PAY_ALIPAY`, `ERP_KINGDEE`） |
| `name` | `VARCHAR(128)` | `NOT NULL` | 显示名称 |
| `system_type` | `VARCHAR(20)` | `NOT NULL` | `ORDER` / `PAYMENT` / `ERP` |
| `ingest_mode` | `VARCHAR(20)` | `NOT NULL DEFAULT 'FILE'` | `FILE`（V1.0）/ `API` / `SFTP`（后续扩展） |
| `timezone` | `VARCHAR(64)` | `NOT NULL DEFAULT 'Asia/Shanghai'` | 源系统默认时区 |
| `default_currency` | `CHAR(3)` | `NOT NULL DEFAULT 'CNY'` | 默认币种 |
| `connection_config_enc` | `TEXT` | `NULL` | 加密连接凭证（预留 V1.1） |
| `is_active` | `BOOLEAN` | `NOT NULL DEFAULT TRUE` | 是否启用 |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | 创建时间 |
| **索引** | `UNIQUE (tenant_id, code)` | | 租户内编码唯一 |

#### 5. `field_mapping_templates`（字段映射与标准化模板表）
| 字段名 | 类型 | 约束 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | 模板 ID |
| `tenant_id` | `UUID` | `NOT NULL` | 租户 ID |
| `data_source_id` | `UUID` | `FK -> data_sources.id, NOT NULL` | 关联数据源 |
| `name` | `VARCHAR(128)` | `NOT NULL` | 模板名称 |
| `version` | `INT` | `NOT NULL DEFAULT 1` | 版本号（历史批次绑定不可变快照） |
| `file_format` | `VARCHAR(20)` | `NOT NULL` | `CSV` / `XLSX` / `JSON` |
| `header_row_index` | `INT` | `NOT NULL DEFAULT 0` | 表头所在行号（跳过支付账单顶部汇总行） |
| `column_mappings` | `JSONB` | `NOT NULL` | 源列到标准字段的映射与转换表达式 |
| `status_mappings` | `JSONB` | `NOT NULL` | 源状态码到标准状态字典的映射 |
| `sign_rules` | `JSONB` | `NOT NULL DEFAULT '{}'` | 借贷方向/退款正负号标准化规则 |
| `is_active` | `BOOLEAN` | `NOT NULL DEFAULT TRUE` | 启用状态 |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | 创建时间 |

#### 6. `import_batches`（数据导入批次表）
| 字段名 | 类型 | 约束 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | 批次 ID |
| `tenant_id` | `UUID` | `NOT NULL` | 租户 ID |
| `data_source_id` | `UUID` | `FK -> data_sources.id, NOT NULL` | 数据源 ID |
| `mapping_template_id` | `UUID` | `FK -> field_mapping_templates.id` | 使用的映射模板 |
| `mapping_snapshot` | `JSONB` | `NOT NULL` | 导入时刻的映射规则不可变快照 |
| `business_date_start` | `DATE` | `NOT NULL` | 账单覆盖起始业务日 |
| `business_date_end` | `DATE` | `NOT NULL` | 账单覆盖结束业务日 |
| `file_name` | `VARCHAR(255)` | `NOT NULL` | 原始文件名 |
| `file_storage_path` | `VARCHAR(512)` | `NOT NULL` | 原始文件隔离路径 |
| `parquet_path` | `VARCHAR(512)` | `NULL` | 标准化后的 Parquet 文件路径（供 DuckDB 读取） |
| `file_sha256` | `CHAR(64)` | `NOT NULL` | 文件内容摘要（重复导入校验核心） |
| `idempotency_key` | `VARCHAR(128)` | `NOT NULL` | 请求级幂等键 |
| `status` | `VARCHAR(24)` | `NOT NULL` | `UPLOADED` / `PARSING` / `COMPLETED` / `FAILED` / `SUPERSEDED` |
| `total_rows` | `INT` | `NOT NULL DEFAULT 0` | 原始总行数 |
| `valid_rows` | `INT` | `NOT NULL DEFAULT 0` | 标准化有效行数 |
| `duplicate_rows` | `INT` | `NOT NULL DEFAULT 0` | 检出重复行数 |
| `error_rows` | `INT` | `NOT NULL DEFAULT 0` | 解析失败行数 |
| `total_amount` | `NUMERIC(18, 4)` | `NOT NULL DEFAULT 0.0000` | 批次有效流水汇总净额 |
| `error_summary` | `JSONB` | `NULL` | 失败行样例与错误原因 |
| `created_by` | `UUID` | `FK -> users.id, NOT NULL` | 导入人 |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | 创建时间 |
| **索引** | `UNIQUE (tenant_id, data_source_id, file_sha256) WHERE status != 'SUPERSEDED'` | | 防止重复导入同一文件 |
| **索引** | `UNIQUE (tenant_id, idempotency_key)` | | API 幂等键保护 |

#### 7. `standardized_transactions`（标准化统一交易流水表）
| 字段名 | 类型 | 约束 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | 标准流水 ID |
| `tenant_id` | `UUID` | `NOT NULL` | 租户 ID |
| `batch_id` | `UUID` | `FK -> import_batches.id, NOT NULL` | 所属导入批次 |
| `data_source_id` | `UUID` | `FK -> data_sources.id, NOT NULL` | 数据源 ID |
| `system_type` | `VARCHAR(20)` | `NOT NULL` | `ORDER` / `PAYMENT` / `ERP` |
| `business_key` | `VARCHAR(128)` | `NOT NULL` | 主业务单号（如订单号/支付流水号/ERP单号） |
| `parent_business_key` | `VARCHAR(128)` | `NULL` | 上级关联单号（如支付单关联的订单号、拆单关联的主订单号） |
| `external_ref_key` | `VARCHAR(128)` | `NULL` | 第三方关联号（如渠道交易号、合单结算批次号） |
| `trans_type` | `VARCHAR(24)` | `NOT NULL` | `SALE` / `REFUND` / `FEE` / `ADJUSTMENT` |
| `currency` | `CHAR(3)` | `NOT NULL DEFAULT 'CNY'` | 币种 |
| `gross_amount` | `NUMERIC(18, 4)` | `NOT NULL` | 交易原金额（退款为负值） |
| `fee_amount` | `NUMERIC(18, 4)` | `NOT NULL DEFAULT 0.0000` | 手续费/渠道费 |
| `net_amount` | `NUMERIC(18, 4)` | `NOT NULL` | 净额（`gross_amount - fee_amount`） |
| `standard_status` | `VARCHAR(32)` | `NOT NULL` | 标准化状态（`PAID`, `REFUNDED`, `PARTIAL_REFUND`, `CANCELLED`, `SHIPPED`, `SETTLED`） |
| `raw_status` | `VARCHAR(64)` | `NOT NULL` | 源系统原始状态码 |
| `biz_time` | `TIMESTAMPTZ` | `NOT NULL` | 交易发生时间（UTC） |
| `biz_date` | `DATE` | `NOT NULL` | 归属业务日期（按租户结算时区切分） |
| `counterparty_id` | `VARCHAR(128)` | `NULL` | 店铺/商户/客户标识（用于子集匹配范围约束） |
| `dedup_hash` | `CHAR(64)` | `NOT NULL` | 行级去重指纹 |
| `duplicate_flag` | `VARCHAR(24)` | `NOT NULL DEFAULT 'NONE'` | `NONE` / `EXACT_DUP` / `KEY_CONFLICT` |
| `raw_row_number` | `INT` | `NOT NULL` | 源文件行号（方便人工回溯） |
| `raw_payload` | `JSONB` | `NOT NULL` | 源记录完整原始字段（供 AI 取证与审计） |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | 入库时间 |
| **索引** | `INDEX (tenant_id, batch_id, system_type)` | | 批次扫描索引 |
| **索引** | `INDEX (tenant_id, business_key)`、`INDEX (tenant_id, parent_business_key)`、`INDEX (tenant_id, external_ref_key)` | | 快速反查关联流水 |
| **索引** | `INDEX (tenant_id, data_source_id, dedup_hash)` | | 跨批次去重检测索引 |

#### 8. `reconciliation_rules`（对账规则配置表）
| 字段名 | 类型 | 约束 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | 规则 ID |
| `tenant_id` | `UUID` | `NOT NULL` | 租户 ID |
| `name` | `VARCHAR(128)` | `NOT NULL` | 规则名称（如“电商订单 vs 支付宝日账单”） |
| `recon_scope` | `VARCHAR(32)` | `NOT NULL` | `ORDER_PAYMENT` / `ORDER_ERP` / `PAYMENT_ERP` / `THREE_WAY` |
| `left_source_id` | `UUID` | `FK -> data_sources.id, NOT NULL` | 左侧基准数据源 |
| `right_source_id` | `UUID` | `FK -> data_sources.id, NOT NULL` | 右侧核对数据源 |
| `third_source_id` | `UUID` | `FK -> data_sources.id, NULL` | 三方对账时的第三数据源（如 ERP） |
| `amount_field` | `VARCHAR(32)` | `NOT NULL DEFAULT 'gross_amount'` | 比对金额口径（`gross_amount` 或 `net_amount`） |
| `amount_tolerance` | `NUMERIC(18, 4)` | `NOT NULL DEFAULT 0.0000` | 绝对金额容差（如 `0.0100` 元） |
| `enable_1_to_n` | `BOOLEAN` | `NOT NULL DEFAULT TRUE` | 启用 1:N 聚合匹配 |
| `enable_n_to_1` | `BOOLEAN` | `NOT NULL DEFAULT TRUE` | 启用 N:1 聚合匹配 |
| `enable_subset_match` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | 启用约束子集和候选匹配 |
| `cross_period_days` | `INT` | `NOT NULL DEFAULT 1` | 跨期容忍天数（如 T±1 天） |
| `match_key_config` | `JSONB` | `NOT NULL` | 各阶段匹配键配置（S1/S2/S3 Join 字段定义） |
| `status_compatibility_matrix` | `JSONB` | `NOT NULL` | 合法状态对应矩阵（如 Order:`PAID` ↔ Payment:`SETTLED` 视为一致） |
| `version` | `INT` | `NOT NULL DEFAULT 1` | 规则版本 |
| `is_active` | `BOOLEAN` | `NOT NULL DEFAULT TRUE` | 是否启用 |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | 创建时间 |

#### 9. `reconciliation_jobs`（对账任务主表）
| 字段名 | 类型 | 约束 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | 任务 ID |
| `tenant_id` | `UUID` | `NOT NULL` | 租户 ID |
| `rule_id` | `UUID` | `FK -> reconciliation_rules.id, NOT NULL` | 对账规则 ID |
| `rule_snapshot` | `JSONB` | `NOT NULL` | 执行时的规则快照 |
| `input_batch_ids` | `JSONB` | `NOT NULL` | 参与对账的导入批次 ID 映射（`{left: [], right: [], third: []}`） |
| `biz_date_start` | `DATE` | `NOT NULL` | 对账业务起始日 |
| `biz_date_end` | `DATE` | `NOT NULL` | 对账业务结束日 |
| `idempotency_key` | `VARCHAR(128)` | `NOT NULL` | 防并发重复起任务幂等键 |
| `status` | `VARCHAR(32)` | `NOT NULL` | `PENDING` / `RUNNING` / `COMPLETED` / `FAILED` / `REVERIFYING` / `CLOSED` |
| `current_stage` | `VARCHAR(32)` | `NOT NULL DEFAULT 'INIT'` | 当前执行阶段（用于断点恢复） |
| `left_total_count` | `INT` | `NOT NULL DEFAULT 0` | 左侧有效总笔数 |
| `right_total_count` | `INT` | `NOT NULL DEFAULT 0` | 右侧有效总笔数 |
| `left_total_amount` | `NUMERIC(18, 4)` | `NOT NULL DEFAULT 0.0000` | 左侧总金额 |
| `right_total_amount` | `NUMERIC(18, 4)` | `NOT NULL DEFAULT 0.0000` | 右侧总金额 |
| `matched_count` | `INT` | `NOT NULL DEFAULT 0` | 匹配成功组数 |
| `matched_amount` | `NUMERIC(18, 4)` | `NOT NULL DEFAULT 0.0000` | 匹配成功金额 |
| `exception_count` | `INT` | `NOT NULL DEFAULT 0` | 检出异常总数 |
| `unresolved_exception_count` | `INT` | `NOT NULL DEFAULT 0` | 待处理异常数 |
| `net_diff_amount` | `NUMERIC(18, 4)` | `NOT NULL DEFAULT 0.0000` | 当前未平账净差额 |
| `started_at` | `TIMESTAMPTZ` | `NULL` | 开始时间 |
| `finished_at` | `TIMESTAMPTZ` | `NULL` | 完成时间 |
| `created_by` | `UUID` | `FK -> users.id, NOT NULL` | 发起人 |
| **索引** | `UNIQUE (tenant_id, idempotency_key)` | | 任务创建幂等约束 |

#### 10. `reconciliation_matches`（对账匹配组主表）
| 字段名 | 类型 | 约束 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | 匹配组 ID |
| `tenant_id` | `UUID` | `NOT NULL` | 租户 ID |
| `job_id` | `UUID` | `FK -> reconciliation_jobs.id, NOT NULL` | 对账任务 ID |
| `match_relation` | `VARCHAR(24)` | `NOT NULL` | `ONE_TO_ONE` / `ONE_TO_MANY` / `MANY_TO_ONE` / `SUBSET_CANDIDATE` |
| `match_stage` | `VARCHAR(24)` | `NOT NULL` | `S1_EXACT` / `S2_1_TO_N` / `S3_N_TO_1` / `S4_SUBSET` |
| `match_status` | `VARCHAR(32)` | `NOT NULL` | `EXACT_MATCH` / `TOLERANCE_MATCH` / `AMOUNT_DIFF` / `STATUS_DIFF` / `CANDIDATE_PENDING` |
| `match_key_value` | `VARCHAR(128)` | `NOT NULL` | 命中匹配的核心键值 |
| `left_amount` | `NUMERIC(18, 4)` | `NOT NULL` | 左侧参与匹配总金额 |
| `right_amount` | `NUMERIC(18, 4)` | `NOT NULL` | 右侧参与匹配总金额 |
| `diff_amount` | `NUMERIC(18, 4)` | `NOT NULL` | 差额（`left_amount - right_amount`） |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | 创建时间 |
| **索引** | `INDEX (tenant_id, job_id, match_status)` | | 任务匹配结果查询 |

#### 11. `reconciliation_match_items`（对账匹配明细表）
| 字段名 | 类型 | 约束 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | 明细 ID |
| `tenant_id` | `UUID` | `NOT NULL` | 租户 ID |
| `job_id` | `UUID` | `FK -> reconciliation_jobs.id, NOT NULL` | 任务 ID（冗余便于分阶段清理） |
| `match_id` | `UUID` | `FK -> reconciliation_matches.id, NOT NULL` | 所属匹配组 |
| `transaction_id` | `UUID` | `FK -> standardized_transactions.id, NOT NULL` | 标准流水 ID |
| `side` | `VARCHAR(16)` | `NOT NULL` | `LEFT` / `RIGHT` / `THIRD` |
| `allocated_amount` | `NUMERIC(18, 4)` | `NOT NULL` | 该流水贡献于本匹配组的金额 |
| **索引** | `UNIQUE (tenant_id, job_id, transaction_id, side)` | | 防止同一任务中单笔流水被错误重复匹配 |

#### 12. `reconciliation_exceptions`（异常记录主表）
| 字段名 | 类型 | 约束 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | 异常 ID |
| `tenant_id` | `UUID` | `NOT NULL` | 租户 ID |
| `job_id` | `UUID` | `FK -> reconciliation_jobs.id, NOT NULL` | 所属对账任务 |
| `match_id` | `UUID` | `FK -> reconciliation_matches.id, NULL` | 关联匹配组（差异类异常非空，单边类可空） |
| `exception_type` | `VARCHAR(32)` | `NOT NULL` | `MISSING_LEFT` / `MISSING_RIGHT` / `AMOUNT_DIFF` / `STATUS_DIFF` / `DUPLICATE_DATA` / `CROSS_PERIOD` / `AMBIGUOUS_MATCH` / `THREE_WAY_MISMATCH` |
| `severity` | `VARCHAR(16)` | `NOT NULL` | `LOW` / `MEDIUM` / `HIGH` / `CRITICAL` |
| `primary_business_key` | `VARCHAR(128)` | `NOT NULL` | 核心业务单号 |
| `related_tx_ids` | `JSONB` | `NOT NULL` | 涉及的所有流水 ID 列表（`{left: [], right: [], third: []}`） |
| `expected_amount` | `NUMERIC(18, 4)` | `NOT NULL DEFAULT 0.0000` | 基准方金额 |
| `actual_amount` | `NUMERIC(18, 4)` | `NOT NULL DEFAULT 0.0000` | 对端金额 |
| `diff_amount` | `NUMERIC(18, 4)` | `NOT NULL DEFAULT 0.0000` | 差异金额（`expected - actual`） |
| `diff_detail` | `JSONB` | `NOT NULL` | 结构化差异描述（如状态对比、重复行列表） |
| `status` | `VARCHAR(32)` | `NOT NULL DEFAULT 'OPEN'` | `OPEN` / `AI_ANALYZED` / `PENDING_APPROVAL` / `APPROVED_EXECUTING` / `PENDING_REVERIFY` / `CLOSED_VERIFIED` / `REJECTED` |
| `assigned_to` | `UUID` | `FK -> users.id, NULL` | 当前责任处理人 |
| `version` | `INT` | `NOT NULL DEFAULT 1` | 乐观锁版本号 |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | 生成时间 |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | 更新时间 |
| **索引** | `INDEX (tenant_id, job_id, status, exception_type)` | | 异常工作台组合筛选 |

#### 13. `ai_analysis_runs`（AI 归因分析记录表）
| 字段名 | 类型 | 约束 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | 分析记录 ID |
| `tenant_id` | `UUID` | `NOT NULL` | 租户 ID |
| `exception_id` | `UUID` | `FK -> reconciliation_exceptions.id, NOT NULL` | 异常 ID |
| `langgraph_thread_id` | `VARCHAR(160)` | `NOT NULL` | LangGraph 检查点线程 ID（`{tenant_id}:{exception_id}:{run_seq}`） |
| `status` | `VARCHAR(24)` | `NOT NULL` | `RUNNING` / `COMPLETED` / `GUARDRAIL_BLOCKED` / `FAILED` |
| `root_cause_category` | `VARCHAR(64)` | `NULL` | 标准根因分类（如 `CHANNEL_FEE_OMITTED`, `REFUND_ASYNC_DELAY`, `ERP_SYNC_DROPPED`） |
| `root_cause_summary` | `TEXT` | `NULL` | 人类可读根因解释 |
| `evidence_chain` | `JSONB` | `NOT NULL DEFAULT '[]'` | AI 引用的只读证据列表（含具体表名、记录 ID、关键字段） |
| `suggested_actions` | `JSONB` | `NOT NULL DEFAULT '[]'` | 建议处置方案草案列表（状态仅作建议） |
| `confidence_score` | `NUMERIC(5, 4)` | `NULL` | 置信度（0.0000 ~ 1.0000） |
| `guardrail_report` | `JSONB` | `NOT NULL DEFAULT '{}'` | 确定性安全护栏校验结果 |
| `model_name` | `VARCHAR(64)` | `NOT NULL` | 调用的模型标识 |
| `token_usage` | `JSONB` | `NOT NULL DEFAULT '{}'` | Prompt/Completion Token 统计 |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | 创建时间 |

#### 14. `exception_resolutions`（异常处置单表）
| 字段名 | 类型 | 约束 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | 处置单 ID |
| `tenant_id` | `UUID` | `NOT NULL` | 租户 ID |
| `exception_id` | `UUID` | `FK -> reconciliation_exceptions.id, NOT NULL` | 异常 ID |
| `ai_analysis_id` | `UUID` | `FK -> ai_analysis_runs.id, NULL` | 参考的 AI 分析 ID（可选） |
| `action_type` | `VARCHAR(32)` | `NOT NULL` | `MANUAL_ADJUSTMENT` / `WRITE_OFF_FEE` / `MARK_CROSS_PERIOD` / `IGNORE_DUPLICATE` / `REQUEST_REIMPORT` / `TRIGGER_ERP_SYNC` |
| `adjustment_amount` | `NUMERIC(18, 4)` | `NOT NULL DEFAULT 0.0000` | 财务调账/抵消金额 |
| `reason` | `TEXT` | `NOT NULL` | 处置理由 |
| `attachments` | `JSONB` | `NOT NULL DEFAULT '[]'` | 人工上传的财务凭证/截图路径 |
| `risk_level` | `VARCHAR(16)` | `NOT NULL` | 确定性规则判定的风险级别：`LOW` / `MEDIUM` / `HIGH` |
| `required_approval_levels` | `INT` | `NOT NULL` | 所需审批级数（1 或 2） |
| `current_approval_level` | `INT` | `NOT NULL DEFAULT 0` | 已通过审批级数 |
| `status` | `VARCHAR(32)` | `NOT NULL` | `PENDING_APPROVAL` / `APPROVED` / `REJECTED` / `EXECUTED` / `VERIFIED` |
| `proposer_id` | `UUID` | `FK -> users.id, NOT NULL` | 提交人（不可为审批人） |
| `version` | `INT` | `NOT NULL DEFAULT 1` | 乐观锁版本 |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | 创建时间 |

#### 15. `approval_records`（分级审批记录表）
| 字段名 | 类型 | 约束 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | 审批记录 ID |
| `tenant_id` | `UUID` | `NOT NULL` | 租户 ID |
| `resolution_id` | `UUID` | `FK -> exception_resolutions.id, NOT NULL` | 关联处置单 |
| `approval_level` | `INT` | `NOT NULL` | 审批级次（`1` 或 `2`） |
| `approver_id` | `UUID` | `FK -> users.id, NOT NULL` | 审批人 ID |
| `decision` | `VARCHAR(16)` | `NOT NULL` | `APPROVED` / `REJECTED` |
| `comment` | `TEXT` | `NULL` | 审批意见 |
| `snapshot_hash` | `CHAR(64)` | `NOT NULL` | 审批时刻处置单关键参数哈希（防篡改） |
| `decided_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | 审批时间 |
| **约束** | `UNIQUE (tenant_id, resolution_id, approval_level)` | | 每级仅一次有效结论 |
| **约束** | `UNIQUE (tenant_id, resolution_id, approver_id)` | | 双人复核禁止同一人连续审批两级 |

#### 16. `reverification_runs`（重新复核记录表）
| 字段名 | 类型 | 约束 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | 复核记录 ID |
| `tenant_id` | `UUID` | `NOT NULL` | 租户 ID |
| `job_id` | `UUID` | `FK -> reconciliation_jobs.id, NOT NULL` | 对账任务 ID |
| `exception_id` | `UUID` | `FK -> reconciliation_exceptions.id, NULL` | 单条复核时非空；整批复核时可空 |
| `resolution_id` | `UUID` | `FK -> exception_resolutions.id, NULL` | 关联的处置单 |
| `before_diff_amount` | `NUMERIC(18, 4)` | `NOT NULL` | 复核前差异金额 |
| `after_diff_amount` | `NUMERIC(18, 4)` | `NOT NULL` | 复核后残余差异金额 |
| `verify_result` | `VARCHAR(16)` | `NOT NULL` | `PASSED` / `FAILED` |
| `verify_detail` | `JSONB` | `NOT NULL` | 复核明细与校验项 |
| `triggered_by` | `UUID` | `FK -> users.id, NOT NULL` | 触发人 |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | 执行时间 |

#### 17. `audit_logs`（全链路不可篡改审计日志表）
| 字段名 | 类型 | 约束 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | 日志 ID |
| `tenant_id` | `UUID` | `NOT NULL` | 租户 ID |
| `actor_type` | `VARCHAR(16)` | `NOT NULL` | `USER` / `SYSTEM` / `AI_AGENT` |
| `actor_id` | `VARCHAR(64)` | `NOT NULL` | 操作主体 ID |
| `action` | `VARCHAR(64)` | `NOT NULL` | 操作编码（如 `RESOLUTION_APPROVED`, `BATCH_IMPORTED`） |
| `resource_type` | `VARCHAR(64)` | `NOT NULL` | 资源类型 |
| `resource_id` | `UUID` | `NULL` | 资源 ID |
| `before_state` | `JSONB` | `NULL` | 变更前快照 |
| `after_state` | `JSONB` | `NULL` | 变更后快照 |
| `trace_id` | `VARCHAR(64)` | `NOT NULL` | 请求全链路 Trace ID |
| `client_ip` | `INET` | `NULL` | 客户端 IP |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | 记录时间 |

#### 18. `task_checkpoints`（异步任务断点追踪表）
| 字段名 | 类型 | 约束 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | 检查点 ID |
| `tenant_id` | `UUID` | `NOT NULL` | 租户 ID |
| `task_type` | `VARCHAR(32)` | `NOT NULL` | `IMPORT` / `RECONCILE` / `AI_ANALYZE` / `REVERIFY` |
| `business_id` | `UUID` | `NOT NULL` | 对应 `batch_id` / `job_id` / `exception_id` |
| `celery_task_id` | `VARCHAR(128)` | `NOT NULL` | Celery Task ID |
| `stage` | `VARCHAR(32)` | `NOT NULL` | 阶段名称 |
| `stage_status` | `VARCHAR(24)` | `NOT NULL` | `RUNNING` / `COMPLETED` / `FAILED` |
| `progress_pct` | `INT` | `NOT NULL DEFAULT 0` | 阶段进度 0~100 |
| `checkpoint_payload` | `JSONB` | `NOT NULL DEFAULT '{}'` | 恢复所需的中间状态与文件路径 |
| `last_heartbeat_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | Worker 心跳时间（用于 Watchdog 探活） |
| `retry_count` | `INT` | `NOT NULL DEFAULT 0` | 已重试次数 |
| `error_message` | `TEXT` | `NULL` | 最近一次失败堆栈摘要 |

### 6.2 PostgreSQL 行级安全（RLS）隔离策略模板

所有含 `tenant_id` 的表在数据库迁移脚本（Alembic）中统一启用以下策略，并确保应用数据库账户不具备 `BYPASSRLS` 权限：

```sql
ALTER TABLE standardized_transactions ENABLE ROW LEVEL SECURITY;
ALTER TABLE standardized_transactions FORCE ROW LEVEL SECURITY;

CREATE POLICY tenant_isolation_policy ON standardized_transactions
    USING (tenant_id = current_setting('app.current_tenant_id', true)::uuid)
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true)::uuid);
```

---

## 7. 前后端模块划分

### 7.1 后端工程模块（FastAPI + Celery + DuckDB + LangGraph）

```text
backend/
├── app/
│   ├── main.py                      # FastAPI 入口、生命周期与中间件注册
│   ├── core/                        # 基础设施核心（V1.0）
│   │   ├── config.py                # 强类型环境变量配置
│   │   ├── security.py              # JWT、Argon2id、RBAC/SoD 校验器
│   │   ├── tenant.py                # 租户上下文与 PostgreSQL RLS 会话注入
│   │   ├── decimal_utils.py         # Decimal 精度规范、舍入策略与 JSON 序列化器
│   │   └── audit.py                 # 审计日志装饰器与异步落盘服务
│   ├── db/                          # 数据库与迁移（V1.0）
│   │   ├── session.py               # AsyncSession 与 SyncSession(Celery)
│   │   └── migrations/              # Alembic 迁移脚本与 RLS 策略脚本
│   ├── models/                      # SQLAlchemy 2.0 ORM 模型（18 张核心表）
│   ├── schemas/                     # Pydantic v2 请求/响应契约（金额强字符串化）
│   ├── api/v1/                      # REST 路由层（按业务域拆分，严格无核心业务逻辑）
│   │   ├── auth.py / tenants.py
│   │   ├── data_sources.py / mappings.py / imports.py
│   │   ├── rules.py / recon_jobs.py
│   │   ├── exceptions.py / ai_analysis.py
│   │   └── resolutions.py / approvals.py / reverification.py / audit_logs.py
│   ├── services/                    # 业务编排服务层（事务边界与状态机控制）
│   ├── engines/                     # 确定性核心引擎层（零 AI 依赖）
│   │   ├── standardizer/            # Pandas 读取、正则/Decimal清洗、状态映射、去重、Parquet 导出
│   │   ├── reconciler/              # DuckDB 沙箱执行器、S1/S2/S3/S4 匹配流水线、三方汇总器
│   │   └── reverify/                # 局部/全量确定性重新复核引擎
│   ├── ai/                          # LangGraph AI 归因与安全护栏层
│   │   ├── state.py                 # ReconcileExceptionState 定义
│   │   ├── tools.py                 # 严格只读的租户隔离取证工具集
│   │   ├── guardrails.py            # 确定性防幻觉/金额守恒/防越权护栏
│   │   ├── graph.py                 # LangGraph 工作流构建与 PostgresSaver 绑定
│   │   └── prompts/                 # 版本化 System Prompt 与结构化输出模板
│   └── tasks/                       # Celery 异步任务与恢复机制
│       ├── celery_app.py            # 多队列路由与序列化配置
│       ├── ingest_tasks.py          # q_ingest 导入标准化任务
│       ├── recon_tasks.py           # q_reconcile 分阶段可恢复对账任务
│       ├── ai_tasks.py              # q_ai_analysis 异常归因任务
│       └── recovery_tasks.py        # q_reverify 复核任务 + Celery Beat 失联探活 Watchdog
└── tests/                           # 单元、黄金数据集、RLS 隔离与故障恢复测试
```

### 7.2 前端工程模块（Vue3 + TypeScript + Vite + Pinia）

```text
frontend/
├── src/
│   ├── api/                         # Axios 封装（自动注入 JWT、Idempotency-Key、Trace-ID）
│   ├── stores/                      # Pinia 状态管理（auth/tenant/permission/reconJob）
│   ├── router/                      # 路由守卫（按角色权限动态过滤菜单与页面）
│   ├── directives/
│   │   └── permission.ts            # v-permission 按钮级细粒度权限指令
│   ├── components/                  # 全局财务级复用组件
│   │   ├── MoneyText.vue            # 基于字符串精确渲染金额（千分位+4位精度+正负色标，严禁 Number()）
│   │   ├── DiffCompareDrawer.vue    # 三方流水左右/三栏高亮差异对比抽屉
│   │   ├── AiEvidencePanel.vue      # AI 根因、置信度、可点击溯源证据链卡片
│   │   └── ApprovalTimeline.vue     # 多级审批与双人复核进度条
│   └── views/
│       ├── dashboard/               # V1.0: 对账总览大盘（对账一致率、待处理差异额、SLA）
│       ├── data-center/             # V1.0: 数据源管理、可视化字段映射与预览、导入批次与重复报告
│       ├── recon-center/            # V1.0: 对账规则配置、对账任务列表、阶段进度追踪、匹配组（1:1/1:N/N:1）明细
│       ├── exception-workbench/     # V1.0: 异常中心列表、一键触发 AI 归因、提交处置申请
│       ├── approval-center/         # V1.0: 待我审批队列、SoD 冲突提示、批准/驳回与电子留痕
│       ├── reports-audit/           # V1.0: 重新复核追踪、财务关账报表导出、审计日志检索
│       └── settings/                # V1.0: 租户成员与角色管理、审批金额阈值配置
```

---

## 8. API 接口设计

### 8.1 全局接口规范

1. **基础前缀**：`/api/v1`
2. **认证头**：`Authorization: Bearer <jwt_token>`（服务端从中解析 `tenant_id` 与 `user_id`）。
3. **幂等头**：所有写入与触发类 `POST` 接口要求携带 `Idempotency-Key: <uuid>`，服务端在 24 小时内对重复键返回首次结果。
4. **金额传输规范**：请求与响应 JSON 中**所有金额字段均为字符串**（例如 `"1580.2500"`），拒绝浮点数字面量输入，彻底避免前端 JS `Number` 精度丢失。
5. **统一响应信封**：
   ```json
   {
     "code": "OK",
     "message": "success",
     "data": {},
     "trace_id": "tr_019b2c8e7f4a"
   }
   ```
6. **核心错误码**：`AUTH_401`、`FORBIDDEN_403`、`SOD_VIOLATION_403`（申请人试图自批）、`DUPLICATE_IMPORT_409`、`IDEMPOTENCY_CONFLICT_409`、`PRECISION_ERROR_422`、`AI_GUARDRAIL_BLOCKED_422`。

### 8.2 核心接口清单

| 业务域 | Method | Path | 权限 | 幂等性 | 核心功能说明 |
| :--- | :--- | :--- | :--- | :---: | :--- |
| **认证** | `POST` | `/api/v1/auth/login` | Public | 否 | 登录签发含 `tenant_id` 的 JWT |
| **认证** | `GET` | `/api/v1/auth/me` | Auth | 否 | 获取当前用户、租户信息与权限编码列表 |
| **数据源** | `POST` | `/api/v1/data-sources` | `datasource:manage` | 是 | 创建订单/支付/ERP 数据源 |
| **映射** | `POST` | `/api/v1/mapping-templates` | `datasource:manage` | 是 | 创建字段与状态字典映射模板 |
| **映射** | `POST` | `/api/v1/mapping-templates/{id}/preview` | `import:execute` | 否 | 上传前 50 行样例试跑标准化清洗预览 |
| **导入** | `POST` | `/api/v1/imports/upload` | `import:execute` | 是 | 上传账单文件并校验 SHA-256，异步触发标准化 |
| **导入** | `GET` | `/api/v1/imports/{batch_id}` | `import:execute` | 否 | 查询批次解析进度、汇总金额、重复与错误行数 |
| **规则** | `POST` | `/api/v1/reconciliation/rules` | `rule:manage` | 是 | 创建对账规则（容差、1:N/N:1、状态矩阵） |
| **对账任务** | `POST` | `/api/v1/reconciliation/jobs` | `recon_job:run` | 是 | 指定规则与导入批次，发起异步对账任务 |
| **对账任务** | `GET` | `/api/v1/reconciliation/jobs/{job_id}` | `exception:read` | 否 | 获取对账汇总统计、当前执行阶段与进度 |
| **对账任务** | `POST` | `/api/v1/reconciliation/jobs/{job_id}/resume` | `recon_job:run` | 是 | 从失败阶段 Checkpoint 恢复执行对账任务 |
| **对账结果** | `GET` | `/api/v1/reconciliation/jobs/{job_id}/matches` | `exception:read` | 否 | 分页查询匹配组（支持按 1:1 / 1:N / N:1 筛选）及关联明细 |
| **异常中心** | `GET` | `/api/v1/exceptions` | `exception:read` | 否 | 多维筛选异常列表（类型/严重度/状态/金额区间/单号） |
| **异常中心** | `GET` | `/api/v1/exceptions/{id}` | `exception:read` | 否 | 获取异常完整上下文：三方标准流水、原始字段、历史处置 |
| **AI 归因** | `POST` | `/api/v1/exceptions/{id}/ai-analyze` | `exception:ai_analyze` | 是 | 异步触发 LangGraph AI 只读取证与归因分析 |
| **AI 归因** | `GET` | `/api/v1/exceptions/{id}/ai-analyses` | `exception:read` | 否 | 获取 AI 归因报告、证据链、置信度与建议草案 |
| **异常处置** | `POST` | `/api/v1/exceptions/{id}/resolutions` | `resolution:propose` | 是 | 人类操作员基于 AI 建议或手工填写提交处置单，进入审批流 |
| **审批中心** | `GET` | `/api/v1/approvals/pending` | `approval:approve_l1` | 否 | 获取当前用户有权限且满足 SoD 的待审批单列表 |
| **审批中心** | `POST` | `/api/v1/approvals/{resolution_id}/decision` | `approval:approve_l1/l2` | 是 | 执行批准或驳回（后端强制校验级次、SoD 与快照哈希） |
| **重新复核** | `POST` | `/api/v1/reconciliation/jobs/{job_id}/reverify` | `recon_job:run` | 是 | 针对已审批处置的异常执行确定性重新复核，验证差异归零 |
| **审计报表** | `GET` | `/api/v1/audit-logs` | `audit_log:read` | 否 | 查询与导出不可篡改全链路审计日志 |

### 8.3 关键接口契约示例

**1) 发起对账任务 `POST /api/v1/reconciliation/jobs`**
```json
{
  "rule_id": "019b2c10-1234-7000-8000-000000000001",
  "biz_date_start": "2026-12-15",
  "biz_date_end": "2026-12-15",
  "input_batch_ids": {
    "left": ["019b2c11-aaaa-7000-8000-000000000011"],
    "right": ["019b2c11-bbbb-7000-8000-000000000022"],
    "third": ["019b2c11-cccc-7000-8000-000000000033"]
  }
}
```

**2) AI 归因结果响应 `GET /api/v1/exceptions/{id}/ai-analyses`**
```json
{
  "code": "OK",
  "data": {
    "analysis_id": "019b2c20-5555-7000-8000-000000000099",
    "status": "COMPLETED",
    "root_cause_category": "CHANNEL_FEE_NOT_DEDUCTED_IN_OMS",
    "root_cause_summary": "订单实付总额 1000.0000 元，支付宝实收净额 994.0000 元，差额 6.0000 元恰好等于支付宝账单中记录的 0.6% 渠道手续费（fee_amount=6.0000）。",
    "confidence_score": "0.9600",
    "evidence_chain": [
      {
        "source": "standardized_transactions",
        "record_id": "019b2c12-...",
        "system_type": "PAYMENT",
        "highlight": {"gross_amount": "1000.0000", "fee_amount": "6.0000", "net_amount": "994.0000"}
      }
    ],
    "suggested_actions": [
      {
        "action_type": "WRITE_OFF_FEE",
        "adjustment_amount": "6.0000",
        "risk_level": "LOW",
        "required_approval_levels": 1,
        "rationale": "确认系标准渠道手续费，建议核销并计入手续费科目（需财务主管审批）。"
      }
    ],
    "guardrail_report": {
      "passed": true,
      "checked_rules": ["NO_LLM_ARITHMETIC_OVERRIDE", "AMOUNT_CONSERVATION_OK", "NO_UNAUTHORIZED_WRITE"]
    }
  },
  "trace_id": "tr_019b2c2099"
}
```

---

## 9. 数据标准化与对账算法设计

> [!CAUTION]
> **确定性铁律**：本章节所有清洗、去重、关联、聚合、差额计算与异常判定均在 **DuckDB（`DECIMAL(18, 4)`）** 与 **Python（`decimal.Decimal`）** 内完成。大语言模型不参与任何一笔账目的匹配或加减运算。

### 9.1 五步数据标准化流水线（Data Standardization Pipeline）

1. **格式解析与原始留痕**：使用 Pandas 按 `header_row_index` 与编码检测（UTF-8 / GB18030）读取文件，强制所有原始列以 `dtype=str` 读入（**禁止 Pandas 自动推断为 `float64` 导致长单号科学计数法变形或金额失真**）。
2. **字段映射与强类型清洗**：
   - **单号清洗**：去除首尾空格、不可见字符（`\u200b`、制表符），按映射规则提取 `business_key`、`parent_business_key`、`external_ref_key`。
   - **金额清洗**：剥离货币符号（`¥`, `$`）、千分位逗号 `,`，通过 `Decimal(cleaned_str).quantize(Decimal("0.0001"), rounding=ROUND_HALF_EVEN)`（银行家舍入）转换；根据 `sign_rules`（如 `trans_type == 'REFUND'`）规范正负方向；校验 `net_amount == gross_amount - fee_amount`。
   - **时间归一化**：按数据源配置的 `timezone` 解析本地时间，统一存储 UTC `TIMESTAMPTZ`，并按租户财务结算日口径计算 `biz_date`。
   - **状态标准化**：查 `status_mappings` 映射为平台标准状态枚举；未命中的未知状态记录告警并落入 `UNKNOWN_STATUS`，绝不静默丢弃。
3. **两级重复数据检测**：
   - **精确重复（`EXACT_DUP`）**：计算 `dedup_hash = SHA256(data_source_id | business_key | trans_type | gross_amount | fee_amount | biz_time | raw_status)`。若同批次内或同数据源历史有效批次已存在相同 `dedup_hash`，标记 `EXACT_DUP` 并排除出汇总池，防止虚增交易额。
   - **业务主键冲突重复（`KEY_CONFLICT`）**：同数据源同 `trans_type` 下出现重复 `business_key` 但金额或状态不一致（如支付系统重复扣款但流水号异常复用，或 ERP 重复推单）。全部保留并标记 `KEY_CONFLICT`，在 Stage 0 直接生成 `DUPLICATE_DATA` 异常。
4. **双写持久化**：
   - 批量 `COPY` 写入 PostgreSQL `standardized_transactions`（提供在线检索与 RLS 审计）。
   - 同步输出列式 `Parquet` 文件（字段严格声明为 Arrow `decimal128(18, 4)`），供 DuckDB 零拷贝高速对账。
5. **批次守恒校验**：校验入库 `valid_rows` 总额与源文件校验总额一致后，将 `import_batches.status` 置为 `COMPLETED`。

### 9.2 多阶段分层确定性对账算法（Multi-Stage Reconciliation Algorithm）

以一次两方对账（Left 如订单系统 vs Right 如支付系统）为例，DuckDB 在单任务独立沙箱中按以下 6 个阶段顺序消减未匹配池（`unmatched_left` / `unmatched_right`），每阶段结果严格守恒：

```mermaid
flowchart LR
    S0["Stage 0: 预筛重复与异常流水\n(DUPLICATE_DATA)"] --> S1["Stage 1: 精确 1:1 匹配\n(主业务键)"]
    S1 --> S2["Stage 2: 关系键 1:N 聚合匹配\n(拆单/分批付/部分退)"]
    S2 --> S3["Stage 3: 关系键 N:1 聚合匹配\n(合单支付/批次汇总)"]
    S3 --> S4["Stage 4: 约束子集和候选匹配\n(可选: 无外键拆合单)"]
    S4 --> S5["Stage 5: 跨期窗口核查与单边归类\n(CROSS_PERIOD / MISSING)"]
    S5 --> S6["Stage 6: 三方链式汇总视图\n(Order-Payment-ERP)"]
```

#### Stage 0：单侧重复与非法流水初筛
- 将 `duplicate_flag = 'KEY_CONFLICT'` 的记录直接生成 `DUPLICATE_DATA` 异常，不进入自动匹配池（避免错误配平掩盖重复扣款）。
- `EXACT_DUP` 仅记录在批次去重报告中，不参与重复计算。

#### Stage 1：精确 `1:1` 匹配
- **条件**：`unmatched_left` 与 `unmatched_right` 在主匹配键（如 `L.business_key = R.parent_business_key` 或 `L.external_ref_key = R.business_key`）上**两侧均恰好出现 1 条记录**（`COUNT(*) = 1`）。
- **判定逻辑（Decimal 严格运算）**：
  - 计算 `diff = L.amount - R.amount`（DuckDB `DECIMAL(18, 4)`）。
  - 查规则的 `status_compatibility_matrix` 判断 `(L.standard_status, R.standard_status)` 是否兼容。
  - 若 `diff == 0` 且状态兼容 → `EXACT_MATCH`（闭环）。
  - 若 `0 < abs(diff) <= amount_tolerance` 且状态兼容 → `TOLERANCE_MATCH`（闭环并记录容差额）。
  - 若 `abs(diff) > amount_tolerance` → 创建匹配组 `AMOUNT_DIFF`，同步生成 `AMOUNT_DIFF` 异常。
  - 若 `abs(diff) <= amount_tolerance` 但状态不兼容（如 Order=`CANCELLED` 但 Payment=`PAID`）→ 创建匹配组 `STATUS_DIFF`，生成 `STATUS_DIFF` 异常。
- 命中记录从 `unmatched_left` / `unmatched_right` 池中移除。

#### Stage 2：关系键驱动的 `1:N` 匹配（1 订单 ↔ N 笔支付/退款 或 1 订单 ↔ N 张 ERP 出库单）
- **条件**：在剩余未匹配池中，左侧某匹配键出现 1 条记录，右侧对应关联键出现 N 条记录（`N >= 2`）。
- **DuckDB 确定性聚合示例**：
  ```sql
  WITH right_agg AS (
      SELECT parent_business_key AS join_key,
             COUNT(*) AS right_cnt,
             CAST(SUM(gross_amount) AS DECIMAL(18, 4)) AS right_sum
      FROM unmatched_right
      WHERE parent_business_key IS NOT NULL
      GROUP BY parent_business_key
      HAVING COUNT(*) >= 2
  )
  SELECT l.id AS left_id, l.gross_amount AS left_amt,
         r.right_sum, (l.gross_amount - r.right_sum) AS diff_amt
  FROM unmatched_left l
  JOIN right_agg r ON l.business_key = r.join_key;
  ```
- **判定逻辑**：
  - 若 `abs(diff_amt) <= amount_tolerance` 且组内综合状态与左侧一致（例如“全额支付 + 部分退款”对应订单“部分退款”态）→ 生成 `match_relation = 'ONE_TO_MANY'`、`EXACT_MATCH/TOLERANCE_MATCH`，并将 N+1 条明细写入 `reconciliation_match_items`。
  - 若 `abs(diff_amt) > amount_tolerance` → 生成 `ONE_TO_MANY` 匹配组并抛出 `AMOUNT_DIFF` 异常（保留全部 1+N 条明细供 AI 分析缺失了哪笔子支付或退款）。

#### Stage 3：关系键驱动的 `N:1` 匹配（N 笔子订单 ↔ 1 笔合单支付/合并结算单）
- **条件**：在剩余未匹配池中，右侧 1 条记录（如 `pay_trade_no`）关联左侧 N 条子订单（`L.external_ref_key = R.business_key`，`N >= 2`）。
- **算法**：与 Stage 2 对称，按 `external_ref_key` 对 `unmatched_left` 做 `DECIMAL(18, 4)` 精确聚合 `SUM(amount)` 与 `R.amount` 核对，输出 `MANY_TO_ONE` 匹配组或 `AMOUNT_DIFF` 异常。

#### Stage 4：约束型子集和候选匹配（可选规则开关，处理缺失关联键的 `1:N` / `N:1`）
- **适用场景**：某些老旧 ERP 或线下银行回单未回传具体订单号，仅存在相同商户/客户 ID 与相近时间。
- **确定性边界约束（防止组合爆炸与误配）**：
  - 必须同 `counterparty_id` 且时间差在 `±24 小时` 内。
  - 单组候选记录数严格限制 `K <= 15`（超限直接跳过，转人工）。
  - 使用整数化定点数（金额乘以 `10000` 转为精确 `int64`）运行 Meet-in-the-Middle / 动态规划精确搜索。
  - **强安全约束**：即使找到唯一精确解，也不标记为已核销，而是标记 `CANDIDATE_PENDING` 并生成待确认异常，需人工核实确认；若存在多个等价解，直接标记 `AMBIGUOUS_MATCH`。

#### Stage 5：跨期差异核验与单边缺失归类
- 对剩余未匹配的 `unmatched_left` 与 `unmatched_right`：
  - 查询对端数据源在 `[biz_date_start - cross_period_days, biz_date_end + cross_period_days]` 窗口内已入库的历史/相邻批次流水。
  - 若在相邻日期找到匹配单号且金额一致 → 归类为 `CROSS_PERIOD`（跨期差异，严重度 `LOW`），而非误报资金丢失。
  - 否则，左剩归类 `MISSING_RIGHT`（如订单已付但支付账单漏单，或订单漏推 ERP），右剩归类 `MISSING_LEFT`（如收到钱但系统无订单——俗称“长款”），严重度按金额阈值定为 `HIGH` / `CRITICAL`。

#### Stage 6：三方链式联合核对与独立两方核对（Order ↔ Payment ↔ ERP）
- V1.0 同时原生支持三组独立两方对账规则（`ORDER_PAYMENT`、`ORDER_ERP`、`PAYMENT_ERP`）以及三方联合核对（`THREE_WAY`）。
- 当规则类型为 `THREE_WAY` 时，引擎先分别执行 `Order ↔ Payment` 与 `Order ↔ ERP`（并可选叠加 `Payment ↔ ERP` 收款核销校验），再以 `order_no` 为主轴在 DuckDB 中进行三方状态交叉投影，自动识别高危复合风险：
  - **资金已收但未履约**：`Payment=PAID` + `Order=PAID` + `ERP=MISSING` → 高危 `THREE_WAY_MISMATCH`（需及时补推 ERP 防客诉）。
  - **资金已退但仍发货**：`Payment=REFUNDED` + `ERP=SHIPPED` → 严重 `THREE_WAY_MISMATCH`（存在资损风险，立即告警）。
  - **无支付记录却发货**：`Payment=MISSING` + `ERP=SHIPPED` → 严重 `THREE_WAY_MISMATCH`（疑似恶意刷单或内部越权发货）。

---

## 10. LangGraph 工作流与 State 设计

### 10.1 AI 定位与安全边界

- **AI 职责**：针对确定性引擎输出的每一条异常，像资深财务分析员一样调用只读工具收集跨系统证据、对照历史案例、推理根本原因，并按租户 SOP 拟定结构化处置建议草案。
- **不可逾越的红线**：
  1. AI 严禁自行计算或篡改差异金额（`diff_amount` 强制锁定为确定性引擎计算值）。
  2. AI 工具集 100% 只读（Read-only），数据库会话开启 `SET TRANSACTION READ ONLY`。
  3. 任何敏感处置动作必须在 LangGraph 中通过 `interrupt_before` 挂起，直到 PostgreSQL `approval_records` 验证人工授权通过（含 SoD 与双人复核校验）后才可由确定性服务执行。

### 10.2 LangGraph State 结构定义（Schema 规范）

```python
from typing import TypedDict, Annotated, Literal
from operator import add

class EvidenceItem(TypedDict):
    source_table: str          # 如 "standardized_transactions"
    record_id: str             # UUID 字符串
    system_type: str           # ORDER / PAYMENT / ERP
    summary: str               # 证据摘要
    key_fields: dict[str, str] # 关键字段（金额均为字符串）

class SuggestedAction(TypedDict):
    action_type: Literal[
        "MANUAL_ADJUSTMENT", "WRITE_OFF_FEE", "MARK_CROSS_PERIOD",
        "IGNORE_DUPLICATE", "REQUEST_REIMPORT", "TRIGGER_ERP_SYNC",
        "ESCALATE_MANUAL_INVESTIGATION"
    ]
    adjustment_amount: str     # 必须为精确 Decimal 字符串，如 "6.0000"
    rationale: str             # 建议依据
    risk_level: Literal["LOW", "MEDIUM", "HIGH"] # 由确定性规则填充，非 LLM 决定
    required_approval_levels: int                # 由确定性规则填充（1 或 2）

class ReconcileExceptionState(TypedDict):
    # --- 不可变上下文（由确定性引擎注入） ---
    tenant_id: str
    job_id: str
    exception_id: str
    exception_type: str
    primary_business_key: str
    expected_amount: str       # Decimal 字符串
    actual_amount: str         # Decimal 字符串
    diff_amount: str           # Decimal 字符串（守恒基准）
    approval_policy: dict      # 租户审批阈值配置

    # --- 取证与检索中间态 ---
    left_records: list[dict]
    right_records: list[dict]
    third_records: list[dict]
    evidence_items: Annotated[list[EvidenceItem], add]
    historical_cases: list[dict]
    tool_call_count: int       # 防止死循环调用上限（max=6）

    # --- AI 推理输出 ---
    root_cause_category: str | None
    root_cause_summary: str | None
    confidence_score: str | None
    suggested_actions: list[SuggestedAction]

    # --- 安全护栏与 HITL 状态 ---
    guardrail_passed: bool
    guardrail_errors: list[str]
    human_approval_status: Literal["PENDING", "APPROVED", "REJECTED"]
    approved_resolution_id: str | None
    final_status: str
```

### 10.3 LangGraph 工作流拓扑图

```mermaid
flowchart TD
    START(("Start")) --> N1["1. load_exception_context\n(加载确定性异常与脱敏三方流水)"]
    N1 --> N2["2. gather_evidence\n(只读工具取证: 跨日流水/退款单/手续费/ERP单)"]
    N2 --> N3["3. retrieve_similar_cases\n(仅本租户历史已闭环案例检索)"]
    N3 --> N4["4. diagnose_root_cause\n(LLM 结构化输出根因 + 证据ID引用 + 置信度)"]
    N4 --> N5["5. propose_resolution\n(生成处置建议 + 确定性规则评定风险等级与审批级数)"]
    N5 --> N6["6. policy_guardrail_check\n(确定性安全护栏校验)"]

    N6 -- "护栏拦截 或 置信度 < 0.65" --> N_ESC["escalate_manual\n(标记需人工深度排查，不给自动建议)"]
    N6 -- "校验通过" --> WAIT["7. persist_draft_and_interrupt\n(落库 AI_ANALYZED + LangGraph Checkpointer 挂起)"]

    WAIT -. "Human-in-the-Loop\n人工审阅 -> 提交处置 -> 分级审批" .-> N7["8. verify_human_authorization\n(强校验 approval_records 审批通过与 SoD)"]
    N7 -- "已批准" --> N8["9. dispatch_deterministic_execution\n(派发确定性处置与 Re-verify 任务)"]
    N7 -- "已驳回" --> END_NODE(("End"))
    N_ESC --> END_NODE
    N8 --> END_NODE
```

### 10.4 受控只读工具集与确定性安全护栏

1. **受控只读工具（仅 5 个白名单工具，全自动绑定当前 `tenant_id` 与 `READ ONLY` 事务）**：
   - `query_related_transactions_by_key(key, window_days=3)`：按单号/父单号查询前后 3 天三方关联流水（用于识别跨期、拆单、延迟退款）。
   - `query_fee_and_refund_siblings(parent_key)`：查询同一主订单下的手续费与退款子流水。
   - `query_batch_metadata(batch_id)`：查询批次汇总与去重报告（判断是否因漏导文件或重复导入导致）。
   - `query_tenant_similar_closed_exceptions(exception_type, root_cause_hint, top_k=3)`：检索本租户已闭环的相似异常处置范例。
   - `query_rule_status_matrix(rule_id)`：读取当前对账规则的容差与状态映射定义。
2. **确定性安全护栏（`policy_guardrail_check` 节点，纯 Python 逻辑，不调用 LLM）**：
   - **金额守恒校验**：若建议动作涉及金额（如 `WRITE_OFF_FEE` / `MANUAL_ADJUSTMENT`），强制校验 `abs(Decimal(suggested.adjustment_amount)) <= abs(Decimal(state.diff_amount))`，绝不允许 AI 凭空编造或放大调账额。
   - **证据真实性校验**：AI 引用的每一条 `record_id` 必须在 `evidence_items` 真实存在，拦截虚构单号的幻觉输出。
   - **风险级别覆写**：忽略 LLM 对风险级别的主观判断，完全由 Python 规则函数基于 `tenant.approval_policy` 与 `abs(diff_amount)` 强制计算 `risk_level` 与 `required_approval_levels`。
   - **置信度熔断**：置信度低于 `0.65` 时自动降级为 `ESCALATE_MANUAL_INVESTIGATION`。
   - **数据脱敏**：送入 LLM 的 `raw_payload` 经脱敏中间件过滤手机号、身份证号、银行卡号、买家姓名等 PII 字段。

---

## 11. 异步任务与异常恢复机制

### 11.1 Celery 多队列隔离拓扑

| 队列名称 | 承载任务 | 并发策略 | 超时与重试策略 |
| :--- | :--- | :--- | :--- |
| `q_ingest` | 文件解析、Decimal 清洗、Parquet 生成与入库 | CPU/IO 均衡（Prefork, concurrency=4） | Soft 10m / Hard 12m；指数退避重试 3 次 |
| `q_reconcile` | DuckDB 多阶段确定性对账执行 | 内存受控（concurrency=2，防止并发 DuckDB 争抢内存） | Soft 15m / Hard 18m；依赖阶段 Checkpoint 恢复 |
| `q_ai_analysis` | LangGraph 多步取证与 LLM 调用 | 高 I/O 并发（Gevent/Threads 或独立 Worker） | Soft 3m / Hard 4m；针对 LLM 429/503 自动退避重试 4 次 |
| `q_reverify` | 处置后重新复核、失联任务 Watchdog 巡检 | 快速响应（concurrency=4） | Soft 5m / Hard 6m；幂等重试 3 次 |

### 11.2 全链路幂等性矩阵

| 环节 | 幂等键 / 锁机制 | 重复触发时的系统行为 |
| :--- | :--- | :--- |
| **账单导入** | `UNIQUE(tenant_id, data_source_id, file_sha256)` + `Idempotency-Key` | 拒绝重复入库并返回原批次 ID；跨文件重复行由 `dedup_hash` 标记隔离 |
| **对账任务发起** | `UNIQUE(tenant_id, idempotency_key)` + Redis 分布式锁 `rx:{tid}:lock:recon:{rule_id}:{batch_hash}` | 若相同批次对账正在运行，直接返回现有 `job_id`，避免双倍写入 |
| **AI 归因分析** | Redis 锁 `rx:{tid}:lock:ai:{exception_id}` + LangGraph `thread_id` | 若已有运行中的分析任务则复用；已完成时除非显式“重新分析”否则返回最新报告 |
| **审批决策** | 数据库 `UNIQUE(tenant_id, resolution_id, approval_level)` + 处置单乐观锁 `version` | 并发重复点击批准仅首次生效，后续返回幂等成功或冲突提示 |
| **异常处置执行** | 状态机 CAS（仅允许 `APPROVED -> EXECUTED` 单向跃迁） | 防止重复调账或重复触发外部补单 |

### 11.3 断点续传与故障恢复机制（Stage-level Checkpoint & Recovery）

1. **Celery 可靠投递配置**：所有任务启用 `task_acks_late = True`、`task_reject_on_worker_lost = True` 与 `worker_prefetch_multiplier = 1`，避免 Worker OOM 或宿主机宕机导致队列消息丢失。
2. **阶段级幂等清理与续跑（针对 `q_reconcile`）**：
   - 对账任务被拆分为离散阶段：`STAGING -> S0_DEDUP -> S1_EXACT -> S2_1_TO_N -> S3_N_TO_1 -> S4_SUBSET -> S5_UNMATCHED -> S6_THREE_WAY -> FINALIZE`。
   - 每个阶段结束时，将本阶段产出的 `reconciliation_matches` / `reconciliation_match_items` / `reconciliation_exceptions` 与更新 `task_checkpoints` 放入**同一个 PostgreSQL 事务**提交，并将残余未匹配集落盘为阶段 Parquet 快照（`/scratch/{tid}/{job_id}/stage_{n}.parquet`）。
   - **故障恢复流程**：若 Worker 在 `S2_1_TO_N` 中途崩溃，Watchdog（Celery Beat 每 60 秒扫描 `last_heartbeat_at` 超时 120 秒的 `RUNNING` 任务）自动将任务标记为 `RECOVERABLE` 并重新投递；新 Worker 启动后读取最新已完成的 Checkpoint（`S1_EXACT`），清理可能残留的 `S2` 未提交临时文件，加载 `stage_1.parquet` 继续从 `S2_1_TO_N` 执行——**保证恢复后的对账结果与无故障一次执行 100% 比特级一致**。
3. **LangGraph 持久化恢复**：依托 `langgraph-checkpoint-postgres`，AI 工作流在每个 Node 完成后自动持久化 State；LLM 接口临时超时或容器重启后，直接按 `thread_id` 从失败节点续跑，无需重复执行已完成的只读取证工具。
4. **死信处理（DLQ）**：超过最大重试次数的任务落入失败态并记录完整 `error_message` 到 `task_checkpoints`，支持运维与财务专员在 UI 一键点击“从断点恢复”。

---

## 12. 测试方案

### 12.1 测试分层与覆盖目标

| 测试层级 | 技术工具 | 核心验证重点 | 达标标准 |
| :--- | :--- | :--- | :--- |
| **后端单元测试** | Pytest + Pytest-Asyncio | `Decimal` 边界运算（极小/极大/负数/舍入）、字段映射清洗、状态字典转换、SoD 与分级审批规则、AI 安全护栏 | 核心引擎与安全模块代码覆盖率 ≥ 90% |
| **前端单元测试** | Vitest + Vue Test Utils | `MoneyText` 精度渲染（防 JS 浮点失真）、权限指令 `v-permission`、审批表单校验 | 核心组件覆盖率 ≥ 80% |
| **黄金数据集回归测试** | Pytest + 固定 CSV/Parquet 基准集 | 构造 12 类标准对账剧本（见 12.2），验证确定性引擎每条匹配组与异常归类 100% 精准、汇总金额绝对守恒 | 每次 PR 必跑，通过率 100% |
| **多租户安全隔离测试** | Pytest + 真实 PostgreSQL RLS | 构造租户 A/B 数据，模拟 JWT 篡改、ORM 漏加过滤条件、跨租户 DuckDB 并发任务与 AI 工具跨租户取证攻击 | 零跨租户数据泄露（0 容忍） |
| **AI 护栏与对抗测试** | Pytest + Mock LLM（注入幻觉/越权响应） | 模拟 LLM 编造不存在的 `record_id`、篡改调账金额超出差异额、尝试绕过审批直接写账 | 护栏 100% 拦截，且 HITL 前零写操作 |
| **故障注入与幂等测试** | Docker + Chaos Script | 重复上传同文件、并发 10 次触发同一对账任务、在 Stage 2 向 Worker 发送 `SIGKILL` 强制杀死后验证 Watchdog 自动恢复 | 恢复后结果与基准一致，无重复匹配与脏数据 |
| **性能与容量压测** | Locust + 百万级合成账单 | 订单 50 万行 + 支付 55 万行 + ERP 50 万行（含 1:N/N:1 混合）全流程导入与 DuckDB 对账耗时及内存峰值 | 全流程 < 3 分钟，单 Worker 内存峰值 < 2GB |

### 12.2 黄金数据集（Golden Dataset）必测业务场景清单

1. **标准 1:1 完全一致**：金额、状态均一致 → 闭环匹配。
2. **容差内匹配**：差额 `0.0100` 元（≤ 容差） → `TOLERANCE_MATCH`。
3. **超容差金额差异**：订单 `100.0000` vs 支付 `94.0000`（未扣手续费） → `AMOUNT_DIFF`。
4. **金额一致状态差异**：订单 `CANCELLED` vs 支付 `PAID` → `STATUS_DIFF`。
5. **1:N 拆分支付/部分退款**：1 笔 `500.0000` 订单 vs 支付宝 `300.0000` + 余额 `200.0000`；以及 1 订单 `500.0000` vs 支付 `+500.0000` 与部分退款 `-120.0000`。
6. **N:1 合单支付**：3 笔子订单（`100.0000` + `150.5000` + `49.5000`） vs 1 笔支付 `300.0000`。
7. **N:1 总额不等差异**：3 笔子订单合计 `300.0000` vs 合单支付 `290.0000`（漏计优惠券） → `AMOUNT_DIFF` 且完整关联 3+1 条流水。
8. **文件重复导入**：同一文件连续导入两次 → 第二次 `409 DUPLICATE_IMPORT`。
9. **行级精确重复 vs 业务键冲突重复**：同一批次内完全重复行被隔离记数；同单号不同金额行触发 `DUPLICATE_DATA` 异常。
10. **跨期 T+1 差异**：23:59:58 下单、次日 00:00:03 支付成功 → 识别为 `CROSS_PERIOD` 而非 `MISSING_RIGHT`。
11. **三方复合高危异常**：支付已退款 + ERP 已出库 → 标定 `CRITICAL` 级 `THREE_WAY_MISMATCH`。
12. **审批与重新复核闭环**：提交调账 → 申请人自批被 `SOD_VIOLATION_403` 拦截 → 主管/总监双人复核通过 → 执行复核后差异额归零、状态变 `CLOSED_VERIFIED`。

---

## 13. Docker 部署方案

### 13.1 容器服务拓扑

```mermaid
flowchart LR
    subgraph PublicNet["frontend_net (仅暴露 80/443)"]
        NGX["nginx\n(反向代理 + 静态前端托管)"]
    end

    subgraph InternalNet["backend_net (内部隔离网络，无公网端口)"]
        API["reconcilex-api\n(FastAPI + Uvicorn/Gunicorn)"]
        W1["worker-ingest\n(Celery q_ingest)"]
        W2["worker-reconcile\n(Celery q_reconcile + DuckDB)"]
        W3["worker-ai\n(Celery q_ai_analysis + LangGraph)"]
        W4["worker-reverify\n(Celery q_reverify)"]
        BEAT["celery-beat\n(Watchdog 定时探活)"]
        PG["postgres:16-alpine\n(主库 + RLS + Checkpointer)"]
        RD["redis:7-alpine\n(Broker + Lock + Cache)"]
    end

    NGX --> API
    API --> PG & RD
    W1 & W2 & W3 & W4 --> PG & RD
    BEAT --> RD & PG
```

### 13.2 Docker Compose 编排规范（核心设计要点）

- **镜像分层构建**：
  - `frontend`: 多阶段构建（Node 22 构建静态产物 → 拷贝至轻量 `nginx:alpine` 镜像）。
  - `backend`: 基于 `python:3.12-slim` 多阶段构建，使用非 root 用户（`appuser`）运行，API 与所有 Celery Worker 复用同一基础镜像以保证依赖与模型定义严格一致，仅通过 `command` 区分启动角色。
- **持久化卷与临时目录隔离**：
  - `pg_data:/var/lib/postgresql/data`（数据库持久化，配置定时 `pg_dump` / WAL 归档）。
  - `redis_data:/data`（开启 AOF 持久化 `appendonly yes`，防止宕机丢失在途 Celery 任务）。
  - `shared_storage:/app/storage`（API 与 Worker 共享的原始账单、标准化 Parquet 与阶段 Checkpoint 存储，按 `/{tenant_id}/` 分目录；生产环境 V1.1 可无缝切换至 S3 / MinIO）。
  - `duckdb_tmp`（挂载 `tmpfs` 或独立 SSD 卷给 `worker-reconcile` 专用于 DuckDB 磁盘溢出排序）。
- **资源限额与健康检查**：
  - 所有服务配置 `healthcheck`（API `/health/ready` 探测 DB+Redis，Postgres `pg_isready`，Redis `ping`，Celery `celery inspect ping`）。
  - 针对 `worker-reconcile` 配置显式内存上限（如 `mem_limit: 4g`）并在 DuckDB 连接中设置 `SET memory_limit='2GB'`、`SET threads=4`，防止单次超大数据量任务触发宿主机 OOM Killer。
- **密钥与配置安全**：
  - 敏感配置（`DATABASE_URL`、`JWT_SECRET_KEY`、`LLM_API_KEY`、`ENCRYPTION_KEY`）通过 `.env` / Docker Secrets 注入，严禁硬编码进入镜像或仓库。
  - PostgreSQL 与 Redis 严禁映射宿主机公网端口，仅在 `backend_net` 内部可达。
- **可观测性（V1.0 基础 + 后续增强）**：
  - 全链路 JSON 结构化日志（统一携带 `trace_id`、`tenant_id`、`job_id`）。
  - 选配 `celery-flower`（仅内网访问）监控各队列堆积与 Worker 心跳状态。

---

## 14. 四阶段开发计划

为确保风险可控、尽早产出可验证的业务闭环，整个项目按 **3 个 V1.0 核心交付阶段 + 1 个 V1.1/V2.0 扩展演进阶段** 推进：

### 阶段一：平台底座、多租户安全与数据标准化（预计 2 ~ 3 周 | V1.0）
- **核心目标**：打通“租户隔离 + 账单上传 + 映射清洗 + 幂等去重”全链路。
- **关键交付物**：
  1. Docker Compose 本地与测试环境一键编排；PostgreSQL 16 + Alembic 完整 18 表建表及 **RLS 行级安全策略**落地。
  2. JWT 认证、RBAC 角色权限、审计日志中间件与前端基础框架（Vue3 + TS + Pinia + `MoneyText` 精度组件）。
  3. 数据源配置、可视化字段/状态映射模板与前 50 行预览功能。
  4. 文件流式上传、SHA-256 重复导入拦截、`q_ingest` 异步 Pandas 清洗（全 `Decimal`）、行级去重与 PostgreSQL/Parquet 双写。
- **阶段验收标准（Exit Criteria）**：
  - 多租户 RLS 隔离自动化测试用例 100% 通过。
  - 重复上传同一文件准确拦截；含 10 万行的订单/支付/ERP 样例账单可在 30 秒内完成无精度损失标准化入库。

### 阶段二：确定性对账核心引擎与断点恢复（预计 3 周 | V1.0）
- **核心目标**：构建金融级准确、可恢复的 DuckDB 多阶段对账计算核心。
- **关键交付物**：
  1. 对账规则管理（容差、1:1 / 1:N / N:1 开关、跨期天数、状态兼容矩阵）。
  2. DuckDB 独立沙箱对账引擎：完整实现 Stage 0 ~ Stage 6（精确 1:1、关系键 1:N、关系键 N:1、可选约束子集和、跨期识别、三方链式联合视图）。
  3. 异常自动归类入库（缺失、重复、金额差、状态差、跨期、三方复合异常）与前端对账结果/异常工作台 UI。
  4. `q_reconcile` 阶段级 Checkpoint 持久化与 Celery Beat Watchdog 故障恢复机制。
- **阶段验收标准（Exit Criteria）**：
  - 12 类黄金数据集回归测试 100% 精准通过，账务总额守恒误差为 `0.0000`。
  - 强制杀死执行中 Worker 后，任务自动从 Checkpoint 恢复且最终结果与无故障运行完全一致。
  - 50 万行级压测达标（< 3 分钟，内存平稳）。

### 阶段三：LangGraph AI 归因、分级审批与复核闭环（预计 3 周 | V1.0 GA 上线）
- **核心目标**：引入受控 AI 辅助排查能力，完善人工授权审批与重新复核，达成 V1.0 生产可用标准。
- **关键交付物**：
  1. LangGraph 工作流开发（`PostgresSaver` 持久化 + 5 个租户隔离只读取证工具 + 确定性安全护栏 `policy_guardrail_check` + HITL 挂起机制）。
  2. 异常处置单发起、基于金额与风险的分级审批流、SoD 职责分离与高风险双人复核前端/后端完整实现。
  3. 确定性重新复核引擎（`q_reverify`），验证处置后差异归零并更新最终对账一致率。
  4. 对账汇总报表导出、不可篡改审计日志检索，以及全系统安全渗透与端到端 UAT 验收。
- **阶段验收标准（Exit Criteria）**：
  - AI 护栏对抗测试 100% 拦截越权与幻觉金额；AI 无法在未经人工审批的情况下改变任何账务状态。
  - 完成从“三方导入 → 自动对账 → AI 归因 → 人工双人审批 → 异常处置 → 重新复核 → 财务关账”全链路端到端演练，正式发布 **ReconcileX V1.0**。

### 阶段四：企业级自动化连接与智能化演进（持续迭代 | V1.1 ~ V2.0 后续扩展）
- **核心目标**：从“人工导数辅助核对”升级为“全自动持续对账与智能协同平台”。
- **关键演进内容**：
  1. **自动化数据接入**：主流支付渠道（微信/支付宝/银联）与 ERP（金蝶/用友/旺店通）API / SFTP 定时拉取连接器。
  2. **跨期自动滚存核销**：将已标记 `CROSS_PERIOD` 的挂账自动结转至次日/次月对账池完成自动平账。
  3. **AI 能力增强**：基于向量检索的租户专属 RAG 历史案例库、系统性故障异常自动聚类与批量归因、自然语言辅助配置对账规则。
  4. **外部协同与高可用**：钉钉/企业微信审批卡片推送、审批通过后安全回调 ERP 自动补单或生成财务凭证、多币种汇率支持、对象存储 S3/MinIO 与 Kubernetes 生产级弹性部署。

---

## 已确认决策记录（Review Decisions）

1. **金额精度与舍入规则**：全链路采用 `NUMERIC(18, 4)` + 银行家舍入（`ROUND_HALF_EVEN`）。
2. **三方对账基准模型**：V1.0 同步支持 `Order ↔ Payment`、`Order ↔ ERP`、`Payment ↔ ERP` 独立两方对账以及以订单号为轴心的 `THREE_WAY` 三方联合视图。
3. **LLM 模型接入策略**：采用“先开发、后接入”模式——完整实现 OpenAI-Compatible 模型网关与确定性 Mock/Rule-Fallback Provider，确保无外部 API Key 时也能完成全流程开发与护栏验证，后续配置环境变量即可无缝切换真实 LLM。
4. **默认分级审批阈值**：低风险单级审批 `≤ 10,000.00` 元；中风险单级审批+必传凭证 `10,000.01 ~ 50,000.00` 元；高风险双人复核（L1+L2）`> 50,000.00` 元。
5. **项目根目录**：`E:\ReconcileX`。
