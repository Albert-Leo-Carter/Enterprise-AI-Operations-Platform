# EAOP PostgreSQL 16 连续 WAL 归档与 PITR 实测验证及 RPO/RTO 分析报告（C3-06）

> **所属阶段**：EAOP Phase 3.5 — `C3-06`（PostgreSQL 16 连续 WAL 归档与任意时间点恢复 PITR：`C3-06-02 → C3-06-07`）
> **演练环境**：受控隔离非 root 容器 `eaop-c3-pg-pitr-src`（`127.0.0.1:15438`）与 `eaop-c3-pg-pitr-dst`（`127.0.0.1:15439`），PostgreSQL `16.16`（`postgres:16-bookworm`），与现网 16 容器 / 生产数据库 / Redis 物理零接触
> **验证日期**：2026-12-26（UTC）
> **机器可读证据**：`docs/audit/evidence/c3_06_pitr_verification_report.json`（VM 完整归档：`/home/reconcilex_ops/eaop-c3-06-archive/`，`chmod 700`，17 份文件共 `88 KB`）

---

## 一、独立 PITR 隔离环境与连续 WAL 归档实测（C3-06-02 & C3-06-03）

### 1.1 隔离双实例编排与安全加固

依据 `infrastructure/compose/docker-compose.c3-pg-pitr-src.yml` 与 `infrastructure/compose/docker-compose.c3-pg-pitr-dst.yml` 构建全隔离环境：
- **源实例 `eaop-c3-pg-pitr-src`**：非 root `UID/GID 999:999`、`privileged=false`、`no-new-privileges:true`、`512m / 1.0 CPU / pids=256`、`json-file (10m x 5)`、仅绑定 `127.0.0.1:15438`，挂载独立数据卷 `eaop_c3_pitr_src_data` 与独立 WAL 归档卷 `eaop_c3_pitr_wal_archive`；冷启至 `pg_isready=2,781 ms` / `healthy=5,893 ms`。
- **目标实例 `eaop-c3-pg-pitr-dst`**：非 root `999:999`、独立网络 `eaop_c3_pitr_dst_net`、独立数据卷 `eaop_c3_pitr_dst_data`、**只读挂载独立 WAL 副本卷 `eaop_c3_pitr_wal_replay:ro`**（确保所有负向破坏演练绝不触碰原始 WAL 归档）、仅绑定 `127.0.0.1:15439`、`restart: "no"`。
- **三库同构初始装载**：从 C3-03 只读逻辑备份恢复 `eaop_iam`（18 表 / 42 行 / 11 FORCE RLS / 2 Append-Only）、`eaop_ai`（19 表 / 22 行 / 17 FORCE RLS / 4 Append-Only）、`reconcilex`（32 表 / 30 行 / 29 FORCE RLS / 5 Append-Only），合计 `69` 表 / `94` 行 / `233` 索引 / `210` 约束 / `57` FORCE RLS / `11` Append-Only 触发器。

### 1.2 连续 WAL 归档与故障自愈实证（`C3-06-03`）

- **生效参数**：`wal_level=replica`、`archive_mode=on`、`archive_timeout=1min`（`60s`）、`wal_compression=pglz`、`fsync=on`、`synchronous_commit=on`。
- **原子归档 + SHA256 伴随校验命令**：先检测目标不存在（`test ! -f` 拒绝静默覆盖），复制至 `.tmp`，生成 `<wal>.sha256` 后再原子 `mv` 就位。
- **实测结果**：
  1. **手工 WAL 切换延迟**：写入恢复点并执行 `pg_switch_wal()`（`0/30000A8`），`archived_count` 由 `2 → 3`，端到端归档延迟 **`565 ms`**。
  2. **`archive_timeout=60s` 真实自动触发**：向 `eaop_iam` 写入微量事务且**不执行** `pg_switch_wal()`，等待静默超时触发，**`59,338 ms`（`59.34 s`）** 后 `archived_count` 自动由 `3 → 4`（生成 `000000010000000000000004` + `.sha256`）。
  3. **归档失败检测与自动追平**：对隔离 `/var/lib/postgresql/wal_archive` 执行 `chmod 500` 模拟真实存储只读故障，触发 WAL 切换后：
     - `pg_stat_archiver.failed_count` 立即由 `0 → 1`（`last_failed_wal=000000010000000000000005`）；
     - 监控脚本 `infrastructure/scripts/pg16_pitr_verify.sh check-archiver` 立即告警并返回退出码 **`25`**（`status=FAIL`）；
     - PostgreSQL 16 自动将待归档段保留于 `pg_wal/archive_status/*.ready`（`QUEUED_READY_WAL_SEGMENTS=1`），零数据丢失；
     - 执行 `chmod 700` 恢复归档目录写权限后，PG16 在 **`1,271 ms`** 内自动追平全部积压队列（`archived_count: 4 → 5`，`READY_QUEUE_AFTER=0`），随后 `check-wal-dir` 全量校验 5 段 WAL 连续性与 SHA256 全部 `PASS`。

