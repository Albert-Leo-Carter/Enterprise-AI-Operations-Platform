# EAOP Phase 3.5 — C2-REMEDIATION 现网变更蓝图与维护窗口方案（C2R-10）

> **重要声明**：本文档为**生产维护窗口申请与审批蓝图**。截至当前交付时点，全部 7 类整改均处于「**配置已实现 + 隔离环境实机已验证 + 现网未执行（NOT EXECUTED）**」状态。严禁在未获得运维/安全/发布负责人书面签字及正式维护工单号之前对现网 16 个容器执行任何变更。

---

## 一、三态部署状态总览（严格区分实现、隔离验证与现网状态）

| 整改编号 | 整改类别 | 配置/代码已实现 | 隔离容器已验证 | 现网容器已部署 |
| --- | --- | :---: | :---: | :---: |
| **项 1（C2R-02）** | M3/M4 `/health/ready` 真实 DB+Redis 503 与自愈 | **YES** | **PASS**（PG/Redis 单断、双断 503 + 自愈） | **NOT EXECUTED** |
| **项 2（C2R-03）** | 16 容器差异化 `HEALTHCHECK` 规范 | **YES** | **PASS**（4 蓝图语法 + 6 隔离容器实测） | **NOT EXECUTED** |
| **项 3（C2R-04）** | 16 容器分级日志轮转（总硬上限 `620 MB`） | **YES** | **PASS**（真实超限溢出轮转实测） | **NOT EXECUTED** |
| **项 4（C2R-05）** | 16 容器 CPU / Memory / PIDs 资源硬限额 | **YES** | **PASS**（CPU/Mem/PIDs 压测 + OOM 自愈） | **NOT EXECUTED** |
| **项 5（C2R-06）** | `reconcilex-nginx` & `eaop-iam-admin` 动态 DNS | **YES** | **PASS**（`nginx -t` + 强制换 IP 无重启恢复） | **NOT EXECUTED** |
| **项 6（C2R-07）** | ReconcileX API / 4 Workers / Beat 镜像漂移消除 | **YES** | **PASS**（漂移检测 + 不可变构建/滚动 dry-run） | **NOT EXECUTED** |
| **项 7（C2R-08）** | Redis 7 零凭据暴露探针 + `eaop_healthcheck` ACL | **YES** | **PASS**（Unix Socket + 0 泄露 + 7/7 越权拒绝） | **NOT EXECUTED** |

---

## 二、7 类现网问题逐项变更方案（全 13 要素明细）

### 问题 1（C2R-02）：M3/M4 `/health/ready` 假健康修复
- **修改前状态**：现网 `eaop-ai-api`（`eaop-ai-api:phase3-95cfcca`，`4a6bc4297fc4`）与 `eaop-agent-api`（`eaop-agent-api:phase3-0e98dcb`，`8e5255a84a29`）在 PG16 断连时 `/health/ready` 仍返回 `HTTP 200`，且不真实 `PING` Redis。
- **修改文件**：`ai/model-gateway/app/{core/config.py,core/db.py,core/health.py,routing/rate_limiter.py,main.py}`、`ai/agent-engine/app/{core/config.py,core/db.py,core/health.py,runtime/coordinator.py,main.py}`、`infrastructure/docker/c2-remediation/compose/docker-compose.phase3.c2r.yml`。
- **修改容器**：`eaop-ai-api`、`eaop-agent-api`（共 2 个）。
- **修改原因**：消除数据库/Redis 故障时的假健康盲区，使容器编排层与反代准确摘除异常实例，同时通过 Liveness/Readiness 分离防止短暂依赖抖动触发重启风暴。
- **预计影响**：重建期间 AI 模型网关与 Agent Engine 出现秒级请求中断；不影响 IAM 认证与 ReconcileX 主业务。
- **预计停机时间**：单实例滚动重建约 **`15–30 秒`**。
- **是否需要重建容器**：**是**（需基于含 C2R-02 修复代码构建的新不可变镜像 Tag 重建）。
- **是否需要重启**：是（随容器重建重启）。
- **是否涉及数据库**：**否**（零表结构变更、零 Alembic 迁移，仅读取 `SELECT 1`）。
- **是否涉及 Redis**：**否**（零键结构/密码变更，仅复用现有 ACL 用户执行 `PING`）。
- **维护窗口要求**：Wave 1（低峰期 `15 分钟` 标准维护窗口），提前构建新镜像并核验根分区可用空间 `> 20%`（或 `< 80%` 使用率）。
- **回滚命令**：
  ```bash
  ./rollback_c2_remediation.sh --scope phase3-all \
    --compose-file ~/eaop-phase3/docker-compose.phase3.c2r.yml --env-file ~/eaop-phase3/.env \
    --ai-image eaop-ai-api:phase3-95cfcca --agent-image eaop-agent-api:phase3-0e98dcb \
    --console-image eaop-console:phase3-95cfcca --execute
  ```
