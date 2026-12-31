# EAOP Go 基础设施 #3：ModelGate 高并发 SSE 数据面代理实现文档

> **服务标识**：`eaop-modelgate-proxy`（Go 1.23，端口 `8112`）  
> **代码目录**：[`ai/modelgate-proxy/`](../../ai/modelgate-proxy/)  
> **开发分支**：`feature/go-modelgate-proxy`（基于 `origin/develop@271feb8`）  
> **架构定位**：EAOP Go + Python 双栈架构的高并发 SSE 数据面代理，前置在既有 Python M3 控制面（`ai/model-gateway/`）之前，**零侵入、不修改任何 Python M3 既有代码**。

---

## 1. 架构分层与流量路径

```text
Client / EAOP Console / Agents
        │  Authorization: Bearer <RS256 JWT>
        ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ eaop-modelgate-proxy (:8112, Go 1.23, UID 10001)                        │
│                                                                         │
│  1. IAM RS256 JWKS 本地验签（Single-Flight 缓存，15s 时钟容忍）            │
│     ├─ 阻断 X-Tenant-Id 跨租户伪造 (403 TENANT_SPOOFING_FORBIDDEN)       │
│     ├─ 阻断 GROUP_HQ_SUPERVISORY_VIEW 写/推理扣费 (403 READ_ONLY)        │
│     └─ 清洗伪造头并注入验签上下文 + X-Trace-Id                            │
│  2. Redis 7 Lua 两阶段原子限流与并发槽位（前缀 eaop:modelgate:）           │
│     ├─ Phase 1 全检（Tenant/User RPM + Concurrency）                    │
│     ├─ Phase 2 全写（原子 INCR + EXPIRE）                               │
│     ├─ Fail-Closed（Redis 故障返回 503）                                │
│     └─ defer 独立超时上下文原子释放槽位（SSE 断流亦下限归零）              │
│  3. 载荷上限 + 3 态熔断器 + Go SSRF 守卫 + 零缓冲 SSE 反向代理             │
│     ├─ MaxBodyBytes (默认 2 MiB，超限 413 MODELGATE_PAYLOAD_TOO_LARGE)  │
│     ├─ CircuitBreaker (CLOSED/OPEN/HALF_OPEN，熔断返回 503)              │
│     ├─ httputil.ReverseProxy (FlushInterval: -1, X-Accel-Buffering: no) │
│     └─ 禁止自动重定向 + DNS-Pinned SSRF + 日志/错误 PII/API Key 脱敏     │
└─────────────────────────────────────────────────────────────────────────┘
        │  验证后的 X-Tenant-Id / X-User-Id / X-Trace-Id / X-Forwarded-By
        ▼
Python M3 Control Plane (ai/model-gateway/:8003) — 保持零修改
```

---

## 2. 模块清单与职责

| 模块路径 | 核心职责 |
| :--- | :--- |
| [`cmd/modelgate-proxy/main.go`](../../ai/modelgate-proxy/cmd/modelgate-proxy/main.go) | 服务入口、依赖装配、无 `WriteTimeout` 截断的 SSE HTTP 服务与优雅停机 |
| [`internal/config/config.go`](../../ai/modelgate-proxy/internal/config/config.go) | 环境变量解析与 EAOP 安全默认值（`MODELGATE_REDIS_FAIL_CLOSED=true` 等） |
| [`internal/auth/jwks.go`](../../ai/modelgate-proxy/internal/auth/jwks.go) | 兼容 `platform/iam` `/.well-known/jwks.json` 的 RS256 本地验签与并发 Single-Flight 刷新 |
| [`internal/auth/middleware.go`](../../ai/modelgate-proxy/internal/auth/middleware.go) | Bearer 鉴权、`X-Tenant-Id` 防伪造、`GROUP_HQ_SUPERVISORY_VIEW` 只读拦截与信任头注入 |
| [`internal/limiter/redis_limiter.go`](../../ai/modelgate-proxy/internal/limiter/redis_limiter.go) | 强制 `eaop:modelgate:` 前缀、两阶段原子 Lua 限流/并发槽位、幂等释放下限归零与 Fail-Closed |
| [`internal/proxy/circuit_breaker.go`](../../ai/modelgate-proxy/internal/proxy/circuit_breaker.go) | 线程安全 3 态熔断器（`CLOSED`/`OPEN`/`HALF_OPEN`）与 Prometheus 状态指标 |
| [`internal/proxy/proxy.go`](../../ai/modelgate-proxy/internal/proxy/proxy.go) | `httputil.ReverseProxy`（`FlushInterval: -1`）、413 载荷上限、SSE 活跃连接计数、错误脱敏与上游探活 |
| [`internal/security/ssrf.go`](../../ai/modelgate-proxy/internal/security/ssrf.go) | DNS-Pinned SSRF 守卫、内部控制面白名单（无条件阻断 `169.254.0.0/16` 元数据）、禁止自动重定向 |
| [`internal/security/redact.go`](../../ai/modelgate-proxy/internal/security/redact.go) | OpenAI `sk-*`、Gemini `AIza*`、Bearer/JWT、URL 凭据、邮箱/手机/身份证号 PII 脱敏 |
| [`internal/api/router.go`](../../ai/modelgate-proxy/internal/api/router.go) | `/health/live`、`/health/ready`、`/metrics` 及 `/api/v1/ai/` 完整数据面管道 |
| [`internal/metrics/metrics.go`](../../ai/modelgate-proxy/internal/metrics/metrics.go) | 活跃 SSE 连接数、限流拒绝计数、上游延迟直方图、熔断状态、SSRF 拦截与 Redis 错误指标 |
| [`Dockerfile`](../../ai/modelgate-proxy/Dockerfile) | 多阶段静态编译（`golang:1.23-alpine` -> `alpine:3.21`），非 root `USER 10001:10001` |

---

## 3. 安全与可靠性关键设计

1. **防断流槽位泄漏**：在 `internal/api/router.go` 中，并发槽位释放使用独立 `context.WithTimeout(context.Background(), 2*time.Second)` 的 `defer permit.Release(relCtx)`，确保即便客户端主动断开 SSE 导致 `r.Context()` 取消，Redis 7 并发槽位仍会被原子释放且下限归零。
2. **两阶段 Lua 原子性**：`luaAcquireSlot` 先完整检查 4 项阈值（`t_rpm`、`u_rpm`、`t_conc`、`u_conc`），任意一项超限直接返回 `{0, reason, ...}` 且**零写入**，杜绝因并发槽位满而错误消耗 RPM 配额。
3. **无条件元数据阻断**：即便运维配置了 `MODELGATE_ALLOWED_UPSTREAM_HOSTS` 放行内网控制面服务名（如 `eaop-ai-gateway`），`IsMetadataIP` 仍无条件阻断 `169.254.0.0/16`、`fe80::/10`、`metadata.google.internal` 与未指定地址。
4. **严格边界隔离**：本次实现严格限定在 `ai/modelgate-proxy/`、`.github/workflows/ci-modelgate-proxy-go.yml` 及 2 份文档内，与并行窗口（AssetX 前端）及既有 Python M3 控制面零文件冲突。
