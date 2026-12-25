# EAOP Phase 3 M4：集团统一 Agent Engine 技术实现文档

**所属层级**：EAOP 第二层（集团共享技术平台 · `ai/agent-engine/`）+ 第一层门户集成（`apps/eaop-console/`）  
**版本基线**：Phase 3 M4（Single-Agent Execution Engine v1.0.0）  
**服务端口（默认本地开发）**：`127.0.0.1:8096`

---

## 1. 架构定位与硬边界

`ai/agent-engine/` 是 EAOP 集团统一的单 Agent 执行与治理引擎，严格遵守三层架构边界：

1. **零重复模型适配**：Agent Engine 内部严禁引入任何大模型厂商 SDK 或硬编码 API Key。全部模型推理统一通过 [model_gateway.py](../../ai/agent-engine/app/clients/model_gateway.py) 调用 M3 统一大模型网关 `POST /api/v1/ai/chat/completions`，原样透传经 IAM 验签的用户 RS256 Bearer Token 与 `X-Trace-Id`，由 M3 完成厂商路由、限流、熔断与 `Decimal(18,6)` 多币种计费。
2. **权限最小化与不可篡改租户锁**：复用 `shared/iam_sdk/` 进行 RS256 JWKS 验签与单飞 `/auth/me` 融合；禁止 Agent 自行更改 `tenant_id`；每次工具调用均执行 **五层安全校验**（租户启用 → Agent 白名单 → 用户 IAM 权限交集与总部监管只读拒绝 → 输入 Schema 校验 → SSRF 护栏与超时重试）。
3. **单 Agent 边界透明**：M4 完整交付单 Agent 状态图执行、持久化检查点、受控工具、HITL SoD 审批与并发恢复；M5 多 Agent 编排（Supervisor / Planner-Executor）仅保留接口与前端规划提示，不在 M4 提前塞入。

---

## 2. 核心模块与文件布局

```text
ai/agent-engine/
├── app/
│   ├── api/v1/
│   │   ├── agents.py          # Agent 注册、版本历史、更新、启停
│   │   ├── tools.py           # 受控工具注册与租户工具发现
│   │   ├── runs.py            # Run 发起/幂等/恢复/取消/HITL SoD/拓扑/检查点/事件/观测汇总
│   │   └── router.py          # /api/v1/ai 路由聚合
│   ├── clients/
│   │   └── model_gateway.py   # M3 Model Gateway 统一 HTTP 推理客户端
│   ├── core/
│   │   ├── config.py          # Pydantic Settings（严格区分开发/生产）
│   │   ├── db.py              # Async/Sync SQLAlchemy 引擎管理
│   │   ├── errors.py          # 20 类结构化 AgentErrorCode
│   │   ├── iam_auth.py        # 复用 shared/iam_sdk（含 15s iat 漂移容忍与单飞融合）
│   │   ├── ids.py             # UUIDv7 与 agtr- Trace ID 生成器
│   │   ├── rls.py             # PostgreSQL 16 app.current_tenant_id 自动绑定
│   │   └── security.py        # 密钥/JWT/手机号/银行卡脱敏、Prompt 密钥拦截、SSRF 防护
│   ├── middleware/
│   │   └── request_guard.py   # Trace ID 注入与结构化异常处理
│   ├── models/
│   │   └── agent.py           # 9 张核心数据表 ORM 模型
│   ├── runtime/
│   │   ├── checkpointer.py    # 原生 LangGraph BaseCheckpointSaver（持久化至 agent_checkpoints）
│   │   ├── context_manager.py # 五层上下文隔离、Token 预算裁剪、工具结果摘要与 M6 Memory 接口预留
│   │   ├── coordinator.py     # Redis Lua 原子租约释放/续租、单调 fencing_token、并发上限与取消信号
│   │   ├── langgraph_engine.py# LangGraph StateGraph 5 节点单 Agent 执行图与检查点续跑
│   │   └── state_machine.py   # 严格 9 态生命周期 FSM + fencing_token 防过期提交
│   ├── schemas/agent.py       # Pydantic v2 请求/响应 DTO
│   ├── services/
│   │   ├── registry_service.py# Agent 定义/不可变版本快照/工具注册
│   │   └── run_service.py     # 运行编排、幂等键、租约、HITL SoD、崩溃恢复、单 Agent 拓扑生成
│   ├── telemetry/metrics.py   # Prometheus /metrics 指标注册
│   └── main.py                # FastAPI 应用入口与 /health/live /health/ready
├── migrations/
│   ├── env.py                 # 独立版本表 alembic_version_agent（与 M3 共存 eaop_ai）
│   └── versions/0002_init_agent_engine.py
├── tests/                     # 5 个测试模块、17 个 pytest 用例覆盖 21 类验收场景
├── Dockerfile
├── docker-compose.yml
└── pyproject.toml
```

---

## 3. 数据库设计与 `eaop_ai` 共存机制

复用 M3 规划的逻辑数据库 `eaop_ai` 与非超级用户角色（`eaop_ai_owner` / `eaop_ai_app` `NOBYPASSRLS`），通过 `migrations/env.py` 指定独立版本表 **`alembic_version_agent`**，与 M3 的 `alembic_version`（`0001_init_model_gateway`）零冲突共存，不改动任何已提交迁移历史。

