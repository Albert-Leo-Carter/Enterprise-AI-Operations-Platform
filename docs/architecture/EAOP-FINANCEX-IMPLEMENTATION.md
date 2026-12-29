# EAOP Phase 4 业务应用 #3 — FinanceX 金融风控平台后端实现规范

- **服务名称**：`eaop-financex-api`
- **监听端口**：`8102`
- **源码目录**：`apps/financex/backend/`
- **研发分支**：`feature/financex`（基线 `origin/develop@9802925`）
- **逻辑数据库**：`eaop_financex`（独立 PG16 逻辑库，独立 `alembic_version = 0001_init_financex`，双非超管 `NOBYPASSRLS` 角色 `eaop_finx_owner` / `eaop_finx_app`）
- **Redis 前缀**：`eaop:finx:`（默认 Fail-Closed）

---

## 1. 总体分层与依赖合规性

FinanceX 位于 EAOP 三层架构的 **第三层（独立业务应用层 `apps/`）**，严格遵守 `EAOP-MODULE-BOUNDARY-AND-DEPENDENCY.md` 与 `EAOP-PG16-MODULE-INTEGRATION-CONTRACT.md`：

- **强制复用底座**：
  - `shared/platform_core`：`Session.after_begin` RLS 监听（`eaop_platform_core.rls`）、就绪探针评估（`eaop_platform_core.health`）、AI 出站与审计 PII 脱敏（`eaop_platform_core.redaction`）、外呼 SSRF 防护（`eaop_platform_core.ssrf`）。
  - `shared/iam_sdk`：RS256 JWKS 零信任验签、吊销检查、强制拦截 `X-Tenant-Id` 伪造与总部 `GROUP_HQ_SUPERVISORY_VIEW` 只读监管视图。
- **跨服务 HTTP 契约**：
  - 全部外呼均使用 `httpx.AsyncClient(trust_env=False, follow_redirects=False)` 并先执行短事务 `commit()` 与 SSRF 校验。
  - 高风险案件放行与授信解冻对接 `platform/approval`（`POST /api/v1/approvals/requests`，携带 `snapshot_payload` 与 `expected_snapshot_sha256`）。
  - AI 金融风控研判与合规报告对接 M3 `ai/model-gateway`（`POST /api/v1/ai/chat/completions`），无外网或上游异常时无缝降级至确定性风控规则引擎（`DETERMINISTIC_FALLBACK`）。

---

## 2. 四大金融风控核心领域（`/api/v1/finx/*`）

### 2.1 客户授信与多币种额度台账（`/api/v1/finx/credit-limits`）
- **多币种 `Decimal(18, 6)` 精确核算**：
  - 全链路使用 `app/core/money.py` 的 `Decimal` + `ROUND_HALF_EVEN`（银行家舍入）。
  - `Money.__add__` / `Money.__sub__` 严禁跨币种直接相加（抛出 `400 FINX_CURRENCY_MISMATCH`）；授信额度汇总严格按币种分组输出 `totals_by_currency`。
- **并发防超额占用**：
  - `_utilize_under_lock()` 在 PG16 上使用 `SELECT ... FOR UPDATE` 行锁，配合 Redis 7 `eaop:finx:credit:lock:*` 分布式锁（Lua 安全释放）与进程内锁，并在锁内完成 `await session.commit()`，杜绝并发超额放款（超额返回 `409 FINX_CREDIT_LIMIT_EXCEEDED`）。
- **冻结 / 吊销全链路阻断与解冻审批**：
  - 冻结（`FROZEN`）或吊销（`REVOKED`，终态不可逆）后，立即全链路阻断新放款申请与历史 `DRAFT` 草稿提交（`409 FINX_CREDIT_LINE_BLOCKED`）。
  - 申请解冻生成规范化 SHA-256 快照并可外呼集团审批中心；审批决策强制校验 SoD 异人复核（`403 FINX_SOD_VIOLATION`）与 `expected_snapshot_sha256` 一致性（`409 FINX_SNAPSHOT_MISMATCH`）。
- **不可变额度流水**：所有授信授予、占用、释放、冻结、解冻、吊销均写入 `finx_credit_limit_ledger`（PG16 `BEFORE UPDATE OR DELETE` Append-Only 触发器保护）。

