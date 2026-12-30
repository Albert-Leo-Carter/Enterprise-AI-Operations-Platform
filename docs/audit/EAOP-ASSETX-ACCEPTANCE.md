# EAOP Phase 4 业务应用 #5（收官业务应用）— AssetX 企业资产管理平台后端全栈验收报告

- **验收分支**：`feature/assetx`（基于 `origin/develop@9ddfe07`，`v4.1.0-go-dualstack`）
- **交付范围**：`apps/assetx/backend/`、`.github/workflows/ci-assetx.yml`、`docs/architecture/EAOP-ASSETX-IMPLEMENTATION.md`、`docs/audit/EAOP-ASSETX-ACCEPTANCE.md`
- **日期**：2026-12-30

---

## 1. 并行防冲突红线核查

本次提交严格限定于 AssetX 专属目录、专属 CI 与专属文档，**零修改**以下受保护路径：
- `apps/industrialx/`、`apps/financex/`、`apps/supplychainx/`、`apps/eaop-console/`、`README.md`、`data/`、`platform/`、`ai/`、`shared/`、`infrastructure/`、`tests/scripts/`、`apps/reconcilex/`、`apps/iam-admin/`。

---

## 2. 自动化测试与迁移验证结果

### 2.1 本地 Alembic 往返验证（SQLite）
```text
alembic upgrade head      -> 0001_init_assetx (PASS)
alembic downgrade base    -> base (PASS)
alembic upgrade head      -> 0001_init_assetx (PASS)
```

### 2.2 本地全量单测与安全测试（`pytest -v -rs`）
- **运行环境**：Windows 11 / Python 3.11.9 / pytest 9.2.0
- **实测结果**：**`11 passed, 2 skipped`（0 failed，0 warnings，耗时 5.32s）**

| 测试套件 | 用例名称 | 覆盖验收项 | 结果 |
|---|---|---|---|
| `test_assets_and_disposal_block.py` | `test_asset_state_machine_and_disposed_blocks_checkout_transfers_and_old_drafts` | 资产主数据建账、状态机（`IN_USE\|IDLE\|MAINTENANCE\|DISPOSED`）、报废终态不可逆、全链路阻断新领用/调拨与旧 `DRAFT` 提交（`409 ASSETX_ASSET_DISPOSED`） | **PASS** |
| `test_depreciation_and_multicurrency.py` | `test_money_forbids_cross_currency_addition_and_uses_bankers_rounding` | `Decimal(18, 6)` `ROUND_HALF_EVEN` 银行家舍入、严禁跨币种直接相加/相减（`400 ASSETX_CURRENCY_MISMATCH`）、按币种分组汇总 | **PASS** |
| `test_depreciation_and_multicurrency.py` | `test_depreciation_straight_line_double_declining_multicurrency_and_idempotency` | 直线法与双倍余额递减法确定性计提、多币种分币种汇总、按账期 `Idempotency-Key` 同载荷 200 幂等重放、异载荷 409 冲突拦截、报废资产计提阻断（`409 ASSETX_ASSET_DISPOSED`） | **PASS** |
| `test_transfers_disposals_and_approvals.py` | `test_high_value_transfer_group_approval_sod_snapshot_and_handover_receipt_gate` | 高价值跨部门调拨对接集团审批中心、SHA-256 快照一致性校验（`409 ASSETX_SNAPSHOT_MISMATCH`）、SoD 异人复核（`403 ASSETX_SOD_VIOLATION`）、无实物交接回执禁结案（`409 ASSETX_HANDOVER_RECEIPT_REQUIRED`） | **PASS** |
| `test_transfers_disposals_and_approvals.py` | `test_disposal_currency_mismatch_sod_receipt_gate_and_permanent_disposal` | 资产处置跨币种收益校验（`400 ASSETX_CURRENCY_MISMATCH`）、SoD 403、无处置回执禁结案（`409 ASSETX_HANDOVER_RECEIPT_REQUIRED`）、结案后主资产永久流转至不可逆 `DISPOSED` | **PASS** |
| `test_inventories_and_ai_insights.py` | `test_inventory_discrepancies_and_ai_outbound_redaction_to_model_gateway` | 实物盘点差异记录与核销、短事务 `commit()` 后强制 PII/密钥脱敏（保管人邮箱、手机号、API Key 零泄露）外呼 M3 Model Gateway | **PASS** |
| `test_inventories_and_ai_insights.py` | `test_ai_insight_deterministic_fallback_and_ssrf_block` | 上游 503 无缝降级至确定性规则引擎（`DETERMINISTIC_FALLBACK`）+ SSRF 拦截 `169.254.169.254`（`400 ASSETX_SSRF_BLOCKED`） | **PASS** |
| `test_security_and_isolation.py` | `test_cross_tenant_spoofing_isolation_and_hq_readonly` | 缺失 JWT 401、伪造 `X-Tenant-Id` 403、跨租户隔离、总部 `GROUP_HQ_SUPERVISORY_VIEW` 只读监管与写操作 403 阻断 | **PASS** |
| `test_security_and_isolation.py` | `test_request_body_size_guard_and_trace_id_propagation` | 请求体超限 413 防护与 `X-Trace-Id` 透传 | **PASS** |
| `test_health_and_live_pg16_redis7.py` | `test_health_live_ready_and_prometheus_metrics` | `/health/live`、`/health/ready`（200 & `HEALTH_REQUIRE_REDIS=true` 503）、`/metrics`（`eaop_assetx_*`） | **PASS** |
| `test_health_and_live_pg16_redis7.py` | `test_redis_coordinator_prefix_and_fail_closed_unit` | `eaop:assetx:` 前缀强校验与不可达 Redis 默认 Fail-Closed 503 | **PASS** |
| `test_health_and_live_pg16_redis7.py` | `test_live_pg16_force_rls_hq_scope_and_append_only` | 真实 PG16 `NOBYPASSRLS` 9 表 `FORCE RLS` + HQ 只读 + `assetx_depreciation_entries` / `assetx_audit_events` Append-Only 触发器 | **SKIPPED（本地无 PG16，由 CI 强门禁执行）** |
| `test_health_and_live_pg16_redis7.py` | `test_live_redis7_lock_and_prefix_isolation` | 真实 Redis 7 `eaop:assetx:` 分布式锁与 Lua 安全释放 | **SKIPPED（本地无 Redis 7，由 CI 强门禁执行）** |

---

## 3. 诚实标注未在本地实测项与 CI 强门禁

- 本机 Windows 工作站未安装 Docker / PostgreSQL 16 / Redis 7，因此以下三项在本地标注为 `NOT TESTED LOCALLY`，已全部纳入 `.github/workflows/ci-assetx.yml`（`0 continue-on-error`，`EAOP_REQUIRE_LIVE_PG16=1`），在推送 `origin/feature/assetx` 后由 GitHub Actions 自动执行真实容器验证：
  1. 真实 `postgres:16-bookworm` `NOBYPASSRLS` 角色（`eaop_assetx_owner` / `eaop_assetx_app`）、9 表 `FORCE RLS`、HQ 只读视图写拒绝、`assetx_depreciation_entries` 与 `assetx_audit_events` Append-Only 触发器。
  2. 真实 `redis:7-alpine` `eaop:assetx:` 分布式锁与 Fail-Closed 门禁。
  3. `apps/assetx/backend/Dockerfile` 非 root（UID 10001）镜像构建检查。
- 生产容器与 `E:\ReconcileX` 全程零触碰，未合并 `develop` 或 `main`。
