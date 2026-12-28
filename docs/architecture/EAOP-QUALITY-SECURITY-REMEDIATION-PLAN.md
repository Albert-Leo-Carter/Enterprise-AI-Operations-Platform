# EAOP 集团级质量与安全整改架构及实施计划（QSR-03 / QSR-04 / QSR-07）

> **专项编号**：EAOP Quality & Security Remediation (QSR)｜**编制日期**：2026-12-29  
> **前置基线**：本计划严格基于跨分支复核结论（净待修复 **38 项**：4 Critical + 34 High；另 2 项 `M4-03`、`MGW-05` 已由未合并分支修复，禁止重复开发）。  
> **本阶段授权**：仅规划设计，**暂不执行业务代码修改、分支合并或生产部署**，待人工审批后启动实施。

---

## 一、QSR-03：全部 4 项 P0 Critical 缺陷专项架构设计

### 1.1 `IAM-CLI-01`：ReconcileX → IAM 租户同步静默失败（PG16 FORCE RLS）
- **问题根因**：`platform/iam/app/cli/sync_reconcilex.py:88-103` 在读取 ReconcileX `users`/`user_roles` 时未设置 `app.current_tenant_id`，在 PG16 `FORCE RLS` + 非特权角色下静默返回 0 行并产出空租户。
- **架构整改设计**：
  1. **租户级显式事务隔离**：废弃跨租户 `WHERE tenant_id IN (...)` 批量读取；改为按解析出的 `tenant_id` 列表逐租户开启独立只读事务 `with rx_engine.begin() as rx_tx:`，首句强制执行 `SELECT set_config('app.current_tenant_id', :tid, true)`（事务级 `is_local=true`），再查询该租户的 `users` 与 `user_roles`。
  2. **严格不变量保护**：
     - 严禁使用 `SUPERUSER` / `BYPASSRLS` 角色连接，严禁关闭或绕过 `FORCE RLS`。
     - 严禁按邮箱跨租户合并账号：保持 `user.id`（UUIDv7）与 `home_tenant_id` 精确映射，遇同邮箱跨租户冲突直接抛错中止。
     - 完整保留原 Argon2id `password_hash`（校验前缀 `$argon2id$`），绝不重置或降级。
  3. **Fail-Closed 完整性校验**：同步前校验目标租户在源库存在且 `status == 'ACTIVE'`；若某租户读取 `users` 数为 0，默认拒绝创建空租户并退出非零（仅显式传 `--allow-empty-tenant` 时允许）；任何 SQL/RLS/校验异常立即回滚该租户并终止退出非零。
  4. **同步闭环加固（联动 `IAM-CLI-02/03`）**：改为 `--reconcilex-db-url-env` 读取环境变量；角色写入复用领域层 `_validate_and_prepare_role_bindings`（强制 SoD 与 `is_human_assignable`）；重跑同步停用状态并递增 `token_version`、失效缓存、写审计日志。
  5. **真实 PG16 回归门槛**：在 `ci-iam.yml` 中使用非特权角色 `reconcilex_app`（`NOBYPASSRLS`）+ 真实 PG16 运行 `sync_reconcilex.py`，断言：仅目标租户用户被同步、非目标租户 0 泄露、重跑停用生效、撤销 RLS 上下文时明确失败。

