# EAOP Phase 4 业务应用 #3 — FinanceX 金融风控平台后端全栈验收报告

- **验收分支**：`feature/financex`（基于 `origin/develop@9802925`）
- **交付范围**：`apps/financex/backend/`、`.github/workflows/ci-financex.yml`、`docs/architecture/EAOP-FINANCEX-IMPLEMENTATION.md`、`docs/audit/EAOP-FINANCEX-ACCEPTANCE.md`
- **日期**：2026-12-30

---

## 1. 并行防冲突红线核查

本次提交严格限定于 FinanceX 专属目录、专属 CI 与专属文档，**零修改**以下受保护路径：
- `apps/supplychainx/`、`apps/eaop-console/`、`README.md`、`data/`、`platform/`、`ai/`、`shared/`、`infrastructure/`、`apps/reconcilex/`、`apps/iam-admin/`、`tests/scripts/`。

---

## 2. 自动化测试与迁移验证结果

### 2.1 本地 Alembic 往返验证（SQLite）
```text
alembic upgrade head      -> 0001_init_financex (PASS)
alembic downgrade base    -> base (PASS)
alembic upgrade head      -> 0001_init_financex (PASS)
```

### 2.2 本地全量单测与安全测试（`pytest -v -rs`）
- **运行环境**：Windows 11 / Python 3.11.9 / pytest 9.2.0
- **实测结果**：**`11 passed, 2 skipped`（0 failed，0 warnings，耗时 5.10s）**

| 测试套件 | 用例名称 | 覆盖验收项 | 结果 |
|---|---|---|---|
| `test_credit_limits.py` | `test_money_forbids_cross_currency_addition_and_uses_bankers_rounding` | `Decimal(18,6)` 银行家舍入、严禁跨币种直接相加、按币种分组汇总 | **PASS** |
| `test_credit_limits.py` | `test_concurrent_credit_drawdown_prevents_over_utilization` | 10 并发放款扣减（需求 150 vs 额度 50）精确成交 3 笔、拒绝 7 笔、可用余额 `5.000000` 零超额 | **PASS** |
| `test_credit_limits.py` | `test_freeze_revoke_blocks_new_drawdowns_and_old_draft_submission_and_unfreeze_sod` | 冻结/吊销阻断新放款与旧 `DRAFT` 提交（409）、吊销终态不可逆、解冻集团审批 SHA-256 与 SoD 403 | **PASS** |
| `test_risk_rules_and_transactions.py` | `test_versioned_rules_idempotency_and_realtime_antifraud_scoring` | 版本化规则（单笔限额/频次窗口/黑名单）、`Idempotency-Key` 幂等回放与冲突 409、确定性评分与自动建案 | **PASS** |
| `test_cases_and_approvals.py` | `test_case_forbids_close_without_receipt_and_enforces_group_approval_sod` | 无回执禁结案（`409 FINX_RECEIPT_REQUIRED`）、回执金额核验、高风险放行集团审批外呼、SHA-256 校验与 SoD 403 | **PASS** |
| `test_ai_assessments.py` | `test_ai_assessment_outbound_pii_redaction_to_model_gateway` | 短事务提交后强制 PII/密钥脱敏（邮箱、手机、银行卡、API Key 零泄露）再外呼 M3 Model Gateway | **PASS** |
| `test_ai_assessments.py` | `test_ai_assessment_deterministic_fallback_and_ssrf_block` | 上游 503 无缝降级确定性风控合规引擎（`DETERMINISTIC_FALLBACK`）+ SSRF 拦截 `169.254.169.254` | **PASS** |
| `test_security_and_isolation.py` | `test_cross_tenant_spoofing_isolation_and_hq_readonly` | 缺失 JWT 401、伪造 `X-Tenant-Id` 403、跨租户隔离、HQ 监管跨子公司只读与写操作 403 阻断 | **PASS** |
| `test_security_and_isolation.py` | `test_request_body_size_guard_and_trace_id_propagation` | 请求体超限 413 防护与 `X-Trace-Id` 透传 | **PASS** |
| `test_health_and_live_pg16_redis7.py` | `test_health_live_ready_and_prometheus_metrics` | `/health/live`、`/health/ready`（200 & `HEALTH_REQUIRE_REDIS=true` 503）、`/metrics` (`eaop_finx_*`) | **PASS** |
| `test_health_and_live_pg16_redis7.py` | `test_redis_coordinator_prefix_and_fail_closed_unit` | `eaop:finx:` 前缀强校验与不可达 Redis 默认 Fail-Closed 503 | **PASS** |
| `test_health_and_live_pg16_redis7.py` | `test_live_pg16_force_rls_hq_scope_and_append_only` | 真实 PG16 `NOBYPASSRLS` 10 表 `FORCE RLS` + HQ 只读 + Append-Only 触发器 | **SKIPPED（本地无 PG16，由 CI 强门禁执行）** |
| `test_health_and_live_pg16_redis7.py` | `test_live_redis7_credit_lock_and_prefix_isolation` | 真实 Redis 7 `eaop:finx:` 分布式锁与 Lua 释放 | **SKIPPED（本地无 Redis 7，由 CI 强门禁执行）** |

---

## 3. 诚实标注未在本地实测项与 CI 强门禁

- 本机 Windows 工作站未安装 Docker / PostgreSQL 16 / Redis 7，因此以下三项在本地标注为 `NOT TESTED LOCALLY`，已全部纳入 `.github/workflows/ci-financex.yml`（`0 continue-on-error`，`EAOP_REQUIRE_LIVE_PG16=1`），在推送 `origin/feature/financex` 后由 GitHub Actions 自动执行真实容器验证：
  1. 真实 `postgres:16-bookworm` `NOBYPASSRLS` 角色（`eaop_finx_owner` / `eaop_finx_app`）、10 表 `FORCE RLS`、HQ 只读视图写拒绝、`finx_credit_limit_ledger` 与 `finx_audit_events` Append-Only 触发器。
  2. 真实 `redis:7-alpine` `eaop:finx:` 分布式锁与 Fail-Closed 门禁。
  3. `apps/financex/backend/Dockerfile` 非 root（UID 10001）镜像构建检查。
- 生产容器与 `E:\ReconcileX` 全程零触碰，未合并 `develop` 或 `main`。
