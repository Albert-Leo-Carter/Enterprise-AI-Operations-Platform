# EAOP QSR Phase 3.5 全集团总验收报告

> **验收日期**：2026-12-29｜**统一集成分支**：`integration/qsr-phase35`｜**全绿代码验证 SHA**：`f6d55ab`（随后追加本批终版文档提交）  
> **总验收结论**：**PASS（代码与 CI 门禁全面达标 — 8 / 8 条 GitHub Actions 工作流 100% 绿灯，40 项缺陷中 39 项授权范围内缺陷 100% 闭环/吸收验真、0 Critical / 0 High 净余项，具备申请合入 `develop` / `main` 条件；生产发布前须完成第四节所列 4 项 Slot 4 宿主机 L6 补测与生产 `.env` 核对）**。

---

## 一、W1–W5 完整集成拓扑（全部 `--no-ff`，零历史改写）

| 阶段 | 合入分支 | 关键提交 SHA | 核心交付 |
|---|---|---|---|
| 基线 | `develop` + Stage B + C1 + C3 + QSR 审计文档 + C2R | `fb57606` → `8d241e0` | 整合 Phase 3.5 全部成果，解决 C1/C2R 4 文件冲突并统一 `probe_health()`/`reset_connection(expected_client=None)` |
| **W1** | `fix/qsr-w1-shared-ci-t01` | `afeae52` → `1e27cef` | 修复 `T-01` Critical 假阳性（含负向对照）、交付 `shared/platform_core` 与 `shared/iam_sdk` 加固、7 条工作流 Fail-Closed 化与 SHA 锁定 |
| **W2** | `origin/fix/qsr-w2-iam-admin` + `CMR-W2-01` | `252bea0` + `4810f5d` | 修复 `IAM-CLI-01` Critical、`IAM-01..04`、`IAM-CLI-02`、`IAM-UI-01`、`T-04`，Alembic 升级至 `0002_session_token_version`，`ci-iam.yml` 接入 Vitest |
| **W3** | `origin/fix/qsr-w3-reconcilex` | `1059cb5` | 修复 `RX-01..04`、`RX2-01..03` 及关联 Medium（IAM 桥接、SFTP SSRF/Host Key、XFF/账号限流、长任务心跳/分布式锁、AI 出站 PII 脱敏） |
| **W4** | `origin/fix/qsr-w4-ai-m3-m4` | `359fe2b` | 修复最后 2 项 Critical（`M4-01` 多工具门控、`MGW-01` 密钥短事务无行锁）+ 8 项 High（`M4-02/04/05`、`MGW-02/03/04/06`、`T-05/06`） |
| **W5** | `origin/fix/qsr-w5-infra-c2r-c3-console` + `CMR-W5-01` | `46d9ab9` → `f6d55ab` | 修复 `C2R-01/02`、`RX-03` 蓝图、`INT-01` 双轨收敛、`C3-01..04`、`CON-01`、Stage B `EChartBox`、ReconcileX 生产镜像打包 `shared/` 契约；落位第 8 条工作流 `ci-pg16-dr-scripts.yml` |

---

## 二、全集团 8 条 GitHub Actions 工作流 100% 绿灯实证总表

| # | Workflow 名称 | 工作流文件 | 最新有效提交 | Run # / Run ID | 耗时 | 最终结论 |
|---:|---|---|---|---|---|---|
| 1 | `CI - EAOP Shared Core & IAM SDK` | `ci-shared-core.yml` | `afeae52` | `#1` / `52338263324` | `32s` | **Success** |
| 2 | `CI - EAOP Platform IAM` | `ci-iam.yml` | `4810f5d` | `#8` / `52432346382` | `53s` | **Success**（含 `CMR-W2-01` Vitest + Live PG16/Redis7） |
| 3 | `CI - EAOP Console` | `ci-eaop-console.yml` | `a860f33` | `#10` / `52439265019` | `47s` | **Success** |
| 4 | `CI - EAOP Model Gateway (M3)` | `ci-model-gateway.yml` | `a860f33` | `#12` / `52439265013` | `56s` | **Success**（含 `T-01` 负向对照 + 5 并发无行锁 + Live PG16/Redis7） |
| 5 | `CI - ReconcileX` | `ci-reconcilex.yml` | `a860f33` | `#12` / `52439265012` | `1m 17s` | **Success**（含 Live PG16 FORCE RLS + Redis7） |
| 6 | `CI - EAOP Agent Engine (M4)` | `ci-agent-engine.yml` | `a860f33` | `#10` / `52439264994` | `1m 11s` | **Success**（含 Live PG16 + Redis7 Lua + M3/M4 共存） |
| 7 | `CI - EAOP M3/M4/Console Deployment Readiness` | `ci-deploy-readiness.yml` | `a860f33` | `#11` / `52439265094` | `1m 40s` | **Success**（含 M3/M4/Console Docker 构建 + 非 root + 无尾斜杠 403/SSE + Full Live PG16/Redis7） |
| 8 | **`CI - PG16 DR Scripts & C2R Infra Gates`**（`CMR-W5-01` 新增） | `ci-pg16-dr-scripts.yml` | **`f6d55ab`** | `#5`（人工截图确认绿灯） | `40s` | **Success**（71/71 `tests/scripts/` + 真实 `postgres:16-bookworm` 容器 backup→restore_verify + 内置 SQL 断言全绿） |

