# EAOP Phase 3.5 — C2-REMEDIATION 整改前只读基线核查报告（C2R-01）

> **项目名称**：Enterprise AI Operations Platform（EAOP）  
> **专项阶段**：Phase 3.5 — `C2-REMEDIATION`（现网 Docker 安全与可靠性整改专项）  
> **工作分支**：`feature/phase35-docker-remediation`（独立 Git Worktree `E:\EAOP-worktree-c2-remediation`，基于 `feature/phase35-docker-reliability@1b4d923` 创建）  
> **基线采集时间**：`2026-12-26T01:59:06Z`（北京时间 `2026-12-26 09:59:06 CST`）  
> **操作纪律**：本阶段对 CentOS 现网环境 **100% 只读采集**，零容器变更、零配置写入、零重启、零清理。

---

## 一、并发协调与 Git 基线核查（C2R-01.1 ～ C2R-01.4）

| 检查项 | 实测状态 | 判定 |
| --- | --- | --- |
| 并发窗口核查 | 检测到另一会话 `349e12bb-79b2-4c82-9a25-d4c494908b4f` 在主工作区 `E:\Enterprise-AI-Operations-Platform`（分支 `feature/phase35-pg16-reliability`）处于 `RUN_STATE_RUNNING`；经批准采用**独立 Git Worktree**（`E:\EAOP-worktree-c2-remediation`）物理隔离，零共享工作区冲突 | **PASS** |
| 新分支唯一性核验 | 创建前执行 `git ls-remote --heads origin` 核实本地与远端均不存在 `feature/phase35-docker-remediation` | **PASS** |
| 前序 C2 提交完整保留 | `f61011d`、`d5e0eeb`、`b0da575`、`1b4d923` 全部完整保留在 `feature/phase35-docker-reliability` 及当前分支祖先链中 | **PASS** |
| 受保护分支基线 | `develop == origin/develop == fb57606fd6169088184e866c9fd4f90ce9922a30`；`main == origin/main == 4298f60e816d568df119ab3160ce5a4eb67cb9b8` | **PASS** |
| 远端同步差异备注 | `feature/phase35-docker-reliability` 本地为 `1b4d923`（领先远端 `b0da575` 1 个提交）；本分支继承 `1b4d923` 全量成果，不覆盖、不强制推送任何已有分支 | **PASS** |
| 独立工作区洁净度 | 创建 `E:\EAOP-worktree-c2-remediation` 后初始工作区 100% 干净（零未跟踪、零冲突） | **PASS** |
| 原始备份完整性 | `E:\ReconcileX` 存在且完好（`Test-Path = True`），严禁触碰 | **PASS** |

---

## 二、CentOS 虚拟机与 Docker 引擎基线（只读）

- **宿主机**：主机名 `AI100`，CentOS 7（`Linux 3.10.0-1160.el7.x86_64`），`4 vCPU`，运行 `4 days 18h`，负载 `0.06, 0.15, 0.31`。
- **内存与交换区**：物理内存 `16,027 MiB`（已用 `6,024 MiB`，可用 **`9,563 MiB`**）；Swap `4,095 MiB`（已用 **`0 MiB`**）。
- **磁盘分区**：
  - `/dev/sda2`（`/`）：容量 `35G`，已用 `24G`，可用 **`9.2G`（`72%`）**（注：低于 75% 预警线，但须严控日志与镜像增量）。
  - `/dev/sda1`（`/boot`）：容量 `976M`，已用 `139M`，可用 `770M`（`16%`）。
