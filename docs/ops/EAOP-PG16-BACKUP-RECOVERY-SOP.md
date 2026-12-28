# EAOP PostgreSQL 16 备份与恢复验证标准操作手册（SOP）

> **关联脚本**：
> - 统一备份脚本：`infrastructure/scripts/pg16_backup.sh`
> - 恢复验证脚本：`infrastructure/scripts/pg16_restore_verify.sh`
>
> **安全红线**：
> 1. **严禁**对生产数据库执行直接覆盖恢复或 `DROP DATABASE`。
> 2. 常规演练与脚本验证**必须**在隔离模式（`--mode isolated`）下对独立隔离 PG16 容器执行。
> 3. 任何未校验 `SHA256` 与 `pg_restore --list` 的备份文件一律视为**不可用备份**。

---

## 一、统一备份操作 SOP（`pg16_backup.sh`）

### 1.1 实例与数据库白名单

脚本内置强白名单，任何未列入白名单的实例名或数据库名均会被直接拒绝（返回非零退出码）：

- **受控备份目标白名单（仅允许在显式授权的备份流程中读取）**：
  - `eaop-iam-postgres` → 允许数据库：`eaop_iam`、`eaop_ai`
  - `reconcilex-postgres` → 允许数据库：`reconcilex`
- **隔离测试模式白名单（`--mode isolated`）**：
  - 实例名必须匹配 `eaop-c3-*`（如 `eaop-c3-pg-src`），允许数据库：`eaop_iam`、`eaop_ai`、`reconcilex` 或 `eaop_c3_*`。

### 1.2 标准命令示例

```bash
# 1. Dry-run 预检（不执行实际导出，校验白名单、路径安全与磁盘空间）
bash infrastructure/scripts/pg16_backup.sh \
  --mode isolated \
  --instance eaop-c3-pg-src \
  --database all \
  --output-dir /tmp/eaop-c3-backups \
  --dry-run

# 2. 隔离测试模式 — 全量备份（全局角色 + 三库独立 pg_dump -Fc + SHA256SUMS + 日志）
bash infrastructure/scripts/pg16_backup.sh \
  --mode isolated \
  --instance eaop-c3-pg-src \
  --database all \
  --output-dir /tmp/eaop-c3-backups \
  --min-free-mb 1024 \
  --retention-days 7

# 3. 单库备份（仅备份 eaop_ai 与所属实例全局角色）
bash infrastructure/scripts/pg16_backup.sh \
  --mode isolated \
  --instance eaop-c3-pg-src \
  --database eaop_ai \
  --output-dir /tmp/eaop-c3-backups
```

### 1.3 备份产物目录规范与保留保护

每次备份自动生成带 UTC 时间戳与唯一后缀的目录（防止同一秒重复执行冲突，权限严格 `0700`）：

```text
<output-dir>/pg16_backup_<mode>_<YYYYMMDDTHHMMSSZ>_<pid>/
├── .eaop_managed_backup        # 受控标记文件（保留策略仅识别带此标记的新目录）
├── backup.log                  # 脱敏执行日志（chmod 600，不含任何口令）
├── manifest.json               # 实例、库、PG 版本（pg_versions）、总字节数（total_artifact_bytes）、耗时与退出码（chmod 600）
├── globals_<instance>.sql      # 实例全局角色定义（chmod 600）
├── <instance>__<db>.dump       # pg_dump -Fc 自定义压缩格式（chmod 600）
└── SHA256SUMS                  # 全部产物 SHA-256 校验清单（chmod 600）
```

> **历史备份绝对保护机制**：保留策略（`--retention-days`）默认仅统计并记录超期候选目录（`--prune-expired` 未开启时绝不删除）；即便显式开启，也**仅允许清理带有 `.eaop_managed_backup` 标记且命名符合 `pg16_backup_*` 的本脚本产物**，**绝对不触碰任何既有的手工历史备份目录**（如 `phase25_pre_hybrid_*`、`eaop_phase3_pre_deploy_*`）。

---

## 二、恢复验证与隔离恢复 SOP（`pg16_restore_verify.sh`）

### 2.1 强制生产拦截机制

`pg16_restore_verify.sh` 默认且强制执行以下安全护栏，**任何绕过企图均返回非零退出码**：
1. 禁止目标容器为生产实例（`eaop-iam-postgres`、`reconcilex-postgres` 或任何非 `eaop-c3-*` / `eaop-restore-*` 命名的隔离实例）。
2. 禁止 `--target-db` 直接指向未带隔离前缀的生产库名（隔离恢复目标库名必须匹配 `*_restore_*`、`*_verify_*` 或 `eaop_c3_*`）。
3. 禁止备份目录路径包含 `..` 越权或指向系统目录，且强制校验敏感备份文件权限不得对 group/other 可读（非 `0600`/`0400` 即告警或拒绝）。

