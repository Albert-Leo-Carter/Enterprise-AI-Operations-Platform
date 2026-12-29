# EAOP 跨分支缺陷复核与 Git 基线报告（QSR-01 & QSR-02）

> **采集与复核时间**：2026-12-29 00:15 (+08:00)｜**方式**：全只读本地 Git 核查（未 `fetch` / 未 `commit` / 未改动任何其他 Worktree）。

---

## 一、QSR-01：Git、Worktree 与磁盘基线核查

### 1.1 当前审查 Worktree 安全性确认
| 项 | 核查结果 |
|---|---|
| 实际路径 | `C:/Users/Windows/.gemini/antigravity/worktrees/Enterprise-AI-Operations-Platform/untitled-worktree` |
| 当前分支 | `untitled-worktree`（独立本地分支，无上游跟踪） |
| 当前 HEAD | `4298f60e816d568df119ab3160ce5a4eb67cb9b8`（与 `main` / `origin/main` 完全一致，0/0） |
| 主仓库共享目录 | `E:/Enterprise-AI-Operations-Platform/.git` |
| 写入安全性判定 | **安全**：独立 Worktree，与主仓库工作区完全隔离；写入本目录 `docs/` 不会影响主仓库或 C2R Worktree。 |

### 1.2 全部 Worktree 归属与活跃写入检查
| Worktree 路径 | 检出分支 | HEAD | 工作区状态 | `.lock` 锁文件 | 是否有其他窗口正在写入 |
|---|---|---|---|---|---|
| `E:/Enterprise-AI-Operations-Platform`（主仓库） | `feature/phase35-pg16-reliability` | `c6350de` | 干净（与 origin 一致） | 无 | **否**（空闲） |
| `E:/EAOP-worktree-c2-remediation` | `feature/phase35-docker-remediation` | `b271cff` | 干净（与 origin 一致） | 无 | **否**（空闲） |
| `…/untitled-worktree`（本审查窗口） | `untitled-worktree` | `4298f60` | 干净（= main） | 无 | 本窗口专属 |

### 1.3 重点特性分支与提交关系（以 `main@4298f60` 为基准）
| 分支 | HEAD SHA | 最后提交时间 | 相对 `main` 提交数 | 与 `origin` 同步状态 | 实际完成状态判定 |
|---|---|---|---:|---|---|
| `main` | `4298f60` | 2026-12-25 14:35 | 0 | 同步 | 仅至 Phase 3 M4，缺 `develop` 及全部 Phase 3.5 |
| `develop` | `fb57606` | 2026-12-25 21:37 | +10 | 同步 | 已含 pre-m5 文档、VM 部署就绪修复、M4 RLS `after_begin` 修复 |
| `feature/phase35-console-hardening` (Stage B) | `0a7127f` | 2026-12-25 22:10 | +12（比 dev +2） | 同步 | 功能完成，但 `EChartBox.vue` 存卸载竞态与丢帧（Medium） |
| `feature/phase35-redis-reliability` (C1) | `bdef94c` | 2026-12-25 23:55 | +12（比 dev +2） | 同步 | 核心 Lua/重连完成，但留 `memory_fallback` 脑裂且与 C2R 4 文件冲突 |
| `feature/phase35-docker-reliability` (C2) | `1b4d923` | 2026-12-26 09:37 | +14（比 dev +4） | **本地领先 origin 1 提交**（已含于 C2R 远端） | 已被 C2R 完整继承并超越，合并时以 C2R 为准 |
| `feature/phase35-docker-remediation` (C2R) | `b271cff` | 2026-12-26 12:44 | +15（比 dev +5） | 同步 | 交付 16 容器蓝图与就绪探针，但存 2 High（`health.py`、`celery-beat`）及 `--forwarded-allow-ips '*'` |
| `feature/phase35-pg16-reliability` (C3) | `c6350de` | 2026-12-27 14:15 | +19（比 dev +9） | 同步 | 交付脚本/Compose/文档齐全，但存 4 High（恢复吞错/假验证/明文凭据/未加密） |

> 另注：`docs/pre-m5-architecture-and-ops-review` (`dc66be0`) 仅在本地，但已完整合入 `develop`，无丢失风险。

