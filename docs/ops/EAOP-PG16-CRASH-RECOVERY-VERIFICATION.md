# EAOP PostgreSQL 16 崩溃恢复专项技术验证与 RTO 分析报告（C3-05）

> **所属阶段**：EAOP Phase 3.5 — `C3-05`（PostgreSQL 16 崩溃恢复专项：`C3-05-02 → C3-05-07`）
> **测试环境**：受控隔离非 root 容器 `eaop-c3-pg-crash`（PostgreSQL `16.16`，`postgres:16-bookworm`，与现网 16 容器 / 生产数据库 / Redis 物理零接触）
> **验证日期**：2026-12-26（UTC）
> **机器可读证据**：`docs/audit/evidence/c3_05_crash_consistency_report.json`（VM 完整归档：`/home/reconcilex_ops/eaop-c3-05-archive/`，`chmod 700`，`56 KB`）

---

## 一、隔离崩溃演练环境配置（C3-05-02）

依据 `infrastructure/compose/docker-compose.c3-pg-crash.yml` 在独立 Compose Project `eaop-c3-pg-crash` 下创建非 root 演练实例，复用 C3-03 只读逻辑备份基线装载三库同构结构与数据（`eaop_iam` 18 表 / `eaop_ai` 19 表 / `reconcilex` 32 表，合计 69 表 / 94 初始行 / 57 张 `FORCE RLS` 表 / 11 个 Append-Only 触发器）：

| 配置维度 | 实测参数 | 说明 |
| --- | --- | --- |
| 容器与镜像 | `eaop-c3-pg-crash` / `postgres:16-bookworm`（PG `16.16`） | 复用既有镜像，零新拉取 |
| 进程权限与安全选项 | `user: 999:999`、`privileged: false`、`no-new-privileges:true` | `docker top` 核验全部进程 UID/GID 为 `999:999` |
| 网络 / 卷 / 端口隔离 | `eaop_c3_crash_net` / `eaop_c3_crash_data` / `127.0.0.1:15437->5432` | 仅回环高位端口，零生产网络/卷挂载 |
| 重启策略与资源限制 | `restart: unless-stopped`、`512m` 内存、`1.0 CPU`、`pids_limit=256` | 与 C2R 基础设施规范对齐 |
| 日志与健康检查 | `json-file`（`max-size=10m`、`max-file=5`）、`pg_isready`（`5s` 周期） | 与 C2R 日志轮转及健康探针标准一致 |
| WAL 与崩溃持久性参数 | `fsync=on`、`synchronous_commit=on`、`full_page_writes=on`、`wal_level=replica`、`archive_mode=off`、`checkpoint_timeout=15min`、`log_checkpoints=on` | 保证崩溃前脏页与已提交 WAL 落盘语义真实生效，且未触发自动检查点 |
| 初始化启动耗时 | `pg_isready=5,703 ms` / 首次 `healthy=7,460 ms` | 含 `initdb` 全新数据目录初始化 |

---

## 二、事务与未刷盘 WAL 基线构造（C3-05-03）

1. **基线检查点**：装载 C3-03 三库同构基线并设置隔离最小权限角色（`*_app` / `*_owner`）后执行显式 `CHECKPOINT;`：
   - `pg_controldata` 最新检查点 LSN：`0/24996B8`（REDO LSN：`0/2499680`）
   - `pg_current_wal_lsn()`：`0/2499768`
2. **未检查点已提交写入（Phase-1 事务基线）**：通过各库最小权限 `*_app` 角色（带 `SET LOCAL app.current_tenant_id`）跨三库提交 **15 条已提交标记行 + 3 笔已提交 `UPDATE`**（每库 5 行），提交后**不执行** `CHECKPOINT`：
   - 提交后 WAL LSN：`0/249C2D8`（领先最新检查点 **`11,120 Bytes`** 未刷盘 WAL）
   - 三库预期总行数：`eaop_iam=47`、`eaop_ai=27`、`reconcilex=35`（合计 `109` 行）
   - 15 条 Phase-1 已提交标记集合 `SHA256`：`3202fc3ca37e43eac410f53cea462342deb8ea1b6921a286dcfa821202f5d681`
   - 归档文件：`c3_05_pre_crash_wal_baseline.json`、`committed_markers_pre_crash.txt`、`pg_controldata_pre_crash.txt`

---