- **Docker 引擎**：Server **`26.1.4`**，Compose **`v2.27.1`**，`StorageDriver=overlay2`，`CgroupDriver=cgroupfs`（cgroup v1），`LoggingDriver=json-file`，`LiveRestoreEnabled=false`。
- **systemd 服务状态**：`docker.service = enabled / active`；`containerd.service = disabled / active`（由 `docker.service` `Wants=` 拉起）。
- **`/etc/docker/daemon.json`**：仅配置了 `registry-mirrors`，**未配置全局 `log-opts`、`live-restore`、`default-ulimits`**。
- **资产总账（`docker system df`）**：
  - `Images = 37`（25 活跃，`8.777 GB`，可回收 `2.582 GB` — 严禁清理）
  - `Containers = 33`（`23` 运行 = 16 EAOP + 7 非 EAOP；`10` 停止 = 3 EAOP 一次性 + 7 非 EAOP，`248.2 MB`）
  - `Local Volumes = 36`（13 活跃，`3.588 GB` — 严禁清理）
  - `Networks = 16`（严禁清理）
  - `Build Cache = 152`（`307.2 MB` — 严禁清理）

---

## 三、现网 16 个 EAOP 常驻容器全维基线（C2R-01.5 ～ C2R-01.7）

| # | Compose 项目 | 容器名 | Container ID | Image Tag / SHA (12位) | `RC` | `StartedAt` (UTC) | `Health` | 实时 `CPU / Mem / PIDs` | `RestartPolicy` / `LogOpt` | 当前限额 (`Mem / CPU / PIDs`) |
| ---: | --- | --- | --- | --- | ---: | --- | --- | --- | --- | --- |
| 1 | `reconcilex` | `reconcilex-postgres` | `78864d2e65fd` | `postgres:16-bookworm` (`2124713147eb`) | `0` | `2026-12-21T07:58:21Z` | `healthy` | `0.00%` / `60.21 MiB` / `12` | `unless-stopped` / `{}` | 无 / 无 / 无 |
| 2 | `reconcilex` | `reconcilex-redis` | `a680e74948d5` | `redis:7-alpine` (`4df5c34dc412`) | `0` | `2026-12-21T07:58:22Z` | `healthy` | `0.63%` / `12.84 MiB` / `6` | `unless-stopped` / `{}` | 无 / 无 / 无 |
| 3 | `reconcilex` | `reconcilex-api` | `0add17bb9c1d` | `reconcilex-backend:1.0.0` (`7f792666f282`) | `0` | `2026-12-22T10:51:40Z` | `healthy` | `0.72%` / `398.1 MiB` / `22` | `unless-stopped` / `{}` | 无 / 无 / 无 |
| 4 | `reconcilex` | `reconcilex-nginx` | `48c0ebf19b79` | `nginx:1.27-alpine` (`6769dc3a703c`) | `0` | `2026-12-21T13:55:42Z` | **`none`** | `0.00%` / `3.75 MiB` / `5` | `unless-stopped` / `{}` | 无 / 无 / 无 |
| 5 | `reconcilex` | `reconcilex-worker-reconcile` | `e6e30ab7eb0e` | `reconcilex-backend:1.0.0` (`8be00a1e5918`) | `0` | `2026-12-21T13:52:52Z` | **`none`** | `0.11%` / `305.2 MiB` / `4` | `unless-stopped` / `{}` | `4 GiB` / 无 / 无 |
| 6 | `reconcilex` | `reconcilex-worker-ai` | `dcac4e174c60` | `reconcilex-backend:1.0.0` (`8be00a1e5918`) | `0` | `2026-12-21T13:52:52Z` | **`none`** | `0.11%` / `494.1 MiB` / `6` | `unless-stopped` / `{}` | 无 / 无 / 无 |
| 7 | `reconcilex` | `reconcilex-worker-reverify` | `e03f7230ba57` | `reconcilex-backend:1.0.0` (`8be00a1e5918`) | `0` | `2026-12-21T13:52:52Z` | **`none`** | `0.12%` / `514.8 MiB` / `6` | `unless-stopped` / `{}` | 无 / 无 / 无 |
| 8 | `reconcilex` | `reconcilex-worker-ingest` | `ea171e68b6d8` | `reconcilex-backend:1.0.0` (`8be00a1e5918`) | `0` | `2026-12-21T13:52:52Z` | **`none`** | `0.15%` / `502.4 MiB` / `6` | `unless-stopped` / `{}` | 无 / 无 / 无 |
| 9 | `reconcilex` | `reconcilex-celery-beat` | `4c5fd37c8c17` | `reconcilex-backend:1.0.0` (`8be00a1e5918`) | `0` | `2026-12-21T13:52:52Z` | **`none`** | `0.00%` / `187.2 MiB` / `5` | `unless-stopped` / `{}` | 无 / 无 / 无 |
| 10 | `eaop-iam` | `eaop-iam-postgres` | `3c52f42d1031` | `postgres:16-bookworm` (`2124713147eb`) | `0` | `2026-12-22T03:33:29Z` | `healthy` | `0.00%` / `157.4 MiB` / `28` | `unless-stopped` / `{}` | 无 / 无 / 无 |
| 11 | `eaop-iam` | `eaop-iam-redis` | `557b344b8d28` | `redis:7-alpine` (`4df5c34dc412`) | `0` | `2026-12-22T03:05:44Z` | `healthy` | `0.48%` / `7.47 MiB` / `6` | `unless-stopped` / `{}` | 无 / 无 / 无 |
| 12 | `eaop-iam` | `eaop-iam-api` | `ce0762148d52` | `eaop-iam-iam-api` (`4719afa11bac`) | `0` | `2026-12-22T11:37:08Z` | `healthy` | `0.71%` / `207.2 MiB` / `14` | `unless-stopped` / `{}` | 无 / 无 / 无 |
| 13 | `eaop-iam-admin` | `eaop-iam-admin` | `d64cc1cfb5fd` | `eaop-iam-admin-iam-admin` (`41800b1720a3`) | `0` | `2026-12-22T12:29:29Z` | `healthy` | `0.00%` / `3.82 MiB` / `5` | `unless-stopped` / `{}` | 无 / 无 / 无 |
| 14 | `eaop-phase3` | `eaop-ai-api` | `237c04a8a75e` | `eaop-ai-api:phase3-95cfcca` (`4a6bc4297fc4`) | `0` | `2026-12-25T12:32:57Z` | `healthy` | `0.23%` / `83.51 MiB` / `5` | `unless-stopped` / `{}` | `512m` / `1.0` / 无 |
| 15 | `eaop-phase3` | `eaop-agent-api` | `a6d64e530127` | `eaop-agent-api:phase3-0e98dcb` (`8e5255a84a29`) | `0` | `2026-12-25T12:58:05Z` | `healthy` | `0.26%` / `114.3 MiB` / `6` | `unless-stopped` / `{}` | `768m` / `1.5` / 无 |
| 16 | `eaop-phase3` | `eaop-console` | `f20a84b0d61e` | `eaop-console:phase3-95cfcca` (`00218d0b0804`) | `0` | `2026-12-25T12:33:32Z` | `healthy` | `0.00%` / `3.97 MiB` / `5` | `unless-stopped` / `{}` | `128m` / `0.5` / 无 |

