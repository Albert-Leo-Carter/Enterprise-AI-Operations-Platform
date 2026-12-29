# EAOP QSR-W3 缺陷关闭矩阵（四维状态）

- **工作包**：EAOP QSR-W3（ReconcileX 业务安全、并发与后台任务专项整改）
- **分支**：`fix/qsr-w3-reconcilex`
- **更新日期**：2026-12-29
- **四维状态说明**：
  - **Code（代码状态）**：`FIXED` / `OPEN`
  - **Test（测试验证）**：`VERIFIED_LOCAL_AND_PG16` / `VERIFIED_LOCAL` / `NOT_TESTED`
  - **Branch（分支状态）**：`ON_W3_BRANCH`（已提交推送至 `fix/qsr-w3-reconcilex`，待合并 `integration/qsr-phase35`）
  - **Prod（生产部署状态）**：`NOT_DEPLOYED`（严格遵守现网红线，未变更生产容器）

---

## 1. 高危缺陷台账（7 项 High）

| 缺陷 ID | 严重级别 | 缺陷摘要 | 修复位置 | 验证证据（正向+负向） | Code | Test | Branch | Prod |
| :--- | :---: | :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| **RX-01** | High | IAM Hybrid 身份桥接缺陷：`AUTH_MODE` 非白名单不 fail-closed、邮箱碰撞覆盖 `iam_user_id`、自动复活禁用用户、并发首次登录竞态、IAM 登出后 JTI 不立即失效 | `app/core/config.py`<br>`app/core/iam_bridge.py`<br>`app/api/deps.py`<br>`app/api/v1/auth.py` | `test_rx01_auth_mode_invalid_fails_closed_at_startup`<br>`test_rx01_rx04_iam_hijack_resurrection_revocation_me_and_iam_only`<br>`test_rx01_iam_jit_concurrent_upsert_idempotent` | FIXED | VERIFIED_LOCAL | ON_W3_BRANCH | NOT_DEPLOYED |
| **RX-02** | High | SFTP/HTTP 连接器 SSRF 与中间人凭据泄露（Host Key 在认证后校验且未走集团 `platform_core` DNS 解析阻断） | `app/core/platform_bridge.py`<br>`app/engines/connectors/security.py`<br>`app/engines/connectors/transports.py` | `test_rx02_shared_platform_core_ssrf_and_sftp_validation`<br>`test_rx02_sftp_host_key_verified_before_credentials_and_required_in_prod` | FIXED | VERIFIED_LOCAL | ON_W3_BRANCH | NOT_DEPLOYED |
| **RX-03** | High | Nginx `$proxy_add_x_forwarded_for` 与 Uvicorn `--forwarded-allow-ips '*'` 允许伪造 IP 绕过登录限流 | `nginx/nginx.conf`<br>`docker-compose.yml`<br>`app/core/security.py`<br>`app/services/auth_service.py` | `test_rx03_proxy_hardening_and_ip_independent_account_lockout`<br>真实 `nginx -t` + `docker compose config -q` | FIXED | VERIFIED_LOCAL_AND_INFRA | ON_W3_BRANCH | NOT_DEPLOYED |
| **RX-04** | High | IAM 影子用户 `GET /auth/me` 权限为空；本地登录哨兵密码抛出 500 枚举风险；`AUTH_MODE=iam` 未禁用本地登录 | `app/api/v1/auth.py`<br>`app/services/auth_service.py`<br>`app/core/security.py` | `test_rx01_rx04_iam_hijack_resurrection_revocation_me_and_iam_only` | FIXED | VERIFIED_LOCAL | ON_W3_BRANCH | NOT_DEPLOYED |
| **RX2-01** | High | Watchdog 120s 硬超时误杀健康长任务、缺少分布式锁续租心跳、旧 Worker 脑裂覆盖终态及无限重试活锁 | `app/core/security.py`<br>`app/services/task_heartbeat.py`<br>`app/services/standardization_runner.py`<br>`app/services/recon_service.py`<br>`app/tasks/recovery_tasks.py` | `test_rx201_watchdog_lease_protection_recovery_exhaustion_and_fencing`<br>`test_redis7_w304_lock_lua_renew_fencing_and_stale_release`<br>双活 Celery Worker 实机 Watchdog 测试 | FIXED | VERIFIED_LOCAL_AND_PG16 | ON_W3_BRANCH | NOT_DEPLOYED |
| **RX2-02** | High | 批量复核、异常聚类、集群 AI、跨期滚存与重复提交在高并发/Celery 重投下产生重复写入与状态覆写 | `app/services/batch_ops_service.py`<br>`app/services/exception_service.py`<br>`app/services/carryover_service.py`<br>`app/services/import_service.py`<br>`app/services/recon_service.py` | `test_rx202_rx206_reverify_and_cluster_ai_redelivery_idempotency`<br>`test_pg16_redis7_w305_concurrent_lock_and_for_update_serialization`<br>双活 Celery Worker 并发双投实测 | FIXED | VERIFIED_LOCAL_AND_PG16 | ON_W3_BRANCH | NOT_DEPLOYED |
| **RX2-03** | High | 外部 LLM 归因调用缺少强制出站 PII/密钥脱敏与 Fail-Closed 拦截门禁 | `app/ai/pii.py`<br>`app/ai/llm_gateway.py` | `test_rx203_rx205_llm_egress_redacts_all_pii_fails_closed_and_high_risk_guardrail`<br>Browser E2E 异常 AI 归因零 PII 实测 | FIXED | VERIFIED_LOCAL_AND_E2E | ON_W3_BRANCH | NOT_DEPLOYED |

