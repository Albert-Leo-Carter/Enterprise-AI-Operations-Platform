# EAOP QSR-W3 实施方案与代码整改记录

- **工作包**：EAOP QSR-W3 — ReconcileX 业务安全、并发与后台任务专项整改
- **基线分支**：`integration/qsr-phase35@69a120b`（含 W1 代码基线 `1e27cef` 与 C3 PG16 可靠性基线 `c6350de`）
- **专属分支**：`fix/qsr-w3-reconcilex`
- **日期**：2026-12-29
- **架构边界确认**：仅修改 `apps/reconcilex/` 与本模块专属审计文档；零改动 `platform/iam/`、`apps/iam-admin/`、`apps/eaop-console/`、`ai/`、`shared/`、`.github/`、`infrastructure/`；未修改已发布 Alembic 历史迁移链（当前 head 保持 `0005_add_iam_identity_mapping`）；未修改 `AUTH_MODE=hybrid` 兼容性与 `CON-02` Cookie 认证架构。

---

## 1. 架构对齐与共享契约复用

### 1.1 复用集团共享 `shared/platform_core`
新增 [platform_bridge.py](file:///E:/Enterprise-AI-Operations-Platform/apps/reconcilex/backend/app/core/platform_bridge.py)，对齐现有 [iam_bridge.py](file:///E:/Enterprise-AI-Operations-Platform/apps/reconcilex/backend/app/core/iam_bridge.py) 的双路径解析策略（Monorepo/CI 下加载 `<repo>/shared/platform_core`，容器部署下优先加载 `/app/vendor/platform_core`）：
- SSRF 与出站主机校验统一复用 `eaop_platform_core.ssrf`（`validate_endpoint_url`、`validate_sftp_host`、`SSRFBlockedError`）。
- PII 与凭据脱敏统一复用 `eaop_platform_core.redaction`（`mask_pii_dict`、`redact_sensitive_text`、`sanitize_url_no_userinfo`）。
- 导出 `USING_SHARED_PLATFORM_CORE = True` 供自动化门禁断言验证，避免在 ReconcileX 内重复建设基础安全原语。

### 1.2 保留独立业务边界与 Model Gateway 演进边界说明
- ReconcileX 保持独立业务应用边界，不重复建设集团 IAM 或集团大模型网关。
- 本次 W3 严格聚焦 `RX2-03` / `RX2-05` 出站脱敏与防注入护栏，未重写 ReconcileX 现有 `app/ai/llm_gateway.py` 架构；长期演进中将由后续版本统一对接集团 `ai/model-gateway/`（见 [EAOP-QSR-W3-INTEGRATION-HANDOFF.md](file:///E:/Enterprise-AI-Operations-Platform/docs/audit/EAOP-QSR-W3-INTEGRATION-HANDOFF.md)）。
- 本次整改**零数据库表结构变更**：复用既有 `task_checkpoints`（`celery_task_id`、`last_heartbeat_at`、`stage`、`stage_status`、`retry_count`、`checkpoint_payload`）及既有 `version` 乐观锁与唯一约束，无需新增 Alembic 迁移。

---

## 2. 按任务包与缺陷编号的整改明细

### 2.1 W3-02：认证、网络与文件接入安全（`RX-01`、`RX-02`、`RX-03`、`RX-04`、`RX-05`、`RX-06`、`RX-07`）

| 缺陷编号 | 涉及文件 | 根因摘要 | 整改实现 |
| :--- | :--- | :--- | :--- |
| **RX-01** | `app/core/config.py`<br>`app/core/iam_bridge.py`<br>`app/api/deps.py`<br>`app/api/v1/auth.py` | 1. 非法 `AUTH_MODE` 未在启动期与运行期 fail-closed；<br>2. IAM JIT 邮箱兜底可能覆盖既有 `iam_user_id` 绑定；<br>3. 已禁用本地用户可能被 IAM 登录重新激活；<br>4. 并发首次登录缺少幂等写入；<br>5. 登出后 IAM RS256 Token 的 `jti` 未立即吊销校验。 | 1. 强制白名单 `VALID_AUTH_MODES = {"local", "hybrid", "iam"}`，在 Pydantic `@field_validator`、`validate_runtime_security()` 及 `deps.py` / `auth.py` 全链路 fail-closed；非开发环境 `hybrid`/`iam` 强制要求 `EAOP_IAM_BASE_URL`；<br>2. 邮箱兜底仅在 `by_email.iam_user_id is None` 时绑定，不同 `iam_user_id` 碰撞直接 `401` 拒绝；<br>3. 严格检查 `user.is_active`，禁止自动复活禁用账号；<br>4. 使用方言级 `INSERT ... ON CONFLICT DO NOTHING` + 回查确保并发首次登录幂等；<br>5. IAM RS256 验签后立即校验 `is_token_revoked(claims.jti)`，并向 `IAMVerifier` 透传非开发环境 `fail_closed_on_redis_error`。 |
| **RX-02** | `app/core/platform_bridge.py`<br>`app/engines/connectors/security.py`<br>`app/engines/connectors/transports.py` | SFTP 仅做字面主机检查缺少 DNS 解析后私网/回环/元数据/IPv4-mapped IPv6 拦截；SSH Host Key 在认证之后才核验导致凭据先发往中间人；下载未流式限流。 | 1. `validate_connector_http_url` 与 `validate_sftp_host`（含 `*_with_ips`）统一委托 `eaop_platform_core.ssrf` 进行 DNS 解析与内网/元数据阻断；<br>2. `ParamikoSftpTransport._connect()` 固定连接已校验解析 IP，先执行 `transport.start_client()`，在**发送任何密码或私钥认证之前**调用 `get_remote_server_key()` + `hmac.compare_digest` 校验 `host_key_fingerprint_sha256`（非开发环境未配置指纹直接 `422 SFTP_HOST_KEY_REQUIRED_422`）；<br>3. SFTP 下载按 64 KiB 分块流式读取并受 `MAX_UPLOAD_BYTES` 硬上限保护。 |
| **RX-03** | `nginx/nginx.conf`<br>`docker-compose.yml`<br>`app/core/security.py`<br>`app/services/auth_service.py` | Nginx 使用 `$proxy_add_x_forwarded_for` 且 Uvicorn 使用 `--forwarded-allow-ips '*'`，允许客户端伪造 `X-Forwarded-For` 绕过按 IP 限流。 | 1. Nginx 改为 `proxy_set_header X-Forwarded-For $remote_addr;` 丢弃不可信链；<br>2. `docker-compose.yml` 将 `--forwarded-allow-ips` 收敛为 `${TRUSTED_PROXY_IPS:-172.16.0.0/12,10.0.0.0/8,127.0.0.1}`；<br>3. 新增与来源 IP 无关的账号级滑动窗口限流 `account_login_rate_limiter`（15 次 / 300 秒），即使攻击者跨多 IP 轮换仍触发 `429 RATE_LIMIT_429`。 |
| **RX-04** | `app/api/v1/auth.py`<br>`app/services/auth_service.py`<br>`app/core/security.py` | 1. `GET /auth/me` 对 IAM 影子用户查本地 `user_roles` 导致返回空权限列表；<br>2. `verify_password` 遇到 `!IAM_MANAGED_NO_LOCAL_PASSWORD!` 哨兵值抛出 `InvalidHashError` 引发 500 与账号枚举；<br>3. `AUTH_MODE=iam` 未禁用本地密码登录接口。 | 1. `GET /auth/me` 透传 `override_roles=ctx.roles` 与 `override_permissions=ctx.permissions`；<br>2. `verify_password()` 捕获 `(Argon2Error, ValueError, TypeError)` 并执行等时假 Argon2id 校验后返回 `False`，返回标准 `401`；<br>3. `POST /auth/login` 在 `AUTH_MODE=iam` 时直接返回 `403 LOCAL_LOGIN_DISABLED_403`。 |
| **RX-05** | `app/engines/standardizer/pipeline.py` | JSON 导入默认由 Pandas 按 IEEE-754 `float64` 解析大额/高精度数值导致金额精度丢失。 | 改为 `json.loads(..., parse_float=str, parse_int=str)` + `pd.DataFrame(parsed, dtype=object)`，全链路保留精确字符串进入 `Decimal` Banker's Rounding。 |
| **RX-06** | `app/engines/connectors/transports.py` | HTTP API 连接器直接 `resp.read()` / `resp.json()` 无响应体上限且默认跟随重定向，存在 OOM 与重定向 SSRF 风险。 | 显式设置 `follow_redirects=False, trust_env=False`，检查 `Content-Length` 并通过 `resp.iter_bytes()` 流式累计，超过 `MAX_UPLOAD_BYTES` 立即中止并抛出 `413 FILE_TOO_LARGE_413`，JSON 解析同样使用 `parse_float=str, parse_int=str`。 |
| **RX-07** | `app/core/config.py`<br>`app/main.py`<br>`app/core/security.py` | CORS 允许源硬编码且非开发环境缺少 `*` 禁令；`check_redis_health()` 每次创建连接未在 `finally` 关闭导致 FD/Socket 泄漏。 | 新增可配置 `CORS_ALLOW_ORIGINS`（非开发环境禁止 `*`）；`check_redis_health()` 在 `finally:` 显式调用 `client.close()`。 |

### 2.2 W3-03：Celery 多租户 PG16 FORCE RLS 与 Beat 租户故障隔离（`RX2-04`）

| 涉及文件 | 整改实现 |
| :--- | :--- |
| `app/core/tenant.py` | 新增 `require_valid_tenant_id()`、`clear_session_rls_context()`、`apply_for_update_if_supported()` 以及 Fail-Closed `tenant_sync_session()`：强制校验 UUID 格式、核验 `Tenant.status == "ACTIVE"`（无效/停用租户抛出 `PermissionError`）、绑定事务级 PG16 RLS `app.current_tenant_id`，并在 `finally:` 回滚未提交状态、清理 RLS 上下文与重置 `ContextVar`。 |
| `app/db/session.py` | 为 `sync_engine` 与 `async_engine` 注册 SQLAlchemy `"checkin"` 池归还钩子 `_register_pg_pool_rls_hygiene`（重置 `app.current_tenant_id` 为空，并显式 `commit()` 确保 `psycopg3` 连接返回 `IDLE` 状态而非 `INTRANS`，兼容 `pool_pre_ping=True`），同时配置 `pool_recycle=1800`。 |
| `app/tasks/{ingest,recon,ai,connector,recovery}_tasks.py`<br>`app/services/{connector,archive}_service.py` | 1. 全部 Worker 任务统一经由 `tenant_sync_session()` 执行，并为带 `autoretry_for=(OSError, ...)` 的任务显式添加 `dont_autoretry_for=(PermissionError,)`，防止非活跃租户触发无意义重试；<br>2. 全部 4 个 Celery Beat 跨租户调度循环（`recover_stalled_tasks`、`expire_overdue_carryovers_task`、`dispatch_due_connectors_sync`、`run_scheduled_cold_archive_all_tenants`）均实施按租户独立 `try/except` 隔离与脱敏异常日志，单租户失败不影响后续租户。 |

### 2.3 W3-04：长任务心跳租约、Watchdog 误杀防护与防脑裂 Fencing（`RX2-01`）

| 涉及文件 | 整改实现 |
| :--- | :--- |
| `app/core/security.py` | 升级分布式锁实现：新增 `DistributedLockLease`（支持原子 Lua 续租 `_RENEW_LOCK_LUA`、所有权检测 `is_owned()`、单调递增 `fencing_token`、原子 Lua 安全释放 `_RELEASE_LOCK_LUA`）与 `is_distributed_lock_active()`；新增 `acquire_distributed_lock_lease()`，同时保留 `acquire_distributed_lock()` 返回 `bool` 的 100% 向后兼容契约。 |
| `app/services/task_heartbeat.py` | 新增 `TaskLeaseHeartbeat` 与 `TaskOwnershipLostError`：同步续租 Redis 分布式锁 TTL 与 `TaskCheckpoint.last_heartbeat_at`（PG16 上在阻塞 DuckDB/COPY 阶段启用独立短事务守护线程续租 + 分片/阶段内联心跳），在落盘终态前强制调用 `verify_ownership_or_raise()` 阻止旧/失联 Worker 覆盖已恢复任务。 |
| `app/services/standardization_runner.py`<br>`app/services/recon_service.py`<br>`app/engines/standardizer/pipeline.py` | 接入 `acquire_distributed_lock_lease` + `TaskLeaseHeartbeat`（`standardize_file` 每 2,000 行回调进度心跳），终态切换使用所有权校验 + 原子 `RUNNING -> COMPLETED` CAS。 |
| `app/tasks/recovery_tasks.py` | `recover_stalled_tasks` 在重置任务前先检查 `is_distributed_lock_active(lock_key)` 与 `owner_token`：持有活跃租约的健康长任务（即使超过 120s）直接跳过并计入 `active_long_running_skipped`；真正失联任务区分 `CRASHED_LOCK_LOST`（先提交状态重置再投递 Celery）与 `CRASHED_LOCK_LOST_EXHAUSTED`（达到 `max_retries` 时转终态 `FAILED`/`EXHAUSTED` 并写入 `AuditLog`，消除无限重启活锁）。 |

### 2.4 W3-05：高并发与业务幂等加固（`RX2-02`、`RX2-06`）

| 涉及文件 | 整改实现 |
| :--- | :--- |
| `app/services/batch_ops_service.py` | `reverify_batch_resolution_sync`/`_async`、`compute_job_clusters`、`run_cluster_ai_sync` 全部加固 Redis 分布式锁 + PG16 `SELECT ... FOR UPDATE` + 原子版本 CAS + `CLOSED_VERIFIED` 跳过保护；`run_cluster_ai_sync` 增加基于 `trace_id`（`langgraph_thread_id`）的重投去重，防止并发/重投重复调用 LLM 与重复落库。 |
| `app/services/exception_service.py`<br>`app/services/carryover_service.py`<br>`app/services/import_service.py`<br>`app/services/recon_service.py` | `run_ai_analysis_sync` 增加 `FOR UPDATE` 与 `trace_id` 重投去重；`carryover_service` 查询增加 `FOR UPDATE` 行锁；`import_service` 与 `recon_service` 对并发相同 `Idempotency-Key` 写入的 `IntegrityError` 增加幂等回查恢复。 |
| `frontend/src/api/{client,dataCenter,reconciliation,connectors}.ts` | 新增 `getOrCreateScopedIdempotencyKey` / `clearScopedIdempotencyKey` 作用域幂等键缓存，网络重试/双击复用同一 `Idempotency-Key` 直至成功释放，未改动认证方案与页面 UI 架构。 |

### 2.5 W3-06：AI 出站脱敏 Fail-Closed 与安全护栏（`RX2-03`、`RX2-05`）

| 涉及文件 | 整改实现 |
| :--- | :--- |
| `app/ai/pii.py` | 委托 `eaop_platform_core.redaction` 并叠加 ReconcileX 领域敏感字段（中英文姓名/收货人/买家/手机/身份证/银行卡/地址/数据库 DSN/私钥/API Key/JWT），同时保持规范 RFC-4122 UUID 完整性避免 `record_id` 随机数字段触发手机正则误杀；新增 Fail-Closed 出站扫描门禁 `assert_no_sensitive_egress()`。 |
| `app/ai/llm_gateway.py` | `OpenAICompatibleProvider.diagnose()` 在发起 `httpx.post(..., follow_redirects=False)` 之前强制执行 `mask_pii_dict()` + `assert_no_sensitive_egress()`，脱敏失败立即中止并返回 `AI_PII_REDACTION_FAILED_500`（零外发 HTTP）；采用 `<UNTRUSTED_EVIDENCE_JSON>` 数据边界防提示注入；所有异常日志脱敏 API Key 与 PII。 |
| `app/ai/guardrails.py`<br>`app/tasks/ai_tasks.py` | 低置信度降级（`< 0.65`）改为调用 `evaluate_approval_requirements()` 核算 `diff_abs`，确保超 50,000 元高风险异常绝不绕过 L2 双人审批；`analyze_exception_task` 与 `analyze_cluster_task` 将 `httpx.HTTPError` 纳入自动重试集合。 |
