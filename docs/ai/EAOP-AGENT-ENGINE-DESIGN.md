# EAOP Agent 运行引擎、多 Agent 编排、工具注册与可观测性架构设计

- **覆盖模块**：`ai/agent-engine/`、`ai/orchestration/`、`ai/tool-registry/`、`ai/observability/`
- **架构原则**：基于 LangGraph 统一有状态编排内核、PostgreSQL 16 持久化检查点、强制 IAM 二次工具鉴权、高风险 HITL 人工审批（SoD 禁自批）、全链路结构化可观测。
- **文档版本**：v1.0（M1 架构评审稿）

---

## 一、Agent Engine 核心设计（`ai/agent-engine/`）

### 1.1 Agent 生命周期与执行状态机
```mermaid
stateDiagram-v2
    [*] --> QUEUED: 发起运行 (POST /api/v1/ai/runs)
    QUEUED --> RUNNING: Worker/Engine 领取并加载 IAM 上下文
    RUNNING --> WAITING_APPROVAL: 命中高风险工具/人工审批节点 (LangGraph interrupt)
    WAITING_APPROVAL --> RUNNING: 异人审批通过 (APPROVED -> resume checkpoint)
    WAITING_APPROVAL --> REJECTED: 审批驳回 (REJECTED)
    RUNNING --> COMPLETED: 图执行到达 END 且通过输出护栏
    RUNNING --> FAILED: 节点异常/超时 (保留最新检查点支持重试)
    RUNNING --> CANCELLED: 用户触发取消 (Redis cancel signal)
    FAILED --> RUNNING: 从指定 checkpoint_id 断点恢复
```

### 1.2 核心能力清单
1. **Agent 注册表（`ai_agents`）**：维护 `code`、`name`、`description`、`orchestration_mode`（`SINGLE_REACT` / `SUPERVISOR` / `PLANNER_EXECUTOR`）、`system_prompt`、`model_policy_code`、`tool_ids`、`kb_ids`、`memory_enabled`、`max_steps`（防死循环，默认 12 步）、`timeout_seconds`（默认 120s）、`risk_level`、`status`（`DRAFT`/`ACTIVE`/`DISABLED`）。
2. **PostgreSQL 持久化检查点（`ai_agent_checkpoints`）**：
   - 替代 ReconcileX V1.0 中的内存 `MemorySaver()`，实现持久化 LangGraph Checkpointer，将每个 Super-step 的 `state_snapshot`、`next_nodes`、`pending_writes` 按 `(tenant_id, run_id, checkpoint_id)` 落盘至 PG16；
   - 支持服务重启不丢状态、故障节点精准断点续跑与 HITL 审批后无损恢复。
3. **超时控制与实时取消**：
   - 运行开始在 Redis DB 1 写入取消标志位监听 `eaop:ai:run:cancel:{run_id}`，每个 LangGraph 节点边界自动检测取消信号与总耗时上限，立即终止并返回 `CANCELLED`。
4. **不可变权限上下文**：
   - `AgentExecutionState` 强类型定义 `tenant_id`、`user_id`、`roles`、`permissions`、`trace_id`、`is_supervisory`；全图只读不可覆写，杜绝 Prompt 注入提权。

---

## 二、多 Agent 编排架构（`ai/orchestration/`）

基于 LangGraph `StateGraph` 内置 3 种企业标准编排拓扑，全部向门户「多 Agent 可视化编排」输出统一拓扑图谱 JSON（`nodes` + `edges` + `step_logs` + `checkpoints`）：

### 2.1 三种内置编排模式
1. **ReAct 单智能体循环（`SINGLE_REACT`）**：
   - `START -> retrieve_memory_and_rag -> reason_with_model -> [conditional: tool_call?]`
   - 若调用低风险工具 → `execute_tool_with_iam_check` → 回到 `reason_with_model`；
   - 若调用高风险工具 → `hitl_approval_gate (interrupt)` → 审批通过后执行 → `finalize_and_persist_memory -> END`。
2. **Planner-Executor 规划执行模式（`PLANNER_EXECUTOR`）**：
   - `START -> planner_node (生成结构化子任务 DAG 计划) -> executor_loop (逐项分派工具/知识库执行) -> verifier_node (核验目标达成度，失败可重规划最多 2 次) -> synthesizer_node -> END`。
3. **Supervisor 多 Agent 协同模式（`SUPERVISOR`）**：
   - `START -> supervisor_router (按子任务意图动态路由)` 调度多个专职子 Agent（如 `knowledge_researcher`、`data_analyst`、`compliance_reviewer`、`action_executor`）；
   - 任意子 Agent 触发写操作或高风险分支前强制流经 `hitl_approval_gate`，审批人必须是与 `requested_by` 不同的授权人员（后端强制 SoD 返回 `409 Conflict`）。

### 2.2 可视化运行监控数据结构（供门户 `/orchestration` 渲染）
`GET /api/v1/ai/runs/{run_id}/graph` 返回标准化拓扑快照：
```json
{
  "run_id": "...",
  "orchestration_mode": "SUPERVISOR",
  "status": "WAITING_APPROVAL",
  "nodes": [
    {
      "id": "supervisor_router",
      "label": "Supervisor 调度中枢",
      "node_type": "AGENT",
      "status": "COMPLETED",
      "latency_ms": 420,
      "tokens": 612,
      "checkpoint_id": "chk_001"
    },
    {
      "id": "hitl_approval_gate",
      "label": "高风险人工审批门控",
      "node_type": "APPROVAL",
      "status": "WAITING_APPROVAL",
      "approval_request_id": "..."
    }
  ],
  "edges": [
    { "source": "supervisor_router", "target": "knowledge_researcher", "condition": "intent=research", "active": false },
    { "source": "knowledge_researcher", "target": "hitl_approval_gate", "condition": "risk=HIGH", "active": true }
  ]
}
```

