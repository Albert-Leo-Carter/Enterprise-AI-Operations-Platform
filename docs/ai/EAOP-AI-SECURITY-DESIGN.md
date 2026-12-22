# EAOP Phase 3 AI 平台与集团门户安全架构设计

- **文档版本**：v1.0（M1 架构评审稿）
- **核心原则**：零信任前端、全链路 IAM 身份透传、数据库物理级 `FORCE RLS`、工具调用二次鉴权、RAG 租户硬过滤、高风险动作强制人工审批（SoD）、密钥与日志零泄露。

---

## 一、IAM 统一身份继承与零信任边界

所有 Phase 3 新建服务（`apps/eaop-console/`、`ai/runtime` 承载的 7 大 AI 模块）**严禁自建独立用户表、密码校验或令牌签发逻辑**，必须 100% 接入既有 `platform/iam/` 与 `shared/iam_sdk/`：

```mermaid
sequenceDiagram
    participant User as 集团用户（浏览器）
    participant Console as EAOP Console (Nginx :8092)
    participant IAM as platform/iam (:8090)
    participant AI as eaop-ai-api (:8095)
    participant Tool as Tool Registry / 业务 API
    participant PG as PG16 (eaop_ai FORCE RLS)

    User->>Console: 提交租户编码 + 账号 + 密码
    Console->>IAM: POST /iam-api/api/v1/auth/login
    IAM-->>User: RS256 Access Token + Refresh Token (单次轮换)

    User->>Console: 发起 Agent 运行 / RAG 查询 / 模型调用
    Console->>AI: Authorization: Bearer <RS256 JWT> + X-Trace-Id
    AI->>AI: shared/iam_sdk 验签(JWKS) + Redis 吊销/token_version 校验
    AI->>PG: SET LOCAL app.current_tenant_id = '<jwt.tid>'
    Note over AI,PG: 全程锁定 JWT 租户上下文，严禁 Agent 自行改写 tid

    opt Agent 触发外部工具 / MCP / 业务 REST
        AI->>Tool: 传递 VerifiedIdentity (sub, tid, roles, perms, trace_id)
        Tool->>Tool: 二次校验工具授权 + 用户真实 IAM 权限码（防提权）
        alt 工具标记 risk_level == HIGH / WRITE
            Tool-->>AI: 触发 LangGraph interrupt() -> 创建人工审批单 (PENDING)
        else 只读 / 低风险授权通过
            Tool-->>AI: 执行并返回审计留痕结果
        end
    end
```

### 十条不可妥协的安全铁律
1. **用户统一通过 IAM 认证**：登录、登出、Refresh 轮换、重放全族熔断、密码修改与租户切换全部由 `platform/iam` 负责。
2. **后端全量 JWT 验签**：`eaop-ai-api` 启动即加载 `shared/iam_sdk.IAMVerifier`，通过内部网络 `http://eaop-iam-api:8090/.well-known/jwks.json` 零共享私钥验签，并直连 `eaop-iam-redis` DB 0 校验 `jti`/`sid` 吊销与 `token_version`。
3. **Agent 工具调用必须二次鉴权**：即使某 Agent 绑定了工具清单，实际执行 `tool-registry` 调用时仍以 **当前触发用户的真实 `VerifiedIdentity` 权限集合 ∩ Agent 允许工具集 ∩ 租户授权工具集** 取交集校验（最小权限交集原则），彻底阻断“低权限用户借高权限 Agent 提权”。
4. **RAG 检索硬租户过滤**：向量检索与 BM25 全文检索均在 SQL/向量查询条件中强制注入 `tenant_id = :current_tenant_id` 与知识库访问控制列表（`visibility_scope` / `allowed_roles` / `org_unit_id`），绝不在召回后再在 Python 内存中过滤。
5. **严禁 Agent 自行更改租户上下文**：Agent 的 `State` 中 `tenant_id` 为只读不可变字段；任何 Prompt Injection 诱导切换 `tenant_id` 或访问其他子公司数据均被运行时上下文锁与 PG16 `FORCE RLS` 双重阻断。
6. **全量 AI 调用关联用户与租户**：每一次模型调用、Agent 节点执行、RAG 检索与工具调用均持久化 `tenant_id`、`user_id`、`session_id`、`trace_id`。
7. **高风险操作必须人工审批（HITL + SoD）**：标记为 `HIGH` 风险或写操作的工具/多 Agent 分支，LangGraph 强制 `interrupt()` 挂起检查点并生成待审批任务；审批人不得与发起人相同（SoD 禁自批，后端返回 `409 Conflict`）。
8. **前端隐藏菜单不能替代后端授权**：`apps/eaop-console` 的导航与按钮控制仅服务于 UX，后端每个端点均以 `Depends(require_ai_permission(...))` 强制拦截，越权统一返回 `403` 并写入安全审计日志。
9. **严禁跨子公司数据访问**：集团总部切入子公司仍遵循 Phase 2/2.5 的 **只读监管视角**（`is_hq_supervisory_session=true`），不允许越权修改子公司模型密钥、知识库或 Agent；子公司之间零可见、零切换、零交叉检索。
10. **严禁平台超管身份绕过普通租户边界**：`PLATFORM_SUPER_ADMIN` 在 `platform` 租户下管理平台级共享供应商模板与全局观测汇总，不得绕过 `FORCE RLS` 直接篡改任意子公司的私有知识库或对话记忆。

---

## 二、增量 IAM 权限目录规划（零破坏既有权限）

在 `platform/iam/app/domains/catalog.py` 中仅做 **纯增量追加**，不修改或删除任何现有 `eaop_iam` / `reconcilex` 权限码：

