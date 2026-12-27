# EAOP PostgreSQL 16 生产就绪评估与容量治理方案

> **文档编号**：`EAOP-PG16-PRODUCTION-READINESS`  
> **评估对象**：EAOP 现网 CentOS 虚拟机双 PostgreSQL 16.16 实例（`eaop-iam-postgres`、`reconcilex-postgres`）及 C3 数据可靠性模块  
> **当前生产部署状态**：**隔离环境验证全项 `PASS`；现网生产定时备份、WAL 归档启用与跨机异地容灾尚未执行（`NOT TESTED` / `NOT APPLIED TO PRODUCTION`）**  
> **评估日期**：2026-12-27

---

## 一、生产就绪结论摘要

| 评估维度 | 当前状态 | 说明 |
| --- | --- | --- |
| 备份/恢复/PITR 脚本与工具链 | **READY（隔离已验证）** | `pg16_backup.sh`、`pg16_restore_verify.sh`、`pg16_pitr_verify.sh` 已通过隔离实机与自动化门禁验证 |
| 隔离环境逻辑/物理/崩溃/PITR/M3-M4 回归 | **PASS（C3-03..C3-07）** | 三库 69 表 / 233 索引 / 210 约束 / 57 FORCE RLS / 11 Append-Only / 4 Alembic 链全链路验证通过 |
| 现网双 PG16 实例当前保护水位 | **UNPROTECTED（待维护窗口）** | 两实例 `archive_mode=off`，尚无自动化定时备份与异地拷贝，仅有阶段性手工备份 |
| 宿主机磁盘容量就绪度 | **CONDITIONAL（需先扩容或启用压缩+严格保留）** | 当前根分区 `35G` 已用 `24G`（**`72%`**，剩余 **`9.4G`**），距 `75%` 告警线仅 `~1.0G`，距 `80%` 硬停止线仅 `~2.7G` |
| 异地容灾与独立密钥托管 | **NOT READY（`NOT TESTED`）** | 尚无独立对象存储/异机 SSH 归档目标及独立 KMS/HSM 密钥托管库 |
| 生产上线综合判定 | **有条件就绪（Conditional Go）** | **可在低风险维护窗口先上线只读定时逻辑备份 + 异机拷贝**；**开启现网 WAL `archive_mode=on` 前必须完成独立 WAL 磁盘挂载（或压缩归档+自动清理验证）与 C2R Wave 4 协同审批** |

---

## 二、CentOS 现网双 PG16 拓扑与磁盘容量规划

### 2.1 现网实例基线（C3-01 与 C3-08-01 只读核实）

- **实例 1（`eaop-iam-postgres`）**：PostgreSQL `16.16`，绑定 `127.0.0.1:5433`，数据卷 `eaop_iam_pg_data`，承载 `eaop_iam` 与 `eaop_ai` 两个逻辑库（合计数 `~19 MB`）。
- **实例 2（`reconcilex-postgres`）**：PostgreSQL `16.16`，绑定 `127.0.0.1:5432`，数据卷 `reconcilex_pg_data`，承载 `reconcilex` 逻辑库（`~12 MB`）。
- **宿主机根分区现状（C3-08-01 实测）**：总容量 `35G`，已用 `24G`（**`72%`**），可用 `9.4G`；Docker 数据卷 `36` 个共占 `3.598GB`，镜像 `37` 个共占 `8.777GB`。

### 2.2 硬性磁盘门禁与扩容建议

| 根分区使用率 | 门禁级别 | 系统强制行为 |
| --- | --- | --- |
| `< 75%` | 正常（Green） | 允许按计划执行逻辑/物理备份与 WAL 归档 |
| `75% – 79%` | 告警（Warning） | 触发 P1 告警，暂停非必要演练与大体积镜像构建，核查 WAL 与过期备份 |
| `>= 80%` | 硬停止（Hard Stop） | **立即阻断新演练与本地非关键扩容**；备份脚本 `--min-free-mb` 拒绝写入防止撑爆 PGDATA 引发全库宕机 |

