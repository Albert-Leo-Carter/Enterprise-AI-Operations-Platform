# EAOP Phase 3.5 — 阶段 C3 PostgreSQL 16 数据可靠性总验收报告

> **项目名称**：Enterprise AI Operations Platform（EAOP）  
> **所属模块**：EAOP PostgreSQL Data Reliability（Phase 3.5 — C3 集团共享数据库可靠性基础设施）  
> **专属分支**：`feature/phase35-pg16-reliability`（基于 `develop@fb57606` 分叉，本报告交付前基线提交 `1c8187736cc08bd3508a836b5aff790cccbc4d75`）  
> **受保护基线核实**：`main == 4298f60`（零改动）、`develop == fb57606`（零改动）、C2R 独立工作区 `E:\EAOP-worktree-c2-remediation` (`feature/phase35-docker-remediation@b271cff`，干净零改动)、原始备份 `E:\ReconcileX` 完好  
> **验收日期**：2026-12-27  
> **综合结论**：**C3-01 至 C3-08 隔离演练、工具链实现、自动化回归、安全审计与集团集成交付契约全部 `PASS`；现网生产开启 WAL 归档、生产定时备份上线、异地容灾、双实例联动 PITR、基于 PITR 时间线恢复库的 M3/M4 应用回归及真实商业 LLM 上游均诚实标记为 `NOT TESTED`（待集团统一集成评审与独立生产维护窗口审批后分波次实施）。**

---

## 一、总验收多维状态总览（严格分维，拒绝混同）

| 评估维度 | 结论状态 | 关键核查依据 |
| --- | --- | --- |
| **1. 代码与脚本实现** | **PASS** | 3 份统一运维脚本（`pg16_backup.sh`、`pg16_restore_verify.sh`、`pg16_pitr_verify.sh`）、7 份隔离 Compose 清单、16 篇架构/运维/验收文档、4 份结构化实测 JSON 证据与 6 份自动化测试套件完整交付 |
| **2. 自动化测试（本地受控回归）** | **PASS** | `3/3` `bash -n` exit `0`；`7/7` CentOS Docker `26.1.4` 只读 `docker compose -f - config -q` exit `0`；`62/62` Pytest 全通过（**按类别严格分列**：`48` 项真实 Bash CLI/Mock 垫片与真实 `KeyVault` MultiFernet 单元测试 + `14` 项 Compose 安全隔离/跨证据一致/交付脱敏静态门禁，0 失败 0 跳过） |
| **3. 隔离环境实机验证（CentOS VM）** | **PASS** | C3-03 至 C3-07 五轮完整独立隔离 PG16 实机演练全通过（真实逻辑备份/物理基线/逻辑与物理双路径恢复/3 场景崩溃恢复/连续 WAL 归档+6 场景 PITR/5 容器 M3+M4 全栈 HTTP+SSE+HITL+SoD+RLS+断连重连），宿主机 5 份 `chmod 700` 只读归档目录共 **`61` 个文件 100% 通过 `sha256sum -c`** |
| **4. 跨模块兼容性与集成契约** | **PASS（已记录 4 项集成前对齐事项）** | 源码核实 IAM/ReconcileX/M3/M4 SQLAlchemy 连接池配置差异、现网 vs C2R `/health/ready` 差异、C3 vs C2R 日志与内存配额差异、C1 vs C2R-08 Redis ACL 合并需求，均写入 `EAOP-PG16-MODULE-INTEGRATION-CONTRACT.md` |
| **5. 现网生产环境零扰动** | **PASS** | C3 全周期未修改/重启/重建现网 16 个 EAOP 容器与 14 个非 EAOP 容器、未触碰生产数据卷与网络、未执行 `docker prune`；C3-08 核验 `C3_LEFTOVERS=0|0|0`、全部 16 个现网 EAOP 容器 `RestartCount=0` 且 `StartedAt` 纳秒级未变、全部 6 个现网 HTTP 探针 `HTTP=200` |
| **6. 现网生产定时备份与 WAL 归档上线** | **NOT TESTED** | 现网双 PG16（`eaop-iam-postgres`、`reconcilex-postgres`）当前仍为 `archive_mode=off`，需待统一集成与独立维护窗口批准（且解决 `35G` 根盘 `72%` 容量前置条件）后实施 |
| **7. 跨模块合并（`develop` / `main`）与 C4 / M5** | **NOT TESTED** | 本阶段明确不授权合并 `develop`/`main`，不启动 C4 或 M5 |

