# EAOP ReconcileX 统一接入集团 M3 Model Gateway 验收记录

- **分支**：`feature/reconcilex-m3-gateway`（基于 `origin/develop` `237cddc`）
- **改造目标**：消除 ReconcileX 独立维护 `.env` 厂商 `LLM_API_KEY` 的孤岛，实现「仅在 EAOP Console AI 智能平台填一次 Key，全集团所有应用（含 ReconcileX）即填即用」。
- **验收状态**：**PASS（0 失败）**

---

## 1. 核心改造清单

| 模块 / 文件 | 改造摘要 |
|---|---|
| `apps/reconcilex/backend/app/core/config.py` | 新增 `MODEL_GATEWAY_URL`、`MODEL_GATEWAY_ALLOWED_HOSTS`（默认含 `127.0.0.1,eaop-modelgate-proxy,eaop-ai-api,eaop-model-gateway,eaop-ai-gateway`）、`MODEL_GATEWAY_DEFAULT_MODEL`、`MODEL_GATEWAY_TIMEOUT_SECONDS`、`OUTBOUND_SSRF_RESOLVE_DNS` 及 `model_gateway_allowed_hosts` 属性。 |
| `apps/reconcilex/backend/app/ai/llm_gateway.py` | 新增 `EAOPModelGatewayProvider`（`LLM_PROVIDER=eaop_gateway`），直连集团 M3 `/api/v1/ai/chat/completions` 契约且不要求单独配置 `LLM_API_KEY`；向后完全兼容 `mock` 与 `openai_compatible`。 |
| `apps/reconcilex/backend/app/ai/state.py` & `app/ai/graph.py` | 支持 `bearer_token` / `trace_id` 内存态透传至 `get_llm_provider`；在单笔归因（`diagnose_and_propose`）与聚类归因（`run_cluster_attribution`）外呼 M3 前主动提交并释放只读 DB 事务，确保无未提交事务/行锁跨越网络外呼；将 `provider_source` 与 `fallback_reason` 记录到 `guardrail_report`。 |
| `apps/reconcilex/backend/app/api/v1/exceptions.py`、`app/services/exception_service.py`、`app/services/batch_ops_service.py` | 在单笔与聚类 AI 归因路由提取当前请求 Bearer Token（仅内存态透传，严禁落库、写入 `AuditLog` 或作为 Celery 明文参数）；异步 Celery 队列仅传递 `(tenant_id, resource_id, trace_id)`。 |
| `infrastructure/docker/ga-release/docker-compose.ga-apps.yml` & `.env.ga.example` | 为 `reconcilex-api` 及关联 worker 默认配置 `LLM_PROVIDER=eaop_gateway`、`MODEL_GATEWAY_URL=http://eaop-modelgate-proxy:8112`（支持按需指向 `http://eaop-model-gateway:8095` 或 `http://eaop-ai-api:8095`）与白名单配置。 |

---

## 2. W3 安全红线与优雅降级核查

1. **零 PII 泄漏（Fail-Closed）**：外呼 M3 前强制执行 `mask_pii_dict()` + `assert_no_sensitive_egress()`；若脱敏异常立即阻断并抛出 `AI_PII_REDACTION_FAILED_500`，外呼次数为 0。
2. **SSRF 与 HTTP 客户端加固**：外呼前经 `shared_validate_endpoint_url()` 校验主机白名单与 DNS 解析（违规抛 `AI_GATEWAY_SSRF_BLOCKED_422`）；客户端强制使用 `httpx.Client(trust_env=False, follow_redirects=False)`。
3. **无未提交事务跨越外呼**：单笔归因与聚类归因均在调用 `llm.diagnose()` 前释放只读事务，外呼返回后重新绑定 PG16 RLS 上下文再落库。
4. **身份透传与零凭据落盘**：交互式请求透传 `Authorization: Bearer <IAM RS256 Token>`、`X-Trace-Id` 与 `X-EAOP-App-Id: reconcilex`；异常/降级日志严格脱敏 Bearer Token，且绝不写入 `ai_analysis_runs`、`audit_logs` 或 Celery 参数。
5. **优雅降级**：当 M3 未配置模型 Key / 返回 503 / 网络不可达 / 超时 / 未配置网关地址，或无态后台任务未携带上游 Token 时，自动无缝降级至 `MockDeterministicProvider`，并在 `model_name`、`root_cause_summary`、`guardrail_report` 及告警日志中清晰标注降级来源（`fallback_reason`）。

---

## 3. 测试与校验结果

- **专项单测**：`apps/reconcilex/backend/tests/test_m3_model_gateway.py`
  - `pytest tests/test_m3_model_gateway.py -v`：**6 passed, 0 failed**
  - 覆盖：正常 M3 归因 + PII 脱敏 + 请求头透传 + `httpx` 安全参数、SSRF/PII Fail-Closed 阻断、M3 503/离线/无 Token/无 URL 无缝降级与日志零 Token 泄漏、`mock`/`openai_compatible`/`eaop_gateway` 工厂向后兼容、外呼前无未提交 DB 事务、端到端路由透传与零 DB/AuditLog/Celery 落盘。
- **后端全量回归**：`apps/reconcilex/backend` 执行 `pytest -q`
  - 结果：**102 passed, 9 skipped (live PG16 RLS), 0 failed**（耗时 38.49s）
- **GA 编排 YAML 语法校验**：`infrastructure/docker/ga-release/*.yml`
  - `docker-compose.ga-apps.yml` & `docker-compose.ga-core.yml` 均通过 `yaml.safe_load` 校验（0 错误）。
