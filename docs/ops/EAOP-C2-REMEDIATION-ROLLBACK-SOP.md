# EAOP Phase 3.5 — C2-REMEDIATION 生产应急回滚标准操作规程（SOP）

> **配套脚本**：[rollback_c2_remediation.sh](../../infrastructure/docker/c2-remediation/scripts/rollback_c2_remediation.sh)（默认 `DRY_RUN=1`）  
> **安全红线**：**禁止**在任何回滚场景中执行 `docker compose down -v`、`docker volume rm`、`docker system prune`、`docker rmi` 或 `alembic downgrade`。  
> **验证边界声明**：本回滚脚本已在隔离环境 `eaop-c2r-test` 完成 dry-run 与单服务实机回滚验证（`PASS`）；**隔离环境回滚成功不等同于现网回滚已经验证**，现网 16 容器真实回滚状态严格标注为 **`NOT TESTED`**。

---

## 一、七大强制回滚与保护机制

### 1.1 单容器回滚（Single-Container Rollback）
适用于仅单个容器在维护窗口出现异常健康态、OOM 或代理故障（例如仅 `eaop-ai-api` 或 `reconcilex-nginx`）：
```bash
# 第一步：默认 DRY-RUN 预检（校验项目白名单、原镜像存在性、记录 BEFORE 快照）
./rollback_c2_remediation.sh \
  --scope container \
  --compose-file ~/eaop-phase3/docker-compose.phase3.c2r.yml \
  --env-file ~/eaop-phase3/.env \
  --service eaop-ai-api \
  --image-var AI_API_IMAGE \
  --image eaop-ai-api:phase3-95cfcca \
  --audit-log ~/eaop-audit/rollback_audit.log

# 第二步：核对预检输出无误后加 --execute 执行非破坏性单容器重建
./rollback_c2_remediation.sh \
  --scope container \
  --compose-file ~/eaop-phase3/docker-compose.phase3.c2r.yml \
  --env-file ~/eaop-phase3/.env \
  --service eaop-ai-api \
  --image-var AI_API_IMAGE \
  --image eaop-ai-api:phase3-95cfcca \
  --audit-log ~/eaop-audit/rollback_audit.log \
  --execute
```

### 1.2 单服务回滚（Single-Service Rollback）
适用于回滚某独立 Compose 服务并自动等待健康检查收敛（支持 Phase 3、IAM、IAM Admin、ReconcileX 四个白名单项目）：
```bash
# 示例：将 reconcilex-api 回滚至既有已知良好镜像 reconcilex-backend:1.0.0 (7f792666f282)
./rollback_c2_remediation.sh \
  --scope service \
  --compose-file ~/reconcilex/docker-compose.reconcilex.c2r.yml \
  --env-file ~/reconcilex/.env \
  --service api \
  --image-var RECONCILEX_BACKEND_IMAGE \
  --image reconcilex-backend:1.0.0 \
  --audit-log ~/eaop-audit/rollback_audit.log \
  --execute
```
*(若需回滚 Wave 2 Nginx 配置或 Wave 4 Redis/PG Compose 参数，先将原项目备份 `docker-compose.yml` 与原 `nginx.conf` 还原，再针对目标服务执行 `docker compose -f <orig_compose> up -d --no-deps --force-recreate <service>`。)*

### 1.3 全部 Phase 3 服务一键回滚（Full Phase 3 Rollback）
适用于 Wave 1 整体回归失败，将 `eaop-ai-api`、`eaop-agent-api`、`eaop-console` 同步切回 C2R-01 基线镜像（全量保留数据卷与数据库状态）：
```bash
# 先 dry-run，确认后加 --execute
./rollback_c2_remediation.sh \
  --scope phase3-all \
  --compose-file ~/eaop-phase3/docker-compose.phase3.c2r.yml \
  --env-file ~/eaop-phase3/.env \
  --ai-image eaop-ai-api:phase3-95cfcca \
  --agent-image eaop-agent-api:phase3-0e98dcb \
  --console-image eaop-console:phase3-95cfcca \
  --audit-log ~/eaop-audit/rollback_audit.log \
  --execute
```

### 1.4 紧急停止新增服务（Emergency Stop-Only for Phase 3）
当 Phase 3 服务出现严重安全告警或持续消耗共享资源需立即止损、且不触碰 IAM 与 ReconcileX 主干业务时：
```bash
./rollback_c2_remediation.sh \
  --scope phase3-stop-only \
  --compose-file ~/eaop-phase3/docker-compose.phase3.c2r.yml \
  --env-file ~/eaop-phase3/.env \
  --audit-log ~/eaop-audit/rollback_audit.log \
  --execute
```
- 仅按逆序停止并移除 `eaop-console -> eaop-agent-api -> eaop-ai-api` 三个无状态容器；
- **100% 保留** `eaop-iam-postgres`、`eaop-iam-redis`、`eaop-iam-api`、`eaop-iam-admin`、`reconcilex-*` 全量业务容器、所有 36 个数据卷及全部本地镜像。

### 1.5 原镜像保留策略（Original Image Retention Policy）
维护窗口前必须锁定以下现网基线镜像 SHA，**在窗口结束并稳定观察满 7 天前严禁删除或覆盖原 Tag**：

