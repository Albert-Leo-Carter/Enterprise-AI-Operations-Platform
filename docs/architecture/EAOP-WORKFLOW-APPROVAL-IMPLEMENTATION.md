# EAOP 集团通用工作流与分级审批中心后端实现文档

**文档编号**：`EAOP-WORKFLOW-APPROVAL-IMPLEMENTATION`  
**开发分支**：`feature/platform-workflow-approval`（基于 `origin/develop@02c4006`）  
**统一服务**：`eaop-workflow-approval-api`（FastAPI，监听端口 `:8094`）  
**目录归属**：`platform/workflow/`（工作流引擎 + 统一运行时/迁移/容器） + `platform/approval/`（集团多级审批中心领域包 `approval_engine`）

---

## 1. 架构定位与模块边界

本服务归属 EAOP 第二层集团共享基础平台（`platform/`），遵循 `EAOP-MODULE-BOUNDARY-AND-DEPENDENCY.md` 严格 DAG 依赖红线：
- **零反向依赖**：不 import `apps/*` 或直连业务应用库；承接 ReconcileX、IAM、M4 Agent Engine、M5 Orchestration 的跨应用审批与状态流需求。
- **底座原生复用**：
  - `shared/iam_sdk`：RS256 JWKS 验签、Redis 吊销校验、阻断 `X-Tenant-Id` 伪造（`403`）。
  - `shared/platform_core`：`Session.after_begin` PG16 FORCE RLS 事务上下文重施、`evaluate_readiness_checks` 就绪评估、`mask_pii_dict` 脱敏、`validate_endpoint_url` 零信任 SSRF 防护。

---

## 2. 核心子域实现

### 2.1 通用工作流引擎（`platform/workflow/`）
- **版本化流程定义（`wf_definitions`）**：支持 `FSM` / `DAG` 两种模式；DAG 模式静态执行 Kahn 拓扑排序环路检测；同一 `workflow_code` 每次创建自动递增 `version`。
- **8 态生命周期状态机（`app/runtime/state_machine.py`）**：严格受控于 `DRAFT | PENDING | RUNNING | WAITING_APPROVAL | SUCCEEDED | REJECTED | CANCELLED | TIMEOUT`，非法流转一律 `409 Conflict`（`EAOP_WF_INVALID_STATE_TRANSITION`）。
- **确定性条件路由**：边路由支持 `eq | ne | gt | gte | lt | lte | in` 及 `Decimal` 数值比较与点路径上下文读取。
- **确定性 `Idempotency-Key` 防重**：基于请求头 `Idempotency-Key`（或 `wf:<tenant>:<code:ver>:<business_key>` SHA-256 哈希）唯一约束，重复提交原样回放并标注 `idempotent_replay=true`。
- **断点恢复（Checkpoint）与 Redis Lua 租约（`app/runtime/coordinator.py`）**：
  - 每节点执行后落盘 `wf_checkpoints`（脱敏状态快照 + `fencing_token`）。
  - Redis 键空间强制 `eaop:wf:` 前缀（非此前缀立即抛 `ValueError`），采用 Lua 脚本原子续租、安全释放与单调递增 `fencing_token`（取 PG16 `min_fencing_token` 为下界）。
  - 默认 **Fail-Closed**（`COORDINATOR_FAIL_CLOSED_ON_REDIS_ERROR=true`）：配置 `REDIS_URL` 后若 Redis 不可达或鉴权失败直接返回 `503 ServiceUnavailableError`。
- **工作流 ↔ 审批中心原生联动**：遇到 `APPROVAL` 节点自动挂起为 `WAITING_APPROVAL` 并生成关联 `appr_requests`；审批终态自动回调推进至 `SUCCEEDED` 或 `REJECTED`。

