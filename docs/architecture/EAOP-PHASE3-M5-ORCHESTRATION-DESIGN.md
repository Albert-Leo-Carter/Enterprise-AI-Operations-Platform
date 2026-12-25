# EAOP Phase 3 M5：集团统一 Multi-Agent Orchestration 架构设计

**状态声明**：**架构设计态（`DESIGNED / NOT IMPLEMENTED`）**——本阶段仅完成架构与契约设计，**尚未开始 M5 编码开发**。  
**规划路径**：`ai/orchestration/`  
**前置复用基线**：`platform/iam/` + `shared/iam_sdk/` + `ai/model-gateway/`（M3）+ `ai/agent-engine/`（M4）+ `apps/eaop-console/`（`/orchestration`）。

---

## 1. M4 与 M5 的清晰职责边界

| 维度 | M4：`ai/agent-engine/`（已实现） | M5：`ai/orchestration/`（本设计） |
|---|---|---|
| 核心粒度 | **单个 Agent** 的定义、推理、工具调用与检查点 | **多个 Agent** 组成的协作工作流（DAG / Supervisor / Planner-Executor） |
| 模型调用 | 统一调用 M3 `Model Gateway` | 规划器/路由节点调用 M3；子 Agent 执行委托 M4 |
| 工具与业务动作 | 负责 5 层工具权限校验、回执防重与执行 | **不直接执行底层业务工具**，由受控子 Agent 在 M4 内执行 |
| 状态与检查点 | 单 Agent `agent_runs` + `agent_checkpoints` | 编排级 `orch_runs` + `orch_checkpoints` + `orch_subtasks`（关联 M4 `run_id`） |
| 成本核算 | 汇总单 Agent 多次 M3 调用的精确 Decimal 成本 | 聚合「编排规划节点 M3 成本 + 所有子 Agent M4 成本」，支持总预算硬熔断 |

---

## 2. 核心编排模式（基于 LangGraph StateGraph）

M5 在 `ai/orchestration/` 中内置三种受控企业编排模板（均编译为可持久化检查点的 LangGraph `StateGraph`，严禁无限自主循环）：

1. **DAG 确定性流水线（`DAG_PIPELINE`）**：适用于财务关账分析、供应链异常研判等固定拓扑流程，支持并行扇出（Fan-out）、汇合归约（Fan-in）与确定性条件分支，每个节点绑定指定 `agent_code` + `agent_version`。
2. **Supervisor 路由协作（`SUPERVISOR`）**：由受控 Supervisor 节点基于结构化 JSON 输出选择下一位专家 Agent（如 `reconcile_analyst` → `erp_audit_agent` → `summary_writer`），强制配置 `max_handoffs`（默认 ≤ 8）与 `max_wall_seconds` 防止死循环。
3. **Planner-Executor 规划执行（`PLANNER_EXECUTOR`）**：Planner 先产出有界步骤计划表（`PlanStep[]`，每步含 `step_id`、`target_agent_code`、`depends_on`、`expected_output_schema`），高风险计划可先进入人工确认（`WAITING_PLAN_APPROVAL`），再由 Executor 按依赖顺序并发调度 M4 子 Agent，单步失败支持局部重规划（`max_replans ≤ 2`）。
4. **ReAct 协同兼容**：各专家节点内部仍由 M4 单 Agent 引擎完成 ReAct（Reason → Tool Policy Gate → Tool → Observe）闭环，避免在 M5 重复实现 ReAct 循环。

---

## 3. Agent-to-Agent（A2A）结构化通信协议

严禁 Agent 之间通过无结构、无审计的自然语言自由对话传递敏感数据。M5 定义强类型 **A2A Envelope**（持久化于只追加审计表 `orch_a2a_messages`）：

```json
{
  "message_id": "uuidv7",
  "orch_run_id": "uuidv7",
  "trace_id": "agtr-...",
  "tenant_id": "immutable-uuid",
  "from_node_id": "supervisor",
  "to_node_id": "reconcile_analyst",
  "to_agent_run_id": "m4-run-uuid",
  "message_type": "TASK_DISPATCH | ARTIFACT_HANDOFF | REVIEW_FEEDBACK | ESCALATION",
  "payload_schema_version": "1.0",
  "payload": { "...": "脱敏后结构化 JSON，含大小上限 64KB" },
  "artifact_refs": ["chk-...", "m4-run-..."],
  "created_at": "ISO-8601 UTC"
}
```

- **内容安全**：所有 A2A 消息落库前强制执行 PII/密钥脱敏；严禁在 A2A Payload 中传递 Access Token 或数据库凭据。
- **上下文预算隔离**：子 Agent 仅接收分配给它的裁剪任务上下文与必要上游摘要，绝不将整个多 Agent 全量历史无差别塞入子 Agent Prompt。

---

## 4. 统一 Multi-Agent State Schema

