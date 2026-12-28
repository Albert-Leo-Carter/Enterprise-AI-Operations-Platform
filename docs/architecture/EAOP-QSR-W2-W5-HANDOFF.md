# EAOP QSR W2–W5 后续并行开发标准交接书（W1-08）

> **编制日期**：2026-12-29｜**统一固定集成基线分支**：`integration/qsr-phase35`（具体基线 SHA 见 `EAOP-QSR-W1-ACCEPTANCE.md`）  
> **强约束**：W2–W5 均须待人工审批后方可启动；**严禁从过时的 `main` 分支拉取任何修复分支**；`shared/` 与 `.github/workflows/` 由 **W1 唯一负责**，W2–W5 禁止擅自修改。

---

## 一、第一批并行窗口（建议 W2 与 W3 并行启动）

### 窗口 W2：IAM & IAM Admin 安全整改
- **专属分支**：`fix/qsr-w2-iam-and-admin`（基于 `integration/qsr-phase35` 创建）
- **专属工作区**：经审批后复用独立 Worktree（或 `E:\EAOP-worktree-qsr-w2`，创建前确认 `E:\` 剩余 `>= 15 GB`）
- **负责缺陷编号（1 Critical + 6 High）**：`IAM-CLI-01`（Critical）、`IAM-01`、`IAM-02`、`IAM-03`、`IAM-04`、`IAM-CLI-02`、`IAM-UI-01`、`T-04`（顺带可修 `IAM-CLI-03/04`、`IAM-UI-02/03`）
- **允许修改目录**：`platform/iam/`、`apps/iam-admin/`
- **禁止修改目录**：`shared/`、`.github/workflows/`、`apps/reconcilex/`、`ai/`、`infrastructure/`、`apps/eaop-console/`
- **公共契约接入**：`sync_reconcilex.py` 使用 `eaop_platform_core.rls.apply_sync_rls_context` 按租户独立事务同步；不切换 `CON-02` Cookie 认证（仅预留后端兼容设计）。
- **数据库与 Redis 契约**：新增 `IAMRefreshSession.token_version` Alembic 迁移（单 head、向后兼容）；刷新与人事审批使用 PG `.with_for_update()`；不修改现网库。
- **验收门槛**：L4 真实 PG16（`NOBYPASSRLS`）运行 `sync_reconcilex.py` 与全表 RLS + 跨租户 Refresh 401；L5 真实 `redis_store` 吊销实测；`apps/iam-admin` Vitest 覆盖 `UsersView` 元数据保真 + TypeScript + Vite 构建全绿。
- **Git 合并方式**：验收通过后 `--no-ff` 合并入 `integration/qsr-phase35`。

### 窗口 W3：ReconcileX 业务安全与后台任务整改
- **专属分支**：`fix/qsr-w3-reconcilex`（基于 `integration/qsr-phase35` 创建）
- **专属工作区**：待 C2R Worktree 确认释放后复用 `E:\EAOP-worktree-c2-remediation`（或独立轻量 Worktree）
- **负责缺陷编号（7 High）**：`RX-01`、`RX-02`、`RX-03`（`apps/reconcilex` 侧）、`RX-04`、`RX2-01`、`RX2-02`、`RX2-03`（顺带可修 `RX-05/06/07`、`RX2-04/05/06`）
- **允许修改目录**：`apps/reconcilex/`
- **禁止修改目录**：`shared/`、`.github/workflows/`、`platform/iam/`、`ai/`、`infrastructure/`、`apps/eaop-console/`、`apps/iam-admin/`
- **公共契约接入**：SFTP/HTTP 连接器接入 `eaop_platform_core.ssrf`；`OpenAICompatibleProvider.diagnose()` 强制调用 `eaop_platform_core.redaction.mask_pii_dict`（**严禁使用真实客户数据测试**）。
- **数据库与 Redis 契约**：Celery 长任务分块刷新 `TaskCheckpoint.last_heartbeat_at`，看门狗重置前校验 Redis 锁存活；`reverify_batch_resolution_sync` 与 `run_cluster_ai_sync` 补分布式锁 + `FOR UPDATE`。
- **验收门槛**：`ci-reconcilex.yml` 全绿（含新增 `reconcilex-live-pg16-redis7` Fail-Closed Job 零跳过）；新增 IAM `/auth/me`、`/auth/login` 恒定时间、SFTP Host Key 时序、PII 脱敏拦截、长任务心跳与并发锁单测。
- **Git 合并方式**：验收通过后 `--no-ff` 合并入 `integration/qsr-phase35`。

---

## 二、第二批并行窗口（建议 W2/W3 完成后复用 Worktree 并行启动 W4 与 W5）

### 窗口 W4：Model Gateway (M3) & Agent Engine (M4) 安全与并发整改
- **专属分支**：`fix/qsr-w4-ai-m3-m4`（基于合并 W2/W3 后的 `integration/qsr-phase35` 创建）
- **负责缺陷编号（2 Critical + 8 High）**：`M4-01`（Critical）、`MGW-01`（Critical）、`M4-02`、`M4-04`、`M4-05`、`T-05`、`MGW-02`、`MGW-03`、`MGW-04`、`MGW-06`、`T-06`（**禁止重复修 `M4-03` 与 `MGW-05`**）
- **允许修改目录**：`ai/model-gateway/`、`ai/agent-engine/`
- **禁止修改目录**：`shared/`、`.github/workflows/`、`platform/`、`apps/`、`infrastructure/`
- **公共契约接入**：SSRF 委托 `eaop_platform_core.ssrf`；保留 W1 已统一的 `probe_health()`/`check_health()`/`reset_connection(expected_client=None)` 契约。
- **验收门槛**：真实 PG16 5 并发慢请求无行锁阻塞测试（`MGW-01`）；多工具混合门控 4 组阻断测试（`M4-01`）；HITL 防提权与查库校验；Redis 7 原子 Lua 限流与 `FAIL_CLOSED` 503 测试；`T-01` 负向对照持续全绿。

### 窗口 W5：C2R Docker、C3 PG16 与 EAOP Console 整改
- **专属分支**：`fix/qsr-w5-infra-c2r-c3-console`（基于 `integration/qsr-phase35` 创建）
- **负责缺陷编号（7 High + 双轨收敛 + 7 项 COR 核销）**：`C2R-01`、`C2R-02`、`RX-03`（C2R 蓝图侧）、`C3-01`、`C3-02`、`C3-03`、`C3-04`、`CON-01`（Nginx 尾斜杠与 `add_header`）、Stage B `EChartBox.vue` 卸载竞态与丢帧，以及双套 Redis/Compose 模板收敛。
- **允许修改目录**：`infrastructure/`、`tests/scripts/`、`apps/eaop-console/`、`ai/{model-gateway,agent-engine}/app/core/health.py`（仅接入 `eaop_platform_core.health`）
- **禁止修改目录**：`shared/`、`.github/workflows/`、`platform/`、`apps/reconcilex/`、`apps/iam-admin/`、`ai/*/app/{services,runtime,routing}/`
- **验收门槛**：L6 真实容器验证 `celery-beat` 杀进程转 `unhealthy`；双实例备份→`pg16_restore_verify.sh` 真实库内断言；`docker inspect`/`ps` 零明文凭据；Console `nginx -t` + 403/CSP + Vitest/Build 全绿；逐项签发 `COR-01` ~ `COR-07` 核销证据。

---

## 三、跨模块依赖与虚拟机隔离测试资源串行排期

1. **跨模块依赖**：W2/W3/W4 均依赖 W1 已合入的 `shared/platform_core` 与 `shared/iam_sdk`；若实施中需新增公共函数或修改 `.github/workflows/`，须统一提交至 **W1** 处理，禁止各业务窗口私自修改。
2. **CentOS 虚拟机隔离测试排期（严格串行，严禁端口与容器冲突）**：
   `Slot 1: W2 (IAM + Sync CLI PG16)` → `Slot 2: W3 (ReconcileX + Celery + PG16/Redis7)` → `Slot 3: W4 (M3 + M4 并发行锁与 Lua 租约)` → `Slot 4: W5 (C2R 16 容器探针 + C3 备份恢复/PITR)` → `Slot 5: 统一集成全量 L4~L7 回归`。
