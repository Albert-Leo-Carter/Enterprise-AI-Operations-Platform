# EAOP QSR-W2 验收报告（IAM 与 IAM Admin 安全整改）

> **验收日期**：2026-12-29  
> **开发分支**：`fix/qsr-w2-iam-admin`（基于 `integration/qsr-phase35@69a120b`，代码验证点 `1e27cef`）  
> **代码验证 SHA**：`ba3008aa1be39fc5154e9ce74d40ffd5c92bd7e3`（`ba3008a`）  
> **最终验收结论**：**PASS（分支级全套实测通过 — 本地 L2/L3 + 前端 Typecheck/Vitest/Build + 浏览器 E2E 4 条链路 + GitHub Actions 真实 PG16 `NOBYPASSRLS` & Redis 7 3/3 Job 100% 绿灯；待集团架构协调窗口复审并按 `--no-ff` 合并至 `integration/qsr-phase35`）**

---

## 一、分层验证总览（严格区分 Mock/SQLite、真实 PG16、真实 Redis 7、浏览器 E2E 与现网）

| 验证层次 | 执行环境 | 命令 / 触发方式 | 实测结果 | 退出码 / 结论 |
|---|---|---|---|---|
| **L1 共享底座兼容回归（只读）** | 本地 Python 3.11.9 | `pytest -v shared/iam_sdk/tests shared/platform_core/tests` | `9 passed, 0 failed, 0 skipped` (`0.87s`) | **PASS (`0`)** |
| **L2 Alembic 迁移可逆性** | 本地 SQLite | `alembic heads` → `upgrade head` → `downgrade base` → `upgrade head` | 单 head `0002_session_token_version (head)`（26 字符 `<= 32`） | **PASS (`0`)** |
| **L2/L3 IAM 单元与安全套件（SQLite/Mock）** | 本地 Python 3.11.9 | `python -m pytest -v -rs` (`platform/iam`) | `21 passed, 4 skipped`（4 条跳过均为需 live PG16/Redis7 的 `test_pg16_live_rls_iam.py`，在 CI 强制 `EAOP_REQUIRE_LIVE_PG16=1` 执行） | **PASS (`0`)** |
| **L2 IAM Admin TypeScript** | 本地 Node v24.21.0 | `npm run typecheck` (`vue-tsc --noEmit`) | 0 errors | **PASS (`0`)** |
| **L2 IAM Admin Vitest** | 本地 Node v24.21.0 | `npm test` (`vitest run`) | `2 test files passed, 6 tests passed` (`1.81s`) | **PASS (`0`)** |
| **L2 IAM Admin Vite 生产构建** | 本地 Node v24.21.0 | `npm run build` | `1720 modules transformed, built in 5.70s` | **PASS (`0`)** |
| **L3 浏览器端 E2E + 实时 API 负向校验** | 本地隔离合成 SQLite IAM (`127.0.0.1:8090`) + Vite (`127.0.0.1:5174`) | 内置 Webview 浏览器 4 条链路 + 实时 `httpx` 负向 `403` 验证 | 24/24 浏览器 UI 断言 PASS + 2/2 实时 HTTP `403` 断言 PASS + 数据库落盘元数据 100% 一致 | **PASS** |
| **L4/L5 远端 CI 真实 PG16 + Redis 7（Fail-Closed）** | GitHub Actions `ubuntu-latest` (`postgres:16-bookworm` + `redis:7-alpine`) | `CI - EAOP Platform IAM` Run `#7` (`52430421321`, `ba3008a`) | **3/3 Jobs Success**（含 `iam-live-pg16-rls` `EAOP_REQUIRE_LIVE_PG16=1`、`eaop_iam_app` `NOBYPASSRLS`） | **PASS (`0 errors`)** |
| **集成状态（`integration/qsr-phase35`）** | Git 远端 | 待架构协调窗口审批合并 | `PENDING_INTEGRATION`（当前未擅自合并 `integration`/`develop`/`main`） | **PENDING** |
| **生产现网部署状态** | CentOS 现网环境 | 禁止未授权变更 | `NOT_DEPLOYED`（零生产触碰） | **NOT_DEPLOYED** |

