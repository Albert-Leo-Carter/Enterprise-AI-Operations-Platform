# EAOP 统一大模型网关架构设计（`ai/model-gateway`）

- **模块路径**：`ai/model-gateway/`（作为 `ai/runtime` 模块化单体核心子域运行）
- **核心目标**：为集团门户、Agent Engine、Multi-Agent、RAG Engine 及所有独立业务应用（含 ReconcileX）提供统一、安全、可计量、高可用的大模型接入与治理中枢。
- **文档版本**：v1.0（M1 架构评审稿）

---

## 一、逻辑架构与核心处理管线

```mermaid
flowchart LR
    CALLER["调用方<br/>EAOP Console · Agent Engine<br/>ReconcileX · 未来业务系统"] --> AUTH["IAM 零信任鉴权<br/>shared/iam_sdk (RS256 + Redis 吊销)"]
    AUTH --> ACL["租户模型授权校验<br/>ai_models / tenant_scope"]
    ACL --> RL["Redis 7 滑动窗口限流<br/>RPM & TPM 配额检查"]
    RL --> RTR["智能路由与降级引擎<br/>PRIMARY -> FALLBACK -> MOCK(可选)<br/>熔断器 · 超时 · 指数退避重试"]
    RTR --> ADP["统一供应商适配器层 (ProviderAdapter)"]
    ADP --> P1["OpenAI / Qwen / DeepSeek / vLLM<br/>(OpenAI-Compatible REST)"]
    ADP --> P2["Google Gemini<br/>(Native generateContent API)"]
    ADP --> P3["Anthropic Claude<br/>(Native Messages API)"]
    ADP --> P4["Ollama<br/>(/api/chat & /api/embeddings)"]
    ADP --> P5["EAOP Deterministic Mock<br/>(CI/离线零成本确定性测试)"]
    ADP --> METER["Token & Decimal(18,6) 精确计费<br/>写入 Append-Only ai_model_call_logs"]
```

---

## 二、多厂商协议适配器矩阵

| 供应商类型（`provider_type`） | 协议实现策略 | 默认 Base URL | 关键能力 |
| :--- | :--- | :--- | :--- |
| `openai_compatible` | OpenAI `/v1/chat/completions` & `/v1/embeddings` | 自定义 | 通用 OpenAI 兼容网关 |
| `qwen` | 阿里云百炼 OpenAI 兼容模式（独立预设 + 模型元信息） | `https://dashscope.aliyuncs.com/compatible-mode/v1` | 通义千问全系列 + Embedding |
| `deepseek` | DeepSeek OpenAI 兼容模式（兼容 `reasoning_content` 提取） | `https://api.deepseek.com/v1` | DeepSeek Chat / Reasoner |
| `gemini` | Google Gemini Native REST (`models/{model}:generateContent`)，同时支持 OpenAI 兼容端点切换 | `https://generativelanguage.googleapis.com/v1beta` | 原生 `systemInstruction`、`usageMetadata`、`functionDeclarations` |
| `claude` | Anthropic Messages API (`/v1/messages`, `anthropic-version: 2023-06-01`, `x-api-key`) | `https://api.anthropic.com` | 原生 `system`、`tool_use`、`input_tokens`/`output_tokens` |
| `vllm` | OpenAI 兼容私有推理协议（支持自定义内网白名单） | 内网配置 | 支持企业私有化 GPU 集群接入 |
| `ollama` | Ollama `/api/chat` & `/api/embeddings`（同时兼容 `/v1`） | 内网配置 | 支持轻量本地模型测试接入 |
| `mock` | 确定性规则响应适配器（无外部网络依赖） | 内置 | 保障无外网/无 GPU/CI 自动化测试 100% 可复现 |

### 统一内部请求/响应契约（`GatewayChatRequest` / `GatewayChatResponse`）
- **输入**：`model`（模型逻辑别名或路由策略编码）、`messages`、`tools`（Function Calling Schema）、`temperature`、`max_tokens`、`timeout_seconds`、`metadata`（自动绑定 `tenant_id`、`user_id`、`agent_run_id`、`trace_id`）。
- **输出**：标准化 `content`、`tool_calls`、`finish_reason`、`resolved_provider`、`resolved_model`、`prompt_tokens`、`completion_tokens`、`total_tokens`、`estimated_cost_usd`（精确 `Decimal(18,6)` 字符串）、`latency_ms`、`fallback_used`、`trace_id`。
- **OpenAI 兼容透传入口**：额外暴露 `/api/v1/ai/openai/v1/chat/completions`，使 ReconcileX 等业务系统后续只需调整 `LLM_BASE_URL` 即可无缝切入集团网关，零代码改造。

---

## 三、核心治理能力设计

1. **API Key 加密托管（零明文泄露）**：
   - 使用独立 `MultiFernet` 密钥（环境变量 `AI_CREDENTIAL_ENCRYPTION_KEY`）加密落盘至 `ai_model_providers.api_key_encrypted`；
   - 数据库同步记录脱敏摘要 `api_key_masked`（如 `sk-****9a2f`），所有读取接口永不返回密文或明文；
   - 日志过滤器强制脱敏 `Authorization`、`x-api-key`、`api_key` 字段。
