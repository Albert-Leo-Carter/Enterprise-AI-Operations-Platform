# EAOP 集团统一大模型网关实现文档（Phase 3 M3）

> **模块路径**：[`ai/model-gateway/`](../../ai/model-gateway/) & [`apps/eaop-console/src/views/ai-platform/`](../../apps/eaop-console/src/views/ai-platform/)  
> **架构层级**：EAOP 三层产品架构 · 第二层集团共享 AI 平台（后端）+ 第一层集团统一门户 AI 管理视图（前端）  
> **状态声明**：后端完整代码、Alembic 数据库迁移脚本、16 类自动化测试、前端 9 大模块与本地端到端联调均已完成；**CentOS 虚拟机 Docker 实机构建与部署严格遵循 M3 资源约束，暂未执行（待磁盘评估与单独授权）**。

---

## 1. 模块边界与资产保护

- **严格遵守 M3 单一建设边界**：本阶段仅建设 `ai/model-gateway/` 并在后端测试全绿后扩展 `apps/eaop-console/` 的 AI 智能平台管理界面，未提前开发 M4（Agent Engine）、M5（Multi-Agent Orchestration）或 M6（RAG / Memory / Tool Registry）后端服务。
- **零侵入既有生产资产**：`apps/reconcilex/`、`apps/iam-admin/`、`platform/iam/`、`shared/iam_sdk/` 及原项目备份保持零修改；虚拟机上现有容器、数据卷与生产数据库零改动。

---

## 2. 统一 Provider Adapter 层（`app/adapters/`）

所有厂商协议差异完全封装在 `ProviderAdapter` 抽象实现内，对外暴露统一请求/响应 DTO、统一 Token 结构（`input_tokens`、`output_tokens`、`cached_tokens`、`total_tokens`）、统一 5 事件流式协议与统一错误分类器：

| 供应商类型 | 适配器类 | 协议与差异处理 | 能力支持 |
| :--- | :--- | :--- | :--- |
| `openai` | `OpenAIAdapter` | `/chat/completions` + `stream_options.include_usage` + `prompt_tokens_details.cached_tokens` | Chat · Streaming · Embedding · Tools · Structured Output |
| `openai_compatible` | `OpenAICompatibleAdapter` | 标准 OpenAI 兼容协议 + 自定义头透传 | Chat · Streaming · Embedding · Tools |
| `qwen` | `QwenAdapter` | DashScope OpenAI 兼容协议 | Chat · Streaming · Embedding · Tools |
| `deepseek` | `DeepSeekAdapter` | 支持 `reasoning_content` 与 `prompt_cache_hit_tokens` 提取 | Chat · Streaming · Tools |
| `vllm` | `VLLMAdapter` | OpenAI 兼容推理 + 原生 `/rerank` 重排端点 | Chat · Streaming · Embedding · Reranking |
| `gemini` | `GeminiAdapter` | 原生 `generateContent` / `:streamGenerateContent?alt=sse`，强制 `x-goog-api-key` 请求头鉴权（严禁 URL Query 暴露密钥） | Chat · Streaming · Vision |
| `claude` | `ClaudeAdapter` | 原生 `/v1/messages` + `anthropic-version` + SSE `content_block_delta` + `cache_read_input_tokens` | Chat · Streaming · Tools · Vision |
| `ollama` | `OllamaAdapter` | 原生 `/api/chat`（含 NDJSON 流式解析）+ `/api/embed` + `/api/tags` 探活 | Chat · Streaming · Embedding |
| `mock` | `MockProviderAdapter` | 离线确定性推理/流式/向量/重排 + 故障注入开关（用于零付费依赖自动化测试） | 全部能力离线模拟 |

---

## 3. 模型注册中心与版本化计费（`app/models/gateway.py` & `app/services/pricing_service.py`）

