# EAOP Go 基础设施 #1 — TaskFlow 分布式任务调度与执行引擎实施报告

- **服务标识**：`eaop-taskflow-api`（监听端口 `8110`，API 前缀 `/api/v1/taskflow/*`）
- **源码目录**：`platform/taskflow/`（纯 Go 1.23）
- **开发分支**：`feature/go-taskflow`（基线 `origin/develop @ a4462af`）
- **实施日期**：2026-12-30

---

## 1. 架构对齐与模块边界

严格遵循 `docs/architecture/EAOP-MODULE-BOUNDARY-AND-DEPENDENCY.md` 与 `docs/architecture/EAOP-PG16-MODULE-INTEGRATION-CONTRACT.md`：

1. **零反向依赖**：`platform/taskflow/` 仅作为第二层集团共享基础设施，不引入任何 `apps/*` 代码或数据库直连。
2. **并行零冲突红线**：本次变更严格限定在 `platform/taskflow/`、`.github/workflows/ci-taskflow-go.yml`、`docs/architecture/EAOP-TASKFLOW-GO-IMPLEMENTATION.md` 与 `docs/audit/EAOP-TASKFLOW-GO-ACCEPTANCE.md`，未触碰任何并行窗口目录或共享基础设施目录。

---

## 2. 核心包与代码交付清单

| 目录 / 文件 | 核心职责 |
|---|---|
| `platform/taskflow/go.mod` | Go 1.23 模块声明，仅引入 `uuid`、`pgx/v5`、`go-redis/v9`、`prometheus/client_golang`、`robfig/cron/v3` |
| `platform/taskflow/migrations/0001_init_taskflow.sql` | 独立逻辑库 `eaop_taskflow` 初始化脚本：5 张业务/审计表 + 1 张迁移表，全部开启 `ENABLE + FORCE ROW LEVEL SECURITY`（含 `app.hq_supervisory_scope` 只读监管策略），`tf_execution_logs` 与 `tf_dlq_audit_logs` 绑定 `BEFORE UPDATE OR DELETE` Append-Only 触发器 |
| `platform/taskflow/internal/config/config.go` | 环境变量配置加载（默认端口 `8110`、Redis 前缀 `eaop:taskflow:`、默认 Fail-Closed） |
| `platform/taskflow/internal/model/models.go` | Job（`CRON`/`ONCE`/`DAG`）、Run、DeadLetter、ExecutionLog、DLQAuditLog 领域模型 |
| `platform/taskflow/internal/security/ssrf.go` | Go 原生 SSRF 阻断器：DNS 预解析 + IP Pinning 直连，拦截私网 RFC1918、回环、169.254 云元数据、CGNAT、IPv4 映射 IPv6（`::ffff:*` via `Unmap()`）、禁止自动 3xx 重定向、强制超时与响应体上限 |
| `platform/taskflow/internal/security/redact.go` | 日志/错误/审计 JSON 的 PII 与密钥脱敏（Bearer、JWT、URL 凭据、API Key、手机号、邮箱、身份证号） |
| `platform/taskflow/internal/auth/jwks.go` & `middleware.go` | 零信任集团 IAM RS256 本地 JWKS 验签（兼容 `platform/iam` `/.well-known/jwks.json`，强锁 `alg == "RS256"` 防降级）、阻断 `X-Tenant-Id` 伪造（403）、支持 `GROUP_HQ_SUPERVISORY_VIEW` 只读监管（全写操作返回 403） |
| `platform/taskflow/internal/coordinator/redis_coordinator.go` | Redis 7 分布式协调器：强制 `eaop:taskflow:` 前缀，Lua 原子租约获取 + 租户/任务并发上限 + 单调递增 `fencing_token`（支持 PG16 下界 `minFencingFloor`）、Lua 原子心跳续租与安全释放，默认 Fail-Closed（故障返回 503） |
| `platform/taskflow/internal/scheduler/cron.go` & `dag.go` | 5 段标准 Cron 表达式校验/下次触发时间计算；DAG Kahn 拓扑排序与环/缺失依赖检测 |
| `platform/taskflow/internal/store/pg_store.go` & `memory_store.go` | PG16 `pgxpool` 短事务存储：每笔事务内绑定 `set_config('app.current_tenant_id', ..., true)` 与 `set_config('app.hq_supervisory_scope', ..., true)`；`Idempotency-Key` 同载荷重放与异载荷 409；`fencing_token` 乐观校验防脑裂覆盖 |
| `platform/taskflow/internal/executor/http_executor.go` & `worker_pool.go` | 有界 Goroutine Worker 池、心跳失联自动 `cancel()`、短事务红线（外呼 HTTP 前提交 `RUNNING` 释放 DB 连接）、指数退避重试与死信队列自动流转 |
| `platform/taskflow/internal/api/handlers.go` & `router.go` | `/api/v1/taskflow/{jobs,runs,dlq}` 完整 REST API、`/health/live`、`/health/ready`（PG16 + Redis 7 探针）、Prometheus `/metrics` |
| `platform/taskflow/cmd/taskflow/main.go` | 服务主入口，支持 `SIGINT`/`SIGTERM` 优雅停机与 Worker 池排空 |
| `platform/taskflow/Dockerfile` | 多阶段构建（`golang:1.23-alpine` → `alpine:3.21`），非 root 用户 UID/GID `10001:10001` |

