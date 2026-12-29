# EAOP QSR-W5 缺陷闭环与 COR 核销四维状态矩阵

> **更新日期**：2026-12-29  
> **开发分支**：`fix/qsr-w5-infra-c2r-c3-console`（基线 `origin/integration/qsr-phase35@196cc6e`）  
> **代码验证 SHA**：`786b999`  
> **治理规范**：严格按 **代码修复状态 / 测试验证状态 / 集成分支状态 / 现网部署状态** 四维独立管理；所有未获维护窗口授权的现网状态一律保持 `NOT_DEPLOYED`。

---

## 一、W5 负责缺陷四维闭环明细（7 High + 双轨收敛 + W3 运维对接项 + Stage B）

| 缺陷 / 对接项 | 级别 | 代码状态 | 测试与 CI 验证状态 | 集成状态 | 现网状态 | 核心修复摘要 |
|---|---|---|---|---|---|---|
| **`C2R-01`** | **High** | `FIXED` (`786b999`) | `L2_UNIT_AND_CI_PASS`（M3/M4 `test_health_readiness_c2r02.py` + `shared/platform_core` 9/9） | `PENDING_INTEGRATION` | `NOT_DEPLOYED` | `ai/{model-gateway,agent-engine}/app/core/health.py` 委托 `eaop_platform_core.health.evaluate_readiness_checks`，修复 `HEALTH_REQUIRE_REDIS=false` 逻辑并补齐 4 项单测 |
| **`C2R-02`** | **High** | `FIXED` (`786b999`) | `L1_GATE_PASS`（`test_w5_c2r_int01_gates.py`；待 Slot 4 L6 实测） | `PENDING_INTEGRATION` | `NOT_DEPLOYED` | `docker-compose.reconcilex.c2r.yml` `celery-beat` 探针排除 `os.getpid()`/`os.getppid()`、按 NUL 拆分 `argv` 并捕获 `OSError` |
| **`RX-03`（C2R 蓝图侧）** | **High** | `FIXED` (`786b999`) | `L1_GATE_PASS`（`test_w5_c2r_int01_gates.py`；与应用侧 W3 一致） | `PENDING_INTEGRATION` | `NOT_DEPLOYED` | `docker-compose.reconcilex.c2r.yml` 收敛 `--forwarded-allow-ips` 为 `${TRUSTED_PROXY_IPS:-172.16.0.0/12,10.0.0.0/8,127.0.0.1}` |
| **`INT-01`（双轨收敛）** | **High** | `FIXED` (`786b999`) | `L1_GATE_PASS`（`test_w5_c2r_int01_gates.py`） | `PENDING_INTEGRATION` | `NOT_DEPLOYED` | 收敛 C1+C2R 为单一权威 Redis 7 配置（Unix Socket + `resetchannels` + 持久化）、清理 4 个冗余旧文件、`rollback_c2_remediation.sh` `IMAGE_VAR` 11 项白名单 `case` |
| **`C3-01` & `C3-02`** | **High** | `FIXED` (`786b999`) | `L2_BASH_SHIM_PASS`（`tests/scripts/` 71/71；待 `CMR-W5-01` Linux PG16 端到端 & Slot 4 L6） | `PENDING_INTEGRATION` | `NOT_DEPLOYED` | `pg16_restore_verify.sh` 精确匹配 `globals_<inst>.sql`、捕获 `psql` stderr 仅放行 `already exists`、内置表数/无效索引/FORCE RLS/触发器/Alembic SQL 断言、多库恢复强校验 `--source-db` |
| **`C3-03`** | **High** | `FIXED` (`786b999`) | `L2_GATE_PASS`（`test_pg16_c307_m3_m4_regression_gates.py` + `test_pg16_pitr_gates.py`） | `PENDING_INTEGRATION` | `NOT_DEPLOYED` | `pg16_pitr_verify.sh` 改为 `-e PGPASSWORD` 环境继承；`docker-compose.c3-m3-m4-regression.yml` 移除运行态 `MIGRATION_DATABASE_URL`、Redis 改用 C2R 零暴露 Unix Socket 探针 |
| **`C3-04`** | **High** | `FIXED` (`786b999`) | `L2_BASH_SHIM_PASS`（`tests/scripts/` 71/71） | `PENDING_INTEGRATION` | `NOT_DEPLOYED` | `pg16_backup.sh` 增加 `age`/`gpg` 静态加密（生产默认开启）、先 `stat` 后创建、失败目录回收、`realpath -m`、`manifest.json` 密钥托管元数据；PITR `archive_command` 补 `sync` (`fsync`) |
| **`CON-01`（收尾）+ Stage B** | **High / Med** | `FIXED` (`786b999`) | `L2_VITEST_BUILD_AND_L6_NGINX_CI_PASS`（Vitest 24/24 + Vite Build + CI Docker `nginx -t`/403/SSE） | `PENDING_INTEGRATION` | `NOT_DEPLOYED` | `apps/eaop-console/nginx.conf` 统一正则封堵无尾斜杠绕过、抽离 `security_headers.conf` 含基础 CSP 并在子块复用；修复 `EChartBox.vue` `isUnmounted`/`pendingSetOption`/`option=null` |
| **W3 运维对接项** | **High** | `FIXED` (`786b999`) | `L1_GATE_PASS`（`test_w5_c2r_int01_gates.py`；待 Slot 4 L6 镜像实测） | `PENDING_INTEGRATION` | `NOT_DEPLOYED` | `Dockerfile.hybrid` 与 `build_release_reconcilex.sh` 打包 `shared/platform_core` & `shared/iam_sdk` 至 `/app/vendor/*`；`reconcilex.prod.env.example` 登记 W3 生产配置与 SFTP 指纹清单 |
| **`CMR-W5-01`** | **CI 治理** | `SUBMITTED` | 随交接单提报总控落位 `.github/workflows/ci-pg16-dr-scripts.yml` | `PENDING_COORDINATOR` | `N/A` | 严格遵守不修改 `.github/workflows/` 红线，在 `EAOP-QSR-W5-INTEGRATION-HANDOFF.md` 提供完整可直接落位的工作流定义 |

