# EAOP Unified Agent Engine (`ai/agent-engine/`)

**Phase 3 M4** — 集团统一单 Agent 运行引擎，归属 EAOP 三层产品架构之第二层集团共享技术平台。

## 核心能力
- **Agent 注册中心与版本管理**：Schema 严格校验、版本快照（`agent_versions`）、租户隔离（PG16 `FORCE RLS`）。
- **严谨生命周期状态机**：`DRAFT → READY → QUEUED → RUNNING ⇄ WAITING → SUCCEEDED / FAILED / CANCELLED / TIMEOUT`，禁止非法跳转。
- **LangGraph 1.3 原生执行内核**：统一不可变租户上下文 `StateGraph` + PostgreSQL 16 持久化 `BaseCheckpointSaver`（`agent_checkpoints`）。
- **零重复模型适配**：所有大模型推理严格经由 M3 统一 Model Gateway（`POST /api/v1/ai/chat/completions`），零硬编码供应商密钥。
- **统一 Tool Calling 与 IAM 二次鉴权**：支持 `FUNCTION_CALLING`、`INTERNAL_REST`（SSRF 守卫）与 `MCP` 工具适配；按“用户真实权限 ∩ Agent 白名单”取最小交集校验。
- **高风险 HITL 人工审批（SoD）**：命中 `HIGH` 风险或 `requires_approval` 工具自动中断检查点并进入 `WAITING`，严格禁止发起人自批（`409 Conflict`）。
- **并发租约、幂等与故障恢复**：支持 `Idempotency-Key`、Redis TTL 分布式锁 + 单调递增 Fencing Token、取消信号、超时保护及过期 Worker 断点恢复。

## 本地测试
```bash
cd ai/agent-engine
pytest -v
```
