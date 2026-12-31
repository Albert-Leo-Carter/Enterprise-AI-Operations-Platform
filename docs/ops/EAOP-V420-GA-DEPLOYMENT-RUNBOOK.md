# EAOP `v4.2.0-ga` M8 四波次受控上线与秒级回滚 Runbook

> **文档编号**：`EAOP-V420-GA-DEPLOYMENT-RUNBOOK`  
> **版本基线**：`EAOP v4.2.0-ga`（`origin/develop@4f899b6`）  
> **配套编排套件**：[`infrastructure/docker/ga-release/`](../../infrastructure/docker/ga-release/)（`docker-compose.ga-core.yml`、`docker-compose.ga-apps.yml`、`.env.ga.example`、`init_all_databases.sql`）  
> **安全红线**：未经人工书面签发生产维护窗口授权，**严禁**执行任何现网容器重启、数据库变更或切流操作；**严禁**触碰现网历史数据卷、`E:\ReconcileX` 备份或执行 `docker system prune`。

---

## 一、生产维护窗口前强制检查（Pre-Flight Checklist）

### 1.1 W5 Slot 4 宿主机 4 项 L6 隔离容器补测（上线前必须 100% 签收）

在进入生产维护窗口前，须在 CentOS 宿主机使用独立命名空间 `eaop-w5-*`（零共享网络、零共享卷、零触碰现网容器）串行完成以下 4 项 L6 实测并归档证据：

1. **补测 ①：`celery-beat` 杀进程转 `unhealthy`（核销 `COR-03`）**
   ```bash
   # 启动隔离测试容器 eaop-w5-beat 后确认初始为 healthy
   docker inspect --format='{{.State.Health.Status}}' eaop-w5-beat
   # 在容器内杀掉 celery beat 主进程或子进程并观察 45s 内状态转变为 unhealthy
   docker exec eaop-w5-beat pkill -9 -f 'celery.*beat'
   sleep 45
   docker inspect --format='{{.State.Health.Status}}' eaop-w5-beat  # 期望：unhealthy
   ```
2. **补测 ②：双实例备份 → `pg16_restore_verify.sh` 真实库内断言（核销 `COR-05`）**
   ```bash
   # 仅对隔离测试库执行全量备份与恢复验真（严禁指向生产目标，脚本内置 EXIT 23 硬拦截）
   bash infrastructure/scripts/pg16_backup.sh --mode isolated --output-dir /tmp/eaop-w5-backup
   bash infrastructure/scripts/pg16_restore_verify.sh --backup-dir /tmp/eaop-w5-backup --target-prefix eaop-w5-restore
   # 确认退出码为 0 且输出包含表数、FORCE RLS、Append-Only 与 Alembic 头版本断言 PASS
   ```
3. **补测 ③：回归与生产蓝图 `docker inspect` + `ps` 零明文凭据审计（核销 `COR-07`）**
   ```bash
   # 确认容器进程命令行与 Healthcheck 配置中无明文密码（如 -a <pwd> / PGPASSWORD=）
   docker inspect eaop-iam-redis eaop-iam-postgres | grep -iE 'requirepass\s+[^"$]|-a\s+[^"$]' || echo "PASS: no plaintext password in inspect"
   ps aux | grep -iE 'redis-cli.*-a |PGPASSWORD=' | grep -v grep || echo "PASS: no plaintext password in ps"
   ```
4. **补测 ④：ReconcileX 生产镜像离线构建与共享包导入验真**
   ```bash
   bash infrastructure/docker/c2-remediation/scripts/build_release_reconcilex.sh
   docker run --rm --network none eaop/reconcilex-backend-hybrid:4.2.0-ga \
     python -c "import eaop_platform_core, eaop_iam_sdk; print('PASS: shared packages importable')"
   ```

### 1.2 CentOS VM 磁盘与内存容量评估

| 检查项 | 命令 | 准入门禁 | 超限处置 |
| :--- | :--- | :--- | :--- |
| 宿主机根分区使用率 | `df -Ph / /var/lib/docker` | 已用 `< 75%`，可用空间 `>= 25%`（建议 `>= 20 GB`） | 扩容数据盘并迁移 Docker `data-root`；严禁 `docker system prune` 误删回滚镜像 |
| 备份目录可用空间 | `df -Ph /var/backups/eaop` | 可用 `>= 3 倍` 当前双 PG16 实例总大小 | 挂载独立归档盘或异机对象存储 |
| 可用内存与 Swap | `free -h` | 全栈 25+ 容器建议 `>= 16 GB RAM`（含 ReconcileX Worker `4 GB` 限额） | 未达标时仅按波次启用核心 + 目标业务子系统 |
| 日志轮转核验 | 检查 Compose `logging` | 全部容器锁定 `json-file` `max-size=10m`, `max-file=3` | 避免单容器日志撑爆根盘 |

