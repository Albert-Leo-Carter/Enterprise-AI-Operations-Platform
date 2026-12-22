# EAOP IAM 管理控制台安全模型与审计说明

> **文档状态**：所有安全基线均已在 `platform/iam` 后端自动化测试、PostgreSQL 16 实库 `FORCE RLS` 测试及 CentOS 虚拟机实机浏览器验收中逐项验证。

---

## 1. 核心安全原则

1. **后端强制授权（Zero Trust Frontend）**：
   - 前端路由守卫（`src/router/index.ts`）与菜单显隐（`AdminLayout.vue`）仅作为防误操作与交互引导；
   - 每一个 API 请求均在 `platform/iam` 后端校验 RS256 签名、Redis 吊销状态、`token_version`、租户上下文档与细粒度权限码。
2. **数据库物理级多租户隔离（PG16 `FORCE RLS`）**：
   - 应用运行账号 `eaop_iam_app` 具有 `NOSUPERUSER NOBYPASSRLS` 约束；
   - 11 张租户数据表启用 `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY`，并在单事务跨租户上下文切换前自动 `session.flush()` 确保每条审计与业务写入均落在精确的 `app.current_tenant_id` 策略内。
3. **三级租户单向治理边界**：
   - **集团总部（`GROUP_HQ`）**：拥有 `iam:group:switch_subsidiary` 权限时，可无感切换进入下属子公司，但默认仅获得 **只读监管视角**（`GROUP_HQ_SUPERVISORY_VIEW`），无法越权篡改子公司组织、用户或审批业务；
   - **子公司（`SUBSIDIARY`）**：禁止调用 `GET /api/v1/tenants/subsidiaries`（返回 `403`）、禁止跨子公司调用 `POST /api/v1/auth/switch-tenant`（返回 `403`）、前端隐藏切换器与子公司管理菜单。
4. **敏感凭据零泄露**：
   - 管理控制台任意列表、详情抽屉与响应 DTO 均不包含 `password_hash`、`refresh_token`、`private_key_pem` 或内网服务密钥；
   - JWT Access Token Payload 遵循无 PII 原则，仅携带最小声明（`sub`、`tid`、`tcode`、`ttype`、`sid`、`tver`、`roles`、`pver`、`aud`、`iss`、`jti`）。

---

## 2. 人员变更审批安全控制（SoD 与强制撤权）

| 控制点 | 实现机制 | 验证结果 |
| :--- | :--- | :--- |
| **SoD 职责分离（禁止自批）** | 前端对本人提交的申请标注 `本人提交（SoD 禁自批）` 并禁用审批按钮；后端 `review_personnel_change()` 校验 `req.requested_by == reviewer.user_id` 直接返回 `409 Conflict` | **PASS**（自动化 + VM 实机验证） |
| **降职/空降强制撤出集团权** | `DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY` 在后端同一 ACID 事务内强制将集团 `membership` 置为 `REVOKED`、删除集团角色绑定、撤销总部切换权，并递增 `token_version` 与吊销全部在线会话 | **PASS**（自动化 + VM 实机验证） |
| **跨子公司平调必须总部审批** | 子公司联络人提交 `TRANSFER_BETWEEN_SUBSIDIARIES` 后由集团总部具备 `iam:personnel_change:approve` 权限的异人审批人核准执行，子公司间无法私自互调 | **PASS**（自动化 + VM 实机验证） |
| **静态角色/权限互斥（SoD）** | 租户级 `iam_sod_policies` 规则在角色分配接口强制阻断互斥组合；`SYSTEM_AI_AGENT` 强制 `is_human_assignable=false` 禁止授予人类账号 | **PASS**（自动化测试验证） |

---

## 3. 令牌与会话安全

- **RS256 非对称签名 + JWKS 零停机轮换**：私钥采用 Fernet 加密存储于数据库，公钥通过 `/.well-known/jwks.json` 暴露；支持在管理控制台「系统配置 → RS256 公钥与 JWKS」由平台管理员安全轮换。
- **Refresh Token 一次性轮换与重放全族熔断**：前端 `client.ts` 采用 Single-Flight 刷新锁避免并发竞态；若旧 Refresh Token 被重放使用，后端立即触发 `TOKEN_REUSE_ALERT` 并吊销整个 `token_family_id` 下的全部会话。
- **主动登出与改密即时失效**：登出即写 Redis `jti`/`sid` 吊销黑名单；修改密码、重置密码与全端下线均递增 `token_version`，毫秒级阻断旧令牌在 IAM 及 ReconcileX Hybrid 模式下的继续访问。

---

## 4. 不可篡改审计与 Nginx 网关隔离

- `iam_audit_logs` 与 `iam_login_logs` 受 PostgreSQL 16 `BEFORE UPDATE OR DELETE` Append-Only 触发器保护，任何 SQL `UPDATE`/`DELETE` 均被数据库内核拦截；
- 管理控制台对两类日志仅暴露只读 `GET` 接口，无任何修改或删除入口；
- `apps/iam-admin/nginx.conf` 强制配置 `server_tokens off`、`X-Frame-Options: DENY`、`X-Content-Type-Options: nosniff`、`Referrer-Policy: strict-origin-when-cross-origin`，并显式对 `/iam-api/metrics` 与 `/iam-api/api/v1/internal/` 返回 `403`。