### 2.2 标准验证与恢复命令

```bash
# 1. 仅离线完整性验证（不触发恢复：校验目录权限、SHA256、PGDMP 魔数、Dump PG 主版本、pg_restore --list、全局角色 SQL）
#    注：宿主机未安装原生 pg_restore CLI 时，自动回退至严格离线容器（--network none --tmpfs）使用 --verify-image（默认 postgres:16-bookworm）读取 TOC
bash infrastructure/scripts/pg16_restore_verify.sh \
  --backup-dir /tmp/eaop-c3-backups/pg16_backup_isolated_20261226T031857Z_34682 \
  --verify-only \
  --source-db eaop_ai \
  --expected-pg-major 16 \
  --verify-image postgres:16-bookworm

# 2. 完整隔离恢复演练（先核验后在独立隔离 PG16 容器执行角色 + 数据库恢复，输出耗时与验证报告）
bash infrastructure/scripts/pg16_restore_verify.sh \
  --backup-dir /tmp/eaop-c3-backups/pg16_backup_isolated_20261226T020000Z_12345 \
  --target-container eaop-c3-pg-dst \
  --target-db eaop_ai_restore_verify \
  --source-db eaop_ai \
  --expected-pg-major 16 \
  --report-file /tmp/eaop-c3-restore-report.json
```

### 2.3 恢复后必须核验的 8 项业务与安全门禁

1. **对象完整性**：Schema 数、表数、索引数、PK/FK/UNIQUE 约束数与源库基线一致。
2. **数据完整性**：逐表精确 `COUNT(*)` 行数与源库 100% 一致。
3. **Alembic 版本一致性**：`eaop_iam` (`0001_init_eaop_iam`)、`eaop_ai` 双链 (`0001_init_model_gateway` + `0002_init_agent_engine`)、`reconcilex` (`0005_add_iam_identity_mapping`) 完整一致。
4. **角色与最小权限**：`*_app` 与 `*_owner` 均为 `rolsuper=f, rolbypassrls=f`。
5. **FORCE RLS 隔离有效**：切换 `app.current_tenant_id` 验证租户 A 可见、租户 B 返回 0 行、未设置租户上下文返回 0 行。
6. **Append-Only 触发器生效**：对不可变审计表执行 `UPDATE`/`DELETE` 被数据库触发器与表权限双重拒绝。
7. **应用只读探针**：以对应 `*_app` 角色连接并验证核心查询正常返回。
8. **耗时与报告留存**：记录校验耗时、恢复耗时（实测 RTO）并输出 `restore_verify_report.json`。

---

## 三、单库与单表恢复标准流程

- **单库恢复**：在隔离/临时库中完成 `pg16_restore_verify.sh` 全部 8 项校验 → 冻结受损单库应用写入 → 留存受损库只读转储快照用于事后取证 → 经变更审批后切库或重命名切换 → 恢复应用并验证 `/health/ready` 与关键业务接口。
- **单表精准恢复（严禁直接覆盖生产表）**：
  1. 在隔离临时库恢复对应 `.dump`（或使用 `pg_restore -t <table_name> -d <temp_db> <file.dump>`）。
  2. 在临时库核对缺失行与关联外键（FK）及 `tenant_id` 租户归属。
  3. 导出最小化增量补偿 SQL（对 Append-Only 表需按审计合规审批流程处理，不得私自关闭触发器）。
  4. 审批通过后在事务中执行回填并核对行数与审计日志。

---

## 四、常见故障排查与恢复失败回滚步骤

