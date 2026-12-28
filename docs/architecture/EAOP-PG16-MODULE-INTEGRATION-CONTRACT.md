# EAOP PostgreSQL 16 数据可靠性模块集团集成契约

> **文档编号**：`EAOP-PG16-MODULE-INTEGRATION-CONTRACT`  
> **所属平台**：Enterprise AI Operations Platform（EAOP）— 第二层集团共享技术平台（`infrastructure/` + 数据库可靠性治理体系）  
> **适用模块**：IAM（`platform/iam`）、ReconcileX（`apps/reconcilex`）、Model Gateway（`ai/model-gateway`）、Agent Engine（`ai/agent-engine`），以及规划中的 M5 Multi-Agent Orchestration、M6 Knowledge Base / RAG、Memory、Data Platform 与未来业务应用（SupplyChainX / IndustrialX / FinanceX / AssetX）  
> **关联分支**：`feature/phase35-pg16-reliability`（C3 专属研发分支）  
> **编制日期**：2026-12-27  
> **治理原则**：EAOP 全集团统一复用 C3 PostgreSQL 16 备份、恢复、崩溃恢复与 PITR 基础设施框架；**严禁**任何业务应用或新 AI 模块重复自建独立数据库备份与恢复体系。

---

## 一、模块定位与职责边界

### 1.1 C3 模块负责范围（In Scope）

1. **统一逻辑与物理备份标准**：提供双实例多库统一 `pg_dump -Fc`、`pg_dumpall --globals-only` 与 `pg_basebackup` 备份脚本（`infrastructure/scripts/pg16_backup.sh`）、元数据清单（`manifest.json`）与 `SHA256SUMS` 校验体系。
2. **统一隔离恢复与安全门禁验证**：提供 `infrastructure/scripts/pg16_restore_verify.sh`，在恢复阶段强校验 8 项业务与安全门禁（对象完整、逐表行数、Alembic 版本、角色最小权限、FORCE RLS、Append-Only 防篡改、应用角色探针、耗时报告），并硬拦截一切生产目标误操作（`EXIT 23`）。
3. **统一连续 WAL 归档与 PITR 工具链**：提供 `infrastructure/scripts/pg16_pitr_verify.sh`（`check-archiver` / `check-wal-dir`），覆盖 WAL 归档健康检查、跨 `0xFF -> 0x00` 进位连续性校验与 `.sha256` 伴随完整性核验。
4. **标准隔离演练编排模板**：`infrastructure/compose/docker-compose.c3-*.yml` 共 7 份隔离 Compose 清单，保证所有备份/恢复/崩溃/PITR/业务回归演练与现网零共享网络、零共享数据卷、零公网端口暴露。
5. **集团数据库安全与迁移兼容规范**：定义新模块接入 EAOP PostgreSQL 16 集群时必须满足的库命名、角色分离、Alembic 独立版本表、FORCE RLS、Append-Only 触发器、连接池参数及灾备密钥托管要求。

### 1.2 C3 模块不负责范围（Out of Scope）

1. **不承载业务应用核心逻辑**：不修改 IAM、ReconcileX、Model Gateway、Agent Engine、Console 的业务代码或历史 Alembic 迁移链。
2. **不替代 C2R 容器基础设施职责**：宿主机 Docker Daemon、Nginx 反代、全局容器资源与日志轮转基线由 C2/C2R（`feature/phase35-docker-remediation`）主导，C3 与之对齐并在维护窗口协同。
3. **不替代 C1 Redis 职责**：Redis ACL、AOF 持久化与限流/租约治理归属 C1（`feature/phase35-redis-reliability`），C3 仅定义 PG16 与 Redis 之间的状态恢复协同契约（如 M4 Fencing Token 下界同步）。
4. **不替代 C4 可观测性平台建设**：Prometheus/Grafana/Alertmanager 采集端与大盘建设归属 C4，C3 负责定义需暴露的 PostgreSQL 备份与 WAL 归档指标契约。

---

## 二、现网与未来逻辑库拓扑契约

### 2.1 当前已纳管双实例三库基线（C3-01 实测盘点 + C3-04..C3-07 全量验证）

