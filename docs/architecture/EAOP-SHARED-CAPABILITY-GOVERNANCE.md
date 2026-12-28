# EAOP 集团级公共能力治理方案（QSR-06）

> **编制日期**：2026-12-29｜**治理原则**：**统一安全规范与契约、优先复用 `shared/iam_sdk`、禁止重复造轮子、禁止盲目大范围搬迁既有代码**。所有抽离必须保持向后兼容，先在 QSR 整改中落地高危公共安全能力，再按波次平滑收口。

---

## 一、全集团 13 类公共能力重复实现盘点

基于对 `platform/iam`、`apps/reconcilex/backend`、`ai/model-gateway`、`ai/agent-engine`、`shared/iam_sdk` 的源码扫描，重复建设现状如下：

| # | 公共能力 | 现有分散实现位置 | 重复与漂移问题 | 治理策略（QSR 阶段） |
|---:|---|---|---|---|
| 1 | **IAM 鉴权** | `iam/api/deps.py`、`reconcilex/core/iam_bridge.py`、`model-gateway/core/iam_auth.py`、`agent-engine/core/iam_auth.py` | 三业务服务各写一套 Profile 缓存与角色映射；M3/M4 `_profile_cache` 均无界增长；M4 未知角色默认赋权过宽 | **收敛至 `shared/iam_sdk`**（提供有界 `TTLCache`、统一角色/权限校验与 fail-closed 开关） |
| 2 | **RS256 & JWKS 验签** | 已集中于 `shared/iam_sdk/eaop_iam_sdk/jwks.py` | 复用良好，但未知 `kid` 无节流回源放大击穿 IAM DB | **原地加固 `shared/iam_sdk`**（加 15s 刷新冷却与并发单飞合并） |
| 3 | **租户上下文** | `reconcilex/core/tenant.py`、`iam/api/deps.py`、`m3/m4/core/iam_auth.py` | 字段命名基本对齐，但 `reconcilex` `/auth/me` 与 `ctx` 脱节 | **统一 `TenantAuthContext` 契约**（定义于 `shared/iam_sdk/claims.py`），各服务保留薄适配层 |
| 4 | **RLS 事务管理** | `iam/core/rls.py`、`reconcilex/core/tenant.py`、`model-gateway/core/rls.py`、`agent-engine/core/rls.py` | 4 份独立实现：`main` 上 M4 漏 `Session.after_begin`、`sync_reconcilex.py` 漏设 GUC | **抽离轻量公共模块** `shared/platform_core/rls.py`（提供 `apply_async/sync_rls_context` + `register_after_begin_rls_listener`），保留各服务原函数名作兼容 re-export |
| 5 | **SSRF 防护（高危新增）** | `reconcilex/engines/connectors/security.py`、`model-gateway/security/ssrf.py`、`agent-engine/core/security.py` | **3 份实现全部漏掉 DNS 解析校验**，且对 `localhost`/尾随点/IPv4-mapped IPv6 处理不一致 | **立即统一抽离** `shared/platform_core/ssrf.py`（标准化主机名 + `getaddrinfo` 全记录校验 + 防 DNS Rebinding 连接校验），三服务直接复用 |
| 6 | **敏感数据脱敏（PII/Secret）** | `reconcilex/ai/pii.py`、`agent-engine/core/security.py`（`redact_sensitive_structure`）、`c2r/health.py`（`_sanitize_url_no_userinfo`） | 3 份规则互不相通；ReconcileX 外部 LLM 甚至忘了调用自己的 `mask_pii_dict` | **统一抽离** `shared/platform_core/redaction.py`（覆盖 PII 字段/正则 + URL 脱敏 + 字典递归脱敏），三服务共用 |
| 7 | **密钥管理（Fernet/MultiFernet）** | `iam/core/crypto.py`、`reconcilex/core/crypto.py`、`model-gateway/security/crypto.py` | 3 份独立加密包装；C3 备份未与 MultiFernet `key_id` 托管元数据联动 | **保留各服务独立密钥空间**（避免单点泄露），仅统一 `KeyVault` 接口契约与 `key_id` 导出规范供 C3 托管校验 |
| 8 | **Redis 分布式锁与协调** | `iam/core/redis_store.py`、`reconcilex/core/security.py`、`model-gateway/routing/rate_limiter.py`、`agent-engine/runtime/coordinator.py` | 4 份实现；C1 与 C2R 在 `reset_connection`/`check_health` 发生接口冲突；多处故障静默降级内存字典 | **统一连接韧性与探针基类**（`reset_connection(expected_client=None)` + `probe_health()` + `FAIL_CLOSED` 开关）；业务 Lua（限流 vs 租约）保留在各服务内 |
| 9 | **幂等控制** | `reconcilex/api/deps.py`、`agent-engine/services/run_service.py`、`eaop-console/api/client.ts` | M4 缺 `IntegrityError` 捕获；ReconcileX 前端每次请求随机生成 UUID 失效 | **先规范契约与后端模板**（捕获唯一键冲突回查已有记录；前端绑定提交动作生成），不强行抽成跨库框架 |
| 10 | **日志与 Trace ID** | 各服务 `middleware/request_guard.py` 与 `main.py` | `X-Trace-Id` 基本统一，但 Console SSE 原生 `fetch` 漏注 `X-Trace-Id` | **保持现状 + 规范补齐**（统一 Header 名 `X-Trace-Id`/`X-Request-Id` 与脱敏日志格式，暂不重构日志框架） |
| 11 | **异常处理与 API 响应结构** | `iam/core/errors.py`、`reconcilex/core/errors.py`、`m3/m4/core/errors.py` | 风格相近（`code`/`message`/`request_id`），已有前端依赖 | **冻结兼容契约，不破坏性迁移**；仅确保新增接口遵循统一错误结构 |
| 12 | **Token 生命周期管理** | `iam/domains/auth_service.py` + 三套前端 `client.ts`/`auth.ts` | 三套前端均把 Refresh Token 存 `localStorage` 且缺跨标签页刷新协调 | **以 IAM 为唯一权威源**：统一签发 `HttpOnly; Secure; SameSite=Strict` Refresh Cookie，前端共享刷新与 401 单飞规范 |
| 13 | **健康检查（Liveness/Readiness）** | `c2r` 在 M3/M4 写了两份几乎相同的 `app/core/health.py`；IAM/ReconcileX 各有简版 | M3/M4 的 `health.py` 出现完全相同的 `HEALTH_REQUIRE_REDIS=false` 拷贝 Bug（`C2R-01`） | **抽离 `shared/platform_core/health.py`**，由 M3/M4 共同调用并修掉 `C2R-01`，后续平滑覆盖 IAM 与 ReconcileX |