---

## 二、C3-01 至 C3-08 全阶段验收台账

| 子阶段 | 核心主题 | Git 提交 SHA（短哈希） | 隔离实机/自动化结果 | VM 只读归档（`chmod 700` / `sha256sum -c`） | 验收状态 |
| --- | --- | --- | --- | --- | --- |
| **C3-01** | Git 基线与现网双 PG16 实例全量只读盘点 | 记录于 C3-02 报告基线（现网只读核查） | 核实双实例 PG `16.16`（`eaop-iam-postgres` 承载 `eaop_iam`+`eaop_ai`，`reconcilex-postgres` 承载 `reconcilex`）、`~31 MB`、69 表 / 57 FORCE RLS / 11 Append-Only、`archive_mode=off` | —（纯只读盘点） | **PASS** |
| **C3-02** | 三库统一备份架构设计、脚本实现与 35 项测试 | `7e81684` / `fd1d401` / `7fbdbbb` | 交付架构/SOP/PITR 计划、`pg16_backup.sh`、`pg16_restore_verify.sh`；`35 passed`（含 10 组生产目标硬拦截 `EXIT 23`） | —（本地 Mock 验签，零现网触碰） | **PASS** |
| **C3-03** | 隔离 PG16 真实逻辑/物理备份与完整性验证 | `77eff5b` | 独立 `eaop-c3-pg-src`（`15434`）真实 `pg_dump -Fc`、`pg_dumpall`、`pg_basebackup` + `pg_verifybackup`、12 规则脱敏扫描、损坏/权限负向拦截；累计 `38 passed` | `/home/reconcilex_ops/eaop-c3-03-archive/`（`8.0M`，`16` 文件全 PASS） | **PASS** |
| **C3-04** | 隔离非 root 逻辑+物理双路径恢复与 8 项安全门禁 | `5c14379` | 独立 `eaop-c3-pg-restore`（`15435`）+ `eaop-c3-pg-phys-restore`（`15436`）；修复 PG16 `pg_restore --no-sync` 兼容性；三向 100% 一致（`94/94` 行、69 表、233 索引、210 约束、57 FORCE RLS、11 Append-Only、4 Alembic）；累计 `42 passed` | `/home/reconcilex_ops/eaop-c3-04-archive/`（`128K`，`13` 文件全 PASS） | **PASS** |
| **C3-05** | 隔离 PG16 崩溃恢复演练（3 场景 + ACID/RTO） | `fcfd460` | 独立 `eaop-c3-pg-crash`（`15437`）：场景 A `SIGKILL` Exit 137（`966 ms` ready）、场景 B 后台 `kill -9` 原地恢复（`268 ms`）、场景 C PID 1 `SIGQUIT` Docker 自动拉起（`RestartCount 0→1`，`894 ms` ready）；`112/112` 行 100% 持久、`0` 泄漏、`0` 无效索引；累计 `45 passed` | `/home/reconcilex_ops/eaop-c3-05-archive/`（`56K`，`10` 文件全 PASS） | **PASS** |
| **C3-06** | 隔离连续 WAL 归档与 6 场景 PITR 实测 | `d40c13f` | 独立 `eaop-c3-pg-pitr-src`（`15438`）+ `eaop-c3-pg-pitr-dst`（`15439`）：`archive_timeout=60s`（实测 `59.34s`）、`chmod 500` 故障检出（`rc=25`）与 `1.27s` 自动追平、`pg_basebackup`（`1.61s`）、时间戳 Timeline 2（`3.45s` / `101` 行）、`XID=1513` 前/后精确切割（`44` vs `45` 行）、中断补放、WAL 损坏（`rc=23`/`1`）与缺失（`rc=24`/`1`）负向拦截、Timeline 2 续写；累计 `56 passed` | `/home/reconcilex_ops/eaop-c3-06-archive/`（`88K`，`17` 文件全 PASS） | **PASS** |
| **C3-07** | 物理恢复库与 M3 Model Gateway / M4 Agent Engine 全链路业务回归 | `1c81877` | 5 容器隔离栈（基于 C3-03 物理基线恢复 `eaop-c3-pg-reg`）：Alembic 只读兼容、最小权限 `eaop_ai_app`、M3 JSON（`40.6 ms`）+ SSE（`60.5 ms`，4 类事件）零密钥泄漏、M4 Run `SUCCEEDED`（`301.7 ms`，5 Checkpoints，4 Events）、重复幂等复用、HITL 暂停 + SoD 自审批 `409` + 双人放行、跨租户 `0` 行/`404`/`403`、RLS+Append-Only、PK 冲突回滚 `0` 泄漏、PG 重启 `2.57s` 后 M3（`153 ms`）/M4（`193 ms`）零重启自动重连；累计 `58 passed` | `/home/reconcilex_ops/eaop-c3-07-archive/`（`88K`，`5` 文件全 PASS） | **PASS** |
| **C3-08** | 模块总验收、MultiFernet 历史密钥验证、跨模块集成契约与交付收口 | 本提交追加 | T0/T1 零扰动核验、`3/3` `bash -n`、`7/7` VM 只读 `docker compose config -q`、MultiFernet 真实 `KeyVault` 历史密钥恢复/轮换/缺旧密钥 500 测试、`62/62` Pytest 全通过、5 份集团交付文档定稿与零敏感信息审计 | 复核全部 5 份 VM 归档共 **`61` 文件** 100% 通过 `sha256sum -c` | **PASS** |

