# EAOP PostgreSQL 16 时间点恢复（PITR）标准操作规程（SOP）

> **适用范围**：EAOP 平台 PostgreSQL 16.16 实例（`eaop_iam` / `eaop_ai` / `reconcilex`）在误删数据、误更新或逻辑故障后的受控时间点恢复（Point-in-Time Recovery）。
> **验证状态**：本 SOP 全部核心步骤已在 **C3-06 隔离非 root PG16 环境** 经 6 大实机场景与 56 项自动化测试验证通过；现网生产开启 WAL 归档仍需遵守 `docs/ops/EAOP-PG16-PITR-MAINTENANCE-PLAN.md` 独立维护窗口审批流程。

---

## 一、不可逾越的安全红线

1. **严禁原地覆盖生产 `PGDATA`**：所有 PITR 演练与应急恢复必须在**全新独立目标实例 / 独立数据卷 / 回环隔离端口**中执行，验收通过后再经审批决定数据回填或流量切主。
2. **严禁修改或污染原始 WAL 归档目录**：恢复目标容器必须以**只读挂载（`:ro`）**或**独立副本卷**访问 WAL 归档，防止恢复过程中的误操作损毁唯一可恢复历史链路。
3. **强制前置目标守卫**：执行任何恢复动作前必须运行 `infrastructure/scripts/pg16_pitr_verify.sh guard-pitr-target`，硬拦截生产实例与生产卷路径。
4. **严禁跳过校验盲目拉起**：必须先完成 `pg_verifybackup`（物理基础备份完整性）与 `pg16_pitr_verify.sh check-wal-dir`（WAL 连续性 + `.sha256` 校验）；若出现退出码 `22/23/24`，立即中止恢复并上报。

---

## 二、PITR 恢复前检查（Pre-Flight Checklist）

1. **确认故障时间点或误操作事务 ID（XID）**：
   - 从应用审计表（`iam_audit_logs`、`agent_run_events`、`audit_logs`）或操作日志定位精确 UTC 时间点 `T_SAFE`（误操作发生前 1–2 秒）或误操作事务 `XID`。
2. **校验 WAL 归档完整性与连续性**：
   ```bash
   infrastructure/scripts/pg16_pitr_verify.sh check-wal-dir --wal-dir /path/to/wal_archive
   ```
   - 预期退出码 `0` 且 JSON 输出 `"status":"PASS","gaps":[],"missing_sha256":[],"corrupted_files":[]`。
   - 若返回 `23`（WAL 损坏）或 `24`（WAL 断档）：**严禁强行恢复至缺口之后的时间点**，必须评估回退至缺口前最近一致时间点或启用逻辑备份补偿。
3. **校验目标容器与路径守卫**：
   ```bash
   infrastructure/scripts/pg16_pitr_verify.sh guard-pitr-target \
     --instance <isolated-target-container> \
     --target-dir <isolated-pgdata-dir>
   ```
4. **确认宿主机可用磁盘空间**：
   - 执行 `df -h`，确保可用空间 `>= 2 × (基础备份展开体积 + 待重放 WAL 体积)` 且根分区使用率预期不超过 `80%`。

---

## 三、标准 PITR 执行步骤

### 步骤 1：准备干净隔离目标数据目录并执行 `pg_verifybackup`

```bash
# 在独立非 root 隔离卷中解压目标时间点之前最近一份物理基础备份
mkdir -p /dst/pgdata
tar -xzf /backup/base.tar.gz -C /dst/pgdata
cp /backup/backup_manifest /dst/pgdata/backup_manifest

# 必须在写入 recovery.signal 之前执行 pg_verifybackup！
pg_verifybackup /dst/pgdata
```
- 预期输出：`backup successfully verified`（退出码 `0`）。

### 步骤 2：写入 `recovery.signal` 与精准恢复目标参数

在 `/dst/pgdata` 下创建空文件 `recovery.signal`，并在 `/dst/pgdata/postgresql.auto.conf` 追加：

- **模式 A：按精确 UTC 时间点恢复（最常用——撤销误操作）**
  ```ini
  restore_command = 'cp /var/lib/postgresql/wal_replay/%f %p'
  recovery_target_time = '2026-12-26 13:35:40.889485+00'
  recovery_target_inclusive = true
  recovery_target_action = 'promote'
  ```