| 应用编码 | 权限码 | 说明 | 高敏标志 |
| :--- | :--- | :--- | :---: |
| `eaop_console` | `console:dashboard:read` | 访问集团企业智能运营中心驾驶舱与系统目录 | 否 |
| `eaop_ai` | `ai:model:read` | 查看本租户可用模型列表、健康状态与路由策略 | 否 |
| `eaop_ai` | `ai:model:manage` | 注册/编辑供应商、配置加密 API Key 与限流路由策略 | **是** |
| `eaop_ai` | `ai:model:invoke` | 通过统一模型网关发起推理调用 | 否 |
| `eaop_ai` | `ai:agent:read` | 查看 Agent 定义、运行历史、多 Agent 拓扑与日志 | 否 |
| `eaop_ai` | `ai:agent:manage` | 创建/编辑/启停 Agent 及绑定工具与知识库 | **是** |
| `eaop_ai` | `ai:agent:run` | 发起、恢复与取消 Agent 运行任务 | 否 |
| `eaop_ai` | `ai:approval:review` | 审批多 Agent 高风险挂起操作（强制 SoD 异人复核） | **是** |
| `eaop_ai` | `ai:kb:read` | 查看本租户已授权知识库与文档切片状态 | 否 |
| `eaop_ai` | `ai:kb:manage` | 创建知识库、上传/删除文档与触发重建索引 | **是** |
| `eaop_ai` | `ai:kb:query` | 执行 RAG 混合检索与引用溯源测试 | 否 |
| `eaop_ai` | `ai:memory:read` | 查看本人或本租户授权范围的记忆条目 | 否 |
| `eaop_ai` | `ai:memory:manage` | 配置记忆保留周期（TTL）与触发合规清理 | **是** |
| `eaop_ai` | `ai:tool:read` | 查看已注册 Function Calling / REST / MCP 工具目录 | 否 |
| `eaop_ai` | `ai:tool:manage` | 注册、更新、启停工具与配置租户授权范围 | **是** |
| `eaop_ai` | `ai:observability:read` | 查看本租户/集团 AI 成本、Token、延迟与异常审计 | 否 |

---

## 三、数据隔离与凭据加密规范

### 3.1 PostgreSQL 16 `FORCE RLS` 与 Append-Only 审计
`eaop_ai` 逻辑库由独立非超管角色 `eaop_ai_app`（`NOSUPERUSER NOBYPASSRLS`）访问：
- **租户隔离表**（全部开启 `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY`）：
  `ai_model_providers`, `ai_models`, `ai_routing_policies`, `ai_model_call_logs`, `ai_agents`, `ai_agent_runs`, `ai_agent_step_logs`, `ai_agent_checkpoints`, `ai_approval_requests`, `ai_knowledge_bases`, `ai_kb_documents`, `ai_kb_chunks`, `ai_memories`, `ai_tools`, `ai_tool_invocations`, `ai_mcp_servers`, `ai_audit_logs`。
- **只追加不可篡改表**（PG16 `BEFORE UPDATE OR DELETE` 触发器阻断任何改删）：
  `ai_model_call_logs`、`ai_tool_invocations`、`ai_audit_logs`。
- **跨租户切换自动 Flush**：直接复用 Phase 2.5 已实测验证的 `apply_async_rls_context()` 自动 `await session.flush()` 模式，防止单事务切换 `app.current_tenant_id` 时批处理写入落入错误 RLS 上下文。

### 3.2 密钥加密、脱敏与 SSRF 防护
1. **API Key 加密存储**：供应商 API Key 与 MCP 鉴权 Token 使用独立 `AI_CREDENTIAL_ENCRYPTION_KEY`（`MultiFernet`，支持密钥轮换）加密后存入 `api_key_encrypted`；接口返回仅展示脱敏尾号（如 `sk-****a9f2`），**严禁在 API 响应、Celery 参数、应用日志、LangGraph State 或错误堆栈中输出明文 API Key**。
2. **自定义模型端点 / REST 工具 / MCP Server SSRF 防护**：默认阻断云元数据地址（`169.254.169.254`）、链路本地地址与未显式列入 `AI_ALLOWED_INTERNAL_HOSTS` 白名单的内网 IP，防止恶意构造供应商或工具 URL 探测集团内网服务（如 `eaop-iam-postgres`、`reconcilex-postgres`）。
3. **Prompt 与记忆 PII 保护**：Memory 写入层与可观测日志层内置轻量确定性正则脱敏器（掩码银行卡号、身份证号、手机号、Bearer Token、密码字段），默认不将全量原始对话无差别永久落盘。

---

## 四、容器与网络隔离边界

| 维度 | 安全基线 |
| :--- | :--- |
| **容器用户** | `eaop-ai-api` 与 `eaop-ai-worker` 以非 root 用户 `appuser (uid=10001)` 运行 |
| **端口暴露** | `eaop-ai-api` 严格绑定 `127.0.0.1:8095`，仅通过 `eaop-console` Nginx（`8092`）对外提供受鉴权 API |
| **网关封锁** | `eaop-console/nginx.conf` 显式对 `/ai-api/metrics`、`/ai-api/api/v1/internal/`、`/iam-api/metrics`、`/iam-api/api/v1/internal/` 返回 `403` |
| **资源限额** | `eaop-ai-api` 内存上限 `768m`、`eaop-ai-worker` 内存上限 `768m`、`eaop-console` 内存上限 `128m`，防止单次大文档解析或并发任务挤占 ReconcileX / IAM 内存 |
| **仓库卫生** | 严禁提交 `.env`、真实模型 API Key、私钥或数据库转储；所有环境变量在 `.env.example` 中仅保留占位说明 |
