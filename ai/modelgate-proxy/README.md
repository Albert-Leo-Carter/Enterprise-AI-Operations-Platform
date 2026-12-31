# EAOP ModelGate Proxy (`eaop-modelgate-proxy`, Go 1.23)

EAOP Go + Python 双栈架构中的 **高并发 SSE 数据面代理**（监听端口 `8112`），前置在现有 Python M3 `ai/model-gateway/`（控制面与计费引擎）之前，零侵入、不修改 M3 任何既有代码。

## 核心能力

1. **零延迟 IAM RS256 JWKS 本地验签与租户隔离**（`internal/auth/`）
   - 兼容 `platform/iam` `/.well-known/jwks.json`，支持并发 Single-Flight 缓存刷新与 15 秒时钟偏移容忍。
   - 严禁 `X-Tenant-Id` 跨租户伪造（返回 `403 TENANT_SPOOFING_FORBIDDEN`）。
   - `GROUP_HQ_SUPERVISORY_VIEW` 强制只读，阻断写操作及推理扣费调用（`403 HQ_SUPERVISORY_READ_ONLY`）。
   - 清洗客户端伪造头后向 M3 控制面透传经过验签的身份上下文与 `X-Trace-Id`。
2. **Redis 7 Lua 两阶段原子限流与并发槽位控制**（`internal/limiter/`）
   - 强制键前缀 `eaop:modelgate:`。
   - 单段原子 Lua 脚本执行「全检后全写」：先校验租户/用户 RPM 与并发槽位，全部通过后再原子递增。
   - 请求结束或客户端 SSE 断流时通过独立超时上下文原子释放槽位且下限归零（防负数、防泄漏）。
   - 默认 `Fail-Closed`：Redis 故障返回 `503 MODELGATE_REDIS_UNAVAILABLE`。
3. **零缓冲 SSE 流式反向代理与熔断保护**（`internal/proxy/`、`internal/security/`）
   - 基于 `httputil.ReverseProxy` + `FlushInterval: -1` 逐帧透传 M3 `/api/v1/ai/chat/completions` 等 SSE 流，自动附加 `X-Accel-Buffering: no`。
   - 3 态熔断器（`CLOSED -> OPEN -> HALF_OPEN -> CLOSED`），4xx 不触发熔断，5xx/网络错误触发熔断并返回 `503 MODELGATE_UPSTREAM_CIRCUIT_OPEN`。
   - 请求体字节上限（默认 2 MiB，超限返回 `413 MODELGATE_PAYLOAD_TOO_LARGE`）。
   - 禁止自动重定向、Go DNS-Pinned SSRF 守卫（支持内部控制面白名单但无条件阻断 `169.254.0.0/16` 元数据地址），日志与错误信息内置 PII/API Key 脱敏。
4. **探针、指标与非 root 容器化**
   - `GET /health/live`、`GET /health/ready`（Redis 7 + 上游 M3 探活）、`GET /metrics`（Prometheus）。
   - 多阶段非 root Dockerfile（`USER 10001:10001`）。

## 运行与测试

```bash
cd ai/modelgate-proxy
go mod tidy
go vet ./...
go test -race -v ./...
```