---

## 二、物理基础备份与 4 阶段确定性业务时间线（C3-06-04）

1. **物理基础备份（`pg_basebackup`）**：
   - 执行参数：`--format=tar --gzip --checkpoint=fast --wal-method=fetch --manifest-checksums=SHA256`
   - 起止时间：`2026-12-26T13:35:29Z → 2026-12-26T13:35:31Z`，耗时 **`1,609 ms`**
   - 备份体积与校验：`base.tar.gz` = `6,593,957 Bytes`（`6.3 MiB`，`SHA256=7c983adc...`）；`backup_manifest`（`447 KiB`，`SHA256=fb5c298a...`）
   - WAL 边界：`START WAL LOCATION = 0/7000028`（`000000010000000000000007`）、`CHECKPOINT = 0/7000060`、`STOP LSN = 0/8000000`、`START TIMELINE = 1`；归档备份历史文件 `000000010000000000000007.00000028.backup` 正常生成。
2. **4 阶段确定性业务时间线（全部经最小权限 `*_app` 角色带租户上下文写入，分段归档）**：

| 阶段 | UTC 时间戳 | WAL LSN & 归档段 | 业务内容与累计三库行数 |
| :---: | --- | --- | --- |
| **Base** | `13:35:29Z` | `0/7000028`（`...0007`） | C3-03 同构初始基线：`42 \| 22 \| 30` = **`94` 行** |
| **Stage T1** | `13:35:35.767128+00` | `0/90013F8`（`...0009`） | 三库正常业务提交各 2 行（审计 + 业务表）：`44 \| 24 \| 32` = **`100` 行** |
| **Stage T2** | `13:35:40.889485+00`（`T2_SAFE_TIME`） | `0/A000260`（`...000A`） | 精确单事务 **`XID=1513`** 写入 `C306_T2_TARGET_TX_POLICY`：`45 \| 24 \| 32` = **`101` 行** |
| **Stage T3** | `13:35:43.779195+00` | `0/B000860`（`...000B`） | 模拟人工误操作：`DELETE` T1/T2 策略与任务检查点、`UPDATE` 篡改 `c306-t1-mem-ai`、写入 T3 脏记录 + 1 笔显式 `ROLLBACK` 探针 |
| **Stage T4** | `13:35:46.687740+00` | `0/C000288`（`...000C`） | 二次 `chmod 500` 归档中断期间提交 `C306_T4_POST_FAULT_RECOVERY`（`failed_count: 1→2`），恢复权限后自动补齐归档 |

演练前全量 WAL 归档共 **12 段**（`000000010000000000000001` 至 `00000001000000000000000C`），`check-wal-dir` 确认零缺口、零缺失 SHA256、零损坏（占用 `193 MiB` / `201,332,225 Bytes`）。

---

## 三、六大 PITR 场景实测结果与安全门禁（C3-06-05 & C3-06-06）

每次演练前均在隔离目标卷重新解压 `base.tar.gz` 并执行 **`pg_verifybackup`** 校验通过，再注入 `recovery.signal` 与目标参数（负向测试仅修改一次性副本卷 `eaop_c3_pitr_wal_replay`，原始归档卷全程只读零改动）：

