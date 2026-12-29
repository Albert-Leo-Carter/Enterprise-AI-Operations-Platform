# EAOP 全集团安全与质量缺陷统一台账（QSR-02）

> **编制日期**：2026-12-29｜**台账范围**：终版审查报告全部 **4 项 Critical + 36 项 High = 40 项独立缺陷**（对应初版 37 栏位，本台账将 `C3-01~C3-04` 逐项拆分为 4 条独立记录，确保零遗漏、可逐项跟踪关闭）。  
> **状态分类定义**：`CONFIRMED`（仍存在）｜`FIXED_IN_FEATURE`（未合并分支已修）｜`PARTIALLY_FIXED`（部分修仍有风险）｜`FALSE_POSITIVE`（误报）｜`NOT_VERIFIED`（证据不足）｜`BLOCKED`（存在阻断）。

---

## 一、台账汇总统计

| 严重等级 | 总计 | CONFIRMED | PARTIALLY_FIXED | FIXED_IN_FEATURE | FALSE_POSITIVE | NOT_VERIFIED | BLOCKED |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Critical** | **4** | **4** | 0 | 0 | 0 | 0 | 0 |
| **High** | **36** | **31** | **3** | **2** | 0 | 0 | 0 |
| **合计** | **40** | **35** | **3** | **2** | **0** | **0** | **0** |

> 实际需要开发修复的缺陷：**38 项**（4 Critical + 31 High `CONFIRMED` + 3 High `PARTIALLY_FIXED`）；另 **2 项**（`M4-03`、`MGW-05`）已在 `develop` / `C2R` 修复，禁止重复开发，合入集成分支后执行 PG16/Docker 回归验真即可关闭。

---

## 二、Critical 缺陷明细台账（4 项 — 优先级 P0）

### 1. `M4-01`｜Agent Engine 多工具并行调用绕过 5 层策略门控与 HITL 审批
- **所属模块 / 责任模块**：Agent Engine (`ai/agent-engine`)｜**严重等级**：Critical｜**状态**：`CONFIRMED`
- **位置**：`ai/agent-engine/app/runtime/langgraph_engine.py:448-580`、`ai/agent-engine/app/tools/executor.py:240-252`
- **涉及分支与 SHA**：`main@4298f60`、`develop@fb57606` 及全部 Phase 3.5 分支（均未改动此文件）
- **存在矩阵**：main=`是`｜develop=`是`｜其他特性分支已修=`否`
- **根本原因**：`_node_tool_policy_gate` 仅取 `first = pending[0]` 校验权限与 HITL，但 `_node_execute_tools` 循环执行全部 `for tc in pending:`，且 `execute_authorized_tool` 不再复验 `enabled`、Agent 白名单、用户 IAM 权限、总部只读态与参数 Schema。
- **可复现条件**：单轮 LLM 返回 `tool_calls=[low_risk_tool, high_risk_or_unauthorized_tool]`（或通过 Prompt Injection 诱导并行调用）。
- **业务 / 安全 / 跨模块影响**：低权限用户或被注入的 Agent 可直接执行高风险/未授权/已禁用工具（如调用 ReconcileX/财务写接口），彻底击穿 EAOP Agent 安全纵深与 SoD 审批控制。
- **推荐修复方式**：`_node_tool_policy_gate` 遍历校验全部 `pending`，任一被拒即终止；任一需审批则逐项建单/绑单；`execute_authorized_tool` 入口强制复验 `tool.enabled`、白名单、IAM 权限及对应审批单。
- **回归测试要求**：扩展 Mock Gateway 支持多 `[CALL_TOOL:...]`；新增单测验证「低风险 + 未授权/高风险/已禁用」混合调用必被拦截。
- **优先级与依赖**：**P0-1**；无前置依赖，应与 `M4-04` 协同改造。

