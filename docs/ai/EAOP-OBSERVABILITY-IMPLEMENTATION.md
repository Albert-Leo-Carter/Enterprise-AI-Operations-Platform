# EAOP Phase 3 M7 — 集团统一 AI Observability 引擎实现说明

- **文档编号**：`EAOP-OBSERVABILITY-IMPLEMENTATION`
- **所属里程碑**：Phase 3 M7（后端全栈）
- **专属分支**：`feature/ai-observability`（基于 `origin/develop@4606ce7`）
- **服务路径与端口**：`ai/observability/`（`127.0.0.1:8099`，`eaop-observability-api`）
- **前端对接边界**：本分支仅交付 M7 后端全栈服务、数据库迁移与 CI 门禁；`apps/eaop-console/` 驾驶舱与运营分析中心前端图表对接明确留作 **M7-UI 收口**，避免与并行 M6-UI 冲突。

---

## 一、架构定位与模块边界

`ai/observability/` 位于 EAOP 第二层集团共享 AI 技术平台，负责对 M3（Model Gateway）、M4（Agent Engine）、M5（Multi-Agent Orchestration）及 M6（Knowledge Base / RAG / Memory / Tool Registry）执行统一观测聚合，严格遵循以下边界与安全红线：

1. **零侵入并行开发**：不修改 `apps/eaop-console/`、`README.md`、`ai/{model-gateway,agent-engine,orchestration,rag-engine,knowledge-base,memory,tool-registry}/`、`shared/`、`platform/`、`infrastructure/`、`apps/reconcilex/`、`apps/iam-admin/`。
2. **原生复用 `v3.5.0-qsr` 公共底座**：
   - `shared/platform_core`：`rls`（`Session.after_begin` + `apply_async_rls_context`）、`health`（`evaluate_readiness_checks`）、`redaction`（`mask_pii_dict`、`redact_sensitive_text`、`sanitize_url_no_userinfo`）、`ssrf`（`validate_endpoint_url`）。
   - `shared/iam_sdk`：RS256 JWKS 验签、`IAMVerifier` / 实时 `/api/v1/auth/me` 校验、严格阻断 `X-Tenant-Id` 伪造。
3. **非 root 容器镜像**：`ai/observability/Dockerfile` 基于 `python:3.12-slim-bookworm`，以 `appuser`（UID/GID `10001`）运行，打包 `shared/iam_sdk` 与 `shared/platform_core`，暴露 `8099` 并内置 `/health/live` 健康探针。

---

## 二、数据库与 Redis 隔离设计

### 2.1 PostgreSQL 16（复用 `eaop_ai` 逻辑库）

- **角色分离**：复用非超管 `NOBYPASSRLS` 角色 `eaop_ai_owner`（迁移）与 `eaop_ai_app`（运行期）。
- **独立 Alembic 版本表**：`alembic_version_obs`（首版迁移 `0001_init_observability`），与 M3（`alembic_version`）、M4（`alembic_version_agent`）、M5（`alembic_version_orch`）、M6（`alembic_version_rag_memory`）五链同库共存，零改动历史迁移。
- **表清单与安全策略（7 张表全部开启 `FORCE ROW LEVEL SECURITY`）**：

| 表名 | 用途 | FORCE RLS | Append-Only 触发器 |
| --- | --- | :---: | :---: |
| `ai_obs_trace_spans` | 跨 M3/M4/M5/M6 分布式 Trace Span 流水（脱敏属性） | 是 | **是** |
| `ai_obs_cost_ledger` | 多币种 `Decimal(18, 6)` Token/成本不可变总账流水 | 是 | **是** |
| `ai_obs_alert_rules` | 延迟 / 错误率 / 成本 / 幻觉率阈值告警规则 | 是 | 否（可启停更新） |
| `ai_obs_alert_events` | 不可变告警触发与处置审计事件流水 | 是 | **是** |
| `ai_obs_eval_datasets` | Golden Dataset 评测基准数据集（脱敏保存） | 是 | 否 |
| `ai_obs_eval_runs` | Eval Run 基准评测汇总记录 | 是 | 否 |
| `ai_obs_eval_case_results` | 单条 Golden Case 评测明细 | 是 | 否 |

