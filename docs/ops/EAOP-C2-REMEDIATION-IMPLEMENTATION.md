# EAOP Phase 3.5 — C2-REMEDIATION 实现说明与交付清单（C2R-02 ～ C2R-10）

> **项目名称**：Enterprise AI Operations Platform（EAOP）  
> **特性分支**：`feature/phase35-docker-remediation`（独立 Git Worktree `E:\EAOP-worktree-c2-remediation`）  
> **受保护目录承诺**：本次整改 **0 修改** `platform/iam/`、`shared/iam_sdk/`、`apps/reconcilex/`、`apps/iam-admin/`、`apps/eaop-console/`、任何已有 Alembic 迁移文件及 `E:\ReconcileX` 原始备份。

---

## 一、交付物总清单

### 1.1 M3 Model Gateway 代码修复（C2R-02）
| 文件路径 | 变更类型 | 核心实现内容 |
| --- | :---: | --- |
| `ai/model-gateway/app/core/config.py` | 修改 | 新增 `HEALTH_CHECK_TIMEOUT_SECONDS`（默认 `2.0`）、`HEALTH_REQUIRE_REDIS`（可选布尔）、`DB_POOL_SIZE`、`DB_MAX_OVERFLOW`、`DB_POOL_TIMEOUT` 配置项 |
| `ai/model-gateway/app/core/db.py` | 修改 | 将连接池参数 `pool_size` / `max_overflow` / `pool_timeout`（非 SQLite 时）与 `pool_pre_ping=True` 接入 SQLAlchemy AsyncEngine，防范探针连接泄漏与假死连接 |
| `ai/model-gateway/app/routing/rate_limiter.py` | 修改 | 新增异步 `ping(timeout_seconds)` 与 `reset_client()`，异常时立即清理失效 Redis 连接池，确保 Redis 恢复后自动重建连接 |
| `ai/model-gateway/app/core/health.py` | 新增 | 实现 `check_database_ready()`、`check_redis_ready()`、`evaluate_readiness()`；采用 `asyncio.gather` 有界并发探查，严格将异常映射为固定脱敏原因码，绝不泄露 DSN/口令/JWT |
| `ai/model-gateway/app/main.py` | 修改 | `/health/live` 保持纯进程存活 200；`/health/ready` 调用 `evaluate_readiness()`，核心依赖异常返回 **`HTTP 503`** 与结构化 `checks` 载荷 |
| `ai/model-gateway/docker-compose.yml` | 修改 | 补充 `pids_limit: 256`、`stop_grace_period: 15s` 与解析 `/health/ready` JSON `status == "ready"` 的真实就绪探针 |
| `ai/model-gateway/tests/test_health_readiness_c2r02.py` | 新增 | 覆盖 C2R-02 全部 10 项测试场景（PG 正常/断开/恢复、Redis 正常/断开/恢复、PG+Redis 同断、连接池耗尽、并发探针、超时与零敏感信息泄露扫描） |

### 1.2 M4 Agent Engine 代码修复（C2R-02）
| 文件路径 | 变更类型 | 核心实现内容 |
| --- | :---: | --- |
| `ai/agent-engine/app/core/config.py` | 修改 | 新增 `HEALTH_CHECK_TIMEOUT_SECONDS`、`HEALTH_REQUIRE_REDIS`、`DB_POOL_SIZE`、`DB_MAX_OVERFLOW`、`DB_POOL_TIMEOUT` |
| `ai/agent-engine/app/core/db.py` | 修改 | 配置显式异步连接池边界（`pool_size`、`max_overflow`、`pool_timeout`、`pool_pre_ping=True`） |
| `ai/agent-engine/app/runtime/coordinator.py` | 修改 | 为 `RedisCoordinator` 新增 `ping(timeout_seconds)` 与 `reset_client()`，支持断连自愈且不影响非 Redis 内存协调器 |
| `ai/agent-engine/app/core/health.py` | 新增 | 统一结构化就绪检查核心，并发检测 PG16 `SELECT 1` + Redis `PING`，脱敏错误原因码并回传 `model_gateway` 与 `iam` 状态摘要 |
| `ai/agent-engine/app/main.py` | 修改 | 保持 `/health/live` 为无外部 I/O 的 200 探针；`/health/ready` 必要依赖失败时返回 **`HTTP 503`** |
| `ai/agent-engine/docker-compose.yml` | 修改 | 补充 `pids_limit: 256`、`stop_grace_period: 15s` 与 JSON 校验 `/health/ready` 探针 |
| `ai/agent-engine/tests/test_health_readiness_c2r02.py` | 新增 | 覆盖 M4 全部 10 项 C2R-02 健康检查与脱敏回归测试场景 |