```python
class MultiAgentGraphState(TypedDict, total=False):
    # 不可变治理与追踪锚点（节点执行前强校验，严禁篡改）
    orch_run_id: str
    workflow_id: str
    workflow_version: int
    pattern: Literal["DAG_PIPELINE", "SUPERVISOR", "PLANNER_EXECUTOR"]
    tenant_id: str
    user_id: str
    application_id: str
    trace_id: str
    last_checkpoint_id: str

    # 规划、节点进度与 A2A 工件
    goal: str
    plan_steps: list[dict[str, Any]]
    completed_node_ids: list[str]
    active_subtask_runs: dict[str, str]   # node_id -> M4 agent_run_id
    node_outputs: dict[str, dict[str, Any]]
    a2a_message_ids: list[str]

    # 生命周期、审批与硬预算守卫
    status: str  # DRAFT|READY|QUEUED|RUNNING|WAITING|SUCCEEDED|FAILED|CANCELLED|TIMEOUT
    handoff_count: int
    max_handoffs: int
    replan_count: int
    waiting_approval_id: str | None
    budget_limit_decimal: str | None
    budget_currency: str
    accumulated_cost_decimal: str
    accumulated_tokens: int
    final_output: dict[str, Any]
    error_code: str | None
    error_message: str | None
```

---

## 5. 子 Agent 生命周期、权限隔离与 HITL 审批

1. **子 Agent 调度与幂等**：M5 通过 M4 `POST /api/v1/ai/runs` 触发子 Agent，携带确定性 `Idempotency-Key: orch:<orch_run_id>:<node_id>:attempt<n>`，确保 M5 崩溃恢复时不会重复启动已成功子 Agent（若 M4 子任务已 `SUCCEEDED`，直接读取其结果推进下一节点）。
2. **严格权限收缩（零提权原则）**：
   - 全程透传发起用户的 RS256 Bearer Token；子 Agent 有效权限 = `User IAM Permissions ∩ Workflow Policy ∩ Target Agent Tool Allowlist`。
   - 严禁 Agent A 借由委派 Agent B 获得自身/用户不具备的跨子公司数据访问或写权限；总部只读监管会话启动的编排全程锁定只读。
3. **两级人工审批（HITL + SoD）**：
   - **子 Agent 级 HITL**：若 M4 子 Agent 因高风险工具进入 `WAITING`，M5 自动挂起进入 `WAITING` 并持久化编排检查点；待异人审批后 M4 完成，M5 接收回调或经 `resume` 恢复后续节点。
   - **编排计划级 HITL**：`PLANNER_EXECUTOR` 涉及跨系统写操作计划时，支持在执行前触发审批单，强制 `requested_by != reviewed_by`（后续平滑接入 `platform/approval/`）。
4. **取消级联与崩溃恢复**：取消编排任务（`POST /api/v1/ai/orchestrations/runs/{id}/cancel`）同步向所有运行中的 M4 子 `run_id` 下发取消信号；Redis 租约使用独立前缀 `eaop:ai:orch:`、Lua 安全释放与单调 `fencing_token`，过期租约支持从 PG16 `orch_checkpoints` 恢复且跳过 `completed_node_ids`。

---

## 6. 数据库、成本归集与前端可视化契约

- **数据库隔离**：继续复用 `eaop_ai` 与非超管 `NOBYPASSRLS` 角色（`eaop_ai_owner`/`eaop_ai_app`），在 `ai/orchestration/migrations/env.py` 中配置独立版本表 **`alembic_version_orch`**，不修改 M3 `0001` 与 M4 `0002` 历史。
- **规划新增 6 张表**（全部开启 PG16 `FORCE RLS`；`orch_a2a_messages` 与 `orch_run_events` 开启 Append-Only 触发器）：
  1. `orch_workflow_definitions`（编排模板定义与版本）
  2. `orch_runs`（编排运行主表、幂等键、9 态 FSM、租约、fencing token、总成本与币种）
  3. `orch_subtask_links`（编排节点 ↔ M4 `agent_runs.id` 映射、重试与耗时）
  4. `orch_checkpoints`（LangGraph 多 Agent 持久化检查点）
  5. `orch_a2a_messages`（Append-Only Agent 间通信审计）
  6. `orch_run_events`（Append-Only 编排事件流）
- **统一成本归集**：`orch_runs` 禁止混加不同币种，按币种分列汇总「编排规划层 M3 成本 + 所有关联 M4 `agent_runs` 成本」，突破 `budget_limit_decimal` 立即熔断终止剩余节点。
- **EAOP Console `/orchestration` 无缝对接**：`GET /api/v1/ai/orchestrations/runs/{id}/graph` 直接输出与现有 `LangGraphCanvas.vue` 兼容的节点/连线/检查点/A2A 边契约，并在上线后自动替换当前诚实标注的「M5 待接入」提示态（本阶段保持规划态不变）。
- **核心预留 API**：`GET/POST/PATCH /api/v1/ai/orchestrations/workflows`、`POST/GET /api/v1/ai/orchestrations/runs`、`POST .../resume|cancel|recover-stale`、`GET .../graph|subtasks|messages|checkpoints|events`。
