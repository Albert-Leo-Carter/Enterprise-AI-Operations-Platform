# EAOP QSR-W2 开发窗口任务交接书（IAM & IAM Admin）

> **编制日期**：2026-12-29｜**状态**：待人工授权启动（禁止自动启动）｜**并行关系**：可与 **W3（ReconcileX）** 并行开发。

---

## 一、分支与工作区规范

| 项 | 约定 |
|---|---|
| **统一集成基线分支** | `integration/qsr-phase35`（代码验证 SHA：`1e27cef`，拉取分支前以最新推送 HEAD 为准） |
| **专属开发分支** | `fix/qsr-w2-iam-and-admin`（**必须**从 `integration/qsr-phase35` 创建，严禁从 `main` 拉取） |
| **专属 Worktree** | `E:\EAOP-worktree-qsr-w2`（创建前核查 `E:\` 剩余空间 `>= 15 GB`） |
| **允许修改目录** | `platform/iam/`、`apps/iam-admin/` |
| **禁止修改目录** | `shared/`（W1 唯一负责）、`.github/workflows/`（W1 唯一负责）、`apps/reconcilex/`、`ai/`、`infrastructure/`、`apps/eaop-console/` |

---

## 二、负责修复缺陷清单（1 Critical + 6 High + 可选 Medium）

| 缺陷编号 | 级别 | 核心整改要求 |
|---|---|---|
| **`IAM-CLI-01`** | **Critical** | `platform/iam/app/cli/sync_reconcilex.py` 读取源库改为按租户独立事务调用 `eaop_platform_core.rls.apply_sync_rls_context(rx_tx, tid)`；严禁超管/关 RLS；不合并重名邮箱、不改原 UUID、不破坏 Argon2id 哈希；0 用户或异常必须 fail-closed 报错中止（禁静默建空租户）。 |
| **`IAM-01`** | **High** | `IAMRefreshSession` 新增 `token_version` 列（单 head Alembic 迁移），全局登出/改密/重置密码后跨租户 Refresh 强校验 `sess.token_version == user.token_version`，不匹配立即吊销家族返 401。 |
| **`IAM-02`** | **High** | `_validate_and_prepare_role_bindings` 与 `review_personnel_change_request` 补操作者/审批人权限上限校验，禁止自提权、禁止人事单授予 `PLATFORM_SUPER_ADMIN`/`GROUP_ADMIN`/`TENANT_ADMIN`。 |
| **`IAM-03`** | **High** | `check_internal_authz` 按「实际授予 `payload.permission` 的角色绑定」收敛 `role_scopes` 再做组织树评估，杜绝全租户只读角色借用 `ALL_TENANT` 绕过审批部门隔离。 |
| **`IAM-04`** | **High** | Refresh Token 轮换与人员变更审批加 `.with_for_update()` 行锁（或原子条件 `UPDATE`），消除并发重放绕过一次性轮换。 |
| **`IAM-CLI-02`** | **High** | `sync_reconcilex.py` 复用领域层校验（强制 SoD 与 `is_human_assignable`）；重跑同步停用状态并递 `token_version`、清缓存、写审计；改为 `--reconcilex-db-url-env`（顺修 `IAM-CLI-03`）。 |
| **`IAM-UI-01`** | **High** | `apps/iam-admin/src/views/UsersView.vue` 编辑用户角色改为按绑定行完整回显并提交 `org_unit_id`、`data_scope`、`expires_at`，杜绝编辑时静默丢失部门/过期时间与拉平权限范围。 |
| **`T-04`** | **High** | 补齐 11 张 IAM 表 PG16 FORCE RLS 实测、真实 `redis_store` 吊销实测、跨租户 Refresh 401 回归与 `sync_reconcilex.py` 真实 PG16 非特权账号回归。 |

> **CON-02 约束**：本批次**不切换** `iam-admin` 前端认证至 Cookie，仅保持后端设计兼容，待 W5/后续统一切换。

---

## 三、公共 SDK 契约与验收门槛

- **Shared SDK 契约**：遵循 `docs/architecture/EAOP-QSR-SHARED-CONTRACT.md`；如需改动 `shared/iam_sdk` 或 `.github/workflows/ci-iam.yml`，必须提交需求由 **W1** 统一修改。
- **验收门槛**：
  1. `platform/iam` 全量 L2/L3 + L4（真实 PG16 非特权账号，`EAOP_REQUIRE_LIVE_PG16=1`，含 `IAM-CLI-01` 实测）+ L5（真实 Redis 7 `redis_store` 吊销）全通过，0 skipped。
  2. `apps/iam-admin` 补充 Vitest 用例验证 `UsersView` 元数据保真，TypeScript 严格检查与 Vite 生产构建全通过。
  3. 仅以 `--no-ff` 合并回 `integration/qsr-phase35`，严禁动 `develop`/`main`。
- **虚拟机隔离测试排期**：**Slot 1**（先于 W3 使用隔离 PG16/Redis 测试容器，避免端口与数据卷冲突）。
