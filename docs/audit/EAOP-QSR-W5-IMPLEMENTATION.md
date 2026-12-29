# EAOP QSR-W5 实施报告（C2R Docker + C3 PG16 + EAOP Console + 生产镜像契约）

> **编制日期**：2026-12-29  
> **开发分支**：`fix/qsr-w5-infra-c2r-c3-console`（严格基于 `origin/integration/qsr-phase35@196cc6e` 创建）  
> **代码提交 SHA**：`786b999`  
> **执行窗口**：EAOP QSR-W5（基础设施、C2R、PG16 DR、Console 网关与生产镜像契约窗口）

---

## 一、整改范围与核心实现摘要

### 1. `C2R-01`（High / 核销 `COR-02`）：M3 & M4 `/health/ready` 接入 `eaop_platform_core.health`
- **修改文件**：
  - `ai/model-gateway/app/core/health.py`
  - `ai/agent-engine/app/core/health.py`
  - `ai/model-gateway/tests/test_health_readiness_c2r02.py`
  - `ai/agent-engine/tests/test_health_readiness_c2r02.py`
- **关键改动**：
  - 在 `health.py` 中解析 `/shared/platform_core` 与 `<repo>/shared/platform_core`，将 `evaluate_readiness` 委托至 `eaop_platform_core.health.evaluate_readiness_checks`，修复原逻辑中 `HEALTH_REQUIRE_REDIS=false` 时仍判断 `redis_check["status"] != "error"` 导致 Redis 异常仍返回 503 的缺陷。
  - 为尚未在 Dockerfile 中复制 `shared/platform_core` 的独立容器构建提供同语义 `ModuleNotFoundError` 兜底，确保 `CI - EAOP M3/M4/Console Deployment Readiness` 镜像导入校验不中断，同时在 `EAOP-QSR-W5-INTEGRATION-HANDOFF.md` 中向 W4/总控登记 Dockerfile 同步复制建议。
  - 两个服务各补充 2 项单测（共 4 项），覆盖 `HEALTH_REQUIRE_REDIS=false` + Redis `connection_error`/`auth_error` 仍返回 `200 ready`（且 DB 故障仍返回 `503`）、`HEALTH_REQUIRE_REDIS=true` + 空 `REDIS_URL` 返回 `503 not_configured`，并断言委托至 `eaop_platform_core.health.evaluate_readiness_checks`。

### 2. `C2R-02`（High / 核销 `COR-03`）与 `RX-03` C2R 蓝图侧（High / 核销 `COR-04`）
- **修改文件**：`infrastructure/docker/c2-remediation/compose/docker-compose.reconcilex.c2r.yml`
- **关键改动**：
  - **`C2R-02`**：重构 `celery-beat` 容器 `healthcheck`，通过 `skip={str(os.getpid()), str(os.getppid())}` 排除探针自身与父进程 PID，按 NUL 字节（`bytes([0])`）拆分 `/proc/[0-9]*/cmdline` 为 `argv` 数组精确匹配 `celery` + `beat` 参数，并捕获 `OSError` 避免进程瞬时退出导致误报；随后继续校验 Broker 连接。
  - **`RX-03`**：将 `api` 服务的 `uvicorn --forwarded-allow-ips '*'` 收敛为 `--forwarded-allow-ips "${TRUSTED_PROXY_IPS:-172.16.0.0/12,10.0.0.0/8,127.0.0.1}"`，与 W3 ReconcileX 应用侧完全一致。

### 3. `INT-01`（High）：C1 + C2R Redis 双轨收敛、旧版清理与回滚白名单
- **收敛与修改文件**：
  - `infrastructure/docker/c2-remediation/redis/redis-iam.c2r.conf`（权威 IAM/AI Redis 7 配置：合并 C2R `unixsocket /run/redis/redis.sock` + `unixsocketperm 600` 与 C1 持久化/日志/慢查询/ACL 日志参数）
  - `infrastructure/docker/c2-remediation/redis/redis-reconcilex.c2r.conf`（权威 ReconcileX Redis 7 配置）
  - `infrastructure/docker/c2-remediation/redis/users.iam.acl.template`（为 `eaop_iam_app`、`eaop_ai_gw`、`eaop_ai_agent` 补齐 `resetchannels`，保留 `eaop_healthcheck` 最小权限）
  - `infrastructure/docker/redis-reliability/docker-compose.test.yml`（改为引用 `../c2-remediation/redis/redis-iam.c2r.conf` 与零凭据暴露 Unix Socket 探针 `eaop_redis_healthcheck.sh`，移除 `REDISCLI_AUTH` 内联健康检查）
  - `infrastructure/docker/c2-remediation/scripts/rollback_c2_remediation.sh`（新增 `IMAGE_VAR` 11 项白名单 `case` 校验，阻断任意环境变量注入）