**生产 WAL 归档容量精算（基于 C3-06 实测校准）**：
- 未压缩单段 WAL 固定为 **`16 MiB`**。
- 若按 `archive_timeout = 300s`（5 分钟），在存在周期性心跳/健康或低频写入时，单实例每日最坏可产生 `288 段 × 16 MiB ≈ 4.5 GiB/天`；双实例 7 天保留未压缩 WAL 可高达 **`~63 GiB`**，远超当前宿主机 `9.4G` 剩余根分区空间！
- **强制前置措施（二选一，推荐同时实施）**：
  1. **挂载独立数据盘**（如 `/data/pg-backups` 与 `/data/pg-wal`，建议 `>= 50 GiB`），彻底与宿主机根分区和 Docker `overlay2` 物理隔离。
  2. **WAL 归档压缩 + 受控滚动清理**：在 `archive_command` 中对 WAL 段启用 `zstd`/`gzip` 压缩（低流量 WAL 段压缩率通常 `> 90%`，`16 MiB` 可压至 `< 1.5 MiB`），并仅在**每周新 `pg_basebackup` 校验通过后**执行 `pg_archivecleanup` 清理早于倒数第二份基线的陈旧 WAL 段（绝不手工 `rm -rf`）。

---

## 三、分层备份策略、异地保护与密钥托管方案

### 3.1 建议生产备份调度矩阵（待运维审批后启用）

| 备份类型 | 执行频率 | 执行方式 | 本地保留 | 异机/对象存储保留 | 自动化校验 |
| --- | --- | --- | --- | --- | --- |
| **逻辑全量备份** | 每日 `02:00 UTC` | `pg16_backup.sh --mode production --confirm-production-read`（`pg_dump -Fc` + `pg_dumpall --globals-only`） | `7` 天（仅管理 `.eaop_managed_backup`） | `30` 天（月度快照留 `180` 天） | 每次执行后自动跑 `pg16_restore_verify.sh --verify-only` |
| **物理基础备份** | 每周日 `03:00 UTC` | `pg_basebackup -D ... -Ft -z -X stream -c fast` + `backup_manifest` | 最近 `2` 份 | 最近 `4` 份 | 每次解压校验 `pg_verifybackup` + `SHA256SUMS` |
| **连续 WAL 归档** | 实时连续（`archive_timeout=300s`） | 幂等原子写 + 压缩 + `.sha256` 伴随文件 | 覆盖最近 `2` 份物理基线（由 `pg_archivecleanup` 回收） | 准实时异步同步至异机/S3（`< 5 min` 周期） | 每 `15 min` 运行 `pg16_pitr_verify.sh check-archiver` & `check-wal-dir` |
| **隔离恢复演练** | 每月一次（季度含 PITR + M3/M4 回归） | C3 隔离 Compose（零现网接触） | 清理隔离容器/卷，留存验收 JSON 报告 | 归档验收报告 | 8 项安全门禁 + MultiFernet 历史密钥解密验证 |

### 3.2 异地加密备份与独立密钥托管（核心安全防线）

