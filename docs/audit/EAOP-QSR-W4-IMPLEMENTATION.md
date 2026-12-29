# EAOP QSR-W4 整改实施方案与实现记录（Model Gateway M3 + Agent Engine M4）

- **工作包**：EAOP QSR-W4（M3 Model Gateway + M4 Agent Engine 核心安全与可靠性整改）
- **专属分支**：`fix/qsr-w4-ai-m3-m4`
- **基线提交**：`origin/integration/qsr-phase35@196cc6e`
- **实施日期**：2026-12-29
- **边界合规**：仅修改 `ai/model-gateway/`、`ai/agent-engine/`（**零触碰** `ai/*/app/core/health.py`、`shared/`、`.github/workflows/`、`platform/`、`apps/`、`infrastructure/`、`tests/scripts/`）及本批次 4 份 W4 交付报告。
- **禁止重复开发项确认**：`M4-03`（`Session.after_begin` PG16 FORCE RLS）与 `MGW-05`（Dockerfile + `/health/ready` 503）已在 `integration/qsr-phase35` 基线吸收并通过实时 CI，W4 未重复实现。

---

## 1. Critical 缺陷整改实现（2 项）

### 1.1 `M4-01`（Critical — Agent Engine 多工具策略门控绕过与执行边界纵深防御）
- **根因**：`_node_tool_policy_gate` 仅检查 `pending_tool_calls[0]`，攻击者或模型可将未授权/禁用/高危工具藏在列表第 2 位绕过门控；且 `execute_authorized_tool` 未在执行入口复验 `enabled`、Agent 允许清单、用户 IAM 权限交集与 DB 审批单状态。
- **整改实现**：
  - `ai/agent-engine/app/runtime/langgraph_engine.py`：
    - `_node_tool_policy_gate` 遍历校验**全部** `pending_tool_calls`；任一工具授权失败或参数 Schema 不合法即整批拒绝（`status=FAILED`、`pending_tool_calls=[]`），零工具放行执行。
    - 多工具需人工审批时，按 `(tool_call_id, tool_name, canonical_args_sha256)` 逐项匹配或创建独立 `AgentApproval` 记录，并记录 `waiting_approval_ids` 与 `approved_tool_call_map`；仅当批次内所有高危工具均在 DB 中持有有效 `APPROVED` 且满足 SoD（`reviewed_by != requested_by`）的审批单时才允许进入 `execute_tools`。
    - `_node_execute_tools` 向 `execute_authorized_tool` 显式传入 `agent_tool_allowlist` 及每项工具对应的 `approval_id`。
  - `ai/agent-engine/app/tools/executor.py`：
    - `execute_authorized_tool` 入口强制复验：`tool.enabled`、`agent_tool_allowlist`、`identity.permissions`（含总部只读监管拦截），以及高危/需审批工具的 DB `AgentApproval`（`tenant_id`、`run_id`、`tool_name`、`status == 'APPROVED'`、`reviewed_by != requested_by`、`args_sha256` 及 `tool_call_id` 一致性）。

### 1.2 `MGW-01`（Critical — Model Gateway 外部 LLM HTTP/SSE 期间持有 DB 事务与行锁）
- **根因**：`decrypt_active_provider_key` 每次调用都更新 `ai_provider_api_keys.last_used_at` 且仅 `flush()` 不提交，在外部 LLM HTTP/SSE 长耗时期间持续持有未提交事务、PG16 行锁与连接池槽位，高并发下迅速耗尽连接池并阻塞同 Provider 并发请求。
- **整改实现**：
  - `ai/model-gateway/app/services/registry_service.py`：
    - `decrypt_active_provider_key(..., commit=True)` 在独立短事务内完成密钥解密、60 秒节流更新 `last_used_at` 与 `AIKeyAccessAudit` 写入后立即 `await session.commit()` 释放行锁与连接。
    - `run_provider_health_check` 同样在外部 `adapter.health_check(...)` 前提交密钥事务，探测完成后再开启短事务更新健康状态。
  - `ai/model-gateway/app/services/invocation_service.py`：
    - `invoke_chat_completion`、`stream_chat_completion`、`invoke_embedding`、`invoke_rerank` 均在路由预检、预算检查与密钥解密后立即 `commit()`，确保外部 LLM HTTP/SSE 调用期间 `session.in_transaction() == False`、零行锁与零连接池槽位占用；调用结束后再开启独立短事务写入 `AIModelCallLog` 与 EMA 延迟。

