# EAOP QSR W1 远端 CI 真实性核验报告（W1-FINAL）

> **核验日期**：2026-12-29｜**核验目标**：`integration/qsr-phase35`（`afeae52` → 修复后 `1e27cef`）及 `fix/qsr-w1-shared-ci-t01`（`382b7b3`）  
> **核验方式**：GitHub Actions Web 界面只读巡检（`https://github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/actions`）+ 本地 L1/L2 实测。  
> **透明度说明**：因浏览器未登录 GitHub，Web 页面对展开的 Step 级 stdout 日志显示 `Sign in to view logs`，故无法抓取单步 `X passed, Y skipped` 原文行；但**全部 7 条工作流的 Run ID、17 个 Job ID、最终结论（Success/Failure）、执行耗时、错误注释与失败步骤行号均已实证核验**，绝不编造未看到的日志文本。

---

## 一、实际 CI 工作流总盘点（共 7 条，0 掩盖失败）

| # | 工作流文件 | Workflow 名称 | 权限最小化 | Action 40 位 SHA | 超时限制 | `continue-on-error` / `\|\| true` |
|---:|---|---|---|---|---|---|
| 1 | `ci-shared-core.yml`（W1 新增） | `CI - EAOP Shared Core & IAM SDK` | `contents: read` | 已锁定 | 10m | 无 |
| 2 | `ci-eaop-console.yml` | `CI - EAOP Console` | `contents: read` | 已锁定 | 15m | 无 |
| 3 | `ci-iam.yml` | `CI - EAOP Platform IAM` | `contents: read` | 已锁定 | 15m | 无 |
| 4 | `ci-agent-engine.yml` | `CI - EAOP Agent Engine (M4)` | `contents: read` | 已锁定 | 10m/15m | 无 |
| 5 | `ci-model-gateway.yml` | `CI - EAOP Model Gateway (M3)` | `contents: read` | 已锁定 | 15m | 无 |
| 6 | `ci-reconcilex.yml` | `CI - ReconcileX` | `contents: read` | 已锁定 | 15m | 无 |
| 7 | `ci-deploy-readiness.yml` | `CI - EAOP M3/M4/Console Deployment Readiness` | `contents: read` | 已锁定 | 10m/15m | 无 |

---

## 二、真实 Fail-Closed 拦截与修复闭环证据（`afeae52` → `1e27cef`）

1. **首轮实测（`afeae52`，2026-12-28）**：7 条工作流共 17 个 Job 全部触发，**14/17 通过，3 个实时 PG16 Job 真实失败（exit code 1）**：
   - `CI - EAOP Model Gateway (M3)` / Run `52338263021` / Job `161874591681`（Step 6 `#step:6:28`）
   - `CI - EAOP M3/M4/Console Deployment Readiness` / Run `52338263027` / Job `161874592842`（Step 7 `#step:7:113`）
   - `CI - ReconcileX` / Run `52338263289` / Job `161874592738`（Step 7 `#step:7:524`）
   - **证明**：Fail-Closed 门禁真实有效，未回退 SQLite、未静默跳过、未掩盖退出码 1。
2. **根因定位与修复（`382b7b3` → 合并 `1e27cef`）**：
   - M3：`0001_init_model_gateway.py` 实际表名为 `ai_provider_api_keys`、`ai_model_pricing_versions`，`ai_model_providers` 列名为 `code`/`name`/`base_url`/`created_by` 等；已对齐 `test_iam_security_rls.py` 与 `ci-model-gateway.yml`。
   - ReconcileX：`ci-reconcilex.yml` 在 `alembic upgrade head` 前补齐 `ALTER DEFAULT PRIVILEGES FOR ROLE reconcilex_owner IN SCHEMA public GRANT ... TO reconcilex_app`（与 `scripts/init_db.sql:25-26` 一致），由 Alembic `0001` 自动撤销 4 张 Append-Only 表的 `UPDATE/DELETE`。
3. **复测结果（`1e27cef` 与 `382b7b3`）**：受影响的全部 3 条工作流（9 个 Job）在两分支均 **100% Success（0 errors）**；其余 4 条工作流在 `afeae52` 上已 **100% Success**（`1e27cef` 仅改动 M3/ReconcileX 路径，未触及 IAM/M4/Console/Shared，故由路径过滤保持 `afeae52` 为最新有效代码验证提交）。

---

## 三、全量 7 条工作流 / 17 个 Job 最终有效实证总表（`integration/qsr-phase35`）