- **总部跨子公司只读监管视角 vs 子公司严格租户隔离**：
  - `SELECT` 策略允许 `tenant_id = app.current_tenant_id` 或总部只读会话 `app.hq_supervisory_scope = 'true'`；
  - `INSERT` / `UPDATE` / `DELETE` 策略强制锁定 `tenant_id = app.current_tenant_id` 且 `app.hq_supervisory_scope <> 'true'`，同时应用层 RBAC 对 `GROUP_HQ_SUPERVISORY_VIEW` 硬拒绝一切写请求（HTTP `403`）；
  - `Session.after_begin` 监听器自动在每次事务开启后重施 `app.current_tenant_id` 与 `app.hq_supervisory_scope`，防止 `commit()` / `refresh()` 后 RLS 上下文丢失。

### 2.2 Redis 7（Fail-Closed）

- 统一键前缀 **`eaop:ai:obs:`**（非法前缀直接抛出 `ValueError`）；
- 用于告警冷却去重（`SET NX EX`）与实时滑动窗口计数器；
- 默认 **Fail-Closed**：未配置或不可达时返回 HTTP `503`（`EAOP_OBS_REDIS_UNAVAILABLE`），绝不静默降级。

---

## 三、核心 API 契约（`/api/v1/ai/observability/*`）

| 方法与路径 | 核心能力 | 权限码 |
| --- | --- | --- |
| `GET /api/v1/ai/observability/overview` | 集团/租户 P50/P95/P99 延迟、错误率、Token、多币种 `Decimal(18,6)` 成本、按 M3/M4/M5/M6 模块分布、告警与 Eval 汇总（支持 HQ 跨子公司只读与 `target_tenant_id` 下钻） | `ai:obs:read` |
| `GET /api/v1/ai/observability/cost-ledger` | 跨 M3/M4/M5/M6 多币种 `Decimal(18,6)`（`ROUND_HALF_EVEN`）Token 与成本总账聚合，支持 `export_format=csv` 脱敏导出 | `ai:obs:cost:read` |
| `POST /api/v1/ai/observability/traces/ingest` | 统一 Trace Span 与成本流水上报，自动脱敏 Prompt/Token/PII 并更新 Prometheus 指标与 Redis 计数器 | `ai:obs:trace:ingest` |
| `GET /api/v1/ai/observability/traces` | 按 `trace_id`、`source_module`、`status`、`model_code`、`min_latency_ms` 聚合查询调用链 | `ai:obs:trace:read` |
| `GET /api/v1/ai/observability/traces/{trace_id}` | 跨 M3/M4/M5/M6 统一调用链详情、端到端耗时/多币种成本汇总及 `eaop_ai` 同库源表只读关联计数 | `ai:obs:trace:read` |
| `POST /api/v1/ai/observability/alerts/rules`、`GET`、`PATCH /{rule_id}` | 延迟/错误率/成本/幻觉阈值告警规则 CRUD（Webhook URL 强制 SSRF 防护） | `ai:obs:alert:manage` / `read` |
| `POST /api/v1/ai/observability/alerts/evaluate`、`GET /alerts` | 实时阈值评估（Redis 冷却去重）与不可变告警审计流水查询 | `ai:obs:alert:manage` / `read` |
| `POST/GET /api/v1/ai/observability/evaluations/datasets` | Golden Dataset 评测基准集管理（用例自动脱敏） | `ai:obs:eval:manage` / `read` |
| `POST/GET /api/v1/ai/observability/evaluations`、`GET /{run_id}` | 执行确定性 Eval Run 评测（准确率、忠实度、幻觉率、P95 延迟、`Decimal(18,6)` 成本）并自动关联 Trace/Cost Ledger | `ai:obs:eval:manage` / `read` |
| `GET /health/live`、`GET /health/ready`、`GET /metrics` | 存活探针、PG16+Redis7 就绪探针（失败返回 `503`）、标准化 Prometheus 指标 `eaop_obs_*` | 内网探针 |
