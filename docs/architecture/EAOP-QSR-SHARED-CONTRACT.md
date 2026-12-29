# EAOP 集团公共能力与 SDK 接口契约（QSR W1）

> **编制日期**：2026-12-29｜**唯一维护责任方**：W1（Shared SDK & CI 治理窗口）｜**适用范围**：IAM、ReconcileX、Model Gateway (M3)、Agent Engine (M4) 及未来 Multi-Agent / RAG / 数据平台。

---

## 一、`shared/iam_sdk`（包名 `eaop_iam_sdk`）W1 加固契约

所有改动 **100% 向后兼容**既有调用方，新增可选参数均带安全默认值：

| 组件 | 新增/加固能力 | 签名与默认行为 | 解决的风险 |
|---|---|---|---|
| `eaop_iam_sdk.jwks.JWKSClient` | 未知 `kid` 刷新冷却 + 异步单飞锁 | `__init__(..., refresh_cooldown_seconds: float = 15.0)`；首次拉取与过期刷新不受限，有效期内重复未知 `kid` 15s 内不再回源 IAM DB | 封堵 `IAM-07` 未知 `kid` 1:1 回源放大攻击 |
| `eaop_iam_sdk.client.IAMVerifier` | 有界 LRU-TTL AuthZ 缓存 | `__init__(..., authz_cache_maxsize: int = 4096)`；超限时先清过期条目再按 LRU 淘汰 | 封堵 `IAM-07` `_authz_cache` 无限增长内存泄漏 |
| `eaop_iam_sdk.client.IAMVerifier` | Redis 吊销库 Fail-Closed 开关 | `__init__(..., fail_closed_on_redis_error: bool = False)`；生产开启 `True` 后，已配 `REDIS_URL` 且 Redis 不可达时抛出 `IAMVerificationError(code="REVOCATION_STORE_UNAVAILABLE_503")` | 封堵 `IAM-05` Redis 抖动期间静默放行已吊销 Token |

---

## 二、`shared/platform_core`（包名 `eaop_platform_core`）新增公共安全底座

零第三方强依赖（`rls.py` 惰性导入 `sqlalchemy`），供 W2–W5 直接复用，禁止各业务模块再自行实现同类逻辑：

### 2.1 SSRF 防护：`eaop_platform_core.ssrf`
- `validate_endpoint_url(url, *, allowed_hosts=(), allow_mock=False, resolve_dns=True, resolver=None) -> tuple[str, tuple[str, ...]]`
- `validate_sftp_host(host, port=22, *, allowed_hosts=(), resolve_dns=True, resolver=None) -> tuple[str, tuple[str, ...]]`
- 强制能力：主机名小写并去尾随点、封禁 `localhost`/`metadata.google.internal`/`169.254.169.254`/`100.100.100.200`/`fd00:ec2::254`、封禁字面及 DNS 解析出的私有/回环/链路本地/多播/未指定/保留 IP（含 IPv4-mapped IPv6 如 `::ffff:127.0.0.1`）、支持显式白名单。
- **迁移指引**：W3（ReconcileX SFTP/HTTP 连接器）与 W4（M3 `security/ssrf.py`、M4 `core/security.py`）只需在原有校验函数内部委托调用此模块，并保留原函数签名与业务异常包装。

### 2.2 PG16 FORCE RLS：`eaop_platform_core.rls`
- `register_after_begin_rls_listener(session_cls, *, setting_name="app.current_tenant_id")`（幂等注册 `Session.after_begin`）
- `await apply_async_rls_context(session, tenant_id)` / `apply_sync_rls_context(session_or_conn, tenant_id)`
- **迁移指引**：W2（`sync_reconcilex.py`）在每租户事务内直接调用 `apply_sync_rls_context(rx_tx, tid)`；各服务原 `app.core.rls` 可逐步薄封装委托。

### 2.3 PII 与凭据脱敏：`eaop_platform_core.redaction`
- `mask_pii_dict(obj)`：递归脱敏中英文敏感键（`password`/`token`/`phone`/`手机号`/`身份证`/`银行卡`等）及字符串中的密钥/JWT/手机号/身份证/银行卡/邮箱/URL 口令。
- `redact_sensitive_text(text)` / `sanitize_url_no_userinfo(raw_url)`。
- **迁移指引**：W3 在 `OpenAICompatibleProvider.diagnose()` 序列化 `context` 前强制调用 `mask_pii_dict(context)`（修复 `RX2-03`）。

### 2.4 就绪探针评估：`eaop_platform_core.health`
- `evaluate_readiness_checks(*, service_name, db_check, redis_check, redis_required, extra_fields=None, extra_checks=None) -> tuple[int, dict[str, Any]]`
- 明确修复 `C2R-01`：`redis_required=False` 时 `redis_ok=True`（仍保留 `checks.redis` 诊断信息但不阻断就绪 200）。

---

## 三、Redis 协调器与限流器统一接口契约（C1 + C2R 融合）

适用于 `ai/agent-engine/app/runtime/coordinator.py` 与 `ai/model-gateway/app/routing/rate_limiter.py`：
1. `await reset_connection(expected_client=None)`：仅当 `expected_client is None or self._redis is expected_client` 时关闭并置空连接池（防并发误杀新连接池）；保留 `reset_redis_connection` 兼容别名。
2. `await probe_health(*, timeout_seconds=2.0) -> tuple[str, str | None]`：供 `/health/ready` 调用，有界超时，绝不泄露凭据。
3. `await check_health(*, timeout_seconds=2.0) -> dict[str, Any]`：供 C1 运维脚本与单测调用，内部复用 `probe_health` 并保留 1 次瞬断重连语义。

---

## 四、测试与 CI Fail-Closed 环境变量契约

- `EAOP_REQUIRE_LIVE_PG16=1`：所有 PG16 实时测试文件在检测到该变量为 `1` 而对应连接串缺失时，**必须调用 `pytest.fail(...)`**，严禁 `pytest.skip(...)`。
- `AI_PG16_TEST_OWNER_URL`：仅限 CI 隔离容器中的 `T-01` 一次性探针表负向对照测试使用，严禁注入任何运行态业务容器。
