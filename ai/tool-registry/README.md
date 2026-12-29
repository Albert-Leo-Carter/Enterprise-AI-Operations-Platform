# EAOP Tool Registry (`ai/tool-registry/`)

> **状态**：Phase 3 M6 后端已实现（模块化单体领域包，由 `ai/rag-engine/` 统一暴露 `/api/v1/ai/tool-registry/*` API）。

## 核心职责
- **统一工具目录与契约校验（`eaop_tool_registry/contracts.py`）**：支持 `OPENAPI` / `MCP` / `REST` / `FUNCTION` 四类契约登记，执行零信任 IAM 二次鉴权（校验 `required_permissions`、`allowed_roles`、`allowed_app_codes` 与多租户 `ai_tool_tenant_grants` 授权表，越权返回 `403`）。
- **SSRF 防护**：复用 `shared/platform_core` 的 `validate_endpoint_url`（含 DNS 解析、私有/回环/元数据 IP 与 IPv4-mapped IPv6 拦截），并在注册期与调用期双阶段阻断。
- **Redis Fail-Closed 限流（`eaop_tool_registry/rate_limiter.py`）**：基于 Redis 7 Lua 原子滑动窗口（前缀 `eaop:ai:m6:rl:tool:`），Redis 不可用时默认 Fail-Closed 返回 `503`。