---

## 三、数据库对象、安全与跨证据一致性总矩阵（C3-04..C3-07 实证锁定）

| 数据库 | 表数 | 索引数（无效索引） | 约束数 | FORCE RLS 表数 | Append-Only 触发器 | Alembic 版本表与当前头版本 | 提权角色数 |
| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| `eaop_iam` | 18 | 69 (`0`) | 56 | 11 | 2 | `alembic_version` = `0001_init_eaop_iam` | `0` |
| `eaop_ai` | 19 | 52 (`0`) | 37 | 17 | 4 | `alembic_version` = `0001_init_model_gateway`<br>`alembic_version_agent` = `0002_init_agent_engine` | `0` |
| `reconcilex` | 32 | 112 (`0`) | 117 | 29 | 5 | `alembic_version` = `0005_add_iam_identity_mapping` | `0` |
| **合计** | **69** | **233 (`0`)** | **210** | **57** | **11** | **4 条独立迁移链（全链只读兼容，零破坏性改写）** | **`0`** |

以上指标已在 `docs/audit/evidence/c3_04_baseline_diff.json`、`c3_05_crash_consistency_report.json`、`c3_06_pitr_verification_report.json`、`c3_07_m3_m4_regression_report.json` 四份实测证据中相互印证，并纳入 `test_c308_cross_evidence_structural_and_security_parity` 自动化门禁持续锁定。

---

## 四、七项强制技术校准（C3-08-04 显式边界声明）

为防止工程误判与过度承诺，本总验收报告明确重申以下七项硬性技术校准（详述见 `docs/ops/EAOP-PG16-PRODUCTION-READINESS.md` 第 4.2 节）：