---

## 二、历史验收偏差（`COR-02` ~ `COR-07`）核销状态台账

> 严格保留历史验收文档与 `docs/audit/EAOP-ACCEPTANCE-EVIDENCE-CORRECTION.md` 原始记录，仅通过本新证据台账逐项核销；`COR-01` 归属 W4（`M4-05`）。

| 编号 | 对应缺陷 | 代码整改状态 | 已签发新证据层级 | 核销结论与剩余 L6 实测说明 |
|---|---|---|---|---|
| **`COR-02`** | `C2R-01` | `FIXED` (`786b999`) | **L2 + 远端 CI L4/L5**（M3/M4 `test_health_readiness_c2r02.py` + `shared/platform_core` 9/9） | **已核销（CLOSED_IN_W5）** |
| **`COR-03`** | `C2R-02` | `FIXED` (`786b999`) | **L1/L2 门禁通过**（本机无 Docker Daemon，待 CentOS VM Slot 4 执行「杀 beat 进程 → 容器转 `unhealthy`」L6 实测） | **代码与门禁已闭环；待 Slot 4 L6 补签实测日志** |
| **`COR-04`** | `RX-03`（C2R） | `FIXED` (`786b999`) | **L1/L2 门禁通过**（与 W3 应用侧 L2/L3 限流验证对齐；待 Slot 4 L6 复验） | **代码与门禁已闭环；待 Slot 4 L6 补签实测日志** |
| **`COR-05`** | `C3-01` & `C3-02` | `FIXED` (`786b999`) | **L2 Bash 真实脚本执行通过**（`tests/scripts/` 71/71，含双实例 `globals_<inst>.sql`、stderr 过滤与内置 SQL 断言；待 `CMR-W5-01` / Slot 4 真实 PG16 L6 实测） | **代码与 Bash 自动化套件已闭环；待 Linux PG16 L6 补签实测日志** |
| **`COR-06`** | `C3-04` | `FIXED` (`786b999`) | **L2 Bash 真实脚本执行通过**（`age`/`gpg` 加密、明文零残留、先 `stat` 后建、失败目录回收、`manifest.json` 密钥托管元数据、PITR `sync`） | **代码与 Bash 自动化套件已闭环；待 Linux PG16 L6 补签实测日志** |
| **`COR-07`** | `C3-03` | `FIXED` (`786b999`) | **L2 静态与 Compose 门禁通过**（零 `MIGRATION_DATABASE_URL`、零 `--requirepass`、零 `redis-cli -a`、`-e PGPASSWORD` 环境继承；待 Slot 4 `docker inspect` + `ps` L6 审计） | **代码与门禁已闭环；待 Slot 4 L6 补签实测日志** |

> **诚实声明**：本 Windows 开发机未安装本地 Docker Daemon，且未在未确认 W4 释放 Slot 4 前擅自登录 CentOS 虚拟机；因此所有需要宿主机 Docker 容器实测的 L6 项（`COR-03`~`COR-07` 的容器实测）均严格标注实际已达成的证据层级（L1/L2 或 GitHub Actions Linux CI L6），绝不将 L2 冒充为 CentOS L6 PASS。
