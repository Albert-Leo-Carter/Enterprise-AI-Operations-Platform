# EAOP PostgreSQL 16 WAL 归档与时间点恢复（PITR）维护窗口方案

> **文档定位**：EAOP 现网双 PostgreSQL 16.16 实例（`eaop-iam-postgres`、`reconcilex-postgres`）开启 WAL 连续归档与 PITR（Point-in-Time Recovery）能力的架构设计、隔离演练规划及未来现网独立维护窗口实施方案。  
> **审批状态**：**方案归档，待独立维护窗口授权（NOT APPLIED TO PRODUCTION）**。  
> **严格红线声明**：C3-02 阶段**未修改**现网任何 PostgreSQL 参数、未开启现网 `archive_mode`、未重启现网容器；WAL/PITR 实际演练将严格限定在后续获批的 **C3-06 隔离 PostgreSQL 16 测试实例** 中执行。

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
2. **安全幂等 `archive_command`**（拒绝静默覆盖已有 WAL 段，原子重命名避免半写文件）：
   ```ini
   archive_mode = on
   archive_timeout = 300
   wal_compression = pglz
   archive_command = 'test ! -f /var/lib/postgresql/wal_archive/%f && cp %p /var/lib/postgresql/wal_archive/%f.tmp && mv /var/lib/postgresql/wal_archive/%f.tmp /var/lib/postgresql/wal_archive/%f'
   ```
3. **WAL 连续性检查机制**：
   - 定期检查 `pg_stat_archiver`：确认 `failed_count = 0`（或无持续增长）、`last_archived_time` 距当前不超过 `archive_timeout + 120s`。
   - 对归档目录中的 24 位十六进制 WAL 文件名（`TTTTTTTTLLLLLLLLSSSSSSSS`）按时间线与段号排序校验连续性，若发现断档立即触发 P1 告警并补做一次全量 `pg_basebackup` 建立新连续基线。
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

## 三、C3-06 隔离测试实例 PITR 演练规划（与现网 100% 隔离）

在后续获批的 **C3-06** 阶段，将使用独立隔离容器 `eaop-c3-pg-pitr`（独立网络 `eaop_c3_test_net`、独立卷 `eaop_c3_pitr_data` + `eaop_c3_pitr_wal`、仅绑定 `127.0.0.1:15436`）完成完整端到端 PITR 实证：
1. 在 `eaop-c3-pg-pitr` 中启用 `archive_mode=on` 与上述 `archive_command`。
2. 写入 T1 阶段基线数据并执行 `pg_basebackup` 生成物理基线。
3. 写入 T2 阶段增量业务记录，记录精确时间戳 **`T_SAFE`** 并执行 `SELECT pg_switch_wal()`。
4. 在 T3 阶段模拟误删表（`DROP TABLE`）或误删全表数据（`DELETE`），再次执行 `SELECT pg_switch_wal()`。
5. 使用物理基线 + `eaop_c3_pitr_wal` + `recovery.signal` + `recovery_target_time = T_SAFE` 启动全新隔离恢复容器 `eaop-c3-pg-pitr-restored`。
6. 验证：T1 + T2 全部记录 100% 恢复，T3 误操作未生效，记录完整恢复耗时（实测 PITR RTO）并彻底清理所有 `eaop-c3-*` 隔离对象。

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