1. **`archive_timeout=60s`（或 `300s`）不保证宿主机整机毁灭时的 RPO <= 60s**：需依赖异机 WAL 传输或同步备库，否则尚未出机的本地 WAL 仍会随宿主机损毁而丢失。
2. **本地虚拟机 WAL 归档卷不可替代异机/异地备份**：本地卷仅防护逻辑误操作与单卷异常，不防护整机磁盘故障或勒索加密。
3. **PG16 崩溃 WAL Redo（C3-05）不等同于 PITR（C3-06）**：前者恢复最新已提交状态，无法撤销已提交误操作；后者依靠物理基线 + 连续 WAL 归档回退至指定时间点/XID。
4. **31 MB 隔离小库耗时（`1.6s–9.3s`）不可直接外推为多 GB 生产库 RTO**：大库恢复耗时随数据量与索引重建线性增长，生产 RTO 须随容量增长按季复测。
5. **单实例三库隔离恢复不等同于现网双 PG16 实例跨库原子一致性**：现网 `eaop-iam-postgres`（`eaop_iam`+`eaop_ai`）与 `reconcilex-postgres`（`reconcilex`）物理分立，按同一 UTC 时间戳分别 PITR 后须执行应用层跨库对账（见 `EAOP-PG16-DISASTER-RECOVERY-SOP.md` 第 5.2 节）。
6. **C3-07 业务回归基于 C3-03 物理基础备份恢复库，而非 PITR 时间线恢复库**：同时采用 `MOCK_PROVIDER`，真实商业 LLM 上游明确标记 `NOT TESTED`。
7. **MultiFernet 历史加密数据恢复验证已补齐（C3-08 新增）**：直接导入 `ai/model-gateway/app/security/crypto.py` 真实 `KeyVault`，实证通过：① 保留历史主密钥 `[k1]` 完整解密历史密文；② 轮换密钥环 `[k2, k1]` 兼容解密历史密文并通过 `rotate_ciphertext()` 重加密至 `k2`；③ 下线 `k1` 后 `[k2]` 正常解密已轮换密文；④ 缺失历史密钥 `k1` 时对未轮换历史密文严格抛出 `GatewayError(500)` 且零明文泄漏。

---

## 五、C3-08 自动化验证与安全扫描证据（严格分类统计）

| 验证类别 | 具体覆盖范围 | 执行结果与退出码 | 状态 |
| --- | --- | --- | --- |
| **A. Bash 脚本静态语法校验** | `pg16_backup.sh`、`pg16_restore_verify.sh`、`pg16_pitr_verify.sh`（`bash -n`） | `3/3` `rc=0` | **PASS** |
| **B. 真实 Docker Engine 只读 Compose 语法校验** | 全部 7 份 `infrastructure/compose/docker-compose.c3-*.yml` 通过 CentOS VM `docker compose -f - config -q` 验证（零容器/卷/网络创建） | `7/7` `rc=0` | **PASS** |
| **C. 本地 Mock/CLI 脚本与真实模块单元测试** | `38` 项 `pg16_backup/restore` Bash CLI 测试 + `9` 项 `pg16_pitr_verify` 护栏与 `check-wal-dir` 测试 + `1` 项真实 `ai/model-gateway` `KeyVault` MultiFernet 历史密钥/轮换/负向测试 | **`48 passed`**, `0 failed`, `0 skipped` | **PASS** |
| **D. Compose 隔离、跨证据一致性与交付脱敏静态门禁** | `6` 项 Compose 安全与端口唯一门禁 + `7` 项 C3-04..C3-07 证据校验与跨阶段一致门禁 + `1` 项 C3-08 五份交付文档存在性/脱敏/校准门禁 | **`14 passed`**, `0 failed`, `0 skipped` | **PASS** |
| **E. 隔离实机 VM 历史验证（不混入本地 Pytest）** | C3-03（备份）+ C3-04（双路径恢复）+ C3-05（3 场景崩溃）+ C3-06（WAL+6 场景 PITR）+ C3-07（M3/M4 5 容器回归） | 5 轮隔离实机全通过，VM `5` 个归档目录 **`61` 文件** 100% 通过 `sha256sum -c` | **PASS** |
| **F. 安全与敏感信息全仓扫描** | 扫描全部分支新增/修改脚本、Compose、JSON 证据、Markdown 文档与 Git 跟踪文件：内网 IP、密码、私钥头、Fernet 密钥、`.dump`/`.tar.gz`/WAL 二进制产物 | `0` 泄露、`0` 备份二进制入库 | **PASS** |

---

## 六、现网零扰动与受保护资产核验（C3-08-01 / C3-08-09）

