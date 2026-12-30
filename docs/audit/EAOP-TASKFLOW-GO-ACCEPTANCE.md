# EAOP Go 基础设施 #1 — TaskFlow 验收报告

- **验收对象**：`platform/taskflow/`（`eaop-taskflow-api`，Go 1.23，端口 `8110`）
- **分支与基线**：`feature/go-taskflow`（基于 `origin/develop @ a4462af`）
- **验收日期**：2026-12-30

---

## 1. 交付项对照核查矩阵

| 验收维度 | 要求项 | 代码/配置落点 | 本地静态核查 | 运行态验证状态 |
|---|---|---|---|---|
| **分支与隔离红线** | 基于 `origin/develop (a4462af)` 创建 `feature/go-taskflow`；仅改允许范围 4 处 | `git diff --name-only origin/develop` | PASS | PASS |
| **任务定义与调度** | 支持 `CRON`、`ONCE`、`DAG` 拓扑排序与环检测 | `internal/scheduler/cron.go`, `dag.go`, `internal/api/handlers.go` | PASS | 待 `ci-taskflow-go.yml` 实测 |
| **确定性幂等派发** | `Idempotency-Key` 同载荷 200 重放 + 异载荷 409 冲突 | `internal/api/handlers.go`, `internal/store/pg_store.go`, `api_test.go` | PASS | 待 `ci-taskflow-go.yml` 实测 |
| **Redis 7 Lua 租约与 Fail-Closed** | `eaop:taskflow:` 前缀、Lua 原子锁/续租/释放、单调 `fencing_token`、故障 503 | `internal/coordinator/redis_coordinator.go`, `redis_coordinator_test.go` | PASS | 待 `ci-taskflow-go.yml` 实测 |
| **有界 Worker 池与重试/DLQ** | 有界 Goroutine 池、心跳失联中止、指数退避重试、`/dlq` 安全单次重投 | `internal/executor/worker_pool.go`, `executor_test.go`, `api_test.go` | PASS | 待 `ci-taskflow-go.yml` 实测 |
| **短事务红线与 SSRF/脱敏** | 外呼前提交短事务释放 DB 连接；SSRF 阻断私网/回环/169.254/IPv6 映射/重定向；PII 脱敏 | `internal/executor/http_executor.go`, `internal/security/ssrf.go`, `redact.go` | PASS | 待 `ci-taskflow-go.yml` 实测 |
| **集团 IAM 零信任鉴权** | RS256 JWKS 本地验签、`X-Tenant-Id` 伪造 403、`GROUP_HQ_SUPERVISORY_VIEW` 只读 403 | `internal/auth/jwks.go`, `middleware.go`, `jwks_test.go` | PASS | 待 `ci-taskflow-go.yml` 实测 |
| **PG16 独立库与 FORCE RLS** | `eaop_taskflow`、`NOBYPASSRLS` 角色、5 表 `FORCE RLS`（含 HQ 只读）、2 张审计表 Append-Only 触发器 | `migrations/0001_init_taskflow.sql`, `internal/store/pg_integration_test.go` | PASS | 待 `ci-taskflow-go.yml` 实测 |
| **可观测与非 root 容器化** | `/health/live`、`/health/ready`、`/metrics`、多阶段非 root Dockerfile（UID 10001） | `internal/api/handlers.go`, `internal/metrics/metrics.go`, `Dockerfile` | PASS | 待 `ci-taskflow-go.yml` 实测 |
| **CI 强门禁** | Go 1.23 `go mod tidy && go vet && go test -race` + 真实 PG16 + Redis 7 + Docker 非 root 验证（0 `continue-on-error`） | `.github/workflows/ci-taskflow-go.yml` | PASS | 推送后自动触发 GitHub Actions |

---

## 2. 诚实标注：未在本机实测项（`NOT TESTED LOCALLY`）

因当前本机工作站**未安装 Go 工具链**（按授权要求未在本机强行安装 Go），以下运行态验证在本机阶段标记为 `NOT TESTED LOCALLY`，全部交由 `.github/workflows/ci-taskflow-go.yml` 在 GitHub Actions `ubuntu-latest`（Go 1.23 + `postgres:16-bookworm` + `redis:7-alpine` + Docker）中执行强门禁实测：

1. `go mod tidy && go vet ./... && go test -race -v ./...`
2. `EAOP_REQUIRE_LIVE_PG16=1` 真实 PostgreSQL 16（`NOBYPASSRLS` FORCE RLS / HQ 只读 / Append-Only）与真实 Redis 7（Lua 原子租约 / 单调 Fencing Token / Fail-Closed）集成测试
3. `platform/taskflow/Dockerfile` 多阶段构建与容器 `USER=10001:10001` 校验

---

## 3. 停止条件合规声明

- 本次仅推送 `origin/feature/go-taskflow`。
- **未**合并至 `develop` 或 `main`。
- **未**触碰任何现网生产容器、`E:\ReconcileX` 或并行窗口 2（DataSync Go）相关路径。
