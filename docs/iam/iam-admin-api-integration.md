# EAOP IAM 管理控制台前后端接口集成说明

> **文档状态**：与 `platform/iam` 当前 OpenAPI 契约 100% 对齐，已完成本地自动化测试与虚拟机实机前后端联调。

---

## 1. 网关路径与统一响应契约

- 开发环境（Vite Proxy）与生产环境（Nginx Proxy）均通过同源前缀 `/iam-api/` 转发至内部服务 `http://eaop-iam-api:8090/`，消除跨域 CORS 暴露风险。
- 所有业务接口统一返回标准信封：
  ```json
  {
    "code": "OK",
    "message": "success",
    "data": {},
    "trace_id": "req-..."
  }
  ```
- 异常响应统一由 [`src/api/client.ts`](../../apps/iam-admin/src/api/client.ts) 的 `extractErrorMessage()` 提取 `[code] message` 或 FastAPI 校验详情并向操作员清晰反馈。

---

## 2. 令牌单飞刷新（Single-Flight Refresh）设计

由于 `platform/iam` 启用了 **Refresh Token 一次性轮换与重放全族熔断**，若页面并发发出多个 API 请求且同时遭遇 Access Token 过期（`401`），若每个请求各自携带旧 Refresh Token 刷新，第二个请求将触发重放攻击告警并熔断整个会话族。

[`src/api/client.ts`](../../apps/iam-admin/src/api/client.ts) 通过模块级 `inflightRefresh: Promise<string | null> | null` 实现严格单飞刷新锁：
1. 首个收到 `401` 的非认证接口创建唯一刷新 Promise 调用 `POST /api/v1/auth/refresh`；
2. 并发抵达的其他 `401` 请求复用同一个 `inflightRefresh` Promise；
3. 刷新成功后写入新令牌对、同步更新 Pinia `auth.profile`，并为所有挂起请求注入新 `Bearer` Token 自动重试一次；
4. 若刷新失败（令牌过期或被吊销），清空本地凭据并跳转 `/login`。

---

## 3. 核心 API 映射清单

| 功能模块 | 前端方法（`src/api/iam.ts`） | 后端端点（`platform/iam`） | 权限要求 / 安全约束 |
| :--- | :--- | :--- | :--- |
| 统一登录/登出/全端下线 | `loginApi` / `logoutApi` / `logoutAllApi` | `POST /api/v1/auth/login` · `/logout` · `/logout-all` | 登录限流防枚举；登出即时写 Redis 吊销 |
| 当前身份与跨子公司切换 | `fetchMeApi` / `switchTenantApi` | `GET /api/v1/auth/me` · `POST /api/v1/auth/switch-tenant` | 仅 `GROUP_HQ` 授权账号允许单向切换 |
| 本人会话与改密 | `listOwnSessionsApi` / `revokeOwnSessionApi` / `changeOwnPasswordApi` | `GET/DELETE /api/v1/auth/me/sessions` · `PUT /api/v1/auth/me/password` | 改密递增 `token_version` 吊销旧令牌 |
| 子公司监管总览 | `listSubsidiariesApi` | `GET /api/v1/tenants/subsidiaries` | **Phase 2.5 新增只读聚合接口**；子公司访问严格 `403` |
| 平台租户与租户配置 | `listTenantsApi` / `createTenantApi` / `updateTenantStatusApi` / `getCurrentTenantApi` / `updateCurrentTenantApi` | `/api/v1/tenants` · `/api/v1/tenants/me` | `PLATFORM` 管全租户，租户管自身策略 |
| 组织树与成员 | `getOrgTreeApi` / `createOrgApi` / `updateOrgApi` / `archiveOrgApi` / `listOrgMembersApi` | `/api/v1/orgs/tree` · `/api/v1/orgs/{id}/members` | 物化路径防环检测 + PG16 RLS |
| 用户管理 | `listUsersApi` / `createUserApi` / `updateUserApi` / `replaceUserOrgsApi` / `replaceUserRolesApi` / `resetUserPasswordApi` / `revokeUserSessionsApi` | `/api/v1/users/**` | 绝不返回 `password_hash` 或 Refresh Token |
| RBAC 与 SoD | `listPermissionsApi` / `listRolesApi` / `createRoleApi` / `replaceRolePermissionsApi` / `deleteRoleApi` / `listSodPoliciesApi` / `createSodPolicyApi` / `deleteSodPolicyApi` | `/api/v1/permissions` · `/api/v1/roles/**` · `/api/v1/sod-policies/**` | 静态 SoD 阻塞；`SYSTEM_AI_AGENT` 禁授人类 |
| 人员变更审批 | `listPersonnelChangesApi` / `submitPersonnelChangeApi` / `reviewPersonnelChangeApi` | `/api/v1/personnel-changes/**` | 强制 SoD 禁自批（`409`）；降职事务强制撤出集团权 |
| 登录与安全审计 | `listLoginLogsApi` / `listAuditLogsApi` | `GET /api/v1/audit/login-logs` · `GET /api/v1/audit/logs` | 仅提供 `GET`，表级 PG16 Append-Only 触发器防改删 |
| JWKS 与密钥轮换 | `fetchJwksApi` / `rotateSigningKeyApi` | `GET /.well-known/jwks.json` · `POST /api/v1/signing-keys/rotate` | 仅 `iam:platform:manage_keys` 可触发轮换 |

---

## 4. Phase 2.5 后端增量补齐记录

为支撑管理控制台真实指标展示（避免伪造数据或前端 N+1 拼装），在 `platform/iam` 中仅增加两处无破坏性、无表结构变更的只读增强：
1. 新增 `GET /api/v1/tenants/subsidiaries`（返回当前 `GROUP_HQ` 管辖下的子公司真实 `user_count`、`active_user_count`、`org_count`、`pending_personnel_changes`，子公司身份调用直接返回 `403`）。
2. `PersonnelChangeSummary` 响应补充只读展示字段 `requester_name` 与 `reviewer_name`，便于审批工作台直接核验申请人与审批人姓名。
