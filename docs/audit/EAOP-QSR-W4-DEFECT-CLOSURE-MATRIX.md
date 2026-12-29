# EAOP QSR-W4 缺陷关闭矩阵（四维状态）

- **工作包**：EAOP QSR-W4（Model Gateway M3 + Agent Engine M4 核心安全整改）
- **分支**：`fix/qsr-w4-ai-m3-m4`
- **基线提交**：`origin/integration/qsr-phase35@196cc6e`
- **更新日期**：2026-12-29
- **四维状态说明**：
  - **Code（代码状态）**：`FIXED` / `ABSORBED_IN_BASELINE`
  - **Test（测试验证）**：`VERIFIED_LOCAL_AND_CI_PG16_REDIS7` / `VERIFIED_LOCAL_AND_CI`
  - **Branch（分支状态）**：`ON_W4_BRANCH`（已推送至 `origin/fix/qsr-w4-ai-m3-m4`，待总控复审集成）
  - **Prod（生产部署状态）**：`NOT_DEPLOYED`（严守现网红线，未触碰任何现网容器/DB/Redis）

---

## 1. Critical 缺陷台账（2 项 — 全集团最后 2 项 Critical）

| 缺陷 ID | 模块 | 严重级别 | 缺陷摘要 | 修复位置 | 验证证据（正向+负向） | Code | Test | Branch | Prod |
| :--- | :---: | :---: | :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| **M4-01** | M4 | **Critical** | `_node_tool_policy_gate` 仅检 `pending[0]` 导致多工具策略绕过；`execute_authorized_tool` 缺少入口纵深复验 | `ai/agent-engine/app/runtime/langgraph_engine.py`<br>`ai/agent-engine/app/tools/executor.py`<br>`ai/agent-engine/app/core/security.py` | `test_m4_01_multi_tool_batch_policy_gate_four_mixed_scenarios`<br>`test_m4_01_executor_defense_in_depth_rejects_unapproved_or_tampered` | FIXED | VERIFIED_LOCAL_AND_CI | ON_W4_BRANCH | NOT_DEPLOYED |
| **MGW-01** | M3 | **Critical** | 外部 LLM HTTP/SSE 期间持续持有未提交 DB 事务、连接池槽位与 `ai_provider_api_keys` 行锁 | `ai/model-gateway/app/services/registry_service.py`<br>`ai/model-gateway/app/services/invocation_service.py` | `test_mgw_01_no_db_transaction_held_during_upstream_http_and_sse`<br>`test_live_pg16_five_concurrent_slow_invocations_no_row_lock_blocking`（实时 PG16 2 连接池 5 并发验证） | FIXED | VERIFIED_LOCAL_AND_CI_PG16_REDIS7 | ON_W4_BRANCH | NOT_DEPLOYED |

---

## 2. High 缺陷与测试专项台账（8 项：6 项 High + T-05 + T-06）

