# EAOP 集团统一身份认证与权限中心架构文档（IAM Architecture）

> **当前状态**：**已实现（Phase 2）** — 服务端位于 `platform/iam/`，共享验签与鉴权库位于 `shared/iam_sdk/`，已完成本地安全与业务测试、CentOS 虚拟机 PostgreSQL 16 `FORCE RLS` + Append-Only 触发器 + Redis 7 实库验证，以及 ReconcileX 双轨（`AUTH_MODE=hybrid`）无损集成回归测试。

---

## 1. 总体定位与模块化单体架构

为避免过早微服务化导致的分布式事务与运维膨胀，Phase 2 在 `platform/iam/` 采用**模块化单体（Modular Monolith）**聚合承接集团五大企业基础能力域：

- **Auth（统一身份认证）**：`domains/auth_service.py`、`domains/signing_service.py`
- **Tenant（多租户治理与集团↔子公司人员调动）**：`domains/tenant_service.py`、`domains/personnel_change_service.py`
- **Organization（多级组织架构树）**：`domains/org_service.py`
- **RBAC（跨应用权限、数据域与 SoD 引擎）**：`domains/rbac_service.py`、`domains/catalog.py`
- **Audit（不可篡改登录日志与安全变更审计）**：`domains/audit_service.py`

下游所有业务应用（`apps/reconcilex/` 及未来 `apps/*`）**严禁跨库直连 `eaop_iam`**，统一通过 `shared/iam_sdk/`（RS256 JWKS 本地验签 + Redis 7 共享吊销检测 + 内部服务 AuthZ 接口）解耦接入。

---

## 2. 集团总部 ↔ 子公司三级租户隔离与人员变更模型

### 2.1 三级租户与单向无感切换边界

| 租户类型（`tenant_type`） | 典型用途 | 跨租户切换与可见性规则 |
| :--- | :--- | :--- |
| **`PLATFORM`** | 集团技术控制面（保留租户 `platform`） | 仅 `PLATFORM_SUPER_ADMIN` / `PLATFORM_SECURITY_AUDITOR` 维护租户生命周期、注册应用与轮换签名密钥 |
| **`GROUP_HQ`** | 集团总部租户 | 持有 `iam:group:switch_subsidiary` 权限的总部角色（`GROUP_ADMIN` / `GROUP_HR_APPROVER` / `GROUP_AUDITOR`）可**无感切换**至下属任意 `ACTIVE` 子公司及返回总部；未在子公司显式任职时仅获得只读集团监管视角（`GROUP_HQ_SUPERVISORY_VIEW`），严禁越权修改或审批子公司业务 |
| **`SUBSIDIARY`** | 各独立子公司租户（`parent_tenant_id` 指向所属 `GROUP_HQ`） | **子公司之间绝对零越权隔离**：① 仅能在本子公司内部操作；② `/auth/me` `available_tenants` 仅返回本子公司；③ 跨子公司或向上切换直接返回 `403 CROSS_TENANT_SWITCH_FORBIDDEN_403` 并落盘 `PERMISSION_DENIED` 审计；④ PG16 11 张租户表强制 `FORCE ROW LEVEL SECURITY` |

### 2.2 集团总部 ↔ 子公司人员变更对接审批流

- **子公司专职对接角色**：`SUBSIDIARY_HR_LIAISON`（仅具本子公司人员变更提报与进度查看权，严禁查看其他子公司申请单，严禁自批）。
- **集团总部审批角色**：`GROUP_HR_APPROVER` / `GROUP_ADMIN`（严格 SoD：提单人不可自批，返回 `409 SOD_VIOLATION_409`）。
- **四类人员变更单与原子执行铁律**：
  1. **`PROMOTE_TO_HQ`（子公司升职进集团）**：审批通过后在单事务内开通 `GROUP_HQ` 成员、组织与集团角色，按配置撤销原子公司成员与角色，更新 `home_tenant_id`，并**立即递增 `token_version` + 吊销旧会话**。
  2. **`DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY`（集团降职或空降至子公司）**：后端**强制锁定 `revoke_source_membership = True`**；审批通过后**彻底撤出该员工在 `GROUP_HQ` 的成员身份与全部集团角色（含 `iam:group:switch_subsidiary` 无感切换权）**，授予目标子公司权限，并**立即递增 `token_version` + 吊销原集团全部 Access/Refresh/监管会话**，杜绝权限残留。
  3. **`TRANSFER_BETWEEN_SUBSIDIARIES`（跨子公司平调）**：严禁子公司私下互调，必须经所属 `GROUP_HQ` 审批，批准后原子完成旧子公司权限回收与新子公司权限授予。
  4. **`ROLE_CHANGE_REQUEST`（子公司重要角色变更报集团审批）**：经总部审批后原子更新角色并留痕审计。