### 2. `MGW-01`｜Model Gateway 密钥解密更新 `last_used_at` 未提交，外部 LLM/SSE 全程持有 PG 行锁
- **所属模块 / 责任模块**：Model Gateway (`ai/model-gateway`)｜**严重等级**：Critical｜**状态**：`CONFIRMED`
- **位置**：`ai/model-gateway/app/services/registry_service.py:258-271`、`ai/model-gateway/app/services/invocation_service.py:303-377,529-664`
- **涉及分支与 SHA**：`main@4298f60`、`develop@fb57606` 及全部 Phase 3.5 分支
- **存在矩阵**：main=`是`｜develop=`是`｜其他特性分支已修=`否`
- **根本原因**：`decrypt_active_provider_key` 修改 `key_row.last_used_at` 并添加 `AIKeyAccessAudit` 后仅调用 `await session.flush()`，随后在外部 HTTP/SSE 推理（数秒至数分钟）结束后才 `commit()`。
- **可复现条件**：真实 PG16 下同租户同 Provider 并发发起 2 个及以上耗时推理/SSE 请求。
- **业务 / 安全 / 跨模块影响**：PG16 对活跃密钥行持续持有排他行锁，所有同 Provider 并发请求完全串行阻塞，同时长连接迅速打满连接池（默认 5+10），导致 Console、Agent Engine、ReconcileX 全集团 AI 调用雪崩不可用。
- **推荐修复方式**：将密钥解密与审计/元数据更新拆入独立短事务立即 `commit()`（或异步节流更新 `last_used_at`），外部网络 I/O 期间严禁持有任何未提交事务与 DB Session。
- **回归测试要求**：真实 PG16 并发测试：5 个并发慢响应（2s）请求同时命中同一 Provider，总耗时 `< 4s` 且 `pg_locks` 在外部调用期间无活跃行锁。
- **优先级与依赖**：**P0-2**；无前置依赖，与 `MGW-07` 协同。

### 3. `IAM-CLI-01`｜`sync_reconcilex.py` 读取源库漏设 PG16 FORCE RLS 上下文导致静默漏同步
- **所属模块 / 责任模块**：IAM (`platform/iam`)｜**严重等级**：Critical｜**状态**：`CONFIRMED`
- **位置**：`platform/iam/app/cli/sync_reconcilex.py:88-103`（对比 `325-329`）
- **涉及分支与 SHA**：`main@4298f60`、`develop@fb57606` 及全部 Phase 3.5 分支
- **存在矩阵**：main=`是`｜develop=`是`｜其他特性分支已修=`否`
- **根本原因**：ReconcileX `users`/`user_roles` 启用了 `FORCE ROW LEVEL SECURITY`，但 `sync_reconcilex.py` 读取阶段直接执行跨租户 `IN (...)` 查询而未按租户设置 `app.current_tenant_id`（仅在回填阶段设置了该 GUC）。
- **可复现条件**：生产 PG16 使用非 `BYPASSRLS` 角色（如 `reconcilex_app`）运行 `sync_reconcilex.py --tenant-code <X>`。
- **业务 / 安全 / 跨模块影响**：`rx_users`/`rx_user_roles` 静默返回 0 行，CLI 正常退出 0 并在 IAM 产出无用户的空租户，导致 ReconcileX 切换 IAM 认证后全租户无法登录；SQLite 单测掩盖该缺陷。
- **推荐修复方式**：按 `tenant_id` 逐个在显式事务内执行 `SELECT set_config('app.current_tenant_id', :tid, true)` 后读取；若源库非空却读得 0 用户或事务异常则 fail-closed 报错中止（详见 QSR-03 专项设计）。
- **回归测试要求**：真实 PG16 非特权账号（`NOBYPASSRLS`）运行 `sync_reconcilex.py`，验证精准同步目标租户且不触碰其他租户，禁止 SQLite 替代。
- **优先级与依赖**：**P0-3**；与 `IAM-CLI-02`、`IAM-CLI-03` 同批修复。

