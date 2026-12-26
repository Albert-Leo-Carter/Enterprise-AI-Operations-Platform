# EAOP PostgreSQL 16 WAL 归档与时间点恢复（PITR）维护窗口方案

> **文档定位**：EAOP 现网双 PostgreSQL 16.16 实例（`eaop-iam-postgres`、`reconcilex-postgres`）开启 WAL 连续归档与 PITR（Point-in-Time Recovery）能力的架构设计、C3-06 隔离实测结果及未来现网独立维护窗口实施方案。  
> **审批状态**：**C3-06 隔离环境连续 WAL 归档与 6 场景 PITR 已实测 `PASS`；现网生产开启仍待独立维护窗口授权（NOT APPLIED TO PRODUCTION）**。  
> **严格红线声明**：截至 C3-06 完成，**未修改**现网任何 PostgreSQL 参数、未开启现网 `archive_mode`、未重启现网容器；全部 WAL 归档与 PITR 实测均严格在独立非 root 隔离实例（`eaop-c3-pg-pitr-src` / `eaop-c3-pg-pitr-dst`）中完成并已清理归零。

---

## 一、现网双 PG16 实例 WAL 基线（C3-01 只读核实）

| 参数项 | `eaop-iam-postgres` 现网值 | `reconcilex-postgres` 现网值 | 启用 PITR 目标值 | 说明 |
| --- | --- | --- | --- | --- |
| `wal_level` | `replica` | `replica` | `replica`（保持不变） | 已满足物理复制与 PITR 要求 |
| `archive_mode` | **`off`** | **`off`** | **`on`** | 修改需重启 PostgreSQL 实例（计划维护窗口） |
| `archive_command` | `(disabled)` | `(disabled)` | 幂等归档脚本（见第二节） | `test ! -f <dst> && cp %p <dst>`（或压缩归档） |
| `archive_timeout` | `0 s` | `0 s` | `300 s`（5 分钟） | 保障低流量时段最大 WAL 归档 RPO `<= 5m` |
| `wal_compression` | `off` | `off` | `lz4` 或 `pglz` | 降低 WAL 归档磁盘写入与空间占用 |
| `max_wal_size` / `min_wal_size` | `1024 MB` / `80 MB` | `1024 MB` / `80 MB` | `1024 MB` / `80 MB` | 保持稳健，避免过度占盘 |
| `checkpoint_timeout` | `300 s` | `300 s` | `300 s`（`completion_target=0.9`） | 控制崩溃恢复前滚时间与 I/O 平滑 |
| 容器日志轮转 | `LogOpt={}` | `LogOpt={}` | `json-file: 10m x 5` | 建议在同维护窗口一并补齐容器日志上限 |

---

## 二、WAL 归档与 PITR 核心技术设计

### 2.1 WAL 存储目录与幂等归档命令

1. **独立持久化 WAL 归档卷**（绝不与 PGDATA 混放同一子目录，防止清理误删）：
   - `eaop-iam-postgres` → 挂载独立卷 `eaop_iam_pg_wal_archive:/var/lib/postgresql/wal_archive`（目录权限 `0700`，属主 `postgres:postgres`）。
   - `reconcilex-postgres` → 挂载独立卷 `reconcilex_pg_wal_archive:/var/lib/postgresql/wal_archive`（目录权限 `0700`，属主 `postgres:postgres`）。
2. **安全幂等 + SHA256 伴随校验 `archive_command`**（拒绝静默覆盖已有 WAL 段，原子重命名避免半写文件，并同步落盘 `.sha256` 伴随校验文件——已在 C3-06 实机验证）：
   ```ini
   archive_mode = on
   archive_timeout = 300
   wal_compression = pglz
   archive_command = 'test ! -f /var/lib/postgresql/wal_archive/%f && cp %p /var/lib/postgresql/wal_archive/%f.tmp && (cd /var/lib/postgresql/wal_archive && sha256sum %f.tmp | sed '\''s/\.tmp//'\'' > %f.sha256.tmp && mv %f.sha256.tmp %f.sha256 && mv %f.tmp %f)'
   ```
