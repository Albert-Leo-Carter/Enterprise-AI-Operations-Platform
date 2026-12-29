# EAOP QSR-W2 实施报告：IAM 与 IAM Admin 集团身份权限安全整改

> **实施日期**：2026-12-29  
> **所属模块**：EAOP 集团统一身份认证与权限中心（`platform/iam/`、`apps/iam-admin/`）  
> **开发分支**：`fix/qsr-w2-iam-admin`（基于统一集成基线 `integration/qsr-phase35@69a120b`，代码验证点 `1e27cef`）  
> **代码验证提交**：`ed45466` → `4e2b956` → `ba3008a`（最终文档提交见 Git HEAD）  
> **现网部署状态**：`NOT_DEPLOYED`（本次严格限定分支开发与隔离环境/CI 实测，未执行任何现网变更）

---

## 一、整改范围与集团架构对齐

IAM 是 EAOP 集团总部、各子公司、ReconcileX、Model Gateway、Agent Engine、EAOP Console 及未来 Multi-Agent / RAG / 数据平台的统一身份与权限中心。本次 W2 专项严格在授权目录 `platform/iam/` 与 `apps/iam-admin/` 内完成 **1 项 Critical + 7 项 High + 1 项 Medium** 缺陷的根因修复，**零修改** `shared/`、`.github/workflows/`、`apps/reconcilex/`、`ai/`、`infrastructure/`、`apps/eaop-console/`，完整复用 W1 `eaop_platform_core.rls` 与 `eaop_iam_sdk` 公共安全底座，且保持 `CON-02` 认证协议兼容性不被单方破坏。

---

## 二、逐缺陷根因与代码实现明细

### 1. `IAM-CLI-01`（Critical）+ `IAM-CLI-02`（High）+ `IAM-CLI-03`（Medium）
- **修改文件**：`platform/iam/app/cli/sync_reconcilex.py`、`platform/iam/pyproject.toml`
- **根因**：旧版同步脚本以非特权账号直接查询开启了 `ENABLE + FORCE ROW LEVEL SECURITY` 的源库 `users`/`user_roles` 表而未设置 `app.current_tenant_id`，导致静默返回 0 行并创建空租户；同时绕过 IAM 领域层 SoD 与 `is_human_assignable` 校验、忽略重跑停用/密码更新/撤销角色、通过命令行参数 `--reconcilex-db-url` 暴露数据库口令。
- **核心整改**：
  1. **每租户独立事务 FORCE RLS 上下文**：导入并复用 W1 公共底座 `eaop_platform_core.rls.apply_sync_rls_context(rx_tx, tid)`，为每个源租户在独立 `with rx_engine.begin() as rx_tx:` 事务内绑定事务级 `set_config('app.current_tenant_id', tid, true)`，严禁超管、`BYPASSRLS` 或关闭 RLS；PostgreSQL 16 下按 `psycopg 3` 方言绑定原生 `UUID` 对象避免 `DatatypeMismatch`。
  2. **严格范围与 Fail-Closed 保护**：强制显式 `--tenant-code`，拒绝保留租户 `platform`、`ARCHIVED`/`DELETED` 租户及不在 `--allowed-tenant-code` / `EAOP_SYNC_ALLOWED_TENANTS` 白名单内的未授权租户；若目标租户返回 `0` 个合法 Argon2id 用户立即 Fail-Closed 报错回滚（严禁静默建空租户）。
  3. **身份与凭据无损保真**：以 `(tenant_id, user_id)` 为规范主键，拒绝合并跨租户或跨 UUID 重名邮箱；100% 保留原有 UUIDv7 与 `$argon2id$` 密码哈希。
  4. **领域规则与重跑安全状态同步**：复用 `_validate_sync_roles_for_user` 强制执行 `is_human_assignable`、租户层级范围及 `enforce_static_sod`；重跑幂等同步停用/复启用状态、Argon2id 密码更新与角色增删，并在停用/改密/撤角时事务内递增 `token_version`、撤销本租户活跃 `IAMRefreshSession`、写入 `IAMAuditLog`（`RECONCILEX_SYNC_USER_DEACTIVATED` / `RECONCILEX_SYNC_COMPLETED`），事务提交后发布 Redis 吊销与 AuthZ 缓存清理。
  5. **安全预检与凭据隐藏**：新增 `--dry-run`（执行完整源库 RLS 读取、重名与 SoD 校验后强制 `rollback()`，不写库、不发 Redis、不回填源库映射）与 `--reconcilex-db-url-env`（从环境变量读取源库 DSN，避免 `ps` 进程表泄露口令）。
  6. **构建上下文兼容**：通过 `platform/iam/pyproject.toml` 的 `pythonpath` 与模块内 `_ensure_platform_core_importable()` 加载 `shared/platform_core`，未向 `platform/iam/requirements.txt` 写入跨目录路径，保持 Docker 单上下文构建兼容。

