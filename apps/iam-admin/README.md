# EAOP Group IAM Administration Console (`apps/iam-admin`)

企业级集团统一身份认证与权限治理前端控制台，基于 **Vue 3 + TypeScript + Vite + Element Plus + Pinia + Vue Router + Axios** 构建，完整复用 `platform/iam` 后端 API。

## 核心功能模块

1. **集团运营总览**：展示来自真实 API 的组织数量、子公司数量、用户与活跃用户统计、待审批人员变更、登录失败/重放告警统计与最近安全审计事件（零伪造统计数据）。
2. **组织架构管理**：支持集团总部与子公司多级组织树维护、部门创建/编辑/归档及组织成员查看。
3. **子公司管理**：仅集团总部/平台授权管理员可见，支持子公司列表、真实统计、启用/暂停状态管控与**一键进入集团只读监管视角**。
4. **用户管理**：用户搜索、创建、编辑、组织绑定、角色授权（含数据范围 `data_scope`）、管理员重置密码及强制踢下线（严禁暴露密码哈希与 Refresh Token）。
5. **角色管理与 SoD 策略**：RBAC 角色维护、权限树勾选授权，以及职责分离（SoD）互斥规则管理。
6. **权限管理**：按 `<app_code>:<resource>:<action>` 分组展示统一权限目录与高敏感标记。
7. **人员变更审批工作台**：完整支持 `PROMOTE_TO_HQ`、`DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY`、`TRANSFER_BETWEEN_SUBSIDIARIES`、`ROLE_CHANGE_REQUEST` 四类变更流转，前端提示并由后端强制执行 SoD 禁止自批与降职强制撤权事务。
8. **登录审计 & 安全审计**：只读审计查询与前后状态变更快照（受 PostgreSQL 16 Append-Only 触发器保护）。
9. **系统配置与个人安全**：租户安全策略配置、实时 `/.well-known/jwks.json` RS256 公钥查看与密钥轮换、接入应用管理、个人在线会话管理与修改密码。

## 本地开发

```bash
cd apps/iam-admin
npm install
npm run dev
```

默认代理 `/iam-api/*` 到 `http://127.0.0.1:8090`（`platform/iam` API）。

## 独立容器部署

```bash
cd apps/iam-admin
docker compose up -d --build
```

- 复用已有 `eaop_iam_net`、`eaop-iam-api`、`eaop-iam-postgres`、`eaop-iam-redis`。
- 不新建任何数据库或 Redis 数据卷，不触碰 ReconcileX 容器。
- Nginx 网关显式对 `/iam-api/metrics` 和 `/iam-api/api/v1/internal/` 返回 `403`。