3. **WAL 连续性与完整性巡检工具**：
   - 使用 `infrastructure/scripts/pg16_pitr_verify.sh check-archiver` 定期检查 `pg_stat_archiver`（确认 `archive_mode=on`、`failed_count = 0`、退出码 `25` 触发告警）。
   - 使用 `infrastructure/scripts/pg16_pitr_verify.sh check-wal-dir` 对归档目录中的 24 位十六进制 WAL 文件名（`TTTTTTTTLLLLLLLLSSSSSSSS`，支持 `0xFF → 0x00` 跨日志号进位）校验连续性与 `.sha256` 完整性（缺口退出码 `24`、损坏退出码 `23`）；若发现断档立即触发 P1 告警并补做全量 `pg_basebackup`。
   - **磁盘增长预算（C3-06 实测校准）**：每段未压缩 WAL 固定 `16 MiB`；在 `archive_timeout=300s` 下若持续有微量写入，每日最坏约产生 `288 段 ≈ 4.5 GiB`。生产维护窗口开启前必须配置独立大容量归档盘，或在 `archive_command` 中叠加 `gzip`/`zstd` 归档压缩（低流量段可压缩 `> 95%`）并严格执行 `pg_archivecleanup` 滚动回收。
4. **WAL 保留与安全清理**：
   - 仅在新的每周 `pg_basebackup` **成功完成并通过校验**后，方可使用 `pg_archivecleanup /var/lib/postgresql/wal_archive <oldest_kept_wal_from_basebackup>` 清理早于倒数第二份物理基线的陈旧 WAL 段，严禁粗暴 `rm -rf`。

### 2.2 时间点恢复（PITR）标准流程设计

1. **准备干净隔离目标目录**：严禁在生产 PGDATA 上直接操作；将目标时间点之前最近一份已校验的 `pg_basebackup` 解压至隔离恢复实例的数据目录（`chmod 0700`）。
2. **注入恢复信号与目标配置**：
   - 在恢复数据目录创建空标记文件：`touch <pgdata>/recovery.signal`。
   - 在 `postgresql.auto.conf` 追加：
     ```ini
     restore_command = 'cp /var/lib/postgresql/wal_archive/%f %p'
     recovery_target_time = '2026-12-26 02:15:00+00'
     recovery_target_inclusive = true
     recovery_target_action = 'promote'
     ```
3. **隔离启动与边界核验**：启动隔离 PG16 容器，观测日志出现 `recovery stopping before/after commit of transaction ...` 与 `database system is ready to accept connections`；随后查询误操作时间点前已提交记录存在、误操作时间点后破坏语句未生效。

---

## 三、C3-06 隔离测试实例 PITR 实测结果（已完成 · PASS）

在 **C3-06** 阶段已使用独立非 root 隔离容器 `eaop-c3-pg-pitr-src`（`127.0.0.1:15438`、`eaop_c3_pitr_wal_archive`）与 `eaop-c3-pg-pitr-dst`（`127.0.0.1:15439`、只读副本卷 `eaop_c3_pitr_wal_replay:ro`）完成全链路实证（完整报告见 `docs/ops/EAOP-PG16-PITR-VERIFICATION.md`、标准操作 SOP 见 `docs/ops/EAOP-PG16-PITR-SOP.md`）：
1. 连续 WAL 归档实测 `PASS`：手工切换延迟 `565 ms`、`archive_timeout=60s` 在 `59.34s` 自动触发、`chmod 500` 故障被 `pg_stat_archiver` 与 `check-archiver`（`rc=25`）准确捕获并在 `chmod 700` 后 `1,271 ms` 自动追平全部队列。
2. 物理基础备份实测 `PASS`：`pg_basebackup` 耗时 `1,609 ms`（`6.3 MiB`，Timeline `1`，`0/7000028`），恢复前 `pg_verifybackup` 全部通过。
3. 六大 PITR 场景实测全 `PASS`：时间戳精准恢复（`3.45s` promote 至 Timeline 2，101 行完整、T3 误操作 100% 撤销）、指定事务 `XID=1513` 前/后精确切割（`1.65s` / 44 vs 45 行）、归档中断后补齐段完整重放（`1.66s`）、时间线 2 三库持续写入生成 `00000002000000000000000B`，以及 WAL 损坏（前置 `rc=23` + PG16 CRC32C 拒绝 `rc=1`）与 WAL 缺失（前置 `rc=24` + PG16 `FATAL` `rc=1`）双负向测试全拦截。
4. 恢复后三库 69 表 / 233 索引（0 无效）/ 210 约束 / 57 FORCE RLS / 11 Append-Only 表主防篡改 / 4 条 Alembic 链全部通过，隔离资源清理归零且现网 16 容器零扰动。