| 缺陷 ID | 模块 | 严重级别 | 缺陷摘要 | 修复位置 | 验证证据 | Code | Test | Branch | Prod |
| :--- | :---: | :---: | :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| **M4-02** | M4 | High | 工具 SSRF 缺少共享库 DNS 解析拦截；`INTERNAL_REST` 向任意外部主机透传用户 RS256 JWT 且未禁 302 | `ai/agent-engine/app/core/platform_bridge.py`<br>`ai/agent-engine/app/core/security.py`<br>`ai/agent-engine/app/tools/executor.py`<br>`ai/agent-engine/Dockerfile` | `test_m4_02_ssrf_dns_redirect_and_jwt_forwarding_allowlist` | FIXED | VERIFIED_LOCAL_AND_CI | ON_W4_BRANCH | NOT_DEPLOYED |
| **M4-04** | M4 | High | HITL 审批缺少 DB 强校验；`auto_resume` 继承审批人更高权限；`WAITING` 含待审批单可手动 `/resume` | `ai/agent-engine/app/services/run_service.py`<br>`ai/agent-engine/app/runtime/langgraph_engine.py` | `test_m4_04_hitl_manual_resume_blocked_cross_tenant_and_no_privilege_escalation` | FIXED | VERIFIED_LOCAL_AND_CI | ON_W4_BRANCH | NOT_DEPLOYED |
| **M4-05** | M4 | High | Redis 故障静默降级 `memory_fallback` 引发脑裂；心跳未续 DB 租约；终态提交非条件 `UPDATE`；并发幂等竞态 | `ai/agent-engine/app/core/config.py`<br>`ai/agent-engine/app/runtime/coordinator.py`<br>`ai/agent-engine/app/runtime/langgraph_engine.py`<br>`ai/agent-engine/app/services/run_service.py` | `test_m4_05_coordinator_fail_closed_on_redis_error`<br>`test_live_redis7_lua_lease_ttl_fencing_and_isolation`<br>`test_cancel_pause_timeout_and_stale_worker_recovery` | FIXED | VERIFIED_LOCAL_AND_CI_PG16_REDIS7 | ON_W4_BRANCH | NOT_DEPLOYED |
| **T-05** | M4 | High | 扩展 Mock Gateway 支持多 `[CALL_TOOL:...]` 及多工具/SSRF/HITL 回归覆盖 | `ai/agent-engine/app/clients/model_gateway.py`<br>`ai/agent-engine/tests/conftest.py`<br>`ai/agent-engine/tests/test_w4_security_regressions.py` | M4 本地 31 passed + 远端 CI 实时 PG16/Redis 7 全绿 | FIXED | VERIFIED_LOCAL_AND_CI_PG16_REDIS7 | ON_W4_BRANCH | NOT_DEPLOYED |
| **MGW-02** | M3 | High | Provider SSRF 未委托共享 `platform_core` DNS 检查；适配器 `httpx.AsyncClient` 未禁 `trust_env` 与 `follow_redirects` | `ai/model-gateway/app/core/platform_bridge.py`<br>`ai/model-gateway/app/security/ssrf.py`<br>`ai/model-gateway/app/adapters/base.py`<br>`ai/model-gateway/Dockerfile` | `test_ssrf_blocks_cloud_metadata_and_unauthorized_private_ips`<br>`test_mgw_02_adapter_httpx_client_disables_env_proxy_and_redirects` | FIXED | VERIFIED_LOCAL_AND_CI | ON_W4_BRANCH | NOT_DEPLOYED |
| **MGW-03** | M3 | High | 多作用域限流非原子导致部分写入污染；`release` 非原子归零；并发 TTL 固定 180s | `ai/model-gateway/app/routing/rate_limiter.py` | `test_mgw_03_two_phase_acquire_zero_partial_writes_on_rejection`<br>`test_live_redis7_sliding_window_and_acl_prefix`（实时 Redis 7 Lua 验证） | FIXED | VERIFIED_LOCAL_AND_CI_PG16_REDIS7 | ON_W4_BRANCH | NOT_DEPLOYED |
| **MGW-04** | M3 | High | `invoke_rerank` 缺治理闭环；Failover 切换候选未检异币种预算与模型级配额；未强制 `max_request_bytes` | `ai/model-gateway/app/services/invocation_service.py`<br>`ai/model-gateway/app/api/v1/invoke.py` | `test_t06_rerank_and_embeddings_auth_ratelimit_budget_and_max_request_bytes`<br>`test_t06_failover_cross_currency_budget_interception` | FIXED | VERIFIED_LOCAL_AND_CI | ON_W4_BRANCH | NOT_DEPLOYED |
| **MGW-06** | M3 | High | Claude 缓存输入 Token 重复扣减；非 OpenAI 流式无上游 usage 时发送伪 0 阻断估算兜底 | `ai/model-gateway/app/adapters/claude.py`<br>`ai/model-gateway/app/adapters/gemini.py`<br>`ai/model-gateway/app/adapters/ollama.py` | `test_claude_adapter_native_messages_and_sse`<br>`test_mgw_06_claude_cached_billing_no_double_deduction_and_streaming_fallback` | FIXED | VERIFIED_LOCAL_AND_CI | ON_W4_BRANCH | NOT_DEPLOYED |
| **T-06** | M3 | High | `/rerank`、`/embeddings`、Failover 异币种预算拦截及实时 PG16 5 并发无行锁阻塞测试 | `ai/model-gateway/tests/test_w4_security_regressions.py`<br>`ai/model-gateway/tests/test_iam_security_rls.py`<br>`ai/model-gateway/tests/test_rate_limiter.py` | M3 本地 43 passed + 远端 CI 实时 PG16/Redis 7 全绿 | FIXED | VERIFIED_LOCAL_AND_CI_PG16_REDIS7 | ON_W4_BRANCH | NOT_DEPLOYED |

---

## 3. 关联 Medium 缺陷（4 项顺带修复）

| 缺陷 ID | 模块 | 严重级别 | 缺陷摘要 | 修复位置 | 验证证据 | Code | Test | Branch | Prod |
| :--- | :---: | :---: | :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| **MGW-07** | M3 | Medium | SSE `finally` 落盘与释放槽位缺少 `asyncio.shield` 及独立短事务保护 | `ai/model-gateway/app/services/invocation_service.py` | `test_sse_client_disconnect_releases_concurrency_and_logs_cancelled` | FIXED | VERIFIED_LOCAL_AND_CI | ON_W4_BRANCH | NOT_DEPLOYED |
| **MGW-08** | M3 | Medium | 分析接口全表拉取进 Python 聚合；`_profile_cache` 无界增长 | `ai/model-gateway/app/services/analytics_service.py`<br>`ai/model-gateway/app/core/iam_auth.py` | `test_versioned_effective_time_pricing_and_multicurrency_analytics`<br>`test_mgw_08_profile_cache_bounded_lru` | FIXED | VERIFIED_LOCAL_AND_CI | ON_W4_BRANCH | NOT_DEPLOYED |
| **M4-07** | M4 | Medium | 未知角色默认赋予 `ai:agent:run`；`_profile_cache` 无界增长 | `ai/agent-engine/app/core/iam_auth.py` | `test_m4_07_unknown_role_gets_zero_implicit_run_permission` | FIXED | VERIFIED_LOCAL_AND_CI | ON_W4_BRANCH | NOT_DEPLOYED |
| **M4-08** | M4 | Medium | 多步跨币种推理成本混加为单一标量 | `ai/agent-engine/app/runtime/langgraph_engine.py`<br>`ai/agent-engine/app/services/run_service.py` | `test_m4_08_multi_step_cross_currency_costs_never_mixed` | FIXED | VERIFIED_LOCAL_AND_CI | ON_W4_BRANCH | NOT_DEPLOYED |

---

## 4. 基线已吸收项与并行窗口划界（严禁重复/越界项）

- **`M4-03` & `MGW-05`**：已在 `integration/qsr-phase35` 基线吸收并通过 CI，W4 保持原状、零重复实现。
- **`C2R-01`（`ai/{model-gateway,agent-engine}/app/core/health.py`）**：由并行窗口 **W5** 独占负责，W4 **零触碰**这两个文件。
