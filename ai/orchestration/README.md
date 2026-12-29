# EAOP Multi-Agent Orchestration（Phase 3 M5）

集团统一多 Agent 编排引擎（`ai/orchestration/`，默认端口 `8097`），构建于 LangGraph `StateGraph`、PG16 `FORCE RLS` + Append-Only 审计、Redis Lua 分布式租约与单调 `fencing_token` 之上，统一调度 M3 Model Gateway 与 M4 Agent Engine。

## 核心能力

- **三种受控编排模式**：`DAG_PIPELINE`（并行扇出/扇入/条件分支）、`SUPERVISOR`（结构化 JSON 路由 + `max_handoffs <= 8`）、`PLANNER_EXECUTOR`（有界步骤规划 + 计划级 HITL SoD 审批 + 局部重规划 `max_replans <= 2`）。
- **强类型脱敏 A2A Envelope**：持久化于 Append-Only `orch_a2a_messages`，强制 64KB 大小上限、PII/密钥脱敏，严禁在 Payload 中传递 Token 或数据库凭据。
- **零提权权限交集**：透传发起用户 RS256 Bearer Token，有效权限 = `User IAM Permissions ∩ Workflow Policy ∩ Target Agent Tool Allowlist`，总部只读监管会话全程锁定只读。
- **确定性幂等与崩溃恢复**：调度 M4 携带 `Idempotency-Key: orch:<orch_run_id>:<node_id>:attempt<n>`；Redis Lua 租约（前缀 `eaop:ai:orch:`）+ 单调 `fencing_token` + PG16 `orch_checkpoints` 跳过 `completed_node_ids`。
- **多币种 Decimal 成本熔断**：严禁混加不同币种，按币种聚合规划层 M3 与子 Agent M4 成本，突破预算立即熔断终止剩余节点。
- **同库共存零冲突**：复用 `eaop_ai` 非超管角色（`NOBYPASSRLS`），独立版本表 `alembic_version_orch`，不改动 M3 `0001` 与 M4 `0002`。
