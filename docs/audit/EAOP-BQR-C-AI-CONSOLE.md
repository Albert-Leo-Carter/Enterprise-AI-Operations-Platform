# EAOP BQR-C 专项整改验收报告（Agent Engine / Model Gateway / EAOP Console）

- **分支**：`fix/bqr-ai-console`（基于最新 `origin/develop` 含 M7-UI）
- **整改范围**：仅限 `ai/agent-engine/`、`ai/model-gateway/`、`apps/eaop-console/`、`docs/audit/EAOP-BQR-C-AI-CONSOLE.md`（未触碰 `apps/reconcilex/`、`platform/`、`apps/iam-admin/`、`shared/`、`.github/`、`infrastructure/`）
- **已由 W4/W5 修复保留项**：`AI02`、`AI04`、`AI06`、`AI07` 保持不动并保留全部既有回归测试。

## 1. 逐项缺陷整改与回归测试闭环

| 编号 | 级别 | 问题描述 | 核心修复文件 | 整改措施 | 回归测试 |
| --- | --- | --- | --- | --- | --- |
| **AI01** | P1 | 同租户跨用户短期记忆隔离与默认共享会话 ID | `ai/agent-engine/app/runtime/context_manager.py`<br>`ai/agent-engine/app/runtime/langgraph_engine.py`<br>`apps/eaop-console/src/views/agents/components/AgentRunWorkbench.vue` | `load_short_term_session_context` 强制按 `user_id`（任务发起人 `run.user_id`）过滤并在 `memory_enabled=False` 时禁止读取；前端移除硬编码 `console-sess-01`，改为按用户生成的独立 `sess-<uid>-<rand>`。 | `ai/agent-engine/tests/test_bqr_c_regressions.py::test_ai01_same_tenant_cross_user_short_term_memory_isolation_and_memory_disabled`<br>`apps/eaop-console/tests/bqr_c_console.spec.ts` (AI01) |
| **AI03 后半段** | P1 | 取消 `WAITING` 任务未原子关闭 `PENDING` 审批单；前端等待审批态展示手动恢复按钮 | `ai/agent-engine/app/services/run_service.py`<br>`apps/eaop-console/src/types/agentEngine.ts`<br>`apps/eaop-console/src/views/agents/components/AgentRunWorkbench.vue`<br>`apps/eaop-console/src/views/agents/components/AgentRunInspectorPanel.vue` | `cancel_run` 在同一数据库事务内将关联 `PENDING` 审批单原子更新为 `CANCELLED`；前端对 `WAITING` 状态隐藏手动恢复按钮，仅由审批流驱动恢复（保留 W4 的手动 `/resume` 409 拦截）。 | `ai/agent-engine/tests/test_bqr_c_regressions.py::test_ai03_cancel_waiting_run_atomically_cancels_pending_approvals`<br>`apps/eaop-console/tests/bqr_c_console.spec.ts` (AI03) |
| **AI05** | P2 | SSE 流式调用在无任何输出前被上游拒绝仍按估算输入量计费扣预算 | `ai/model-gateway/app/services/invocation_service.py` | 跟踪 `saw_any_output`，若 `final_status != "SUCCESS"` 且无显式 usage / 无任何输出块，则记 0 tokens、0 cost（`Decimal("0.000000")`），不消耗租户日/月预算；已有部分输出后断流则保持部分计费。 | `ai/model-gateway/tests/test_bqr_c_regressions.py::test_ai05_streaming_upstream_rejection_before_output_records_zero_cost_and_preserves_budget` |
| **AI08** | P2 | 重试成功后残留旧 `error_code` / `error_message` 污染失败分布统计 | `ai/agent-engine/app/runtime/state_machine.py`<br>`ai/agent-engine/app/services/run_service.py` | 进入 `RUNNING` / `SUCCEEDED` 时清空 `error_code` 与 `error_message`（历史错误仍保留在 append-only `agent_run_events` 中）；`get_agent_observability_summary` 的 `failure_breakdown` 仅统计最终状态为 `FAILED` / `TIMEOUT` 的任务。 | `ai/agent-engine/tests/test_bqr_c_regressions.py::test_ai08_retry_clears_stale_error_fields_and_excludes_from_failure_breakdown` |
| **AI09** | P2 | 人工审批列表无法分辨同工具不同业务单据，批准前无摘要确认 | `apps/eaop-console/src/views/agents/components/AgentRunWorkbench.vue` | 审批表新增发起人、关联 Run ID、脱敏业务参数摘要列与可展开详情行（二次前端敏感键脱敏）；点击“批准并续跑”前弹出包含工具、风险、Run ID、发起人与脱敏参数摘要的 `ElMessageBox.confirm` 确认框。 | `apps/eaop-console/tests/bqr_c_console.spec.ts` (AI09)<br>`apps/eaop-console/tests/phase35_console_hardening.spec.ts` (B1) |
| **AI10 & AI11** | P2 | 运行历史缺少服务端分页与 Run ID 检索；快速切换运行记录存在竞态串显 | `ai/agent-engine/app/api/v1/runs.py`<br>`apps/eaop-console/src/api/agentEngine.ts`<br>`apps/eaop-console/src/views/agents/AgentsView.vue`<br>`apps/eaop-console/src/views/agents/components/AgentRunInspectorPanel.vue` | `GET /api/v1/ai/runs` 新增 `run_id`（支持完整 UUID 与前缀匹配，兼容 PG16/SQLite）与服务端分页；前端接入分页器与 Run ID 检索框；`selectRun` 引入递增序号 `selectRequestSeq`、切换先清空旧数据、丢弃过期响应并在加载/恢复期间禁用恢复按钮。 | `ai/agent-engine/tests/test_bqr_c_regressions.py::test_ai10_list_runs_supports_run_id_search_and_pagination`<br>`apps/eaop-console/tests/bqr_c_console.spec.ts` (AI10/AI11) |
| **UI01 & UI02 & UI03** | P2/P3 | 首页活跃用户数以首 100 充全量；时间切换无竞态保护且静态指标误标时间口径；窄屏顶栏租户名过度截断 | `apps/eaop-console/src/types/iam.ts`<br>`apps/eaop-console/src/views/dashboard/DashboardView.vue`<br>`apps/eaop-console/src/layouts/ConsoleLayout.vue` | 优先展示 IAM `active_total`，无该字段且 `total > items.length` 时诚实标记 `≥N` 与“未返回全量活跃数（仅统计前 N 人）”；时间窗口切换使用递增请求序号丢弃过期响应，对无时间过滤的 IAM 卡片明确标注“当前快照”；窄屏顶栏租户名改用弹性宽度与渐进隐藏次要元素以减少过度截断。 | `apps/eaop-console/tests/bqr_c_console.spec.ts` (UI01/UI02)<br>`apps/eaop-console/tests/phase35_console_hardening.spec.ts` (B2) |

## 2. 自动化验收结果

- **M4 Agent Engine Pytest**：`ai/agent-engine/tests` 全量通过（含 `test_bqr_c_regressions.py` 4 项新增测试）。
- **M3 Model Gateway Pytest**：`ai/model-gateway/tests` 全量通过（46 passed, 4 skipped，含 `test_bqr_c_regressions.py` 新增 AI05 测试）。
- **EAOP Console TypeScript 类型检查**：`npm run typecheck`（`vue-tsc --noEmit`）0 报错。
- **EAOP Console 单元测试**：`npx vitest run` 全量通过（11 个测试文件，45 passed）。
- **EAOP Console 生产构建**：`npx vite build` 构建成功。