`0002_init_agent_engine.py` 新增 9 张表与 12 个业务索引：

| 表名 | 职责 | PG16 安全策略 |
|---|---|---|
| `agent_definitions` | 租户隔离 Agent 注册主表（含模型策略、工具白名单、版本） | `FORCE RLS` |
| `agent_versions` | Agent 配置与 Prompt 不可变版本快照 | `FORCE RLS` |
| `agent_tools` | 租户受控工具注册表（`FUNCTION_CALLING` / `INTERNAL_REST` / `MCP`） | `FORCE RLS` |
| `agent_runs` | 任务持久化记录、幂等键、状态机、租约截止时间、单调 `fencing_token`、精确成本 | `FORCE RLS` |
| `agent_checkpoints` | LangGraph 原生检查点持久化与脱敏状态摘要（含 `agent_version` 与 `completed_nodes`） | `FORCE RLS` |
| `agent_run_events` | 全链路节点、模型与恢复追踪日志 | `FORCE RLS` + **Append-Only 触发器** |
| `agent_tool_calls` | 工具调用参数/脱敏回执/权限拒绝/超时审计与防重依据 | `FORCE RLS` + **Append-Only 触发器** |
| `agent_approvals` | 高风险工具 HITL 审批请求（强制 `requested_by != reviewed_by` SoD） | `FORCE RLS` |
| `agent_session_memories` | 带 TTL 的短期会话摘要存储 | `FORCE RLS` |

---

## 4. LangGraph 执行图、幂等防重与并发恢复设计

### 4.1 9 态生命周期与 5 节点状态图

- **9 态 FSM**：`DRAFT` → `READY` → `QUEUED` → `RUNNING` ↔ `WAITING` → `SUCCEEDED` / `FAILED` / `CANCELLED` / `TIMEOUT`。其中 `SUCCEEDED` 与 `CANCELLED` 为严格终态，禁止任何非法状态跳转或误恢复。
- **StateGraph 5 节点**：`START` → `prepare_context` → `reason_model` → `tool_policy_gate` → `execute_tools` → `finalize_run` → `END`。
- **LangGraph 1.3.4 兼容性**：状态字段使用 `last_checkpoint_id` 规避 Pregel 保留通道名 `checkpoint_id` 冲突；每个节点执行前强制校验不可变 `tenant_id`。

### 4.2 幂等、租约与业务副作用保护

1. **请求级幂等**：`(tenant_id, idempotency_key)` 唯一约束，重复提交直接返回已有 `AgentRun`（`idempotent_reused=true`），不重复触发推理。
2. **分布式租约与单调栅栏**：Redis 键严格使用 `eaop:ai:agent:` 前缀，全量设置有限 TTL（绝无永久锁、绝不执行 `FLUSHDB`/`FLUSHALL`），释放与续租通过 Lua 原子校验 `owner_token`，并生成单调递增 `fencing_token`；任务写回数据库前校验 `run.fencing_token == lease.fencing_token`，拒绝过期持锁者覆盖。
3. **工具回执防重与 `X-Idempotency-Key`**：`ToolExecutor.execute_authorized_tool` 执行前检索 `agent_tool_calls` 中同 `(tenant_id, run_id, step_number, tool_name, input_args)` 的 `SUCCEEDED` 回执，命中即复放回执不再重复执行；所有 `INTERNAL_REST` 与 `MCP` 外呼均携带确定性 `X-Idempotency-Key: eaop-tool:<run_id>:<step>:<call_id>`。
4. **跳过已完成节点恢复**：从检查点恢复时，若 `final_answer` 已落盘且无待执行工具，路由直接收敛至 `finalize_run`，不重复调用模型；若 `prepare_context` 已完成则复用历史上下文。

---

## 5. EAOP Console 第一层集成

复用 `apps/eaop-console/` 现有 Deep Space & Midnight Obsidian Design System（未新建第二套前端）：

- **Vite 代理与统一 Client**：新增 `/agent-api` 代理（默认 `http://127.0.0.1:8096`）与 `agentEngineClient`（共享单飞 Token 刷新与统一错误解析）。
- **Agent Workspace（`/agents`）**：拆分为 `AgentsView.vue`、`AgentRegistryDialog.vue`、`AgentRunWorkbench.vue` 与 `AgentRunInspectorPanel.vue`，提供 Agent/工具注册、运行工作台、幂等命中展示、HITL SoD 审批队列、单 Agent LangGraph 实时 SVG 拓扑、PG16 检查点列表与一键续跑、Append-Only 事件日志及过期 Worker 崩溃恢复入口。
- **多 Agent 编排页（`/orchestration`）与总览（`/dashboard`）**：`/orchestration` 保持 M5 多 Agent 诚实未上线提示，同时支持选择真实 M4 单 Agent 运行查看真实拓扑；`/dashboard` 在 Agent Engine 在线时点亮真实 Agent 数量、运行次数与成功率指标，离线时诚实回退为空状态。
