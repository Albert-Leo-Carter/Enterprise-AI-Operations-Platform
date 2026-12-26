# EAOP Phase 3.5 — C2-REMEDIATION 安全与可靠性整改架构设计（C2R-02 ～ C2R-08）

> **项目名称**：Enterprise AI Operations Platform（EAOP）  
> **专项阶段**：Phase 3.5 — `C2-REMEDIATION`  
> **特性分支**：`feature/phase35-docker-remediation`（基于 `feature/phase35-docker-reliability@1b4d923`）  
> **适用范围**：CentOS 虚拟机（`AI100`，Docker `26.1.4` / Compose `v2.27.1`，`4 vCPU` / `16,027 MiB RAM` / 根分区 `35G` 已用 `72%`）现网 4 个 Compose 项目共 **16 个常驻 EAOP 容器**  
> **架构纪律**：所有整改配置均以**生产候选蓝图（Candidate Blueprint）**与独立代码修复交付，仅在隔离测试环境 `eaop-c2r-test` 完成实机验证，未经单独维护窗口审批严禁触碰现网容器、数据卷、数据库、Redis 及宿主机 `/etc/docker/daemon.json`。

---

## 一、整改总体目标与架构全景

基于 `C2-01..C2-08`、`C2-T01..C2-T08` 及只读基线 [EAOP-C2-REMEDIATION-BASELINE.md](../../docs/audit/EAOP-C2-REMEDIATION-BASELINE.md) 暴露的 7 类现网架构缺陷，本专项采用「**代码根因修复 + 契约化健康探针 + 分级日志与资源硬护栏 + 动态服务发现 + 不可变统一镜像 + 零凭据暴露探针**」六维治理模型：

```mermaid
flowchart TB
  subgraph Edge["边缘接入层 (C2R-06 动态 Docker DNS)"]
    RXN["reconcilex-nginx\nresolver 127.0.0.11 valid=10s\n/healthz + 403 internal/metrics"]
    IAMA["eaop-iam-admin\nresolver 127.0.0.11 valid=10s\n/healthz + 403 internal/metrics"]
    CONS["eaop-console\nresolver 127.0.0.11 valid=10s\n/healthz + SSE + 403 guards"]
  end

  subgraph App["核心业务层 (C2R-02/03/04/05/07)"]
    M3["eaop-ai-api (M3)\n/health/live=200\n/health/ready=SELECT 1 + PING -> 503"]
    M4["eaop-agent-api (M4)\n/health/live=200\n/health/ready=SELECT 1 + PING -> 503"]
    IAPI["eaop-iam-api\n/health/ready (DB+Key+Redis)"]
    RXAPI["reconcilex-api\n统一镜像 hybrid-SHA"]
    RXW["4x reconcilex-worker-* + beat\n统一镜像 hybrid-SHA\nCelery inspect ping / beat broker probe"]
  end

  subgraph Data["状态与基础设施层 (C2R-05/08)"]
    IAMPG["eaop-iam-postgres\nPG16 1024m / 1.5 CPU / 256 PIDs"]
    IAMRD["eaop-iam-redis\nRedis 7 ACL eaop_healthcheck (+ping)\nUnix Socket + /run/secrets 零暴露"]
    RXPG["reconcilex-postgres\nPG16 1024m / 1.0 CPU / 256 PIDs"]
    RXRD["reconcilex-redis\nRedis 7 ACL eaop_healthcheck (+ping)\nUnix Socket + /run/secrets 零暴露"]
  end

  CONS -->|"/ai-api/ & /agent-api/"| M3
  CONS -->|"/agent-api/"| M4
  M4 -->|"HTTP/SSE"| M3
  IAMA -->|"/iam-api/"| IAPI
  RXN -->|"/api/ & /health/"| RXAPI
  M3 & M4 & IAPI --> IAMPG
  M3 & M4 & IAPI --> IAMRD
  RXAPI & RXW --> RXPG
  RXAPI & RXW --> RXRD
```

---

## 二、C2R-02：M3 / M4 健康检查根因修复架构

### 2.1 缺陷根因
- 原 `ai/model-gateway/app/main.py` 与 `ai/agent-engine/app/main.py` 的 `/health/ready` 捕获数据库异常后仅在响应体写入 `"database": "error"`，却依然返回 **`HTTP 200`**，导致 Docker `HEALTHCHECK` 与反向代理无法感知数据库故障（假健康）。
- 对 Redis 仅判断 `bool(settings.REDIS_URL)` 并静态输出 `"configured"`，**未执行真实 `PING`**；且 Redis 客户端未处理瞬断后死连接重建。

