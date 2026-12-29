# EAOP PostgreSQL 16 统一灾难恢复总控手册（Master DR SOP）

> **文档编号**：`EAOP-PG16-DISASTER-RECOVERY-SOP`  
> **定位**：EAOP 集团数据库灾难恢复总控运行手册（Master Runbook），统一调度以下已验收专项手册，**避免多份文档重复定义冲突命令**：  
> - 备份与隔离恢复细则：`docs/ops/EAOP-PG16-BACKUP-RECOVERY-SOP.md`  
> - PITR 连续归档与时间点恢复细则：`docs/ops/EAOP-PG16-PITR-SOP.md`  
> - 现网开启 WAL 归档维护方案：`docs/ops/EAOP-PG16-PITR-MAINTENANCE-PLAN.md`  
> - 生产就绪与七项技术校准：`docs/ops/EAOP-PG16-PRODUCTION-READINESS.md`  
>
> **铁律**：任何灾难恢复均须遵循 **「先隔离恢复与验证 → 再安全门禁放行 → 最后受控切流」** 原则；**严禁**直接在受损生产 PGDATA 原地覆盖、`DROP DATABASE`、`docker compose down -v` 或跳过 `SHA256SUMS` / `pg_verifybackup` 校验。

---

## 一、故障分级与恢复路径决策矩阵

| 故障类型 | 典型现象 | 推荐恢复路径 | 依赖输入 | 预估策略边界 |
| --- | --- | --- | --- | --- |
| **L1：PG16 进程异常崩溃/OOM/宿主机掉电** | 容器退出（Exit 137/非零），PGDATA 与本地盘完好 | **路径 A：原地 WAL 自动崩溃恢复**（验证 `restart: unless-stopped` 自动拉起 + WAL Redo） | 本地完好 PGDATA | 已提交事务 RPO `= 0`，未提交事务自动回滚；**不可撤销已提交误操作** |
| **L2：单表/单库逻辑损坏或误删（无 PITR 窗口或只需回退至日备）** | 单张表或单库数据异常，且业务接受回退至最近日备 | **路径 B：隔离逻辑恢复（`pg16_restore_verify.sh`）** → 单表导出/切库 | `globals_*.sql` + `<inst>__<db>.dump` + `SHA256SUMS` | 先恢复全局角色，再恢复业务库；通过 8 项安全门禁后方可切流 |
| **L3：已提交人为误操作（误 `DROP TABLE` / 误 `DELETE` / 误更新）** | 生产已提交破坏语句，需精确回到误操作前 1 秒或特定 XID 之前 | **路径 C：隔离 PITR 时间点/XID 恢复**（详见 `EAOP-PG16-PITR-SOP.md`） | `pg_basebackup` + `backup_manifest` + 完整连续 WAL 归档副本（只读挂载） | 需先运行 `pg16_pitr_verify.sh check-wal-dir` 确认零断档零损坏；目标库自动切换至新时间线（Timeline + 1） |
| **L4：整实例 PGDATA 损坏或磁盘故障** | PG16 无法启动、数据页校验失败或卷损毁 | **路径 D：独立新卷物理基线恢复（+ 可选 WAL 前滚至最新）** | 异机/备份盘 `pg_basebackup` + `pg_verifybackup` + 可用 WAL 归档 | 保留受损卷只读快照取证，严禁复用受损卷直接覆盖 |
| **L5：双实例联动灾难（`eaop-iam-postgres` + `reconcilex-postgres` 同时受损）** | 宿主机整机故障或跨系统同步误操作 | **路径 E：双实例协同恢复 + 应用层跨库对账** | 两实例各自最新基线、WAL（若启用）及独立托管密钥 | **校准声明**：两独立实例按同一 UTC 时间戳 PITR **不提供跨实例分布式原子一致性**，必须执行第 5 节跨库核对 |

---

## 二、恢复前强制前置检查（T0 Gate，全部通过方可动手）

1. **事故冻结与取证保护**：
   - 确认已获得事故指挥官（IC）与平台负责人书面恢复授权。
   - **只读留存现场**：记录故障时间（UTC 精确到秒）、受影响实例/数据库、异常 SQL 或 XID，以及受损容器日志与 `docker inspect` 快照；绝不删除原数据卷。
2. **磁盘与环境核查**：
   - 检查恢复目标宿主机可用空间：`df -h` 根分区 `< 75%`（达到 `>= 80%` 硬停止，须先挂载独立临时恢复盘）。
   - 确认目标恢复环境为**独立隔离容器、独立 Docker Network、独立数据卷与仅回环高位端口**。