---

## 2. High 缺陷整改实现（8 项：6 项代码 + 2 项测试专项）

### 2.1 `M4-02`（Agent Engine SSRF 委托与 Bearer JWT 透传主机白名单）
- 新增 `ai/agent-engine/app/core/platform_bridge.py`（Monorepo 与 Docker `/shared/platform_core` 双路径兼容），同步更新 `ai/agent-engine/Dockerfile` 打包 `shared/platform_core`。
- `ai/agent-engine/app/core/security.py`：`validate_tool_endpoint` 委托 `eaop_platform_core.ssrf.validate_endpoint_url`，统一启用 DNS 解析与私有/回环/元数据/IPv4-mapped IPv6 IP 拦截。
- `ai/agent-engine/app/tools/executor.py`：`INTERNAL_REST` 与 `MCP` 客户端强制 `trust_env=False`、`follow_redirects=False` 且拦截 3xx 重定向；`INTERNAL_REST` 仅在目标主机命中 `ALLOWED_INTERNAL_TOOL_HOSTS` 白名单时才允许透传用户 RS256 Bearer JWT。

### 2.2 `M4-04`（HITL 审批防提权、DB 强校验与禁止无单 `/resume`）
- `ai/agent-engine/app/services/run_service.py`：
  - `create_run` 持久化发起人权限快照（`_initiator_permissions`、`_initiator_roles`、`_initiator_is_hq_supervisory`）。
  - `resume_run` 对处于 `WAITING` 且存在 `PENDING` 审批单的 Run 强制拒绝（409 `CONFLICT`），并对传入 `approved_approval_id` 查库强校验 `status == 'APPROVED'`、`run_id` 一致及 `reviewed_by != requested_by`。
  - `review_approval` 在多工具审批批次中待全部 `PENDING` 审批单通过后才触发 `auto_resume`，且续跑身份严格使用**发起人权限与审批人权限交集**（`user_id=run.user_id`、`permissions = init_perms & identity.permissions`），杜绝通过管理员审批提权执行高权工具。

### 2.3 `M4-05`（Redis Fail-Closed、DB 租约心跳、条件 Fencing UPDATE 与幂等并发）
- `ai/agent-engine/app/core/config.py` 与 `app/runtime/coordinator.py`：保留 W1 统一的 `probe_health()`/`check_health()`/`reset_connection(expected_client=None)` 契约；新增 `COORDINATOR_FAIL_CLOSED_ON_REDIS_ERROR=True`（配置 `REDIS_URL` 时默认开启，Redis 故障返回 503 `UPSTREAM_UNAVAILABLE`，杜绝静默降级 `memory_fallback` 导致的多实例脑裂）。
- `ai/agent-engine/app/runtime/langgraph_engine.py`：`_check_cancel_or_timeout` 心跳同步执行条件 SQL `UPDATE agent_runs SET lease_expires_at = ... WHERE id = :id AND tenant_id = :tid AND fencing_token = :ft`。
- `ai/agent-engine/app/services/run_service.py`：`execute_run` 终态/等待态/失败态提交改为原子条件 SQL `UPDATE ... WHERE id = :id AND tenant_id = :tid AND fencing_token = :expected`（`rowcount == 0` 抛出 409 `STALE_FENCING_TOKEN`）；`create_run` 捕获并发 `IntegrityError` 回滚并回查已有 Run 返回幂等复用。

### 2.4 `MGW-02`（Model Gateway SSRF 委托与适配器 HTTP 客户端加固）
- 新增 `ai/model-gateway/app/core/platform_bridge.py` 并更新 `ai/model-gateway/Dockerfile` 打包 `shared/platform_core`。
- `ai/model-gateway/app/security/ssrf.py`：`validate_provider_endpoint` 委托 `eaop_platform_core.ssrf.validate_endpoint_url`。
- `ai/model-gateway/app/adapters/base.py`：`_build_client` 强制 `trust_env=False`、`follow_redirects=False`。

