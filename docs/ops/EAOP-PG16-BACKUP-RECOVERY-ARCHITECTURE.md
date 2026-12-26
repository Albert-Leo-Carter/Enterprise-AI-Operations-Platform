# EAOP PostgreSQL 16 三库统一备份与恢复架构设计

> **项目名称**：Enterprise AI Operations Platform（EAOP）  
> **所属阶段**：Phase 3.5 — C3-02（PostgreSQL 16 备份架构设计与脚本实现）  
> **适用实例**：`eaop-iam-postgres`（`eaop_iam`、`eaop_ai`）、`reconcilex-postgres`（`reconcilex`）  
> **文档状态**：设计方案已完成；**本阶段严禁连接现网库执行备份、写操作或开启 WAL 归档**，所有实测验证将在获批后的 C3-03 至 C3-07 隔离 PostgreSQL 16 实例中依次完成。

---

## 一、总体架构与双实例三库精确映射

基于 C3-01 现网全量只读盘点，EAOP 平台生产态由 **2 个独立 PostgreSQL 16.16（`postgres:16-bookworm`）容器实例** 承载 **3 个核心业务数据库**：

| 逻辑层 | 容器实例名 | 本机绑定端口 | Docker 网络 | 持久化卷 | 业务数据库 | 当前规模 | 表 / FORCE RLS / 触发器 | Alembic 版本链 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **集团共享 IAM** | `eaop-iam-postgres` | `127.0.0.1:5433` | `eaop_iam_net` | `eaop_iam_pg_data` | `eaop_iam` | `9.94 MB` | `18` 表 / `11` FORCE RLS / `2` Append-Only | `alembic_version` = `0001_init_eaop_iam` |
| **集团共享 AI (M3+M4)** | `eaop-iam-postgres` | `127.0.0.1:5433` | `eaop_iam_net` | `eaop_iam_pg_data` | `eaop_ai` | `9.81 MB` | `19` 表 / `17` FORCE RLS / `4` Append-Only | 双链：`alembic_version` (`0001_init_model_gateway`) + `alembic_version_agent` (`0002_init_agent_engine`) |
| **独立业务应用** | `reconcilex-postgres` | `127.0.0.1:5432` | `reconcilex_backend_net` | `reconcilex_pg_data` | `reconcilex` | `11.44 MB` | `32` 表 / `29` FORCE RLS / `5` Append-Only | `alembic_version` = `0005_add_iam_identity_mapping` |

### 关键架构约束

1. **角色先序依赖**：`eaop_iam` 与 `reconcilex` 的数据库级 Owner 为 `postgres`，而业务表 Owner 分别为 `eaop_iam_owner` 与 `reconcilex_owner`；`eaop_ai` 库与表均归属 `eaop_ai_owner`，运行时由非特权 `NOBYPASSRLS` 角色（`eaop_iam_app`、`eaop_ai_app`、`reconcilex_app`）访问。因此**必须按实例分别备份全局角色，恢复时必须先还原角色再还原业务库**。
2. **双链 Alembic 与不可变审计**：`eaop_ai` 同时包含两张 Alembic 版本表（`alembic_version`、`alembic_version_agent`），三库共含 `57` 张 `FORCE ROW LEVEL SECURITY` 表与 `11` 个 `BEFORE UPDATE OR DELETE` Append-Only 触发器。备份恢复必须完整保留表权限、RLS 策略、触发器函数与迁移版本，不得静默丢弃对象权限或所有权。
3. **现网与测试严格隔离**：统一脚本通过**显式实例白名单 + 模式开关（`isolated` / `production`）**双层防线隔离操作；`pg16_restore_verify.sh` 默认且强制拒绝任何生产实例或生产库名作为恢复目标。

---

## 二、三层备份技术方案

### 2.1 逻辑备份（日常基石：`pg_dump -Fc` + `pg_dumpall --globals-only`）