### 1.3 PG16 `max_connections` 与 PgBouncer 连接预算

`eaop-iam-postgres` 在 `v4.2.0-ga` 中同时承载 **10 个独立逻辑库（IAM、AI M3–M7、Workflow、Data、TaskFlow、DataSync、SupplyChainX、FinanceX、IndustrialX、AssetX）**，**严禁沿用 PG16 默认 `max_connections=100`**。下表给出单副本运行时的连接数峰值预算：

| 服务组 | 服务数量 | 单服务连接池配置（稳态 / 峰值） | 稳态连接合计 | 峰值连接合计 |
| :--- | :---: | :--- | ---: | ---: |
| `eaop-iam-api`（2 workers） | 1 | `pool_size=10, max_overflow=10` × 2 | 20 | 40 |
| `eaop-workflow-approval-api` + `eaop-data-platform-api` | 2 | `pool_size=8, max_overflow=8` | 16 | 32 |
| AI 平台 M3–M7（`eaop_ai` 5 服务） | 5 | `pool_size=6, max_overflow=8` | 30 | 70 |
| Go 数据面（`taskflow` + `datasync`） | 2 | `min_conns=2, max_conns=20` | 4 | 40 |
| Phase 4 业务后端（SCX / FINX / INDX / ASSETX） | 4 | `pool_size=6, max_overflow=8` | 24 | 56 |
| 运维/备份/探针预留（`pg_dump` / `pg_isready` / `alembic`） | — | 固定预留 | 20 | 20 |
| **核心实例总计（`eaop-iam-postgres`）** | **14** | **`PG_CORE_MAX_CONNECTIONS=300`** | **114** | **258 < 300** |
| **对账独立实例（`reconcilex-postgres`）** | **API + 4 Workers + Beat** | **`PG_RX_MAX_CONNECTIONS=150`** | **40** | **110 < 150** |

> **PgBouncer 演进建议**：当任意服务横向扩容至 `>= 2` 副本或总峰值连接逼近 `260` 时，须在应用与 `eaop-iam-postgres` 之间部署 **PgBouncer（`pool_mode = transaction`）**；由于 EAOP 全部业务请求均在每个事务 `BEGIN` 后通过 `SET LOCAL app.current_tenant_id` 注入租户上下文（`Session.after_begin` / Go `pgx` 事务级 `SET LOCAL`），天然兼容 PgBouncer Transaction Pooling 且无跨事务租户污染风险。

### 1.4 生产 `.env.ga` 与密钥托管核对

- 基于 [`infrastructure/docker/ga-release/.env.ga.example`](../../infrastructure/docker/ga-release/.env.ga.example) 生成 `.env.ga`（`chmod 600 .env.ga`），确认：
  - `grep -c '<REPLACE_WITH_' .env.ga` 输出为 `0`；
  - `CORS_ALLOW_ORIGINS` 为显式正式域名列表，严禁 `*`；
  - `TRUSTED_PROXY_IPS` 严格收口为宿主机/容器代理网段；
  - `IAM_FAIL_CLOSED_ON_REDIS_ERROR=true`、`COORDINATOR_FAIL_CLOSED_ON_REDIS_ERROR=true`、`REDIS_FAIL_CLOSED=true`；
  - 非开发环境全部 SFTP 连接器均配置 `SFTP_HOST_KEY_FINGERPRINT_SHA256`；
  - 离线双人托管备份加密密钥与 Model Gateway 历史 MultiFernet 密钥（核对 `GATEWAY_ENCRYPTION_KEY_ID`）。

---

## 二、四波次灰度上线执行次序

> **前置快照（Wave 0）**：记录当前所有在运行容器的镜像 Digest 与 `docker ps` 快照至 `/var/backups/eaop/pre-ga-digests.txt`，执行双实例全量加密备份并完成隔离恢复验真（`RESTORE_VERIFIED`）后方可进入 Wave 1。

### Wave 1：基础设施底座与数据库幂等初始化 / 一次性迁移

1. 拉起核心基础设施 PG16 与 Redis 7：
   ```bash
   cd infrastructure/docker/ga-release
   docker compose --env-file .env.ga -f docker-compose.ga-core.yml up -d eaop-iam-postgres eaop-iam-redis
   ```
