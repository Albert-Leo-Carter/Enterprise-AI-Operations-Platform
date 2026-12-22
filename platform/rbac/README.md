# 统一权限管理（RBAC）

> **当前状态**：已实现（Phase 2）— 已按模块化单体架构整合实现于 [platform/iam/](../iam/)（`domains/rbac_service.py`、`domains/catalog.py`）。

提供跨应用命名空间权限目录（`<app_code>:<resource>:<action>`）、租户自定义角色与系统角色模板、基于组织树路径 `org_path` 的数据权限域（`ALL_TENANT` / `ORG_AND_CHILDREN` / `ORG_ONLY` / `SELF_ONLY`）、临时授权自动过期、静态 SoD 职责分离策略引擎，以及跨系统共享鉴权库 [shared/iam_sdk/](../../shared/iam_sdk/)。
