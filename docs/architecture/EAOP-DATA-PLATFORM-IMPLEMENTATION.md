# EAOP Phase 4 企业统一数据平台实现规范（`data/`）

**文档版本**：v1.0（Phase 4 `feature/data-platform`）  
**服务标识**：`eaop-data-platform-api`（统一 FastAPI 服务，端口 `8093`）  
**独立逻辑库**：PostgreSQL 16 `eaop_data`（`NOBYPASSRLS` 角色 `eaop_data_owner` / `eaop_data_app`，独立 Alembic 迁移链 `0001_init_data_platform`）  
**Redis 命名空间**：`eaop:data:`（默认 Fail-Closed）

---

## 1. 架构定位与模块边界

严格遵循 [`EAOP-MODULE-BOUNDARY-AND-DEPENDENCY.md`](EAOP-MODULE-BOUNDARY-AND-DEPENDENCY.md) 与 [`EAOP-PG16-MODULE-INTEGRATION-CONTRACT.md`](EAOP-PG16-MODULE-INTEGRATION-CONTRACT.md)：

- **零反向依赖**：`data/` 仅复用 `shared/platform_core`（`rls`、`health`、`redaction`、`ssrf`）与 `shared/iam_sdk`（RS256 JWKS 验签），严禁 import `apps/*` 或直连业务应用数据库。
- **五大子域高内聚统一运行时**：
  1. **`data/integration/`（`/api/v1/data/integrations/*`）**：跨系统 SFTP/HTTP/DB 连接器登记、SSRF 阻断、SFTP Host Key 指纹强校验（防 MITM）、MultiFernet 凭证加密，以及确定性幂等同步任务（外呼前强制短事务 `commit()` 且 `httpx.AsyncClient(trust_env=False, follow_redirects=False)`）。
  2. **`data/metadata/`（`/api/v1/data/metadata/*`）**：企业统一数据资产目录（库/Schema/表/字段、敏感分级与 PII 标签、业务负责人、版本变更快照追踪与多条件检索）。
  3. **`data/governance/`（`/api/v1/data/governance/*`）**：字段分级分类策略、脱敏规则（原生复用 `eaop_platform_core.redaction`）、跨租户数据共享策略评估（ALLOW/DENY + 字段白名单 + 有效期校验）与不可篡改治理审计日志。
  4. **`data/quality/`（`/api/v1/data/quality/*`）**：可执行数据质量规则引擎（`COMPLETENESS` / `UNIQUENESS` / `RANGE` / `REGEX` / `DECIMAL_PRECISION` `Decimal(18, 6)`）、DuckDB 嵌入式探查执行器（`DuckDBAnalyticsRepository`）与质量评分报告，预留 `AnalyticsRepository` 抽象接口与 `ClickHouseAnalyticsRepository` 扩展口以便未来千万级分析平滑接入 ClickHouse。
  5. **`data/lineage/`（`/api/v1/data/lineage/*`）**：表级（`TABLE`）与字段级（`FIELD`）血缘 DAG 登记、严格防环检测（自环及传递环返回 `409 DATA_LINEAGE_CYCLE_DETECTED`）、下游影响面分析（Impact Analysis）与上游溯源查询（Provenance）。

---

## 2. 数据库隔离与安全基线（继承 `v3.5.0-qsr`）

### 2.1 13 张核心表清单（100% PG16 `FORCE RLS`）

| 子域 | 表名 | FORCE RLS | HQ 只读监管 | Append-Only 触发器 |
| --- | --- | :---: | :---: | :---: |
| Integration | `data_connectors` | YES | SELECT ONLY | - |
| Integration | `data_sync_runs` | YES | SELECT ONLY | - |
| Metadata | `data_assets` | YES | SELECT ONLY | - |
| Metadata | `data_asset_fields` | YES | SELECT ONLY | - |
| Metadata | `data_asset_versions` | YES | SELECT ONLY | - |
| Governance | `data_classification_policies` | YES | SELECT ONLY | - |
| Governance | `data_masking_rules` | YES | SELECT ONLY | - |
| Governance | `data_share_policies` | YES | SELECT ONLY | - |
| Governance | `data_governance_audit_events` | YES | SELECT ONLY | **YES (`BEFORE UPDATE OR DELETE`)** |
| Quality | `data_quality_rules` | YES | SELECT ONLY | - |
| Quality | `data_quality_run_logs` | YES | SELECT ONLY | **YES (`BEFORE UPDATE OR DELETE`)** |
| Lineage | `data_lineage_nodes` | YES | SELECT ONLY | - |
| Lineage | `data_lineage_edges` | YES | SELECT ONLY | - |

### 2.2 关键安全护栏

- **Session 事务级 RLS 重施**：通过 `shared/platform_core` 的 `register_after_begin_rls_listener` + `app.hq_supervisory_scope` 监听器，确保跨事务 `commit()/refresh()` 不会丢失租户上下文。
- **零信任鉴权**：通过 `shared/iam_sdk` 完成 RS256 验签，严格拦截 `X-Tenant-Id` 伪造（返回 `403`）；总部监管角色（`GROUP_HQ_SUPERVISORY_VIEW`）仅授予只读权限并在 DB RLS 层双重封锁写操作。
- **Redis Fail-Closed**：`DataRedisCoordinator` 强制要求 `eaop:data:` 前缀，配置 `REDIS_URL` 后遇连接/认证异常默认 Fail-Closed 返回 `503`，释放租约采用 Lua 原子 compare-and-delete。
- **非 root 容器化**：`data/Dockerfile` 使用 UID `10001`（`appuser`），打包 `shared/iam_sdk`、`shared/platform_core` 与 `data/` 五大子域，暴露端口 `8093` 与 `/health/live`、`/health/ready`、`/metrics`。

---

## 3. API 契约总览

| 前缀 | 关键端点 | 权限要求 |
| --- | --- | --- |
| `/api/v1/data/integrations` | `POST/GET /connectors`、`GET /connectors/{id}`、`POST /connectors/{id}/sync`、`GET /sync-runs` | `data:integration:{read,manage,execute}` |
| `/api/v1/data/metadata` | `POST/GET /assets`、`GET/PUT /assets/{id}`、`GET /assets/{id}/versions` | `data:metadata:{read,manage}` |
| `/api/v1/data/governance` | `POST/GET /classification-policies`、`POST /masking-rules`、`POST /masking/preview`、`POST /share-policies`、`POST /share-policies/evaluate`、`GET /audit-events` | `data:governance:{read,manage}` |
| `/api/v1/data/quality` | `POST/GET /rules`、`POST /evaluate`、`GET /runs` | `data:quality:{read,manage,execute}` |
| `/api/v1/data/lineage` | `POST /nodes`、`POST /edges`、`GET /nodes/{id}/impact`、`GET /nodes/{id}/provenance` | `data:lineage:{read,manage}` |
| 运维探针 | `GET /health/live`、`GET /health/ready`（PG16 + Redis，失败返回 `503`）、`GET /metrics` | 内部探针/观测 |
