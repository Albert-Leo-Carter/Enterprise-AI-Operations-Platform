# EAOP QSR 40 项缺陷四维状态矩阵（W2 + W3 集成后）

> **更新日期**：2026-12-29｜**基准分支**：`integration/qsr-phase35@4810f5d`  
> **治理规范**：按 **代码修复状态 / 测试验证状态 / 集成分支状态 / 现网部署状态** 四个维度独立管理；所有未获得维护窗口授权的现网状态一律保持 `NOT_DEPLOYED`。

---

## 一、精确统计核对（总数恒等于 40 项：4 Critical + 36 High）

| 严重等级 | 总计 | 已闭环（`CLOSED_IN_INTEGRATION`） | 部分修复（`PARTIALLY_FIXED`） | 集成基线已吸收并过 CI（`ABSORBED_VERIFIED_IN_CI`） | 仍为 `OPEN`（移交 W4/W5） |
|---|---:|---:|---:|---:|---:|
| **Critical** | **4** | **2**（`T-01`、`IAM-CLI-01`） | 0 | 0 | **2**（`M4-01`、`MGW-01`） |
| **High** | **36** | **15**（W1: 2 + W2: 7 + W3: 6） | **5**（`INT-01`、`M4-05`、`MGW-03`、`CON-01`、`RX-03`） | **2**（`M4-03`、`MGW-05`） | **14** |
| **合计** | **40** | **17** | **5** | **2** | **16** |

- **校验公式**：`17 (已闭环) + 5 (部分修复) + 2 (基线已吸收) + 16 (OPEN) = 40`（`4 Critical + 36 High`，100% 守恒）。
- **剩余需代码修复净总数**：**21 项**（**2 Critical** + **14 High `OPEN`** + **5 High `PARTIALLY_FIXED`**），全部分配至 **W4** 与 **W5**。
- **现网部署状态**：全部 40 项均为 `NOT_DEPLOYED`。

---

## 二、40 项缺陷四维状态明细

### Critical（4 项）
| ID | 模块 | 代码状态 | 测试与 CI 状态 | 集成状态 | 现网状态 | 归属 / 说明 |
|---|---|---|---|---|---|---|
| **T-01** | M3 测试 | `FIXED` (`dbfeded`, `382b7b3`) | `L4_PG16_CI_PASS` (Job `161885351733`, `161885352987`) | `CLOSED_IN_INTEGRATION` (`1e27cef`) | `NOT_DEPLOYED` | **W1 已闭环** |
| **IAM-CLI-01** | IAM CLI | `FIXED` (`ed45466`, `ba3008a`) | `L4_PG16_CI_PASS` (Job `162194772715`) | `CLOSED_IN_INTEGRATION` (`252bea0`) | `NOT_DEPLOYED` | **W2 已闭环**（逐租户 `eaop_platform_core.rls` + 零用户 fail-closed） |
| **M4-01** | Agent Engine | `OPEN` | `OPEN` | `OPEN_IN_INT` | `NOT_DEPLOYED` | 移交 **W4** |
| **MGW-01** | Model Gateway | `OPEN` | `OPEN` | `OPEN_IN_INT` | `NOT_DEPLOYED` | 移交 **W4** |