### 2.2 Liveness 与 Readiness 严格边界
| 探针类型 | 路由 | 语义职责 | 依赖检查范围 | 异常行为 | 禁止事项 |
| --- | --- | --- | --- | --- | --- |
| **Liveness（存活）** | `GET /health/live` | 仅判断 ASGI 进程与事件循环存活 | **无外部 I/O** | 仅进程卡死或退出时失败 | 禁止探查 PG/Redis，防止短暂依赖抖动引发容器重启风暴 |
| **Readiness（就绪）** | `GET /health/ready` | 判断实例能否承接实时流量 | 并发执行 PG16 `SELECT 1` + 真实 Redis `PING`（已配置 `REDIS_URL` 或 `HEALTH_REQUIRE_REDIS=true` 时） | 任一必要依赖失败立即返回 **`HTTP 503`**，使 Docker 标记 `unhealthy` 但保持 `RestartCount=0` | 禁止在响应中暴露 DSN、Redis 口令、JWT、原始异常栈 |

### 2.3 连接池安全与防泄露设计
1. **超时有界并发**：新增 `app/core/health.py`，使用 `asyncio.gather()` 并发执行数据库与 Redis 探针，单次上限由 `HEALTH_CHECK_TIMEOUT_SECONDS`（默认 `2.0s`）严格包裹，避免 PG 与 Redis 同时不可用时串行叠加超时。
2. **连接池自愈防泄露**：
   - PG16 使用 `async with get_engine().connect() as conn: await conn.execute(text("SELECT 1"))` 配合 `pool_pre_ping=True` 与可配置 `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` / `DB_POOL_TIMEOUT`，无论超时或断连均自动归还/销毁坏连接；连接池耗尽归类为 `pool_exhausted`（不泄露堆栈）。
   - Redis 探针复用现有异步客户端（M3 `RedisRateLimiter`、M4 `RedisCoordinator`），在 `ping()` 超时、连接失败或认证失败时主动调用 `reset_client()` 关闭并重置旧连接池，确保 Redis 恢复后下一次探针立即新建可用连接并自动恢复 `HTTP 200` + `healthy`。
3. **结构化脱敏响应**：响应体仅返回固定枚举原因码（`timeout`、`pool_exhausted`、`auth_error`、`connection_error`、`dependency_error`、`not_configured`）与延迟毫秒数 `latency_ms`，并在 IAM 节点仅报告 `mode` 与 `configured` 布尔值，绝不回显 URL、口令、Token 或原始异常消息。

---

## 三、C2R-03：16 个 EAOP 容器差异化 HEALTHCHECK 规范

严禁对所有容器套用统一探针；按角色类型（业务 API、静态网关 Nginx、Celery Worker、Celery Beat、PG16、Redis 7）分别定义探测目标、周期、超时与冷启动宽限期：

| 服务角色 | 目标容器 | 探针命令策略 | `interval` | `timeout` | `retries` | `start_period` |
| --- | --- | --- | :---: | :---: | :---: | :---: |
| **AI 业务 API** | `eaop-ai-api`、`eaop-agent-api` | HTTP `GET /health/ready` 并校验 `status == "ready"`（JSON 解析） | `15s` | `5s` | `3` | `20s` |
| **核心业务 API** | `eaop-iam-api`、`reconcilex-api` | 由原 `/health/live` 升级为 `GET /health/ready` 并校验 `status == "ready"` | `15s` | `5s` | `3` | `20s` |
| **前端/网关 Nginx** | `eaop-console`、`eaop-iam-admin`、`reconcilex-nginx` | 本地 `wget -q -O /dev/null http://127.0.0.1/healthz`（专用静态健康端点，绕开 SPA 兜底） | `20s` | `5s` | `3` | `10s` |
| **Celery Worker** | `reconcilex-worker-{ingest,reconcile,ai,reverify}` | `celery -A app.tasks.celery_app:celery_app inspect ping -d <role>@$$HOSTNAME --timeout=5 \| grep -q pong`（验证真实 Worker 进程与 Broker 双向响应） | `30s` | `10s` | `3` | `25s` |
| **Celery Beat** | `reconcilex-celery-beat` | 校验 `/proc/[0-9]*/cmdline` 中 `celery beat` 调度进程存活 + `celery_app.connection().ensure_connection(timeout=3)` 验证 Broker 连通 | `30s` | `8s` | `3` | `20s` |
| **PostgreSQL 16** | `reconcilex-postgres`、`eaop-iam-postgres` | `pg_isready -U postgres -d <db>` 真实数据库连接就绪探测 | `15s` | `5s` | `5` | `15s` |
| **Redis 7** | `reconcilex-redis`、`eaop-iam-redis` | `["CMD", "/usr/local/bin/eaop_redis_healthcheck.sh"]`（Unix Socket + 最小权限 `eaop_healthcheck` ACL 真实 `PING`） | `15s` | `5s` | `5` | `10s` |

