# EAOP 5-Layer Controlled Memory (`ai/memory/`)

> **状态**：Phase 3 M6 后端已实现（模块化单体领域包，由 `ai/rag-engine/` 统一暴露 `/api/v1/ai/memories/*` API）。

## 核心职责
- **5 层记忆分类与 TTL 治理（`eaop_memory/layers.py`）**：
  1. `SHORT_TERM_SESSION`：Redis 7（前缀 `eaop:ai:m6:mem:short:`），默认 2 小时滑动过期，Fail-Closed；
  2. `LONG_TERM_USER`：PG16 `ai_memories`，严格 `tenant_id + owner_user_id` 本人隔离，默认 90 天；
  3. `AGENT_RUN`：PG16 `ai_memories`，`tenant_id + agent_id + run_id`，默认 30 天；
  4. `BUSINESS_TASK`：PG16 `ai_memories`，`tenant_id + app_code + business_key`，默认 180 天；
  5. `ENTERPRISE_KNOWLEDGE`：PG16 `ai_memories`，须审批/管理员权限方可晋升。
- **写入前 PII 自动脱敏（`eaop_memory/sanitizer.py`）**：复用 `shared/platform_core` 屏蔽手机号、身份证、银行卡、邮箱、JWT 与 Bearer 凭据。
- **M4 契约实现（`eaop_memory/provider.py`）**：提供 `M6LongTermMemoryProvider` 实现 M4 `LongTermMemoryInterface`。