- **回滚后验证**：核验 `eaop-ai-api`（`4a6bc4297fc4`）与 `eaop-agent-api`（`8e5255a84a29`）`healthy`、`RC=0`，`curl http://127.0.0.1:8095/health/ready` 与 `:8096/health/ready` 返回 `HTTP 200`。

### 问题 2（C2R-03）：16 个 EAOP 容器统一差异化 HEALTHCHECK 规范
- **修改前状态**：`reconcilex-nginx`、4 个 `reconcilex-worker-*`、`reconcilex-celery-beat` 共 6/16 容器无 `HEALTHCHECK`；`reconcilex-api` 与 `eaop-iam-api` 仅探查 `/health/live`。
- **修改文件**：`infrastructure/docker/c2-remediation/compose/docker-compose.{phase3,iam,iam-admin,reconcilex}.c2r.yml`。
- **修改容器**：全部 16 个常驻 EAOP 容器（随 Wave 1–4 合并实施，避免重复重建）。
- **修改原因**：补齐 6 个无探针容器的健康观测盲区，并将全部 API 探针由存活态升级为真实就绪态。
- **预计影响**：各容器在对应波次重建时短暂不可用；Celery Worker 新增每 30 秒一次轻量化 `inspect ping`，CPU 增幅 `< 1%`。
- **预计停机时间**：随各波次合并执行，不增加额外停机（单服务 `10–30 秒`）。
- **是否需要重建容器**：**是**（Docker `Healthcheck` 属容器创建期配置，必须 recreate 生效）。
- **是否需要重启**：是（随重建生效）。
- **是否涉及数据库**：**否**（PG16 仅调整 `start_period`，保留 `pg_isready` 与全部数据卷）。
- **是否涉及 Redis**：**是（仅探针机制）**，与问题 7（C2R-08）合并在 Wave 4 一次性完成。
- **维护窗口要求**：合并纳入 Wave 1–4 分波次维护窗口。
- **回滚命令**：恢复原各项目 `docker-compose.yml` 并执行 `rollback_c2_remediation.sh --scope service ... --execute`（或对应项目 `docker compose -f <orig> up -d --no-deps --force-recreate <svc>`）。
- **回滚后验证**：核验 `docker inspect` 恢复原 `Config.Healthcheck` 且全量业务端点 `HTTP 200`。

### 问题 3（C2R-04）：16 个 EAOP 容器日志轮转治理
- **修改前状态**：现网 16/16 容器 `HostConfig.LogConfig.Config={}`（无大小/文件数上限）；`/etc/docker/daemon.json` 无全局 `log-opts`；根分区已用 `72%`。
- **修改文件**：4 份 `compose/docker-compose.*.c2r.yml`（以及可选的独立宿主机变更工单：`/etc/docker/daemon.json` 增加默认 `log-opts`，**本次未修改且禁止未授权变更**）。
- **修改容器**：全部 16 个常驻 EAOP 容器（随 Wave 1–4 合并重建生效）。
- **修改原因**：将 EAOP 容器日志总占用硬约束在 `620 MB` 内，杜绝高吞吐故障日志打满 `35G` 根分区引发数据库宕机。
- **预计影响**：容器重建后旧容器 stdout 日志随旧容器移除；所有合规审计日志保存在 PG16 Append-Only 表中零丢失；建议重建前备份当前 `docker logs` 至归档目录。
- **预计停机时间**：随 Wave 1–4 合并执行，零额外停机。
- **是否需要重建容器**：**是**（Docker `logging` 配置仅在容器创建时固化）。
- **是否需要重启**：是（随重建生效）。
- **是否涉及数据库**：**否**（仅在 Wave 4 重建 PG 容器时附带应用 `10m × 3` 轮转，数据卷完全不变）。
- **是否涉及 Redis**：**否**（同上，随 Wave 4 附带应用）。
- **维护窗口要求**：与 Wave 1–4 合并；若未来同步更新 `/etc/docker/daemon.json`，须单独审批宿主机 Docker daemon 重启窗口（`LiveRestoreEnabled=false` 会中断全部容器）。
- **回滚命令**：切回原项目 Compose 文件并执行单服务 `--no-deps --force-recreate`。
- **回滚后验证**：`docker inspect --format '{{.HostConfig.LogConfig}}' <container>` 核验配置一致且 `docker logs --tail 20` 输出正常。