## 三、三类异常退出与崩溃恢复实机演练（C3-05-04 & C3-05-05）

为覆盖真实生产中的全部异常故障形态（外部硬杀进程、内部单后端异常崩溃、PID 1 非计划退出触发 Docker 自动拉起），依次执行 A / B / C 三个递进崩溃场景：

### 3.1 场景 A：`docker kill --signal=SIGKILL` 容器级硬崩溃恢复（C3-05-04）

- **故障注入**：在活跃未提交事务（`eaop_ai` / `reconcilex` 持锁执行未提交 `INSERT + UPDATE + pg_sleep(120)`，崩溃前 LSN `0/249C918`）运行期间，直接执行 `docker kill --signal=SIGKILL eaop-c3-pg-crash`（`ExitCode=137`、`OOMKilled=false`）。
- **关键工程发现（Docker Engine 26.1.4 `unless-stopped` 语义）**：
  - 实测证实：通过 Docker API 显式调用 `docker kill` 时，Docker Engine 会将容器内部状态标记为 **`ManuallyStopped=true`**，从而按设计抑制 `restart: unless-stopped` 自动重启（`Status=exited (137)`、`RestartCount=0`）。
  - 这一行为是 Docker Engine 的预期安全设计（防止运维人员手动 `docker kill` 后被守护进程反复拉起），但**运维值守与监控告警必须知晓**：若误以 `docker kill` 替代真实进程崩溃去测试 `unless-stopped`，会得到假阴性结果；真实非计划崩溃（如内核 OOM / 进程段错误 / `SIGQUIT` 立即中止）才触发 Docker 自动拉起（见场景 C 实证）。
- **PostgreSQL 16 自动 WAL 崩溃恢复实测**（执行 `docker start eaop-c3-pg-crash` 拉起后）：
  - 关键日志（`logs/c3_05_04_sigkill_recovery.log`）：
    - `database system was interrupted; last known up at 2026-12-26 08:56:02 UTC`
    - `database system was not properly shut down; automatic recovery in progress`
    - `redo starts at 0/2499680` → `redo done at 0/249C8F0`（回放 **`12 kB`** WAL）
    - `checkpoint complete: wrote 33 buffers (0.2%) ... total=0.023 s; distance=12 kB; lsn=0/249C918, redo lsn=0/249C918`
    - `database system is ready to accept connections`
  - 实测耗时：启动至 `pg_isready` **`966 ms`**；启动至 Docker `healthy` **`5,609 ms`**。

### 3.2 场景 B：容器内部单 Backend `kill -9` 原地崩溃恢复（C3-05-05）

- **故障注入**：同时在全部三库（`eaop_iam` / `eaop_ai` / `reconcilex`）启动 3 个并发活跃未提交事务（每库同时执行未提交 `INSERT` + 脏 `UPDATE` 目标行 + `pg_sleep(120)`，通过 `pg_stat_activity` 确认 `ACTIVE_3DB_UNCOMMITTED_11=3`），直接向 `eaop_iam` 活动后端 PID `1096` 发送 `kill -9`。
- **PostgreSQL 16 原地自动崩溃恢复实测**（`logs/c3_05_05_scenario_b_backend_sigkill.log`）：
  - `server process (PID 1096) was terminated by signal 9: Killed`
  - `terminating any other active server processes` → `all server processes terminated; reinitializing`
  - `database system was not properly shut down; automatic recovery in progress`
  - `redo starts at 0/249C990` → `redo done at 0/249E748`（回放 **`7 kB`** WAL，`14` 脏页，`19 ms` 检查点至 `0/249E770`）
  - `database system is ready to accept connections`
- **实测耗时**：从后端被 `kill -9` 到 postmaster 完成全实例重置、WAL 回放并恢复接受连接仅 **`268 ms`**（容器 PID 1 存活，无需重启容器）。

### 3.3 场景 C：PID 1 `SIGQUIT` 立即中止 + Docker `restart: unless-stopped` 自动拉起（C3-05-05）

