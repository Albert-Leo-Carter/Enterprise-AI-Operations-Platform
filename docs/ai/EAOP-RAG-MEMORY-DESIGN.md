# EAOP 企业知识库、RAG 混合检索与五层记忆架构设计

- **覆盖模块**：`ai/knowledge-base/`、`ai/rag-engine/`、`ai/memory/`
- **核心原则**：可插拔向量后端（兼容既有 Milvus 镜像与轻量 PG16 混合引擎）、租户与权限前置硬过滤、可验证引用溯源、五层可控记忆与合规遗忘机制。
- **文档版本**：v1.0（M1 架构评审稿）

---

## 一、企业知识库与文档入库流水线（`ai/knowledge-base/`）

```mermaid
flowchart LR
    UP["上传文档<br/>PDF / DOCX / XLSX / MD / TXT"] --> SHA["SHA-256 幂等去重 + 租户/ACL 标记"]
    SHA --> PARSE["格式解析器<br/>提取纯文本、章节标题、页码/Sheet 锚点"]
    PARSE --> CHUNK["结构化切片引擎<br/>标题感知 + 递归字符切分<br/>(chunk_size=600, overlap=80)"]
    CHUNK --> LEX["BM25 词法索引<br/>中英文分词 + PG16 tsvector"]
    CHUNK --> EMB["Embedding 适配层<br/>BGE / OpenAI / 离线哈希降级"]
    EMB --> VEC["可插拔 VectorStore<br/>默认 PG16 Hybrid · 可选 Milvus 2.6.25"]
```

### 1.1 知识库权限与可见性模型（`ai_knowledge_bases`）
- 每个知识库严格归属单一 `tenant_id`（PG16 `FORCE RLS` 物理隔离）；
- 支持三级租户内访问范围（`visibility_scope`）：
  1. `TENANT_ALL`：本租户全员只读检索；
  2. `ORG_SCOPED`：仅指定 `allowed_org_ids` 及其子部门成员可检索；
  3. `ROLE_SCOPED`：仅持有 `allowed_role_codes` 的用户可检索。
- 文档入库采用 Celery `q_ai_ingest` 异步队列，完整追踪文档状态机：`UPLOADED -> PARSING -> CHUNKING -> EMBEDDING -> INDEXED / FAILED`，支持门户实时查看每份文档的 Chunk 数、Embedding 数与失败重试。

---

## 二、RAG 混合检索引擎设计（`ai/rag-engine/`）

### 2.1 四阶段混合检索与溯源管线
1. **前置权限与租户硬过滤（Pre-Filtering）**：
   - 在检索执行前，根据调用者 `VerifiedIdentity`（`tenant_id`, `orgs`, `roles`）计算出精确允许的 `authorized_kb_ids` 集合；
   - 严禁“先全局检索 Top-K 再事后过滤”，避免跨租户/跨部门密级文档泄露或召回空洞。
2. **双路并行召回（BM25 + Dense Vector）**：
   - **稀疏词法路（BM25）**：精准命中订单号、制度编号、科目代码、专有名词（基于 `rank-bm25` / PG16 全文索引）；
   - **稠密语义路（Vector）**：捕捉语义近义表达，通过统一 `VectorStoreAdapter` 接口执行：
     - **`PgHybridVectorAdapter`（默认启动态）**：将归一化向量存储于 PG16 `ai_kb_chunks.embedding_json`（或升级 `pgvector`）并结合租户分片余弦计算，**零新增容器、零额外磁盘/内存负担**，完美适配当前 2.6 GB 剩余磁盘测试机；
     - **`MilvusVectorAdapter`（生产扩展态）**：无缝对接虚拟机已缓存的 `milvusdb/milvus:v2.6.25` 独立集合（按 `tenant_id` 分区键隔离，HNSW 索引 +标量过滤），仅需配置 `RAG_VECTOR_BACKEND=milvus` 与 `MILVUS_URI` 即可零代码切换。
3. **RRF 倒数排名融合（Reciprocal Rank Fusion）**：
   - 将 BM25 排名 $r_{\text{bm25}}$ 与向量排名 $r_{\text{vec}}$ 按公式 $\text{score}_{\text{RRF}}(d) = \frac{w_{\text{bm25}}}{k + r_{\text{bm25}}(d)} + \frac{w_{\text{vec}}}{k + r_{\text{vec}}(d)}$（默认 $k=60$）融合，兼顾精确关键词与语义相关性。
4. **Reranker 精排与强制引用溯源（Citation Provenance）**：
   - 支持可插拔 Reranker（对接 BGE-Reranker API / Model Gateway `/rerank` / 轻量交叉词元覆盖精排降级）；
   - 每条返回片段强制携带完整溯源对象：`{citation_id, kb_id, kb_name, document_id, filename, chunk_index, section_title, page_or_sheet, score, snippet}`，确保 Agent 回答与门户「RAG 检索测试台」100% 可回溯原文。