### 问题 4（C2R-05）：容器 CPU、Memory 与 PIDs 资源硬限额
- **修改前状态**：12/16 无内存上限、13/16 无 CPU 上限、16/16 无 PIDs 上限，存在单容器内存泄露或 fork 失控拖垮整台 16 GiB 虚拟机的风险。
- **修改文件**：4 份 `compose/docker-compose.*.c2r.yml`。
- **修改容器**：全部 16 个常驻 EAOP 容器（按架构文档第 5.2 节基于实测峰值定制限额）。
- **修改原因**：在不误杀高稳态内存 Worker（`494–515 MiB`）的前提下，用 cgroup 硬护栏隔离单个容器的资源异常。
- **预计影响**：正常业务负载下零性能劣化；若某服务发生异常内存膨胀，仅该单容器被 cgroup OOMKill 并由 `unless-stopped` 自动拉起，保护 PG16/Redis 与其他 15 个容器不受牵连。
- **预计停机时间**：随 Wave 1–4 合并执行，零额外停机。
- **是否需要重建容器**：**是**（与 C2R-03/04 同批 Compose 重建；注：应急调整限额也可使用 `docker update` 热调高而不重启）。
- **是否需要重启**：是（随合并波次重建生效）。
- **是否涉及数据库**：**仅限额参数**（PG16 分配 `1024m / 1.0–1.5 CPU / 256 PIDs`，不改动数据文件与 `postgresql.conf`）。
- **是否涉及 Redis**：**仅限额参数**（Redis 分配 `512m / 0.5 CPU / 128 PIDs`，覆盖 `2 × 256mb` fork CoW）。
- **维护窗口要求**：与 Wave 1–4 合并，发布后持续观察 24 小时 `docker stats` 内存/PIDs 水位与 `OOMKilled` 计数。
- **回滚命令**：应急单容器热放宽可使用 `docker update --memory <higher> --pids-limit <higher> <container>`（零停机）；完整回滚切回原 Compose 文件重建。
- **回滚后验证**：核验 `docker inspect` 资源上限字段与 `docker stats --no-stream` 无 `OOMKilled=true`。

### 问题 5（C2R-06）：Nginx 动态 Docker DNS 解析整改
- **修改前状态**：`reconcilex-nginx` 与 `eaop-iam-admin` 使用静态 `proxy_pass`，上游 `reconcilex-api` 或 `eaop-iam-api` 重建换 IP 后必然触发 502。
- **修改文件**：`infrastructure/docker/c2-remediation/nginx/{reconcilex,iam-admin}.nginx.hardened.conf`、`compose/docker-compose.{reconcilex,iam-admin}.c2r.yml`（**未覆盖**原始 `apps/*/nginx.conf`）。
- **修改容器**：`reconcilex-nginx`、`eaop-iam-admin`（共 2 个；`eaop-console` 已具备动态 DNS，仅于 Wave 1 同步补齐日志与 PIDs 限额）。
- **修改原因**：实现上游容器重建换 IP 后 10 秒内自动刷新解析（零 Nginx 重启），并统一 `/healthz` 与 `/metrics`、`/internal/` 403 防护。
- **预计影响**：重建期间对应前端入口中断 `5–10 秒`。
- **预计停机时间**：每个 Nginx 容器 **`5–10 秒`**。
- **是否需要重建容器**：**是**（需挂载候选配置文件并附加 `HEALTHCHECK` 与日志/资源上限）。
- **是否需要重启**：是（重建启动）。
- **是否涉及数据库**：**否**。
- **是否涉及 Redis**：**否**。
- **维护窗口要求**：Wave 2（低峰期 `10 分钟` 窗口），执行前必须先用临时容器运行 `nginx -t` 校验配置语法。
- **回滚命令**：恢复原 Compose 配置挂载原 `nginx.conf` 并执行 `docker compose up -d --no-deps --force-recreate nginx` / `iam-admin`。
- **回滚后验证**：验证 `:8088/health/live`、`:8088/health/ready`、`:8091/healthz`、`403` 拦截及带 `Authorization`/`X-Trace-Id` 的 API 代理全部 `HTTP 200`。