### 1.2 `T-01`：Model Gateway PG16 FORCE RLS 安全测试假阳性
- **问题根因**：`ai/model-gateway/tests/test_iam_security_rls.py:276-308` 在同一 `engine.begin()` 中 `INSERT` 后触发 `UPDATE` 报错但未用 `begin_nested()` SAVEPOINT，导致整笔事务被 PG16 回滚，后续 Tenant B 查得 0 行恒为真。
- **架构整改设计**：
  1. **事务与 SAVEPOINT 规范**：
     - 事务 1（Tenant A 会话）：`set_config('app.current_tenant_id', tid_a, true)` → `INSERT` 测试记录 → 在 `async with conn.begin_nested():` 中执行 `UPDATE` 断言抛出触发器/权限异常 → 在第二个 `async with conn.begin_nested():` 中执行 `DELETE` 断言被阻断 → **正常提交事务 1**。
     - 事务 2（正向存在性断言，独立 Tenant A 会话）：绑定 `tid_a`，断言 `SELECT count(*) == 1`，铁证记录已真实落库未被回滚。
     - 事务 3（跨租户隔离断言，独立 Tenant B 会话）：绑定 `tid_b`，断言 `SELECT count(*) == 0`，且 `UPDATE`/`DELETE` 影响行数为 0。
     - 事务 4（无上下文 Fail-Closed 断言）：不设置 `app.current_tenant_id`，断言 `SELECT count(*) == 0`。
  2. **负向对照验证（防测试本身失效）**：在同一测试套件中，使用 `eaop_ai_owner` / 控制连接查询确认该 `id` 在物理表中确有 1 行（证明 Tenant B 的 0 行确由 `FORCE RLS` 而非数据不存在造成）；额外提供可切换的破坏性自检用例（在临时测试表验证关闭 RLS 时隔离断言必失败）。
  3. **全表与四类操作覆盖**：覆盖全部 8 张 M3 租户表及 `ai_key_access_audits` Append-Only 触发器，逐一验证 `INSERT`/`SELECT`/`UPDATE`/`DELETE` 四类权限；同时移除 CI 手工 `GRANT DELETE ON ALL TABLES`，改由迁移脚本授最小权限。
  4. **硬性禁令**：严禁用 SQLite 测试结果替代或证明 PG16 RLS 生效；CI 中 `EAOP_REQUIRE_LIVE_PG16=1` Fail-Closed，禁止静默跳过。

### 1.3 `M4-01`：Agent Engine 多工具并行调用绕过 5 层门控与 HITL 审批
- **问题根因**：`langgraph_engine.py:448-580` 的 `_node_tool_policy_gate` 仅检查 `pending[0]`，而 `_node_execute_tools` 循环执行全部 `pending` 且 `execute_authorized_tool` 不复验权限/白名单/启用态。
- **架构整改设计**：
  1. **全量逐项门控**：`_node_tool_policy_gate` 必须循环遍历 `pending` 中每一项 `tc`，逐个执行 `check_policy_and_authorize`（校验 `enabled`、Agent 白名单、用户 IAM 权限、总部只读态、JSON Schema、SSRF）；任意一项被拒则整批拒绝并置 `FAILED`（零部分执行）。
  2. **多工具 HITL 审批绑定**：若批次中存在 `>= 1` 个需审批工具，按 `tool_call_id + tool_name + canonical_args_sha256` 逐项校验/生成 `AgentApproval`；仅当批次内所有高风险调用均持有状态为 `APPROVED` 且 `run_id`/`tool_name`/参数哈希精确匹配的审批记录时，方允许路由至 `execute_tools`。
  3. **执行层纵深防御**：在 `execute_authorized_tool` 入口强制二次校验 `tool.enabled`、`agent_tool_allowlist`、`identity.permissions` 及高风险工具的数据库审批记录，杜绝任何图路由绕过。
  4. **回归验证**：扩展 Mock Gateway 支持多 `[CALL_TOOL:...]` 响应，新增 4 组测试（低风险+未授权、低风险+高风险未审批、低风险+已禁用、双高风险仅批其一），全部必须拦截。