---

## 三、统一工具注册中心（`ai/tool-registry/`）

### 3.1 支持的四类企业工具协议
| 工具类型（`tool_type`） | 执行机制 | 安全控制 |
| :--- | :--- | :--- |
| `FUNCTION_CALLING` | 平台内置受控 Python 工具（如知识库检索、ReconcileX 只读汇总查询、审批单起草） | 严格 JSON Schema 参数校验 + 代码白名单 |
| `INTERNAL_REST` | 调用集团内部 REST API（透传用户 RS256 Token 或受限内部凭据） | 强制 SSRF 白名单校验 + 请求/响应脱敏 |
| `MCP` | 标准 **Model Context Protocol (MCP)** 工具服务接入（支持 Streamable HTTP / SSE 远程 MCP Server，自动拉取 `tools/list` 并代理 `tools/call`） | 加密托管 MCP 鉴权头 + SSRF 白名单 + 每次调用逐项校验 IAM 权限 |
| `BUSINESS_TOOL` | 面向 ReconcileX 及未来业务系统的标准业务动作契约 | 写操作强制标记 `requires_approval=true` + 风险级别 `HIGH` |

### 3.2 工具执行安全校验链路
每次 `invoke_tool()` 必须按顺序通过五道防线：
1. 工具状态必须为 `ACTIVE` 且已授权给当前 `tenant_id` 与当前 `agent_id`；
2. 校验当前用户的 `VerifiedIdentity.permissions` 包含该工具声明的 `required_permission`（**禁止 Agent 绕过 IAM**）；
3. 使用 Pydantic / JSON Schema 严格校验 LLM 生成的参数，拒绝未声明字段与非法类型；
4. 若 `requires_approval=true` 或 `risk_level == 'HIGH'`，若未持有已批准的 `approval_request_id` 则强制阻断并返回审批挂起指令；
5. 全量落盘不可篡改表 `ai_tool_invocations`（记录脱敏入参、出参摘要、状态、耗时、调用用户与 `trace_id`）。

---

## 四、AI 可观测性模块（`ai/observability/`）

1. **指标采集维度**：按 `tenant_id`、`org_unit_id`、`app_code`、`agent_id`、`model_code`、`provider_id`、`user_id`、`trace_id` 全链路聚合：
   - 模型调用总量、成功/失败/降级率、P50/P95 延迟；
   - `prompt_tokens`、`completion_tokens`、`total_tokens` 趋势；
   - 精确 `Decimal(18,6)` 成本统计（日/周/月及 Top 模型/Agent 排行）；
   - Agent 运行总量、成功率、等待审批数、失败节点分布；
   - 工具调用次数、拒绝/越权拦截次数与平均耗时。
2. **Prometheus 指标暴露**：在 `eaop-ai-api` 暴露内网 `/metrics`（`eaop_ai_model_calls_total`, `eaop_ai_tokens_total`, `eaop_ai_cost_usd_total`, `eaop_ai_agent_runs_total`, `eaop_ai_latency_seconds`），经由 Nginx 对外网严格 `403` 隔离。
3. **零凭据日志准则**：结构化 JSON 日志自动过滤任何密钥、Token 与脱敏字段。

---

## 五、核心数据库表结构（`eaop_ai` 库 · 全表 `FORCE RLS`）

| 表名 | 职责 | 核心保护 |
| :--- | :--- | :--- |
| `ai_agents` | Agent 定义、编排模式、模型策略、绑定工具与知识库 | `FORCE RLS` |
| `ai_agent_runs` | 每次运行主记录（输入、最终输出、状态、总 Token、Decimal 成本、起止时间、`trace_id`） | `FORCE RLS` |
| `ai_agent_step_logs` | 节点级拓扑执行轨迹（`node_id`, `node_type`, `step_order`, `input_snapshot`, `output_snapshot`, `status`, `latency_ms`, `tokens`, `error_message`） | `FORCE RLS` |
| `ai_agent_checkpoints` | LangGraph 持久化检查点快照（`run_id`, `checkpoint_id`, `parent_checkpoint_id`, `state_json`, `next_nodes`） | `FORCE RLS` |
| `ai_approval_requests` | 多 Agent 高风险 HITL 审批单（`run_id`, `node_id`, `tool_code`, `proposed_payload`, `requested_by`, `reviewed_by`, `status`, `review_comment`） | `FORCE RLS` + SoD 校验 (`requested_by != reviewed_by`) |
| `ai_mcp_servers` | MCP Server 注册表（URL、传输协议、加密凭据、健康状态、发现的工具缓存） | `FORCE RLS` + MultiFernet 加密 + SSRF 校验 |
| `ai_tools` | 统一工具注册表（`tool_type`, `version`, `input_schema`, `required_permission`, `risk_level`, `requires_approval`） | `FORCE RLS` |
| `ai_tool_invocations` | 工具调用审计流水 | `FORCE RLS` + **PG16 Append-Only 触发器** |
| `ai_audit_logs` | AI 平台配置/权限/审批变更审计日志 | `FORCE RLS` + **PG16 Append-Only 触发器** |