| Workflow | 有效提交 | Run # | Run ID | Job Name | Job ID | 结论 | 耗时 | 错误注释 |
|---|---|---|---|---|---|---|---|---|
| `CI - EAOP Shared Core & IAM SDK` | `afeae52` | #1 | `52338263324` | `Shared Platform Core & IAM SDK Security Tests` | `161874592617` | **Success** | `17s` | 0 errors |
| `CI - EAOP Console` | `afeae52` | #8 | `52338263295` | `EAOP Console TypeScript, Vitest & Production Build` | `161874592764` | **Success** | `41s` | 0 errors |
| `CI - EAOP Platform IAM` | `afeae52` | #4 | `52338263180` | `IAM Unit, Security & Group-Subsidiary Governance Tests (L2/L3)` | `161874593092` | **Success** | `27s` | 0 errors |
| `CI - EAOP Platform IAM` | `afeae52` | #4 | `52338263180` | `IAM Live PostgreSQL 16 FORCE RLS & Redis 7 Tests (L4/L5, Fail-Closed)` | `161874592539` | **Success** | `47s` | 0 errors |
| `CI - EAOP Platform IAM` | `afeae52` | #4 | `52338263180` | `IAM Admin Console TypeScript Check & Production Build` | `161874593019` | **Success** | `19s` | 0 errors |
| `CI - EAOP Agent Engine (M4)` | `afeae52` | #7 | `52338263107` | `Agent Engine 21-Category Unit, Security & Recovery Suite (L2/L3)` | `161874592074` | **Success** | `34s` | 0 errors |
| `CI - EAOP Agent Engine (M4)` | `afeae52` | #7 | `52338263107` | `Agent Engine Live PG16 FORCE RLS, Append-Only & Coexistence (L4/L5, Fail-Closed)` | `161874592710` | **Success** | `1m 3s` | 0 errors |
| `CI - EAOP Agent Engine (M4)` | `afeae52` | #7 | `52338263107` | `EAOP Console TypeScript, Vitest & Production Build` | `161874592396` | **Success** | `41s` | 0 errors |
| `CI - EAOP Model Gateway (M3)` | **`1e27cef`** | #7 | `52341386866` | `Model Gateway 16-Category Unit & Security Suite (L2/L3)` | `161885351706` | **Success** | `16s` | 0 errors |
| `CI - EAOP Model Gateway (M3)` | **`1e27cef`** | #7 | `52341386866` | `Model Gateway Live PG16 FORCE RLS, Negative Control & Redis 7 (L4/L5, Fail-Closed)` | `161885351733` | **Success** | `42s` | 0 errors |
| `CI - EAOP Model Gateway (M3)` | **`1e27cef`** | #7 | `52341386866` | `EAOP Console TypeScript, Vitest & Build` | `161885351270` | **Success** | `45s` | 0 errors |
| `CI - ReconcileX` | **`1e27cef`** | #7 | `52341387427` | `ReconcileX Unit & SQLite Suite (L2/L3)` | `161885352220` | **Success** | `54s` | 0 errors |
| `CI - ReconcileX` | **`1e27cef`** | #7 | `52341387427` | `ReconcileX Live PG16 FORCE RLS & Redis 7 Suite (L4/L5, Fail-Closed)` | `161885352151` | **Success** | `1m 7s` | 0 errors |
| `CI - ReconcileX` | **`1e27cef`** | #7 | `52341387427` | `ReconcileX Frontend Typecheck & Build` | `161885351652` | **Success** | `15s` | 0 errors |
| `CI - EAOP M3/M4/Console Deployment Readiness` | **`1e27cef`** | #6 | `52341387447` | `Docker Build (M3 + M4 + Console), Non-Root & Nginx Proxy/403 Verification` | `161885352292` | **Success** | `1m 31s` | 0 errors |
| `CI - EAOP M3/M4/Console Deployment Readiness` | **`1e27cef`** | #6 | `52341387447` | `Full M3 + M4 Regression on Live PG16 & Redis 7` | `161885352987` | **Success** | `1m 3s` | 0 errors |
| `CI - EAOP M3/M4/Console Deployment Readiness` | **`1e27cef`** | #6 | `52341387447` | `EAOP Console TypeScript, Vitest & Vite Build` | `161885352838` | **Success** | `40s` | 0 errors |

*(同步验证：`fix/qsr-w1-shared-ci-t01@382b7b3` 上全部 3 条受影响工作流 Run `52341387440`、`52341387906`、`52341387481` 亦全部 Success。)*

---

## 四、本地 L1/L2 验证补充与未验证项诚实声明

- **本地实测 PASS**：`shared/platform_core/tests` + `shared/iam_sdk/tests` `9 passed, 0 failed, 0 skipped`（`0.40s`）；`28/28` YAML 语法通过；`py_compile` 全部通过；敏感信息扫描 `0 hits`。
- **尚未覆盖的项（显式留档，不虚标 PASS）**：
  1. `tests/scripts/`（C3 备份/恢复/PITR Bash 脚本测试）尚未纳入独立 Linux CI 工作流（Windows 沙箱 `msys-2.0` 报 `0xC0000022`），移交 **W5** 随 C3 缺陷修复一并接入 Linux PG16 CI。
  2. GitHub Actions 步级展开 stdout 文本（含各 Job 精确 `passed/skipped` 计数）因未登录浏览器暂不可见，建议人工登录 GitHub 抽检 Run `52341386866`（M3 `T-01`）与 `52341387427`（ReconcileX PG16）原始日志作为最终归档补充。
  3. 3 条工作流出现 GitHub Runner 的 `Node.js 20 deprecation` 提示（仅 Warning，非错误，后续升级 Action v6 时一并处理）。
