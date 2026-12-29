# EAOP PostgreSQL 16 独立目标恢复验证报告（C3-04）

> **所属阶段**：EAOP Phase 3.5 — C3-04（PostgreSQL 16 独立目标恢复演练与业务安全门禁验证）
> **执行分支**：`feature/phase35-pg16-reliability`
> **执行日期**：2026-12-26（UTC）
> **恢复来源（只读）**：C3-03 归档 `/home/reconcilex_ops/eaop-c3-03-archive/`（演练前后全部 6 组 `SHA256SUMS` 与 `baseline_c3_03.json` 100% 未修改）
> **安全红线**：本报告全部逻辑与物理恢复均在独立非 root 隔离容器执行；**零触碰**现网 `eaop-iam-postgres`、`reconcilex-postgres`、`eaop-iam-redis` 与 16 个现网 EAOP 容器。

---

## 一、独立隔离恢复目标环境（C3-04-02 & C3-04-04）

逻辑恢复与物理恢复严格采用**两套完全独立**的 Docker Compose 项目、容器、网络、数据卷与回环端口，互不覆盖数据目录：

| 属性 | 逻辑恢复目标（`C3-04-02`） | 物理恢复目标（`C3-04-04`） |
| --- | --- | --- |
| Compose 编排 | `infrastructure/compose/docker-compose.c3-pg-restore.yml` | `infrastructure/compose/docker-compose.c3-pg-phys-restore.yml` |
| 容器名称 / ID | `eaop-c3-pg-restore` (`b7627f14715b...`) | `eaop-c3-pg-phys-restore` (`3823071469e5...`) |
| 镜像与版本 | `postgres:16-bookworm`（PG `16.16`，`160016`） | `postgres:16-bookworm`（PG `16.16`，`160016`） |
| 运行身份（非 root） | `UID/GID 999:999`（`docker top` 全进程 `999:999`） | `UID/GID 999:999`（`docker top` 全进程 `999:999`） |
| 安全选项与限额 | `privileged=false`, `no-new-privileges:true`, `512m` / `1.0 CPU`, `json-file (10m×5)` | `privileged=false`, `no-new-privileges:true`, `512m` / `1.0 CPU`, `json-file (10m×5)` |
| 隔离网络 / ID | `eaop_c3_restore_net` (`d8962caa6c30...`) | `eaop_c3_phys_restore_net` (`4628b795d534...`) |
| 隔离数据卷 | `eaop_c3_restore_data` | `eaop_c3_phys_restore_data` |
| 回环绑定端口 | 仅 `127.0.0.1:15435 -> 5432/tcp` | 仅 `127.0.0.1:15436 -> 5432/tcp` |
| 三重安全校验 | 容器名 / 仅隔离网桥 / 仅回环 15435 全通过 | 独立卷 / 仅隔离网桥 / 仅回环 15436 全通过 |

---

## 二、逻辑备份三库完整恢复验证（C3-04-03）

### 2.1 实机缺陷捕获与修复记录

在首次使用 `infrastructure/scripts/pg16_restore_verify.sh` 执行真实 PG16 恢复时，捕获以下缺陷（原始证据留存 `/home/reconcilex_ops/eaop-c3-04-archive/logs/c3_04_03_pg_restore_nosync_defect.log`，`SHA256=2f718aa5...`）：
- **现象**：`/usr/lib/postgresql/16/bin/pg_restore: unrecognized option '--no-sync'`（退出码 `1`）。
- **根因**：PG16 中 `--no-sync` 仅属于 `pg_dump`，`pg_restore` 不支持该选项；此前脚本重定向 `>/dev/null 2>&1` 掩盖了真实 stderr。
- **修复**：移除 `pg16_restore_verify.sh` 中的 `--no-sync` 参数并保留真实错误输出；在 `tests/scripts/test_pg16_backup_restore.py` 中新增防回归断言确保永不再向 `pg_restore` 传入 `--no-sync`。修复后实机执行 `pg16_restore_verify.sh --target-container eaop-c3-pg-restore --target-db eaop_ai_restore_verify --source-db eaop_ai` 返回 `EXIT=0`（`status=RESTORE_VERIFIED`, `toc_entries=157`, `pg_major_version=16`）。

### 2.2 全局角色与三库恢复执行记录

来源归档（只读）：`/home/reconcilex_ops/eaop-c3-03-archive/logical_backups_post_fix/pg16_backup_isolated_20261226T031857Z_34682/`（恢复前再次验证全部 4 个文件 `SHA256SUMS` 匹配）。