3. **备份完整性与防篡改校验**：
   - 逻辑备份：运行 `sha256sum -c SHA256SUMS` 与 `bash infrastructure/scripts/pg16_restore_verify.sh --verify-only ...`（返回码必须 `0`）。
   - 物理备份：解压至隔离临时卷后运行 `pg_verifybackup <pgdata>`（返回码必须 `0`）。
   - PITR WAL 归档：对**只读副本**运行 `bash infrastructure/scripts/pg16_pitr_verify.sh check-wal-dir <wal_copy_dir>`（返回码必须 `0`，严禁写操作原始 WAL 归档目录）。
4. **独立加密密钥托管核验（关键步骤）**：
   - 恢复 `eaop_ai` 前：核实从独立托管库取出的 `GATEWAY_ENCRYPTION_KEYS` 包含**备份生成时刻生效的历史 Fernet 密钥**（如正在轮换期则为 `<new_k2>,<old_k1>`），避免恢复后历史供应商密钥解密返回 `HTTP 500`。
   - 恢复 `reconcilex` 前：核实数据源连接器凭证加密 Fernet 主密钥与备份期一致。
   - 恢复 `eaop_iam` 前：核实 IAM RS256 签名密钥环（`iam_signing_keys` 或外部密钥配置）可正常加载并对外提供 JWKS。

---

## 三、核心恢复执行流程

### 3.1 路径 A：PG16 崩溃原地恢复核验（基于 C3-05 实证）

1. 核查容器状态与日志：`docker inspect <pg_container>` 确认重启次数与 `Health.Status == healthy`，检视 PG 日志确认 `database system was interrupted` → `redo starts at ...` → `redo done` → `database system is ready to accept connections`。
2. 核查无残留失效对象与锁阻塞：
   - 无无效索引：`SELECT count(*) FROM pg_index WHERE NOT indisvalid;` 必须为 `0`。
   - 无僵尸锁与长事务：`pg_stat_activity` 中无残留异常 `idle in transaction` 阻塞。
3. 执行第 4 节全量安全门禁与上层 `/health/ready` 验证。

### 3.2 路径 B：隔离逻辑恢复（基于 C3-04 实证）

1. 启动独立非 root 隔离 PG16 容器（参考 `infrastructure/compose/docker-compose.c3-pg-restore.yml`，`user: "999:999"`，仅回环高位端口）。
2. 执行 `bash infrastructure/scripts/pg16_restore_verify.sh --backup-dir <dir> --target-container <isolated_pg> --target-db <target_db> --source-db <src_db> --expected-pg-major 16 --report-file <report.json>`：
   - 脚本按严格顺序先恢复 `globals_<instance>.sql`（确保 `*_owner` / `*_app` 角色先于对象存在），再执行 `pg_restore -Fc` 恢复业务库。
3. 若为单表误删恢复：在隔离恢复库核对无误后，仅导出受影响记录/表并经业务负责人复核再受控补回，绝不整库覆盖生产。

### 3.3 路径 C / D：隔离物理基线与 PITR 恢复（基于 C3-04 & C3-06 实证）

1. 准备干净非 root 隔离目标卷（`chmod 0700`，属主 `999:999`）并解压已验签的 `pg_basebackup` 压缩包；运行 `pg_verifybackup <pgdata>` 确认物理基线 100% 完好。
2. 如需执行 PITR（详细命令见 `docs/ops/EAOP-PG16-PITR-SOP.md`）：
   - 将原始 WAL 归档**复制**到独立隔离回放卷并以只读（`:ro`）挂载至恢复容器，**绝对禁止改动原始 WAL 归档目录**。
   - 写入 `<pgdata>/recovery.signal` 并在 `postgresql.auto.conf` 配置 `restore_command`、精确目标（`recovery_target_time` 或 `recovery_target_xid` + `recovery_target_inclusive`）及 `recovery_target_action = 'promote'`。
3. 启动隔离目标容器，观测日志完成回放并晋升至新时间线（`selected new timeline ID: N+1`），确认 `SELECT pg_is_in_recovery();` 返回 `false`。
4. **切流后首件事**：若最终确认由该新时间线实例承接业务，必须立即生成一份新的基准 `pg_basebackup` 纳入连续备份链，避免新旧时间线混淆。

---

## 四、恢复后强制 8+2 安全与业务门禁（全部 PASS 方可放行切流）

切流上线前，必须在恢复目标库逐项验证并记录审计报告：

