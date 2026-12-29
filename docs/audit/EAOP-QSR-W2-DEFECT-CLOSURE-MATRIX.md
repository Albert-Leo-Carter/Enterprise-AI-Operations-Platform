# EAOP QSR-W2 缺陷闭环矩阵（四维状态）

> **更新日期**：2026-12-29  
> **特性分支**：`fix/qsr-w2-iam-admin`（代码验证 SHA：`ba3008a`）  
> **治理口径**：严格按 **代码修复状态 / 测试验证状态 / 集成分支状态 / 现网部署状态** 四个独立维度填报；分支代码未合并入 `integration/qsr-phase35` 前集成状态一律标注 `READY_FOR_INTEGRATION`（绝不虚标 `INTEGRATED`），现网部署状态一律标注 `NOT_DEPLOYED`。

---

## 一、W2 分配缺陷总计

- **Critical**：1 项（`IAM-CLI-01`）→ **1/1 分支级闭环**
- **High**：7 项（`IAM-01`、`IAM-02`、`IAM-03`、`IAM-04`、`IAM-CLI-02`、`IAM-UI-01`、`T-04`）→ **7/7 分支级闭环**
- **Medium（顺带修复）**：1 项（`IAM-CLI-03`）→ **1/1 分支级闭环**
- **非 W2 越权修改项**：`CON-02` 按任务书保持既有协议兼容，留待集团统一专项（`DEFERRED_BY_SCOPE`）

---

## 二、逐缺陷四维闭环明细

| 缺陷编号 | 严重级别 | 责任文件 / 关键修复点 | 代码修复状态 | 测试验证状态（含实测层次与证据） | 集成分支状态 | 现网部署状态 |
|---|---|---|---|---|---|---|
| **`IAM-CLI-01`** | **Critical** | `platform/iam/app/cli/sync_reconcilex.py`：每租户独立事务调用 `eaop_platform_core.rls.apply_sync_rls_context(rx_tx, tid)`；0 用户 Fail-Closed；UUID/Argon2id 保真；重名邮箱/未授权租户拦截；`--dry-run` 预检与完整回滚 | `FIXED` (`ed45466`, `ba3008a`) | **PASS** — L2 SQLite 3 个用例 + **L4 真实 PG16 `NOBYPASSRLS` FORCE RLS 实测**（CI Run `52430421321` / Job `162188194575`） | `READY_FOR_INTEGRATION` | `NOT_DEPLOYED` |
| **`IAM-CLI-02`** | **High** | `platform/iam/app/cli/sync_reconcilex.py`：复用领域层 `is_human_assignable` + `enforce_static_sod`；重跑幂等同步停用/改密/撤角，递增 `token_version`、撤销会话、清缓存并写入 `IAMAuditLog` | `FIXED` (`ed45466`, `ba3008a`) | **PASS** — L2 SQLite CLI 回归 + **L4 真实 PG16 停用重跑与 `token_version` 递增实测**（Job `162188194575`） | `READY_FOR_INTEGRATION` | `NOT_DEPLOYED` |
| **`IAM-CLI-03`** | **Medium** | `platform/iam/app/cli/sync_reconcilex.py`：新增 `--reconcilex-db-url-env` 从环境变量读取源库连接串，避免进程命令行暴露凭据 | `FIXED` (`ed45466`) | **PASS** — L2 CLI 参数解析与环境变量单测（`test_sync_reconcilex_cli.py`） | `READY_FOR_INTEGRATION` | `NOT_DEPLOYED` |
| **`IAM-01`** | **High** | `platform/iam/app/models/session.py`、`alembic/versions/0002_session_token_version.py`、`domains/auth_service.py`：Refresh 会话落盘并强校验 `sess.token_version == user.token_version`，不匹配即吊销家族返 `401 TOKEN_REVOKED_401` | `FIXED` (`ed45466`, `4e2b956`) | **PASS** — L2/L3 跨租户 `logout-all`/改密实测 + Alembic 升降级 + **L4 真实 PG16 跨租户 Refresh 401 实测**（Job `162188194575`） | `READY_FOR_INTEGRATION` | `NOT_DEPLOYED` |
| **`IAM-02`** | **High** | `platform/iam/app/domains/auth_service.py`、`domains/personnel_change_service.py`、`apps/iam-admin/src/views/PersonnelChangesView.vue`：操作者/审批人管理等级与委派权限/范围/到期天花板、防自提权、禁止人事单授予高特权管理角色与自涉审批 | `FIXED` (`ed45466`) | **PASS** — L2/L3 越权/自提权/人事单提权与自涉审批负向测试 + Vitest SoD 校验 + 浏览器 Flow 2 实测 | `READY_FOR_INTEGRATION` | `NOT_DEPLOYED` |
| **`IAM-03`** | **High** | `platform/iam/app/domains/rbac_service.py`：`load_live_user_authz` 与 `check_internal_authz` 按实际授予 `payload.permission` 的角色绑定收敛 `role_scopes` 后再做组织树评估 | `FIXED` (`ed45466`) | **PASS** — L2/L3 混绑 `OPS_VIEWER@ALL_TENANT` + `FINANCE_APPROVER@ORG_ONLY` 跨部门审批拒绝实测（`test_iam03_*`） | `READY_FOR_INTEGRATION` | `NOT_DEPLOYED` |
| **`IAM-04`** | **High** | `platform/iam/app/domains/auth_service.py`、`domains/personnel_change_service.py`：PG16 `.with_for_update()` 行锁 + 原子条件 `UPDATE ... WHERE status='ACTIVE'/'PENDING'` 消除并发重放与双批竞态 | `FIXED` (`ed45466`) | **PASS** — L2/L3 并发 Refresh 与并发人事审批测试 + **L4 真实 PG16 3 并发 Refresh 竞态实测（严格 1 OK + 2 `401`）**（Job `162188194575`） | `READY_FOR_INTEGRATION` | `NOT_DEPLOYED` |
| **`IAM-UI-01`** | **High** | `apps/iam-admin/src/utils/roleBindings.ts`、`src/views/UsersView.vue`、`platform/iam/app/domains/auth_service.py`：按绑定行完整回显/提交 `org_unit_id`/`data_scope`/`expires_at`、变更对比与提权提示、后端重复绑定拦截与结构化审计快照 | `FIXED` (`ed45466`) | **PASS** — Typecheck + Vitest 6/6 + Vite Build（CI Job `162188195046`）+ 后端审计单测 + **浏览器 Flow 3 刷新持久化与审计实测** | `READY_FOR_INTEGRATION` | `NOT_DEPLOYED` |
| **`T-04`** | **High** | `platform/iam/tests/test_pg16_live_rls_iam.py`、`app/core/redis_store.py`：11 张 IAM 表 FORCE RLS + 2 张 Append-Only SAVEPOINT + 真实 PG16 跨租户 Refresh/并发轮换/`sync_reconcilex` + 真实 Redis 7 `redis_store` & SDK Fail-Closed 503 | `FIXED` (`ed45466`, `ba3008a`) | **PASS** — **L4/L5 真实 PG16 + Redis 7 Fail-Closed CI 全绿**（Run `52430421321` / Job `162188194575`，`EAOP_REQUIRE_LIVE_PG16=1`，0 skipped） | `READY_FOR_INTEGRATION` | `NOT_DEPLOYED` |
| **`CON-02`** *(范围外留档)* | **High** | 任务书明确不在此批次单方切换前端认证至 Cookie，保持后端接口向后兼容 | `DEFERRED_BY_SCOPE` | `NOT_APPLICABLE_IN_W2` | `OPEN_IN_INT` | `NOT_DEPLOYED` |