*(注：3 个一次性已退出 EAOP 容器保持完好：`reconcilex-migrate` `a322624e56ff`、`reconcilex-frontend-builder` `9c6f91c1e6c7`、`eaop-iam-migrate` `3fd5df442b29`，均为 `Exited (0)`、`restart=no`。16 个常驻容器合计实时内存占用约 `3,056 MiB` ≈ `3.0 GiB`。)*

---

## 四、数据卷（36 个）、网络（16 个）与实时业务探针（C2R-01.8 ～ C2R-01.9）

### 4.1 数据卷与网络盘点（全部保留，0 变更）
- **EAOP 核心数据卷（8 个）**：`reconcilex_pg_data`、`reconcilex_redis_data`、`reconcilex_shared_storage`、`reconcilex_cold_archive`、`reconcilex_frontend_dist`、`reconcilex_duckdb_tmp`、`eaop_iam_pg_data`、`eaop_iam_redis_data`。
- **其余 28 个数据卷**：10 个非 EAOP 明确归属卷（`ai-talent-local_*`、`cbp-window*`、SearXNG 缓存）+ 18 个历史/匿名卷（`mysql_data`、`neo4j_*` 等），合计 **36 个**完整不动。
- **Docker 网络（16 个）**：EAOP 4 个（`eaop_iam_net`、`reconcilex_backend_net`、`reconcilex_frontend_net`、`reconcilex_default`）+ 内置 3 个（`bridge`、`host`、`none`）+ 非 EAOP 9 个（`ai-talent-local_default`、`cbp-window-read-models_default`、`crossborder-workbench`、`docker_default`、`docker_milvus-network`、`docker_ssrf_proxy_network`、`fastapi_net`、`milvus`、`searxng_default`）。