| 门禁编号 | 核验项 | 目标通过标准（以三库总基线为参照） |
| --- | --- | --- |
| G1 | 对象结构完整性 | 表数（`18 / 19 / 32 = 69`）、索引数（`69 / 52 / 112 = 233`）、无效索引 `= 0`、约束数（`56 / 37 / 117 = 210`）与恢复前基线一致 |
| G2 | 关键表数据完整性 | 核心业务表行数与目标时间点/基线吻合，无未提交脏行泄漏 |
| G3 | Alembic 迁移链一致 | `eaop_iam`: `0001_init_eaop_iam`；`eaop_ai`: `0001_init_model_gateway` + `0002_init_agent_engine`；`reconcilex`: `0005_add_iam_identity_mapping` |
| G4 | 角色与最小权限 | `*_app` 与 `*_owner` 均为 `rolsuper=f, rolbypassrls=f`，`PRIV_ESCALATED_ROLES = 0` |
| G5 | FORCE RLS 活体隔离 | `57` 张表 `relrowsecurity=t AND relforcerowsecurity=t`；以 `*_app` 未设租户上下文查询返回 `0` 行，跨租户查询返回 `0` 行，跨租户 `INSERT` 被 `WITH CHECK` 拒绝 |
| G6 | Append-Only 防篡改 | `11` 个防篡改触发器完好；即使用 `*_owner` 表主尝试 `UPDATE`/`DELETE` 审计日志表仍被触发器硬拒绝 |
| G7 | 应用层历史密钥解密（新增） | 对 `eaop_ai.ai_provider_api_keys` 执行历史密文 `KeyVault.decrypt()` 抽样探活（零 `InvalidToken`/500）；对 `reconcilex` 加密连接器凭证执行同等探活 |
| G8 | 隔离应用端到端只读+写探活 | 以最小权限 `*_app` 连接执行核心查询与受控写入回滚，确认 `/health/ready` 返回 `HTTP 200` |
| G9 | 双实例跨库对账（仅 L5 适用） | 见第 5 节 |
| G10 | 审计归档留存 | 保存恢复耗时（RTO）、校验退出码与 JSON 报告至只读归档目录（`chmod 700`） |

---

## 五、服务恢复启动顺序与双实例跨库一致性核对

### 5.1 严格依赖启动顺序

```text
Step 1: eaop-iam-postgres (PG16 healthy) & reconcilex-postgres (PG16 healthy)
   │
Step 2: eaop-iam-redis (Redis 7 healthy) & reconcilex-redis (Redis 7 healthy)
   │     └─ 若 Redis 为冷重建：确认 M4 min_fencing_token 从 PG16 agent_runs 历史最大值初始化
   │
Step 3: eaop-iam-api (:8090/health/ready == 200, JWKS 正常签发)
   │
Step 4: eaop-ai-api (M3 :8095/health/ready == 200)
   │     └─ 确认 MultiFernet 密钥环加载正常，抽样解密不报 500
   │
Step 5: eaop-agent-api (M4 :8096/health/ready == 200)
   │     └─ 确认 LangGraph Checkpoint 可读、Redis Lua 租约正常
   │
Step 6: reconcilex-api / worker / beat / nginx (:8088) & iam-admin (:8091)
   │
Step 7: eaop-console (:8092) — 端到端登录、仪表盘与只读巡检
```

### 5.2 双 PG16 实例联动恢复后的强制跨库核对（L5 场景）

由于 `eaop-iam-postgres`（`eaop_iam`、`eaop_ai`）与 `reconcilex-postgres`（`reconcilex`）为两个物理独立 PG16 实例，在恢复到相近时间点后，**必须执行以下跨库一致性对账**：
1. **租户与身份映射对账**：比对 `eaop_iam.iam_tenants` / `iam_users` 与 `reconcilex.users`（`iam_user_id` 映射列），确认无孤立用户或租户 ID 悬空。
2. **AI 业务引用对账**：确认 `eaop_ai.ai_model_call_logs`、`agent_runs` 中记录的 `tenant_id` 与 `eaop_iam.iam_tenants` 全部匹配。
3. **异步任务幂等复核**：检查 ReconcileX Celery 任务队列与 M4 `agent_runs`（`RUNNING`/`WAITING` 状态任务），防止恢复点前后重复扣减或卡死，必要时由业务负责人按审批流手工复核关闭。

---

## 六、恢复失败应急回滚机制

若隔离恢复或受控切流任一环节未通过门禁（如 `SHA256` 校验失败、WAL 断档、`InvalidToken` 密钥异常、FORCE RLS 异常或 `/health/ready` 持续失败）：
1. **立即中止切流**：严禁将生产业务流量指向未通过 G1–G8 门禁的目标库。
2. **保留原生产卷与隔离现场**：保持原生产容器/数据卷原状（若已停写切换则按变更前 Compose 还原连接原实例），保留失败恢复容器日志与 `restore_verify_report.json` 供根因定位。
3. **升级至上一份已校验基线**：若最近一份备份或 WAL 链受损，回退采用倒数第二份通过 `SHA256SUMS` 与 `pg_verifybackup` 的基线重新执行隔离验证，并向事故指挥官书面报告实际数据损失窗口（实测 RPO）。
4. **严禁破坏性动作**：全流程禁止执行 `docker system prune`、`docker volume prune`、`docker compose down -v` 或覆盖原始备份归档目录。
