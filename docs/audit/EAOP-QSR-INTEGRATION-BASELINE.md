# EAOP 集团统一集成基线报告（`integration/qsr-phase35`）

> **编制日期**：2026-12-29｜**基线分支**：`integration/qsr-phase35`｜**代码集成 HEAD**：`afeae52`（文档提交前；详见 `EAOP-QSR-W1-ACCEPTANCE.md` 最终 HEAD）  
> **安全声明**：未触碰 `main`（`4298f60`）、`develop`（`fb57606`）、主仓库 Worktree（`E:/Enterprise-AI-Operations-Platform`）或 C2R Worktree（`E:/EAOP-worktree-c2-remediation`）；未对任何既有功能分支执行改写历史的 rebase。

---

## 一、已整合分支清单与合并拓扑（全部采用 `--no-ff`）

| 合并次序 | 源分支 | 源 HEAD SHA | 合并提交 SHA | 整合说明 |
|---:|---|---|---|---|
| 基线 | `develop` | `fb57606` | `fb57606` | 含 M4 RLS `after_begin`（`M4-03`）、M3/M4 Dockerfile（`MGW-05` 镜像部分）、Console `/agent-api/` 代理与 `ci-deploy-readiness.yml` |
| 1 | `feature/phase35-console-hardening` (Stage B) | `0a7127f` | `cca844f` | 零冲突合入；含 Console 阶段 B 加固与 `phase35_console_hardening.spec.ts` |
| 2 | `feature/phase35-redis-reliability` (C1) | `bdef94c` | `969ff2f` | 零冲突合入；含 M3/M4 Redis 重连、`_LUA_SAFE_DECR`、`_LUA_FENCING_NEXT` 及 C1 验收套件 |
| 3 | `feature/phase35-pg16-reliability` (C3) | `c6350de` | `7343465` | 零冲突合入；含 7 份 C3 Compose、3 份备份/恢复/PITR 脚本、6 份门禁测试与文档 |
| 4 | `docs/qsr-phase35-audit` | `730afb3` | `d90398c` | 零冲突合入；归档 QSR 全部 8 份审计与整改规划文档 |
| 5 | `feature/phase35-docker-remediation` (C2R) | `b271cff` | `8d241e0` | **已完整包含历史 C2 提交 `1b4d923`，未重复合并 `feature/phase35-docker-reliability`**；手工解决 4 处预期冲突（见下节） |
| 6 | `fix/qsr-w1-shared-ci-t01` (W1) | `dbfeded` | `afeae52` | 零冲突合入；含 `T-01` 修复、`shared/platform_core`、`shared/iam_sdk` 加固及 7 条 Fail-Closed CI |

---

## 二、C1 与 C2R 冲突解决逐项记录（`8d241e0`）

| 冲突文件 | 冲突本质 | 解决策略（禁止盲目 ours/theirs） | 契约兼容保证 |
|---|---|---|---|
| `ai/agent-engine/app/main.py` | C1 调 `check_health()` 恒返 200 vs C2R 调 `evaluate_readiness()` 返 200/503 `JSONResponse` | 采用 C2R 的 `evaluate_readiness(get_settings())`，移除未使用的 `get_run_coordinator` 导入 | 真 503 + 脱敏 + 有界超时 |
| `ai/model-gateway/app/main.py` | 同上（`get_rate_limiter` vs `evaluate_readiness`） | 采用 C2R 的 `evaluate_readiness(get_settings())`，移除未使用的 `get_rate_limiter` 导入 | 真 503 + 脱敏 + 有界超时 |
| `ai/agent-engine/app/runtime/coordinator.py` | `_get_redis` 后插入点冲突；`reset_connection()` vs `reset_redis_connection()`；`check_health() -> dict` vs `check_health(*, timeout_seconds) -> tuple` | 保留 C1 全部 Lua/重连加固 + C2R `reset_run_coordinator_for_tests()`；统一为 `reset_connection(expected_client=None)`（含 `reset_redis_connection` 兼容别名）+ `probe_health(*, timeout_seconds=2.0) -> tuple[str, str \| None]`（供 `health.py`）+ `check_health(...) -> dict`（复用 `probe_health` 兼容 C1） | C1 与 C2R 测试与调用方双向兼容 |
| `ai/model-gateway/app/routing/rate_limiter.py` | 与 `coordinator.py` 完全对称 | 同上，统一 `reset_connection(expected_client=None)`、`reset_redis_connection` 别名、`probe_health()` 与 `check_health()` 双契约 | C1 与 C2R 测试与调用方双向兼容 |
| `ai/{agent-engine,model-gateway}/app/core/health.py` | C2R 原调用 `check_health(timeout_seconds=...)` 与 `reset_redis_connection()` | 同步改为调用 `probe_health(timeout_seconds=timeout_seconds)` 与 `reset_connection()` | `test_health_readiness_c2r02.py` 全兼容 |

---

## 三、刻意保留待 W2–W5 收敛的双轨资产与未修项（诚实标注）

按 W1 授权边界，以下跨模块或运维双轨资产在集成基线中**原样保留、未擅自删除或越权修改**，移交对应后续窗口：
- **双套 Redis/Compose 模板**：`infrastructure/docker/redis-reliability/`（C1）与 `infrastructure/docker/c2-remediation/redis/`（C2R）以及 `infrastructure/scripts/rollback_phase3.sh` 均已保留在基线中，统一收敛由 **W5** 执行。
- **未进入 W1 的业务与脚本缺陷**：`M4-01`、`MGW-01`、`IAM-CLI-01`、IAM/ReconcileX/M3/M4/C2R/C3 全部 High 缺陷均保持 `OPEN`，不因代码合并而标记为已修复。
- **YAML 与 Alembic 校验**：全仓 28 份 CI 与 Docker Compose YAML 均通过 `yaml.safe_load` 语法校验；Alembic 迁移链未发生冲突（`0001_init_model_gateway`、`0002_init_agent_engine`、`platform/iam`、`apps/reconcilex` 均保持单 head）。