---

## 二、GitHub Actions 真实 PG16 + Redis 7 CI 实证与 Fail-Closed 闭环

本次推送 `fix/qsr-w2-iam-admin` 自动触发 `.github/workflows/ci-iam.yml`（`CI - EAOP Platform IAM`），在真实 `postgres:16-bookworm`（非超管 `NOBYPASSRLS` 角色 `eaop_iam_app`）与 `redis:7-alpine` 服务容器上完整经历了 **Fail-Closed 真实暴露根因 → 修复 → 全绿闭环**：

| Run # | 提交 SHA | Run ID | `iam-unit-and-security` | `iam-live-pg16-rls` (`EAOP_REQUIRE_LIVE_PG16=1`) | `iam-admin-console-build` | 结论与根因闭环说明 |
|---:|---|---|---|---|---|---|
| **#5** | `ed45466` | `52428485095` | **Success** (`162181798335`, `32s`) | **Failure** (`162181798843`, `43s`, Step 6) | **Success** (`162181798629`, `30s`) | 真实 PG16 暴露 `0002_add_refresh_session_token_version`（38 字符）超过 `alembic_version.version_num VARCHAR(32)` 上限；修复为 `0002_session_token_version`（26 字符，提交 `4e2b956`）。 |
| **#6** | `4e2b956` | `52429368097` | **Success** (`162184747791`, `43s`) | **Failure** (`162184747705`, `47s`, Step 7) | **Success** (`162184747403`, `29s`) | Step 6 PG16 迁移转绿；Step 7 暴露 `IAMTokenClaims` 构造参数名偏差与 `psycopg 3` 原生 `UUID` 绑定兼容隐患；修复提交 `ba3008a`。 |
| **#7** | **`ba3008a`** | **`52430421321`** | **Success** (`162188194921`, `45s`) | **Success** (`162188194575`, `45s`) | **Success** (`162188195046`, `30s`) | **全部 3/3 Jobs 100% Success（总耗时 `54s`，0 errors）**；验证 11 张 IAM 表 FORCE RLS、2 张审计表 Append-Only SAVEPOINT、实时 PG16 `IAM-01`/`IAM-04`/`IAM-CLI-01` 及实时 Redis 7 吊销与 Fail-Closed 503。 |

> **透明度说明**：与 W1 核验一致，未登录 GitHub Web 界面无法展开单步原始 pytest stdout 行（界面提示 `Sign in to view logs`）；但 Run `#5`、`#6`、`#7` 全部 Run ID、Job ID、步骤通过/失败状态、错误注释与总耗时均经 GitHub Actions 页面实时核验（无任何编造日志），且 Run `#5`/`#6` 的真实报红充分证明 `EAOP_REQUIRE_LIVE_PG16=1` Fail-Closed 门禁未静默跳过、未回退 SQLite。建议集成复审人登录 GitHub 抽检 Run `52430421321` / Job `162188194575` 原始日志作为最终归档。

---

## 三、浏览器端与实时 API 权限流程实测证据（W2-05 / W2-06）

在隔离合成数据环境（`group_hq` + `sub_a` + `sub_b`，零真实客户数据，测试结束后已清理临时数据库与进程）下完成 4 条完整端到端链路实测：

1. **Flow 1 — 集团总部登录、子公司监管视角与只读隔离（8/8 PASS）**：
   - `hq_admin@eaop.test` 登录 `group_hq`，侧边栏完整呈现 `子公司管理` 等管理菜单；进入 `/subsidiaries` 可见 `华东电商子公司 (sub_a)` 与 `华南供应链子公司 (sub_b)`。
   - 切换至 `sub_a` 进入只读监管视角：顶部展示橙色横幅 **`集团总部只读监管视角`** 与 `GROUP_HQ_SUPERVISORY_VIEW` 标识；打开 `/users` 仅可见只读 `详情` 按钮，`新增租户成员`/`角色`/`停用`/`重置密码`/`强踢下线` 全部隐藏。
   - 点击 `返回集团总部` 恢复 `group_hq` 视角并安全退出。
