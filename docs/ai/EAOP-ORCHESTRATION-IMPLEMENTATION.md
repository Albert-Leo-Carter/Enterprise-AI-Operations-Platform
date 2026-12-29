# EAOP Phase 3 M5：集团统一 Multi-Agent Orchestration 实施报告

> **实施分支**：`feature/multi-agent`（基线：`origin/develop` / `c8204c6` / `v3.5.0-qsr`）  
> **实施范围**：后端 `ai/orchestration/` + 前端 `apps/eaop-console/`（`/orchestration` 与 `nginx.conf`）+ 独立 CI 门禁 `.github/workflows/ci-orchestration.yml`  
> **实施日期**：2026-12-29

---

## 1. 架构落地总览

严格依据 [`EAOP-PHASE3-M5-ORCHESTRATION-DESIGN.md`](../architecture/EAOP-PHASE3-M5-ORCHESTRATION-DESIGN.md) 与 [`EAOP-PG16-MODULE-INTEGRATION-CONTRACT.md`](../architecture/EAOP-PG16-MODULE-INTEGRATION-CONTRACT.md) 完成 M5 全栈交付：

| 层次 / 模块 | 路径 | 核心交付内容 |
|---|---|---|
| **M5 编排服务** | `ai/orchestration/` | FastAPI + LangGraph `StateGraph` 三模式受控编排引擎（端口 `8097`）、非 root Dockerfile（内置 `shared/platform_core` 与 `shared/iam_sdk`） |
| **PG16 数据库迁移** | `ai/orchestration/migrations/` | 独立版本表 `alembic_version_orch`，修订 `0003_init_orchestration`（6 张 `FORCE RLS` 表 + 2 张 Append-Only 触发器），不改动 M3 `0001` 与 M4 `0002` |
| **安全与可靠性底座** | `ai/orchestration/app/core/` & `runtime/` | 直接复用 `eaop_platform_core`（SSRF、Health、`redaction`、`rls`）与 `eaop_iam_sdk`；Redis Lua 租约（前缀 `eaop:ai:orch:`）+ 单调 `fencing_token` + Fail-Closed；`Session.after_begin` RLS 强绑定；短事务提交后调用外部 HTTP；`httpx.AsyncClient(trust_env=False, follow_redirects=False)` |
| **Console 工作台** | `apps/eaop-console/src/views/orchestration/` | `/orchestration` 升级为真实 M5 多 Agent 工作台（模板创建、任务发起、实时 `LangGraphCanvas` 拓扑、M4 子运行关联跳转、A2A 脱敏消息、检查点回放、计划级 HITL SoD 审批、级联取消与过期租约恢复） |
| **Nginx 反代与安全头** | `apps/eaop-console/nginx.conf` | 新增 `/orch-api/` 动态 DNS SSE 反代路由；扩展无尾斜杠 `/internal|/metrics` 403 拦截规则覆盖 `orch-api` |
| **自动化 CI 门禁** | `.github/workflows/ci-orchestration.yml` | 3 个零 `continue-on-error` Job：本地单测 + Alembic 升降重升、真实 `postgres:16-bookworm`（`NOBYPASSRLS` + M3/M4/M5 同库 `eaop_ai` 共存 + FORCE RLS + Append-Only）+ `redis:7-alpine`、Console `vue-tsc` + Vitest + `vite build` |

---

## 2. 三种受控 LangGraph StateGraph 编排模式

1. **`DAG_PIPELINE`**：基于拓扑波次（Wave）实现并行扇出（`asyncio.gather`）、扇入汇总与确定性条件边求值（不满足条件的分支自动标记 `SKIPPED`），崩溃恢复时跳过 `completed_node_ids`。
2. **`SUPERVISOR`**：通过 M3 Model Gateway 输出结构化 JSON 路由决策（`{done, next_node, instruction, final_summary}`），硬性受控于 `max_handoffs`（默认 ≤ 8）与 `max_wall_seconds`，杜绝无限循环。
3. **`PLANNER_EXECUTOR`**：Planner 调用 M3 生成有界步骤计划 `PlanStep[]`；当模板配置 `require_plan_approval=true` 或计划包含跨系统写步骤（`requires_write=true`）时，挂起进入 `WAITING`（`waiting_reason="PLAN_APPROVAL"`）并持久化检查点，经异人 SoD 审批后由 Executor 按依赖顺序调度 M4 子 Agent，单步失败支持有界局部重规划（`max_replans ≤ 2`）。

---

## 3. 核心治理与安全护栏

- **强类型脱敏 A2A Envelope**：落库 `orch_a2a_messages` 前强制拒绝凭据键（`access_token`、`database_url`、`private_key` 等）与原始 Bearer JWT/DB 连接串，执行 `eaop_platform_core.redaction.mask_pii_dict` 全量脱敏并硬限制 64KB 体积。
- **零提权权限交集 + 总部只读锁定**：`effective_permissions = User IAM Permissions ∩ Workflow Policy ∩ Target Agent Tool Allowlist`；集团总部只读监管会话（`is_hq_supervisory=True`）全程禁止创建模板、执行写节点/写计划、审批或取消。
- **确定性 M4 幂等调度**：每次子 Agent 派发均携带 `Idempotency-Key: orch:<orch_run_id>:<node_id>:attempt<n>`，恢复时若子任务已 `SUCCEEDED` 直接复用结果，若 `WAITING` 则向 M4 同步最新审批态。
- **多币种 Decimal(18,6) 硬预算熔断**：`MultiCurrencyBudgetGuard` 按币种分列汇总 M3 规划层与 M4 子 Agent 成本（严禁跨币种混加），一旦超出 `budget_limit_decimal` 立即熔断终止剩余节点（`BUDGET_EXCEEDED`）。
- **两级 HITL SoD + 级联取消 + 崩溃恢复**：计划级审批强制 `requested_by != reviewed_by`（自批返回 `409 SOD_VIOLATION`）；取消编排同步写入 Redis 取消信号并向所有活跃 M4 子运行下发取消请求；`recover-stale` 基于单调 `fencing_token` 接管过期租约并跳过已完成节点。
- **零长事务纪律**：调用 M3/M4 前均以短事务 `await session.commit()` 释放数据库连接；SSE `/stream` 每次轮询使用独立短会话并在 `yield` 前关闭连接。