### 4.2 现网业务探针基线（8 / 8 `HTTP 200`）
- `GET http://127.0.0.1:8088/health/live` → `HTTP 200` (`{"status":"alive","service":"ReconcileX"}`)
- `GET http://127.0.0.1:8088/health/ready` → `HTTP 200` (`{"status":"ready","service":"ReconcileX","database":"ok","redis":"ok"}`)
- `GET http://127.0.0.1:8090/health/ready` → `HTTP 200` (`{"status":"ready","service":"EAOP-IAM","database":"ok","signing_key":"ok","redis":"ok"}`)
- `GET http://127.0.0.1:8091/healthz` → `HTTP 200` (`ok`)
- `GET http://127.0.0.1:8095/health/ready` → `HTTP 200` (`{"status":"ready","service":"EAOP-Model-Gateway","database":"ok","redis":"configured"}`)
- `GET http://127.0.0.1:8096/health/live` → `HTTP 200` (`{"status":"alive","service":"EAOP-Agent-Engine"}`)
- `GET http://127.0.0.1:8096/health/ready` → `HTTP 200` (`{"status":"ready","service":"EAOP-Agent-Engine","database":"ok","redis":"configured","model_gateway":"http://eaop-ai-api:8095"}`)
- `GET http://127.0.0.1:8092/healthz` → `HTTP 200` (`ok`)

---

## 五、日志量、密钥泄露与镜像漂移只读核查（C2R-01.10 & 问题 1–7 基线定位）

### 5.1 16 容器日志体量与日志内容密钥扫描
16 个容器总累计日志约 **`10.95 MB`**（98,176 行），运行态日志正则扫描（`Bearer eyJ`、`PRIVATE KEY`、`sk-*`、`POSTGRES_PASSWORD=`、`REDIS_PASSWORD=`、`GATEWAY_ENCRYPTION_KEYS=`）**全量 `0` 命中**：
- 高日志量梯队（4 天累计 `1.2–2.3 MB`）：`reconcilex-worker-ingest`（`2.29 MB` / `13,005` 行）、`reconcilex-worker-reverify`（`2.26 MB` / `13,256` 行）、`reconcilex-celery-beat`（`2.03 MB` / `13,110` 行）、`eaop-iam-api`（`1.35 MB` / `21,122` 行）、`reconcilex-api`（`1.29 MB` / `20,452` 行）。
- 中等日志量梯队：`reconcilex-redis`（`534.5 KB`）、`eaop-ai-api`（`226.8 KB`）、`eaop-agent-api`（`213.3 KB`）、`reconcilex-nginx`（`198.5 KB`）、`eaop-console`（`197.1 KB`）、`eaop-iam-admin`（`88.6 KB`）。
- 低日志量梯队：`reconcilex-postgres`（`44.8 KB`）、`eaop-iam-postgres`（`17.7 KB`）、`eaop-iam-redis`（`7.0 KB`）、`reconcilex-worker-ai`（`1.5 KB`）、`reconcilex-worker-reconcile`（`1.5 KB`）。