1. **备份落盘加密与传输安全**：上传至异机/对象存储的 `.dump`、`base.tar.gz` 与 WAL 压缩包必须采用传输层 TLS/SSH + 静态加密（如 `age` / KMS SSE-KMS），权限严格 `0700`/`0600`。
2. **应用层 MultiFernet 历史密钥强制独立托管（C3-08-04 关键校准）**：
   - `ai/model-gateway/app/security/crypto.py` 使用 `MultiFernet(GATEWAY_ENCRYPTION_KEYS)` 加密存储 `ai_provider_api_keys` 中的上游供应商密钥；`apps/reconcilex` 使用 Fernet 加密存储数据源连接器凭证。
   - 经 `C3-08` 真实导入 `KeyVault` 实测验证：若恢复历史 `eaop_ai` 备份时仅配置新主密钥 `[k2]` 而丢失历史备份期密钥 `k1`（且历史密文尚未通过 `rotate_ciphertext()` 重加密），`KeyVault.decrypt()` 将直接抛出 `InvalidToken` → `GatewayError(500)`，导致所有历史供应商密钥不可用。
   - **强制规范**：
     - 全部历史主密钥（`mk-v1`, `mk-v2`, ...）必须与数据库备份**物理分离托管**于集团密钥管理服务（KMS / Vault / 离线加密保险箱），并记录每把密钥的生效区间与覆盖备份日期。
     - 密钥轮换期间必须配置组合密钥环 `GATEWAY_ENCRYPTION_KEYS="<new_k2>,<old_k1>"`，对全量活跃密文执行 `rotate_ciphertext()` 批量重加密并完成一次新的校验备份后，方可计划下线旧密钥；但只要历史归档库仍保留旧密钥期密文，离线托管库中不得销毁旧密钥。

---

## 四、RPO / RTO 目标与七项强制技术校准（C3-08-04）

### 4.1 设计目标 vs 隔离实测对照表

| 场景 | 隔离环境实测值（~31 MB 小库） | 生产设计目标（需满足前提条件） | 生产实测状态 |
| --- | --- | --- | --- |
| PG16 进程崩溃自动恢复（C3-05） | `894 ms` ready / `5,948 ms` healthy（`12–14 KB` WAL Redo） | RPO `= 0`（已提交且落盘），RTO `< 60 s`（取决于 `checkpoint_timeout` 脏页量） | **NOT TESTED**（仅隔离实测） |
| 单库逻辑恢复（C3-04） | `~1.7 s` – `3.2 s`（94 行小库） | RPO `<= 24 h`（每日逻辑备），RTO `<= 15 min`（`< 5 GB` 逻辑库） | **NOT TESTED** |
| 单实例物理基线恢复（C3-04） | `~2.1 s` 启动 + `pg_verifybackup` | RPO `<= 7 d`（仅物理备无 WAL），RTO `<= 30 min`（含解压与验签） | **NOT TESTED** |
| 隔离单实例 PITR 恢复（C3-06） | `1,646 ms – 3,450 ms` promote / `5.87 s – 6.33 s` healthy | RPO `<= 5 min`（**仅限异机 WAL 已送达或本地 WAL 盘完好前提**），RTO `<= 30 min` | **NOT TESTED** |
| 恢复库 M3/M4 业务切换与重连（C3-07） | PG 重启 `2,572 ms`，M3 `153 ms` / M4 `193 ms` 自动重连 | 应用连接池自动重连 `< 10 s`，全链路切流验收 `<= 45 min` | **NOT TESTED** |

### 4.2 七项不可弱化的工程技术校准声明（C3-08-04 强制条款）

