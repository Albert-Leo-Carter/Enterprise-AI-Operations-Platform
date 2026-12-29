# EAOP Phase 4 业务应用 #2 — SupplyChainX 后端全栈验收报告

- **验收分支**：`feature/supplychainx`（基于 `origin/develop@3bf715f`）
- **交付范围**：`apps/supplychainx/backend/`、`.github/workflows/ci-supplychainx.yml`、`docs/architecture/EAOP-SUPPLYCHAINX-IMPLEMENTATION.md`、`docs/audit/EAOP-SUPPLYCHAINX-ACCEPTANCE.md`
- **日期**：2026-12-29

---

## 1. 并行防冲突红线核查

本次提交严格限定于 SupplyChainX 专属目录、专属 CI 与专属文档，**零修改**以下受保护路径：
- `apps/eaop-console/`、`README.md`、`data/`、`platform/`、`ai/`、`shared/`、`infrastructure/`、`apps/reconcilex/`、`apps/iam-admin/`、`tests/scripts/`。

---

## 2. 自动化测试与迁移验证结果

### 2.1 本地 Alembic 往返验证（SQLite）
```text
alembic upgrade head      -> 0001_init_supplychainx (PASS)
alembic downgrade base    -> base (PASS)
alembic upgrade head      -> 0001_init_supplychainx (PASS)
```

### 2.2 本地全量单测与安全测试（`pytest -v -rs`）
- **运行环境**：Windows 11 / Python 3.11.9 / pytest 9.2.0
- **实测结果**：**`12 passed, 2 skipped`（0 failed，0 warnings，耗时 7.12s）**

| 测试套件 | 用例名称 | 覆盖验收项 | 结果 |
|---|---|---|---|
| `test_suppliers.py` | `test_supplier_lifecycle_blacklist_fsm_and_po_blocking` | 供应商资质评分、黑名单状态机、停用/拉黑后阻断新 PO、杜绝复活旧 DRAFT/PENDING PO | **PASS** |
| `test_procurement.py` | `test_money_forbids_cross_currency_addition` | `Decimal(18,6)` 银行家舍入、严禁跨币种直接相加、按币种分组汇总 | **PASS** |
| `test_procurement.py` | `test_multi_currency_po_idempotency_approval_sod_and_three_way_match` | 多币种精确算税、`Idempotency-Key` 防重/冲突 409、集团审批契约外呼、SHA-256 快照校验、SoD 异人复核 403、PO/Receipt/Invoice 三单匹配 | **PASS** |
| `test_inventory_and_alerts.py` | `test_concurrent_inventory_deduction_prevents_overselling` | 10 并发扣减（需求 150 vs 库存 50）精确成交 3 笔、拒绝 7 笔、余额 `5.000000` 零超卖 | **PASS** |
| `test_inventory_and_alerts.py` | `test_safety_stock_stockout_and_slow_moving_alert_detection` | 缺货（`STOCKOUT`）、低于安全库存（`BELOW_SAFETY_STOCK`）、120 天呆滞（`SLOW_MOVING`）预警检测与去重/关闭 | **PASS** |
| `test_inventory_and_alerts.py` | `test_inventory_reserve_release_and_available_qty_guard` | 库存预占（`RESERVE`）、释放（`RELEASE`）与可用量守卫 | **PASS** |
| `test_risk_assessments.py` | `test_risk_assessment_outbound_pii_redaction_to_model_gateway` | M3 Model Gateway 外呼前强制 PII/密钥脱敏（手机、邮箱、银行卡、API Key 零泄露）与短事务提交 | **PASS** |
| `test_risk_assessments.py` | `test_risk_assessment_deterministic_fallback_and_ssrf_block` | 上游 503 无缝降级确定性规则引擎 + SSRF 拦截 `169.254.169.254` | **PASS** |
| `test_security_and_isolation.py` | `test_cross_tenant_spoofing_isolation_and_hq_readonly` | 缺失 Token 401、伪造 `X-Tenant-Id` 403、跨租户隔离、HQ 监管只读跨子公司查询与写操作 403 阻断 | **PASS** |
| `test_security_and_isolation.py` | `test_request_body_size_guard_and_trace_id_propagation` | 请求体超限 413 防护与 `X-Trace-Id` 透传 | **PASS** |
| `test_health_and_live_pg16_redis7.py` | `test_health_live_ready_and_prometheus_metrics` | `/health/live`、`/health/ready`（200 & `HEALTH_REQUIRE_REDIS=true` 503）、`/metrics` (`eaop_scx_*`) | **PASS** |
| `test_health_and_live_pg16_redis7.py` | `test_redis_coordinator_prefix_and_fail_closed_unit` | `eaop:scx:` 前缀强校验与不可达 Redis 默认 Fail-Closed 503 | **PASS** |
| `test_health_and_live_pg16_redis7.py` | `test_live_pg16_force_rls_hq_scope_and_append_only` | 真实 PG16 `NOBYPASSRLS` 11 表 `FORCE RLS` + HQ 只读 + Append-Only 触发器 | **SKIPPED（本地无 PG16，由 CI 强门禁执行）** |
| `test_health_and_live_pg16_redis7.py` | `test_live_redis7_inventory_lock_and_prefix_isolation` | 真实 Redis 7 `eaop:scx:` 分布式锁与 Lua 释放 | **SKIPPED（本地无 Redis 7，由 CI 强门禁执行）** |

---

## 3. 诚实标注未在本地实测项与 CI 强门禁

- 本机 Windows 工作站未安装 Docker / PostgreSQL 16 / Redis 7，因此以下三项在本地标注为 `NOT TESTED LOCALLY`，已全部纳入 `.github/workflows/ci-supplychainx.yml`（`0 continue-on-error`，`EAOP_REQUIRE_LIVE_PG16=1`），在推送 `origin/feature/supplychainx` 后由 GitHub Actions 自动执行真实容器验证：
  1. 真实 `postgres:16-bookworm` `NOBYPASSRLS` 角色（`eaop_scx_owner` / `eaop_scx_app`）、11 表 `FORCE RLS`、HQ 只读视图写拒绝、`scx_inventory_ledger` 与 `scx_audit_events` Append-Only 触发器。
  2. 真实 `redis:7-alpine` `eaop:scx:` 分布式锁与 Fail-Closed 门禁。
  3. `apps/supplychainx/backend/Dockerfile` 非 root（UID 10001）镜像构建检查。
- 生产容器与 `E:\ReconcileX` 全程零触碰，未合并 `develop` 或 `main`。