### 1.4 `MGW-01`：Model Gateway 密钥解密未提交导致外部 LLM/SSE 全程持有 PG 行锁
- **问题根因**：`registry_service.py:258-271` 修改 `key_row.last_used_at` 并写 `AIKeyAccessAudit` 后仅 `flush()`，在外部 HTTP/SSE 调用结束后才 `commit()`，长期持有 PG 行级排他锁与连接池槽位。
- **架构整改设计**：
  1. **短事务解耦（核心）**：路由选择、配额预检、密钥解密与 `AIKeyAccessAudit` 写入在**独立短事务**中完成并立即 `await session.commit()` 释放连接与行锁；`last_used_at` 采用节流更新（如仅当距上次更新 `> 60s` 时以独立原子 `UPDATE` 更新，避免热点行锁竞争）。
  2. **零连接持有 I/O 原则**：`adapter.chat()`、`adapter.stream_chat()`、`adapter.rerank()`、`adapter.embed()` 执行期间不持有任何 `AsyncSession`；调用完成后（SSE 在 `asyncio.shield` 的 `finally` 中）开启新的短事务写入 `AIModelCallLog` 并提交。
  3. **回归验证**：真实 PG16 下启动 5 个并发慢响应（模拟 2s 延迟）请求访问同一 Provider，断言总墙钟时间 `< 4.0s`（证明无串行行锁阻塞），且在外部调用进行中查询 `pg_locks` 确认该密钥行无排他锁。

---

## 二、QSR-04：34 项待修复 High 缺陷五大专项整改设计

### 专项 A：IAM 身份与权限安全（`IAM-01`~`04`、`IAM-CLI-02`、`IAM-UI-01`、`CON-02` 协同）
- **UI 元数据保真（`IAM-UI-01`）**：改造 `apps/iam-admin/src/views/UsersView.vue`，角色分配弹窗改为按 `role_bindings` 行列表编辑，完整回显并提交每条绑定的 `org_unit_id`、`data_scope`、`expires_at`；未编辑项原样保留，禁止拉平或清空。
- **后端最小权限与防提权（`IAM-02`、`IAM-03`）**：`_validate_and_prepare_role_bindings` 校验操作者必须持有目标角色全部管理权限（超集检查）且禁止自提权；`review_personnel_change_request` 禁止人事单授予 `PLATFORM_SUPER_ADMIN`/`GROUP_ADMIN`/`TENANT_ADMIN`；`check_internal_authz` 按「实际授予 `payload.permission` 的角色绑定」收敛 `role_scopes` 再做组织树评估。
- **令牌生命周期与并发闭环（`IAM-01`、`IAM-04`、`CON-02`）**：`IAMRefreshSession` 新增 `token_version` 列（Alembic 迁移），刷新时强校验 `sess.token_version == user.token_version`；刷新与人事审批均加 `.with_for_update()` 行锁；协同三套前端将 Refresh Token 迁至 `HttpOnly; Secure; SameSite=Strict` Cookie，Access 仅放内存。
- **同步与缓存一致性**：`sync_reconcilex.py` 复用领域校验并在停用时递增 `token_version`；IAM 后端改用 `redis.asyncio` 并在 Redis 不可用时回源 DB 校验活跃会话；`iam-admin` 增加 Vitest 单测门禁。

### 专项 B：ReconcileX 业务安全与后台任务（`RX-01`~`04`、`RX2-01`~`03`）
- **IAM 双模桥接与认证闭环（`RX-01`、`RX-04`）**：仅当本地用户 `iam_user_id is None` 时允许按邮箱绑定，禁止覆写已有绑定或自动复活禁用账号；使用 `INSERT ... ON CONFLICT` 保证 JIT 幂等；`resolve_iam_tenant_context` 强制校验 `is_token_revoked(claims.jti)`；启动与运行期白名单强校验 `AUTH_MODE in {"local","hybrid","iam"}`（fail-closed）；`GET /auth/me` 优先返回 `ctx` 权限；`verify_password` 捕获全部 Argon2 异常并恒定时间返回 `False`，`iam` 模式关闭 `/auth/login`。
- **外部连接器与代理安全（`RX-02`、`RX-03`）**：SFTP 接入统一 `eaop_platform_core.ssrf`（DNS 解析校验），将 `ParamikoSftpTransport` 改为先 `start_client()` 完成 Host Key 指纹比对再 `auth_publickey`/`auth_password`；Nginx 改为 `X-Forwarded-For $remote_addr`（或受控 `set_real_ip_from`），Uvicorn `--forwarded-allow-ips` 收紧为内网代理子网，登录限流增加无 IP 维度上限。
- **Celery 长任务心跳与并发锁（`RX2-01`、`RX2-02`）**：在 `run_batch_standardization_sync`（按 chunk）和 `_execute_reconciliation_job_locked`（按阶段）周期刷新 `TaskCheckpoint.last_heartbeat_at`；看门狗重置前须检查对应 Redis 分布式锁是否仍存活（**严禁单靠调大 `stale_seconds` 掩盖缺失心跳**）；`reverify_batch_resolution_sync` 与 `run_cluster_ai_sync` 补齐 `acquire_distributed_lock` + `with_for_update()`；4 个 Beat 多租户循环补单租户 `try/except`。
- **AI 数据脱敏红线（`RX2-03`）**：`OpenAICompatibleProvider.diagnose()` 在 `json.dumps(context)` 前强制经过 `eaop_platform_core.redaction.mask_pii_dict`，覆盖中文字段与卡号/证件号/手机号正则；测试仅允许使用合成脱敏样例，严禁提交真实客户数据。

