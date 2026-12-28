# EAOP PostgreSQL 16 恢复库与 M3 Model Gateway / M4 Agent Engine 全链路业务回归报告（C3-07）

> **所属阶段**：EAOP Phase 3.5 — `C3-07`（PostgreSQL 16 恢复库与 M3 / M4 业务回归：`C3-07-02 → C3-07-07`）
> **回归环境**：100% 独立隔离五容器回归栈（`eaop-c3-pg-reg`、`eaop-c3-redis-reg`、`eaop-c3-jwks-reg`、`eaop-c3-m3-api`、`eaop-c3-m4-api`），独立桥接网络 `eaop_c3_m3m4_reg_net`、独立数据卷 `eaop_c3_reg_pg_data` / `eaop_c3_reg_redis_data`，全程零接触现网 16 容器 / 现网 PG16 / 现网 Redis / 现网 IAM
> **模型上游声明**：本次全链路 HTTP / SSE 调用严格使用 **`MOCK_PROVIDER`**（`ALLOW_MOCK_PROVIDER=true`，且 M4 强制设置 `ALLOW_MOCK_GATEWAY_FALLBACK=false` 通过真实 HTTP 调用隔离 M3 网关）；**真实商业 LLM 上游明确标记为 `NOT TESTED`**
> **机器可读证据**：`docs/audit/evidence/c3_07_m3_m4_regression_report.json`（VM 归档：`/home/reconcilex_ops/eaop-c3-07-archive/`，`chmod 700`）

---

## 一、隔离恢复库与五容器回归栈拓扑（C3-07-02）

依据 `infrastructure/compose/docker-compose.c3-m3-m4-regression.yml` 复用本地已缓存镜像构建全隔离回归环境（零新镜像拉取）：
- **恢复库 `eaop-c3-pg-reg`**（`postgres:16-bookworm`，非 root `999:999`，`127.0.0.1:15440`）：从 C3-03 只读物理基础备份 `eaop-c3-pg-src_basebackup_20261226T031000Z.tar.gz` 解压并通过 **`pg_verifybackup`** 完整性校验后拉起，恢复状态确认 `pg_is_in_recovery=false`、`default_transaction_read_only=off`。
- **隔离 Redis 7 `eaop-c3-redis-reg`**（`redis:7.4.12-alpine`，非 root `999:999`，`127.0.0.1:16381`）：临时隔离口令，DB 1 供隔离 M3 限流使用，DB 2 供隔离 M4 Lua 租约与 Fencing Token 使用。
- **临时隔离 RS256 JWKS 服务 `eaop-c3-jwks-reg`**（`eaop-ai-api:phase3-95cfcca`，非 root `appuser`，仅桥接内网 `8099`，零宿主机端口暴露）：内存动态生成 2048-bit RSA 密钥对，提供标准 `/.well-known/jwks.json` 与 `/api/v1/auth/me`，使 M3/M4 完整执行真实 RS256 验签与会话核验而不触碰现网 IAM。
- **隔离 M3 `eaop-c3-m3-api`**（`eaop-ai-api:phase3-95cfcca`，非 root `appuser`，`127.0.0.1:18095`）与 **隔离 M4 `eaop-c3-m4-api`**（`eaop-agent-api:phase3-0e98dcb`，非 root `appuser`，`127.0.0.1:18096`）：全部配置 `privileged=false`、`no-new-privileges:true`、内存/CPU/PID 上限及 `json-file (10m x 5)` 日志轮转，`13,727 ms` 内全部进入 `healthy`。

---

## 二、恢复库 Alembic 兼容性与最小权限核验（C3-07-03）

| 核验项 | 执行方式（严格只读，零生产迁移） | 实测输出 | 结论 |
| --- | --- | --- | :---: |
| M3 Model Gateway Alembic 版本 | `docker exec eaop-c3-m3-api alembic current` | `0001_init_model_gateway (head)` | **PASS** |
| M4 Agent Engine Alembic 版本 | `docker exec eaop-c3-m4-api alembic current` | `0002_init_agent_engine (head)` | **PASS** |
| 运行态连接账号 | 校验 M3 / M4 `DATABASE_URL` 用户名 | 两者均为最小权限 `eaop_ai_app`（非 owner/superuser） | **PASS** |
| 角色权限边界 | 查询 `pg_roles` 核验 6 个业务角色 | `eaop_ai_app` / `eaop_ai_owner` 等全部 `super=false\|bypassrls=false\|createdb=false\|createrole=false`（`PRIV_ESCALATED_ROLES=0`） | **PASS** |

---

## 三、M3 Model Gateway 与 M4 Agent Engine 全链路 HTTP / SSE 回归（C3-07-04 & C3-07-05）

