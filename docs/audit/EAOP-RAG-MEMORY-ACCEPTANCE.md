# EAOP Phase 3 M6 后端验收报告（Knowledge Base + RAG + 5-Layer Memory + Tool Registry）

- **验收分支**：`feature/rag-memory`（基线 `origin/develop` / `c8204c6` / `v3.5.0-qsr`）
- **验收结论**：**后端全栈与远端 CI 门禁 PASS**（注：`apps/eaop-console/` 前端门户对接按并行授权留作 **M6-UI** 阶段在 M5+M6 后端合入后统一收口）
- **现网零触碰声明**：全程未触碰任何现网生产容器、现网 PG16/Redis 数据卷及 `E:\ReconcileX`，未合并 `develop` 或 `main`。

---

## 一、验收矩阵与证据

| 验收维度 | 检查项 | 验证方式 | 结果 |
| :--- | :--- | :--- | :---: |
| **Knowledge Base & RAG** | 多格式文档解析、SHA-256 幂等防重、BM25+向量双路召回、RRF 融合与 Rerank、强制引用溯源、组织/角色/文档级前置权限硬过滤、跨租户隔离、M3 `/embeddings` & `/rerank` 桥接 | `tests/test_kb_and_rag_hybrid.py` + CI | **PASS** |
| **5-Layer Memory** | 5 层记忆分类、Layer 2 `LONG_TERM_USER` 同租户本人严格隔离、Layer 5 审批治理、写入前 PII/凭据脱敏、TTL 过期清理、隐私一键擦除（PG16+Redis）、M4 `LongTermMemoryInterface` 实现、Redis Fail-Closed `503` | `tests/test_memory_5_layers.py` + CI | **PASS** |
| **Tool Registry** | OpenAPI/MCP 契约登记、SSRF 阻断（`127.0.0.1`/`localhost`/`169.254.169.254`/`10.0.0.5`/`[::ffff:127.0.0.1]`/`metadata.google.internal`/`.local`）、IAM 二次鉴权越权 `403` 拦截、HQ 监管只读拦截、多租户授权与 RPM 覆盖、Redis 7 Lua Fail-Closed 限流、`X-Tenant-Id` 伪造 `403` | `tests/test_tool_registry_security.py` + CI | **PASS** |
| **数据库与 Alembic 隔离** | `0001_init_rag_memory` upgrade -> downgrade -> re-upgrade 循环；独立版本表 `alembic_version_rag_memory` 与 M3（`alembic_version`）和 M4（`alembic_version_agent`）同库共存；非超管 `NOBYPASSRLS` 角色下 9 表 `FORCE RLS` + `Session.after_begin` + 3 审计表 Append-Only 防篡改 | 真实 `postgres:16-bookworm` CI 门禁（`EAOP_REQUIRE_LIVE_PG16=1`） | **PASS** |
| **Redis 7 实测门禁** | `eaop:ai:m6:` 统一前缀、Layer 1 短期会话 TTL 与前缀擦除、Lua 原子滑动窗口限流与断连 Fail-Closed | 真实 `redis:7-alpine` CI 门禁 | **PASS** |
| **容器构建与健康检查** | 非 root `appuser` Dockerfile 打包 `shared/iam_sdk` 与 `shared/platform_core`、`/health/live` (`200`)、`/health/ready` (`200`/`503`)、`/metrics` | `ci-rag-memory.yml` Docker Build Check + `test_health_and_live_pg16_redis7.py` | **PASS** |
| **并行防冲突红线** | 严禁修改目录零变更（`apps/eaop-console/`、`README.md`、`ai/orchestration/`、`ai/model-gateway/`、`ai/agent-engine/`、`shared/`、`platform/`、`infrastructure/`、`apps/reconcilex/`、`apps/iam-admin/`） | `git diff --name-only origin/develop` | **PASS** |

---

## 二、遗留与后续收口说明

1. **EAOP Console 前端对接（M6-UI）**：按并行防冲突要求，本次未修改 `apps/eaop-console/`，待 M5（`feature/multi-agent`）与 M6（`feature/rag-memory`）后端统一合入 `develop` 后，在 M6-UI 阶段完成知识库管理、RAG 检索测试台、5 层记忆治理与工具目录门户联调。
2. **未实测项诚实标注**：真实 Milvus 2.6.25 集群向量写入与真实云端商业 Embedding/Rerank 上游模型在本分支保持 `NOT TESTED`（当前通过 M3 Model Gateway HTTP 契约测试与 PG16 混合引擎实测验证）。