### 问题 6（C2R-07）：ReconcileX Worker / Beat 镜像漂移消除
- **修改前状态**：`reconcilex-api` 运行 `7f792666f282`（含 `0005` 迁移与 `iam_bridge`/`iam_sdk`），而 4 个 Worker + `celery-beat` 运行无标签旧镜像 `8be00a1e5918`（模型与配置滞后）。
- **修改文件**：`infrastructure/docker/c2-remediation/scripts/build_release_reconcilex.sh`、`compose/docker-compose.reconcilex.c2r.yml`。
- **修改容器**：`reconcilex-api`、`reconcilex-worker-ingest`、`reconcilex-worker-reconcile`、`reconcilex-worker-ai`、`reconcilex-worker-reverify`、`reconcilex-celery-beat`（共 6 个）。
- **修改原因**：消除 API 与 Worker 运行不同代码版本导致的 ORM 字段不匹配和隐性反序列化/鉴权漂移，建立不可变版本发布链路。
- **预计影响**：先停 `celery-beat`（避免双调度重复投递），再滚动重建 API 与 4 个 Worker，在途任务利用 `stop_grace_period: 30s..60s` 优雅排空；异步队列短暂停顿 `1–2 分钟`。
- **预计停机时间**：API 短暂中断 **`15–30 秒`**；异步 Worker 滚动排空 **`60–120 秒`**。
- **是否需要重建容器**：**是**（统一切换至 `reconcilex-backend:hybrid-<git_sha>`）。
- **是否需要重启**：是（先停 Beat，再逐个重建并启动）。
- **是否涉及数据库**：**只读核验**（执行前确认 `alembic current == 0005_add_iam_identity_mapping`，**不执行**新 DDL 或降级迁移）。
- **是否涉及 Redis**：**仅消费队列连通**（不清空、不修改 `reconcilex-redis` 数据）。
- **维护窗口要求**：Wave 3（低峰期 `30 分钟` 维护窗口，确认无大批量在途对账长任务；提前留存旧镜像 `7f792666f282` 与 `8be00a1e5918` 绝不删除）。
- **回滚命令**：
  ```bash
  # 将 API 切回 7f792666f282，将 4 Worker + Beat 切回 8be00a1e5918（原镜像全量保留在本地）
  ./rollback_c2_remediation.sh --scope service \
    --compose-file ~/reconcilex/docker-compose.reconcilex.c2r.yml \
    --service api --image-var RECONCILEX_BACKEND_IMAGE --image reconcilex-backend:1.0.0 --execute
  ```
- **回滚后验证**：核验 `reconcilex-api` `/health/ready=200`、4 Worker 队列消费正常、Beat 正常心跳、`reconcilex-postgres` 无锁阻塞。