- **每库独立 Custom 格式备份**：
  - 使用 `pg_dump --format=custom --compress=6 --encoding=UTF8 --no-sync --blobs --verbose` 对 `eaop_iam`、`eaop_ai`、`reconcilex` 分别生成独立 `.dump` 文件。
  - **一致性保障**：`pg_dump` 在单个 `REPEATABLE READ` 事务快照内导出，全库表、外键、索引、RLS 策略、触发器与 Alembic 版本保持严格时间点一致性，不阻塞线上读写业务。
  - **并行恢复能力**：Custom 格式内置 TOC 目录索引，支持 `pg_restore --jobs=N` 多线程并行恢复索引与数据，且支持单表/单对象精准提取（`pg_restore -t <table_name>`）。
- **实例级全局角色备份**：
  - 针对每个 PG16 实例分别执行 `pg_dumpall --globals-only`。
  - **安全分级**：
    - 常规校验/审计副本：使用 `--no-role-passwords` 导出角色定义与属性（`NOSUPERUSER`、`NOBYPASSRLS`、`NOINHERIT`、`NOCREATEDB`），确保绝不含口令哈希。
    - 灾备全量副本：如需含 SCRAM-SHA-256 哈希用于灾备重建，必须落盘 `chmod 600` 并强制经 AES-256-GCM 或 `age` 加密后存储，严禁明文留在共享目录或提交 Git。
- **角色与权限恢复顺序**：
  1. 在目标隔离/灾备 PG16 实例上检查 PG 主版本（`16.x`）与扩展（`plpgsql`）。
  2. 先执行实例对应的全局角色脚本（幂等补齐 `*_owner`、`*_app` 角色与 `NOBYPASSRLS` 属性）。
  3. 以对应库 Owner 创建干净目标库（`UTF8` 编码，回收 `PUBLIC` 默认权限）。
  4. 执行 `pg_restore --format=custom --exit-on-error --no-sync --jobs=2 -d <target_db> <file.dump>`。
  5. 复核表数、精确行数、FORCE RLS、Append-Only 触发器、角色权限（`NOBYPASSRLS`）与 Alembic 版本表。

### 2.2 物理备份（整机灾备与 PITR 基础：`pg_basebackup`）

- **备份命令规范**：
  - `pg_basebackup -D <target_dir> -Ft -z -X stream -c fast -P -R`（PG16 原生兼容，通过流复制协议自动拉取备份期间产生的 WAL 片段，保证数据目录自洽可用）。
- **PostgreSQL 16 兼容性要求**：
  - 物理备份要求恢复目标实例的**主版本号（16）、CPU 架构（x86_64）与数据目录初始化校验和设置完全一致**。
  - 禁止将物理备份直接解压覆盖运行中的生产数据目录；必须先在独立隔离容器数据卷启动验证 `pg_isready` 与核心表可读性。
- **物理备份保留策略**：
  - 本地保留最近 `2` 份每周完整物理快照（滚动淘汰仅针对本脚本带标记的新目录，**绝不自动删除既有历史手工备份**）；长期月度物理备份同步至异地对象存储/离线介质。

### 2.3 WAL 连续归档与时间点恢复（PITR）

> **强制边界声明**：现网 `eaop-iam-postgres` 与 `reconcilex-postgres` 当前均为 `archive_mode=off`。**WAL 归档与 PITR 在 Phase 3.5 中仅于 C3-06 隔离测试容器内实装验证；现网启用方案仅作为维护窗口提案文档（见 `EAOP-PG16-PITR-MAINTENANCE-PLAN.md`），未经独立维护窗口批准严禁修改现网 PostgreSQL 参数。**

- **核心组件设计**：
  - `wal_level = replica`（现网已默认满足）
  - `archive_mode = on`
  - `archive_command`：幂等归档脚本（目标存在则拒绝覆盖防脏写，支持 `lz4`/`zstd` 压缩与独立 WAL 目录）
  - `archive_timeout = 300s`（低写入时段强制 5 分钟切段，锁定最大 WAL 归档 RPO 上限）
  - **WAL 连续性检查**：按 16 进制 WAL 段号连续扫描校验缺段，并记录 `pg_stat_archiver` 中 `failed_count` 与 `last_archived_wal`。
  - **PITR 恢复流程**：解压基线 `pg_basebackup` → 在恢复目录写入 `recovery.signal` → 配置 `restore_command`、`recovery_target_time = '<ISO8601_UTC>'`、`recovery_target_action = 'promote'` → 在隔离容器启动并核验目标时间点前后的数据边界。

