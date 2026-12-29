# EAOP 集团多级审批中心（`platform/approval/`）

> **当前状态**：**后端已实现（领域包 `approval_engine`，挂载于统一服务 `eaop-workflow-approval-api :8094`）**  
> **承接场景**：ReconcileX 财务核销审批、IAM 人员调动/权限变更审批、M4/M5 Agent HITL 高风险工具审批。

## 核心能力
- **金额分级与多币种路由**：严格 `Decimal(18, 6)` 精确计算，按币种匹配阈值区间，严禁跨币种隐式回退。
- **多级串联（`SERIAL`）与会签（`COUNTERSIGN`）**：支持多阶段流转及会签不同审批人计数校验。
- **强制双人异人复核（SoD）**：强制校验 `reviewed_by != requested_by`，自审直接 `403 Forbidden`（`EAOP_WF_SOD_VIOLATION`）。
- **SHA-256 审批业务快照防篡改**：对规范化业务快照计算 SHA-256 摘要，审批决策时双重校验存储完整性与审批人确认摘要，篡改立即 `409 Conflict`（`EAOP_WF_SNAPSHOT_TAMPERED`）。
- **委托/转审防越权**：禁止转审回发起人（SoD）、禁止转审给不具备当前阶段角色的低权限用户或超出转审人权限交集的目标（`403 EAOP_WF_DELEGATION_PRIVILEGE_ESCALATION`）。
- **短事务安全回调 Webhook**：审批终态先 `commit()` 释放数据库锁再外呼，`shared/platform_core` 强制 SSRF 防护 + `httpx.AsyncClient(trust_env=False, follow_redirects=False)` + HMAC-SHA256 签名（`X-EAOP-Signature-256`）。

## 对外端点
- `/api/v1/approvals/templates`（跨应用审批模板管理）
- `/api/v1/approvals/requests`（发起/查询审批单，含幂等防重）
- `/api/v1/approvals/requests/{id}/decisions`（异人复核批准/驳回 + SHA-256 校验 + 回调联动）
- `/api/v1/approvals/requests/{id}/delegate`（防越权委托/转审）