| PostgreSQL 实例 | 版本 | 回环端口 | 隔离网络 | 持久化数据卷 | 逻辑数据库 | 表数 | 索引数 | 约束数 | FORCE RLS | Append-Only 触发器 | Alembic 版本表与当前头版本 |
| --- | --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| `eaop-iam-postgres` | `16.16` | `127.0.0.1:5433` | `eaop_iam_net` | `eaop_iam_pg_data` | `eaop_iam` | 18 | 69 | 56 | 11 | 2 | `alembic_version` = `0001_init_eaop_iam` |
| `eaop-iam-postgres` | `16.16` | `127.0.0.1:5433` | `eaop_iam_net` | `eaop_iam_pg_data` | `eaop_ai` | 19 | 52 | 37 | 17 | 4 | `alembic_version` = `0001_init_model_gateway`<br>`alembic_version_agent` = `0002_init_agent_engine` |
| `reconcilex-postgres` | `16.16` | `127.0.0.1:5432` | `reconcilex_backend_net` | `reconcilex_pg_data` | `reconcilex` | 32 | 112 | 117 | 29 | 5 | `alembic_version` = `0005_add_iam_identity_mapping` |
| **合计** | **PG 16** | **仅回环** | **2 个独立网** | **2 个独立卷** | **3 库** | **69** | **233** | **210** | **57** | **11** | **4 条独立 Alembic 迁移链** |

### 2.2 未来新模块接入标准（M5 / M6 / Memory / Data Platform / 新业务系统）

任何新增 EAOP 模块接入 PostgreSQL 16 时，**必须**满足以下 7 项准入条件，方可纳入 C3 统一备份白名单与灾备恢复链路：

1. **命名规范**：
   - AI 共享平台子模块（M5 Multi-Agent、M6 RAG/KB、Memory）优先复入 `eaop_ai` 逻辑库（独立表前缀如 `orch_*`、`kb_*`、`mem_*`）或按容量独立申请 `eaop_<domain>` 逻辑库，并更新 `pg16_backup.sh` 受控白名单。
   - 独立集团业务应用（SupplyChainX / IndustrialX / FinanceX / AssetX）必须使用独立逻辑库（如 `eaop_supplychain`、`eaop_finance`）或独立 PG16 实例，严禁与 `eaop_iam` / `reconcilex` 混表。
2. **独立 Alembic 版本表**：同库共存多服务时（如 `eaop_ai` 共存 M3 与 M4，及未来 M5/M6），每个服务必须使用独立 `version_table`（例如 `alembic_version_orchestration`、`alembic_version_kb`），严禁覆盖其他服务的 `alembic_version` 表，且**禁止**原地修改已发布的历史迁移文件。
3. **双角色最小权限分离**：
   - DDL 迁移专用角色 `<domain>_owner`：`NOSUPERUSER`、`NOCREATEDB`、`NOCREATEROLE`、`NOBYPASSRLS`（仅在受控迁移窗口启用 `MIGRATION_DATABASE_URL`）。
   - 应用运行时角色 `<domain>_app`：`NOSUPERUSER`、`NOCREATEDB`、`NOCREATEROLE`、`NOBYPASSRLS`，仅授予业务表最小 DML 权限；对审计日志类表仅授予 `INSERT` + `SELECT`（显式 `REVOKE UPDATE, DELETE`）。
4. **强制行级租户隔离（FORCE RLS）**：所有多租户业务表必须开启 `ENABLE ROW LEVEL SECURITY` 与 `FORCE ROW LEVEL SECURITY`，策略统一绑定 `current_setting('app.current_tenant_id', true)`；会话池必须通过 `Session.after_begin`（参考 M4 `fix/m4-pg16-rls-after-begin`）确保每个事务内重施租户上下文，未设置租户上下文时默认返回 `0` 行且拒绝跨租户写入。
5. **不可变审计表（Append-Only）**：所有调用日志、审批记录、运行事件、合规审计表必须绑定 `BEFORE UPDATE OR DELETE` 触发器，确保即便 `<domain>_owner` 表主也无法篡改或删除历史记录。
6. **备份加密与密钥独立托管**：若表内包含应用层加密字段（如 M3 `ai_provider_api_keys` 的 MultiFernet 密文，或 ReconcileX SFTP/Webhook 的 Fernet 凭证），模块必须声明密钥环境变量与历史密钥轮换方案，并将全部仍被历史备份引用的密钥纳入独立密钥托管（严禁与数据库备份同介质存放）。
7. **自动化恢复门禁登记**：新模块上线前须补充恢复后表数/索引数/FORCE RLS/Append-Only/Alembic 头版本基线及至少 1 组隔离恢复回归用例。