- **清理冗余旧版文件（4 个）**：
  - 删除 `infrastructure/docker/phase3-reliability/docker-compose.phase3.hardened.yml`
  - 删除 `infrastructure/scripts/rollback_phase3.sh`
  - 删除 `infrastructure/docker/redis-reliability/redis.conf`
  - 删除 `infrastructure/docker/redis-reliability/users.acl.template`

### 4. `C3-01` & `C3-02`（High / 核销 `COR-05`）：`pg16_restore_verify.sh` 全面加固
- **修改文件**：`infrastructure/scripts/pg16_restore_verify.sh`、`tests/scripts/test_pg16_backup_restore.py`
- **关键改动**：
  - ① **精确 `globals_<inst>.sql` 匹配**：由 `<inst>__<db>.dump` 提取 `<inst>`，强制匹配 `globals_<inst>.sql`，缺则退出 `19`，彻底消除多实例备份 `sort | head -n 1` 错选全局角色文件风险。
  - ② **捕获 `psql` stderr 严控放行**：移除 `>/dev/null 2>&1` 静默吞错；捕获完整输出，仅放行 `already exists`，任何其他 `ERROR:`/`FATAL:`/`PANIC:` 立即退出 `26` 并记录 `FAILED_GLOBALS_APPLY`。
  - ③ **内置库内只读 SQL 断言**：`pg_restore` 完成后直接在隔离库内执行只读 SQL 校验 `table_count`（`>= --min-tables`，默认 `1`）、`invalid_indexes == 0`、`force_rls_tables`、`trigger_count` 及全部 `alembic_version*` 版本，写入 `restore_verify_report.json`，任一断言失败退出 `26`。
  - ④ **多库防歧义**：多 `.dump` 目录执行恢复但未指定 `--source-db` 时强制报错退出 `2`；`--verify-only` 模式缺 `--source-db` 时自动遍历校验目录内全部 `.dump` 及对应 `globals_<inst>.sql`。
  - ⑤ **路径安全增强**：使用 `realpath -m` 校验规范化路径，阻断符号链接或路径穿越至系统目录。

### 5. `C3-03`（High / 核销 `COR-07`）：零明文凭据暴露与最小权限回归栈
- **修改文件**：
  - `infrastructure/scripts/pg16_pitr_verify.sh`：将 `docker exec -e PGPASSWORD="${PGPASSWORD}"` 改为环境继承 `docker exec -e PGPASSWORD`，避免凭据出现在宿主机进程命令行与 Docker 事件中。
  - `infrastructure/compose/docker-compose.c3-m3-m4-regression.yml`：移除运行态 `eaop-c3-m3-api` 与 `eaop-c3-m4-api` 的 `MIGRATION_DATABASE_URL`（`eaop_ai_owner`）；将 `eaop-c3-redis-reg` 改为 C2R 零暴露配置文件 + Unix Socket 探针 `eaop_redis_healthcheck.sh`（零 `--requirepass`、零 `redis-cli -a`）。
  - `tests/scripts/test_pg16_c307_m3_m4_regression_gates.py` & `tests/scripts/test_pg16_pitr_gates.py`：新增自动化门禁断言。

