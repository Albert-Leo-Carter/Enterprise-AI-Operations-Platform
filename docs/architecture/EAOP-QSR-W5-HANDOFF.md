# EAOP QSR-W5 开发窗口任务交接书（C2R Docker + C3 PG16 + EAOP Console + 生产镜像契约）

> **编制日期**：2026-12-29｜**状态**：待人工审批后启动（严禁自动启动）｜**并行关系**：可与 **W4（M3/M4）** 并行开发。

---

## 一、分支与工作区规范

| 项 | 约定 |
|---|---|
| **统一集成基线分支** | `integration/qsr-phase35`（代码验证点 `4810f5d`，拉取分支前以最新推送 HEAD 为准） |
| **专属开发分支** | `fix/qsr-w5-infra-c2r-c3-console`（**必须**从 `integration/qsr-phase35` 创建，严禁从 `main` 或 `develop` 拉取） |
| **专属 Worktree** | 经人工确认释放后复用 `E:\EAOP-worktree-qsr-w5` 或主仓库 Worktree（核查 `E:\` 剩余 `>= 15 GB`） |
| **允许修改目录** | `infrastructure/`、`tests/scripts/`、`apps/eaop-console/`、`apps/reconcilex/backend/Dockerfile*`（仅镜像打包 `shared/` 契约对齐）、`ai/{model-gateway,agent-engine}/app/core/health.py`（仅接入 `eaop_platform_core.health` 修复 `C2R-01`） |
| **禁止修改目录** | `shared/`（总控负责）、`.github/workflows/`（新增 C3 Bash Linux CI 提交 `CMR-W5-01` 由总控落位）、`platform/iam/`、`apps/iam-admin/`、`apps/reconcilex/backend/app/`、`ai/*/app/{services,runtime,routing}/` |

---

## 二、负责修复缺陷清单（7 High + 双轨收敛 + W3 运维对接项 + 7 项 COR 核销）

| 缺陷/对接项 | 级别 | 核心整改要求 |
|---|---|---|
| **`C2R-01`** | **High** | `ai/{model-gateway,agent-engine}/app/core/health.py` 委托 `eaop_platform_core.health.evaluate_readiness_checks`，修复 `HEALTH_REQUIRE_REDIS=false` 逻辑缺陷，并补充对应单测（核销 **`COR-02`**）。 |
| **`C2R-02`** | **High** | `infrastructure/docker/c2-remediation/compose/docker-compose.reconcilex.c2r.yml:312` 的 `celery-beat` 探针排除 `os.getpid()`/`os.getppid()`、按 `\x00` 拆 `argv` 并捕获 `OSError`；在隔离容器实测杀 beat 进程转 `unhealthy`（核销 **`COR-03`**）。 |
| **`RX-03`（C2R 蓝图侧）** | **High** | `docker-compose.reconcilex.c2r.yml:97` 将 `--forwarded-allow-ips '*'` 收敛为 `${TRUSTED_PROXY_IPS:-172.16.0.0/12,10.0.0.0/8,127.0.0.1}`，与 W3 保持一致（核销 **`COR-04`**）。 |
| **`INT-01`（双轨收敛）** | **High** | 收敛 `infrastructure/docker/redis-reliability/`（C1）与 `infrastructure/docker/c2-remediation/redis/`（C2R）为单一权威 Redis 配置（保留 C2R Unix Socket 零暴露探针 + C1 `resetchannels` 与持久化参数）；清理冗余旧版 `docker-compose.phase3.hardened.yml` 与 `rollback_phase3.sh`；为 `rollback_c2_remediation.sh` 的 `IMAGE_VAR` 加白名单 `case` 校验。 |
| **`C3-01` & `C3-02`** | **High** | `infrastructure/scripts/pg16_restore_verify.sh`：① 按 `<inst>__<db>.dump` 精确匹配 `globals_<inst>.sql`；② 捕获 `psql` stderr 仅放行 `already exists`，其余错误退出 `26`；③ `pg_restore` 后内置真实库内只读 SQL 断言（表数、无效索引=0、FORCE RLS/触发器计数、`alembic_version`）；④ 多库备份缺 `--source-db` 时强制报错或逐库遍历验证（核销 **`COR-05`**）。 |
| **`C3-03`** | **High** | `infrastructure/scripts/pg16_pitr_verify.sh:224` 改用环境继承 `docker exec -e PGPASSWORD`；`docker-compose.c3-m3-m4-regression.yml` 移除运行态 M3/M4 容器的 `MIGRATION_DATABASE_URL`（`eaop_ai_owner`），Redis 改用 C2R 零暴露 Unix Socket 探针（核销 **`COR-07`**）。 |
| **`C3-04`** | **High** | `infrastructure/scripts/pg16_backup.sh` 增加 `age`/`gpg` 静态加密流水线（生产模式默认开启）、修复先 `chmod` 后 `stat` 审计失效与失败目录回收、路径校验用 `realpath -m`，并在 `manifest.json` 记录 `GATEWAY_ENCRYPTION_KEY_ID` 托管核对元数据；`docker-compose.c3-pg-pitr-src.yml` `archive_command` 补 `fsync`（核销 **`COR-06`**）。 |
| **`CON-01`（收尾）+ Stage B** | **High / Med** | `apps/eaop-console/nginx.conf` 统一改用 `location ~ ^/(?:(?:iam|ai|agent)-api/)?(?:metrics|internal|api/v1/internal)(?:/|$) { return 403; }` 封堵无尾斜杠绕过，抽离 `security_headers.conf` 解决子块 `add_header` 覆盖并补齐基础 CSP；修复 `EChartBox.vue` `await nextTick()` 后 `isUnmounted` 守卫、`pendingSetOption` 合并及 `option=null` 清理。 |
| **W3 运维对接项（登记落位）** | **High** | ① 调整 `apps/reconcilex` 生产镜像构建契约（含 `build_release_reconcilex.sh` / `Dockerfile`），将 `shared/platform_core` 与 `shared/iam_sdk` 打包入镜像 `/app/vendor/platform_core` 与 `/app/vendor/iam_sdk`（或对齐 Monorepo 根构建上下文）；② 在生产 `.env` 模板中登记 W3 新增项：`CORS_ALLOW_ORIGINS`（禁 `*`）、`TRUSTED_PROXY_IPS`、`ALLOWED_CONNECTOR_HOSTS`、`IAM_FAIL_CLOSED_ON_REDIS_ERROR=true` 及 SFTP 生产强制 `host_key_fingerprint_sha256` 核对清单。 |
| **`CMR-W5-01`（提报总控）** | **CI 治理** | 随 W5 交接单提交 `CMR-W5-01`，由总控新增 `.github/workflows/ci-pg16-dr-scripts.yml`，在 Linux `postgres:16-bookworm` 容器上端到端运行 `tests/scripts/` 与真实 backup→restore 验证。 |

> **CON-02 约束**：本阶段暂不切换三前端至 `HttpOnly` Cookie 认证，待 W4+W5 合并完成并全量验收后再按独立双模迁移方案实施。

---

## 三、验收门槛与资源排期

1. **L6 隔离实测**：`celery-beat` 杀进程转 `unhealthy`；双实例备份→`pg16_restore_verify.sh` 内置库内断言全通过；`docker inspect` + `ps` 审计 0 明文凭据暴露；ReconcileX 生产镜像离线启动可成功 `import eaop_platform_core, eaop_iam_sdk`。
2. **前端与 Nginx 回归**：`CI - EAOP Console`、`CI - EAOP M3/M4/Console Deployment Readiness` 全绿（含 `nginx -t`、无尾斜杠 `/internal` 403、Vitest、Vite Build）。
3. **偏差核销**：逐项签发新证据核销 `COR-02` ~ `COR-07`（`COR-01` 随 W4 `M4-05` 核销）。
4. **虚拟机隔离测试排期**：**Slot 4**（在 W4 完成隔离容器回归后串行接入；严禁触碰现网 16 容器、现网 DB/Redis 或 `E:\ReconcileX`）。