- **注册表字段完整覆盖**：`model_id`、`provider_id`、`model_name`、`model_type`（`CHAT`/`EMBEDDING`/`RERANK`）、`endpoint`、`protocol`、7 维显式 `capabilities`（`chat`/`streaming`/`embedding`/`reranking`/`vision`/`tool_calling`/`structured_output`）、`context_window`、`max_output_tokens`、`pricing_config`、`status`、`timeout_config`、`rpm_limit`、`tpm_limit`、`max_concurrency`、`created_at`、`updated_at`。
- **防能力误配**：模型调用前按请求特性（`stream`、`tools`、`response_format`、`required_capabilities`）硬校验模型能力声明，不匹配直接返回 `400 CAPABILITY_UNSUPPORTED`。
- **精确 `Decimal(18,6)` 成本核算**：
  - 使用 `ROUND_HALF_EVEN`（银行家舍入），杜绝浮点精度误差。
  - 区分普通输入、缓存命中输入（`cached_tokens`）与输出单价。
  - 支持价格版本表 `ai_model_pricing_versions` 按 `effective_from` 生效时间自动解析生效版本，未来生效版本不会提前覆盖当前定价。
  - **多币种严格隔离**：所有汇总、日/月账单及预算校验均按 `(维度, currency)` 独立分组，严禁将 `USD` 与 `CNY` 直接相加。

---

## 4. 智能路由引擎与防重复计费故障切换（`app/routing/`）

支持全部 8 类路由策略：`EXPLICIT`、`TASK_TYPE`、`CAPABILITY`、`TENANT_POLICY`、`LOWEST_COST`、`LOWEST_LATENCY`、`AVAILABILITY`、`PRIORITY_FALLBACK`。

### 错误分类与安全重试策略（`app/adapters/base.py`）

| 错误类型 (`GatewayErrorCategory`) | 同模型重试 | 允许切换备用模型 | 触发熔断 | 设计原因 |
| :--- | :---: | :---: | :---: | :--- |
| `INVALID_REQUEST_ERROR` (`400`/`422`) | 否 | 否 | 否 | 调用方参数错误，立即快速失败 |
| `AUTH_ERROR` (`401`/`403`) | 否 | 是 | 立即熔断 | 上游密钥失效，切至备用供应商并熔断故障节点 |
| `QUOTA_ERROR` (`402` / 余额耗尽 `429`) | 否 | 是 | 立即熔断 | 避免继续重试消耗配额，快速切换备用通道 |
| `TIMEOUT_ERROR` (`ConnectTimeout`) | 是（有界退避） | 是 | 累计达阈值熔断 | 建连超时未送达请求，可安全重试 |
| `TIMEOUT_ERROR` (`ReadTimeout`) | **否** | 是 | 累计达阈值熔断 | **请求已送达上游，禁止同模型重试以防重复计费** |
| `RETRYABLE_TRANSIENT` (`429`/`502`/`503`/`504`) | 是（有界退避） | 是 | 累计达阈值熔断 | 上游瞬态抖动，有限重试后切换备用模型 |

每次调用生成全局唯一 `Request ID`（`gwreq-<uuid7>`）与追踪头 `X-Trace-Id`。

---

## 5. MultiFernet 密钥保险库与 SSRF 防护（`app/security/`）

- **静态加密**：供应商 API Key 经 `cryptography.fernet.MultiFernet` 加密落盘，支持逗号分隔多主密钥平滑轮换；提供 `POST /api/v1/ai/api-keys/rotate-master` 批量重加密密文至最新主密钥版本。
- **零明文暴露**：API 响应 DTO 仅返回 `key_masked`（如 `sk-****7766`）；异常信息与日志经正则脱敏过滤 `sk-*`/`AIza*`/`Bearer *`。
- **全生命周期审计**：创建（`CREATED`）、版本轮换（`ROTATED`）、主密钥重加密（`MASTER_REENCRYPTED`）、推理调用解密（`DECRYPTED_FOR_CALL`）及吊销（`REVOKED`）全量写入不可篡改 `ai_key_access_audits`。
- **SSRF 防护**：默认零信任封禁 `169.254.169.254`、云元数据域名、未授权回环/内网地址及非 HTTP(S) 协议；私有化 vLLM/Ollama 需通过 `ALLOWED_INTERNAL_ENDPOINTS` 显式白名单注册。

---

## 6. Redis 滑动窗口限流与预算配额（`app/routing/rate_limiter.py`）

