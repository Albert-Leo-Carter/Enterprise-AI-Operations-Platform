# EAOP Phase 3.5 — C3 PostgreSQL 16 数据可靠性模块交接与集团统一集成建议

> **文档编号**：`EAOP-PHASE35-C3-HANDOFF`  
> **移交模块**：EAOP PostgreSQL Data Reliability（Phase 3.5 — C3）  
> **移交分支**：`feature/phase35-pg16-reliability`（已推送至 `origin/feature/phase35-pg16-reliability`，工作区干净）  
> **接收对象**：EAOP 集团首席架构师、跨模块发布整合负责人及运维安全团队  
> **交接日期**：2026-12-27  
> **当前停靠点**：C3-01 至 C3-08 全部收口完毕；**未合并 `develop`/`main`、未变更现网生产容器/数据库、未启动 C4 或 M5**，等待集团统一集成授权。

---

## 一、C3 模块完整交付物清单

### 1.1 运维与验证脚本（`infrastructure/scripts/`）

| 文件 | 职责 | 状态 |
| --- | --- | --- |
| `infrastructure/scripts/pg16_backup.sh` | 双实例三库统一逻辑备份（`pg_dump -Fc` + `pg_dumpall --globals-only` + `SHA256SUMS` + `manifest.json` + 磁盘/白名单/历史备份保护） | 已实测 PASS（`bash -n` + 隔离实机 + 38 用例） |
| `infrastructure/scripts/pg16_restore_verify.sh` | 离线校验与隔离恢复演练（生产目标硬拦截 `EXIT 23`、权限/SHA256/PGDMP/主版本/TOC 校验、无宿主机 CLI 时离线容器回退） | 已实测 PASS（C3-04 已修复 PG16 `--no-sync` 兼容性） |
| `infrastructure/scripts/pg16_pitr_verify.sh` | 连续 WAL 归档健康检查（`check-archiver`）与归档目录连续性/跨 `0xFF` 进位/`.sha256` 校验（`check-wal-dir`） | 已实测 PASS（C3-06 实机 + 11 用例） |
| `infrastructure/scripts/README.md` | 脚本使用索引说明 | 已更新 |

### 1.2 隔离演练编排清单（`infrastructure/compose/` — 全部 7 份通过真实 Docker Compose `config -q`）

| 文件 | 隔离项目名 | 仅回环端口 | 用途 |
| --- | --- | --- | --- |
| `docker-compose.c3-pg-test.yml` | `eaop-c3-pg-src` | `127.0.0.1:15434` | C3-03 隔离源库备份 |
| `docker-compose.c3-pg-restore.yml` | `eaop-c3-pg-restore` | `127.0.0.1:15435` | C3-04 非 root 逻辑恢复目标 |
| `docker-compose.c3-pg-phys-restore.yml` | `eaop-c3-pg-phys-restore` | `127.0.0.1:15436` | C3-04 非 root 物理基线恢复目标 |
| `docker-compose.c3-pg-crash.yml` | `eaop-c3-pg-crash` | `127.0.0.1:15437` | C3-05 非 root 崩溃恢复演练 |
| `docker-compose.c3-pg-pitr-src.yml` | `eaop-c3-pg-pitr-src` | `127.0.0.1:15438` | C3-06 非 root 连续 WAL 归档源 |
| `docker-compose.c3-pg-pitr-dst.yml` | `eaop-c3-pg-pitr-dst` | `127.0.0.1:15439` | C3-06 非 root PITR 目标（只读 WAL 副本） |
| `docker-compose.c3-m3-m4-regression.yml` | `eaop-c3-m3-m4-reg` | `15440 / 16381 / 18095 / 18096` | C3-07 恢复库 + Redis + JWKS + M3 + M4 5 容器全栈回归 |

### 1.3 自动化测试与结构化证据

- **测试套件（`tests/scripts/` — 共 `62` 项自动化测试，零跳过零失败）**：
  - `test_pg16_backup_restore.py`（38 项，Bash CLI + Mock 垫片）
  - `test_pg16_restore_compose_and_gates.py`（4 项，Compose + 证据比对）
  - `test_pg16_crash_recovery_gates.py`（3 项，Compose + 崩溃 ACID/RTO 门禁）
  - `test_pg16_pitr_gates.py`（11 项，Compose + 目标护栏 + `check-wal-dir` + PITR 证据）
  - `test_pg16_c307_m3_m4_regression_gates.py`（2 项，5 容器隔离 + M3/M4 回归门禁）
  - `test_pg16_c308_final_acceptance_gates.py`（4 项，全 7 份 Compose 门禁 + C3-04..C3-07 跨证据一致 + 真实 `KeyVault` MultiFernet 历史密钥/轮换/缺旧密钥 500 测试 + 五份最终交付文档脱敏门禁）
- **结构化 JSON 实测证据（`docs/audit/evidence/`）**：
  - `c3_04_baseline_diff.json`、`c3_05_crash_consistency_report.json`、`c3_06_pitr_verification_report.json`、`c3_07_m3_m4_regression_report.json`
