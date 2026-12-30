# EAOP Go 基础设施 #2 — DataSync 高并发数据同步与 Connector Hub 验收报告

**验收对象**：`data/datasync/`（`eaop-datasync-api`，端口 `8111`）  
**代码分支**：`feature/go-datasync`（基于 `origin/develop@a4462af`）  
**CI 强门禁工作流**：`.github/workflows/ci-datasync-go.yml`（0 `continue-on-error`）

---

## 1. 环境与验证声明（诚实标注）

> [!IMPORTANT]
> **本机未安装 Go 工具链**（按授权要求未在本机强行安装 Go）。因此，所有 Go 编译、`go vet`、`go test -race`、真实 `postgres:16-bookworm` + `redis:7-alpine` 实测与非 root Docker 构建验证均标注为 **`DELEGATED TO CI (ci-datasync-go.yml)`**，交由 GitHub Actions `ci-datasync-go.yml` 强门禁在推送后自动执行闭环核验。

---

## 2. 交付项与合规核查矩阵

| 序号 | 授权要求 | 交付位置 | 实现状态 | 验证方式 |
| :---: | --- | --- | :---: | --- |
| 1 | 基于 `origin/develop@a4462af` 创建专属分支 `feature/go-datasync` | Git 分支 | **DONE** | 本地 `git rev-parse` 已核实 |
| 2 | Connector Hub 协议抽象（HTTP/REST、SFTP、Webhook/Stream、Mock） | `data/datasync/internal/connector/` | **DONE** | `ci-datasync-go.yml` (`go test -race`) |
| 3 | Go SSRF 阻断器（DNS 解析、私网/回环/169.254/IPv6 映射、禁自动重定向、禁环境代理） | `data/datasync/internal/security/ssrf.go` | **DONE** | `security_test.go` + `handler_test.go`（CI） |
| 4 | SFTP SHA-256 Host Key 指纹固定（非 dev 缺失/非法返回 `422`） | `data/datasync/internal/connector/sftp.go` | **DONE** | `connector_test.go` + `handler_test.go`（CI） |
| 5 | 凭证 AES-256-GCM 加密与轮换、出站日志脱敏 | `data/datasync/internal/security/{crypto,redact}.go` | **DONE** | `security_test.go`（CI） |
| 6 | 有界并发 Pipeline + 背压通道 + `context.WithTimeout` + 流式字节上限 `413` | `data/datasync/internal/engine/pipeline.go` | **DONE** | `pipeline_test.go` + `handler_test.go`（CI） |
| 7 | 金额/高精度数字零 `float64` 精度丢失（`ExactDecimal` + `UseNumber()`） | `data/datasync/internal/model/models.go`, `engine/pipeline.go` | **DONE** | `pipeline_test.go` + `handler_test.go`（CI） |
| 8 | 确定性 `Idempotency-Key` 幂等重放与异载荷 `409` + Checkpoint 断点续传 | `data/datasync/internal/api/handler.go`, `store/` | **DONE** | `handler_test.go`（CI） |
| 9 | 外呼前短事务提交释放 DB 连接 + Redis 7 `eaop:datasync:` Lua 原子锁 + Fail-Closed `503` | `data/datasync/internal/lock/redis_lock.go`, `store/pg_store.go` | **DONE** | `redis_live_test.go` + `handler_test.go`（CI） |
| 10 | Go RS256 JWKS 本地验签、`X-Tenant-Id` 伪造阻断 `403`、`GROUP_HQ_SUPERVISORY_VIEW` 只读 `403` | `data/datasync/internal/auth/iam.go` | **DONE** | `iam_test.go` + `handler_test.go`（CI） |
| 11 | 独立逻辑库 `eaop_datasync` + `0001_init_datasync.sql`（`NOBYPASSRLS`、5 表 FORCE RLS、HQ 只读、2 表 Append-Only 触发器） | `data/datasync/migrations/0001_init_datasync.sql` | **DONE** | `pg_live_test.go` (`EAOP_REQUIRE_LIVE_PG16=1`, CI) |
| 12 | `/health/live`、`/health/ready`（PG16+Redis7）、`/metrics`、非 root Dockerfile（UID `10001`） | `data/datasync/Dockerfile`, `internal/api/handler.go`, `internal/metrics/metrics.go` | **DONE** | `ci-datasync-go.yml`（含 `docker inspect` UID 10001 校验） |
| 13 | 并行防冲突红线（零越界修改禁止目录） | `git status` / `git diff --name-only` | **DONE** | 推送前本地 `git diff` 逐文件核查 |

---

## 3. CI 强门禁清单（`.github/workflows/ci-datasync-go.yml`）

1. **Job 1 (`datasync-go-unit-and-security`)**：Go 1.23 下执行 `go mod tidy && go vet ./... && go test -race -v ./...`。
2. **Job 2 (`datasync-go-live-pg16-redis7`)**：
   - 拉起真实 `postgres:16-bookworm`（`eaop_datasync`）与 `redis:7-alpine`。
   - 创建 `NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS` 双角色 `eaop_ds_owner` 与 `eaop_ds_app`，以 `eaop_ds_owner` 执行 `0001_init_datasync.sql`，并对 `datasync_sync_batch_logs`、`datasync_audit_events` 显式 `REVOKE UPDATE, DELETE FROM eaop_ds_app`。
   - 以 `EAOP_REQUIRE_LIVE_PG16=1` 运行 `go test -race -v ./internal/store/... ./internal/lock/...`，硬核验证 `NOBYPASSRLS`、5 表 `FORCE RLS`、跨租户零可见、HQ 只读拦截写、Append-Only 触发器防篡改，以及 Redis 7 Lua 原子锁与 Fail-Closed。
3. **Job 3 (`datasync-go-docker-build-check`)**：构建多阶段 `data/datasync/Dockerfile` 并硬校验镜像运行身份为 `10001:10001`。

---

## 4. 停止条件遵守确认

- 未合并至 `develop` 或 `main`。
- 未触碰任何现网生产容器与 `E:\ReconcileX`。
- 推送 `origin/feature/go-datasync` 后立即停止，等待 GitHub Actions `ci-datasync-go.yml` 绿灯与后续统一评审。