### 2.2 集团多级审批中心（`platform/approval/approval_engine/`）
- **跨应用模板（`appr_templates`）**：支持 `reconcilex`、`iam`、`agent_engine`、`orchestration`、`general` 来源应用。
- **金额分级与多币种路由（`routing.py`）**：严格 `Decimal(18, 6)`（`ROUND_HALF_EVEN`），拒绝二进制 `float`；按币种匹配 `[min_amount, max_amount)` 区间，未配置币种直接 `422` Fail-Closed，严禁跨币种混算或静默回退。
- **多级串联（`SERIAL`）与会签（`COUNTERSIGN`）**：支持多阶段流转；会签阶段校验不同审批人计数（同一人重复投票返回 `409`）；任一阶段 `REJECT` 立即驳回全单并取消后续 `WAITING` 阶段。
- **强制双人异人复核（SoD）**：开启 `require_sod=true` 时，强制 `reviewed_by != requested_by`，发起人自审（即使拥有管理员角色）直接 `403 Forbidden`（`EAOP_WF_SOD_VIOLATION`）。
- **SHA-256 业务快照防篡改（`snapshot.py`）**：对规范化排序 JSON 计算 SHA-256；决策时同时验证存储快照完整性（防落库后篡改）与审批人提交的 `snapshot_sha256`，不一致立即 `409 Conflict`（`EAOP_WF_SNAPSHOT_TAMPERED`）。
- **委托/转审防越权**：禁止转审回发起人（SoD `403`）、禁止转审给不具备当前阶段角色的低权限用户或超出转审人自身权限交集的目标（`403 EAOP_WF_DELEGATION_PRIVILEGE_ESCALATION`）。
- **短事务安全回调 Webhook（`webhook.py`）**：
  - 模板注册与回调外呼前均通过 `shared/platform_core.ssrf.validate_endpoint_url` 阻断回环、私网、云元数据与 `.internal` 地址（`403 EAOP_WF_SSRF_BLOCKED`）。
  - 严格先 `await session.commit()` 释放数据库事务与行锁，再使用 `httpx.AsyncClient(trust_env=False, follow_redirects=False)` 发送 HMAC-SHA256 签名请求（`X-EAOP-Signature-256`、`X-EAOP-Timestamp`、`X-EAOP-Event`、`X-Trace-Id`）。

---

## 3. 数据库隔离与安全红线（`eaop_workflow`）

- **独立逻辑库与双角色**：`eaop_workflow`，迁移角色 `eaop_wf_owner` 与运行时角色 `eaop_wf_app` 均强制 `NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`。
- **8 张业务表全量 PG16 `FORCE RLS`**（迁移 `0001_init_workflow_approval`）：
  - `wf_definitions`、`wf_instances`、`wf_checkpoints`、`wf_state_events`
  - `appr_templates`、`appr_requests`、`appr_tasks`、`appr_decisions`
  - `SELECT` 支持本租户隔离 + `app.hq_supervisory_scope = 'true'` 集团总部跨子公司只读监管；`INSERT/UPDATE/DELETE` 严格锁定本租户且在 HQ 监管态下全拒绝。
- **2 张 Append-Only 不可变审计表**：`wf_state_events` 与 `appr_decisions` 绑定 `BEFORE UPDATE OR DELETE` 触发器 `eaop_wf_prevent_audit_mutation()`，同时对 `eaop_wf_app` 执行 `REVOKE UPDATE, DELETE`。

---

## 4. 对外 API 与容器化

- **工作流 API**：`POST/GET /api/v1/workflows/definitions`、`GET /api/v1/workflows/definitions/{id}`、`POST/GET /api/v1/workflows/instances`、`GET /api/v1/workflows/instances/{id}`、`POST .../recover`、`POST .../cancel`。
- **审批 API**：`POST/GET /api/v1/approvals/templates`、`POST/GET /api/v1/approvals/requests`、`GET /api/v1/approvals/requests/{id}`、`POST .../decisions`、`POST .../delegate`。
- **健康与可观测**：`/health/live`（固定 `200`）、`/health/ready`（PG16 `SELECT 1` + Redis `PING`，异常 `503`）、`/metrics`（Prometheus `eaop_wf_*` 与 `eaop_appr_*`）。
- **非 root 容器**：`platform/workflow/Dockerfile` 以 UID `10001`（`appuser`）运行，打包 `shared/iam_sdk`、`shared/platform_core`、`platform/approval/approval_engine` 与 `platform/workflow/app`，暴露 `:8094`。