### 1.4 Windows 开发机磁盘空间核查
| 盘符 | 总容量 | 可用空间 | 评估 |
|---|---:|---:|---|
| `C:\` | 298.9 GB | **70.8 GB** | 充足（可承载审查 Worktree 与日志） |
| `D:\` | 176.7 GB | **70.2 GB** | 充足 |
| `E:\` | 119.2 GB | **38.1 GB** | **可用但需控制**：主仓库与 C2R Worktree 位于 `E:\`，新增并行 Worktree 建议控制在 2 个以内并避免在 `E:\` 重复生成多份 `node_modules`/venv 镜像缓存。 |

---

## 二、QSR-02：36 个缺陷文件跨分支变动核查矩阵

对台账中涉及 `main` 基线的 36 个核心文件逐一执行 `git diff --name-only main <branch> -- <file>`，结果如下：

### 2.1 在未合并分支中被改动过的 9 个文件
| 文件路径 | 改动所在分支 | 对应缺陷 | 复核判定 |
|---|---|---|---|
| `ai/agent-engine/app/core/rls.py` | `develop` 及全部 5 条 Phase 3.5 分支 | `M4-03` | **`FIXED_IN_FEATURE`**（已加 `Session.after_begin` 与 PG16 回归测试，禁止重复修） |
| `ai/model-gateway/Dockerfile` | `develop` 及全部 5 条 Phase 3.5 分支 | `MGW-05`（镜像部分） | **`FIXED_IN_FEATURE`**（已对齐 `shared/iam_sdk` 与 `bookworm`） |
| `ai/model-gateway/app/main.py` | C1、C2R | `MGW-05`（探针部分）、`INT-01` | **`FIXED_IN_FEATURE`**（C2R 已返回真 503，但与 C1 存在合并冲突） |
| `ai/agent-engine/Dockerfile` | `develop` 及全部 5 条 Phase 3.5 分支 | M4-09（Medium） | `FIXED_IN_FEATURE`（白名单 COPY + `.dockerignore`） |
| `apps/eaop-console/nginx.conf` | `develop` 及全部 5 条 Phase 3.5 分支 | `CON-01` | **`PARTIALLY_FIXED`**（已补 `/agent-api/` 与动态 `/iam-api/` DNS，但留 `/internal/` 无尾斜杠漏拦与 `add_header` 覆盖） |
| `ai/agent-engine/app/runtime/coordinator.py` | C1、C2R | `M4-05`、`INT-01` | **`PARTIALLY_FIXED`**（C1 修了并发归零与 Fencing Lua，但留脑裂与接口冲突） |
| `ai/agent-engine/app/services/run_service.py` | C1（仅 1 行） | `M4-04`、`M4-05` | `CONFIRMED`（未修 HITL 提权、SQL Fencing 与 `IntegrityError`） |
| `ai/model-gateway/app/routing/rate_limiter.py` | C1、C2R | `MGW-03`、`INT-01` | **`PARTIALLY_FIXED`**（C1 修了重连韧性，但未修多作用域非原子 TOCTOU） |
| `ai/agent-engine/app/main.py` | C1、C2R | `INT-01` | 冲突文件（C2R 真 503 覆盖 C1 恒 200） |

### 2.2 其余 27 个缺陷文件（跨全部分支零改动）
`langgraph_engine.py`、`executor.py`、`agent-engine/core/security.py`、`registry_service.py`、`invocation_service.py`、`ssrf.py`、`pricing_service.py`、`test_iam_security_rls.py`、`sync_reconcilex.py`、`auth_service.py`、`rbac_service.py`、`personnel_change_service.py`、`test_pg16_live_rls_iam.py`、`UsersView.vue`、`iam_bridge.py`、`connectors/{security,transports}.py`、`reconcilex/docker-compose.yml`、`reconcilex/api/v1/auth.py`、`recovery_tasks.py`、`llm_gateway.py`、`eaop-console/client.ts` 及全部 5 个 `.github/workflows/ci-*.yml` 在 `develop` 及全部 Phase 3.5 分支中**均未发生任何改动**，对应缺陷 **100% 确认为 `CONFIRMED`**。

---

## 三、跨分支复核最终数量结论

- **初版台账范围**：4 Critical + 33 High 栏位（展开 `C3-01~C3-04` 后为 **40 项独立缺陷**）。
- **已由未合并分支彻底修复（禁止重复修）**：**2 项 High**（`M4-03`、`MGW-05`）。
- **未合并分支部分修复（需补闭环）**：**3 项 High**（`M4-05`、`MGW-03`、`CON-01`）。
- **全分支持续存在或仅存于未合并分支（需完整修复）**：**35 项**（**4 Critical** + **31 High**）。
- **实际待修复净总量**：**38 项**（4 Critical + 34 High）。
