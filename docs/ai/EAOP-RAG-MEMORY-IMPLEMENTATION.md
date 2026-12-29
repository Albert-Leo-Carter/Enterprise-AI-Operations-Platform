# EAOP Phase 3 M6 实施报告：Knowledge Base + RAG Engine + 5-Layer Memory + Tool Registry

- **分支**：`feature/rag-memory`（基于 `origin/develop` / `c8204c6` / `v3.5.0-qsr`）
- **服务端口**：`127.0.0.1:8098`（`eaop-rag-memory-api`，非 root `appuser` 容器）
- **范围声明**：本分支交付 M6 后端全栈、独立 Alembic 迁移链、非 root Dockerfile 与 GitHub Actions 全量 CI 门禁；`apps/eaop-console/` 前端门户对接按并行防冲突授权留待 M5 + M6 后端合入后在 **M6-UI** 阶段统一联调。

---

## 一、模块化单体架构与代码布局

遵循 `docs/ai/EAOP-PHASE3-ARCHITECTURE.md` 与 `docs/architecture/EAOP-MODULE-BOUNDARY-AND-DEPENDENCY.md` 的模块化单体原则，M6 划分为 3 个独立领域包 + 1 个统一 FastAPI 运行时：

| 目录 | 职责与核心文件 |
| :--- | :--- |
| `ai/knowledge-base/` | 知识库领域包：`eaop_kb/parser.py`（MD/TXT/JSON/CSV/HTML/PDF/DOCX/XLSX 解析与 SHA-256 哈希）、`eaop_kb/chunker.py`（标题感知递归切分，默认 `chunk_size=600, overlap=80`）、`eaop_kb/acl.py`（`TENANT_ALL` / `ORG_SCOPED` / `ROLE_SCOPED` 与文档级 `visibility_override` 前置硬过滤） |
| `ai/memory/` | 5 层受控记忆领域包：`eaop_memory/layers.py`（5 层分类、默认 TTL 与 `eaop:ai:m6:` Redis Key 规范）、`eaop_memory/sanitizer.py`（复用 `shared/platform_core` 写入前 PII/凭据脱敏）、`eaop_memory/provider.py`（实现 M4 `LongTermMemoryInterface` 契约的 `M6LongTermMemoryProvider`） |
| `ai/tool-registry/` | 集团统一工具目录领域包：`eaop_tool_registry/contracts.py`（OpenAPI/MCP/REST/Function 契约校验与零信任 IAM 二次鉴权）、`eaop_tool_registry/rate_limiter.py`（Redis 7 Lua 原子滑动窗口 Fail-Closed 限流器，Key 前缀 `eaop:ai:m6:rl:tool:`） |
| `ai/rag-engine/` | 统一 M6 FastAPI 运行时与持久化底座：`app/main.py`、`app/core/*`（PG16 RLS、`shared/iam_sdk` 验签、`shared/platform_core` 健康检查、Redis 7 Fail-Closed）、`app/clients/model_gateway.py`（调用 M3 `/embeddings` 与 `/rerank`）、`app/services/*`、`app/api/v1/*`、`migrations/`（独立版本表 `alembic_version_rag_memory`）、非 root `Dockerfile` 与完整测试套件 |

---

## 二、核心 API 契约清单

1. **Knowledge Base (`/api/v1/ai/knowledge-bases/*`)**
   - `POST / GET / GET /{kb_id} / PATCH /{kb_id} / DELETE /{kb_id}`：多租户知识库管理与 ACL 配置
   - `POST /{kb_id}/documents`：文档入库（SHA-256 同库幂等防重 -> 解析切片 -> 短事务 `commit()` -> 调用 M3 Embedding -> 写 Chunk）
   - `GET /{kb_id}/documents`、`GET /{kb_id}/documents/{doc_id}/chunks`、`DELETE /{kb_id}/documents/{doc_id}`