### 1.3 生产候选蓝图与治理脚本（`infrastructure/docker/c2-remediation/`）
| 分类 | 文件路径 | 对应整改项 | 核心内容 |
| --- | --- | :---: | --- |
| 说明文档 | `infrastructure/docker/c2-remediation/README.md` | 总览 | 候选蓝图目录索引与生产保护红线声明 |
| Compose 蓝图 | `compose/docker-compose.phase3.c2r.yml` | C2R-02/03/04/05 | `eaop-ai-api`、`eaop-agent-api`、`eaop-console` 全套日志轮转、资源/PIDs 限额、`depends_on: service_healthy` 与 `/health/ready` 探针 |
| Compose 蓝图 | `compose/docker-compose.iam.c2r.yml` | C2R-03/04/05/08 | `eaop-iam-postgres`、`eaop-iam-redis`（Unix Socket + `uid=999,gid=1000` tmpfs + 零暴露探针）、`eaop-iam-api`（升级 `/health/ready`） |
| Compose 蓝图 | `compose/docker-compose.iam-admin.c2r.yml` | C2R-03/04/05/06 | `eaop-iam-admin` 挂载动态 DNS Nginx 候选配置、`/healthz` 探针、资源/日志上限 |
| Compose 蓝图 | `compose/docker-compose.reconcilex.c2r.yml` | C2R-03/04/05/06/07/08 | ReconcileX 全 9 个容器：统一 `${RECONCILEX_BACKEND_IMAGE}` 消除漂移、4× Worker `celery inspect ping`、Beat 进程+Broker 探针、实测驱动内存上限（`worker-reconcile 4096m`、其余 3 worker `1024m`）、动态 DNS Nginx、零暴露 Redis 探针 |
| Nginx 候选配置 | `nginx/reconcilex.nginx.hardened.conf` | C2R-06 | `resolver 127.0.0.11 valid=10s ipv6=off`、变量化 `proxy_pass`、`/healthz`、`403` 内部与 metrics 拦截、SSE + `Authorization`/`X-Trace-Id` 透传 |
| Nginx 候选配置 | `nginx/iam-admin.nginx.hardened.conf` | C2R-06 | `resolver 127.0.0.11 valid=10s ipv6=off`、`/iam-api/*` 前缀重写且保留 `$args`、`/healthz`、`403` 拦截 |
| Redis 零暴露方案 | `redis/eaop_redis_healthcheck.sh` | C2R-08 | 无参 `CMD` 探针脚本：内存读取 `/run/secrets/redis_healthcheck_pass` 并优先经 `/run/redis/redis.sock` 以 `eaop_healthcheck` 执行 `PING`，执行后立刻 `unset REDISCLI_AUTH` |
| Redis 配置文件 | `redis/redis-iam.c2r.conf`、`redis/redis-reconcilex.c2r.conf` | C2R-08 | 启用 `unixsocket /run/redis/redis.sock`（`600`）、`aclfile /usr/local/etc/redis/users.acl`、`maxmemory 256mb` + 混合持久化 |
| Redis ACL 模板 | `redis/users.iam.acl.template`、`redis/users.reconcilex.acl.template` | C2R-08 | 占位符哈希模板，定义仅具 `+ping` 权限的 `eaop_healthcheck` 用户并完整保留原有 DB/键前缀隔离策略（零真实口令） |
| 发布/漂移脚本 | `scripts/build_release_reconcilex.sh` | C2R-07 | 默认 `DRY_RUN=1`；支持 `--action verify-drift`（对比 6 容器 Image SHA）、`build`（不可变 `hybrid-<sha>` 构建）、`rollout`（先停 Beat 再依次重建） |
| 维护窗口脚本 | `scripts/apply_c2_remediation.sh` | C2R-10 | 默认 `DRY_RUN=1`；内置根分区 `< 80%` 门禁、16 容器修改前快照、4 波次发布计划；执行必须同时显式传入 `--execute --maintenance-ticket <ID>` |
| 非破坏回滚脚本 | `scripts/rollback_c2_remediation.sh` | C2R-10 | 默认 `DRY_RUN=1`；支持 `container`/`service`/`phase3-all`/`phase3-stop-only` 四种模式、项目白名单校验、目标镜像存在校验、严禁 `down -v`/`prune`/`rmi`、追加写入 `rollback_audit.log` |