### 2.2 实时交易风控规则与反欺诈评分（`/api/v1/finx/risk-rules`、`/api/v1/finx/transactions/evaluate`）
- **版本化风控规则**：支持 `SINGLE_TXN_LIMIT`（单笔同币种限额）、`VELOCITY_WINDOW`（时间窗口频次）、`BLACKLIST`（对手方/账号/客户/国家黑名单）、`CROSS_CURRENCY_COUNTERPARTY`（跨币种异常/高危国家地区），同规则码发布新版本自动递增版本号并停用旧激活版本。
- **`Idempotency-Key` 防重评估**：同键同负载幂等回放（`idempotent_replay: true`），同键异负载返回 `409 FINX_IDEMPOTENCY_CONFLICT`。
- **确定性评分与自动建案**：按规则权重计算 0.00–100.00 风险分并输出 `ALLOW` / `MANUAL_REVIEW` / `BLOCK`；命中 `BLOCK` 或 `MANUAL_REVIEW` 时自动生成 `finx_risk_alerts` 预警与 `finx_risk_cases` 风险案件。

### 2.3 风险案件处置与集团审批对接（`/api/v1/finx/cases`、`/api/v1/finx/alerts`）
- **强制回执核验门禁（禁止无回执直接结案）**：
  - 结案接口 `POST /api/v1/finx/cases/{case_id}/close` 强制校验 `receipt_verified == True` 且存在有效拦截/核销/放行回执，否则返回 `409 FINX_RECEIPT_REQUIRED`。
  - 挂载回执接口 `POST /api/v1/finx/cases/{case_id}/attach-receipt` 强校验回执币种、金额容差（默认 `0.010000`）与 64 位 SHA-256 摘要，不匹配返回 `409 FINX_RECEIPT_MISMATCH`。
- **集团审批中心契约（SHA-256 + SoD 403）**：
  - 高风险放行（`POST /api/v1/finx/cases/{case_id}/request-release`）生成规范化业务快照 SHA-256 并在短事务提交后外呼集团审批中心；审批决策（`POST /api/v1/finx/cases/{case_id}/approval-decision`）强制校验异人复核（`403 FINX_SOD_VIOLATION`）与快照一致性（`409 FINX_SNAPSHOT_MISMATCH`）。

### 2.4 AI 智能风控研判与合规报告（`/api/v1/finx/ai-assessments`）
- **短事务提交 + 强制出站脱敏**：先在短读事务内采集授信/交易/案件/告警上下文并执行 `await session.commit()`；随后强制通过 `eaop_platform_core.redaction.mask_pii_dict` 与 `redact_sensitive_text` 脱敏手机号、邮箱、银行卡号、API Key 与 JWT 后，再经 SSRF 校验外呼 M3 Model Gateway。
- **确定性无缝降级**：当 `MODEL_GATEWAY_BASE_URL` 未配置、网络不可达或上游返回非 200 时，无缝降级至确定性金融风控与合规报告引擎（`source_mode = "DETERMINISTIC_FALLBACK"`）。

---

## 3. 数据库表清单（10 表全量 PG16 FORCE RLS + 2 张 Append-Only 表）

| 序号 | 表名 | 所属领域 | PG16 FORCE RLS | Append-Only 触发器 |
|---:|---|---|---:|---:|
| 1 | `finx_credit_limits` | 客户多币种授信额度 | 是 | — |
| 2 | `finx_credit_limit_ledger` | 授信额度变动流水 | 是 | **是 (`BEFORE UPDATE OR DELETE`)** |
| 3 | `finx_credit_drawdowns` | 授信放款/提款草稿与记录 | 是 | — |
| 4 | `finx_risk_rules` | 版本化实时风控规则 | 是 | — |
| 5 | `finx_blacklist_entries` | 反欺诈黑名单库 | 是 | — |
| 6 | `finx_transaction_evaluations` | 实时交易评估与幂等表 | 是 | — |
| 7 | `finx_risk_alerts` | 风险预警记录 | 是 | — |
| 8 | `finx_risk_cases` | 风险案件与回执/审批表 | 是 | — |
| 9 | `finx_ai_assessments` | AI 风控研判与合规报告 | 是 | — |
| 10 | `finx_audit_events` | 安全与业务审计日志 | 是 | **是 (`BEFORE UPDATE OR DELETE`)** |

---

## 4. 运维、可观测与容器基线

- **探针与指标**：`GET /health/live`（200）、`GET /health/ready`（PG16 `SELECT 1` + Redis 真实 `PING`，按 `HEALTH_REQUIRE_REDIS` 语义返回 200/503）、`GET /metrics`（`eaop_finx_*` Prometheus 指标）。
- **非 root 容器**：`apps/financex/backend/Dockerfile` 使用 `python:3.12-slim-bookworm`，创建 UID/GID `10001` 非 root 用户 `appuser`，暴露端口 `8102`。
- **CI 门禁**：`.github/workflows/ci-financex.yml` 包含 3 个强门禁 Job（0 `continue-on-error`）：单测与 Alembic 往返、真实 `postgres:16-bookworm` + `redis:7-alpine` 集成门禁、非 root Docker 构建检查。