| 场景 | PITR 目标配置 | 实测关键日志 / 退出码 | 数据与状态核验 | 耗时（promote / healthy） | 结论 |
| --- | --- | --- | --- | ---: | :---: |
| **场景 1**：指定时间点恢复 | `recovery_target_time = '2026-12-26 13:35:40.889485+00'` | `selected new timeline ID: 2`；`pg_is_in_recovery=f`；`read_only=off` | T1+T2 100% 保留（`45\|24\|32=101` 行），T3 误操作 100% 撤销，0 未提交泄漏 | `3,450 ms` / `6,329 ms`（`pg_isready=2,566 ms`） | **PASS** |
| **场景 2**：指定事务前恢复 | `recovery_target_xid = '1513'`，`inclusive = false` | `recovery stopping before commit of transaction 1513` | T1 存在、**T2 (`XID=1513`) 不存在**、T3 不存在（`eaop_iam=44` 行，`1\|0\|0`） | `1,654 ms` / `5,893 ms` | **PASS** |
| **场景 3**：指定事务后恢复 | `recovery_target_xid = '1513'`，`inclusive = true` | `recovery stopping after commit of transaction 1513` | T1 存在、**T2 (`XID=1513`) 存在**、T3 不存在（`eaop_iam=45` 行，`1\|1\|0`） | `1,646 ms` / `5,872 ms` | **PASS** |
| **场景 4**：归档中断后重放 | `recovery_target_timeline = 'latest'`（全量归档尾端） | 完整重放中断期间排队并自动补齐的 `...000C` WAL 段 | `C306_T4_POST_FAULT_RECOVERY = 1` 完整找回 | `1,660 ms` / `5,881 ms` | **PASS** |
| **场景 5a**：WAL 损坏负向测试 | 篡改副本 `...000A` 偏移 `128` 处 64 字节（`0x5A`） | 脚本前置拦截 **`rc=23`**；绕过前置后 PG16 CRC32C 报错 `incorrect resource manager data checksum in record at 0/A000028` + `FATAL`，**容器退出码 `1`** | 拒绝生成损坏库，原始归档卷 100% 完好 | 瞬时拦截（`< 1s`） | **PASS** |
| **场景 5b**：WAL 缺失负向测试 | 删除副本中段 `...000A`（保留 `...0009` 与 `...000B/000C`） | 脚本前置检出缺口 **`rc=24`**；绕过前置后 PG16 报错 `FATAL: recovery ended before configured recovery target was reached`，**容器退出码 `1`** | 拒绝误 promote 残缺库，原始归档卷 100% 完好 | 瞬时拦截（`< 1s`） | **PASS** |
| **场景 6**：新时间线 2 持续写入 | 在场景 1 提升后的 Timeline 2 跨三库写入并切换 WAL | `00000002.history`：`1 0/B000230 before 2026-12-26 13:35:43.289097+00`；生成新时间线 WAL **`00000002000000000000000B`** | 三库新写入 `1\|1\|1` 提交并持久化正常 | 实时写入 | **PASS** |

### `C3-06-06` 恢复后全量结构与安全门禁（在场景 1 提升后的 Timeline-2 实例上实测）
- **结构基线**：`69` 张表（`18/19/32`）、`233` 个索引（**`0` 无效/未就绪索引**）、`210` 个约束（`56/37/117`）、`4` 条 Alembic 链完整（`0001_init_eaop_iam` / `0001_init_model_gateway` / `0002_init_agent_engine` / `0005_add_iam_identity_mapping`）。
- **权限与多租户隔离**：`0` 提权角色（6 个业务角色全部 `NOSUPERUSER / NOBYPASSRLS / NOCREATEDB / NOCREATEROLE`）；57 张表 `FORCE RLS` 持续生效——三库 `*_app` 未设租户均见 `0` 行、本租户精确可见（`2/3/3`）、跨租户见 `0` 行且跨租户 `INSERT` 被 `row-level security policy` 拒绝（`rc=3`）。
- **防篡改审计**：11 个 Append-Only 触发器全部有效——三库表主 `*_owner` 带租户上下文执行 `DELETE` 全部被 `append-only` 触发器阻断（`rc=3|3|3`）。
- **未提交事务隔离**：显式回滚/未提交探针行 `0` 泄漏。