### 2. `IAM-01`（High）：跨租户全局登出 / 改密 / 重置密码 Refresh Token 立即吊销
- **修改文件**：
  - `platform/iam/app/models/session.py`
  - `platform/iam/alembic/versions/0002_session_token_version.py`
  - `platform/iam/app/domains/auth_service.py`
- **根因**：`iam_refresh_sessions` 受 PG16 FORCE RLS 按租户隔离，用户在租户 A 执行 `logout-all`、改密或被管理员重置密码时，无法跨 RLS 撤销租户 B 中的活跃 Refresh 会话，导致旧 Refresh Token 仍可在租户 B 换发新令牌。
- **核心整改**：
  1. 在 `IAMRefreshSession` 增加 `token_version` 列（`Integer, nullable=False, default=1, server_default="1"`），新增单 head 幂等 Alembic 迁移 `0002_session_token_version`（26 字符，严格满足 PG16 `alembic_version.version_num VARCHAR(32)` 上限；按 `sa.inspect(bind).get_columns()` 幂等适配全新建库与存量库升级）。
  2. 签发 Refresh 会话时落盘当前 `user.token_version`。
  3. `refresh_access_token` 强制校验 `int(sess.token_version) == int(user.token_version)`；一旦不匹配立即调用 `_revoke_token_family(reason="TOKEN_VERSION_SUPERSEDED", ...)` 吊销整条令牌家族、写入登录与审计日志并返回 `401 TOKEN_REVOKED_401`。

### 3. `IAM-02`（High）：操作者/审批人权限上限、防自提权与人事变更越权拦截
- **修改文件**：
  - `platform/iam/app/domains/auth_service.py`
  - `platform/iam/app/domains/personnel_change_service.py`
  - `apps/iam-admin/src/views/PersonnelChangesView.vue`
- **根因**：持有 `iam:user:manage` 的委派非管理员可为他人或本人赋予更高权限（如 `TENANT_ADMIN` 或自身未持有的审批/广域/长期权限）；人员变更申请或审批覆盖角色未拦截高特权管理角色且未禁止审批本人作为目标用户的变更单。
- **核心整改**：
  1. 在 `auth_service.py` 建立管理员等级天花板（`PLATFORM_SUPER_ADMIN(4) > GROUP_ADMIN(3) > TENANT_ADMIN(2) > delegated(0)`），允许合法 `TENANT_ADMIN` 在 SoD 约束下分配业务审批角色，同时强制禁止：
     - 任何操作者授予高于自身管理等级的角色；
     - 委派非管理员（`tier == 0`）授予超出自身权限集合、超出自身数据范围（`SELF_ONLY < ORG_ONLY < ORG_AND_CHILDREN < ALL_TENANT`）、超出自身组织子树或超出自身到期时间的角色绑定；
     - 非平台超管对自己执行角色提权（反自提权）；
     - 同一 `(role_code, org_unit_id)` 重复绑定提交（返回 `422`）。
  2. 在 `personnel_change_service.py` 强制禁止通过人员变更提交或 `override_target_role_codes` 授予 `PLATFORM_SUPER_ADMIN`、`GROUP_ADMIN`、`TENANT_ADMIN` 及任何 IAM 控制面管理权限（`iam:tenant:manage`/`iam:user:manage`/`iam:role:manage`/`iam:sod:manage`/`iam:platform:*` 等）；审批覆盖同样校验审批人权限边界，并禁止审批人审批 `target_user_id == reviewer.user_id` 的自涉变更单（返回 `409 SOD_SELF_APPROVAL_409`）。
  3. 前端 `PersonnelChangesView.vue` 同步增加 `isSelfTarget` 禁批保护并从建议下拉移除受限管理员角色编码（后端独立强制校验）。

