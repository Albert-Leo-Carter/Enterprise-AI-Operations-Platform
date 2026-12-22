# 统一多租户管理（Tenant）

> **当前状态**：已实现（Phase 2）— 已按模块化单体架构整合实现于 [platform/iam/](../iam/)（`domains/tenant_service.py`、`domains/personnel_change_service.py`）。

提供三级租户治理模型（`PLATFORM` / `GROUP_HQ` / `SUBSIDIARY`）、租户安全策略与业务应用开通白名单、集团总部向子公司无感切换与子公司间绝对零越权隔离、集团↔子公司人员升职/降职空降/跨子公司调动审批流，以及 11 张租户隔离表的 PostgreSQL 16 `ENABLE + FORCE ROW LEVEL SECURITY`。