### 专项 C：Model Gateway 安全与可靠性（`MGW-02`~`06`）
- **SSRF 防护（`MGW-02`）**：接入统一 `eaop_platform_core.ssrf`（去尾随点、禁 `localhost`/非标准 IP、`getaddrinfo` 全记录校验 + 连接期 IP 固定），`httpx.AsyncClient` 强制 `trust_env=False`、`follow_redirects=False`。
- **Redis 原子限流与配额完整性（`MGW-03`、`MGW-04`）**：将多作用域 RPM/TPM/并发检查与写入封装为两阶段单段 Lua 脚本（全检通过后再全写），`release` 用原子 Lua 保证下限为 0，并发 TTL 动态覆盖最大读超时；为 `invoke_rerank` 补齐预算、限流、超时、失败日志与指标；将模型级配额与币种预算检查下沉至 `execute_with_failover` 候选切换点并按实际 `chosen` 核销；入口强制校验 `AITenantQuota.max_request_bytes`。
- **多厂商计费与 SSE 生命周期（`MGW-06`、`MGW-07`）**：`ClaudeAdapter` 将 `input_tokens` 归一化为总输入（含缓存）或拆分独立未缓存字段；非 OpenAI 适配器无上游 usage 时不发伪 0 以便触发估算兜底；SSE 路由/配额预检提前至 `StreamingResponse` 之前，`finally` 使用 `asyncio.shield` + 独立短事务完成账单落库与并发释放。
- **说明**：`MGW-05` 已在 `develop` + `C2R` 修复，禁止重复开发。

### 专项 D：Agent Engine 安全与可靠性（`M4-02`、`M4-04`、`M4-05`）
- **工具 SSRF 与凭证防泄漏（`M4-02`）**：接入统一 `eaop_platform_core.ssrf`；`INTERNAL_REST` 仅当目标主机命中 `ALLOWED_INTERNAL_TOOL_HOSTS` 显式白名单时才允许透传用户 Bearer JWT，其他外部/非白名单端点严禁发送 `Authorization`。
- **HITL 审批防提权与 SoD 闭环（`M4-04`）**：`_node_tool_policy_gate` 查库强校验 `approved_approval_id`（`status == 'APPROVED'`、`run_id`、`tool_name`、参数哈希一致，且 `reviewed_by != requested_by`）；`auto_resume` 严格使用**发起人身份与权限交集**续跑，严禁继承审批人更高权限；对存在 `PENDING` 审批的 `WAITING` 任务禁止无审批单手动 `/resume`。
- **分布式租约、Fencing 与幂等（`M4-05`）**：在合并 C1/C2R 后，新增 `COORDINATOR_FAIL_CLOSED_ON_REDIS_ERROR=True`（配置了 `REDIS_URL` 时默认开启，故障返 503 杜绝脑裂）；心跳续期同步更新 DB `agent_runs.lease_expires_at`，心跳失败立即中止执行；终态写库改为条件 `UPDATE agent_runs SET ... WHERE id=:id AND fencing_token=:expected`；`create_run` 捕获 `IntegrityError` 回查已有 Run 保证幂等。
- **说明**：`M4-03` 已在 `develop` 修复，禁止重复开发。