### 6. `C3-04`（High / 核销 `COR-06`）：静态加密备份流水线、权限先检与 WAL `fsync`
- **修改文件**：
  - `infrastructure/scripts/pg16_backup.sh`：
    - 新增 `--encrypt <auto|age|gpg|none>`、`--encrypt-recipient`、`--allow-unencrypted` 静态加密流水线：`production` 模式默认开启 `age` 加密（Fail-Closed 阻断未配密钥或未显式放行的明文生产备份），加密后立即 `rm -f` 清理明文并针对密文生成/自检 `SHA256SUMS`。
    - 修复先 `chmod 700` 后 `stat` 导致现有宽权限目录审计失效的缺陷：对已存在目录先 `stat` 校验再执行后续动作。
    - 新增失败目录自动回收（`fail_and_reclaim`），避免中断残留半成品备份目录。
    - 路径校验引入 `realpath -m`。
    - 在 `manifest.json` 中记录非敏感密钥托管元数据 `gateway_encryption_key_custody`（`gateway_encryption_key_id`、`custody_metadata_recorded`、`key_material_stored_in_backup: false`）。
  - `infrastructure/compose/docker-compose.c3-pg-pitr-src.yml`：`archive_command` 补齐 `sync`（`fsync`）落盘保证（WAL 临时文件、`.sha256` 临时文件及归档目录）。

### 7. `CON-01` 收尾 + Stage B（High / Med）：EAOP Console Nginx 网关与 `EChartBox.vue`
- **修改/新增文件**：
  - `apps/eaop-console/security_headers.conf`（新增：抽离 `X-Frame-Options`、`X-Content-Type-Options`、`Referrer-Policy`、`Permissions-Policy` 与基础 `Content-Security-Policy`）
  - `apps/eaop-console/nginx.conf`（统一改用 `location ~ ^/(?:(?:iam|ai|agent)-api/)?(?:metrics|internal|api/v1/internal)(?:/|$) { return 403; }` 封堵无尾斜杠绕过；在 `server`、`= /healthz` 与 `/assets/` 统一 `include /etc/nginx/security_headers.conf;` 解决子块 `add_header` 覆盖）
  - `apps/eaop-console/Dockerfile`（将 `security_headers.conf` 打包至 `/etc/nginx/security_headers.conf`）
  - `apps/eaop-console/src/components/EChartBox.vue`（修复 `await nextTick()` 后 `isUnmounted` 守卫、引入 `pendingSetOption` 合并避免 ResizeObserver 吞掉待执行的 `setOption`、补齐 `option=null` 清理）
  - `apps/eaop-console/tests/echart_box_stage_b.spec.ts`（新增 3 项 Stage B 生命周期与合并同步单测）

### 8. W3 运维对接项（生产镜像打包契约与生产 `.env` 模板）
- **修改/新增文件**：
  - `apps/reconcilex/backend/Dockerfile.hybrid`：通过 BuildKit `--build-context platform_core` 将 `shared/platform_core` 打包至 `/app/vendor/platform_core`（与 `/app/vendor/iam_sdk` 并列），并配置 `PYTHONPATH=/app:/app/vendor/iam_sdk:/app/vendor/platform_core`。
  - `infrastructure/docker/c2-remediation/scripts/build_release_reconcilex.sh`：新增 `--platform-core-dir` 与 `--build-context "platform_core=..."`，并在构建后执行 `python -c "import eaop_platform_core, eaop_iam_sdk"` 离线导入门禁。
  - `infrastructure/docker/c2-remediation/templates/reconcilex.prod.env.example`：登记 W3 新增生产配置项（`CORS_ALLOW_ORIGINS` 禁 `*`、`TRUSTED_PROXY_IPS`、`ALLOWED_CONNECTOR_HOSTS`、`IAM_FAIL_CLOSED_ON_REDIS_ERROR=true`）及 SFTP 生产强制 `host_key_fingerprint_sha256` 核对清单。
- **新增 W5 综合门禁测试**：`tests/scripts/test_w5_c2r_int01_gates.py`（4 项测试覆盖 `C2R-02`、`RX-03`、`INT-01`、`CON-01` 与 W3 运维打包契约）。

---

## 二、目录与安全红线核查

- **零触碰受保护目录**：`shared/`（0 变更）、`.github/workflows/`（0 变更，C3 Bash Linux CI 已通过 `CMR-W5-01` 提报总控）、`platform/iam/`（0 变更）、`apps/iam-admin/`（0 变更）、`apps/reconcilex/backend/app/`（0 变更）、`ai/*/app/{services,runtime,routing}/`（0 变更）。
- **敏感信息与内网 IP 扫描**：变更/新增文件全量扫描内网 IP 段（`192.168.*`）、私钥 PEM 标头及 Token 前缀命中数为 **0**。
- **现网零扰动**：未触碰现网 16 个核心容器、现网 DB/Redis 或 `E:\ReconcileX`。