---

## 四、C2R-04：Docker 日志轮转治理与审计留存架构

### 4.1 现状评估与分级预算
基线只读盘点显示：现网 16 个 EAOP 容器 **16/16 未配置 `LogOpt`**（`LogOpt={}`），4 天累计日志 `10.95 MB`（`98,176` 行），而根分区 `/dev/sda2` 使用率已达 **`72%`**（仅余 `9.2 GB`）。若出现死循环报错或恶意请求，单容器无上限 `json-file` 日志可在数小时内打满宿主机磁盘导致 PG16 拒绝写入。

按业务审计价值与历史日志速率实施二级预算：

| 日志梯队 | `driver` | `max-size` | `max-file` | 单容器上限 | 归属容器（数量） | 梯队总上限 |
| --- | --- | :---: | :---: | :---: | --- | :---: |
| **High（高优先级业务与高吞吐组件）** | `json-file` | `10m` | `5` | `50 MB` | `eaop-iam-api`、`eaop-ai-api`、`eaop-agent-api`、`reconcilex-api`、`reconcilex-worker-ingest`、`reconcilex-worker-reverify`、`reconcilex-celery-beat`（**7 个**） | **350 MB** |
| **Standard（网关、低日志 Worker、DB、Redis）** | `json-file` | `10m` | `3` | `30 MB` | `eaop-console`、`eaop-iam-admin`、`reconcilex-nginx`、`reconcilex-worker-reconcile`、`reconcilex-worker-ai`、`eaop-iam-postgres`、`eaop-iam-redis`、`reconcilex-postgres`、`reconcilex-redis`（**9 个**） | **270 MB** |
| **EAOP 16 容器硬上限合计** | `json-file` | — | — | — | **16 个常驻容器** | **`620 MB`**（仅占当前 `9.2 GB` 可用空间的 `6.7%`） |

### 4.2 审计安全留存与兼容性说明
1. **关键安全审计事件不依赖容器 stdout**：IAM 认证审计、M3 模型调用日志与密钥访问审计（`ai_model_call_logs`、`ai_key_access_audits`）、M4 Agent 执行事件与工具调用审计（`agent_run_events`、`agent_tool_calls`）均持久化于 PostgreSQL 16 的 **Append-Only 触发器保护表**，容器日志轮转绝不丢失合规审计记录。
2. **驱动兼容性**：Docker Server `26.1.4` 原生支持 `json-file` 的 `max-size` 与 `max-file` 参数，同时完全兼容 `docker logs`、`promtail`/`fluent-bit`（C4 可观测性阶段将接入外部日志采集）。
3. **日志异常告警设计**（待 C4 接入 Prometheus / Alertmanager，现网维护窗口前可由 cron 只读巡检兜底）：
   - 单容器 5 分钟日志增量 `> 10 MB`（触发一次轮转）→ **Warning**；
   - `/var/lib/docker/containers/*/*-json.log` 总占用 `> 1.0 GB` 或根分区 `/` 使用率 `>= 80%` → **Critical**；
   - 5 分钟内 `ERROR`/`CRITICAL` 关键字计数 `> 100` → **Warning**。
4. **生效前提声明**：修改 Compose 文件仅代表「配置已实现」；Docker 引擎的 `logging` 配置仅在容器重建（`docker compose up -d --force-recreate`）后生效。当前状态严格区分：**配置已实现（Done） / 隔离容器已验证（PASS） / 现网容器已部署（NOT EXECUTED）**。

---

## 五、C2R-05：基于实测峰值的 CPU、内存与 PIDs 资源限额架构

