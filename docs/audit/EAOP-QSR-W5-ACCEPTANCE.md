# EAOP QSR-W5 验收报告（C2R Docker + C3 PG16 + EAOP Console + 生产镜像契约）

> **验收日期**：2026-12-29  
> **开发分支**：`fix/qsr-w5-infra-c2r-c3-console`（基于 `origin/integration/qsr-phase35@196cc6e`）  
> **代码验证 SHA**：`786b999`  
> **最终验收结论**：**PASS（分支级全套本地 + 远端 Linux CI 实测通过 — 本地共享底座 9/9 + PG16 DR/C2R/INT-01/CON-01 71/71 + EAOP Console Typecheck/Vitest 24/24/Vite Build + GitHub Actions 5/5 Workflows / 13/13 Jobs 100% 绿灯；待 Slot 4 CentOS VM 补跑 4 项宿主机容器 L6 实测与总控落位 `CMR-W5-01` 并按 `--no-ff` 合并至 `integration/qsr-phase35`）**

---

## 一、分层验证总览（严格区分 L1/L2、L4/L5、L6 与现网）

| 验证层次 | 执行环境 | 命令 / 触发方式 | 实测结果 | 退出码 / 结论 |
|---|---|---|---|---|
| **L1/L2 共享底座兼容回归（只读）** | 本地 Python 3.11.9 | `PYTHONPATH=shared/platform_core;shared/iam_sdk python -m pytest -v shared/platform_core/tests shared/iam_sdk/tests` | `9 passed, 0 failed, 0 skipped` (`0.61s`) | **PASS (`0`)** |
| **L2 PG16 DR 真实 Bash 脚本与 W5 基础设施门禁** | 本地 Python 3.11.9 + Git Bash | `python -m pytest -v tests/scripts/` | `71 passed, 0 failed, 0 skipped` (`86.61s`)，覆盖 `C3-01..04`、`C2R-02`、`RX-03`、`INT-01`、`CON-01` 与 W3 运维镜像契约 | **PASS (`0`)** |
| **L2 EAOP Console TypeScript / Vitest / Vite Build** | 本地 Node v24.21.0 | `npm run typecheck && npm run test && npm run build` | `0 TS errors`；Vitest `7 files / 24 tests passed`（含新增 `echart_box_stage_b.spec.ts` 3 项）；Vite `2352 modules built in 19.61s` | **PASS (`0`)** |
| **L4/L5/L6 远端 GitHub Actions Linux CI（5 Workflows / 13 Jobs）** | GitHub Actions `ubuntu-latest`（真实 Docker、`nginx:1.27-alpine`、`postgres:16-bookworm`、`redis:7-alpine`） | `push` 至 `origin/fix/qsr-w5-infra-c2r-c3-console`（SHA `786b999`） | **5/5 Workflows、13/13 Jobs 100% Success**（详见第二节） | **PASS (`0 errors`)** |
| **L6 CentOS 宿主机隔离容器实测（Slot 4）** | CentOS 虚拟机（Slot 4，待 W4 释放） | 计划使用 `eaop-w5-*` 独立命名执行 4 项实测 | 本机无 Docker Daemon 且未越权抢占 Slot 4，**诚实标注待 Slot 4 补签** | **PENDING_SLOT4_L6** |
| **集成状态（`integration/qsr-phase35`）** | Git 远端 | 待总控复审合并并落位 `CMR-W5-01` | `PENDING_INTEGRATION`（未擅自合并 `integration`/`develop`/`main`） | **PENDING** |
| **现网生产部署状态** | CentOS 现网环境 | 禁止未授权变更 | `NOT_DEPLOYED`（现网 16 容器与 `E:\ReconcileX` 零触碰） | **NOT_DEPLOYED** |

---

## 二、GitHub Actions 远端 CI 实测证据（SHA `786b999`）

本次推送 `786b999` 至 `origin/fix/qsr-w5-infra-c2r-c3-console`，自动触发 5 条核心工作流，全部一次性绿灯：