---

## 四、性能、RPO、RTO 与磁盘增长趋势分析（C3-06-07）

### 4.1 实测性能指标汇总

| 维度 | 实测数值 | 说明与工程解读 |
| --- | ---: | --- |
| 基础备份耗时 / 压缩体积 | `1,609 ms` / `6.3 MiB`（`6,593,957 B`） | 源库 PGDATA `147 MiB`（`154,041,164 B`），压缩比约 `23.4×` |
| WAL 单段归档延迟（含原子写 + SHA256） | `565 ms` | 包含 16 MiB 段复制 + SHA256 计算 + 原子重命名 |
| `archive_timeout=60s` 自动切换延迟 | `59,338 ms` | 精确契合 60 秒静默上限，保障低流量窗口 RPO 有界 |
| 归档中断后自动追平延迟 | `1,271 ms` | 权限恢复后自动清空 `.ready` 队列 |
| PITR 恢复耗时（目标时间点 / 事务前 / 事务后 / 全量重放） | **`1.65 s – 3.45 s`**（至 promote） / **`5.87 s – 6.33 s`**（至 `healthy`） | 远低于 C3-02 设定的 `<= 15 分钟` 物理恢复 RTO 目标；`healthy` 约 `~4s` 来自 `5s` 探针周期 |
| **已归档 WAL 精确 RPO** | **`0` 已提交事务（单事务 / 微秒级精度）** | 对已归档段内的任意时间点/XID 均可做到精确到单事务的前/后切割 |
| **宿主全毁场景最坏 RPO 上界** | **`<= archive_timeout`（隔离实测 `60s`；生产规划 `300s`）** | 若宿主机连同本地 `pg_wal` 同时物理损毁且未部署同步流复制备库，尚未切段归档的活跃段最多丢失 `archive_timeout` 窗口内的数据 |
| **WAL 归档磁盘增长观测** | `12` 段 = `193 MiB`（固定 `16 MiB/段` + `91 B/sha256`） | **重要运维发现**：低流量下配置 `archive_timeout=60s` 且有持续写探针时，每分钟产生 1 个 16 MiB 完整段（`~960 MiB/h`、`~22.5 GiB/天`）；因此生产环境采用 `archive_timeout=300s`（最坏 `~4.5 GiB/天`）并建议叠加 `gzip/zstd` 归档压缩（低流量空填充段可压缩 `> 95%`，将日占用降至 `< 200 MiB/天`）！ |

### 4.2 不同数据规模恢复表现与诚实声明（严禁以小推大）

> **强制声明**：本次实测数据规模较小（三库同构逻辑规模 `~31 MiB`、PGDATA `~147 MiB`、12 段 WAL `193 MiB`），实测 `1.65–6.33 s` 的 PITR RTO **仅证明 PG16 归档链路、校验脚本、恢复信号与时间线切换机制正确无误，绝不能直接线性外推为生产 GB/TB 级数据库的恢复耗时**。

| 估算数据规模（参考区间，非实测值） | 主要耗时瓶颈 | 建议工程优化策略 |
| --- | --- | --- |
| `< 1 GiB`（当前现网三库 `~31 MiB`） | 容器启动与 `healthcheck` 采样（`< 1 min`） | 保持现有 `pg_basebackup` + 独立 WAL 卷方案即可满足 `RTO <= 15 min` |
| `10 GiB – 50 GiB` | `base.tar.gz` 磁盘解压 + 连续 WAL 回放 I/O（预计 `5–25 min`） | 采用 `zstd` 多线程压缩、缩短全量 `pg_basebackup` 周期至每日 1 次以减少待重放 WAL 段数、挂载独立 SSD/NVMe 备份盘 |
| `> 100 GiB` | 全量物理拷贝与海量 WAL 顺序回放（可能超过 `30 min`） | 引入 `pgBackRest` 增量/差异物理备份 + 并行 WAL 预取（`process-max`）+ 独立异机物理热备（Streaming Standby）实现秒级切换与近零 RPO |