### 5.1 为什么禁止统一设置 `512m`
基线 `docker stats` 实测数据表明：`reconcilex-worker-reverify`（`514.8 MiB`）、`reconcilex-worker-ingest`（`502.4 MiB`）、`reconcilex-worker-ai`（`494.1 MiB`）在静态空闲态即已逼近或超过 `512 MiB`（Python 3.12 + Celery `prefork -c 4` 多进程模型），`reconcilex-api`（`uvicorn --workers 2`）常驻 `398.1 MiB`。若盲目统一限制 `512m`，维护窗口启动瞬间即会触发 OOMKill！

### 5.2 16 个容器逐项资源预算表
宿主机容量：`4 vCPU`、`16,027 MiB RAM`（可用 `9,563 MiB`，Swap `4,095 MiB` 已用 `0`），当前 16 容器稳态合计约 `3,056 MiB`。

| # | 容器名 | 实测稳态 (`Mem / PIDs`) | 目标 `cpus` | 目标 `mem_limit` | 目标 `pids_limit` | `stop_grace_period` | 计算依据与多进程/数据库冗余说明 |
| ---: | --- | --- | :---: | :---: | :---: | :---: | --- |
| 1 | `reconcilex-postgres` | `60.2 MiB` / `12` | `1.0` | `1024m` | `256` | `30s` | PG16 `shared_buffers` + `work_mem` + 并发连接与备份子进程缓冲 |
| 2 | `reconcilex-redis` | `12.8 MiB` / `6` | `0.5` | `512m` | `128` | `15s` | 按 `2 × maxmemory (256mb)` 预留 RDB/AOF `fork` Copy-on-Write 内存 |
| 3 | `reconcilex-api` | `398.1 MiB` / `22` | `1.0` | `1024m` | `128` | `20s` | 2× Uvicorn workers（每 worker ~200 MiB）+ 2.5× 峰值导出/上传冗余 |
| 4 | `reconcilex-nginx` | `3.8 MiB` / `5` | `0.5` | `128m` | `128` | `10s` | 静态资源 + 200m 上传流式代理，5 worker 进程轻量运行 |
| 5 | `reconcilex-worker-reconcile` | `305.2 MiB` / `4` | `2.0` | `4096m` | `128` | `60s` | 保持原 `4 GiB` 上限，承载 DuckDB 内存型大规模对账计算（`-c 2`） |
| 6 | `reconcilex-worker-ai` | `494.1 MiB` / `6` | `1.0` | `1024m` | `128` | `30s` | Celery `-c 4` prefork 稳态 `494 MiB`，预留 2× 峰值并发分析空间 |
| 7 | `reconcilex-worker-reverify` | `514.8 MiB` / `6` | `1.0` | `1024m` | `128` | `30s` | Celery `-c 4` prefork 稳态 `515 MiB`，冷归档复核 2× 空间 |
| 8 | `reconcilex-worker-ingest` | `502.4 MiB` / `6` | `1.0` | `1024m` | `128` | `30s` | Celery `-c 4` prefork 稳态 `502 MiB`，文件解析入库 2× 空间 |
| 9 | `reconcilex-celery-beat` | `187.2 MiB` / `5` | `0.5` | `512m` | `64` | `20s` | 单进程定时调度器，2.7× 冗余；64 PIDs 防子进程泄露 |
| 10 | `eaop-iam-postgres` | `157.4 MiB` / `28` | `1.5` | `1024m` | `256` | `30s` | 承载 `eaop_iam` + `eaop_ai` 双核心库，高并发鉴权/RLS 查询预留充足内存 |
| 11 | `eaop-iam-redis` | `7.5 MiB` / `6` | `0.5` | `512m` | `128` | `15s` | 共享 DB 0/1/2（IAM 吊销 + M3 限流 + M4 锁），`2 × 256mb` CoW 冗余 |
| 12 | `eaop-iam-api` | `207.2 MiB` / `14` | `1.0` | `512m` | `128` | `15s` | 稳态 `207 MiB`，2.5× 并发登录与 JWKS 签发峰值余量 |
| 13 | `eaop-iam-admin` | `3.8 MiB` / `5` | `0.5` | `128m` | `128` | `10s` | 纯前端静态 Nginx + `/iam-api/` 反向代理 |
| 14 | `eaop-ai-api` | `83.5 MiB` / `5` | `1.0` | `512m` | `256` | `15s` | 保留原 `512m / 1.0 CPU`，补齐 `pids_limit: 256` 支持并发异步连接与 SSE |
| 15 | `eaop-agent-api` | `114.3 MiB` / `6` | `1.5` | `768m` | `256` | `15s` | 保留原 `768m / 1.5 CPU`，补齐 `pids_limit: 256` 支撑 ReAct 工具调用 |
| 16 | `eaop-console` | `4.0 MiB` / `5` | `0.5` | `128m` | `128` | `10s` | 保留原 `128m / 0.5 CPU`，补齐 `pids_limit: 128` |
| **合计** | **16 个 EAOP 容器** | **`3,056 MiB` 稳态** | 软配额共享 4 vCPU | **`14,080 MiB` (`13.75 GiB`)** | — | — | **硬限额总和 < 宿主机 `16,027 MiB` 物理内存**，且零新增大镜像（磁盘稳态 `72%`） |