---

## 2. 关联中危缺陷与 W3-03 专项（6 项 Medium + 1 项专项）

| 编号 | 严重级别 | 缺陷/专项摘要 | 修复位置 | 验证证据 | Code | Test | Branch | Prod |
| :--- | :---: | :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| **RX-05** | Medium | JSON 导入采用 float64 导致大额/高精度金额精度丢失 | `app/engines/standardizer/pipeline.py` | `test_rx05_json_import_preserves_exact_decimal_precision` | FIXED | VERIFIED_LOCAL | ON_W3_BRANCH | NOT_DEPLOYED |
| **RX-06** | Medium | HTTP 连接器缺少流式响应大小上限与禁止重定向 | `app/engines/connectors/transports.py` | `test_rx06_http_connector_streaming_limit_and_no_redirects` | FIXED | VERIFIED_LOCAL | ON_W3_BRANCH | NOT_DEPLOYED |
| **RX-07** | Medium | CORS 源不可配置（非 dev 未禁 `*`）与 `check_redis_health()` Socket 泄漏 | `app/core/config.py`<br>`app/main.py`<br>`app/core/security.py` | `test_rx07_cors_wildcard_rejected_and_redis_health_closes_socket` | FIXED | VERIFIED_LOCAL | ON_W3_BRANCH | NOT_DEPLOYED |
| **RX2-04** | Medium | Celery Beat 跨租户循环单租户异常中断全盘扫描与日志敏感信息未脱敏 | `app/tasks/recovery_tasks.py`<br>`app/services/connector_service.py`<br>`app/services/archive_service.py` | `test_rx204_w303_celery_tenant_fail_closed_and_beat_isolation` | FIXED | VERIFIED_LOCAL | ON_W3_BRANCH | NOT_DEPLOYED |
| **RX2-05** | Medium | 低置信度护栏绕过高额 L2 双人审批阈值、缺少提示注入数据边界、AI 任务未对 `httpx.HTTPError` 自动重试 | `app/ai/guardrails.py`<br>`app/ai/llm_gateway.py`<br>`app/tasks/ai_tasks.py` | `test_rx203_rx205_llm_egress_redacts_all_pii_fails_closed_and_high_risk_guardrail` | FIXED | VERIFIED_LOCAL | ON_W3_BRANCH | NOT_DEPLOYED |
| **RX2-06** | Medium | 前端写操作重试/双击重新生成随机 `Idempotency-Key` 导致服务端幂等失效 | `frontend/src/api/client.ts`<br>`frontend/src/api/{dataCenter,reconciliation,connectors}.ts` | `test_rx202_rx206_reverify_and_cluster_ai_redelivery_idempotency` + `vue-tsc && vite build` | FIXED | VERIFIED_LOCAL | ON_W3_BRANCH | NOT_DEPLOYED |
| **W3-03** |专项 | 全部 Celery Worker 与 Beat 任务的 PG16 FORCE RLS 绑定、连接池归还清理（防 `INTRANS`）及非活跃租户 Fail-Closed | `app/core/tenant.py`<br>`app/db/session.py`<br>`app/tasks/*.py` | `test_pg16_w303_celery_tenant_sync_session_rls_and_pool_hygiene`<br>双活 Celery Worker + PG16 `reconcilex_app` 实测 | FIXED | VERIFIED_LOCAL_AND_PG16 | ON_W3_BRANCH | NOT_DEPLOYED |

---

## 3. 明确不在 W3 范围内且保持原状的事项

- `CON-02`（HttpOnly Cookie 认证改造）：按集团总控指令暂不迁移，保持原认证方式。
- 集团公共组件（`platform/iam/`、`shared/iam_sdk/`、`shared/platform_core/`、`ai/model-gateway/`、`ai/agent-engine/`、`apps/iam-admin/`、`apps/eaop-console/`）：零修改。
- 生产环境部署与真实商业大模型联调：维持 `NOT_DEPLOYED` / `NOT_TESTED`，等待集团统一集成与发布窗口。