### 1.4 审计与运维文档（6 份完整交付）
1. [docs/audit/EAOP-C2-REMEDIATION-BASELINE.md](../audit/EAOP-C2-REMEDIATION-BASELINE.md)（C2R-01 整改前只读基线）
2. [docs/ops/EAOP-C2-REMEDIATION-ARCHITECTURE.md](./EAOP-C2-REMEDIATION-ARCHITECTURE.md)（架构设计）
3. [docs/ops/EAOP-C2-REMEDIATION-IMPLEMENTATION.md](./EAOP-C2-REMEDIATION-IMPLEMENTATION.md)（本文档：实现说明）
4. [docs/ops/EAOP-C2-REMEDIATION-MAINTENANCE-PLAN.md](./EAOP-C2-REMEDIATION-MAINTENANCE-PLAN.md)（7 类问题逐项现网维护窗口变更蓝图）
5. [docs/ops/EAOP-C2-REMEDIATION-ROLLBACK-SOP.md](./EAOP-C2-REMEDIATION-ROLLBACK-SOP.md)（全场景回滚 SOP）
6. [docs/audit/EAOP-C2-REMEDIATION-ACCEPTANCE.md](../audit/EAOP-C2-REMEDIATION-ACCEPTANCE.md)（最终综合验收报告）

---

## 二、关键工程实现细节

### 2.1 M3/M4 `/health/ready` 脱敏与自愈状态机
- 当 `REDIS_URL` 非空或 `HEALTH_REQUIRE_REDIS=true` 时，Redis 视为**必要依赖**；仅当 `REDIS_URL` 为空且 `HEALTH_REQUIRE_REDIS=false`（本地纯单测模式）时允许降级为 `in_memory_fallback` 并维持就绪。
- 每次探针返回统一 JSON 结构（向后兼容旧版 `status` / `service` / `database` / `redis` 字段，同时新增详细结构化 `checks`）：
  ```json
  {
    "status": "degraded",
    "service": "EAOP-Model-Gateway",
    "database": "error",
    "redis": "ok",
    "checks": {
      "database": {"status": "error", "latency_ms": 2000.18, "reason": "timeout"},
      "redis": {"status": "ok", "latency_ms": 0.72, "required": true, "reason": null},
      "iam": {"mode": "jwks_cached", "configured": true}
    }
  }
  ```
- 当 `status != "ready"` 时，FastAPI 返回 `JSONResponse(status_code=503, content=payload)`，触发 Docker 容器进入 `unhealthy`，但因 `/health/live` 持续返回 `200` 且未崩溃退出，容器 `RestartCount` 保持为 `0`，杜绝数据库闪断导致的应用重启雪崩。

### 2.2 Compose 蓝图对现网数据卷与网络的只读绑定原则
全部 4 份候选 Compose 文件将所有既有数据卷（`reconcilex_pg_data`、`reconcilex_redis_data`、`reconcilex_shared_storage`、`reconcilex_cold_archive`、`reconcilex_duckdb_tmp`、`reconcilex_frontend_dist`、`eaop_iam_pg_data`、`eaop_iam_redis_data`）与既有网络（`eaop_iam_net`、`reconcilex_backend_net`、`reconcilex_frontend_net`）全部声明为 **`external: true`**，确保后续维护窗口重建容器时绝对复用原数据卷与原网络、零数据丢失。

### 2.3 脚本安全默认纪律（Dry-Run By Default）
全部 3 个运维脚本均强制遵守以下硬约束：
1. 默认 `DRY_RUN=1`，直接运行不执行任何容器写操作；
2. 禁止出现任何 `docker system prune`、`docker volume prune`、`docker image prune`、`docker compose down -v`、`docker rmi` 或 `alembic downgrade`；
3. `rollback_c2_remediation.sh` 内置 Compose 项目名白名单（`eaop-phase3|eaop-iam|eaop-iam-admin|reconcilex|eaop-c2*`），并在写入前强制校验目标回滚镜像在本地真实存在；
4. 所有变更前/回滚前后自动将容器 ID、镜像名、12 位 Image SHA、健康状态与 `RestartCount` 追加记录至审计日志文件。