---

## 3. 关键安全与可靠性红线设计

1. **短事务红线（Short-Transaction Red Line）**：
   - `WorkerPool.processItem` 在发起任何外呼 HTTP/Webhook 或 DAG 节点请求前，先完成短事务 A（`MarkRunRunning` 写入 `RUNNING` + `fencing_token` 并提交释放连接）；外呼阶段零 DB 连接占用；外呼结束后再开启短事务 B（`CompleteRunSuccess` / `ScheduleRunRetry` / `MoveRunToDLQ`）凭 `WHERE id = $1 AND fencing_token = $2` 提交。
2. **脑裂防护（Monotonic Fencing Token）**：
   - Redis Lua 脚本原子签发单调递增 `fencing_token`，并以 PG16 已持久化值作为 `minFencingFloor`（兼容 Redis 冷重建场景）；僵尸 Worker 持旧 token 写回 PG16 时触发 `ErrFencingTokenStale`。
3. **默认 Fail-Closed**：
   - 当配置 `TASKFLOW_REDIS_URL` 且 Redis 不可达/鉴权失败/超时时，`/health/ready`、`POST /runs`、`POST /dlq/{id}/redrive` 及租约获取均返回 `503 Service Unavailable`，绝不静默降级为无锁并发。
4. **PG16 双重纵深隔离**：
   - 非超管 `NOBYPASSRLS` 角色 `eaop_tf_owner`/`eaop_tf_app`，全部 5 张表开启 `ENABLE + FORCE ROW LEVEL SECURITY`。
   - 总部 `GROUP_HQ_SUPERVISORY_VIEW` 在 HTTP 中间件层（写操作返回 403）与 PG16 RLS `WITH CHECK` 层双重阻断写入，仅放通跨租户 `SELECT`。
   - `tf_execution_logs` 与 `tf_dlq_audit_logs` 通过触发器 + `REVOKE UPDATE, DELETE` 双重保障 Append-Only。

---

## 4. 环境与 CI 门禁说明

- **本机环境声明**：当前研发工作站未安装 Go 工具链，按授权规范未强行在本机安装 Go。
- **自动化验证移交**：完整编译、静态检查（`go vet ./...`）、竞态测试（`go test -race -v ./...`）、真实 `postgres:16-bookworm` + `redis:7-alpine` 集成实测（`EAOP_REQUIRE_LIVE_PG16=1`）及非 root `UID 10001` Docker 构建校验已全量固化在 `.github/workflows/ci-taskflow-go.yml`（`0` 个 `continue-on-error`）。