### 专项 E：测试、CI/CD 与 Phase 3.5 基础设施整改（`CI-01`、`T-02`~`06`、`CON-01/02`、`INT-01`、`C2R-01/02`、`C3-01`~`04`）
- **测试与 CI 治理**：完整执行 `docs/audit/EAOP-TEST-AND-CI-INTEGRITY-REPORT.md` 第三节方案（Fail-Closed 禁跳过、ReconcileX 接入 PG16+Redis7、`permissions`/`pull_request.paths`/SHA 锁定、撤销过宽 `GRANT DELETE`）。
- **C1 + C2R 集成与缺陷修复**：统一 `reset_connection(expected_client=None)` + `probe_health()`/`check_health()` 双契约；收敛单一权威 Redis 模板并删除冗余旧脚本；修 `health.py` `HEALTH_REQUIRE_REDIS=false`（`C2R-01`）、修 `celery-beat` `/proc` 探针排除自身/父 PID（`C2R-02`）、收紧 `--forwarded-allow-ips`（`RX-03`）、加 `IMAGE_VAR` 白名单；修 Console Nginx `/internal` 无尾斜杠拦截与 `add_header` 片段继承（`CON-01`）。
- **C3 PG16 缺陷修复**：`pg16_restore_verify.sh` 按 `<inst>__<db>.dump` 精确匹配 `globals_<inst>.sql`、捕获 `psql` stderr 仅放行 `already exists`、恢复后内置表数/RLS/触发器/无效索引=0/`alembic_version` 断言、多库缺参报错或全量遍历（`C3-01/02`）；`pg16_pitr_verify.sh` 改环境继承 `-e PGPASSWORD`，回归 Compose 移除运行态 `MIGRATION_DATABASE_URL` 并改用 C2R 无参 Redis 探针（`C3-03`）；`pg16_backup.sh` 增加 `age`/`gpg` 加密流水线、先检后建权限守卫与 MultiFernet 密钥托管元数据（`C3-04`）。

---

## 三、QSR-07：整改分支策略与并行开发窗口安排

