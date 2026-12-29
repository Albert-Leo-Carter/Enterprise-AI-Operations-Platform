# EAOP 集团通用工作流引擎（`platform/workflow/`）

> **当前状态**：**后端已实现（`eaop-workflow-approval-api`，端口 `:8094`）**  
> **联合领域**：与 `platform/approval/`（集团多级审批中心）共置统一 FastAPI 服务，独立逻辑库 `eaop_workflow`。

## 核心能力
- **版本化流程定义**：支持 FSM / DAG 节点编排（`START|TASK|CONDITION|APPROVAL|END`）、DAG 环路静态检测、确定性条件路由与超时控制。
- **8 态生命周期状态机**：严格校验 `DRAFT|PENDING|RUNNING|WAITING_APPROVAL|SUCCEEDED|REJECTED|CANCELLED|TIMEOUT` 合法流转。
- **确定性幂等防重**：基于 `Idempotency-Key`（或确定性业务键哈希）零重复启动。
- **断点恢复（Checkpoint）与 Redis Lua 租约**：节点级 PG16 持久化检查点 + `eaop:wf:` 前缀 Redis 7 Lua 原子续租/安全释放 + 单调递增 `fencing_token`（默认 Fail-Closed）。
- **数据库隔离与安全红线**：独立逻辑库 `eaop_workflow`、`NOBYPASSRLS` 双角色（`eaop_wf_owner`/`eaop_wf_app`）、全表 PG16 `FORCE RLS`（支持总部只读监管视角与子公司严格租户隔离）、`wf_state_events` Append-Only 触发器。

## 对外端点
- `/api/v1/workflows/definitions`（创建/查询/版本列表）
- `/api/v1/workflows/instances`（启动/查询/详情含 Checkpoint 与事件流）
- `/api/v1/workflows/instances/{id}/recover`（断点恢复）
- `/api/v1/workflows/instances/{id}/cancel`（取消）
- `/health/live`、`/health/ready`、`/metrics`