### 4. `IAM-03`（High）：内部鉴权按具体权限绑定收敛组织数据范围
- **修改文件**：`platform/iam/app/domains/rbac_service.py`
- **根因**：`check_internal_authz` 使用用户全部活跃角色绑定的 `role_scopes` 并集调用 `evaluate_data_scope`，导致同时拥有全租户只读角色（`OPS_VIEWER@ALL_TENANT`）和单部门审批角色（`FINANCE_APPROVER@ORG_ONLY`）的用户在校验审批权限时借用只读角色的 `ALL_TENANT` 绕过部门隔离。
- **核心整改**：
  1. `load_live_user_authz` 新增 `perm_role_scopes` 映射，按每项具体权限码记录真实授予该权限的角色绑定范围（同步兼容 Redis AuthZ 快照缓存结构与旧快照平滑回退）。
  2. `check_internal_authz` 仅提取授予 `payload.permission` 的绑定范围列表传入 `evaluate_data_scope`，彻底切断跨角色数据范围借用。

### 5. `IAM-04`（High）：Refresh Token 并发轮换与人员变更并发审批竞态消除
- **修改文件**：
  - `platform/iam/app/domains/auth_service.py`
  - `platform/iam/app/domains/personnel_change_service.py`
- **根因**：高并发重放同一 Refresh Token 或并发审批同一人员变更单时，仅靠普通 `SELECT` 后内存判断存在 TOCTOU 窗口。
- **核心整改**：
  1. PostgreSQL 16 路径对目标行加 `.with_for_update()` 行锁，并统一叠加原子条件 `UPDATE ... WHERE status='ACTIVE' AND token_version=:ver`（Refresh 轮换）及 `UPDATE ... WHERE status='PENDING'`（人员变更审批）。
  2. 并发竞争落败的 Refresh 请求触发完整令牌家族吊销并返回 `401 TOKEN_REVOKED_401`；并发审批落败方返回 `409 CONFLICT_409` 且不重复执行跨租户调动或审计写入。

### 6. Redis 不可用 Fail-Closed 安全加固（`W2-03` 认证安全要求）
- **修改文件**：
  - `platform/iam/app/core/config.py`
  - `platform/iam/app/core/exceptions.py`
  - `platform/iam/app/core/redis_store.py`
- **核心整改**：
  - 新增 `ServiceUnavailableError`（HTTP `503`，`REVOCATION_STORE_UNAVAILABLE_503`）与 `Settings.REDIS_FAIL_CLOSED: bool | None = None`（非 `development`/`testing` 环境配置 `REDIS_URL` 时自动开启 Fail-Closed）。
  - `is_jti_revoked`、`is_session_revoked`、`get_cached_user_token_version` 在 Redis 不可达或查询异常且 Fail-Closed 激活时抛出 `503 REVOCATION_STORE_UNAVAILABLE_503`，杜绝断链期间静默放行已吊销令牌。

### 7. `IAM-UI-01`（High）：IAM Admin 角色编辑元数据保真与越权审计闭环
- **修改文件**：
  - `apps/iam-admin/src/utils/roleBindings.ts`（新增纯逻辑工具）
  - `apps/iam-admin/src/views/UsersView.vue`
  - `apps/iam-admin/package.json`、`apps/iam-admin/package-lock.json`、`apps/iam-admin/vitest.config.ts`
  - `apps/iam-admin/src/__tests__/UsersView.roleBindings.spec.ts`、`apps/iam-admin/src/__tests__/permissionsAndGuards.spec.ts`