| Workflow | Run # | Run ID | 总耗时 | Jobs 明细（Job ID / 耗时 / 结论） |
|---|---:|---|---|---|
| **`CI - EAOP Console`** | **#9** | `52436554484` | `51s` | `EAOP Console TypeScript, Vitest & Production Build` (`162208958856`, `42s`, **Success**) |
| **`CI - EAOP Model Gateway (M3)`** | **#9** | `52436554431` | `58s` | `Model Gateway 16-Category Unit & Security Suite` (`162208959189`, `23s`, **Success**)；`Live PG16 FORCE RLS & Redis 7` (`162208958922`, `47s`, **Success**)；`EAOP Console TypeScript, Vitest & Build` (`162208959183`, `36s`, **Success**) |
| **`CI - EAOP Agent Engine (M4)`** | **#8** | `52436554427` | `1m 6s` | `Agent Engine 21-Category Unit, Security & Recovery Suite` (`162208958971`, `35s`, **Success**)；`Live PG16 FORCE RLS, Append-Only & Coexistence` (`162208959043`, `57s`, **Success**)；`EAOP Console TypeScript, Vitest & Production Build` (`162208958559`, `39s`, **Success**) |
| **`CI - ReconcileX`** | **#11** | `52436554601` | `1m 18s` | `ReconcileX Unit & SQLite Suite` (`162208958585`, `1m 11s`, **Success**)；`ReconcileX Live PG16 FORCE RLS & Redis 7 Suite` (`162208959202`, `1m 9s`, **Success**)；`ReconcileX Frontend Typecheck & Build` (`162208959101`, `12s`, **Success**) |
| **`CI - EAOP M3/M4/Console Deployment Readiness`** | **#8** | `52436554424` | `1m 43s` | `Docker Build (M3 + M4 + Console), Non-Root & Nginx Proxy/403 Verification` (`162208958960`, `1m 36s`, **Success** — 实测 `nginx -t`、403 封堵、`/iam-api/`+`/ai-api/`+`/agent-api/` 反向代理与 SSE 流式传输)；`Full M3 + M4 Regression on Live PG16 & Redis 7` (`162208958859`, `1m 6s`, **Success**)；`EAOP Console TypeScript, Vitest & Vite Build` (`162208958491`, `39s`, **Success**) |

---

## 三、边界合规、敏感信息扫描与诚实留档

- **目录边界核查**：全部改动严格限定于 `ai/{model-gateway,agent-engine}/app/core/health.py`（及对应单测）、`apps/eaop-console/`、`apps/reconcilex/backend/Dockerfile.hybrid`、`infrastructure/`、`tests/scripts/` 与 `docs/audit/`；对 `shared/`、`.github/workflows/`、`platform/iam/`、`apps/iam-admin/`、`apps/reconcilex/backend/app/`、`ai/*/app/{services,runtime,routing}/` 的改动行数为 **0**。
- **敏感信息与内网 IP 扫描**：全量扫描变更与新增文件（`192.168.*`、私钥 PEM 标头、Token 前缀），命中数为 **0**。
- **诚实留档（待后续阶段项）**：
  1. `CMR-W5-01`（`.github/workflows/ci-pg16-dr-scripts.yml`）已随交接单提报总控落位，落位后将在 Linux `postgres:16-bookworm` 上持续执行 `tests/scripts/` 与真实 backup→restore 端到端验证。
  2. CentOS 宿主机 Slot 4 的 4 项隔离容器 L6 实测（`eaop-w5-*`：`celery-beat` 杀进程转 `unhealthy`、双实例备份→恢复库内断言、`docker inspect`/`ps` 零明文审计、ReconcileX 生产镜像离线导入）待 W4 释放虚拟机后串行补签。
  3. `CON-02`（三前端 `HttpOnly` Cookie 切换）按授权要求未在本窗口实施。