### High（36 项）
| ID | 模块 | 代码状态 | 测试与 CI 状态 | 集成状态 | 现网状态 | 归属 / 说明 |
|---|---|---|---|---|---|---|
| **CI-01**（含 `T-03`） | CI/CD | `FIXED` (`dbfeded`, `382b7b3`, `4810f5d`) | `CI_7_WORKFLOWS_PASS` | `CLOSED_IN_INTEGRATION` | `NOT_DEPLOYED` | **W1 已闭环**（含 `CMR-W2-01` Vitest 接入） |
| **T-02** | ReconcileX CI | `FIXED` (`dbfeded`, `382b7b3`) | `L4_L5_CI_PASS` (Job `162194773539`) | `CLOSED_IN_INTEGRATION` | `NOT_DEPLOYED` | **W1 已闭环** |
| **IAM-01** | IAM | `FIXED` (`ed45466`, `4e2b956`) | `L4_PG16_CI_PASS` (Job `162194772715`) | `CLOSED_IN_INTEGRATION` (`252bea0`) | `NOT_DEPLOYED` | **W2 已闭环**（Alembic `0002_session_token_version` + 跨租户刷新 401） |
| **IAM-02** | IAM | `FIXED` (`ed45466`) | `L2_L3_CI_PASS` (Job `162194773108`) | `CLOSED_IN_INTEGRATION` (`252bea0`) | `NOT_DEPLOYED` | **W2 已闭环**（角色分配与人事审批权限上限校验） |
| **IAM-03** | IAM | `FIXED` (`ed45466`) | `L2_L3_CI_PASS` (Job `162194773108`) | `CLOSED_IN_INTEGRATION` (`252bea0`) | `NOT_DEPLOYED` | **W2 已闭环**（`check_internal_authz` 按权限收敛 `role_scopes`） |
| **IAM-04** | IAM | `FIXED` (`ed45466`) | `L4_PG16_CI_PASS` (Job `162194772715`) | `CLOSED_IN_INTEGRATION` (`252bea0`) | `NOT_DEPLOYED` | **W2 已闭环**（Refresh 轮换与人事审批 `FOR UPDATE` 行锁） |
| **IAM-CLI-02** | IAM CLI | `FIXED` (`ed45466`) | `L4_PG16_CI_PASS` (Job `162194772715`) | `CLOSED_IN_INTEGRATION` (`252bea0`) | `NOT_DEPLOYED` | **W2 已闭环**（SoD/人类校验、重跑停用同步+吊销+审计、`--reconcilex-db-url-env`） |
| **IAM-UI-01** | IAM Admin | `FIXED` (`ed45466`) | `VITEST_CI_PASS` (Job `162194773102`, `CMR-W2-01`) | `CLOSED_IN_INTEGRATION` (`252bea0`) | `NOT_DEPLOYED` | **W2 已闭环**（`UsersView` 按行保真 `org_unit_id`/`data_scope`/`expires_at`） |
| **T-04** | IAM 测试 | `FIXED` (`ed45466`, `ba3008a`) | `L4_L5_CI_PASS` (Job `162194772715`) | `CLOSED_IN_INTEGRATION` (`252bea0`) | `NOT_DEPLOYED` | **W2 已闭环**（11 表 PG16 RLS + 真实 `redis_store` 吊销 + 跨租户 Refresh） |
| **RX-01** | ReconcileX | `FIXED` (`7a1512c`) | `L4_L5_CI_PASS` (Job `162194773539`) | `CLOSED_IN_INTEGRATION` (`1059cb5`) | `NOT_DEPLOYED` | **W3 已闭环**（防覆写绑定、`ON CONFLICT`、`jti` 吊销、`AUTH_MODE` 白名单） |
| **RX-02** | ReconcileX | `FIXED` (`7a1512c`) | `L2_L3_CI_PASS` (Job `162194773261`) | `CLOSED_IN_INTEGRATION` (`1059cb5`) | `NOT_DEPLOYED` | **W3 已闭环**（SFTP DNS SSRF + 先验 Host Key 指纹后认证） |
| **RX-03** | ReconcileX / C2R | `PARTIALLY_FIXED` (`7a1512c`) | `L2_L3_CI_PASS` (ReconcileX 侧) | `PARTIAL_IN_INT` | `NOT_DEPLOYED` | **W3 ReconcileX 侧已闭环**（Nginx `$remote_addr` + `TRUSTED_PROXY_IPS` + 账号级限流）；**C2R 蓝图侧移交 W5** |
| **RX-04** | ReconcileX | `FIXED` (`7a1512c`) | `L2_L3_CI_PASS` (Job `162194773261`) | `CLOSED_IN_INTEGRATION` (`1059cb5`) | `NOT_DEPLOYED` | **W3 已闭环**（`/auth/me` 返回 `ctx` 权限、`verify_password` 恒定时间、`iam` 禁本地登录） |
| **RX2-01** | ReconcileX | `FIXED` (`7a1512c`) | `L4_L5_CI_PASS` + 双活 Worker 实测 | `CLOSED_IN_INTEGRATION` (`1059cb5`) | `NOT_DEPLOYED` | **W3 已闭环**（`task_heartbeat.py` 周期心跳 + 看门狗锁存活校验） |
| **RX2-02** | ReconcileX | `FIXED` (`7a1512c`) | `L4_L5_CI_PASS` (Job `162194773539`) | `CLOSED_IN_INTEGRATION` (`1059cb5`) | `NOT_DEPLOYED` | **W3 已闭环**（批量复核与聚类 AI 分布式锁 + `FOR UPDATE` 行锁） |
| **RX2-03** | ReconcileX | `FIXED` (`7a1512c`) | `L2_L3_CI_PASS` (Job `162194773261`) | `CLOSED_IN_INTEGRATION` (`1059cb5`) | `NOT_DEPLOYED` | **W3 已闭环**（`llm_gateway.py` 出站强制 `mask_pii_dict` Fail-Closed 脱敏） |
| **M4-03** | Agent Engine | `FIXED_IN_DEVELOP` (`5c449b9`) | `L4_PG16_CI_PASS` (Job `161874592710`) | `ABSORBED_VERIFIED_IN_CI` | `NOT_DEPLOYED` | 已吸收并过 CI，禁止重复开发 |
| **MGW-05** | Model Gateway | `FIXED_IN_FEATURE` (`910b1fc`+`b271cff`) | `L6_DOCKER_CI_PASS` (Job `161885352292`) | `ABSORBED_VERIFIED_IN_CI` | `NOT_DEPLOYED` | 已吸收并过 CI，禁止重复开发 |
| **INT-01** | C1 + C2R 集成 | `PARTIALLY_FIXED` (`8d241e0`) | `CI_M3_M4_PASS` | `PARTIAL_IN_INT` | `NOT_DEPLOYED` | 4 文件代码冲突已解；双套 Redis 模板收敛移交 **W5** |
| **M4-05** | Agent Engine / C1 | `PARTIALLY_FIXED` (`615dc1f`) | `L5_REDIS_CI_PASS` (C1 部分) | `PARTIAL_IN_INT` | `NOT_DEPLOYED` | 移交 **W4** |
| **MGW-03** | Model Gateway / C1 | `PARTIALLY_FIXED` (`615dc1f`) | `L5_REDIS_CI_PASS` (C1 部分) | `PARTIAL_IN_INT` | `NOT_DEPLOYED` | 移交 **W4** |
| **CON-01** | EAOP Console | `PARTIALLY_FIXED` (`910b1fc`) | `L6_NGINX_CI_PASS` (Job `161885352292`) | `PARTIAL_IN_INT` | `NOT_DEPLOYED` | 移交 **W5** |
| **M4-02 / M4-04 / T-05** | Agent Engine | `OPEN` | `OPEN` | `OPEN_IN_INT` | `NOT_DEPLOYED` | 移交 **W4**（3 项） |
| **MGW-02 / MGW-04 / MGW-06 / T-06** | Model Gateway | `OPEN` | `OPEN` | `OPEN_IN_INT` | `NOT_DEPLOYED` | 移交 **W4**（4 项） |
| **CON-02** | 三前端 + IAM | `OPEN` | `OPEN` | `OPEN_IN_INT` | `NOT_DEPLOYED` | 按审批双模过渡，W4+W5 后实施 |
| **C2R-01 / C2R-02** | Docker C2R | `OPEN` | `OPEN` | `OPEN_IN_INT` | `NOT_DEPLOYED` | 移交 **W5**（2 项） |
| **C3-01 ~ C3-04** | PG16 C3 | `OPEN` | `OPEN` | `OPEN_IN_INT` | `NOT_DEPLOYED` | 移交 **W5**（4 项） |
