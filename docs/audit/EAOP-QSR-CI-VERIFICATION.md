# EAOP QSR W1 测试与 CI/CD 验证证据报告（W1-06 / W1-07）

> **编制日期**：2026-12-29｜**验证对象**：`fix/qsr-w1-shared-ci-t01` (`dbfeded`) & `integration/qsr-phase35` (`afeae52`)  
> **诚实度声明**：本报告严格按 L1–L7 分层记录真实退出码、用例数与耗时；本地受限无法运行的 L4–L7 项及远端 GitHub Actions 实时日志均如实标注为 `PENDING_LIVE_CI_VERIFICATION`，**绝不将未验证项标记为 PASS**。

---

## 一、W1 CI/CD 真实性整改清单（7 条工作流）

| 工作流文件 | 新增/加固内容 | 对应缺陷 |
|---|---|---|
| `.github/workflows/ci-shared-core.yml`（新增） | 运行 `shared/platform_core/tests` + `shared/iam_sdk/tests`；`permissions: {contents: read}`；Action 锁定 40 位 SHA；`timeout-minutes: 10` | W1-05/06 |
| `.github/workflows/ci-reconcilex.yml` | 新增 `reconcilex-live-pg16-redis7` Job（`postgres:16-bookworm` + `redis:7-alpine` + `EAOP_REQUIRE_LIVE_PG16=1` Fail-Closed）；补 `permissions`、`pull_request.paths` 含自身、SHA 锁定、`timeout-minutes` | **`T-02`、`CI-01`** |
| `.github/workflows/ci-model-gateway.yml` | 实时 PG16 Job 开启 `EAOP_REQUIRE_LIVE_PG16=1` + 注入 `AI_PG16_TEST_OWNER_URL` 跑 `T-01` 负向对照；撤销审计表 `UPDATE/DELETE` 授权（仅授 `SELECT, INSERT`）；补 `permissions`/自身路径/SHA/超时 | **`T-01`、`T-03`、`CI-01`** |
| `.github/workflows/ci-agent-engine.yml` | 实时 PG16 Job 开启 `EAOP_REQUIRE_LIVE_PG16=1`；`REVOKE UPDATE, DELETE ON ai_model_call_logs, ai_key_access_audits, agent_run_events FROM eaop_ai_app`；补 `permissions`/自身路径/SHA/超时 | **`T-03`、`CI-01`** |
| `.github/workflows/ci-iam.yml` | 实时 PG16 Job 开启 `EAOP_REQUIRE_LIVE_PG16=1`；补 `permissions`/自身路径/SHA/超时 | **`CI-01`** |
| `.github/workflows/ci-eaop-console.yml` | 补 `permissions`/自身路径/SHA/`timeout-minutes` | **`CI-01`** |
| `.github/workflows/ci-deploy-readiness.yml` | 实时 PG16 Job 开启 `EAOP_REQUIRE_LIVE_PG16=1` + `AI_PG16_TEST_OWNER_URL`；撤销审计表 `UPDATE/DELETE` 授权；补 `permissions`/自身路径/SHA | **`T-01`、`T-03`、`CI-01`** |

所有工作流均已锁定官方 Action 40 位不可变 Commit SHA：
- `actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683` (`v4.2.2`)
- `actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065` (`v5.6.0`)
- `actions/setup-node@1d0ff469b7ec7b3cb9d8673fde0c81c44821de2a` (`v4.2.0`)

---

## 二、分层验证结果实录（真实退出码与原因）

| 层级 | 测试项 | 执行环境 | 退出码 | 结果统计 | 耗时 | 状态 |
|---|---|---|---:|---|---|---|
| **L1** | 28 份 CI + Docker Compose YAML 语法校验 | Windows Python 3.11.9 | `0` | `28/28 YAML_OK` | `< 1s` | **PASS** |
| **L1** | 11 个改动 Python 文件 `py_compile` 语法校验 | Windows Python 3.11.9 | `0` | `11/11 OK` | `< 1s` | **PASS** |
| **L1** | 8 份归档 QSR 文档敏感信息正则扫描 | Windows PowerShell | `0` | `0 hits` | `< 1s` | **PASS** |
| **L2** | `shared/platform_core/tests` + `shared/iam_sdk/tests` | Windows Python 3.11.9 | `0` | `9 passed, 0 failed, 0 skipped` | `0.40s` | **PASS** |
| **L2/L3** | M3/M4/IAM/ReconcileX 后端完整 pytest | Windows 本地无 `pytest-asyncio` | `4`（缺依赖） | 未执行 | — | **PENDING_LIVE_CI_VERIFICATION**（已触发 GitHub Actions） |
| **L4/L5** | PG16 `T-01`（含负向对照）、ReconcileX PG16/Redis7、M4/IAM PG16/Redis7 | Windows 本地无 Docker/PG16；GitHub Actions 已由 `afeae52` 触发 | — | API 匿名限流（HTTP 403）无法拉取日志 | — | **PENDING_LIVE_CI_VERIFICATION**（需人工在 GitHub Actions 页面核对原始日志） |
| **L6** | Docker 构建、Nginx 403/SSE、C3 脚本测试 | Windows 沙箱无 Docker，`msys-2.0 bash` 报 `0xC0000022` | `1`（环境限制） | 15 passed / 47 bash-env error | `9.16s` | **PENDING_LIVE_CI_VERIFICATION**（`ci-deploy-readiness.yml` 已在远端触发） |
| **L7** | Console / IAM Admin / ReconcileX 前端 TS + Vitest + Vite Build | 独立 Worktree 无 `node_modules` | — | 未执行 | — | **PENDING_LIVE_CI_VERIFICATION**（已触发 GitHub Actions） |

> **注（开发期真实检出）**：L2 单测 `test_ssrf_blocks_localhost_trailing_dot_and_metadata` 在首轮执行中真实检出 `SSRFBlockedError(ValueError)` 被 `except ValueError` 误吞的缺陷（`EXIT=1`），已立即修复 `shared/platform_core/eaop_platform_core/ssrf.py` 并重跑 9/9 全通过（`EXIT=0`）。

---

## 三、远端 GitHub Actions 核查入口

已推送分支 `integration/qsr-phase35`（`afeae52`）与 `fix/qsr-w1-shared-ci-t01`（`dbfeded`），将自动触发全部 7 条工作流。请人工在 GitHub Actions 页面核对以下原始日志后再授权 W2/W3：
- `https://github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/actions`
- 重点确认：`CI - EAOP Model Gateway (M3)` 的 `test_live_pg16_force_rls_and_append_only_triggers` + `test_live_pg16_rls_negative_control_detects_broken_policy` 均为 `PASSED`（0 skipped），`CI - ReconcileX` 的 `reconcilex-live-pg16-redis7` 为 `PASSED`（0 skipped），`CI - EAOP Shared Core & IAM SDK` 为 `PASSED`。