### 3.1 分支与 Worktree 精简策略（优先复用，控制磁盘）
Windows 开发机 `E:\` 当前剩余 **38.1 GB**，**禁止**为 7 个方向同时新建 7 个 Worktree。推荐采用 **「1 条统一集成分支 + 最多 3 个并行开发窗口分两批复用」** 策略：

| 批次/窗口 | 建议分支名 | 专属 Worktree（复用优先） | 负责范围 | 允许修改目录 | 禁止修改目录 |
|---|---|---|---|---|---|
| **准备基线** | `integration/qsr-phase35`（从 `develop@fb57606` 拉出） | 经审批后在 `E:\EAOP-worktree-qsr-int` 创建（唯一集成窗口） | 合并 Stage B + C1 + C2R（解 `INT-01`）+ C3 | 全仓（仅集成阶段，单一负责人） | 不得直接动 `main`/`develop` |
| **并行窗 W1（Batch 1）** | `fix/qsr-shared-ci-and-t01` | 复用本审查 Worktree 或 `C:\` 下轻量 Worktree | `shared/platform_core`、`shared/iam_sdk`、`T-01`、`CI-01`、`T-02/03` | `shared/`、`.github/workflows/`、`ai/model-gateway/tests/test_iam_security_rls.py` | 各业务服务业务逻辑 |
| **并行窗 W2（Batch 1）** | `fix/qsr-iam-and-admin` | 从 `integration/qsr-phase35` 拉出 | `IAM-CLI-01/02/03`、`IAM-01`~`04`、`IAM-UI-01`、`T-04` | `platform/iam/`、`apps/iam-admin/` | `apps/reconcilex/`、`ai/`、`.github/`、`shared/` |
| **并行窗 W3（Batch 1）** | `fix/qsr-reconcilex` | 复用 `E:\EAOP-worktree-c2-remediation`（C2R 并入集成分支后释放） | `RX-01`~`04`、`RX2-01`~`03` | `apps/reconcilex/` | `platform/iam/`、`ai/`、`.github/`、`shared/` |
| **并行窗 W4（Batch 2）** | `fix/qsr-ai-m3-m4` | 复用 W2 释放的 Worktree | `M4-01/02/04/05`、`MGW-01`~`04/06`、`T-05/06` | `ai/model-gateway/`、`ai/agent-engine/` | `platform/iam/`、`apps/`、`.github/`、`shared/` |
| **并行窗 W5（Batch 2）** | `fix/qsr-infra-c2r-c3-console` | 复用主仓库 Worktree（`feature/phase35-pg16-reliability`）或 W3 | `C2R-01/02`、`C3-01`~`04`、`CON-01/02`、Stage B `EChartBox` | `infrastructure/`、`tests/scripts/`、`apps/eaop-console/` | `platform/iam/`、`apps/reconcilex/`、`ai/` 业务逻辑 |

### 3.2 跨模块唯一责任方与资源互斥规则
1. **跨模块公共文件唯一责任方**：`shared/iam_sdk`、`shared/platform_core`、`.github/workflows/*`、根目录 `.dockerignore` 仅由 **W1** 修改，其余窗口只读消费，杜绝合并冲突。
2. **数据库迁移唯一性**：IAM 迁移仅由 W2 生成；M3/M4 迁移仅由 W4 生成；互不交叉。
3. **公共接口契约冻结**：W1 率先合并 `eaop_platform_core`（`ssrf`/`rls`/`redaction`/`health`）及 `probe_health()`/`reset_connection(expected_client=None)` 契约进入 `integration/qsr-phase35`，W2~W5 基于该基线开发。
4. **磁盘与 CentOS VM 测试资源串行排期**：
   - 新建任何 Worktree 或执行 `docker build` 前，必须检查 `E:\` 剩余空间 `>= 15 GB`、CentOS 宿主机可用空间 `>= 20 GB`。
   - CentOS 隔离测试资源按 **「W1(PG16/Redis 基础镜像) → W2(IAM+Sync CLI) → W3(ReconcileX+Celery) → W4(M3+M4 并发) → W5(C2R+C3 灾备) → 集成全量回归」** 串行排期，严禁多窗口同时操作同一测试容器/端口。

---

## 四、各模块工作量估算与依赖关系

| 工作包 | 核心缺陷数 | 预估工作量（人日） | 前置依赖 | 验收级别要求 |
|---|---:|---:|---|---|
| **W1：Shared 安全底座 + CI/T-01** | 1 Critical + 2 High | 2.0 ~ 2.5 | 无（最先启动） | L4(PG16) + L5(Redis7) + CI 全绿 |
| **W2：IAM + IAM Admin** | 1 Critical + 6 High | 3.5 ~ 4.5 | 依赖 W1 的 `rls` 契约 | L4(PG16 非特权) + L5 + L7(UI) |
| **W3：ReconcileX 后端/Celery/AI** | 7 High | 4.0 ~ 5.0 | 依赖 W1 的 `ssrf`/`redaction` | L4(PG16) + L5 + Celery 实测 |
| **W4：M3 Model Gateway + M4 Agent Engine** | 2 Critical + 8 High | 5.0 ~ 6.5 | 依赖 W1 + C1/C2R 契约统一 | L4(PG16 并发/行锁) + L5(Lua) |
| **W5：C2R + C3 + Console 加固** | 7 High | 3.0 ~ 4.0 | 依赖 `integration/qsr-phase35` | L6(Docker 隔离/备份恢复) + L7 |
| **集成回归 + 独立复审 + 偏差核销** | 全部 38 项 + 7 项 COR | 2.5 ~ 3.5 | 依赖 W1~W5 全部合入 | L4 + L5 + L6 + L7 全量实测 |
| **合计** | **38 项净待修** | **约 20 ~ 26 人日**（双批并行约 **9 ~ 12 工作日**） | — | — |
