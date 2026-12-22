# 集团不可篡改审计中心（Audit）

> **当前状态**：IAM 安全审计部分已实现（Phase 2，位于 [platform/iam/](../iam/) `domains/audit_service.py`）；全集团跨业务统一审计汇聚平台处于 **未来规划（Planned）**。

当前已落地不可篡改的 `iam_login_logs`（登录/失败/刷新/重放告警/登出/租户切换）与 `iam_audit_logs`（租户/组织/用户/角色/权限/人员调动/403 越权拦截），均受 PostgreSQL 16 `FORCE RLS` 与 `BEFORE UPDATE OR DELETE` Append-Only 触发器双重保护。