2. **Flow 2 — 集团人员变更审批（5/5 PASS）**：
   - `hq_approver@eaop.test`（`GROUP_HR_APPROVER`）登录 `group_hq`，进入 `/personnel-changes`，批准 `华东人事对接员` 为 `华东财务主管` 发起的 `sub_a -> group_hq`（目标角色 `GROUP_AUDITOR`）变更申请，状态原子更新为 `已通过 (APPROVED)`。
3. **Flow 3 — 子公司 A 管理员、`IAM-UI-01` 角色元数据保留、审计落盘与跨子公司拒绝（9/9 PASS）**：
   - `admin_a@sub-a.test` 登录 `sub_a`，确认侧边栏无 `子公司管理`，`/organizations` 可见 `华东财务部`，`/roles` 加载正常。
   - 在 `/users` 打开 `华东财务主管`（初始持有 `FINANCE_APPROVER@ORG_ONLY/华东财务部/2027-06-30` 与 `OPS_VIEWER@ALL_TENANT`）的 `角色` 弹窗：准确回显 2 条原始绑定；新增第 3 条 `RECON_OPERATOR@ORG_AND_CHILDREN/华东财务部` 后，对比预览精确展示 `保持未修改 2 条，新增 1，修改 0，移除 0`。
   - 保存并刷新 `/users` 后，前端弹窗、详情抽屉与后端实查均确认 3 条绑定完整保留：
     `[('FINANCE_APPROVER', 'ORG_ONLY', True, '2027-06-30T12:00:00'), ('OPS_VIEWER', 'ALL_TENANT', False, None), ('RECON_OPERATOR', 'ORG_AND_CHILDREN', True, None)]`。
   - 打开 `/security-audit` 确认写入 `USER_ROLES_UPDATED` 不可篡改审计快照（含完整 `before_state`/`after_state.role_bindings`）。
   - 实时 API 跨子公司负向测试：`POST /api/v1/auth/switch-tenant {"target_tenant_code":"sub_b"}` 返回 **`HTTP 403 CROSS_TENANT_SWITCH_FORBIDDEN_403`**。
4. **Flow 4 — 低权限员工菜单/路由守卫与后端独立 403（4/4 PASS）**：
   - `viewer_a@sub-a.test`（仅 `OPS_VIEWER`）登录 `sub_a`，侧边栏隐藏 `用户管理`/`角色管理`/`子公司管理`/`人员变更审批`；直访 `/users` 自动重定向回 `/dashboard` 并弹出拦截提示（宿主验证截屏已留证）。
   - 实时 API 越权直调 `GET /api/v1/users` 返回 **`HTTP 403 FORBIDDEN_403`**。

---

## 四、模块边界、敏感信息与零扰动核查

- **目录边界核查**：全部代码修改仅位于 `platform/iam/` 与 `apps/iam-admin/`，对 `shared/`、`.github/workflows/`、`apps/reconcilex/`、`ai/`、`infrastructure/`、`apps/eaop-console/` 的改动行数为 **0**。
- **分支与工作区零扰动**：
  - `main` = `4298f60`（未动）
  - `develop` = `fb57606`（未动）
  - `integration/qsr-phase35` = `69a120b`（未动）
  - `feature/phase35-docker-remediation` = `b271cff`（历史 100% 完整保留）
  - `E:\Enterprise-AI-Operations-Platform` 主工作区与 `E:\ReconcileX` 原始备份零触碰。
- **敏感信息与大文件扫描**：全量扫描变更文件（内网 IP 段、私钥 PEM 标头、GitHub/API Token 前缀）命中数为 **0**；无真实客户数据、无生产密码与 Token 泄露。
- **未测试 / 待后续阶段事项（诚实留档）**：
  1. `.github/workflows/ci-iam.yml` 的 `iam-admin-console-build` Job 当前尚未包含 `npm test`（Vitest 已在本地实测 6/6 通过，跨模块修改 CI 需由 W1/协调窗口统一加入）。
  2. 生产现网部署与 CentOS 虚拟机维护窗口操作均未执行（`NOT_DEPLOYED`）。
  3. `CON-02`（HttpOnly Cookie 双模迁移）留待后续集团统一认证专项执行。