### 3.1 M3 Model Gateway 实测（`MOCK_PROVIDER`）
1. **健康探针与恢复基线读取**：`/health/live`（`alive`）与 `/health/ready`（`ready`、`database=ok`）返回 `200`；通过 RS256 JWT 成功读取 C3-03 恢复库中的既有供应商、模型与历史调用日志。
2. **MultiFernet 密钥加密与脱敏**：注册隔离 `c307_mock_provider` 与 `c307-mock-chat` 模型并注入临时假密钥，HTTP 响应与容器日志均经核验 **0 明文密钥泄漏**。
3. **真实 JSON 与 SSE 双链路调用及成本日志落库**：
   - **JSON `/api/v1/ai/chat/completions`**（`stream=false`）：`HTTP 200`，耗时 **`40.6 ms`**，返回 `[mock:c307-mock-chat]` 确定性响应与非零 Token 统计；
   - **SSE `/api/v1/ai/chat/completions`**（`stream=true`）：`HTTP 200`（`text/event-stream`），耗时 **`60.5 ms`**，完整输出 `message_start → content_delta (×4) → usage → message_complete` 事件流；
   - **数据库持久化**：`ai_model_call_logs` 条数精确增量入库（`21 → 23`），`/api/v1/ai/analytics/usage-cost` 多币种 Decimal 成本聚合查询返回 `200`。

### 3.2 M4 Agent Engine 实测（真实 HTTP 调用隔离 M3，`ALLOW_MOCK_GATEWAY_FALLBACK=false`）
1. **历史基线可读**：`/health/ready` 返回 `200`；成功读取 C3-03 恢复库中的历史 Agent 定义、历史 Run（`a3000000-...-0001`）及其 `2` 条历史 LangGraph Checkpoints。
2. **新 Agent Run 全链路执行**：注册隔离高风险工具 `c307_high_risk_adjustment` 与测试智能体 `c307_recovery_verifier`（绑定 `c307-mock-chat`），发起新 Run（`01a2b5ce-355d-715b-bb40-7c1ea48595ad`）：
   - 经真实 HTTP 调用隔离 M3 网关并完成 LangGraph 状态机流转至 **`SUCCEEDED`**（耗时 **`301.7 ms`**，返回 `[mock:c307-mock-chat]` 答案、`fencing_token=1`、Token 与 Decimal 成本汇总）；
   - 恢复库持久化验证：**`5`** 条 `agent_checkpoints`、**`4`** 条 `agent_run_events` 与完整 `/graph` 拓扑快照。
3. **幂等重复请求防护**：携带相同 `Idempotency-Key` 重复调用 `POST /api/v1/ai/runs`，准确返回同一 `run_id` 且 `idempotent_reused=true`，直查恢复库确认该 `idempotency_key` 仅存在 **`1`** 条记录（零重复执行）。
4. **高风险 HITL 拦截 + SoD 互锁 + 二人审批自动续跑**：
   - 触发高风险工具 `[CALL_TOOL:c307_high_risk_adjustment:...]`，Run 精准暂停于 `tool_policy_gate`（状态 `WAITING`，生成待审批单）；
   - 发起人自审批被后端硬拦截，返回 **`HTTP 409 SOD_VIOLATION`**；
   - 第二审批人（`hq.approver2`）批准后自动从 PostgreSQL Checkpoint 续跑并完成至 **`SUCCEEDED`**，`agent_tool_calls` 完整留存审计记录（`1` 条）。

---

## 四、FORCE RLS、跨租户拒绝、Append-Only 与异常恢复韧性实测（C3-07-06 & C3-07-07）

| 安全 / 韧性门禁 | 实测方法 | 实测结果 | 结论 |
| --- | --- | --- | :---: |
| **HTTP 层跨租户列表隔离** | 使用子公司 `sub_west` RS256 JWT 查询 M3/M4 列表接口 | `providers=0`、`call_logs=0`、`agents=0`、`runs=0`（零 HQ 数据可见） | **PASS** |
| **HTTP 层跨租户精确 UUID 拒绝** | `sub_west` 直接 GET HQ 的 `run_id` / `agent_id` | 均返回 **`HTTP 404`** | **PASS** |
| **`X-Tenant-Id` 伪造头硬阻断** | `sub_west` 携带 `X-Tenant-Id: <HQ_UUID>` 请求 M3 与 M4 | 均返回 **`HTTP 403`**（租户严格源自签名 JWT） | **PASS** |
| **DB 层 `FORCE RLS` 强隔离** | 以 `eaop_ai_app` 未设租户直查 + 尝试跨租户 `INSERT` | 未设租户返回 `0` 行；跨租户 `INSERT` 被 `row-level security policy` 拒绝 | **PASS** |
| **DB 层 `Append-Only` 防篡改** | 以表主 `eaop_ai_owner` 带租户上下文尝试 `DELETE` 三张审计表 | `ai_model_call_logs` / `agent_run_events` / `agent_tool_calls` 全部被 `append-only` 触发器阻断 | **PASS** |
| **事务回滚原子性** | 多语句事务内触发主键 `UniqueViolation` 并回滚 | 事务完整回滚，恢复库残余脏行 `0` 条 | **PASS** |
| **PG16 断连与 M3/M4 自动重连** | 仅重启隔离容器 `eaop-c3-pg-reg`（耗时 `2,572 ms`），**不重启 M3/M4** | `M3_RC=0→0`、`M4_RC=0→0`（`StartedAt` 不变）；PG 就绪后 M3 **`153 ms`**、M4 **`193 ms`** 自动恢复 `/health/ready=ok`，随后 M3 JSON 调用 `200` 与 M4 新 Run（`01a2b5ce-578f-709e-8852-551ce4b6a657`）直接 `SUCCEEDED` | **PASS** |