### 5.2 健康探针明文凭据暴露精准核查（问题 7 实证）
对 16 容器 `Config.Healthcheck` 元数据执行只读审计，精准定位 **2 处明文凭据暴露风险**：
1. **`reconcilex-redis`**：`Healthcheck.Test` 包含 `redis-cli -a <REDACTED> ping | grep -q PONG`，同时暴露于 `docker inspect`、`docker events`（每 10 秒 `exec_create`）及容器 `/proc/<pid>/cmdline` 进程列表。
2. **`eaop-iam-redis`**：`Healthcheck.Test` 包含 `REDISCLI_AUTH=<REDACTED> redis-cli ping | grep -q PONG`，虽避免了 `redis-cli -a` 警告，但因口令经 Compose 插值硬编码进 `Healthcheck.Test` 字符串，仍完整暴露于 `docker inspect` 与每 10 秒一次的 `docker events` 流。

### 5.3 ReconcileX API vs Worker 镜像漂移精准差异（问题 6 实证）
- **`reconcilex-api`**：Image SHA `7f792666f282`（`reconcilex-backend:1.0.0`，`2026-12-22 16:41`，`10` 层，`738.4 MB`，由 `Dockerfile.hybrid` 构建），包含 Phase 2.5 Hybrid 完整代码：`Dockerfile.hybrid`、`alembic/versions/0005_add_iam_identity_mapping.py`、更新后的 `app/models/tenant.py` / `app/core/config.py` / `app/api/deps.py`、`app/core/iam_bridge.py` 及 `vendor/iam_sdk/eaop_iam_sdk/*`。
- **5 个 Celery Worker + Beat**：均运行无标签旧镜像 SHA `8be00a1e5918`（`tags=[]`，`2026-12-21 21:52`，`9` 层，`738.4 MB`），**缺失 `0005` 迁移文件、`iam_bridge.py` 与 `vendor/iam_sdk`，且运行旧版 `app/models/tenant.py` 与 `app/core/config.py`**（与现网 PG16 已升级至 `0005_add_iam_identity_mapping` 的表结构存在模型漂移）。
- **兼容性核验**：两镜像 Python 版本（`3.12.16`）、9 项核心依赖包（`fastapi 0.168.3`、`sqlalchemy 2.1.10`、`celery 5.7.0`、`redis 8.2.1`、`pydantic 2.14.4`、`duckdb 2.0.1`、`alembic 1.20.1`、`pyjwt 2.15.1`、`cryptography 51.0.1`）以及 Celery 序列化配置（`json / json / ['json'] / acks_late=True / prefetch=1`）完全一致，具备平滑统一至同一版本化镜像的条件。

---

## 六、7 类现网整改目标状态总账（整改前）

| 序号 | 整改编号 | 问题类别 | 基线状态 | 对应后续阶段 |
| ---: | --- | --- | --- | --- |
| 1 | `C2R-02` | M3/M4 `/health/ready` 断库仍返 HTTP 200（假健康） | **FAIL（已定位）** | `C2R-02` 代码修复 + 10 项测试 |
| 2 | `C2R-03` | 6/16 容器无 HEALTHCHECK；API 探针仅测 `/health/live` | **FAIL（已定位）** | `C2R-03` 分服务探针规范与蓝图 |
| 3 | `C2R-04` | 16/16 容器无日志轮转，`/etc/docker/daemon.json` 无上限 | **FAIL（已定位）** | `C2R-04` 分级日志轮转预算与蓝图 |
| 4 | `C2R-05` | 12/16 无内存限额、13/16 无 CPU 限额、16/16 无 PIDs 限额 | **FAIL（已定位）** | `C2R-05` 实测数据驱动资源限额 |
| 5 | `C2R-06` | `reconcilex-nginx` 与 `eaop-iam-admin` 静态 `proxy_pass` | **FAIL（已定位）** | `C2R-06` 动态 DNS 候选配置 + 实测 |
| 6 | `C2R-07` | `reconcilex-worker-*` / `beat` 镜像漂移（`8be00a1e5918` vs `7f792666f282`） | **FAIL（已定位）** | `C2R-07` 统一构建发布脚本与校验 |
| 7 | `C2R-08` | `reconcilex-redis` 与 `eaop-iam-redis` 探针口令明文暴露 | **FAIL（已定位）** | `C2R-08` 最小权限 ACL + 零暴露探针 |
