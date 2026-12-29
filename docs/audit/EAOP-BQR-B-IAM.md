# EAOP BQR-B — IAM 人员状态机、同步隔离与管理后台专项整改验收报告

- **分支**：`fix/bqr-iam-lifecycle`（基于最新 `origin/develop` `ba4a264`）
- **整改范围**：仅限 `platform/iam/`、`apps/iam-admin/`、`docs/audit/EAOP-BQR-B-IAM.md`
- **日期**：2026-12-29

## 1. 逐项修复清单与闭环状态

| 编号 | 级别 | 缺陷描述 | 修复实现 | 回归测试 | 状态 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **IAM01** | P1 | 审批旧单复活已停用/已移除成员 | `personnel_change_service.py` 审批时加行锁重读源/目标成员状态，若 `SUSPENDED`/`REMOVED` 则拒绝并返回 409；`auth_service.py` 停用/移除成员时自动作废其 `PENDING` 变更单（`CANCELLED`）并记录审计日志 | `test_bqr_iam_lifecycle.py::test_iam01_suspend_member_auto_cancels_pending_pcr_and_stale_approval_returns_409` | ✅ 已闭环 |
| **IAM02** | P1 | 同租户只改角色清空原部门与职位 | `personnel_change_service.py` 对同租户 `ROLE_CHANGE_REQUEST` 且未指定目标组织时跳过组织重建，保留原主部门、兼任部门及岗位；`PersonnelChangesView.vue` 补充对应提示 | `test_bqr_iam_lifecycle.py::test_iam02_same_tenant_role_change_preserves_orgs_and_positions` | ✅ 已闭环 |
| **IAM03** | P1 | ReconcileX 重跑同步误删 IAM 独立授权 | `models/rbac.py` 为 `IAMUserRole` 新增 `grant_source`（默认 `MANUAL`），新增 Alembic 迁移 `0003_user_role_grant_source`（27 字符 `<= 32`）；`sync_reconcilex.py` 写入 `RECONCILEX_SYNC` 且重跑仅撤销同来源绑定，完整保留人工授予角色 | `test_bqr_iam_lifecycle.py::test_iam03_and_iam04_sync_preserves_manual_roles_and_invalidates_tokens_on_role_revoke` | ✅ 已闭环 |
| **IAM04** | P2 | 仅撤销角色时会话/令牌失效口径不一致 | `sync_reconcilex.py` 仅撤角时同步递增 `user.token_version`、吊销活跃 `IAMRefreshSession`、发布 Redis 失效并记录 `RECONCILEX_SYNC_ROLES_REVOKED` 审计日志 | `test_bqr_iam_lifecycle.py::test_iam03_and_iam04_*`、`test_sync_reconcilex_cli.py` | ✅ 已闭环 |
| **IAM05** | P1 | 临时授权到期时间北京时间偏移 +8 小时 | `UsersView.vue` 移除硬编码 `value-format="YYYY-MM-DDTHH:mm:ss[Z]"`；`roleBindings.ts` 改为本地 `Date` 回显/选择，提交前统一 `toISOString()` 转一次 UTC | `bqrIamRemediation.spec.ts`（`TZ=Asia/Shanghai`）、`UsersView.roleBindings.spec.ts` | ✅ 已闭环 |
| **IAM06** | P2 | 总部与子公司双重成员刷新 Token 后丢失切回入口 | `auth_service.py` 在 `refresh_access_token` 与 `get_current_profile` 实时重验总部切换权限，保留 `hq_tenant_id` 与 `available_tenants` 切回入口（总部资格被撤时收敛）；`stores/auth.ts` 暴露 `switchableTenants` 与 `applyTokenPair` | `test_bqr_iam_lifecycle.py::test_iam06_*`、`bqrIamRemediation.spec.ts` | ✅ 已闭环 |
| **IAM07** | P2 | 平台管理员配置保存与密钥轮换权限码不匹配 | `SystemSettingsView.vue` 将 `iam:tenant:write`、`iam:platform:manage_keys` 对齐为后端真实权限码 `iam:tenant:manage`、`iam:platform:manage_apps`，保留 `!auth.isSupervisory` 监管只读限制 | `bqrIamRemediation.spec.ts` (IAM07) | ✅ 已闭环 |
| **IAM08** | P2 | 人事变更员工选择器仅拉取前 100 人 | `PersonnelChangesView.vue` 改为复用 `/api/v1/users` 的 `keyword` + 分页远程检索与「加载更多」分页加载，确保第 101+ 名员工可查可选 | `bqrIamRemediation.spec.ts` (IAM08) | ✅ 已闭环 |
| **UI01** | P2 | 总览活跃用户数仅统计首页前 100 条 | `schemas/iam.py`、`auth_service.py`、`api/v1/users.py` 返回同租户全量 `active_total`；`DashboardView.vue` 改为请求 `page_size=1` 并直接读取后端 `active_total` | `test_bqr_iam_lifecycle.py::test_ui01_*`、`bqrIamRemediation.spec.ts` (UI01) | ✅ 已闭环 |
| **UI03** | P3 | 窄屏（390px）侧栏占位挤压内容 | `AdminLayout.vue` 在 `<= 768px` 视口自动切换为左侧抽屉导航并隐藏固定侧栏，适配 390px 移动端布局 | `bqrIamRemediation.spec.ts` (UI03) | ✅ 已闭环 |

## 2. 自动化验证证据

1. **`platform/iam` Alembic 迁移往返验证**：
   - `alembic upgrade head` -> `0003_user_role_grant_source (head)`
   - `alembic downgrade base` -> 成功回退至空库
   - `alembic upgrade head` -> `0003_user_role_grant_source (head)`
   - Revision ID `0003_user_role_grant_source` 长度 27 字符（`<= 32`）。
2. **`platform/iam` 全量 Pytest**：
   - 命令：`pytest -q`
   - 结果：`26 passed, 4 skipped in 38.15s`（4 条 skip 为未配置 PG16 实库环境变量时的 live RLS 用例）。
3. **`apps/iam-admin` 类型检查、非 UTC 单元测试与生产构建**：
   - `npx vue-tsc --noEmit`：0 错误通过。
   - `TZ=Asia/Shanghai npm test -- --run`：`3 passed (3)`，`12 passed (12)`。
   - `npm run build` (`vue-tsc --noEmit && vite build`)：生产构建通过（`dist/` 产物完整生成）。