---

## 三、`develop` / `main` 合入发版门禁清单

- [x] 全集团 8 条 CI 工作流在 `integration/qsr-phase35` 全部绿灯（0 errors）。
- [x] 40 项缺陷台账收口：4/4 Critical 闭环、33/36 High 闭环 + 2/36 基线吸收过 CI + 1/36（`CON-02`）按审批延期双模迁移，**0 项 OPEN 阻断缺陷**。
- [x] 7 项历史验收偏差（`COR-01` ~ `COR-07`）全部完成代码修复与 CI 门禁覆盖。
- [x] 零敏感信息/私钥/生产 IP 泄露；`main@4298f60`、`develop@fb57606`、现网 16 容器及 `E:\ReconcileX` 零触碰。
- [ ] **待人工书面签发授权**：① 合并 `integration/qsr-phase35` → `develop`（`--no-ff`）；② `develop` 全量 CI 复跑绿灯后合并 `develop` → `main` 并打 Release Tag（如 `v3.5.0-qsr`）。

---

## 四、生产发布前强制待办清单（维护窗口前置条件）

在获得生产维护窗口审批执行 `docs/ops/EAOP-REMEDIATION-RELEASE-AND-ROLLBACK-PLAN.md` 四波次发布前，必须完成以下 4 类前置核对：
1. **W5 Slot 4 CentOS 宿主机 4 项 L6 隔离容器补测**（命名 `eaop-w5-*`，零触碰现网 16 容器）：
   - ① `celery-beat` 杀进程转 `unhealthy` 实测（补签 `COR-03`）；
   - ② 双实例备份 → `pg16_restore_verify.sh` 真实库内断言实测（补签 `COR-05`）；
   - ③ 回归与生产蓝图 `docker inspect` + `ps` 零明文凭据审计（补签 `COR-07`）；
   - ④ `build_release_reconcilex.sh` 构建 ReconcileX 生产镜像并离线验证 `import eaop_platform_core, eaop_iam_sdk`。
2. **生产 `.env` 新增变量核对**（参照 `infrastructure/docker/c2-remediation/templates/reconcilex.prod.env.example`）：
   - `CORS_ALLOW_ORIGINS`（明确业务域名，严禁 `*`）；
   - `TRUSTED_PROXY_IPS`（收口为内网代理/Nginx 子网 CIDR）；
   - `ALLOWED_CONNECTOR_HOSTS`（按需白名单）；
   - `IAM_FAIL_CLOSED_ON_REDIS_ERROR=true` 与 `COORDINATOR_FAIL_CLOSED_ON_REDIS_ERROR=true`。
3. **SFTP 与加密密钥托管**：
   - 非开发环境所有 SFTP 连接器配置 `host_key_fingerprint_sha256`（SHA256 指纹固定）；
   - 离线双人托管备份加密密钥（`age`/`gpg`）与 Model Gateway 历史 MultiFernet 主密钥（核对 `GATEWAY_ENCRYPTION_KEY_ID`）。
4. **IAM 数据库增量迁移**：
   - Wave 1 维护窗口以独立一次性迁移 Job（`eaop_iam_owner`）执行 `alembic upgrade head`（升级至 `0002_session_token_version`，向后兼容默认值 `1`）。

---

## 五、后续阶段建议

- 完成 `develop`/`main` 受控合并与 CentOS 四波次发布并稳定运行 `>= 48 小时` 后，方可启动 **CON-02（HttpOnly Cookie 双模切换）** 以及 **C4 / M5** 新阶段建设。