---

## 二、渐进式公共组件架构设计（禁止过度重构）

```text
shared/
├── iam_sdk/                     # [现有] 保持包名 eaop_iam_sdk，负责 RS256/JWKS 验签、有界 AuthZ 缓存、Redis 吊销校验
└── platform_core/               # [QSR 新增轻量包 eaop_platform_core] 仅承载 4 项高危跨服务安全底座
    ├── ssrf.py                  # 统一 SSRF 防护（DNS getaddrinfo + IP 段黑名单 + 连接期防 Rebinding）
    ├── rls.py                   # 统一 PG16 FORCE RLS（async/sync + Session.after_begin 监听器）
    ├── redaction.py             # 统一 PII 与 URL/凭据脱敏
    └── health.py                # 统一有界超时 DB/Redis 就绪探针（修复 C2R-01，对接 probe_health 契约）
```

### 兼容性与边界约束
1. **向后兼容 Re-export**：各服务原有导入路径（如 `app.security.ssrf.validate_provider_endpoint`、`app.core.rls.apply_async_agent_rls_context`）保持原函数签名不变，内部委托给 `eaop_platform_core`，确保零破坏性改动。
2. **Docker 构建同步**：`develop` 已将 M3/M4 Dockerfile 对齐仓库根上下文复制 `shared/iam_sdk`；新增 `shared/platform_core` 时由 **Shared SDK & CI 唯一责任方** 统一更新 4 个后端的 `Dockerfile` 与 `requirements.txt`。
3. **暂不搬迁的模块**：异常处理、ORM 基类、业务领域服务、各自独立的加密密钥与业务 Lua 脚本维持在各服务内部，严禁借 QSR 名义做无边界大重构。