- **三维限流作用域**：同时校验 `TENANT`（租户级）、`USER`（用户级）与 `MODEL`（模型级）配额，覆盖 `RPM`、`TPM`（含调用完成后实际 Token 差值对账 `reconcile_actual_tokens`）、原子并发槽位（`finally:` 保证释放）以及请求体字节数拦截（`413 PAYLOAD_TOO_LARGE`）。
- **按币种预算硬拦截**：支持 `daily_budget_amount` 与 `monthly_budget_amount` 按相同 `budget_currency` 实时核算当日/当月已用费用，超限返回 `429 QUOTA_ERROR`。
- **Redis 隔离红线**：
  - 独立 ACL 用户 `eaop_ai_gateway`（脚本见 [`infra/init/01_init_ai_db_and_roles.sql`](../../ai/model-gateway/infra/init/01_init_ai_db_and_roles.sql)）。
  - 严格键前缀 `eaop:ai:gateway:`，所有 Key 均设置有界 `PEXPIRE`/`EXPIRE`。
  - 严禁调用 `FLUSHDB` / `FLUSHALL`，隔离于 IAM Redis 数据。

---

## 7. 统一 5 事件 SSE 流式输出（`app/services/invocation_service.py`）

当 `POST /api/v1/ai/chat/completions` 传入 `stream: true` 时，返回 `text/event-stream` 并输出统一 5 类事件：
1. `message_start`
2. `content_delta`
3. `usage`（附带精确 `input_cost` / `output_cost` / `total_cost` / `currency`）
4. `message_complete`
5. `error`（上游流式中断时发送结构化错误事件）

在 `try / except / finally` 生命周期中，即使客户端主动断连（`CANCELLED`）或流式中断（`FAILED`），仍强制估算已输出 Token、计算费用、写入 `ai_model_call_logs` 并释放并发配额槽位。

---

## 8. 集团 IAM 零信任集成与 PG16 `eaop_ai` 数据库

- **复用 `shared/iam_sdk`**：支持内网服务密钥模式（`IAMVerifier` + Redis 实时吊销）与边缘网关模式（`JWKSClient` RS256 验签 + RFC 7519 15 秒 `iat` 时钟偏移容忍 + 并发单飞 `/api/v1/auth/me` 会话校验）。
- **租户隔离防伪造**：租户身份严格源自已验签 JWT；若请求头 `X-Tenant-Id` 与 JWT 不符，直接拒绝 `403 FORBIDDEN`；集团总部监管视角（`GROUP_HQ_SUPERVISORY_VIEW`）强制只读；普通业务用户可调用授权模型但禁止管理供应商/密钥/配额。
- **独立逻辑库 `eaop_ai`**：[`migrations/versions/0001_init_model_gateway.py`](../../ai/model-gateway/migrations/versions/0001_init_model_gateway.py) 创建全部 8 张核心表；在 PostgreSQL 16 下自动为全部 8 张表开启 `ENABLE/FORCE ROW LEVEL SECURITY`（绑定 `app.current_tenant_id`，非超管角色 `eaop_ai_app` `NOBYPASSRLS`），并为 `ai_model_call_logs` 与 `ai_key_access_audits` 安装 `BEFORE UPDATE OR DELETE` Append-Only 不可篡改触发器。

---

## 9. EAOP Console AI 智能平台前端集成（`apps/eaop-console/`）

复用 M2 既有深空蓝科技感 Design System 与统一认证状态，未新建第二套前端项目：
- 统一 API 客户端 [`src/api/client.ts`](../../apps/eaop-console/src/api/client.ts) 新增 `aiGatewayClient`，复用同一 Single-Flight 令牌刷新机制；类型与接口封装位于 [`src/types/aiGateway.ts`](../../apps/eaop-console/src/types/aiGateway.ts) 与 [`src/api/aiGateway.ts`](../../apps/eaop-console/src/api/aiGateway.ts)。
- 在 [`AiPlatformView.vue`](../../apps/eaop-console/src/views/ai-platform/AiPlatformView.vue) 下拆分为 9 个高内聚子组件：供应商管理、模型注册中心（含价格版本 Drawer）、模型路由策略、API Key 保险库（含主密钥轮换与审计）、Token 与多币种成本分析（ECharts 双轴趋势 + 独立币种卡片）、模型健康监控（熔断器状态）、只读调用日志分页表、租户配额管理、以及在线同步 JSON / 5 事件 SSE 调测台。
- 顶部健康状态与集团运营驾驶舱（`DashboardView.vue`）自动探测 `/ai-api/health/ready`：网关在线时展示真实调用量、Token、分币种成本与趋势图；网关离线时诚实回退为空态/未连接状态，严禁注入模拟数据。