---

## 三、RPO / RTO 目标设计（设计目标，非实测值）

> **诚实声明**：下表为**架构设计目标（Design Targets）**及达成前提，**绝非现网实测结果**。实际隔离演练的备份耗时、恢复耗时、实测 RPO/RTO 将在获批后的 C3-03 至 C3-06 实测阶段真实记录。

| 备份 / 恢复模式 | RPO 设计目标 | RTO 设计目标 | 建议周期 | 本地保留策略 | 达成该目标的必要前提 |
| --- | --- | --- | --- | --- | --- |
| **日常逻辑备份（`pg_dump -Fc` + 全局角色）** | `<= 24 小时`（每 6 小时加密频次可降至 `<= 6 小时`） | 单库 `<= 10 分钟`；三库 `<= 20 分钟` | 每日 02:00 UTC+8（业务高峰可增设每 6 小时增量窗） | 本地保留 `7` 天（加密副本异地保留 `30` 天） | 宿主机可用空间 `>= 2 GB`、定时任务正常调度、备份后完成 `SHA256` + `pg_restore --list` 校验 |
| **周期性物理备份（`pg_basebackup`）** | 同最近一次物理快照（单独使用 `<= 7 天`；叠加 WAL 归档可降至 `<= 5 分钟`） | 整实例 `<= 15 分钟` | 每周日 03:00 UTC+8 | 本地保留 `2` 份（异地保留 `4` 周） | `wal_level=replica`、预留 `2×` 数据目录临时空间、PG16 同构目标容器镜像就绪 |
| **WAL 连续归档 + PITR（待现网维护窗口启用）** | **`<= 5 分钟`**（受 `archive_timeout=300s` 约束；高频写入场景可达秒级） | `<= 25 分钟`（物理基线恢复 + WAL 前滚校验） | 持续实时归档 | 保留覆盖最近 `2` 份物理基线的全部 WAL 段 | 现网批准维护窗口开启 `archive_mode=on`、挂载独立 WAL 卷并配置 WAL 连续性巡检与容量告警 |
| **完整三库灾难恢复（Full Rebuild）** | 取决于启用的最新备份层（逻辑 `<= 24h` / PITR `<= 5m`） | `<= 30 分钟`（含实例重建、角色还原、三库恢复与健康校验） | 按需 / 每季度隔离演练 | 依赖上述基线 | 全局角色备份可用、备份加密主密钥离线托管可取回、恢复 SOP 经隔离演练验证 |
| **单库独立恢复（Single-DB）** | 同所属实例备份层 | `<= 10 分钟`（当前单库 `10–12 MB`） | 按需 | 同逻辑备份 | 隔离目标库可用、三库独立 `.dump` 文件与 `SHA256SUMS` 完整 |
| **单表精准恢复（Single-Table）** | 同逻辑备份或 PITR 时间点 | `<= 15 分钟`（经临时库中转比对后回填） | 按需 | 同逻辑备份 | **严禁直接对生产表强制覆盖**；必须先在隔离临时库恢复目标表、核对行级差异与外键/触发器约束后由人工审批回填 |

---

## 四、备份安全、容量预算与失败告警机制

### 4.1 备份安全纵深控制

1. **完整性校验（SHA256）**：每次备份自动生成 `SHA256SUMS`（覆盖所有 `.dump`、`.sql` 与清单元数据），恢复前强制执行 `sha256sum -c`，任一字节篡改立即非零退出。
2. **静态加密方案（二选一，推荐 `age` 或 OpenSSL `AES-256-GCM`）**：
   - **方案 A（推荐，零依赖 OpenSSL 3 / 密码学现代标准）**：使用 `age` 公钥非对称加密（备份节点仅持公钥加密，离线密钥保管箱保存私钥用于恢复解密，彻底避免备份主机留存解密私钥）。
   - **方案 B（CentOS 7 兼容）**：使用 Python `cryptography` AES-256-GCM（256-bit 密钥 + 96-bit 随机 Nonce + AAD 元数据认证标签）或 OpenSSL `aes-256-cbc -pbkdf2 -iter 200000` 封装备份包，密钥通过外部 KMS / 离线密钥文件传入，**绝不写入脚本、Compose 或 Git**。