- **CentOS VM 只读归档证据（不入 Git，全部 `chmod 700` 且 `61/61` 通过 `sha256sum -c`）**：
  - `/home/reconcilex_ops/eaop-c3-03-archive/`（`8.0M`, `16` 文件）
  - `/home/reconcilex_ops/eaop-c3-04-archive/`（`128K`, `13` 文件）
  - `/home/reconcilex_ops/eaop-c3-05-archive/`（`56K`, `10` 文件）
  - `/home/reconcilex_ops/eaop-c3-06-archive/`（`88K`, `17` 文件）
  - `/home/reconcilex_ops/eaop-c3-07-archive/`（`88K`, `5` 文件）

### 1.4 架构、运维与验收文档体系（共 21 篇 C3 文档）

- **C3-08 最终收口五件套**：
  1. `docs/audit/EAOP-PHASE35-C3-FINAL-ACCEPTANCE.md`（总验收报告）
  2. `docs/architecture/EAOP-PG16-MODULE-INTEGRATION-CONTRACT.md`（集团集成契约）
  3. `docs/ops/EAOP-PG16-PRODUCTION-READINESS.md`（生产就绪评估、容量规划与七项校准）
  4. `docs/ops/EAOP-PG16-DISASTER-RECOVERY-SOP.md`（统一灾难恢复总控手册）
  5. `docs/audit/EAOP-PHASE35-C3-HANDOFF.md`（本交接文档）
- **C3-02 至 C3-07 过程专项文档（完整保留作为溯源支撑）**：
  - 架构与操作细则：`EAOP-PG16-BACKUP-RECOVERY-ARCHITECTURE.md`、`EAOP-PG16-BACKUP-RECOVERY-SOP.md`、`EAOP-PG16-PITR-MAINTENANCE-PLAN.md`、`EAOP-PG16-PITR-SOP.md`
  - 隔离实证报告：`EAOP-PG16-ISOLATED-BACKUP-VERIFICATION.md`、`EAOP-PG16-BACKUP-INTEGRITY-REPORT.md`、`EAOP-PG16-RESTORE-VERIFICATION.md`、`EAOP-PG16-RESTORE-PERFORMANCE.md`、`EAOP-PG16-RESTORE-SECURITY-AUDIT.md`、`EAOP-PG16-CRASH-RECOVERY-VERIFICATION.md`、`EAOP-PG16-PITR-VERIFICATION.md`、`EAOP-PG16-M3-M4-RECOVERY-REGRESSION.md`
  - 阶段验收报告：`EAOP-PHASE35-C3-02-BACKUP-DESIGN-ACCEPTANCE.md`、`EAOP-PHASE35-C3-03-ACCEPTANCE.md`、`EAOP-PHASE35-C3-04-RESTORE-ACCEPTANCE.md`、`EAOP-PHASE35-C3-05-CRASH-RECOVERY-ACCEPTANCE.md`、`EAOP-PHASE35-C3-06-PITR-ACCEPTANCE.md`、`EAOP-PHASE35-C3-07-M3-M4-REGRESSION-ACCEPTANCE.md`

---

## 二、Phase 3.5 四条并行特性分支盘点与统一集成建议

### 2.1 当前 Phase 3.5 分支基线（C3-08 只读核实）

| 分支名称 | 所属专项 | 当前本地 HEAD | 远端同步状态 | 是否已合入 `develop` |
| --- | --- | --- | --- | --- |
| `main` | 生产稳定基线 | `4298f60` | 同步 | — |
| `develop` | 日常集成分支 | `fb57606` | 同步 | 基线 |
| `feature/phase35-console-hardening` | Stage B：Console 前端稳定性 | `0a7127f` | 同步 | 否 |
| `feature/phase35-redis-reliability` | C1：Redis 7 可靠性与 ACL 持久化 | `bdef94c` | 同步 | 否 |
| `feature/phase35-docker-reliability` | C2：早期 Docker 专项（已被 C2R 演进） | `1b4d923` | 本地领先远端 `1` 提交（`b0da575`） | 否（注意先核实与 C2R 关系） |
| `feature/phase35-docker-remediation` | C2R：Docker 整改、健康探针、4 波次生产蓝图 | `b271cff`（独立 Worktree `E:\EAOP-worktree-c2-remediation`） | 同步 | 否 |
| `feature/phase35-pg16-reliability` | **C3：PostgreSQL 16 数据可靠性（本模块）** | 本次 C3-08 提交 | 同步 | 否 |

### 2.2 推荐集团统一集成顺序（Merge → Regression → Production Waves）

#### 第一阶段：代码合入 `develop` 与冲突消解（建议顺序）