---

## 三、跨模块技术契约与兼容性核查（C3-08-05 源码级核实）

### 3.1 SQLAlchemy 连接池配置差异与集团统一规范

经对仓库四套现役后端源码只读审计（本阶段不跨模块修改其代码），现存连接池配置如下：

| 模块 | 源码位置 | 现状参数 | 差异风险 | 集团统一目标标准（供后续集成窗口对齐） |
| --- | --- | --- | --- | --- |
| **Platform IAM** | `platform/iam/app/db/session.py` | `pool_pre_ping=True, pool_size=10, max_overflow=20`（无 `pool_recycle`） | 缺少周期连接回收，长空闲连接遇网络/重启切换较慢 | 补充 `pool_recycle=1800` |
| **ReconcileX** | `apps/reconcilex/backend/app/db/session.py` | `pool_pre_ping=True, pool_size=10, max_overflow=20`（无 `pool_recycle`） | 同上 | 补充 `pool_recycle=1800` |
| **M3 Model Gateway** | `ai/model-gateway/app/core/db.py` | 仅显式设置 `pool_pre_ping=True`（沿用默认 `pool_size=5, max_overflow=10, pool_recycle=-1`） | 高并发/恢复后连接上限与 IAM 不一致 | 显式统一为 `pool_pre_ping=True, pool_size=10, max_overflow=20, pool_recycle=1800` |
| **M4 Agent Engine** | `ai/agent-engine/app/core/db.py` | 仅显式设置 `pool_pre_ping=True`（沿用默认 `pool_size=5, max_overflow=10, pool_recycle=-1`） | 同上 | 显式统一为 `pool_pre_ping=True, pool_size=10, max_overflow=20, pool_recycle=1800` |

> **连接数容量预算校核**：`eaop-iam-postgres` 当前 `max_connections = 100`，共享承载 IAM + M3 + M4 三个服务。按统一标准 `pool_size=10, max_overflow=20`（单服务峰值 `30`），三服务理论峰值总连接 `= 90 < 100`，仍保留 `10` 个连接槽位供 `pg_isready`、`pg_dump`、`pg_basebackup` 与紧急运维接入。后续接入 M5/M6 时，须先评估调升 `max_connections`（如 `150`–`200`）或引入 PgBouncer，避免连接池耗尽阻塞备份。

### 3.2 健康检查契约（`/health/live` vs `/health/ready`）

- **现状差异（已源码核实）**：现网运行镜像（`eaop-ai-api:phase3-95cfcca`、`eaop-agent-api:phase3-0e98dcb`）的 `/health/ready` 在数据库异常时仍返回 `HTTP 200`（`status="degraded"`），且未对 Redis 执行真实 `PING`。
- **C2R 已交付对齐方案**：C2R（`feature/phase35-docker-remediation@b271cff`，C2R-02）已实现标准 `/health/live`（固定 `200`）与 `/health/ready`（PG16 `SELECT 1` + Redis 真实 `PING`，任一失败返回 **`HTTP 503`**），待集团统一集成后随 Wave 1 滚动上线。
- **C3 恢复联调依赖**：在数据库维护、故障切换或 PITR 切库期间，上层业务必须依赖 `HTTP 503` 就绪探针实现流量摘除，待恢复库通过 C3 8 项安全门禁且 `/health/ready` 恢复 `HTTP 200` 后再重新承接流量。

### 3.3 C3 与 C2R（Docker 可靠性）配置规范对齐与差异清单

