# EAOP QSR 40 项缺陷四维状态矩阵（Phase 3.5 W1–W5 全量收口终版）

> **更新日期**：2026-12-29｜**最终代码验证基线**：`integration/qsr-phase35@f6d55ab`（全部 8 条 GitHub Actions 工作流 100% 绿灯）  
> **治理规范**：按 **代码修复状态 / 测试与 CI 状态 / 集成分支状态 / 现网部署状态** 四维独立管理；所有未获得维护窗口授权的现网状态一律保持 `NOT_DEPLOYED`。

---

## 一、精确统计核对（总数恒等于 40 项：4 Critical + 36 High）

| 严重等级 | 总计 | 已闭环（`CLOSED_IN_INTEGRATION`） | 基线吸收并过 CI（`ABSORBED_VERIFIED_IN_CI`） | 审批延期分阶段（`DEFERRED_BY_APPROVAL`） | 仍为 `OPEN` |
|---|---:|---:|---:|---:|---:|
| **Critical** | **4** | **4**（W1: 1 + W2: 1 + W4: 2） | 0 | 0 | **0** |
| **High** | **36** | **33**（W1: 2 + W2: 7 + W3: 6 + W4: 9 + W5: 9） | **2**（`M4-03`、`MGW-05`） | **1**（`CON-02`） | **0** |
| **合计** | **40** | **37** | **2** | **1** | **0** |

- **校验公式**：`37 (已闭环) + 2 (基线吸收并过 CI) + 1 (审批延期双模迁移 CON-02) + 0 (OPEN) = 40`（`4 Critical + 36 High`，100% 守恒）。
- **本轮授权范围内净余待修复数**：**0 Critical / 0 High**（`CON-02` 按正式审批事项第 3 条批准采用 HttpOnly Cookie 双模过渡、分阶段迁移，本阶段明确不执行前端认证切换）。
- **现网部署状态**：全部 40 项均为 `NOT_DEPLOYED`。

---

## 二、40 项缺陷四维状态明细

### Critical（4 / 4 全部闭环）
| ID | 模块 | 归属 | 代码状态 | 测试与 CI 状态 | 集成状态 | 现网状态 |
|---|---|---|---|---|---|---|
| **T-01** | M3 测试 | W1 | `FIXED` (`dbfeded`, `382b7b3`) | `L4_PG16_CI_PASS` (`52439265013` / `162217971932`) | `CLOSED_IN_INTEGRATION` | `NOT_DEPLOYED` |
| **IAM-CLI-01** | IAM CLI | W2 | `FIXED` (`ed45466`, `ba3008a`) | `L4_PG16_CI_PASS` (`52432346382` / `162194772715`) | `CLOSED_IN_INTEGRATION` | `NOT_DEPLOYED` |
| **M4-01** | Agent Engine | W4 | `FIXED` (`d0972f7`) | `L2_L4_CI_PASS` (`52439264994` / `162217972120`, `162217971782`) | `CLOSED_IN_INTEGRATION` | `NOT_DEPLOYED` |
| **MGW-01** | Model Gateway | W4 | `FIXED` (`d0972f7`, `515163a`) | `L4_PG16_5CONC_CI_PASS` (`52439265013` / `162217971932`) | `CLOSED_IN_INTEGRATION` | `NOT_DEPLOYED` |