2. **RAG Engine (`/api/v1/ai/rag/*`)**
   - `POST /api/v1/ai/rag/query`：四阶段混合检索管线（前置租户/组织/角色与文档级硬过滤 -> BM25 + 稠密向量双路召回 -> RRF 倒数排名融合 -> M3 Rerank 精排 -> 强制结构化引用溯源 `citation_id`/`kb_id`/`document_id`/`filename`/`section_title`/`page_anchor`/`rrf_score`/`rerank_score`/`snippet`）
   - `GET /api/v1/ai/rag/audits`：只读查询 RAG 脱敏审计日志
3. **5-Layer Controlled Memory (`/api/v1/ai/memories/*`)**
   - `POST / GET / DELETE /{memory_id}`：5 层记忆读写（Layer 1 `SHORT_TERM_SESSION` 存 Redis `eaop:ai:m6:mem:short:`；Layer 2 `LONG_TERM_USER` 严格 `tenant_id + owner_user_id` 本人隔离；Layer 5 `ENTERPRISE_KNOWLEDGE` 需管理员审批权限）
   - `POST /api/v1/ai/memories/retrieve`：跨授权层级语义+词法检索（同时支撑 M4 `LongTermMemoryInterface`）
   - `POST /api/v1/ai/memories/cleanup`：物理清理过期记忆（`expires_at <= now()`）并写入 Append-Only 审计
   - `POST /api/v1/ai/memories/erase`：隐私一键遗忘接口（同步擦除 PG16 与 Redis 短期会话记忆，非管理员禁止擦除他人记忆）
   - `GET /api/v1/ai/memories/audits`：只读查询记忆合规审计
4. **Tool Registry (`/api/v1/ai/tool-registry/*`)**
   - `POST / GET / GET /{tool_id} / PATCH /{tool_id} / DELETE /{tool_id}`：工具目录 CRUD 与 OpenAPI/MCP 契约登记（注册与更新期强制 SSRF 阻断）
   - `POST / GET /tools/{tool_id}/grants`：多租户工具细粒度授权（`ROLE` / `USER` / `ORG` / `APP` 与 `max_rpm_override`）
   - `POST /api/v1/ai/tool-registry/tools/{tool_id}/invoke`：IAM 二次鉴权（越权 `403`）-> SSRF 二次校验 -> 短事务 `commit()` -> Redis Fail-Closed 限流（`429`/`503`）-> `httpx.AsyncClient(trust_env=False, follow_redirects=False)` 执行 -> Append-Only 脱敏审计
   - `GET /api/v1/ai/tool-registry/audits`：只读查询工具调用审计

---

## 三、`v3.5.0-qsr` 安全与数据可靠性合规落实

1. **PG16 逻辑库复用与强隔离**：复用 `eaop_ai` 与非超管 `NOBYPASSRLS` 角色（`eaop_ai_owner` / `eaop_ai_app`），使用独立 Alembic 版本表 `alembic_version_rag_memory`（`0001_init_rag_memory`），与 M3（`alembic_version`）和 M4（`alembic_version_agent`）同库零冲突共存；9 张 M6 业务与审计表全部开启 `FORCE ROW LEVEL SECURITY`，3 张审计表（`ai_rag_query_audits`、`ai_memory_audits`、`ai_tool_invoke_audits`）绑定 `BEFORE UPDATE OR DELETE` Append-Only 触发器。
2. **事务与连接安全**：通过 `eaop_platform_core.rls.register_after_begin_rls_listener(Session)` 保证 `commit()` 后自动重绑 `app.current_tenant_id`；所有外部调用 M3 Embedding/Rerank 及 MCP/REST 工具前均显式 `await session.commit()` 释放数据库事务。
3. **SSRF、脱敏与 Fail-Closed**：直接复用 `shared/platform_core`（`validate_endpoint_url`、`redact_sensitive_text`、`mask_pii_dict`、`evaluate_readiness_checks`）与 `shared/iam_sdk`；Redis Key 统一前缀 `eaop:ai:m6:`，故障默认 Fail-Closed 返回 `503`；所有 `httpx.AsyncClient` 强制 `trust_env=False, follow_redirects=False`。
4. **并行防冲突边界**：严格未触碰 `apps/eaop-console/`、`README.md`、`ai/orchestration/`、`ai/model-gateway/`、`ai/agent-engine/`、`shared/`、`platform/`、`infrastructure/`、`apps/reconcilex/`、`apps/iam-admin/`。