- **模式 B：按精确事务前恢复（不含误操作事务 XID）**
  ```ini
  restore_command = 'cp /var/lib/postgresql/wal_replay/%f %p'
  recovery_target_xid = '<TARGET_XID>'
  recovery_target_inclusive = false
  recovery_target_action = 'promote'
  ```
- **模式 C：按精确事务后恢复（包含指定事务 XID）**
  ```ini
  restore_command = 'cp /var/lib/postgresql/wal_replay/%f %p'
  recovery_target_xid = '<TARGET_XID>'
  recovery_target_inclusive = true
  recovery_target_action = 'promote'
  ```
- **模式 D：恢复至全部已归档 WAL 尾端（灾难重放）**
  ```ini
  restore_command = 'cp /var/lib/postgresql/wal_replay/%f %p'
  recovery_target_timeline = 'latest'
  ```

确认属主与权限（非 root 容器 `999:999`）：
```bash
chown -R 999:999 /dst/pgdata
chmod 700 /dst/pgdata
chmod 600 /dst/pgdata/recovery.signal /dst/pgdata/postgresql.auto.conf
```

### 步骤 3：启动隔离 PITR 目标实例并观测日志

启动隔离目标容器（参照 `infrastructure/compose/docker-compose.c3-pg-pitr-dst.yml`，**目标容器启动期间保持 `archive_mode=off`**，避免恢复中的时间线污染原归档目录），持续观测日志出现：
1. `starting point-in-time recovery to ...`
2. `restored log file "..." from archive`
3. `recovery stopping before/after commit of transaction ...`
4. `selected new timeline ID: 2`
5. `database system is ready to accept connections`

若出现 `incorrect resource manager data checksum` 或 `FATAL: recovery ended before configured recovery target was reached`，说明 WAL 损坏、断档或目标点超出已有 WAL 范围，立即停止容器并排查归档完整性。

---

## 四、恢复后强制安全与业务验收门禁

在交付业务方或执行定向数据回填前，必须全部通过以下核验：

1. **读写与时间线状态**：
   - `SELECT pg_is_in_recovery();` == `f`
   - `SHOW default_transaction_read_only;` == `off`
   - `pg_controldata` 确认 `Latest checkpoint's TimeLineID` 已递增（如 `1 → 2`）且 `pg_wal/00000002.history` 存在。
2. **三库结构、索引与迁移链**：
   - `eaop_iam` 18 表 / `eaop_ai` 19 表 / `reconcilex` 32 表（合计 69 表）；
   - `pg_index` 中 `NOT indisvalid OR NOT indisready` 计数必须为 **`0`**；
   - 4 条 Alembic 版本链与恢复时间点一致。
3. **业务边界核验**：
   - 误操作之前已提交业务记录 100% 存在；误操作破坏语句 100% 未生效；无未提交事务泄漏。
4. **安全隔离门禁（必须以最小权限角色实测）**：
   - `FORCE RLS`（57 张表）：`*_app` 角色未设 `app.current_tenant_id` 查询返回 `0` 行，跨租户查询返回 `0` 行，跨租户 `INSERT` 报错拒绝；
   - `Append-Only`（11 个触发器）：表主 `*_owner` 带租户上下文尝试 `DELETE` 审计表必须触发 `append-only` 拒绝；
   - 角色权限：`rolsuper=false`、`rolbypassrls=false`。
5. **新时间线持续写入与基线重建**：
   - 若该恢复实例将晋升为新主库，**在恢复业务流量并重新开启 `archive_mode=on` 后，必须立即执行一次新的全量 `pg_basebackup`**，为新时间线（Timeline 2）建立完整恢复基线。

---

## 五、日常监控与失败回滚

- **Archiver 日常巡检**：定时运行 `infrastructure/scripts/pg16_pitr_verify.sh check-archiver --instance <pg> --user <ro_user> --max-failed 0`，一旦 `failed_count` 增长或 `last_archived_time` 落后超过 `archive_timeout + 120s`，立即触发 P1 告警并检查归档卷权限与磁盘水位。
- **恢复演练清理与回滚**：若恢复结果未达预期，直接销毁隔离恢复容器与目标卷（严禁使用 `docker prune`，仅精确移除本次隔离对象），重新从只读原始基础备份与原始 WAL 归档调整目标点重试，对现网业务零影响。