### High（36 项：33 闭环 + 2 基线吸收过 CI + 1 审批延期）
| ID | 模块 | 归属 | 代码状态 | 测试与 CI 状态 | 集成状态 | 现网状态 |
|---|---|---|---|---|---|---|
| **CI-01**（含 `T-03`） | CI/CD | W1+W5 | `FIXED` (`dbfeded`, `4810f5d`, `a860f33`, `f6d55ab`) | `8_WORKFLOWS_100PCT_PASS` | `CLOSED_IN_INTEGRATION` | `NOT_DEPLOYED` |
| **T-02** | ReconcileX CI | W1 | `FIXED` (`dbfeded`, `382b7b3`) | `L4_L5_CI_PASS` (`52439265012` / `162217971695`) | `CLOSED_IN_INTEGRATION` | `NOT_DEPLOYED` |
| **IAM-01 ~ IAM-04** | IAM | W2 | `FIXED` (`ed45466`, `4e2b956`) | `L4_L5_CI_PASS` (`52432346382`) | `CLOSED_IN_INTEGRATION` | `NOT_DEPLOYED` |
| **IAM-CLI-02** | IAM CLI | W2 | `FIXED` (`ed45466`) | `L4_PG16_CI_PASS` (`52432346382`) | `CLOSED_IN_INTEGRATION` | `NOT_DEPLOYED` |
| **IAM-UI-01** | IAM Admin | W2 | `FIXED` (`ed45466`) | `VITEST_CI_PASS` (`52432346382` / `162194773102`) | `CLOSED_IN_INTEGRATION` | `NOT_DEPLOYED` |
| **T-04** | IAM 测试 | W2 | `FIXED` (`ed45466`, `ba3008a`) | `L4_L5_CI_PASS` (`52432346382` / `162194772715`) | `CLOSED_IN_INTEGRATION` | `NOT_DEPLOYED` |
| **RX-01 / RX-02 / RX-04** | ReconcileX | W3 | `FIXED` (`7a1512c`) | `L2_L5_CI_PASS` (`52439265012`) | `CLOSED_IN_INTEGRATION` | `NOT_DEPLOYED` |
| **RX2-01 ~ RX2-03** | ReconcileX | W3 | `FIXED` (`7a1512c`) | `L4_L5_CELERY_PASS` (`52439265012`) | `CLOSED_IN_INTEGRATION` | `NOT_DEPLOYED` |
| **RX-03** | ReconcileX + C2R | W3+W5 | `FIXED` (`7a1512c` + `786b999`) | `L2_GATE_CI_PASS` (`52439265012` + `f6d55ab`) | `CLOSED_IN_INTEGRATION` | `NOT_DEPLOYED` |
| **M4-02 / M4-04 / M4-05 / T-05** | Agent Engine | W4 | `FIXED` (`d0972f7`) | `L2_L5_CI_PASS` (`52439264994` + `52439265094`) | `CLOSED_IN_INTEGRATION` | `NOT_DEPLOYED` |
| **MGW-02 / MGW-03 / MGW-04 / MGW-06 / T-06** | Model Gateway | W4 | `FIXED` (`d0972f7`, `515163a`) | `L2_L5_CI_PASS` (`52439265013` + `52439265094`) | `CLOSED_IN_INTEGRATION` | `NOT_DEPLOYED` |
| **INT-01** | C1 + C2R 集成 | W1+W5 | `FIXED` (`8d241e0` + `786b999`) | `CI_PASS`（4 文件契约统一 + 4 冗余旧文件清理） | `CLOSED_IN_INTEGRATION` | `NOT_DEPLOYED` |
| **CON-01** | EAOP Console | Dev+W5 | `FIXED` (`910b1fc` + `786b999`) | `L6_NGINX_CI_PASS` (`52439265094` 含无尾斜杠 403 + `security_headers.conf`) | `CLOSED_IN_INTEGRATION` | `NOT_DEPLOYED` |
| **C2R-01 / C2R-02** | Docker C2R | W5 | `FIXED` (`786b999`) | `CI_PASS`（`health.py` 委托 `platform_core`；`celery-beat` 探针待 Slot 4 L6 实测复签） | `CLOSED_IN_INTEGRATION` | `NOT_DEPLOYED` |
| **C3-01 ~ C3-04** | PG16 C3 | W5 | `FIXED` (`786b999`, `c5e1f39`) | `L6_LIVE_PG16_CI_PASS` (`CI - PG16 DR Scripts #5` `f6d55ab` 71/71 + 实机备份恢复通过) | `CLOSED_IN_INTEGRATION` | `NOT_DEPLOYED` |
| **M4-03** | Agent Engine | Dev | `FIXED_IN_DEVELOP` (`5c449b9`) | `L4_PG16_CI_PASS` (`52439264994`) | `ABSORBED_VERIFIED_IN_CI` | `NOT_DEPLOYED` |
| **MGW-05** | Model Gateway | Dev+C2R | `FIXED_IN_FEATURE` (`910b1fc`+`b271cff`) | `L6_DOCKER_CI_PASS` (`52439265094`) | `ABSORBED_VERIFIED_IN_CI` | `NOT_DEPLOYED` |
| **CON-02** | 三前端 + IAM | 审批延期 | `DEFERRED` | — | `DEFERRED_BY_APPROVAL` | `NOT_DEPLOYED` |

---

## 三、7 项历史验收偏差（`COR-01` ~ `COR-07`）核销状态

| 编号 | 原偏差概述 | 整改提交 | 核销状态 | 生产前补签要求 |
|---|---|---|---|---|
| **COR-01** | C1 `RunCoordinator` Redis 故障降级 `memory_fallback` 脑裂 | W4 `d0972f7` | **VERIFIED_IN_CI**（生产 fail-closed 503 + 单测/Redis7 CI） | 无 |
| **COR-02** | C2R `HEALTH_REQUIRE_REDIS=false` 逻辑失效 | W5 `786b999` | **VERIFIED_IN_CI**（接入 `eaop_platform_core.health` + 单测全绿） | 无 |
| **COR-03** | C2R `celery-beat` 探针 `/proc` 自匹配假健康 | W5 `786b999` | **CODE_AND_GATE_VERIFIED** | 生产前于 Slot 4 补跑杀进程转 `unhealthy` L6 实测 |
| **COR-04** | C2R `reconcilex` 蓝图残留 `--forwarded-allow-ips '*'` | W3 `7a1512c` + W5 `786b999` | **VERIFIED_IN_CI**（应用侧与 C2R 蓝图双端收敛至 `TRUSTED_PROXY_IPS`） | 无 |
| **COR-05** | C3 `pg16_restore_verify.sh` 吞错/错选 globals/零库内校验 | W5 `786b999` + CI `f6d55ab` | **VERIFIED_IN_LIVE_PG16_CI**（Linux 实机 backup→restore_verify + 内置 SQL 断言全绿） | 生产前于 Slot 4 补跑双实例备份恢复 L6 实测 |
| **COR-06** | C3 `pg16_backup.sh` 无静态加密/权限审计失效 | W5 `786b999` + CI `f6d55ab` | **VERIFIED_IN_CI**（生产默认 `age`/`gpg` 加密 + 先检后建 + 密钥托管元数据） | 生产前离线双人托管加密密钥与 MultiFernet 密钥 |
| **COR-07** | C3-07 回归栈 CLI 暴露明文密码与注入 `eaop_ai_owner` | W5 `786b999` + CI `f6d55ab` | **VERIFIED_IN_CI**（移除运行态 `MIGRATION_DATABASE_URL` + C2R 无参探针） | 生产前于 Slot 4 补跑 `docker inspect`/`ps` 零明文审计 |
