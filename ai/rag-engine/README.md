# EAOP RAG Engine, Knowledge Base, 5-Layer Memory & Tool Registry (`ai/rag-engine/`)

> **状态**：Phase 3 M6 后端全栈已实现（端口 `8098`，复用 `eaop_ai` PG16 逻辑库与独立版本表 `alembic_version_rag_memory`，Redis Key 前缀 `eaop:ai:m6:`）。

## 核心能力
1. **Knowledge Base (`/api/v1/ai/knowledge-bases/*`)**：多租户知识库管理、SHA-256 幂等入库、多格式解析与标题感知切片、短事务 `commit()` 后调用 M3 Embedding。
2. **Hybrid RAG (`/api/v1/ai/rag/*`)**：前置租户/组织/角色与文档级权限硬过滤、BM25 + Dense Vector 双路召回、RRF 倒数排名融合、Reranker 精排、强制引用溯源与 Append-Only 审计。
3. **5-Layer Memory (`/api/v1/ai/memories/*`)**：5 层受控记忆隔离（Redis 7 短期会话 + PG16 长期/运行/业务/企业知识记忆）、写入前 PII 脱敏、TTL 过期清理、合规隐私擦除，以及 M4 `LongTermMemoryInterface` 实现。
4. **Tool Registry (`/api/v1/ai/tool-registry/*`)**：OpenAPI/MCP/REST/Function 契约登记、多租户授权与 IAM 二次鉴权（越权 403 拦截）、`shared/platform_core` SSRF 阻断与 Redis 7 Fail-Closed 滑动窗口限流。