---

## 四、现网开启 WAL 归档维护窗口实施计划（待独立授权）

> **前提条件**：① C3-03 至 C3-07 隔离演练全部 PASS；② 宿主机磁盘完成容量确认（可用空间 `>= 5 GB`，建议挂载独立备份/WAL 盘以控制根分区低于 `75%`）；③ 获得项目负责人明确维护窗口批准。

### 4.1 窗口前准备（T-20m）

1. 通知各业务方（ReconcileX / IAM / Console / AI 平台）预计维护窗口（15 分钟，每个 PG16 实例单次重启中断 `< 10s`）。
2. 对两个实例分别执行一次全量一致性 `pg_dump -Fc` + `pg_dumpall --globals-only` 并完成 `SHA256SUMS` 与 `pg_restore --list` 校验，留存至 `~/backups/pitr_pre_enable_<ts>/`（`chmod 700`）。
3. 备份原 `platform/iam/docker-compose.yml` 与 `apps/reconcilex/docker-compose.yml` 并计算 SHA256。

### 4.2 分实例滚动切换（先 `eaop-iam-postgres`，校验通过后再切换 `reconcilex-postgres`）

1. 创建独立命名 WAL 卷（`eaop_iam_pg_wal_archive` / `reconcilex_pg_wal_archive`）及只读挂载的 `postgresql.pitr.conf`。
2. 更新对应 Compose 配置（挂载 WAL 卷 + 配置 `config_file` 或 `-c archive_mode=on -c archive_command=... -c archive_timeout=300 -c wal_compression=pglz` + 补充 `json-file 10m×5` 日志轮转），执行 `docker compose up -d --no-deps <pg_service>`（**严禁使用 `down -v`**）。
3. 等待 `pg_isready` 恢复 `healthy`（`< 10s`），核查：
   - `SHOW archive_mode;` == `on`
   - `SELECT pg_switch_wal();` 后检查 WAL 归档卷内出现新归档段且 `pg_stat_archiver.failed_count = 0`。
   - 验证上层服务健康：IAM (`:8090/health/ready`)、M3 (`:8095/health/ready`)、M4 (`:8096/health/ready`)、ReconcileX (`:8088/healthz`) 全部 `200`。
4. 紧接执行首次基线 `pg_basebackup`，建立首个可用于 PITR 的完整物理基线并计算 SHA256。

### 4.3 维护窗口失败回滚步骤（RTO `< 60s`，零数据丢失）

若重启后出现归档命令报错（`failed_count > 0`）、权限拒绝或容器未在 30 秒内进入 `healthy`：
1. 立即将变更前备份的 `docker-compose.yml` 还原（移除 `archive_mode=on` 与 WAL 参数，保持原 `eaop_iam_pg_data` / `reconcilex_pg_data` 卷原封不动）。
2. 执行 `docker compose up -d --no-deps <pg_service>` 恢复原参数启动。
3. 验证 `pg_isready` 为 `healthy`、三库表数与上层业务 `/health/ready` 恢复 `200`。
4. 保留 WAL 卷与日志现场用于根因定位，严禁删除原有数据卷或执行 `DROP DATABASE`。