| 故障现象 | 退出码 / 信号 | 根因排查与处置 |
| --- | --- | --- |
| 磁盘空间不足 | `EXIT=10` | 检查 `df -h` 与 `75%/80%/85%` 红线；严禁执行 `docker system prune`，按磁盘治理流程排查无用临时文件或切换外置备份卷 |
| 非法实例或库名 | `EXIT=11` / `EXIT=12` | 核对 `--instance` 与 `--database` 是否在允许白名单内及 `--mode` 是否匹配 |
| 数据库连接失败 / 容器不健康 | `EXIT=13` | 检查 `docker inspect` 健康状态、`pg_isready` 与连接数是否触达 `max_connections=100` |
| `pg_dump` / `pg_dumpall` 失败 | `EXIT=14` | 查看 `backup.log` 具体报错（权限、锁超时、磁盘写满），标记该次备份目录为 `FAILED` 严禁用于恢复 |
| `SHA256` 校验不匹配 | `EXIT=20` | 备份文件损坏或遭篡改，立即隔离并改用上一份经校验通过的备份，启动安全审计 |
| `pg_restore --list` 或主版本不兼容 | `EXIT=21` / `EXIT=22` | 核查 `.dump` 魔数是否为 `PGDMP`、目标容器是否为 PostgreSQL `16.x` |
| 生产目标被拦截 | `EXIT=23` | 属于预期安全护栏！严禁绕过；必须指定 `eaop-c3-*` / `eaop-restore-*` 隔离容器与隔离目标库名 |
| 备份文件权限过宽 / 路径越权 | `EXIT=24` / `EXIT=25` | 修复目录 `chmod 700`、文件 `chmod 600`，使用绝对规范路径消除 `..` |

### 恢复演练失败回滚步骤

1. 隔离演练若失败：保留失败日志与报告用于根因分析，仅按显式对象名清理本次创建的 `eaop-c3-*` 隔离容器与临时卷（绝不触碰现网任何对象）。
2. 未来经授权的正式生产灾备恢复若遇异常：立即回切至变更前保留的受损原库只读快照或上一健康实例，严禁在未留存现场前执行 `DROP DATABASE` 或删除原数据卷。

---

## 五、物理基础备份（`pg_basebackup`）实操要点与 C3-03/C3-04 衔接

### 5.1 隔离网络执行 `pg_basebackup` 的前置条件（C3-03 实机验证沉淀）

1. **最小权限复制账号**：须创建专用角色（`REPLICATION LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`），严禁复用业务应用账号或超级用户执行常规物理备份。
2. **`pg_hba.conf` 复制网段规则**：`postgres:16-bookworm` 默认仅允许回环（`127.0.0.1/32`、`::1/128`）复制连接；通过 Docker 内部网络发起 `pg_basebackup` 前，须在目标实例仅针对复制账号与同网段追加 `host replication <repl_user> samenet scram-sha-256` 并执行 `SELECT pg_reload_conf();`（免重启；生产环境须在审批维护窗口执行）。
3. **无匿名卷泄漏调用模板**：由于 `postgres:16-bookworm` 镜像声明了 `VOLUME /var/lib/postgresql/data`，所有临时客户端 `docker run --rm` 调用（含 `pg_basebackup`、`pg_verifybackup` 与离线 `pg_restore --list`）**必须**显式附加 `--tmpfs /var/lib/postgresql/data` 与 `-u "$(id -u):$(id -g)"`。
4. **物理备份后必须运行 `pg_verifybackup`**：使用 `-Fp -X stream --checkpoint=fast --manifest-checksums=SHA256` 导出后，立即在 `--network none` 离线容器中运行 `pg_verifybackup` 验证全部数据文件 SHA256 清单，确认输出 `backup successfully verified`（退出码 `0`）后再压缩归档并生成 `SHA256SUMS`。
5. **与 PITR 的明确边界**：`pg_basebackup -X stream` 仅构成单点崩溃一致物理基础备份，**不等于**连续 WAL 归档与任意时间点恢复（PITR）。

### 5.2 C3-03 完成状态与 C3-04 演练移交

- **C3-03 已验收通过（2026-12-26）**：已完成隔离 PG16 源环境（`infrastructure/compose/docker-compose.c3-pg-test.yml`）、三库同构 Alembic 初始化与全合成数据基线、单库/三库/全局角色逻辑备份、真实 `pg_basebackup` + `pg_verifybackup`、副本负向破坏与权限拦截、12 类脱敏扫描、脚本真实环境修复与 38 项 Mock 回归、以及隔离资源精确清理与现网零扰动核验（详见 `docs/audit/EAOP-PHASE35-C3-03-ACCEPTANCE.md`）。
- **C3-04 移交输入（待人工授权后启动）**：虚拟机受控非 Git 归档目录 `/home/reconcilex_ops/eaop-c3-03-archive/`（总计 `8.0 MB`，权限 `0700`）已保留经校验的基线 JSON（`baseline_c3_03.json`）、全量三库逻辑备份（`logical_backups_post_fix/pg16_backup_isolated_20261226T031857Z_34682/`）与物理基础备份（`physical_basebackup_20261226T031000Z/`），可直接用于后续 **C3-04 独立目标 PG16 完整恢复与 8 项业务安全门禁演练**。
