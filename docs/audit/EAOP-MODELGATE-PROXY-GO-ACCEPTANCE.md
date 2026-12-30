# EAOP Go 基础设施 #3：ModelGate 高并发 SSE 数据面代理验收报告

> **服务**：`eaop-modelgate-proxy`（Go 1.23，端口 `8112`）  
> **分支**：`feature/go-modelgate-proxy`（基线 `origin/develop@271feb8`）  
> **CI 门禁**：[`.github/workflows/ci-modelgate-proxy-go.yml`](../../.github/workflows/ci-modelgate-proxy-go.yml)

---

## 1. 环境诚实声明（Evidence Level）

- **本机 Windows 开发环境未安装 Go 工具链**，遵守约束未在本机强行安装 Go，因此**本机未执行 `go test` / `docker build`**，不将未在本机运行的项虚标为本地 `PASS`。
- **本机已执行的静态核查（L1）**：
  1. 全仓 CI YAML 语法校验（`yaml.safe_load` 覆盖全部 **20/20** 条工作流，含新增 `ci-modelgate-proxy-go.yml`）。
  2. 分支边界核查（严格限定在 `ai/modelgate-proxy/`、`.github/workflows/ci-modelgate-proxy-go.yml` 及 2 份文档，零修改 `ai/model-gateway/`、`apps/`、`platform/`、`shared/` 等受保护目录）。
  3. 敏感信息与内网生产 IP 扫描（零硬编码真实密钥、零生产 Token、零现网 IP 泄漏）。
- **远端 GitHub Actions 强门禁验收（L2 + L5 + L6，待推送后由 CI 自动执行并由人工核验）**：
  - `modelgate-proxy-go-unit-and-race`：`go mod tidy && go vet ./... && go test -race -v ./...`
  - `modelgate-proxy-go-live-redis7`：真实 `redis:7-alpine` 容器 + `EAOP_REQUIRE_LIVE_REDIS=1`（Fail-Closed，严禁静默跳过）
  - `modelgate-proxy-go-docker-build-check`：多阶段 Docker 构建并硬校验 `{{.Config.User}} == 10001:10001`
  - 全部 3 个 Job 均配置 `0 continue-on-error` 与 `permissions: contents: read`。

---

## 2. 自动化测试用例覆盖矩阵

| 测试文件 | 核心验证场景 | 门禁层级 |
| :--- | :--- | :---: |
| `internal/auth/jwks_test.go` | RS256 JWKS 拉取 + 16 协程并发 Single-Flight 缓存（仅拉取 1 次）、拒绝 `HS256`/过期 Token、`X-Tenant-Id` 伪造 403、`GROUP_HQ_SUPERVISORY_VIEW` POST 403 / GET 200、伪造头清洗与透传 | L2 (`-race`) |
| `internal/limiter/redis_limiter_test.go` | `eaop:modelgate:` 前缀硬校验、Redis 不可达 Fail-Closed 503、两阶段全检后全写（并发超限时 RPM 零增量）、幂等释放不出现负数、**真实 Redis 7 Lua 原子限流 + 20 协程并发竞态校验** | L2 + **L5 (Live Redis 7)** |
| `internal/proxy/proxy_test.go` | 3 态熔断器状态流转与 32 协程竞态、5 事件零缓冲 SSE 实时流式透传与 `X-Accel-Buffering: no`、超限载荷 `413 MODELGATE_PAYLOAD_TOO_LARGE`（不触发熔断）、禁止自动跟随 `302` 重定向、5xx 熔断返回 `503 MODELGATE_UPSTREAM_CIRCUIT_OPEN` | L2 (`-race`) |
| `internal/security/ssrf_test.go` | 阻断 `169.254.169.254`/回环/内网/IPv4-mapped IPv6/DNS Rebinding/非 HTTP(S)/嵌入凭据、内网控制面白名单放行同时无条件阻断云元数据、`SafeHTTPClient` 阻断重定向 | L2 (`-race`) |
| `internal/security/redact_test.go` | OpenAI `sk-*`、Gemini `AIza*`、Bearer/JWT、URL 凭据、邮箱/中国手机号/身份证号及递归 JSON 脱敏 | L2 (`-race`) |
| `internal/api/api_test.go` | `/health/live`、`/health/ready`、`/metrics` Prometheus 指标暴露、鉴权透传头、**客户端 SSE 中途断连后 Redis 7 并发槽位原子归零实测** | L2 + **L5 (Live Redis 7)** |

---

## 3. 安全红线与资产保护核验

- **现网资产零触碰**：未触碰现网生产容器、现网 PostgreSQL/Redis 与 `E:\ReconcileX` 原始备份。
- **既有 M3 零侵入**：`ai/model-gateway/` 变更文件数为 `0`。
- **分支合规**：仅推送 `origin/feature/go-modelgate-proxy`，未合并 `develop` 或 `main`。