---

## 三、五层企业级记忆架构（`ai/memory/`）

针对企业运营场景，**严禁将所有用户对话无差别永久存储**。EAOP 将记忆严格划分为 5 层，每层定义清晰的归属边界、存储介质、隔离粒度与自动过期（TTL）策略：

| 记忆层级（`memory_type`） | 存储介质 | 隔离粒度 | 默认 TTL | 典型内容与用途 |
| :--- | :--- | :--- | :---: | :--- |
| **1. 短期会话记忆** (`SHORT_TERM_SESSION`) | Redis 7 DB 1 | `tenant_id + user_id + session_id` | `2 小时`（滑动过期） | 当前多轮对话滑动窗口上下文，过期自动销毁 |
| **2. 长期用户记忆** (`LONG_TERM_USER`) | PG16 `ai_memories` | `tenant_id + user_id` | `90 天`（用户可随时删除） | 经用户/策略提炼的个人偏好、常用分析视角（绝不存原始敏感流水） |
| **3. Agent 运行记忆** (`AGENT_RUN`) | PG16 `ai_memories` + `ai_agent_checkpoints` | `tenant_id + agent_id + run_id` | `30 天` | 单次多步推理的中间观察、工具返回摘要与反思记录 |
| **4. 业务任务记忆** (`BUSINESS_TASK`) | PG16 `ai_memories` | `tenant_id + app_code + business_key` | `180 天`（随业务归档清理） | 跨多轮处理的对账异常/审批工单上下文摘要，关联真实 `source_ref` |
| **5. 企业知识记忆** (`ENTERPRISE_KNOWLEDGE`) | PG16 + `ai/knowledge-base` | `tenant_id + ACL scope` | 随知识库版本生命周期 | 经人工审核沉淀的高价值 SOP、历史已闭环案例经验，必须审批后方可晋升至此层 |

### 3.1 记忆安全与生命周期治理
1. **严格隔离与过滤**：
   - `LONG_TERM_USER` 仅本人可读写（即使同租户其他普通用户亦不可读取他人私人记忆）；
   - `BUSINESS_TASK` 与 `ENTERPRISE_KNOWLEDGE` 遵循租户 `FORCE RLS` 与角色权限校验。
2. **写入前 PII 自动脱敏**：写入任何持久化记忆前，经由确定性敏感信息扫描器掩码手机号、身份证号、银行卡号、密码字段与 Bearer 令牌，禁止明文敏感凭据进入记忆库。
3. **来源追溯与合规清理**：每条记忆记录 `source_type`（`USER_EXPLICIT` / `AGENT_SUMMARY` / `APPROVED_CASE`）、`source_run_id`、`confidence`、`expires_at`；支持 Celery Beat 每日定时物理清除到期记忆（`expires_at < now()`），并提供合规按用户/按租户一键遗忘 API（`POST /api/v1/ai/memories/cleanup`），清理操作写入 `ai_audit_logs`。

---

## 四、核心数据库表结构（`eaop_ai` 库 · 全表 `FORCE RLS`）

| 表名 | 核心字段 | 安全约束 |
| :--- | :--- | :--- |
| `ai_knowledge_bases` | `id`, `tenant_id`, `code`, `name`, `description`, `visibility_scope`, `allowed_org_ids (JSONB)`, `allowed_role_codes (JSONB)`, `embedding_model_code`, `vector_backend`, `chunk_size`, `chunk_overlap`, `status`, `created_by` | `FORCE RLS`；唯一 `(tenant_id, code)` |
| `ai_kb_documents` | `id`, `tenant_id`, `kb_id (FK)`, `filename`, `file_type`, `file_size_bytes`, `sha256_hash`, `status`, `chunk_count`, `error_message`, `uploaded_by`, `created_at` | `FORCE RLS`；同知识库内 SHA-256 幂等防重 |
| `ai_kb_chunks` | `id`, `tenant_id`, `kb_id`, `document_id`, `chunk_index`, `section_title`, `page_anchor`, `content`, `token_count`, `embedding_json (JSONB)`, `vector_external_id`, `metadata (JSONB)` | `FORCE RLS`；支持 PG16 `tsvector` GIN 索引与外部 Milvus ID 双向映射 |
| `ai_memories` | `id`, `tenant_id`, `memory_type`, `owner_user_id`, `agent_id`, `app_code`, `business_key`, `content_redacted`, `source_type`, `source_run_id`, `importance_score`, `expires_at`, `created_at` | `FORCE RLS`；索引 `(tenant_id, memory_type, owner_user_id)` 与 `(expires_at)` |
