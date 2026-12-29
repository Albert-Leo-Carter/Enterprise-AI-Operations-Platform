# EAOP Knowledge Base (`ai/knowledge-base/`)

> **状态**：Phase 3 M6 后端已实现（模块化单体领域包，由 `ai/rag-engine/` 统一暴露 `/api/v1/ai/knowledge-bases/*` API）。

## 核心职责
- **多格式文档解析（`eaop_kb/parser.py`）**：支持 Markdown、TXT、JSON、CSV、HTML、PDF、DOCX、XLSX 解析，提取章节标题（`section_title`）与页码/Sheet 锚点（`page_anchor`），并计算 SHA-256 幂等哈希。
- **结构化切片（`eaop_kb/chunker.py`）**：标题感知递归字符切分（默认 `chunk_size=600, overlap=80`），保留完整溯源元数据与估算 Token 数。
- **前置权限硬过滤（`eaop_kb/acl.py`）**：在 PG16 `FORCE RLS` 租户隔离之上，前置执行知识库级（`TENANT_ALL` / `ORG_SCOPED` / `ROLE_SCOPED`）与文档级（`visibility_override`）硬过滤，未知策略默认 Fail-Closed。