### 2.5 `MGW-03`（两阶段原子 Lua 限流与下限归零释放）
- `ai/model-gateway/app/routing/rate_limiter.py`：
  - 保留 `probe_health()`/`check_health()`/`reset_connection(expected_client=None)` 统一契约。
  - `acquire` 改为单段两阶段原子 Lua 脚本（Phase 1 全作用域校验 RPM/TPM/并发 -> Phase 2 全部通过后才原子写入），杜绝后段作用域超限时污染前段作用域计数；支持动态 `concurrency_ttl_seconds` 覆盖最大读超时（`read_timeout + 60`）。
  - `release` 改为原子 Lua 脚本确保并发计数器下限为 0。

### 2.6 `MGW-04`（Rerank 治理补齐、Failover 候选点配额/异币种预算与 `max_request_bytes`）
- `ai/model-gateway/app/services/invocation_service.py` 与 `app/api/v1/invoke.py`：
  - 入口统一强制校验 `AITenantQuota.max_request_bytes`（超限返 413 `PAYLOAD_TOO_LARGE`）。
  - `invoke_chat_completion` 将模型级配额（`rpm`/`tpm`/`max_concurrency`）、模型级 `max_request_bytes` 与异币种预算校验下沉至 `execute_with_failover` 的候选切换点 `_call_candidate`，并按实际胜出的 `chosen` 模型核销实际 Token。
  - `invoke_rerank` 与 `invoke_embedding` 完整补齐预算、限流、动态超时、`max_request_bytes`、失败调用日志与 Prometheus 指标。

### 2.7 `MGW-06`（Claude 缓存 Token 归一化与非 OpenAI 流式估算兜底）
- `ai/model-gateway/app/adapters/claude.py`：非流式与流式均将 Anthropic 的 `input_tokens` 归一化为 `input_tokens + cache_read_input_tokens + cache_creation_input_tokens`，消除 `pricing_service.py` 重复扣减。
- `ai/model-gateway/app/adapters/{claude,gemini,ollama}.py`：上游未返回有效 usage 时不发送伪 0 `usage` 事件，确保 `stream_chat_completion` 触发估算兜底。

### 2.8 `T-05` 与 `T-06`（核心安全与并发回归测试套件）
- `ai/agent-engine/app/clients/model_gateway.py` 与 `tests/conftest.py`：扩展支持多 `[CALL_TOOL:...]` 指令响应。
- `ai/agent-engine/tests/test_w4_security_regressions.py`：覆盖 4 组多工具混合阻断与逐项审批、执行器纵深防御、SSRF DNS/302/JWT 白名单、跨租户/手动 `/resume`/防提权 HITL、Redis `FAIL_CLOSED` 503、未知角色零隐式权、多步跨币种汇总。
- `ai/model-gateway/tests/test_w4_security_regressions.py`、`test_iam_security_rls.py`、`test_rate_limiter.py`：覆盖无事务外呼、客户端加固、两阶段原子限流（含实时 Redis 7 Lua 验证）、`/rerank` 与 `/embeddings` 鉴权/限流/计费/`max_request_bytes`、Failover 异币种预算拦截、Claude 缓存计费与流式估算兜底，以及**实时 PG16 5 并发慢请求（2 连接池）无行锁阻塞测试**。

---

## 3. 关联 Medium 顺带修复（4 项）
- **`MGW-07`**：`stream_chat_completion` 的 `finally` 块使用 `asyncio.shield` + 独立短会话落盘 `AIModelCallLog` 并归还并发槽位。
- **`MGW-08`**：`analytics_service.py` 改写为全 SQL `GROUP BY` 聚合（兼容 PG16 与 SQLite）；`ai/model-gateway/app/core/iam_auth.py` 的 `_profile_cache` 改为有界 LRU（`maxsize=4096`）。
- **`M4-07`**：`ai/agent-engine/app/core/iam_auth.py` 移除未知角色默认赋予 `ai:agent:run` 的通配分支，并将 `_profile_cache` 有界化（`maxsize=4096`）。
- **`M4-08`**：`langgraph_engine.py` 与 `run_service.py` 多步推理按币种独立累计 `costs_by_currency`，杜绝 USD/CNY 混加。