1. **Step 1：`feature/phase35-console-hardening` → `develop`**（纯前端修复，零后端配置冲突，先行合入并跑 Console `vue-tsc` + Vitest + Vite Build）。
2. **Step 2：`feature/phase35-pg16-reliability` → `develop`**（C3 仅新增 `infrastructure/scripts/pg16_*.sh`、`infrastructure/compose/docker-compose.c3-*.yml`、`tests/scripts/test_pg16_*.py` 与 `docs/`，与其他分支零业务代码冲突）。
3. **Step 3：`feature/phase35-redis-reliability` + `feature/phase35-docker-remediation` 联合整合 → `develop`**（需人工裁决两处显式交集）：
   - **交集 1（必做）**：将 C1 的 `users.acl`（`eaop_iam_app` / `eaop_ai_gw` / `eaop_ai_agent` + `maxmemory 256mb` + `appendonly yes`）与 C2R-08 的 `eaop_healthcheck` Unix Socket `/run/redis/redis.sock` 探针合并为**唯一权威 Redis 配置**。
   - **交集 2（推荐同步统一）**：在单独集成加固提交中，将 M3/M4 SQLAlchemy 连接池参数显式对齐为集团标准（`pool_pre_ping=True, pool_size=10, max_overflow=20, pool_recycle=1800`），并确认 `feature/phase35-docker-reliability` 上领先远端的 `1` 笔审计文档提交（`1b4d923`）是否归档留存。
4. **Step 4：`develop` 全量跨模块回归 + CI 验证**：确认 Console + IAM + ReconcileX + M3 + M4 + C1 + C2R + C3（含 62 项 PG16 门禁与 MultiFernet 测试）全绿，随后再按发布审批推进 `develop` → `main`（`--no-ff`）。

#### 第二阶段：CentOS 现网分波次受控上线顺序（严禁一次性全量重启）

1. **Pre-Wave（零中断、最高优先）**：在现网直接启用 C3 只读逻辑备份（`pg16_backup.sh --mode production --confirm-production-read`）并配置异机加密拷贝与 `pg16_restore_verify.sh --verify-only` 自动核验，立刻消除现网无自动备份风险。
2. **Wave 1 – Wave 3（遵循 C2R 蓝图）**：滚动上线 `eaop-console`、`eaop-ai-api`（含真实 `HTTP 503` 就绪探针）、`eaop-agent-api`、`eaop-iam-admin`、`reconcilex-*` 应用层加固与日志轮转。
3. **Wave 4（基础设施层加固，强绑定 C3 前置备份门禁）**：
   - 执行前先跑一次 C3 双实例三库全量备份 + `SHA256SUMS` + `pg_restore --list` 校验；
   - 按 C2R Wave 4 蓝图补齐 `eaop-iam-postgres`、`reconcilex-postgres` 日志轮转（采用 C2R 的 `10m × 3` 节省根盘空间）与内存限额（`1024m`），以及合并后的 C1+C2R-08 Redis 持久化与 ACL；
   - 验证 IAM/M3/M4/ReconcileX 全部 `/health/ready == 200` 与 M4 `min_fencing_token` 正常。
4. **Post-Wave 4 独立变更单（开启生产 WAL 归档与 PITR）**：
   - 前置完成宿主机独立备份/WAL 磁盘挂载（或完成 WAL 压缩归档 + `pg_archivecleanup` 演练且根盘 `< 75%`）；
   - 按 `docs/ops/EAOP-PG16-PITR-MAINTENANCE-PLAN.md` 先切 `eaop-iam-postgres`、稳定后再切 `reconcilex-postgres`，立即生成首份生产 `pg_basebackup` 并接入 C4 观测告警指标；
   - 在上线前补跑一次基于 PITR Timeline 2 恢复库的 M3/M4 隔离回归，闭合 `NT-4`。

---

## 三、待人工审批与后续启动边界

本模块移交后，以下事项需由项目负责人单独决策审批：
1. 是否批准按第 2.2 节顺序启动 Phase 3.5 四分支向 `develop` 的统一集成合入。
2. 是否批准规划宿主机独立备份/WAL 磁盘扩容及异机加密备份目标（解决根盘 `72%` 瓶颈）。
3. 何时排期 Phase 3.5 生产维护窗口（Pre-Wave → Wave 1–4 → 独立 PITR 窗口）。
4. 统一集成封版后，是否启动下一阶段 **C4（统一可观测与告警平台）** 或 **Phase 4 M5（Multi-Agent Orchestration）**。

---

## 四、交接签署检查项

- [x] C3-01 至 C3-08 全部子阶段验收通过且证据完整可追溯
- [x] `3/3` Bash 语法、`7/7` 真实 Docker Compose 语法、`62/62` 自动化测试全通过
- [x] MultiFernet 历史密钥恢复/轮换/缺旧密钥失败关闭机制已实测验证
- [x] 全部 5 份 VM 归档（`61` 文件）`chmod 700` 且 `sha256sum -c` 通过
- [x] 现网 16 个 EAOP 容器、14 个非 EAOP 容器、双 PG16、双 Redis、数据卷与网络零扰动
- [x] `main`、`develop`、C2R 独立 Worktree、`E:\ReconcileX` 原始备份零改动
- [x] 全部 `NOT TESTED` 项与七项技术校准已如实披露，无夸大或隐藏