---

## 3. 令牌与密钥安全契约（RS256 + JWKS + Refresh 轮换）

- **非对称签名**：`RS256`（RSA-2048），私钥以 `MultiFernet` 加密落库于 `iam_signing_keys`，公钥通过 `GET /.well-known/jwks.json` 分发；支持零停机密钥轮换（`POST /api/v1/signing-keys/rotate`，旧密钥平滑降级 `VERIFY_ONLY`）。
- **极简无 PII Access Token（默认 15 分钟）**：载荷仅含 `iss`、`sub`、`aud`、`tid`、`tcode`、`ttype`、`oid`、`hq_tid`、`sid`、`jti`、`ver`、`roles`、`pver`、`iat`、`exp`；**严禁包含密码、邮箱、手机号、证件号或超大全量权限数组**。
- **Refresh Token 一次性轮换与重放熔断（默认 7 天）**：格式 `rt1.<tenant_id_hex>.<256bit_random>`，数据库仅存 SHA-256 哈希；重放已轮换旧令牌即刻触发全 `token_family_id` 熔断吊销并落盘 `TOKEN_REUSE_ALERT` + `REFRESH_TOKEN_REUSE_DETECTED`。
- **三层即时失效**：Redis 7 共享 `eaop:iam:revoked:jti:*`、`eaop:iam:revoked:sid:*`、`eaop:iam:uver:*` 实时阻断。

---

## 4. 数据库架构（17 张表 + 11 表 FORCE RLS + 2 个 Append-Only 触发器）

- **平台与全局控制表（6 张）**：`iam_applications`、`iam_signing_keys`、`iam_tenants`、`iam_tenant_applications`、`iam_permissions`、`iam_users`。
- **标准租户隔离表（10 张，`FORCE RLS` 按 `tenant_id` 锁死）**：`iam_tenant_memberships`、`iam_org_units`、`iam_user_org_units`、`iam_roles`、`iam_role_permissions`、`iam_user_roles`、`iam_sod_policies`、`iam_refresh_sessions`、`iam_login_logs`、`iam_audit_logs`。
- **跨级审批表（1 张，`FORCE RLS` 按 `hq_tenant_id / source_tenant_id / target_tenant_id` 精细可见）**：`iam_personnel_change_requests`。
- **防篡改触发器（2 个）**：`trg_iam_login_logs_append_only`、`trg_iam_audit_logs_append_only`（禁止 `UPDATE` 与 `DELETE`，同时收回运行角色 `eaop_iam_app` 的 `UPDATE`/`DELETE` 权限）。

---

## 5. ReconcileX 零破坏平滑接入架构

针对 ReconcileX 跨 8 表共 12 处 `ForeignKey("users.id")` 强约束，采用**影子身份投影 + 三态开关（`AUTH_MODE = local | hybrid | iam`）**：

1. **增量迁移 `0005_add_iam_identity_mapping.py`**：仅在 `tenants` 新增可空唯一列 `iam_tenant_id`、在 `users` 新增可空联合唯一列 `iam_user_id`，零破坏既有 31 表、12 外键与 29 张 `FORCE RLS`。
2. **`AUTH_MODE` 默认保持 `local`**：ReconcileX 现有本地登录、HS256 Token 与既有业务测试 100% 保持原样。
3. **`AUTH_MODE=hybrid` 双轨运行**：`apps/reconcilex/backend/app/core/iam_bridge.py` 集成 `shared/iam_sdk`，同时兼容本地 HS256 与 EAOP IAM RS256 令牌；收到 RS256 令牌后本地验签、校验吊销、JIT 投影本地影子用户、经 `compat.py` 无损映射 `reconcilex:*` 权限码并注入既有 PG16 `FORCE RLS`。
4. **零改密迁移工具**：`platform/iam/app/cli/sync_reconcilex.py` 幂等迁移 ReconcileX 存量租户、用户（完整保留 UUIDv7 与 Argon2id 哈希，用户零改密）与角色绑定。
5. **一键回滚**：随时切回 `AUTH_MODE=local` 即可 30 秒内无损回退。