3. **文件系统最小权限**：备份根目录权限严格限定 `0700`（仅属主可访问），单个备份文件、日志与哈希清单严格 `0600`；脚本强制拦截路径穿越（`..`）与高危系统目录（`/`、`/etc`、`/var/lib/docker` 等）。
4. **口令管理与脱敏**：数据库密码绝不硬编码入 Git 或命令行参数（避免 `ps aux` 泄露），运行时仅通过环境变量或容器内部受控环境注入；常规备份日志严禁输出 `PGPASSWORD`、连接串密码段或表内明文敏感行；备份前执行脱敏/安全巡检，严禁将生产备份上传公网或提交 Git。
5. **本地 + 异地备份策略**：
   - **本地热备**：存放于宿主机独立受控目录（如 `~/backups/pg16/`，`chmod 700`），保障分钟级快速恢复。
   - **异地冷备**：仅将**加密后的归档包 + `SHA256SUMS`** 通过内网加密通道（SFTP / MinIO S3 SSE / 离线加密盘）同步至独立存储节点，遵循 3-2-1 备份原则（3 份副本、2 种介质、1 份异地）。

### 4.2 存储容量预算（贴合现网 `72%` 磁盘基线）

| 存储项 | 单份预估大小（当前 31 MB 规模） | 保留份数 | 合计预估占用 | 占 35 GB 根分区比例 |
| --- | --- | --- | --- | --- |
| 三库逻辑压缩备份（`pg_dump -Fc -Z 6`） | `~4 MB`（`eaop_iam` + `eaop_ai` + `reconcilex` + globals） | 7 天（每日 1 份） | `~28 MB` | `0.08%` |
| 双实例物理压缩备份（`pg_basebackup -Ft -z`） | `~70 MB`（两实例合计） | 2 周（每周 1 份） | `~140 MB` | `0.40%` |
| WAL 归档缓冲（启用 PITR 后，低峰期） | `~32 MB/日`（压缩后） | 7 天 | `~224 MB` | `0.64%` |
| 隔离演练临时恢复空间（按需释放） | `~120 MB`（峰值） | 演练后立即清理 | `0 MB`（常驻） | `0.00%` |
| **本地稳态合计** | — | — | **`~392 MB`**（不含 PITR 仅 `~168 MB`） | **`1.12%`**（磁盘 `72% → ~73%`，低于 `75%` 预警线） |

- **强制磁盘门禁**：`pg16_backup.sh` 每次执行前强制检查目标挂载点可用空间（默认最低门槛 `2048 MB`，且检查磁盘使用率不越过安全阈值），不足即中止并返回非零退出码。

### 4.3 备份失败告警机制

1. **退出码契约**：备份脚本任何子步骤失败（磁盘不足、实例不在白名单、连接超时、`pg_dump` / `pg_dumpall` 失败、`SHA256` 生成失败、空文件）均返回明确非零退出码（`1`–`9`），禁止静默吞错。
2. **结构化状态文件**：每次执行生成 `backup_status.json`（含时间戳、模式、实例、数据库、耗时、文件大小、退出码、错误码），可供 Prometheus `node_exporter` textfile collector 或告警探针采集（指标 `eaop_pg16_backup_last_success_timestamp`、`eaop_pg16_backup_last_exit_code`）。
3. **告警触发条件**：① 退出码 `!= 0` 立即 P1 告警；② 距上次成功备份超过 `26` 小时（失活告警）；③ 备份目录可用空间 `< 2 GB` 或根分区 `>= 75%` 预警 / `>= 80%` 高危告警。