### 问题 7（C2R-08）：Redis 7 零凭据暴露健康探针与最小权限 ACL 整改
- **修改前状态**：`reconcilex-redis` 与 `eaop-iam-redis` 的 `Config.Healthcheck.Test` 含明文密码，持续暴露于 `docker inspect`、`docker events`（及 `reconcilex-redis` 进程参数）。
- **修改文件**：`infrastructure/docker/c2-remediation/redis/{eaop_redis_healthcheck.sh,redis-iam.c2r.conf,redis-reconcilex.c2r.conf,users.iam.acl.template,users.reconcilex.acl.template}`、`compose/docker-compose.{iam,reconcilex}.c2r.yml`。
- **修改容器**：`eaop-iam-redis`、`reconcilex-redis`（共 2 个，同属 Wave 4 与 `eaop-iam-api`、`eaop-iam-postgres`、`reconcilex-postgres` 统筹）。
- **修改原因**：彻底根除运维/监控面明文 Redis 凭据泄露风险，并贯彻最小权限原则（`eaop_healthcheck` 仅能 `PING`）。
- **预计影响**：Redis 重建期间出现 `5–15 秒` 连接闪断；IAM 吊销检查与 M3/M4 `/health/ready` 短暂返回 `503`（C2R-02 已保障不触发应用容器重启），Redis 恢复后自动回稳；既有 `default` 及各业务账号密码与 DB 隔离 **100% 保持不变**。
- **预计停机时间**：每个 Redis 实例 **`5–15 秒`**（须先执行 `BGSAVE` 确保落盘）。
- **是否需要重建容器**：**是**（需挂载 `redis.conf`、`users.acl`、`/run/redis` tmpfs、探针脚本与只读 secret 文件，并更新 `HEALTHCHECK`）。
- **是否需要重启**：是（随重建完成）。
- **是否涉及数据库**：**否**（同波次 PG16 变更独立执行 `pg_dump` 备份，互不耦合）。
- **是否涉及 Redis**：**是**（启用 `unixsocket` 与 `aclfile`，保留既有 `eaop_iam_redis_data` / `reconcilex_redis_data` 数据卷、原密码 SHA-256 哈希与 DB 隔离）。
- **维护窗口要求**：Wave 4（核心低峰期 `30 分钟` 窗口），必须先完成 `BGSAVE` + RDB/AOF 文件冷备与 `sha256sum` 校验，以及 `users.acl` 离线容器预检（`redis-server --test-memory` / 隔离起库 `ACL LOAD` 验签）。
- **回滚命令**：切回原 `eaop-iam` / `reconcilex` Compose 文件中旧 Redis 服务定义，执行 `docker compose -f <orig> up -d --no-deps --force-recreate iam-redis`（或 `redis`），原数据卷与业务密码无缝兼容。
- **回滚后验证**：核验 `eaop-iam-redis` / `reconcilex-redis` `healthy`、既有业务账号 `PING` 通过、`eaop-iam-api` / `eaop-ai-api` / `eaop-agent-api` / `reconcilex-api` 全部 `/health/ready=200`。

---

## 三、推荐分波次维护窗口排期与前置门禁

### 3.1 强制前置门禁（任一项不满足立即中止窗口）
1. **书面审批与工单号**：具备已签批的变更工单号（`--maintenance-ticket CHG-...`）。
2. **磁盘水位门禁**：`df -h /` 根分区使用率 **`< 80%`**（当前 `72%`，构建新镜像前先评估新增层大小，严禁因镜像堆积冲破 `85%`）。
3. **无并发操作确认**：确认无 C3 PG16 演练或其他维护窗口在同一 CentOS 虚拟机并发运行。
4. **全量冷备与基线快照**：
   - 运行 `apply_c2_remediation.sh --item all`（默认 `DRY_RUN=1`）导出 16 容器 `BEFORE` 审计快照；
   - Wave 4 前必须对 `reconcilex-postgres` 与 `eaop-iam-postgres` 执行 `pg_dump` + `sha256sum`，对 `reconcilex-redis` 与 `eaop-iam-redis` 执行 `BGSAVE` 并备份 `/data` 文件 + `sha256sum`。
5. **不可变资产保护**：严禁在窗口内执行任何 `docker system/volume/image prune`、`docker rmi` 或 `docker compose down -v`。

### 3.2 四波次执行顺序（先无状态边缘/AI，后核心有状态数据层）
| 波次 | 涵盖容器 | 覆盖整改项 | 预计窗口 | 放行下一波次条件 |
| --- | --- | --- | :---: | --- |
| **Wave 1** | `eaop-ai-api`、`eaop-agent-api`、`eaop-console` | C2R-02、03、04、05 | `15 min` | 3 容器 `healthy`、`RC=0`、`/health/ready=200`、Console SSE 冒烟通过 |
| **Wave 2** | `eaop-iam-admin`、`reconcilex-nginx` | C2R-03、04、05、06 | `10 min` | `nginx -t` 全通、`/healthz=200`、`/metrics` & `/internal/` `403`、业务代理 `200` |
| **Wave 3** | `reconcilex-api`、4× `reconcilex-worker-*`、`reconcilex-celery-beat` | C2R-03、04、05、07 | `30 min` | `build_release_reconcilex.sh --action verify-drift` 返回 `ALIGNED`（exit 0）、6 容器全部 `healthy` |
| **Wave 4** | `eaop-iam-api`、`eaop-iam-postgres`、`eaop-iam-redis`、`reconcilex-postgres`、`reconcilex-redis` | C2R-03、04、05、08 | `30 min` | `docker inspect` 零 Redis 密码命中、Unix Socket 生效、全网 16 容器 `healthy`、9/9 探针 `HTTP 200` |
