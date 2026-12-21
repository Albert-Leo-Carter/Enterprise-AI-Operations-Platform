# EAOP 统一数据平台架构（Data Platform Architecture）

> 本文档定义 EAOP 集团级数据采集、标准化、高性能计算与冷热分层治理架构，明确标注 **已实现** 与 **未来规划** 范围。

---

## 1. 数据流转全景图

```mermaid
flowchart LR
    subgraph SRC["多源异构业务系统"]
        S1["电商订单系统 OMS"]
        S2["支付渠道（支付宝/微信/银行）"]
        S3["ERP 业财系统（金蝶/用友/SAP）"]
        S4["未来扩展业务源（WMS/MES/CRM）<br/>【未来规划】"]
    end

    subgraph ING["数据接入与标准化层（data/integration · data/quality）"]
        CONN["手工上传 / SFTP 定时拉取 / HTTP API 分页 / HMAC Webhook<br/>【已实现于 ReconcileX】"]
        STD["字段映射模板 + 50 行试跑 + Decimal 银行家舍入<br/>SHA-256 批次防重 + 复合业务键去重 + 错误行隔离<br/>【已实现于 ReconcileX】"]
    end

    subgraph COMP["存储与计算层"]
        PG["PostgreSQL 16（OLTP 核心账本）<br/>TEMP TABLE + COPY 批量入库 · FORCE RLS · Append-Only<br/>【已实现】"]
        DK["DuckDB（OLAP 嵌入式确定性计算）<br/>1:1 / 1:N / N:1 / 三方联合 / 50 万行 < 3 分钟<br/>【已实现】"]
        CH["ClickHouse / 数据湖仓（千万级分析扩展口）<br/>AnalyticsRepository 抽象已预留 · 接入 【未来规划】"]
    end

    subgraph GOV["数据治理与归档层（data/governance · data/lineage · data/metadata）"]
        COLD["ZSTD Parquet 冷归档 + 闭环守卫 + DuckDB 0.0000 三重校验<br/>【已实现于 ReconcileX】"]
        CAT["集团元数据目录 / 字段级血缘 / 数据质量中心<br/>【未来规划】"]
    end

    S1 & S2 & S3 --> CONN --> STD
    S4 -.-> CONN
    STD --> PG
    STD --> DK
    PG <--> DK
    PG -. 读写分析接口抽象 .-> CH
    PG --> COLD
    COLD -.-> CAT
```

---

## 2. 已实现的数据工程能力（ReconcileX V1.2.1 实测基准）

1. **多协议自动化接入（V1.2）**：
   - 支持 CSV / XLSX / JSON 手工上传与前 50 行不入库试跑预览；
   - 支持 **SFTP 定时拉取**（SSH 私钥/密码、主机公钥指纹固定防 MITM、防路径穿越）、**HTTP API 分页同步**（内置 SSRF 内网地址阻断与逐页断点续拉）、**HMAC-SHA256 签名 Webhook**（`±300s` 防重放与事件幂等键）。
2. **金融级标准化与幂等质量防线**：
   - 全链路金额采用 `NUMERIC(18, 4)` 与 Python `Decimal` 银行家舍入（`ROUND_HALF_EVEN`）；
   - 组合唯一性隔离 `tenant_id + data_source_id + trans_type + business_key`，支持订单头级（`HEADER`）与 ERP 一单多行明细级（`LINE` + `line_key`）粒度；
   - 重复记录不静默覆盖，自动隔离并进入重复数据异常处理流程；格式错误行落盘 `import_row_errors` 可追溯核查。
3. **高吞吐入库与确定性引擎实测表现（PG16 + DuckDB 实机压测）**：
   - 采用兼容 `FORCE RLS` 的会话级 `TEMP TABLE + psycopg3 COPY FROM STDIN + INSERT ... SELECT` 批量写入；
   - 50.6 万行两方对账实测 **`144.14s`（< 3 分钟 PRD 目标）**，峰值内存 `969.7 MB`（< 2 GB），金额守恒差额严格为 `0.0000`；30.25 万行三方联合对账 `50.40s`。
4. **冷热分层治理（V1.2.1）**：
   - 已闭环批次支持定时/手动 **ZSTD Parquet 冷归档**（实测相对 PG16 表空间压缩比约 `9.5x ~ 10.8x`）；
   - 强制执行闭环守卫（存在未闭环异常、在途挂账或运行中任务禁止归档），归档后经 DuckDB 三重校验（SHA-256 + 行数 + `0.0000` 金额守恒），且绝不修改 PG16 只追加原始流水表。

---

## 3. 未来规划能力（`data/` 集团数据平台）

- **`data/integration/`**：将 ReconcileX 的连接器框架抽离为集团通用数据连接器中心，扩展对象存储（S3/OSS）、消息队列（Kafka）与数据库 CDC。
- **`data/governance/`**：集团统一冷归档对象存储后端（S3/MinIO）、生命周期策略与自动化合规销毁审批。
- **`data/quality/`**：跨业务系统数据质量规则引擎、异常波动告警与质量评分卡。
- **`data/lineage/` & `data/metadata/`**：集团主数据标准 Schema 中心与端到端字段级血缘可视化；当单租户数据突破千万/亿级时，通过已预留的 `AnalyticsRepository` 抽象无缝接入 ClickHouse 只读分析引擎。