| 对齐维度 | C3 隔离演练配置（7 份 Compose） | C2R 生产蓝图配置（`b271cff`） | 差异说明与集团统一建议 |
| --- | --- | --- | --- |
| **容器日志轮转** | `json-file`：`max-size=10m`, `max-file=5`（单容器上限 `50 MB`） | 分级上限：PG16 容器 `max-size=10m`, `max-file=3`（`30 MB`）；全 16 容器总上限 `620 MB` | **建议生产采用 C2R 的 `10m × 3`**，更契合当前 `35G` 根盘 `72%` 容量现实；隔离演练保持 `10m × 5` 不影响现网 |
| **PG16 资源限额** | `mem_limit=512m`, `cpus=1.0`, `pids_limit=256` | Wave 4 生产 PG16：`mem_limit=1024m`, `cpus=1.0–1.5`, `pids_limit=256` | **完全兼容**：隔离演练轻量化限额（`512m`）避免占满测试机内存，生产蓝图预留 `1024m` 满足并发缓冲 |
| **容器运行安全** | `user: "999:999"`（C3-04..C3-07）、`privileged=false`、`no-new-privileges:true`、仅回环端口 | 同标准（非 root + `no-new-privileges:true` + 仅回环绑定） | **完全一致** |
| **健康检查参数** | `pg_isready -U <user> -d postgres`，`interval=5s, timeout=3s, retries=12` | `interval=10s, timeout=5s, retries=5` | **兼容**：生产采用 `10s` 周期降低空闲探针开销，维护验证期可缩短探针轮询 |
| **Wave 4 维护窗口耦合** | C3 独立 PITR 维护计划（`EAOP-PG16-PITR-MAINTENANCE-PLAN.md`） | C2R Wave 4 覆盖 `eaop-iam-postgres`、`reconcilex-postgres`、`eaop-iam-redis`、`reconcilex-redis`、`eaop-iam-api` | **强约束**：执行 C2R Wave 4 **之前必须先以 C3 `pg16_backup.sh` 完成双实例三库全量备份与校验**；生产开启 `archive_mode=on` 与 WAL 卷挂载须作为**独立审批变更**在 Wave 4 稳态之后（且完成磁盘扩容/压缩验证后）执行 |

### 3.4 C3 与 C1（Redis 7 可靠性）联合恢复契约

1. **Redis ACL 唯一权威配置整合（集成前必做）**：C1（`feature/phase35-redis-reliability@bdef94c`）引入了 `users.acl`（`eaop_iam_app` / `eaop_ai_gw` / `eaop_ai_agent` + `maxmemory 256mb` + `noeviction` + `appendonly yes`）；C2R-08 在 `b271cff` 中新增了 `eaop_healthcheck` 最小只读权限与 Unix Socket `/run/redis/redis.sock` 探针。**集团集成合入 `develop` 前，必须将 C1 与 C2R-08 的 `users.acl` 与 `redis.conf` 合并为唯一权威配置**，严禁双版本冲突覆盖。
2. **PG16 + Redis 联合冷启动 Fencing Token 保护**：当 `eaop-iam-redis` 发生冷重建或清空重启时，M4 Agent Engine 的 Redis 租约 `min_fencing_token` 必须从已恢复的 PG16 `eaop_ai.agent_runs` 历史最大 `fencing_token` 初始化（C1 已提供机制，PG16 负责持久权威真值），确保单调递增不被重置。
3. **启动依赖顺序**：任何完整灾难恢复均须遵循 `PG16 (healthy)` → `Redis (healthy)` → `IAM (:8090/health/ready)` → `M3 (:8095/health/ready)` → `M4 (:8096/health/ready)` → `ReconcileX (:8088)` → `EAOP Console (:8092)`。

### 3.5 C3 向未来 C4（统一观测与告警平台）导出的指标契约

C3 备份、恢复与 WAL 归档工具链为未来 C4（Prometheus / Alertmanager / 日志聚合）定义如下标准指标与告警阈值契约（当前仅定契约，C4 采集器尚未建设，标记 `NOT IMPLEMENTED IN C4`）：

| 指标名称 | 数据来源 | 正常基线 | 告警阈值与级别 |
| --- | --- | --- | --- |
| `eaop_pg_backup_last_success_timestamp` | `pg16_backup.sh` `manifest.json` | 距今 `<= 24h` | `> 26h`（P1 Warning），`> 48h`（P0 Critical） |
| `eaop_pg_backup_exit_code` | `pg16_backup.sh` 退出码 | `0` | `!= 0`（立即 P0 Critical） |
| `eaop_pg_backup_duration_seconds` | `pg16_backup.sh` 耗时 | 按库基线波动 `< 3x` | `> 300s`（当前小库阶段 P2 Warning） |
| `eaop_pg_backup_verify_status` | `pg16_restore_verify.sh --verify-only` | `1`（PASS） | `0`（立即 P0 Critical） |
| `eaop_pg_wal_archiver_failed_count` | `pg_stat_archiver.failed_count` / `pg16_pitr_verify.sh check-archiver` | `0`（无增量） | 任意新增失败或退出码 `25`（立即 P0 Critical） |
| `eaop_pg_wal_archive_gap_count` | `pg16_pitr_verify.sh check-wal-dir` | `0` | `> 0` 或退出码 `23`/`24`（立即 P0 Critical，须立即补做 `pg_basebackup`） |
| `eaop_pg_wal_last_archived_age_seconds` | `now() - pg_stat_archiver.last_archived_time` | `<= archive_timeout + 60s`（当有写流量） | 超阈值连续 2 周期（P1 Warning） |
| `eaop_host_root_disk_used_pct` | 宿主机 `df -P` | `< 75%` | `>= 75%`（P1 Warning），`>= 80%`（P0 Critical & 备份/归档阻断门禁） |