2. **租户级模型授权与配额**：
   - 支持 **平台共享模型（`scope=PLATFORM_SHARED`，通过 `allowed_tenant_ids` 或全集团启用）** 与 **租户自有模型（`scope=TENANT_PRIVATE`，严格受 PG16 `FORCE RLS` 隔离）**；
   - 每个模型可配置 `rpm_limit`（每分钟请求数）、`tpm_limit`（每分钟 Token 数）、`daily_budget_usd`（日成本预算上限，精确 Decimal 比较）。
3. **限流、超时、重试、熔断与降级**：
   - **限流**：Redis 7 DB 1 滑动窗口计数器（Key：`eaop:ai:rl:rpm:{tid}:{model_id}` / `tpm`），超限返回 `429 Too Many Requests` + `Retry-After`；
   - **超时与重试**：单次上游请求默认 30s 超时（可按模型配置），针对 `429/502/503/504` 与网络传输错误执行最多 2 次指数退避重试（`0.5s`, `1.0s`）；
   - **熔断与自动降级**：连续失败达阈值（默认 5 次）在 Redis 中打开熔断窗口（60s），路由器自动切向 `ai_routing_policies` 定义的 `fallback_model_ids`（按优先级/权重/最低成本策略），全过程记录 `fallback_chain` 至审计日志。
4. **精确 Token 与成本计量（`Decimal`）**：
   - `ai_models` 维护 `input_cost_per_1m` 与 `output_cost_per_1m`（`NUMERIC(18, 6)`）；
   - 成本计算严格使用 Python `Decimal` + `ROUND_HALF_EVEN`：
     `cost = (Decimal(prompt_tokens) * input_price + Decimal(completion_tokens) * output_price) / Decimal("1000000")`。
5. **主动与被动健康检查**：
   - 支持管理台手动点击「健康探测」（轻量探活端点或最小 Token 探测，不耗费大额费用）及后台定期探活，实时更新 `health_status`（`HEALTHY` / `DEGRADED` / `UNHEALTHY`）、`last_health_check_at` 与 `avg_latency_ms`。

---

## 四、核心数据库表结构（`eaop_ai` 库 · 全表 `FORCE RLS`）

| 表名 | 核心字段 | 安全与索引约束 |
| :--- | :--- | :--- |
| `ai_model_providers` | `id (UUIDv7)`, `tenant_id`, `code`, `name`, `provider_type`, `base_url`, `api_key_encrypted`, `api_key_masked`, `extra_headers_encrypted`, `status`, `health_status`, `last_health_check_at`, `created_by` | `FORCE RLS`；唯一约束 `(tenant_id, code)`；URL 写入前执行 SSRF 白名单校验 |
| `ai_models` | `id`, `tenant_id`, `provider_id (FK)`, `model_code`, `display_name`, `model_type (CHAT/EMBEDDING/RERANK)`, `context_window`, `supports_tools`, `supports_vision`, `input_cost_per_1m NUMERIC(18,6)`, `output_cost_per_1m NUMERIC(18,6)`, `rpm_limit`, `tpm_limit`, `timeout_seconds`, `status`, `health_status` | `FORCE RLS`；唯一约束 `(tenant_id, provider_id, model_code)` |
| `ai_routing_policies` | `id`, `tenant_id`, `policy_code`, `name`, `strategy (PRIORITY_FALLBACK/WEIGHTED/LOWEST_COST/LOWEST_LATENCY)`, `primary_model_id`, `fallback_model_ids (JSONB)`, `max_retries`, `circuit_breaker_threshold`, `is_active` | `FORCE RLS`；唯一约束 `(tenant_id, policy_code)` |
| `ai_model_call_logs` | `id`, `tenant_id`, `user_id`, `app_code`, `agent_run_id`, `provider_id`, `model_id`, `model_code`, `request_type`, `status (SUCCESS/FAILED/RATE_LIMITED/FALLBACK_SUCCESS)`, `prompt_tokens`, `completion_tokens`, `total_tokens`, `cost_usd NUMERIC(18,6)`, `latency_ms`, `fallback_used`, `error_code`, `error_summary`, `trace_id`, `created_at` | `FORCE RLS` + **PG16 Append-Only 触发器（严禁 UPDATE/DELETE）**；复合索引 `(tenant_id, created_at DESC)` |

---

## 五、API 接口清单

| 方法 | 路径 | 权限 | 说明 |
| :--- | :--- | :--- | :--- |
| `GET/POST` | `/api/v1/ai/providers` | `ai:model:read` / `manage` | 查询/注册供应商（密钥自动加密并脱敏） |
| `PATCH/DELETE` | `/api/v1/ai/providers/{id}` | `ai:model:manage` | 更新配置/轮换密钥/停用供应商 |
| `POST` | `/api/v1/ai/providers/{id}/health-check` | `ai:model:manage` | 执行实时供应商连通性健康探活 |
| `GET/POST/PATCH` | `/api/v1/ai/models` | `ai:model:read` / `manage` | 模型目录、计费单价与限流配额维护 |
| `GET/POST/PATCH` | `/api/v1/ai/routing-policies` | `ai:model:read` / `manage` | 模型路由、权重与故障降级策略配置 |
| `POST` | `/api/v1/ai/chat/completions` | `ai:model:invoke` | EAOP 标准推理入口（自动路由/限流/计费/审计） |
| `POST` | `/api/v1/ai/embeddings` | `ai:model:invoke` | 统一向量化入口（供 RAG 与 Memory 调用） |
| `GET` | `/api/v1/ai/model-calls` | `ai:observability:read` | 分页检索只读模型调用流水与追踪 Trace |