| 恢复步骤 | 目标对象 | 开始时间（UTC） | 完成时间（UTC） | 耗时（ms） | 退出码 | 日志行数 / 归档日志 | 关键核验 |
| --- | --- | --- | --- | ---: | ---: | --- | --- |
| 1. 全局角色 | 8 个集群角色（`--no-role-passwords`） | `2026-12-26T07:11:45Z` | `2026-12-26T07:11:45Z` | `271` | `0` | `logs/restore_globals.log` | `GLOBALS_PASSWORD_LINES=0`，零真实/生产密码导入 |
| 2. IAM 库 | `eaop_iam` (`OWNER eaop_iam_owner`) | `2026-12-26T07:11:45Z` | `2026-12-26T07:11:46Z` | `771` | `0` | `173` 行 / `logs/restore_eaop_iam.log` | 18 表、42 行、69 索引、56 约束、11 FORCE RLS、2 触发器 |
| 3. AI 平台库 | `eaop_ai` (`OWNER eaop_ai_owner`) | `2026-12-26T07:11:46Z` | `2026-12-26T07:11:47Z` | `517` | `0` | `158` 行 / `logs/restore_eaop_ai.log` | 19 表、22 行、52 索引、37 约束、17 FORCE RLS、4 触发器、双 Alembic 版本表 |
| 4. ReconcileX 库 | `reconcilex` (`OWNER reconcilex_owner`) | `2026-12-26T07:11:47Z` | `2026-12-26T07:11:48Z` | `1,263` | `0` | `339` 行 / `logs/restore_reconcilex.log` | 32 表、30 行、112 索引、117 约束、29 FORCE RLS、5 触发器 |
| **三库合计** | **69 表 / 94 行** | — | — | **`2,592`** | **`0`** | 归档 `SHA256SUMS` 已校验 | 数据完整率 **100.00%**，扩展 `plpgsql 1.0`，UUIDv7 主键（`sequence_count=0`，新增无主键冲突） |

---

## 三、物理备份独立恢复验证（C3-04-04）

来源归档（只读）：`/home/reconcilex_ops/eaop-c3-03-archive/physical_basebackup_20261226T031000Z/eaop-c3-pg-src_basebackup_20261226T031000Z.tar.gz`（恢复前校验 `SHA256=2d080ddecc90...` 与 `backup_manifest` 一致）。

1. **解压与前置完整性校验**：将压缩包解压至独立数据卷 `eaop_c3_phys_restore_data`，启动前执行 `pg_verifybackup /target_vol/pgdata` 输出 **`backup successfully verified`**（退出码 `0`），耗时 `1,602 ms`；以 `999:999` + `0700` 授权目录。
2. **WAL 回放与一致恢复点实证**（完整启动日志归档于 `logs/restore_physical_startup.log`）：
   - `starting backup recovery with redo LSN 0/3000028, checkpoint LSN 0/3000060, on timeline ID 1`
   - `completed backup recovery with redo LSN 0/3000028 and end LSN 0/3000100`
   - `consistent recovery state reached at 0/3000100`
   - `checkpoint complete ... lsn=0/4000028, redo lsn=0/4000028`
   - `database system is ready to accept connections`
3. **控制文件与读写状态核验**：
   - `pg_controldata`：`pg_control version number=1300`、`Catalog version number=202307071`、`Database cluster state=in production`、`Latest checkpoint location=0/4000028`、`TimeLineID=1`。
   - 运行态探针：`pg_is_in_recovery() = false`、`transaction_read_only = off`；执行事务性 `CREATE TABLE + INSERT + SELECT + ROLLBACK` 读写探针通过（`RW_PROBE_COUNT=1`）。
4. **物理恢复基线比对**：导出 `baseline_c3_04_physical.json`（`SHA256=979b41b8...`）并与 `baseline_c3_03.json` 逐字段比对，三库 69 表 / 94 行 / 233 索引 / 210 约束 / 57 FORCE RLS / 11 触发器 / 4 条 Alembic 版本链 **100.00% 完全一致（0 差异）**。

---

## 四、三方基线比对与恢复后业务回归（C3-04-07）

- **结构与数据基线对比 JSON**：已沉淀至仓库 [c3_04_baseline_diff.json](file:///E:/Enterprise-AI-Operations-Platform/docs/audit/evidence/c3_04_baseline_diff.json)（`logical_restore_vs_c303.matched=true`、`physical_restore_vs_c303.matched=true`、`data_completeness_pct=100.0`）。
- **隔离环境业务回归**（在独立网络 `eaop_c3_restore_net` 使用 `SQLAlchemy QueuePool` + `psycopg3` 仅连接 `eaop-c3-pg-restore`，**严禁连接现网 M3/M4 容器**）：
  1. **三库连通性与基础查询**：`eaop_iam`、`eaop_ai`、`reconcilex` 全部 `PASS`。
  2. **IAM 组织树与连接池跨租户重置安全**：同一连接池连接在 East 租户事务提交后，新事务未设置租户上下文返回 `0` 行，切换至 West 租户仅见 West 自身 1 条成员记录，零跨事务上下文泄漏（`PASS`）。
  3. **三库事务提交、回滚与 CRUD**：验证 `eaop_iam`（`iam_sod_policies` 插入→更新→读取→清理）、`eaop_ai`（`agent_session_memories` 插入→`ROLLBACK` 验证 0 行）、`reconcilex`（`Decimal("50.0000")` 精确校验 + `task_checkpoints` CRUD 清理），事后三库精确行数复核保持 `42 / 22 / 30` 不变（`PASS`）。
  4. **索引有效性与查询计划**：三库 233 个索引 `indisvalid=true AND indisready=true`（`0` 失效索引），`EXPLAIN (FORMAT JSON)` 验证全部命中 `Index Scan`（`ix_iam_org_units_tenant_id`、`ix_agent_runs_tenant_status`、`ix_std_tx_pbkey`）（`PASS`）。
  5. **连接池并发健康度**：3 个独立 `QueuePool(pool_size=4, max_overflow=2, pool_pre_ping=True)` 并行执行 12 个跨租户任务全部成功，归还后 `checked_out_after == 0`（零连接泄漏）（`PASS`）。