- **CentOS 宿主机资源状态**：Docker Server `26.1.4`，根分区 `35G`（已用 `24G`，剩余 `9.4G`，使用率 **`72%`** `< 75%` 告警线），容器 `33`（运行 `23`：16 EAOP + 7 非 EAOP），卷 `36`（`3.598GB`），网络 `16`，镜像 `37`（`8.777GB`）。
- **C3 隔离残留清理核验**：`C3_LEFTOVERS = 0 容器 | 0 卷 | 0 网络`（`0|0|0`）。
- **16 个现网 EAOP 容器状态**：全部 `running`，`RestartCount = 0`，`10/10` 带健康检查容器均为 `healthy`，`StartedAt` 纳秒时间戳自上线以来零变更；6 个现网 HTTP 入口（IAM `:8090/health/ready`、M3 `:8095/health/ready`、M4 `:8096/health/ready`、ReconcileX `:8088`、Console `:8092`、IAM Admin `:8091`）全部 **`HTTP 200`**。
- **14 个非 EAOP 容器**（Dify / Weaviate / SearXNG 7 运行 + 7 既有已停）：零触碰。
- **Git 与兄弟工作区隔离**：`main == 4298f60`、`develop == fb57606`、`E:\EAOP-worktree-c2-remediation` (`b271cff`, clean)、`E:\ReconcileX` 原始备份均零修改。

---

## 七、诚实登记的 `NOT TESTED` 清单与剩余生产风险分级

### 7.1 明确 `NOT TESTED` 项目清单

| 编号 | 项目 | 当前状态 | 说明与解锁条件 |
| --- | --- | --- | --- |
| NT-1 | 现网双 PG16 定时逻辑备份与异机归档上线 | **NOT TESTED** | 需批准生产只读定时任务及异机存储目标 |
| NT-2 | 现网双 PG16 开启 `archive_mode=on` 与连续 WAL 归档 | **NOT TESTED** | 需独立维护窗口授权、独立 WAL 盘挂载（或压缩归档+`pg_archivecleanup` 实测） |
| NT-3 | 双 PG16 实例同步时间戳 PITR 联动恢复与跨库对账实测 | **NOT TESTED** | 隔离演练为单实例三库同构，现网为双实例分立 |
| NT-4 | 基于 PITR 时间线切换（Timeline 2）恢复库的 M3/M4 端到端业务回归 | **NOT TESTED** | C3-07 基于 C3-03 物理基础备份恢复库验证，建议在正式开启生产 PITR 前补跑一次 |
| NT-5 | 真实商业付费 LLM 上游（OpenAI/Qwen/DeepSeek/Gemini/Claude）恢复后实调 | **NOT TESTED** | C3-07 严守红线仅使用 `MOCK_PROVIDER` |
| NT-6 | 多 GB 级生产数据量恢复 RTO 压测与异地机房灾备切换 | **NOT TESTED** | 当前现网三库总量 `~31 MB` |
| NT-7 | C4 Prometheus/Alertmanager 真实指标采集与告警触发 | **NOT TESTED** | C3 已定义指标契约，待 C4 可观测性阶段实施 |

### 7.2 剩余风险评级

| 风险项 | 等级 | 影响 | 缓解措施 |
| --- | --- | --- | --- |
| 宿主机根分区 `72%`（剩余 `9.4G`），未挂载独立备份/WAL 盘 | **HIGH** | 若直接开启未压缩 WAL 归档，7 天可撑爆根盘导致 PG16 不可写 | 生产开启 WAL 归档前强制挂载独立数据盘或落地 `zstd/gzip` 压缩 + `pg_archivecleanup`，严格守住 `75%/80%` 门禁 |
| 现网双 PG16 当前 `archive_mode=off` 且无自动定时备份与异地拷贝 | **HIGH** | 仅靠手工快照，无法将生产 RPO 压低至分钟级且不防整机故障 | 集团统一集成后优先在低风险窗口上线每日只读逻辑备份 + 异机加密拷贝，再推进独立 WAL 维护窗口 |
| MultiFernet / ReconcileX 历史加密密钥尚未接入独立 KMS 托管 | **MEDIUM** | 若密钥轮换后误删旧密钥，恢复历史备份将触发 `InvalidToken` (`500`) | 严格执行 `EAOP-PG16-DISASTER-RECOVERY-SOP.md` 密钥托管与恢复前抽样解密门禁 |
| SQLAlchemy 连接池（M3/M4 未显式设定 `pool_size`/`pool_recycle`）与 C1/C2R-08 Redis ACL 双版本并存 | **MEDIUM** | 统一集成若未合并将导致配置漂移或 Wave 4 冲突 | 已在 `EAOP-PG16-MODULE-INTEGRATION-CONTRACT.md` 与 `EAOP-PHASE35-C3-HANDOFF.md` 明确列为统一合入 `develop` 前的必做对齐项 |