- **Phase-2 未检查点已提交写入**：在全部三库额外提交 3 条 Phase-2 标记行（`C305_COMMITTED_PHASE2_IAM`、`C305_COMMITTED_PHASE2_AI`、`C305_COMMITTED_PHASE2_REC`，不执行检查点），随后再次同时启动全部三库 3 个活跃未提交事务（`ACTIVE_3DB_UNCOMMITTED_22=3`）。
- **非计划退出注入**：向容器内 PostgreSQL PID 1 发送 `SIGQUIT`（PostgreSQL 立即中止信号：不执行关机检查点、立即强制终止所有活动后端并退出 PID 1，且**不调用** Docker `stop`/`kill` API）。
- **Docker 自动拉起 + PostgreSQL 自动 WAL 恢复实测**（`logs/c3_05_05_scenario_c_docker_autorestart.log`）：
  - **Docker 自动重启确认**：`RestartCount` 自动由 **`0 → 1`**，`StartedAt` 自动刷新（`09:00:40Z → 09:07:52Z`），容器自动恢复 `running` + `healthy`，非 root `999:999` 与 `127.0.0.1:15437` 端口绑定保持不变。
  - **PostgreSQL WAL 自动回放**：
    - `database system was not properly shut down; automatic recovery in progress`
    - `redo starts at 0/249E7E8` → `redo done at 0/24A1ED0`（回放 **`14 kB`** WAL，`25` 脏页，`27 ms` 检查点至 `0/24A2048`）
    - `database system is ready to accept connections`
  - **实测耗时**：
    - Docker `unless-stopped` 自动拉起容器：**`752 ms`**
    - 从退出至数据库 `pg_isready`：**`894 ms`**
    - 从退出至 Docker 健康检查恢复 `healthy`：**`5,948 ms`**

---

## 四、恢复后事务一致性、数据结构与安全门禁全量核验（C3-05-06）

历经 A / B / C 连续三次崩溃恢复后，对 `eaop-c3-pg-crash` 执行全量一致性与安全门禁验证（日志：`logs/c3_05_06_consistency_verify.log`，退出码 `0`）：

| 核验项 | 预期值 | 实测值 | 结论 |
| --- | --- | --- | :---: |
| Phase-1 15 条已提交标记 `SHA256` | `3202fc3ca37e43eac410f53cea462342deb8ea1b6921a286dcfa821202f5d681` | `3202fc3ca37e43eac410f53cea462342deb8ea1b6921a286dcfa821202f5d681`（完全一致） | **PASS** |
| Phase-2 跨 Docker 自动重启已提交标记 | `1 \| 1 \| 1`（三库各 1 条） | `1 \| 1 \| 1`（`100.0%` 持久化保留） | **PASS** |
| 未提交 `INSERT` 脏数据泄漏数 | `0 \| 0 \| 0` | `0 \| 0 \| 0`（`100.0%` 自动回滚） | **PASS** |
| 未提交 `UPDATE` 脏改回滚核验 | `BLOCK \| c305_committed_mem_02 \| COMPLETED:100` | `BLOCK \| c305_committed_mem_02 \| COMPLETED:100` | **PASS** |
| 三库总行数精确核对 | `48 \| 28 \| 36`（合计 `112` = 初始 94 + P1 15 + P2 3） | `48 \| 28 \| 36`（合计 `112`） | **PASS** |
| 表 / 索引 / 无效索引检查 | `69` 表、`233` 索引、`0` 无效或未就绪索引 | `18/69/0`、`19/52/0`、`32/112/0`（合计 `69/233/0`） | **PASS** |
| 4 条 Alembic 版本链完整性 | `0001_init_eaop_iam` / `0001_init_model_gateway` / `0002_init_agent_engine` / `0005_add_iam_identity_mapping` | 全部 4 条版本链精确一致 | **PASS** |
| 三库最小权限 `*_app` 实时 `FORCE RLS` 隔离 | 57 张表 `FORCE RLS`；未设租户 `0` 行、本租户精确可见、跨租户 `0` 行 | `eaop_iam_app` (`0/5/0`)、`eaop_ai_app` (`0/6/0`)、`reconcilex_app` (`0/6/0`) 全通过 | **PASS** |
| 三库表主 `*_owner` 实时 Append-Only 防篡改 | 11 个触发器；表主带租户上下文执行 `DELETE` 仍被触发器拒绝 | `3 \| 3 \| 3` 全部被 `append-only` 触发器硬阻断 | **PASS** |
| 残留未授予锁 / 僵尸空闲事务检查 | `pg_locks(NOT granted)=0`、`idle in transaction=0` | `0` / `0` | **PASS** |
| 恢复后正常业务写入与提交能力 | `eaop_iam_app` 新建提交、读回并清理测试行 | `INSERT 0 1` → `POST_CRASH_NEW_ROW=C305_POST_CRASH_WRITE_PROBE` → `DELETE 1` | **PASS** |
| `pg_controldata` 集群状态与 LSN 演进 | `Database cluster state: in production` | `0/24996B8` → `0/249C918` → `0/24A32F8`，最终状态 `in production` | **PASS** |