### 4. `T-01`｜Model Gateway PG16 FORCE RLS 集成测试因缺 SAVEPOINT 形成 100% 假阳性
- **所属模块 / 责任模块**：测试与 CI (`ai/model-gateway/tests`)｜**严重等级**：Critical｜**状态**：`CONFIRMED`
- **位置**：`ai/model-gateway/tests/test_iam_security_rls.py:276-308`
- **涉及分支与 SHA**：`main@4298f60`、`develop@fb57606` 及全部 Phase 3.5 分支
- **存在矩阵**：main=`是`｜develop=`是`｜其他特性分支已修=`否`
- **根本原因**：首段 `engine.begin()` 内 `INSERT` 后直接执行触发器拦截的 `UPDATE` 且未用 `begin_nested()` SAVEPOINT，PG16 事务进入 aborted 状态并在退出上下文时回滚整笔 `INSERT`，导致后续 Tenant B 查得 0 行恒成立。
- **可复现条件**：任何运行 `test_pg16_live_rls_and_append_only` 的 CI 流水线（即使人为关闭 RLS 测试依然绿灯）。
- **业务 / 安全 / 跨模块影响**：集团核心 AI 网关的多租户数据隔离与不可篡改计费账本形同“裸奔”，未来迁移破坏 RLS 时 CI 不会拦截。
- **推荐修复方式**：用 `begin_nested()` 包裹 `UPDATE`/`DELETE` 负向断言；提交后分别以独立会话断言 Tenant A `count == 1`、Tenant B `count == 0`；覆盖全部 8 张 RLS 表并增加负向对照验证（详见 QSR-03）。
- **回归测试要求**：真实 PG16 非特权角色执行并通过全部 4 类操作（INSERT/SELECT/UPDATE/DELETE）与负向对照。
- **优先级与依赖**：**P0-4**；先于所有 M3 业务修复合入，作为 CI 安全门禁。

---

## 三、High 缺陷明细台账（36 项 — 优先级 P0/P1）

