# EAOP 集团通用工作流与分级审批中心后端验收报告

**文档编号**：`EAOP-WORKFLOW-APPROVAL-ACCEPTANCE`  
**分支**：`feature/platform-workflow-approval`（基线 `origin/develop@02c4006`）  
**日期**：2026-12-29

---

## 1. 本地实测验证记录

### 1.1 Alembic 迁移往返验证
在 `platform/workflow/` 下执行 `alembic upgrade head` → `alembic downgrade base` → `alembic upgrade head`（`0001_init_workflow_approval`）：
- **结果**：**PASS**（退出码 `0`，8 张表创建、回滚与重建无报错）。

### 1.2 单元与安全测试套件（`pytest -v -rs`）
共采集 **10 项测试**，本地执行 **8 PASS / 2 SKIPPED（Live PG16/Redis7 门禁在 CI 容器中强制 `EAOP_REQUIRE_LIVE_PG16=1` 执行）**：

| 用例名称 | 覆盖能力与安全红线 | 本地结果 |
|---|---|---|
| `test_amount_tiered_multicurrency_serial_countersign_sod_and_snapshot` | `Decimal(18,6)` 多币种金额分级路由（CNY L1/L2 + USD + 未配置币种 EUR 422 拒绝）、多级串联+2人会签防重投、SoD 自审 403 拦截、SHA-256 快照篡改（提交错误哈希与模拟落库篡改均 409 拒绝）、幂等防重 | **PASS** |
| `test_delegation_anti_privilege_escalation_and_ssrf_signed_webhook` | 委托回发起人 SoD 403、委托低权限/越级角色 403 拦截、合法平级委托流转、SSRF 拦截（`127.0.0.1`/`169.254.169.254`/`10.0.0.5`/`.internal` 均 403）、短事务提交后 HMAC-SHA256 签名回调验证 | **PASS** |
| `test_workflow_versioned_definitions_dag_cycle_and_conditional_routing` | 版本化流程定义（v1/v2）、DAG 环路 422 拦截、条件路由分支、确定性 `Idempotency-Key` 回放、终态非法流转 409 拒绝 | **PASS** |
| `test_workflow_checkpoint_recovery_and_approval_bridge` | 工作流 `APPROVAL` 节点挂起 `WAITING_APPROVAL` → 异人审批通过自动推进 `SUCCEEDED`、Checkpoint 断点恢复与单调递增 `fencing_token` | **PASS** |
| `test_workflow_approval_rejection_and_cancel_states` | 审批驳回联动工作流 `REJECTED`、`WAITING_APPROVAL` 取消流转 `CANCELLED` | **PASS** |
| `test_cross_tenant_spoofing_and_hq_supervisory_readonly` | 伪造 `X-Tenant-Id` 403 拦截、跨租户读写隔离 404、集团总部监管只读会话跨租户读 200 / 写操作 403 | **PASS** |
| `test_health_live_ready_and_prometheus_metrics` | `/health/live` 200、`/health/ready` 正常 200 与 `HEALTH_REQUIRE_REDIS=true` 未配置时 503、`/metrics` 暴露 `eaop_wf_*` 与 `eaop_appr_*` | **PASS** |
| `test_redis_coordinator_prefix_and_fail_closed_unit` | 非 `eaop:wf:` 键前缀拒绝、Redis 不可达默认 Fail-Closed 抛出 `503 ServiceUnavailableError` | **PASS** |
| `test_live_pg16_force_rls_hq_scope_and_append_only` | 真实 `postgres:16-bookworm` `NOBYPASSRLS` 角色、8 表 `FORCE RLS`、`Session.after_begin` 跨提交保持、HQ 只读跨租户读/写阻断、2 表 Append-Only 触发器 | **CI GATE**（本地无 Docker 跳过） |
| `test_live_redis7_lua_lease_fencing_and_fail_closed` | 真实 `redis:7-alpine` `eaop:wf:` Lua 租约互斥、心跳续租、单调 `fencing_token` 与安全释放 | **CI GATE**（本地无 Docker 跳过） |

---

## 2. CI 门禁清单（`.github/workflows/ci-workflow-approval.yml`）

- 0 `continue-on-error` 硬门禁，包含 3 个并行 Job：
  1. `workflow-approval-unit-and-security`：Alembic `0001_init_workflow_approval` 往返 + 全量单测。
  2. `workflow-approval-live-pg16-redis7`：真实 `postgres:16-bookworm`（`eaop_workflow` + `eaop_wf_owner`/`eaop_wf_app` `NOBYPASSRLS` + `REVOKE UPDATE, DELETE`）+ 真实 `redis:7-alpine` + `EAOP_REQUIRE_LIVE_PG16=1`。
  3. `workflow-approval-docker-build-check`：非 root `platform/workflow/Dockerfile` 构建检查。

---

## 3. 并行防冲突核查

- **严禁触碰路径核查**：`apps/eaop-console/`、`README.md`、`ai/`、`shared/`、`platform/iam/`、`infrastructure/`、`apps/reconcilex/`、`apps/iam-admin/` 均 **0 修改**。
- **现网安全核查**：未触碰任何现网生产容器与 `E:\ReconcileX`，未合并 `develop`/`main`。