2. 等待双底座 `healthy` 后，加载 `.env.ga` 并执行幂等建库与 `NOBYPASSRLS` 角色初始化：
   ```bash
   set -a; source .env.ga; set +a
   PGPASSWORD="$PG_CORE_SUPERUSER_PASSWORD" docker compose --env-file .env.ga -f docker-compose.ga-core.yml \
     exec -T -e PGPASSWORD="$PG_CORE_SUPERUSER_PASSWORD" eaop-iam-postgres \
     psql -v ON_ERROR_STOP=1 -U "$PG_CORE_SUPERUSER" -d postgres \
       -v iam_owner_pwd="$IAM_OWNER_PASSWORD"       -v iam_app_pwd="$IAM_APP_PASSWORD" \
       -v ai_owner_pwd="$AI_OWNER_PASSWORD"         -v ai_app_pwd="$AI_APP_PASSWORD" \
       -v wf_owner_pwd="$WF_OWNER_PASSWORD"         -v wf_app_pwd="$WF_APP_PASSWORD" \
       -v data_owner_pwd="$DATA_OWNER_PASSWORD"     -v data_app_pwd="$DATA_APP_PASSWORD" \
       -v tf_owner_pwd="$TF_OWNER_PASSWORD"         -v tf_app_pwd="$TF_APP_PASSWORD" \
       -v ds_owner_pwd="$DS_OWNER_PASSWORD"         -v ds_app_pwd="$DS_APP_PASSWORD" \
       -v scx_owner_pwd="$SCX_OWNER_PASSWORD"       -v scx_app_pwd="$SCX_APP_PASSWORD" \
       -v finx_owner_pwd="$FINX_OWNER_PASSWORD"     -v finx_app_pwd="$FINX_APP_PASSWORD" \
       -v indx_owner_pwd="$INDX_OWNER_PASSWORD"     -v indx_app_pwd="$INDX_APP_PASSWORD" \
       -v assetx_owner_pwd="$ASSETX_OWNER_PASSWORD" -v assetx_app_pwd="$ASSETX_APP_PASSWORD" \
       -v rx_owner_pwd="$RX_OWNER_PASSWORD"         -v rx_app_pwd="$RX_APP_PASSWORD" \
       < init_all_databases.sql
   ```
3. 以 **独立一次性迁移 Job（使用 `*_owner` 凭据，非运行态容器）** 依次执行各库 `alembic upgrade head`（IAM → AI M3/M4/M5/M6/M7 → Workflow → Data → Go TaskFlow/DataSync SQL 迁移 → 业务库迁移）。
4. **Wave 1 准出门禁**：`eaop-iam-postgres` 与 `eaop-iam-redis` 均为 `healthy`；22 个角色 `rolbypassrls = false` 且 `rolsuper = false`；全部 Alembic 版本表处于最新 head。

### Wave 2：集团控制面、共享中台与 Go 调度/同步引擎

1. 依次拉起 IAM 控制面、IAM Admin、共享中台及 Go TaskFlow / DataSync：
   ```bash
   docker compose --env-file .env.ga -f docker-compose.ga-core.yml up -d --build \
     eaop-iam-api eaop-iam-admin eaop-workflow-approval-api eaop-data-platform-api \
     eaop-taskflow-api eaop-datasync-api
   ```
2. **Wave 2 准出门禁**：
   - `eaop-iam-api:8090/health/ready`、`eaop-workflow-approval-api:8094/health/ready`、`eaop-data-platform-api:8093/health/ready`、`eaop-taskflow-api:8110/health/ready`、`eaop-datasync-api:8111/health/ready` 全部返回 `HTTP 200`；
   - `GET http://127.0.0.1:8090/.well-known/jwks.json` 返回有效 RS256 公钥集；
   - IAM 登录、Refresh 轮换吊销与跨租户切换冒烟通过。

### Wave 3：统一 AI 平台（M3–M7）、Go ModelGate Proxy 与 EAOP Console

1. 依次拉起 AI M3–M7、Go ModelGate Proxy 与第一层 EAOP Console：
   ```bash
   docker compose --env-file .env.ga -f docker-compose.ga-core.yml up -d --build \
     eaop-ai-api eaop-agent-api eaop-orch-api eaop-rag-memory-api eaop-observability-api \
     eaop-modelgate-proxy eaop-console
   ```
2. **Wave 3 准出门禁**：
   - `:8095`–`:8099` 与 Go Proxy `:8112` 的 `/health/ready` 全部 `HTTP 200`；
   - `eaop-console:8092/healthz` 返回 `200 ok`，且 `/metrics`、`/internal`、`/iam-api/metrics`、`/ai-api/internal` 均返回 **`HTTP 403`**；
   - Console 登录后 8 路中台反代（`/iam-api/`、`/ai-api/`、`/agent-api/`、`/orch-api/`、`/rag-api/`、`/obs-api/`、`/wf-api/`、`/data-api/`）均正常响应。

