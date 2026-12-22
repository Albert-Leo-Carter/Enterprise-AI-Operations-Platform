# EAOP 集团 IAM 管理控制台架构设计（`apps/iam-admin`）

> **文档状态**：已实现并完成 TypeScript 类型检查、生产构建及 CentOS 虚拟机独立容器部署。

---

## 1. 定位与边界

`apps/iam-admin/` 是 EAOP 集团级统一身份认证与权限中心（`platform/iam`）的专属可视化管理控制台，采用独立 SPA 前端应用 + 独立 Nginx 容器部署架构：

- **只消费，不重复**：100% 复用 `platform/iam` 现有认证、组织、租户、RBAC、SoD、人员变更审批与不可篡改审计 API，严禁在前端或中间层自建第二套认证逻辑。
- **后端最终裁决**：所有菜单隐藏、按钮禁用和路由守卫均属于用户体验与防误操作层；真实权限判定、租户隔离（PG16 `FORCE RLS`）、SoD 禁止自批和降职强制撤权全部由 `platform/iam` 后端强执行。
- **零虚构数据**：集团运营总览、子公司统计、通知中心与审计列表全部来自实时后端接口；当前账号无权查询的指标显示受限空状态。

---

## 2. 技术栈与目录结构

- **核心框架**：Vue 3.5 + TypeScript 5.7（`strict: true`）+ Vite 6
- **UI 组件库**：Element Plus 2.9 + `@element-plus/icons-vue`
- **状态与路由**：Pinia 2.3 + Vue Router 4.5
- **网络与令牌生命周期**：Axios 1.7（内置单飞 Single-Flight 静默 Refresh Token 一次性轮换）

```text
apps/iam-admin/
├── Dockerfile                 # Multi-stage: node:22-alpine 构建 -> nginx:1.27-alpine 运行
├── docker-compose.yml         # 独立编排 eaop-iam-admin（复用 external eaop_iam_net）
├── nginx.conf                 # SPA 托管 + /iam-api/ 反代 + /metrics & /internal/ 403 封锁
├── package.json / tsconfig.json / vite.config.ts
└── src/
    ├── api/
    │   ├── client.ts          # Axios 实例、Bearer 注入、并发 401 单飞刷新锁、统一错误解析
    │   └── iam.ts             # 对接 platform/iam OpenAPI 的强类型接口封装
    ├── layouts/
    │   └── AdminLayout.vue    # 10 项左侧导航、顶部多租户上下文栏、橙色监管横幅、通知中心
    ├── router/index.ts        # 登录态水合守卫与权限码路由拦截
    ├── stores/auth.ts         # Access/Refresh 令牌与 IAMUserProfile 状态管理
    ├── types/iam.ts           # 与 platform/iam Pydantic Schema 严格对齐的 TS 类型
    ├── utils/format.ts        # 日期、短 UUID 与业务枚举中文标签映射
    └── views/                 # 11 个完整企业级视图页面
```

---

## 3. 页面架构与角色权限矩阵

| 序号 | 路由 | 页面组件 | 所需后端权限（`anyPerms`） | 核心职责 |
| :---: | :--- | :--- | :--- | :--- |
| 0 | `/login` | `LoginView.vue` | 公开 | 租户编码 + 邮箱/用户名 + 密码统一登录 |
| 1 | `/dashboard` | `DashboardView.vue` | 已认证 | 集团/租户实时 KPI 总览、最近安全事件与待审批变更 |
| 2 | `/organizations` | `OrganizationsView.vue` | `iam:org:read` | 多级组织树、防环父节点移动、归档与子树成员查看 |
| 3 | `/subsidiaries` | `SubsidiariesView.vue` | `iam:group:switch_subsidiary` 或 `iam:platform:manage_tenants` | 子公司实时统计、状态治理与**一键进入集团只读监管视角** |
| 4 | `/users` | `UsersView.vue` | `iam:user:read` | 租户成员搜索、创建、组织/角色绑定、重置密码与强踢下线 |
| 5 | `/roles` | `RolesView.vue` | `iam:role:read` | RBAC 角色维护、权限勾选授权与静态 SoD 互斥规则管理 |
| 6 | `/permissions` | `PermissionsView.vue` | `iam:role:read` | 按 `<app_code>:<resource>:<action>` 分组的权限目录与高敏标注 |
| 7 | `/personnel-changes` | `PersonnelChangesView.vue` | `iam:personnel_change:read` | 四类人员变更申请、审批决策、SoD 防自批提示与事务回执详情 |
| 8 | `/login-audit` | `LoginAuditView.vue` | `iam:login_log:read` | 登录成功/失败、令牌轮换、重放熔断与总部切换只读审计 |
| 9 | `/security-audit` | `SecurityAuditView.vue` | `iam:audit_log:read` | 权限/人员/组织/密钥变更只读审计与 `before_state`/`after_state` 快照 |
| 10 | `/settings` | `SystemSettingsView.vue` | 已认证（分标签按权限控制） | 租户安全策略、实时 JWKS 公钥查看与轮换、应用列表、本人会话与改密 |

---

## 4. 集团总部监管视角交互机制

1. 拥有 `iam:group:switch_subsidiary` 权限的 `GROUP_HQ` 管理员登录后，顶部租户上下文栏显示可切换下拉框，左侧菜单展示「子公司管理」。
2. 点击子公司行的 **「进入只读监管」** 或在顶部下拉框切换目标子公司时，前端调用 `POST /api/v1/auth/switch-tenant` 换取只读监管 RS256 令牌（`is_hq_supervisory_session=true`）。
3. 切换后：
   - 顶部立即展示醒目的 **橙色「集团总部只读监管视角」横幅**，提供一键「返回集团总部」按钮；
   - `<router-view :key="auth.profile?.tenant_id">` 强制重新挂载当前页面并刷新该子公司真实数据；
   - 后端仅下发只读监管权限集合，界面自动隐藏所有写操作按钮，即便手动构造写请求亦由后端强制拦截返回 `403`。
4. 普通 `SUBSIDIARY` 租户用户登录后，顶部不渲染租户切换下拉框、左侧隐藏「子公司管理」，直接访问 `/subsidiaries` 被路由守卫拦截重定向，直接请求 `/api/v1/tenants/subsidiaries` 或 `/api/v1/auth/switch-tenant` 由后端返回 `403 Forbidden`。