| 编号 | 模块 | 状态 | 位置 | 涉及分支/SHA | main/dev/feat | 根因与复现条件 | 业务/安全/跨模块影响 | 推荐修复与回归要求 | 优先级/依赖 |
|---|---|---|---|---|---|---|---|---|---|
| **IAM-01** | IAM | `CONFIRMED` | `platform/iam/app/domains/auth_service.py:777-803,873-898,1471-1495` | main `4298f60`, dev `fb57606` | 是/是/否 | 吊销仅过滤当前 `tenant_id`，`IAMRefreshSession` 无 `token_version`；多租户用户改密/全局登出后持他租户 Refresh 刷新复现 | 跨租户泄露 Refresh 持续签发最新 Access Token，击穿全集团统一登出与改密吊销 | 表加 `token_version` 列并在刷新强校验；增跨租户改密/全局登出后刷新 401 回归 | P0；依赖迁移 |
| **IAM-02** | IAM | `CONFIRMED` | `auth_service.py:1021-1081`, `personnel_change_service.py:385-395,496-507` | main `4298f60`, dev `fb57606` | 是/是/否 | 角色分配与人事审批缺操作者权限上限校验；低权 `iam:user:manage` 自赋或 HR 审批改 `override_target_role_codes` 复现 | 纵向提权至 `TENANT_ADMIN`/`GROUP_ADMIN`/`PLATFORM_SUPER_ADMIN`，危及全集团控制面 | 强制校验操作者权限超集、禁自提权、禁人事单授予管理类角色；增提权拒绝 403 单测 | P0；无 |
| **IAM-03** | IAM | `CONFIRMED` | `platform/iam/app/domains/rbac_service.py:599-625,728-768` | main `4298f60`, dev `fb57606` | 是/是/否 | `check_internal_authz` 传全部角色 `role_scopes` 并集；用户同持 `ALL_TENANT` 只读与 `ORG_ONLY` 审批角色时复现 | 跨部门数据范围越权，影响所有调用内部 AuthZ 的下游业务系统 | 仅将实际授予 `payload.permission` 的角色绑定 scopes 传入 `evaluate_data_scope`；增双角色跨部门 403 单测 | P0；无 |
| **IAM-04** | IAM | `CONFIRMED` | `auth_service.py:528-649`, `personnel_change_service.py:347-356` | main `4298f60`, dev `fb57606` | 是/是/否 | 先查后改无 `.with_for_update()` 行锁；并发重放同一 Refresh Token 或并发审批同一变更单复现 | 绕过 Refresh 一次性轮换与复用熔断；人事变更重复执行 | PG 事务加 `FOR UPDATE` 或原子 `UPDATE ... WHERE status='ACTIVE'`；增 PG16 并发重放单测（仅 1 成功） | P0；无 |
| **IAM-CLI-02** | IAM | `CONFIRMED` | `platform/iam/app/cli/sync_reconcilex.py:236-256,272-296` | main `4298f60`, dev `fb57606` | 是/是/否 | 直接写 `IAMUserRole` 绕过 SoD 与 `is_human_assignable`；重跑跳过 `status`/密码/撤销角色同步 | 注入冲突/非人类角色；源库停用账号在 IAM 权限残留 | 复用领域层校验，重跑同步停用状态并递 `token_version`+清缓存+写审计；增幂等停用回归 | P1；依赖 IAM-CLI-01 |
| **IAM-UI-01** | IAM Admin | `CONFIRMED` | `apps/iam-admin/src/views/UsersView.vue:369-386` | main `4298f60`, dev `fb57606` | 是/是/否 | 弹窗仅存 `role_code[]` 与首条 `data_scope`，提交时全量覆盖丢失 `org_unit_id`/`expires_at` | 管理员编辑任一角色即将部门级/临时权限永久放大为 `ALL_TENANT` | 弹窗改为按绑定行维护完整元数据并回显提交；增 Vitest 载荷完整性断言 | P0；无 |
| **T-04** | IAM/测试 | `CONFIRMED` | `platform/iam/tests/test_pg16_live_rls_iam.py:101-159` | main `4298f60`, dev `fb57606` | 是/是/否 | Redis 实测仅调 `setex/exists` 未测 `redis_store`；PG16 仅测 2/11 张表，缺跨租户 Refresh 测试 | IAM 真实吊销与 `iam_refresh_sessions` RLS 回归盲区 | 补齐真实 `redis_store` 吊销、全表 PG16 RLS 及跨租户 Refresh 集成测试 | P1；依赖 IAM-01 |
| **RX-01** | ReconcileX | `CONFIRMED` | `apps/reconcilex/backend/app/core/iam_bridge.py:94-155`, `deps.py:32-40`, `auth.py:71-89` | main `4298f60`, dev `fb57606` | 是/是/否 | 按邮箱覆写已有 `iam_user_id` 并重激活禁用用户；IAM 登出未吊销；`AUTH_MODE` 非法值静默回退 `local` | 账号劫持/越权复活；登出 Token 持续可用；配置拼错 fail-open 降级本地认证 | 仅 `iam_user_id is None` 可回填；`INSERT ON CONFLICT`；补 IAM 吊销校验；启动白名单强校验 `AUTH_MODE` | P0；无 |
| **RX-02** | ReconcileX | `CONFIRMED` | `apps/reconcilex/backend/app/engines/connectors/security.py:90-114`, `transports.py:100-118` | main `4298f60`, dev `fb57606` | 是/是/否 | SFTP 仅校验字面 IP 不做 DNS 解析；先 `transport.connect(password/pkey)` 再校验 Host Key 指纹 | 域名解析内网 SSRF；MITM 在指纹校验前窃取明文密码/私钥 | 接入统一 DNS SSRF 校验；改为先 `start_client()` 校指纹再 `auth_*`；增单测 | P0；建议复用 QSR-06 SSRF 组件 |
| **RX-03** | ReconcileX / C2R | `CONFIRMED` | `apps/reconcilex/docker-compose.yml:62`, `nginx/nginx.conf:18`, `docker-compose.reconcilex.c2r.yml:97` | main `4298f60`, C2R `b271cff` | 是/是/否 | `$proxy_add_x_forwarded_for` + `--forwarded-allow-ips '*'` 信任任意客户端伪造头 | 轮换 XFF 彻底绕过登录限流无限爆破，污染金融审计 IP | Nginx 改为 `$remote_addr`（或受控 `set_real_ip_from`），Uvicorn 收紧为内网子网，限流加无 IP 维度 | P0；与 C2R 蓝图同步改 |
| **RX-04** | ReconcileX | `CONFIRMED` | `apps/reconcilex/backend/app/api/v1/auth.py:60-99`, `core/security.py:94-98` | main `4298f60`, dev `fb57606` | 是/是/否 | IAM 影子用户无本地 `UserRole` 致 `/auth/me` 返空权限；`verify_password` 未捕获 `InvalidHashError` | IAM 模式下前端功能不可用；提交 IAM 邮箱到 `/auth/login` 返 500 形成用户枚举 | `/auth/me` 优先返 `ctx` 权限；`verify_password` 捕获全部 Argon2 异常并恒定时间；`iam` 模式禁本地登录 | P0；无 |
| **RX2-01** | ReconcileX | `CONFIRMED` | `apps/reconcilex/backend/app/tasks/recovery_tasks.py:22-87`, `standardization_runner.py:121-131`, `recon_service.py:605-616` | main `4298f60`, dev `fb57606` | 是/是/否 | 看门狗 120s 判僵死，而导入(600s)/对账(900s)运行中从不刷新 `last_heartbeat_at` | 任何 >120s 合法大批量对账/导入必被误杀、CAS 回滚并循环重派活锁 | Runner 分块/分阶段刷心跳；看门狗重置前校验分布式锁存活（禁单靠调大超时掩盖） | P0；无 |
| **RX2-02** | ReconcileX | `CONFIRMED` | `apps/reconcilex/backend/app/tasks/{recovery_tasks,ai_tasks}.py`, `batch_ops_service.py:396-421,1065-1168` | main `4298f60`, dev `fb57606` | 是/是/否 | `task_acks_late=True` 下 `reverify_batch_resolution_sync` 与 `run_cluster_ai_sync` 缺分布式锁与 `FOR UPDATE` | Worker 重投递或并发触发致重复写 `ReverificationRun`/跨期单、计数错乱与 LLM 费用放大 | 补分布式锁 + `with_for_update()` + 幂等状态机；增并发/重投递单测 | P0；无 |
| **RX2-03** | ReconcileX | `CONFIRMED` | `apps/reconcilex/backend/app/ai/llm_gateway.py:241-266`, `pii.py:1,37-51` | main `4298f60`, dev `fb57606` | 是/是/否 | `OpenAICompatibleProvider.diagnose()` 直接发送 `json.dumps(context)` 未调用 `mask_pii_dict` | 手机号/银行卡/身份证/客户信息明文外发第三方 LLM，违背数据合规红线 | 序列化前强制 `mask_pii_dict(context)` 并扩展中文字段/卡号规则；增脱敏拦截单测（用合成脱敏样本） | P0；建议统一 PII 组件 |
| **T-02** | ReconcileX/CI | `CONFIRMED` | `.github/workflows/ci-reconcilex.yml:15-35`, `tests/test_pg16_live_rls.py:18-21` | main `4298f60`, dev `fb57606` | 是/是/否 | CI 未声明 PG16/Redis service，`skipif(not PG_APP_URL)` 静默跳过全部实时集成测试 | 100% 掩盖 PG16 RLS、COPY、advisory lock 与 Redis 锁缺陷 | CI 加 `postgres:16` + `redis:7` job，Fail-Closed 禁止静默跳过 | P1；CI 统一治理 |
| **M4-02** | Agent Engine | `CONFIRMED` | `ai/agent-engine/app/core/security.py:76-105`, `tools/executor.py:399-416` | main `4298f60`, dev `fb57606` | 是/是/否 | `validate_tool_endpoint` 缺 DNS 解析；`INTERNAL_REST` 向任意注册 URL 转发用户 RS256 Bearer JWT | SSRF 穿透内网容器；窃取管理员/用户有效 JWT 危及全集团服务 | 接入统一 DNS 解析 SSRF 校验；仅 `ALLOWED_INTERNAL_TOOL_HOSTS` 白名单允许透传 Bearer | P1；复用统一 SSRF |
| **M4-03** | Agent Engine | **`FIXED_IN_FEATURE`** | `ai/agent-engine/app/core/rls.py:11-21` | **已修于 `develop@5c449b9`**（全部 Phase 3.5 继承） | 是/**否**/**已修** | `main` 缺 `Session.after_begin` 重绑；PG16 写入 `commit()` 后 `refresh()` 必崩溃 | `main` 在真实 PG16 不可用（fail-closed 无数据泄露） | **禁止重复开发**；通过合并 `develop` 纳入并跑通 PG16 `refresh()` 回归关闭 | P0（合并即修） |
| **M4-04** | Agent Engine | `CONFIRMED` | `ai/agent-engine/app/services/run_service.py:375-404,476-487`, `langgraph_engine.py:496-530` | main `4298f60`, dev `fb57606` | 是/是/否 | `auto_resume` 用审批人高权限身份续跑；`approved_approval_id` 未查库校验工具/参数；手动 `/resume` 绕过等待态 | 低权限发起人借审批人权限提权；伪造/错配审批单执行任意工具 | 查库强校验审批单（状态/run/tool/参数哈希）；续跑用发起人权限交集；禁无单手动 resume | P1；与 M4-01 协同 |
| **M4-05** | Agent Engine / C1 | **`PARTIALLY_FIXED`** | `ai/agent-engine/app/runtime/coordinator.py:105-205`, `run_service.py:72-122,250-283` | C1 `615dc1f` 已修 `_LUA_SAFE_DECR`/`_LUA_FENCING_NEXT` | 是/是/**部分修** | C1 仍保留 Redis 故障静默 `memory_fallback`；缺 SQL `WHERE fencing_token=:exp` 条件更新、DB 租约续期与幂等 `IntegrityError` 捕获 | 多副本 Redis 故障脑裂、并发终态覆盖、>60s 长任务被误杀、并发幂等 500 | 生产禁 `memory_fallback`（返 503）；心跳同步续 DB `lease_expires_at`；SQL 条件 fencing 更新；捕获 `IntegrityError` | P1；依赖 C1/C2R 合并 |
| **T-05** | Agent Engine/测试 | `CONFIRMED` | `ai/agent-engine/tests/{conftest,test_tools_and_hitl}.py` | main `4298f60`, dev `fb57606` | 是/是/否 | Mock Gateway 恒返单工具；无 DNS/302 SSRF、无跨租户/防提权 HITL 测试 | 掩盖 M4-01/02/04 全部高危安全漏洞 | 补多工具、DNS/302 SSRF、跨租户/低权 HITL 回归测试 | P1；随 M4 修复同步 |
| **MGW-02** | Model Gateway | `CONFIRMED` | `ai/model-gateway/app/security/ssrf.py:14-45`, `adapters/base.py:229-239` | main `4298f60`, dev `fb57606` | 是/是/否 | 仅查字面 IP 与 `.internal`，漏 `localhost`/尾随点/非标准 IP/DNS 解析，未设 `trust_env=False` | `TENANT_ADMIN` 可通过 Provider 配置实施内网与云元数据 SSRF | 接入统一 DNS+连接期 IP 校验，设 `trust_env=False`/`follow_redirects=False` | P1；复用统一 SSRF |
| **MGW-03** | Model Gateway / C1 | **`PARTIALLY_FIXED`** | `ai/model-gateway/app/routing/rate_limiter.py:78-134,204-216` | C1 `615dc1f` 已修重连韧性 | 是/是/**部分修** | RPM/TPM/并发多步非原子 TOCTOU；多作用域部分提交不回滚；归零竞态；并发 TTL(180s)<最大读超时(300s) | 突发绕过限流、被拒请求消耗配额、并发计数归零 | 两阶段原子 Lua 脚本（全检后全写）+ 原子归零下限 Lua + 动态 TTL；真实 Redis 7 并发测试 | P1；依赖 C1/C2R 合并 |
| **MGW-04** | Model Gateway | `CONFIRMED` | `ai/model-gateway/app/services/invocation_service.py:283-349,777-857` | main `4298f60`, dev `fb57606` | 是/是/否 | `invoke_rerank` 无预算/限流/失败日志；Failover 仅查 `candidates[0]`；`max_request_bytes` 未读 | 借 `/rerank` 无限制刷上游费用；Failover 突破备模型配额与异币种预算 | Rerank 补全配额/限流/指标；候选切换点复检配额并按实际 `chosen` 核销；强制执行 `max_request_bytes` | P1；无 |
| **MGW-05** | Model Gateway | **`FIXED_IN_FEATURE`** | `ai/model-gateway/Dockerfile:11-24`, `app/main.py:56-69` | Dockerfile 修于 `develop@910b1fc`；`/health/ready` 503 修于 `C2R@b271cff` | 是/部分/**已修** | `main` 镜像缺 `shared/iam_sdk` 启动崩溃；`/health/ready` DB 故障仍返 200 | `main` 容器无法启动，探针假健康 | **禁止重复开发**；合入 `develop` + `C2R` 后做 Docker 启动与 503 探针实测关闭 | P0（合并即修） |
| **MGW-06** | Model Gateway | `CONFIRMED` | `ai/model-gateway/app/services/pricing_service.py:77-85`, `adapters/claude.py:71-75` | main `4298f60`, dev `fb57606` | 是/是/否 | Claude `input_tokens` 不含缓存却统一扣 `cached_tokens`；非 OpenAI 流式无 usage 发伪 0 | Claude 缓存请求严重少计费/归零；部分流式调用漏计费，破坏财务账本 | Claude 归一化 `input_tokens`；非 OpenAI 适配器 0 usage 时触发估算兜底；补多厂商计费单测 | P1；无 |
| **T-06** | Model Gateway/测试 | `CONFIRMED` | `ai/model-gateway/tests/{test_adapters,test_routing_failover,test_rate_limiter}.py` | main `4298f60`, dev `fb57606` | 是/是/否 | 零 `/rerank`、`/embeddings` 接口测试，零 Failover 联动配额/预算测试 | 掩盖 MGW-04 全链路计费与配额绕过 | 补充 `/rerank`、`/embeddings` 及 Failover 异币种预算拦截回归测试 | P1；随 MGW-04 同步 |
| **CON-01** | EAOP Console | **`PARTIALLY_FIXED`** | `apps/eaop-console/nginx.conf:22-60` | `develop@910b1fc,554cdec` 已补 `/agent-api/` 与动态 DNS | 是/**部分修**/**部分修** | `main` 缺 `/agent-api/` 代理；`develop` 虽已补但 `^~ .../internal/` 带尾斜杠漏拦无尾斜杠路径，且子块 `add_header` 丢弃安全头 | `main` Agent 页面不可用；`develop` 存在内部端点漏拦与静态路由缺安全头 | 合并 `develop` 并改用正则前缀 `(?:/|$)` 统一封禁 + `include security_headers.conf`；CI 增 `nginx -t` | P0（合并后微调） |
| **CON-02** | Console / IAM Admin / ReconcileX | `CONFIRMED` | `apps/{eaop-console,iam-admin,reconcilex/frontend}/src/`, `nginx.conf` | main `4298f60`, dev `fb57606` | 是/是/否 | 三套前端均将长效 Token 明文存 `localStorage`，且 Nginx 全部缺失 CSP / HSTS | 任意依赖链 XSS 即可持久窃取管理员/财务高权限会话 | 协同 IAM 将 Refresh 迁至 `HttpOnly; Secure; SameSite=Strict` Cookie，Access 仅放内存；补严格 CSP | P1；跨 IAM+三前端协同 |
| **CI-01** | CI/CD | `CONFIRMED` | `.github/workflows/ci-*.yml`（5 个主工作流，含 T-03） | main `4298f60`, dev `fb57606` | 是/是/否 | `pull_request.paths` 全部遗漏工作流自身；缺 `permissions:`；Action 未锁 SHA；M3/M4 CI 过宽 `GRANT DELETE` | PR 修改工作流可绕过 CI；供应链 tag 劫持；过宽权限掩盖迁移审计表保护缺陷 | 补 `permissions: {contents: read}`、自身路径、40 位 SHA、收敛最小权限 GRANT、补 `timeout-minutes` | P1；唯一责任方治理 |
| **INT-01** | C1 + C2R 集成 | `CONFIRMED` | `ai/{agent-engine,model-gateway}/app/main.py`, `coordinator.py`, `rate_limiter.py` + 2 套 Redis 目录 | C1 `bdef94c` vs C2R `b271cff` | 否/否/仅分支 | 两分支并行改动相同插入点且 `check_health()` 签名/返回值、`reset_connection()` 命名互不兼容 | 直接合并必冲突；机械取舍导致 `/health/ready` 崩溃或 C1 验证套件全败 | 统一 `reset_connection(expected_client=None)` + `probe_health()`/`check_health()` 双契约，收敛单一 Redis 模板 | P1；合并前置阻断 |
| **C2R-01** | Docker C2R | `CONFIRMED` | `ai/{agent-engine,model-gateway}/app/core/health.py:139` | C2R `b271cff` | 否/否/仅分支 | `redis_ok = ... if redis_required else (redis_check["status"] != "error")` 逻辑错误，且零单测覆盖 | `HEALTH_REQUIRE_REDIS=false` 降级开关完全失效，Redis 故障仍返 503 | 改为 `if redis_required else True` 并补充单测 | P1；C2R 合并前修 |
| **C2R-02** | Docker C2R | `CONFIRMED` | `infrastructure/docker/c2-remediation/compose/docker-compose.reconcilex.c2r.yml:312` | C2R `b271cff` | 否/否/仅分支 | `/proc/[0-9]*/cmdline` 扫描匹配 `celery`+`beat`，恒定自匹配自身 `sh`/`python` 探针进程 | `celery-beat` 崩溃后容器永久显示 `healthy`（假健康） | 排除 `os.getpid()`/`os.getppid()` 按 `\x00` 拆 `argv` 并捕 `OSError`，隔离容器实测杀进程转 unhealthy | P1；C2R 合并前修 |
| **C3-01** | PG16 C3 | `CONFIRMED` | `infrastructure/scripts/pg16_restore_verify.sh:171,335-340` | C3 `c6350de` | 否/否/仅分支 | `psql -v ON_ERROR_STOP=0 >/dev/null 2>&1` 静默吞错；多实例备份 `sort \| head -n 1` 错选 `globals_*.sql` | 角色恢复失败返回 0；全量备份恢复 `reconcilex` 缺失角色 | 按 `<inst>__<db>.dump` 精确匹配 `globals_<inst>.sql`；捕获 stderr 仅放行 `already exists` 其余报错退出 26 | P1；C3 合并前修 |
| **C3-02** | PG16 C3 | `CONFIRMED` | `infrastructure/scripts/pg16_restore_verify.sh:158-163,352-362` | C3 `c6350de` | 否/否/仅分支 | `pg_restore` 后零库内 SQL 校验即报 `RESTORE_VERIFIED`；多库备份未传 `--source-db` 静默仅检首库 | 恢复损坏/缺 RLS/无效索引仍报通过，多库遗漏校验 | 恢复后增表数/RLS/触发器/无效索引=0/`alembic_version` 只读断言；多库缺参强制报错或全量遍历 | P1；C3 合并前修 |
| **C3-03** | PG16 C3 | `CONFIRMED` | `infrastructure/scripts/pg16_pitr_verify.sh:224`, `docker-compose.c3-m3-m4-regression.yml:73-74,99,148,200` | C3 `c6350de` | 否/否/仅分支 | `docker exec -e PGPASSWORD=...`、`--requirepass`、`redis-cli -a` 暴露命令行密码；运行态 API 注入 `eaop_ai_owner` | `ps`/`docker inspect` 泄露口令；API 失陷可直接提权绕过 RLS | 改为环境继承 `-e PGPASSWORD`、C2R Unix Socket 无参探针；运行态移除 `MIGRATION_DATABASE_URL` | P1；C3 合并前修 |
| **C3-04** | PG16 C3 | `CONFIRMED` | `infrastructure/scripts/pg16_backup.sh:341,368` | C3 `c6350de` | 否/否/仅分支 | 备份文件明文落盘无静态加密，`manifest.json` 未记录 MultiFernet `GATEWAY_ENCRYPTION_KEY_ID` 托管核对元数据 | 备份外泄直接暴露 IAM/业务数据；灾备时缺历史主密钥致 AI API Key 永久不可解密 | 增加 `age`/`gpg` 静态加密流水线（生产默认开启）并在 `manifest.json` 记录密钥托管元数据 | P1；C3 合并前修 |