### 5.3 OOM 与资源告警策略
- 内存使用率达到容器 `mem_limit` 的 **`80%`** 持续 5 分钟 → **Warning**；达到 **`90%`** → **Critical**；
- `container_oom_events_total` 或 `docker inspect .State.OOMKilled == true` 发生任意 1 次 → **Critical**（立即触发容器内存画像复盘，禁止盲目放开上限）；
- 容器 `PIDs` 使用率超过 `pids_limit` 的 **`75%`** → **Warning**（排查线程/子进程泄露）。

---

## 六、C2R-06：Nginx 动态 Docker DNS 解析架构

### 6.1 风险与整改要点
- 现网 `reconcilex-nginx` 与 `eaop-iam-admin` 使用静态 `proxy_pass http://api:8000` / `proxy_pass http://eaop-iam-api:8090/`。Nginx 仅在启动或 reload 时解析一次上游 IP；当上游业务容器重建获取新桥接 IP 时，未重启的 Nginx 会持续转发至失效旧 IP 并返回 `502 Bad Gateway` / `504`。
- `apps/eaop-console/nginx.conf` 已采用 `resolver 127.0.0.11 valid=10s ipv6=off` + 变量型 `proxy_pass`，本次将其作为统一基线推广至 `reconcilex-nginx` 与 `eaop-iam-admin` 的候选配置中（**不覆盖原始 `apps/*/nginx.conf`**）：
  1. 在 `server` 块声明 `resolver 127.0.0.11 valid=10s ipv6=off;`；
  2. 使用 `set $rx_api_upstream http://api:8000; proxy_pass $rx_api_upstream;`（ReconcileX 保留完整 `/api/...` 路径与查询参数），以及 `set $iam_admin_upstream http://eaop-iam-api:8090; rewrite ^/iam-api/(.*)$ /$1 break; proxy_pass $iam_admin_upstream;`（IAM Admin 剥离 `/iam-api/` 前缀且完整保留原始 `$args` 查询参数）；
  3. 显式透传 `Authorization`、`X-Trace-Id`、`X-EAOP-App-Id`、`Host`、`X-Real-IP`、`X-Forwarded-For`、`X-Forwarded-Proto`；
  4. 启用 `proxy_http_version 1.1; proxy_set_header Connection ""; proxy_buffering off; proxy_cache off;` 保障 SSE 流式长连接；
  5. 保留/补强 `location = /healthz` 专用健康端点，并对 `/metrics`、`/internal/`、`/api/v1/internal/`、`/iam-api/metrics`、`/iam-api/internal/`、`/iam-api/api/v1/internal/` 实施 `403` 强制拦截；绝不改写或伪造 `X-Tenant-Id`，维持跨租户强隔离。

---

## 七、C2R-07：ReconcileX Worker 镜像漂移治理架构

### 7.1 漂移根因与兼容性结论
只读深入核验（[EAOP-C2-REMEDIATION-BASELINE.md](../../docs/audit/EAOP-C2-REMEDIATION-BASELINE.md) 第 5.3 节）证实：
- `reconcilex-api` 运行 `7f792666f282`（由 `apps/reconcilex/docker-compose.iam-hybrid.yml` 通过 `Dockerfile.hybrid` 构建，含 `0005_add_iam_identity_mapping.py`、`app/core/iam_bridge.py`、`vendor/iam_sdk` 与更新后的 `app/models/tenant.py`）。
- 4 个 `reconcilex-worker-*` 与 `reconcilex-celery-beat` 仍停留在无标签旧镜像 `8be00a1e5918`，直接原因是原 Hybrid Compose override 仅覆盖了 `migrate` 和 `api`。
- **兼容性核查结果**：两版本在 Python (`3.12.16`)、9 个核心依赖包（FastAPI / SQLAlchemy / Celery 5.7.0 / Redis 8.2.1 / DuckDB 2.0.1 / Alembic 1.20.1 等）与 Celery 序列化/可靠性配置（`task_serializer=json`、`result_serializer=json`、`accept_content=['json']`、`task_acks_late=True`、`task_reject_on_worker_lost=True`、`worker_prefetch_multiplier=1`）上完全一致。