1. **`archive_timeout` 不等于整机毁灭场景下的 RPO 上界**：即使设置 `archive_timeout=60s`（或生产 `300s`），仅保证在**本地存储完好或 WAL 已实时同步至异机**前提下归档延迟受控；若发生整机磁盘物理损毁且尚未完成异机传输/同步流复制，未出机的已归档与活跃 WAL 段仍会丢失。
2. **同宿主机本地 WAL 归档卷不可替代异地/异机备份**：将 WAL 归档挂载在同一台 CentOS 虚拟机的根盘或同宿主机卷上，仅能防御误删表、误 `UPDATE/DELETE`、逻辑损坏与单卷故障，**无法防御宿主机整机损毁、勒索加密或误删宿主存储**。
3. **PG16 崩溃 WAL Redo（C3-05）绝不等同于 PITR（C3-06）**：C3-05 验证的是突发断电/`SIGKILL` 后的最新已提交状态自动前滚（Crash Recovery），无法撤销已提交的人为误操作；撤销已提交误操作只能依靠 `pg_basebackup` + 连续 WAL 归档的 PITR（C3-06）。
4. **31 MB 隔离小库实测恢复耗时不可直接承诺为生产大库 RTO**：隔离环境实测 `1.6s–9.3s` 对应当前约 `31 MB` / `94–112` 行测试数据；随着业务增长至数 GB–数十 GB，解压、`pg_restore` 建索引及长窗口 WAL 回放耗时会线性上升，生产 RTO 必须随数据量增长按季度重新基准测试。
5. **单实例同构三库隔离恢复不等于双实例跨库原子一致性**：C3-03..C3-06 在单隔离 PG16 实例中同时演练 `eaop_iam`、`eaop_ai`、`reconcilex` 三库；而**现网为两个独立 PG16 实例**（`eaop-iam-postgres` 承载 `eaop_iam`+`eaop_ai`，`reconcilex-postgres` 承载 `reconcilex`）。对两个独立实例分别执行 PITR 到同一 UTC 时间戳时，**不保证跨实例分布式事务原子一致**（例如 ReconcileX 刚同步的 IAM 映射可能在另一实例差数毫秒），双实例联动恢复后必须执行应用级跨库一致性对账。
6. **C3-07 实测基于 C3-03 物理基础备份恢复库，而非 PITR 时间点恢复库**：C3-07 验证了从 C3-03 物理基础备份恢复的 PG16 实例与 M3/M4 完整业务回归（且使用 `MOCK_PROVIDER`，真实商业 LLM 上游 `NOT TESTED`）；基于 PITR 时间线切换（Timeline 2）恢复库直连 M3/M4 的端到端应用回归将在后续演练或正式上线前补跑，当前诚实标注边界。
7. **恢复 `eaop_ai` 必须同时验证 MultiFernet 历史密钥解密能力**：仅验证新注册供应商加密写入（C3-07）不足以证明历史加密数据可解；已在 `C3-08` 自动化套件（`test_c308_multifernet_historical_key_backup_restore_and_rotation_contract`）中验证 `KeyVault` 历史密钥恢复、多密钥环 `[k2, k1]` 轮换及缺旧密钥 `500` 失败关闭行为，生产恢复 SOP 必须纳入密钥就绪前置检查。

---

## 五、生产维护窗口准入前置与审批清单

在启动任何生产 PostgreSQL 变更前（含 C2R Wave 4 容器加固、定时逻辑备份上线或独立 WAL PITR 启用窗口），必须逐项满足并由**平台架构师 + 数据库运维负责人 + 安全负责人**联合签署：

1. **前置全量只读备份**：使用 `pg16_backup.sh --mode production --confirm-production-read` 完成 `eaop-iam-postgres` 与 `reconcilex-postgres` 全量备份，并通过 `pg16_restore_verify.sh --verify-only` + `SHA256SUMS` + 异机拷贝留存。
2. **磁盘安全水位核查**：宿主机根分区 `< 75%`；若开启 WAL 归档，独立备份/WAL 卷可用容量 `>= 20 GiB`（或已完成压缩归档与 `pg_archivecleanup` 策略演练）。
3. **密钥托管核验**：确认 `GATEWAY_ENCRYPTION_KEYS`（全部历史活跃密钥环）与 ReconcileX 凭证密钥已完成独立离线核验。
4. **维护窗口顺序约束**：
   - 先落地只读定时逻辑备份（零重启、零中断风险）；
   - 再执行 C2R Wave 4（补齐日志轮转 `10m × 3`、资源限额 `1024m` 与 C1+C2R-08 合并后的 Redis ACL）；
   - 待 Wave 4 稳定观测 `>= 24h` 且独立 WAL 磁盘就绪后，再按独立变更单执行 `EAOP-PG16-PITR-MAINTENANCE-PLAN.md` 开启双实例 `archive_mode=on` 并产出首份生产 `pg_basebackup`。
5. **回滚路径预演**：明确 `docker compose up -d --no-deps` 原配置还原路径，严禁 `down -v`、`docker system prune`、`DROP DATABASE`。
