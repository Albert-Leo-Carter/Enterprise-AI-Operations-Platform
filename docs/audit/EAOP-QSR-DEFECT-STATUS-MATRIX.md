# EAOP QSR 40 项缺陷最新状态矩阵（W1 完成后）

> **更新日期**：2026-12-29｜**基准分支**：`integration/qsr-phase35`  
> **原则**：仅当 W1 实际落地修复并通过对应测试/CI 验证时方可标记状态变更；未进入 W1 范围的缺陷全部诚实保持 `OPEN`，绝不因分支合并而虚标关闭。

---

## 一、状态汇总统计（40 项独立缺陷 = 4 Critical + 36 High）

| 严重等级 | 总计 | W1 已修复（待 CI 终验/已验） | 集成基线已吸收（`FIXED_IN_FEATURE`） | 仍为 `OPEN`（移交 W2–W5） |
|---|---:|---:|---:|---:|
| **Critical** | **4** | **1**（`T-01`） | 0 | **3**（`M4-01`、`MGW-01`、`IAM-CLI-01`） |
| **High** | **36** | **3**（`CI-01` 含 `T-03`、`T-02`、`INT-01` 代码冲突） | **2**（`M4-03`、`MGW-05`） | **31**（含 3 项 `PARTIALLY_FIXED` 待补闭环） |
| **合计** | **40** | **4** | **2** | **34** |

> 注：W1 同时顺带修复了 `shared/iam_sdk` 全部 2 项 Medium（`IAM-07` 未知 `kid` 回源放大与 `_authz_cache` 无界）与 C1/C2R `reset_connection()` 实例比对竞态（`F-06`），并在 `shared/platform_core/health.py` 中提供了修复 `C2R-01` 的公共底座（`ai/*/app/core/health.py` 接入留待 W4/W5）。

---

## 二、40 项缺陷逐项状态总表

### Critical（4 项）
| ID | 模块 | W1 前状态 | W1 后状态 | 变更证据 / 归属窗口 |
|---|---|---|---|---|
| **T-01** | M3 测试 | `CONFIRMED` | **`FIXED_IN_W1`** | `dbfeded`：`test_iam_security_rls.py` 已补 `begin_nested()` SAVEPOINT、8 表 FORCE RLS 核验、Tenant A=1 持久性、Tenant B 四类操作拦截、无上下文 fail-closed、独立破坏性负向对照测试及 `EAOP_REQUIRE_LIVE_PG16=1` Fail-Closed 守卫 |
| **M4-01** | Agent Engine | `CONFIRMED` | **`OPEN`** | 移交 **W4**（未越权修改 M4 业务逻辑） |
| **MGW-01** | Model Gateway | `CONFIRMED` | **`OPEN`** | 移交 **W4**（未越权修改 M3 业务逻辑） |
| **IAM-CLI-01** | IAM CLI | `CONFIRMED` | **`OPEN`** | 移交 **W2**（W1 已提供 `shared/platform_core/rls.py` 公共能力） |

### High（36 项）
| ID | 模块 | W1 前状态 | W1 后状态 | 变更证据 / 归属窗口 |
|---|---|---|---|---|
| **M4-03** | Agent Engine | `FIXED_IN_FEATURE` | **`ABSORBED_IN_INTEGRATION`** | 已随 `develop@5c449b9` 纳入 `integration/qsr-phase35`，待 CI live PG16 验真关闭 |
| **MGW-05** | Model Gateway | `FIXED_IN_FEATURE` | **`ABSORBED_IN_INTEGRATION`** | Dockerfile（`develop@910b1fc`）+ `/health/ready` 503（`C2R@b271cff`）均已纳入 `integration/qsr-phase35` |
| **INT-01** | C1 + C2R 集成 | `CONFIRMED` | **`FIXED_IN_W1`**（代码冲突已解；Redis 双轨模板收敛留 W5） | `8d241e0`：4 个冲突 Python 文件统一为 `probe_health()`/`check_health()`/`reset_connection(expected_client=None)` 与 `evaluate_readiness()` |
| **CI-01**（含 `T-03`） | CI/CD | `CONFIRMED` | **`FIXED_IN_W1`** | `dbfeded`：全部 7 条工作流补 `permissions: {contents: read}`、`pull_request.paths` 含自身、Action 锁定 40 位 SHA、`timeout-minutes`；M3/M4 CI 撤销审计表 `UPDATE/DELETE` 授权；新增 `ci-shared-core.yml` |
| **T-02** | ReconcileX CI | `CONFIRMED` | **`FIXED_IN_W1`** | `dbfeded`：`ci-reconcilex.yml` 新增 `reconcilex-live-pg16-redis7` Job（PG16 + Redis7 + `EAOP_REQUIRE_LIVE_PG16=1` Fail-Closed） |
| **IAM-01 ~ IAM-04** | IAM | `CONFIRMED` | **`OPEN`** | 移交 **W2** |
| **IAM-CLI-02** | IAM CLI | `CONFIRMED` | **`OPEN`** | 移交 **W2** |
| **IAM-UI-01** | IAM Admin | `CONFIRMED` | **`OPEN`** | 移交 **W2** |
| **T-04** | IAM 测试 | `CONFIRMED` | **`OPEN`**（已加 Fail-Closed 守卫，剩余 9 表与真实 `redis_store` 用例留 W2） | 移交 **W2** |
| **RX-01 ~ RX-04** | ReconcileX | `CONFIRMED` | **`OPEN`** | 移交 **W3**（W1 已提供 `shared/platform_core/ssrf.py`） |
| **RX2-01 ~ RX2-03** | ReconcileX | `CONFIRMED` | **`OPEN`** | 移交 **W3**（W1 已提供 `shared/platform_core/redaction.py`） |
| **M4-02 / M4-04** | Agent Engine | `CONFIRMED` | **`OPEN`** | 移交 **W4**（W1 已提供 `shared/platform_core/ssrf.py`） |
| **M4-05** | Agent Engine / C1 | `PARTIALLY_FIXED` | **`OPEN`（部分修已保留）** | 移交 **W4** |
| **T-05** | Agent Engine 测试 | `CONFIRMED` | **`OPEN`** | 移交 **W4** |
| **MGW-02 / MGW-04 / MGW-06** | Model Gateway | `CONFIRMED` | **`OPEN`** | 移交 **W4**（W1 已提供 `shared/platform_core/ssrf.py`） |
| **MGW-03** | Model Gateway / C1 | `PARTIALLY_FIXED` | **`OPEN`（部分修已保留）** | 移交 **W4** |
| **T-06** | Model Gateway 测试 | `CONFIRMED` | **`OPEN`** | 移交 **W4** |
| **CON-01** | EAOP Console | `PARTIALLY_FIXED` | **`OPEN`（`develop` 代理已纳入，尾斜杠与 `add_header` 留 W5）** | 移交 **W5** |
| **CON-02** | 三前端 + IAM | `CONFIRMED` | **`OPEN`（按审批采用双模过渡，本阶段不切换认证）** | 移交 **W2/W5** 分阶段实施 |
| **C2R-01 / C2R-02** | Docker C2R | `CONFIRMED` | **`OPEN`**（W1 已在 `shared/platform_core/health.py` 提供修复底座） | 移交 **W5** |
| **C3-01 ~ C3-04** | PG16 C3 | `CONFIRMED` | **`OPEN`** | 移交 **W5** |