---

## 四、备份、恢复与 PITR 脚本标准调用接口

| 脚本路径 | 职责 | 关键参数与安全护栏 | 标准退出码语义 |
| --- | --- | --- | --- |
| `infrastructure/scripts/pg16_backup.sh` | 统一逻辑备份（`pg_dump -Fc` + `pg_dumpall --globals-only` + `SHA256SUMS` + `manifest.json`） | 默认 `--mode isolated`（仅允许 `eaop-c3-*`）；生产只读导出须显式 `--mode production --confirm-production-read` 且通过双实例三库硬白名单；`--min-free-mb` 磁盘预检；`--dry-run` 零副作用；`--prune-expired` 仅认 `.eaop_managed_backup` | `0`=PASS，`10`=磁盘不足，`11`=未授权实例，`12`=非法库名，`13`=连接失败，`14`=导出失败，`25`=路径越权 |
| `infrastructure/scripts/pg16_restore_verify.sh` | 备份离线校验与隔离恢复演练 | 硬拦截 `eaop-iam-postgres` / `reconcilex-postgres` 与生产库名（任何模式均返回 `23`）；校验 `0700`/`0600` 权限、SHA256、`PGDMP` 魔数、PG16 主版本、`pg_restore --list`（无宿主机 `pg_restore` 时自动退回 `--network none` 离线容器） | `0`=PASS，`19`=文件缺失，`20`=SHA256 不匹配，`21`=格式/恢复失败，`22`=主版本不兼容，`23`=生产目标硬拦截，`24`=权限过宽，`26`=角色校验失败 |
| `infrastructure/scripts/pg16_pitr_verify.sh` | 连续 WAL 归档健康检查与归档目录完整性/连续性校验 | `check-archiver` 校验 `archive_mode=on` 与 `failed_count`；`check-wal-dir` 校验 24 位 WAL 十六进制连续性（含 `0xFF->0x00` 进位）及 `.sha256` 伴随文件 | `0`=PASS，`23`=WAL 哈希损坏或缺失 `.sha256`，`24`=WAL 断档缺失，`25`=归档器未启用或存在失败计数 |

---

## 五、跨模块集成验证清单（供统一合入 `develop` 时执行）

在集团架构师批准将 `feature/phase35-console-hardening`、`feature/phase35-redis-reliability`、`feature/phase35-docker-remediation`、`feature/phase35-pg16-reliability` 四条 Phase 3.5 分支统一集成至 `develop` 时，必须依次验证：

1. **配置合并零冲突**：合并 C1 与 C2R-08 的 Redis `users.acl`/`redis.conf`，统一 PG16 生产 Compose 的日志轮转（`10m × 3`）与内存限额（`1024m`）。
2. **全套 C3 自动化门禁回归**：运行 `tests/scripts/test_pg16_*.py` 全量测试（`>= 62` 项）与 3 份 Bash 脚本 `bash -n`，退出码全部为 `0`。
3. **跨模块业务回归**：运行 M3 Model Gateway、M4 Agent Engine、IAM、Console 全量测试，验证 `alembic` 四条迁移链无头部分叉且 `KeyVault` MultiFernet 历史密钥解密回归通过。
4. **现网维护窗口前置备份门禁**：在执行任何生产 Wave 变更前，必须先使用 C3 脚本对现网双 PG16 实例完成一次全量校验备份并留存异机副本。
5. **诚实标注未实测项**：在获得明确生产维护窗口并完成真实生产切流前，生产定时备份、生产 `archive_mode=on`、跨实例双库原子一致性、真实商业 LLM 上游与异地容灾均保持 `NOT TESTED`。