### Wave 4：五大垂直业务子系统（ReconcileX + Phase 4 四大业务）

1. 先拉起 ReconcileX 独立数据库/Redis 与应用栈，确认 `healthy` 后再拉起 SupplyChainX / FinanceX / IndustrialX / AssetX：
   ```bash
   docker compose --env-file .env.ga -f docker-compose.ga-core.yml -f docker-compose.ga-apps.yml up -d --build \
     reconcilex-postgres reconcilex-redis reconcilex-frontend-builder \
     reconcilex-api reconcilex-worker-ingest reconcilex-worker-reconcile \
     reconcilex-worker-ai reconcilex-worker-reverify reconcilex-celery-beat reconcilex-nginx

   docker compose --env-file .env.ga -f docker-compose.ga-core.yml -f docker-compose.ga-apps.yml up -d --build \
     eaop-supplychainx-api eaop-supplychainx-frontend \
     eaop-financex-api eaop-financex-frontend \
     eaop-industrialx-api eaop-industrialx-frontend \
     eaop-assetx-api eaop-assetx-frontend
   ```
2. **Wave 4 准出门禁**：
   - `reconcilex-nginx:8088/health/ready` 为 `200`、`reconcilex-celery-beat` 为 `healthy`、`/auth/me` Hybrid IAM 鉴权通过；
   - SupplyChainX（`:8101`/`:8121`）、FinanceX（`:8102`/`:8122`）、IndustrialX（`:8103`/`:8123`）、AssetX（`:8104`/`:8124`）全部后端 `/health/ready` `200` 且前端 `/healthz` `200`。

---

## 三、全链路健康核验命令集

```bash
# 1. 核心底座与 Go 三驾马车就绪探针批量核验（全部期望 200）
for port in 8090 8093 8094 8095 8096 8097 8098 8099 8110 8111 8112 8101 8102 8103 8104; do
  code=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:${port}/health/ready")
  echo "Port ${port} /health/ready => HTTP ${code}"
done

# 2. 全部前端网关 /healthz 核验（全部期望 200）
for port in 8091 8092 8121 8122 8123 8124; do
  code=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:${port}/healthz")
  echo "Frontend ${port} /healthz => HTTP ${code}"
done
curl -s -o /dev/null -w "ReconcileX 8088 /health/ready => HTTP %{http_code}\n" http://127.0.0.1:8088/health/ready

# 3. 安全边界核验：Console 与业务网关外网 /metrics & /internal 必须 403
for path in /metrics /internal /iam-api/metrics /ai-api/internal /wf-api/metrics /data-api/internal; do
  code=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:8092${path}")
  echo "Console 403 guard ${path} => HTTP ${code}"
done

# 4. 容器运行状态与非 root / 零明文审计
docker ps --format "table {{.Names}}\t{{.Status}}"
```

---

## 四、熔断阈值与秒级回滚预案

### 4.1 立即触发回滚的熔断条件
- 任一核心服务（IAM / M3 / M4 / Workflow / Data / ReconcileX）`/health/ready` 连续 3 次返回 `503` 超过 `90s`；
- PG16 连接数使用率持续 `> 90%` 或出现 `FORCE RLS` 误拦截合法租户请求；
- IAM 登录/Refresh 错误率 `> 1%` 或跨租户越权告警触发；
- `docker inspect` / `ps` 发现任何明文凭据暴露。

### 4.2 秒级回滚操作步骤（零数据卷删除）
1. **应用层与网关秒级回切（`< 30s`）**：
   - 保留所有旧版镜像 Digest（严禁在窗口内清理旧镜像）；
   - 将受影响服务的镜像标签切回 `/var/backups/eaop/pre-ga-digests.txt` 记录的原 Digest，执行 `docker compose up -d --no-deps <service>`；
   - 若仅涉及已有 C2R 蓝图服务，使用经过白名单校验的 `infrastructure/docker/c2-remediation/scripts/rollback_c2_remediation.sh` 一键回退。
2. **数据库向后兼容原则**：
   - 所有 DDL 迁移均遵守向后兼容（仅加表/加列设默认值，不删除旧列），因此应用层回退旧镜像时**无需执行破坏性 `alembic downgrade`**；
   - 仅在发生不可逆数据损坏极端场景时，按 [`docs/ops/EAOP-PG16-DISASTER-RECOVERY-SOP.md`](EAOP-PG16-DISASTER-RECOVERY-SOP.md) 使用 Wave 0 验真通过的加密备份执行离线恢复切库。
3. **回滚后复核**：
   - 重新运行第三节全链路健康核验命令，确认所有保留服务恢复 `HTTP 200` 且业务登录/对账/审批正常后，输出事故复盘报告并关闭维护窗口。