### 7.2 统一发布与幂等/防重架构
1. **不可变版本标签**：弃用可变 `:1.0.0` 覆盖模式，由 `build_release_reconcilex.sh` 基于 `Dockerfile.hybrid` + `--build-context iam_sdk=...` 构建唯一带 `org.opencontainers.image.revision=<git_sha>` 标签的不可变镜像 `reconcilex-backend:hybrid-<git_sha>`。
2. **单变量强制对齐**：`docker-compose.reconcilex.c2r.yml` 对 `api`、`worker-ingest`、`worker-reconcile`、`worker-ai`、`worker-reverify`、`celery-beat` 全部引用同一个必填变量 `${RECONCILEX_BACKEND_IMAGE:?...}`，从编排层彻底杜绝「只升 API 不升 Worker」的漂移路径。
3. **防重复消费与 Beat 单例纪律**：发布前先执行 `stop celery-beat` 防止双 Beat 实例重复投递定时任务；随后按 `api -> 4× workers -> celery-beat` 顺序滚动重建；Celery Worker 具备 `stop_grace_period: 30s..60s`（保障 `acks_late` 任务优雅完成或安全重入队，结合业务任务幂等键防重复执行），最后自动运行 `verify-drift` 校验 6 容器 `Image SHA` 100% 一致。

---

## 八、C2R-08：Redis 7 零凭据暴露健康探针与最小权限 ACL 架构

### 8.1 暴露路径审计
- `reconcilex-redis` 原探针 `redis-cli -a <password> ping` 在 **3 个路径**暴露明文主密码：`docker inspect .Config.Healthcheck`、`docker events`（每 10 秒 `exec_create`）、以及探针执行瞬间的容器 `/proc/<pid>/cmdline`（`ps aux`）。
- `eaop-iam-redis` 原探针 `REDISCLI_AUTH="<password>" redis-cli ping` 虽避开了 `-a` 命令行参数，但因 Compose 将明文密码直接插值写入 `Healthcheck.Test`，仍完整暴露于 `docker inspect` 与 `docker events`。

### 8.2 零暴露最小权限设计
1. **专用最小权限 ACL 用户**：在 `users.iam.acl.template` 与 `users.reconcilex.acl.template` 中定义独立用户：
   ```text
   user eaop_healthcheck on #<sha256_hash> resetkeys resetchannels -@all +ping
   ```
   仅允许执行 `PING` 一条命令，禁止访问任意键、频道、订阅、`INFO`、`KEYS`、`CONFIG`、`ACL`、`FLUSHDB` 等全部读写与管理命令。
2. **本地受保护 Unix Socket + 宿主机只读 Secret 文件**：
   - `redis-iam.c2r.conf` 与 `redis-reconcilex.c2r.conf` 启用 `unixsocket /run/redis/redis.sock`（`unixsocketperm 600`），挂载 `tmpfs: /run/redis:uid=999,gid=1000,mode=0700`（严格匹配 `redis:7-alpine` 实测 `id redis` = `uid=999(redis) gid=1000(redis)`）。
   - 容器 `HEALTHCHECK` 固定为 `["CMD", "/usr/local/bin/eaop_redis_healthcheck.sh"]`（**零口令插值**）。
   - 脚本运行时仅在子 shell 内存读取受保护只读文件 `/run/secrets/redis_healthcheck_pass` 赋值临时环境变量 `REDISCLI_AUTH`，通过 Unix Socket 执行 `redis-cli -s /run/redis/redis.sock --user eaop_healthcheck --no-auth-warning ping` 后立即 `unset REDISCLI_AUTH`。
3. **现网 DB 隔离与零密码变更保证**：
   - 保留 `eaop-iam-redis` 既有 `DB 0`（IAM 吊销）/ `DB 1`（M3 限流）/ `DB 2`（M4 并发锁）与 `reconcilex-redis` 既有 `DB 0/1/2/3`（Celery Broker/Result/Cache）全部隔离；
   - 保留 `default` 及所有既有业务账户原密码的 SHA-256 哈希，不修改现网任何业务密码，不在未经审批时重启现网 Redis。
