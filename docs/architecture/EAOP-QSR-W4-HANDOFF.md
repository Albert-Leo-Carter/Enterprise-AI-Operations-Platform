# EAOP QSR-W4 开发窗口任务交接书（Model Gateway M3 + Agent Engine M4）

> **编制日期**：2026-12-29｜**状态**：待人工审批后启动（严禁自动启动）｜**并行关系**：可与 **W5（C2R/C3/Console）** 并行开发（注意 `ai/*/app/core/health.py` 由 W4/W5 明确划界，禁止双写）。

---

## 一、分支与工作区规范

| 项 | 约定 |
|---|---|
| **统一集成基线分支** | `integration/qsr-phase35`（代码验证点 `4810f5d`，拉取分支前以最新推送 HEAD 为准） |
| **专属开发分支** | `fix/qsr-w4-ai-m3-m4`（**必须**从 `integration/qsr-phase35` 创建，严禁从 `main` 或 `develop` 拉取） |
| **专属 Worktree** | 建议复用 W2 释放后的 `E:\EAOP-worktree-c2-remediation` 或新建 `E:\EAOP-worktree-qsr-w4`（核查 `E:\` 剩余 `>= 15 GB`） |
| **允许修改目录** | `ai/model-gateway/`、`ai/agent-engine/`（不含 `ai/*/app/core/health.py` 若由 W5 统一改，或由 W4 一并完成 `C2R-01` 并在交接单注明） |
| **禁止修改目录** | `shared/`（W1/总控唯一负责）、`.github/workflows/`（W1/总控唯一负责）、`platform/iam/`、`apps/`、`infrastructure/`、`tests/scripts/` |

> **禁止重复开发项**：`M4-03`（`Session.after_begin` RLS）与 `MGW-05`（Dockerfile + `/health/ready` 503）已吸收进 `integration/qsr-phase35` 并通过实时 CI，**禁止重复实现**。

---

## 二、负责修复缺陷清单（2 Critical + 8 High + 关联 Medium）

### 2.1 Critical 缺陷（2 项 — 最高优先级，全集团剩余最后 2 项 Critical）
| 缺陷编号 | 模块 | 核心整改要求 |
|---|---|---|
| **`M4-01`** | Agent Engine | `ai/agent-engine/app/runtime/langgraph_engine.py:448-580` 的 `_node_tool_policy_gate` 必须遍历校验**全部** `pending_tool_calls`（禁止仅检 `pending[0]`），任一工具被拒则整批拒绝；多工具需审批时按 `tool_call_id + tool_name + canonical_args_sha256` 逐项关联 `AgentApproval`；`tools/executor.py:execute_authorized_tool` 入口强制复验 `tool.enabled`、`agent_tool_allowlist`、`identity.permissions` 及审批单状态。 |
| **`MGW-01`** | Model Gateway | `ai/model-gateway/app/services/registry_service.py:258-271` 与 `invocation_service.py:303-377,529-664`：将路由预检、密钥解密与 `AIKeyAccessAudit` 拆入独立短事务立即 `commit()`（`last_used_at` 节流更新），**严禁在外部 LLM HTTP/SSE 期间持有任何未提交 DB 事务与连接池槽位**。 |

### 2.2 High 缺陷（8 项）
| 缺陷编号 | 模块 | 核心整改要求 |
|---|---|---|
| **`M4-02`** | Agent Engine | `app/core/security.py` 委托 `eaop_platform_core.ssrf.validate_endpoint_url` 实现 DNS 解析与 IP 段拦截；`tools/executor.py` 仅在目标主机命中 `ALLOWED_INTERNAL_TOOL_HOSTS` 白名单时才允许透传用户 RS256 Bearer JWT。 |
| **`M4-04`** | Agent Engine | `app/services/run_service.py` 与 `langgraph_engine.py`：查库强校验 `approved_approval_id`（`status=='APPROVED'`、`run_id`、`tool_name`、参数哈希一致且 `reviewed_by != requested_by`）；`auto_resume` 严格使用**发起人身份权限交集**续跑，严禁继承审批人更高权限；存在 `PENDING` 审批的 `WAITING` 任务禁止无单手动 `/resume`。 |
| **`M4-05`** | Agent Engine | 保留 W1 已统一的 `probe_health()`/`check_health()`/`reset_connection(expected_client=None)`；新增 `COORDINATOR_FAIL_CLOSED_ON_REDIS_ERROR=True`（配置 `REDIS_URL` 时默认开启，故障返 503 杜绝 `memory_fallback` 脑裂）；心跳同步续期 DB `lease_expires_at`；终态提交改为条件 `UPDATE agent_runs SET ... WHERE id=:id AND fencing_token=:expected`；`create_run` 捕获 `IntegrityError` 回查已有 Run 保证幂等。 |
| **`T-05`** | Agent Engine 测试 | 扩展 Mock Gateway 支持多 `[CALL_TOOL:...]` 响应，新增 4 组多工具混合阻断测试、SSRF DNS/302 测试、跨租户/低权/防提权 HITL 回归测试。 |
| **`MGW-02`** | Model Gateway | `app/security/ssrf.py` 委托 `eaop_platform_core.ssrf.validate_endpoint_url`；`adapters/base.py` 的 `httpx.AsyncClient` 强制 `trust_env=False`、`follow_redirects=False`。 |
| **`MGW-03`** | Model Gateway | `app/routing/rate_limiter.py` 将多作用域 RPM/TPM/并发检查与写入封装为两阶段单段原子 Lua 脚本（全检后全写），`release` 用原子 Lua 保证下限为 0，并发 TTL 动态覆盖最大读超时，保留 `probe_health()`/`check_health()`/`reset_connection(expected_client=None)` 契约。 |
| **`MGW-04`** | Model Gateway | `invoke_rerank` 补齐预算、限流、超时、失败日志与指标；将模型级配额与异币种预算校验下沉至 `execute_with_failover` 候选切换点并按实际 `chosen` 核销；入口强制校验 `AITenantQuota.max_request_bytes`。 |
| **`MGW-06`** | Model Gateway | `ClaudeAdapter` 将 `input_tokens` 归一化为含缓存总输入（或拆分未缓存字段），消除 `pricing_service.py` 重复扣减；非 OpenAI 流式适配器无上游 usage 时不发伪 0 以便触发估算兜底。 |
| **`T-06`** | Model Gateway 测试 | 新增 `/api/v1/ai/rerank`、`/api/v1/ai/embeddings` 鉴权/限流/计费测试、Failover 异币种预算拦截测试，以及真实 PG16 **5 并发慢请求无行锁阻塞测试**（验证 `MGW-01`）。 |
| 关联 Medium | M3 / M4 | 推荐顺带修复：`MGW-07`（SSE `finally` 使用 `asyncio.shield` + 独立短事务）、`MGW-08`（分析改 SQL `GROUP BY` + `_profile_cache` 有界化）、`M4-07`（去掉未知角色默认 `ai:agent:run` + `_profile_cache` 有界化）、`M4-08`（多步跨币种成本分币种汇总）。 |

---

## 三、公共契约与验收门槛

- **Shared 契约**：复用 `shared/platform_core`（`ssrf`、`redaction`、`health`）与 `shared/iam_sdk`，参考 W3 `platform_bridge.py` 模式实现 Monorepo 与容器兼容导入；如需改动 `shared/` 或 `.github/workflows/`，提交跨模块变更申请（CMR）由总控处理。
- **验收门槛**：
  1. `CI - EAOP Model Gateway (M3)`、`CI - EAOP Agent Engine (M4)`、`CI - EAOP M3/M4/Console Deployment Readiness` 全部 Job 绿灯（含实时 PG16 `T-01` 负向对照、5 并发无行锁阻塞、Redis 7 Lua 原子限流与 `FAIL_CLOSED` 503）。
  2. 严禁调用未经授权的付费商业 LLM，使用 `mock` / 本地隔离 stub 完成全部回归。
  3. 完成后推送 `origin/fix/qsr-w4-ai-m3-m4`，**禁止擅自合并 `integration/qsr-phase35`/`develop`/`main`**。
- **虚拟机隔离测试排期**：**Slot 3**（与 W5 串行使用隔离容器端口）。