---

## 五、崩溃恢复性能与 RTO 分析（C3-05-07）

### 5.1 三类崩溃场景 RTO 实测汇总

| 故障场景 | 触发方式 | WAL 回放量 | 恢复至 `pg_isready` | Docker 自动拉起 | 恢复至 Docker `healthy` | C3-02 设计目标对照 |
| --- | --- | ---: | ---: | ---: | ---: | :---: |
| **场景 A**：容器硬 `SIGKILL` | `docker kill -s SIGKILL`（Exit 137） | `12 kB`（`33` 脏页，`23 ms` 检查点） | **`966 ms`**（启动后） | 不自动触发（API 置 `ManuallyStopped=true`） | **`5,609 ms`**（启动后） | 远低于单实例崩溃恢复 `<= 2 分钟` 目标 |
| **场景 B**：单 Backend `kill -9` | 容器内 `kill -9 <backend_pid>` | `7 kB`（`14` 脏页，`19 ms` 检查点） | **`268 ms`**（原地重置） | 无需重启容器（`RestartCount` 不变） | 持续 `healthy` | **亚秒级自动恢复（`0.27 s`）** |
| **场景 C**：PID 1 非计划退出 | 容器内 `kill -QUIT 1`（无检查点） | `14 kB`（`25` 脏页，`27 ms` 检查点） | **`894 ms`**（含 Docker 自动拉起） | **`752 ms`**（`RestartCount: 0→1`） | **`5,948 ms`** | **全自动 1 秒内数据库就绪、6 秒内探针健康** |

### 5.2 工程分析与规模外推声明（诚实边界）

1. **已提交事务 RPO = 0（单节点本地盘未损毁前提下）**：在 `fsync=on`、`synchronous_commit=on`、`full_page_writes=on` 配置下，所有已收到 `COMMIT` 确认的事务在三次硬崩溃中均 **100% 保留**，未提交事务 **100% 回滚**。
2. **健康探针间隔占端到端 `healthy` 时长 ~85%**：在场景 A 与场景 C 中，PostgreSQL 实际 WAL 重放仅耗时 `19–27 ms`，数据库 `pg_isready` 在 `< 1 秒` 内就绪；`5.6–5.9 秒` 的 `healthy` 时长主要由 `healthcheck.interval=5s` 采样周期决定。
3. **规模外推与生产检查点调优建议**：本次测试基于同构小规模基线（恢复后 `PGDATA` 占用 `83 MiB` / `86,724,261 Bytes`，未刷盘 WAL `7–14 kB`）。当生产库写入吞吐增至百 MB/s 级时，崩溃恢复时长与 `max_wal_size` 和 `checkpoint_timeout` 正相关；建议生产维护窗口评估将 `checkpoint_timeout` 保持在 `5min–10min` 并配合合理的 `max_wal_size`（如 `1GB–2GB`），将大吞吐场景下的 WAL 重放控制在 `<= 60 秒`。
4. **C2R / C3 运维联防建议**：
   - 切勿使用 `docker kill` 验证 `restart: unless-stopped`，应知晓其 `ManuallyStopped=true` 机制；
   - 生产环境应为关键 PG16 容器配套 Prometheus / 容器退出告警（监控 `RestartCount` 增量与 `exited (137)`），避免静默重复崩溃掩盖底层 OOM 或磁盘故障。
5. **明确能力边界（严禁混淆 PITR）**：
   - 本阶段验证的是 **PostgreSQL 本地在线 WAL 崩溃恢复（Crash Recovery / Redo）**，仅解决**进程或宿主异常掉电后的本地崩溃一致性恢复**，**不等同于连续 WAL 归档与任意时间点恢复（PITR）**；
   - 误删表/误 `DROP`/`DELETE` 后的跨时间点恢复能力留待下一阶段 **`C3-06`（WAL 归档与 PITR 专项，当前明确标记 `NOT TESTED`）** 验证。