| 容器/服务组 | 必须永久保留的已知良好镜像与 12 位 SHA | 保护纪律 |
| --- | --- | --- |
| `eaop-ai-api` | `eaop-ai-api:phase3-95cfcca`（`4a6bc4297fc4`） | 新构建必须使用新不可变 Tag（如 `eaop-ai-api:c2r-<sha>`），绝不复用 `phase3-95cfcca` |
| `eaop-agent-api` | `eaop-agent-api:phase3-0e98dcb`（`8e5255a84a29`） | 新构建使用 `eaop-agent-api:c2r-<sha>`，绝不覆盖 `phase3-0e98dcb` |
| `eaop-console` | `eaop-console:phase3-95cfcca`（`00218d0b0804`） | 保持原镜像不动 |
| `reconcilex-api` | `reconcilex-backend:1.0.0`（`7f792666f282`） | 新构建使用 `reconcilex-backend:hybrid-<sha>`，绝不覆盖 `:1.0.0` |
| 4× `reconcilex-worker-*` + `beat` | 无标签旧镜像 SHA `8be00a1e5918` | 窗口前可执行 `docker tag 8be00a1e5918 reconcilex-backend:pre-c2r-8be00a1e` 显式打标防误删（仅在窗口内授权执行） |
| `eaop-iam-api` / `eaop-iam-admin` | `eaop-iam-iam-api`（`4719afa11bac`）/ `eaop-iam-admin-iam-admin`（`41800b1720a3`） | 本次无代码重构建，保持原镜像完整保留 |
| PG16 / Redis 7 / Nginx | `postgres:16-bookworm`（`2124713147eb`）、`redis:7-alpine`（`4df5c34dc412`）、`nginx:1.27-alpine`（`6769dc3a703c`） | 保持原镜像不动，零大镜像拉取 |

### 1.6 数据卷与数据库保护策略（Volume & DB Protection）
1. 所有候选 Compose 文件将全部 8 个 EAOP 数据卷声明为 `external: true`，避免 Compose 项目名变更引发误建空卷。
2. 禁止任何回滚步骤执行 `alembic downgrade`（本次 C2-REMEDIATION 不包含任何数据库 Schema 变更）。
3. Wave 4 变更前若已执行 `pg_dump` 与 Redis `BGSAVE` 备份，回滚容器后优先执行只读数据完整性核验（核心表行数、`alembic current`、Redis `DBSIZE`），非数据损坏绝不触发冷备覆盖恢复。

### 1.7 回滚审计日志规范（Append-Only Audit Log）
每次运行 `rollback_c2_remediation.sh`（无论 `dry_run=1` 或 `dry_run=0`）均自动以追加方式写入 `--audit-log` 指定文件，完整记录时间戳、项目名、范围、回滚前后容器 ID、镜像 Tag、12 位 Image SHA、运行态、健康态及 `RestartCount`。

**C2R-09 隔离环境实测生成审计样本（`eaop-c2r-test`）**：
```text
=== C2R_ROLLBACK ts=2026-12-26T03:34:32Z project=eaop-c2r-test scope=service dry_run=1 ===
  BEFORE svc=eaop-ai-api cid=63ace374c48d name=/eaop-c2r-ai-api img=eaop-c2r-ai-api:test sha=537dc158176a status=running health=healthy rc=0
=== C2R_ROLLBACK ts=2026-12-26T03:34:32Z project=eaop-c2r-test scope=service dry_run=0 ===
  BEFORE svc=eaop-ai-api cid=63ace374c48d name=/eaop-c2r-ai-api img=eaop-c2r-ai-api:test sha=537dc158176a status=running health=healthy rc=0
  AFTER  svc=eaop-ai-api cid=2184020cf8c3 name=/eaop-c2r-ai-api img=eaop-ai-api:phase3-95cfcca sha=4a6bc4297fc4 status=running health=healthy rc=0
```

---

## 二、分波次回滚触发条件与回滚后强制核验清单

| 异常触发条件 | 决策动作 | 回滚后强制验证（全项 `PASS` 方可关闭事件） |
| --- | --- | --- |
| 容器 60 秒内无法收敛至 `healthy` 或 `RestartCount > 0` | 立即终止后续波次，执行对应单服务或整波次回滚 | `docker inspect` 确认目标容器恢复原 Image SHA、`status=running`、`rc=0` |
| Nginx `nginx -t` 报错或业务代理返回 `502/504` | 还原原 Compose 挂载原 `nginx.conf` 并重建对应 Nginx 容器 | 验证 `:8088/health/ready`、`:8091/healthz`、`:8092/healthz` 全部 `HTTP 200` 且 `/metrics` 返回 `403` |
| ReconcileX Worker 启动报导入错误或消费积压 | 暂停 `celery-beat`，将受影响容器切回原保留镜像（`7f792666f282` / `8be00a1e5918`） | `reconcilex-api` `/health/ready=200`、4 个 Worker 均消费正常、无死锁 |
| Wave 4 Redis `ACL LOAD` 失败或业务认证报错 | 还原原 Compose 定义并重建 `eaop-iam-redis` / `reconcilex-redis` | 核验原业务服务 `eaop-iam-api` / `eaop-ai-api` / `eaop-agent-api` / `reconcilex-api` 全部 `/health/ready=200` |
| 宿主机根分区 `/` 超过 `85%` | 立即停止所有新镜像构建与波次推进，仅按显式名称清理本次新增的未启用临时文件（**严禁 `prune`**） | `df -h /` 恢复 `< 80%`，36 个数据卷与 16 个现网容器完整无损 |