- **根因**：`UsersView.vue` 原先将用户多条带独立 `org_unit_id`/`data_scope`/`expires_at` 的角色绑定压缩为扁平 `role_codes: string[]` 多选框，保存时统一下发全租户、无组织、无过期时间，造成部门权限静默扩大为全租户、临时权限静默永久化。
- **核心整改**：
  1. 保留原 Element Plus 视觉风格与页面布局，将角色编辑弹窗改造为**按绑定行逐条回显与编辑**，每行独立保留并提交 `role_code`、`data_scope`、`org_unit_id`、`expires_at`。
  2. 新增变更前后结构化对比预览（保持未修改 / 新增 / 修改 / 移除）及提权风险告警（如从 `ORG_ONLY` 扩大为 `ALL_TENANT` 或清除到期时间）。
  3. 用户列表与详情抽屉同步展示每条绑定的组织归属名称、数据范围与 `(临)` 临时授权标记。
  4. 后端 `replace_user_roles` 与 `create_user` 将完整 `role_bindings`（含 `role_code`、`org_unit_id`、`data_scope`、`expires_at`）写入 `USER_ROLES_UPDATED` / `USER_CREATED` 审计快照的 `before_state` / `after_state`。

### 8. `T-04`（High）：IAM 真实 PG16 全表 FORCE RLS 与真实 Redis 7 集成测试补全
- **修改文件**：
  - `platform/iam/tests/test_pg16_live_rls_iam.py`
  - `platform/iam/tests/test_qsr_w2_security_remediation.py`
  - `platform/iam/tests/test_sync_reconcilex_cli.py`
- **核心整改**：
  1. 将 `test_pg16_live_rls_iam.py` 扩展为覆盖**全部 11 张 IAM 租户表** `ENABLE + FORCE ROW LEVEL SECURITY` 实测（含本租户可见=1、跨租户隔离=0、空上下文 fail-closed=0、HQ 跨层 PCR 视图=1）、2 张审计表 `SAVEPOINT` Append-Only 防篡改触发器与 `0002_session_token_version` 列核验。
  2. 新增真实 PG16 跨租户 `logout-all` Refresh 401 + 3 并发 `SELECT ... FOR UPDATE` 轮换竞态测试。
  3. 新增真实 PG16 非超管 `NOBYPASSRLS` 角色下的 `sync_reconcilex.py` 测试（针对启用了 `ENABLE + FORCE ROW LEVEL SECURITY` 的源表执行负向无上下文 0 行证明、dry-run、定向租户同步、映射回填及停用重跑）。
  4. 新增真实 Redis 7 `app.core.redis_store`（清本地内存字典后直读 Redis）与 `eaop_iam_sdk.IAMVerifier` 吊销拦截及断链 Fail-Closed `503` 实测。

---

## 三、变更文件清单（100% 严格位于授权边界内）

| 类别 | 文件路径 | 说明 |
|---|---|---|
| IAM CLI | `platform/iam/app/cli/sync_reconcilex.py` | `IAM-CLI-01`/`02`/`03` 完整重构 |
| IAM Core | `platform/iam/app/core/config.py`, `exceptions.py`, `redis_store.py` | Redis Fail-Closed 503 与测试重置辅助 |
| IAM Models & Migration | `platform/iam/app/models/session.py`, `alembic/versions/0002_session_token_version.py` | `IAM-01` `token_version` 列与 PG16 兼容单 head 迁移 |
| IAM Domains | `platform/iam/app/domains/auth_service.py`, `personnel_change_service.py`, `rbac_service.py` | `IAM-01`/`02`/`03`/`04` 与结构化角色绑定审计 |
| IAM Config & Tests | `platform/iam/pyproject.toml`, `tests/test_qsr_w2_security_remediation.py`, `tests/test_sync_reconcilex_cli.py`, `tests/test_pg16_live_rls_iam.py` | 路径配置、L2/L3 安全回归与 L4/L5 真实 PG16/Redis 7 套件 |
| IAM Admin UI & Tests | `apps/iam-admin/src/utils/roleBindings.ts`, `src/views/UsersView.vue`, `src/views/PersonnelChangesView.vue`, `package.json`, `package-lock.json`, `vitest.config.ts`, `src/__tests__/*.spec.ts` | `IAM-UI-01` 元数据保真、SoD 保护与 Vitest 单测 |
| W2 交付文档 | `docs/ops/EAOP-QSR-W2-IMPLEMENTATION.md`, `docs/audit/EAOP-QSR-W2-ACCEPTANCE.md`, `docs/audit/EAOP-QSR-W2-DEFECT-CLOSURE-MATRIX.md`, `docs/architecture/EAOP-QSR-W2-INTEGRATION-HANDOFF.md` | 四份正式交付报告 |
