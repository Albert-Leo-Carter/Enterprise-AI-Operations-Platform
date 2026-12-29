# EAOP Phase 3 M6-UI 验收报告：Console 接入知识库 / Hybrid RAG / 五层记忆 / 统一工具目录

- **分支**：`feature/m6-console-ui`（基于 `origin/develop` / `4606ce7`）
- **交付范围**：仅限 `apps/eaop-console/`、`README.md` 与本验收文档；严格遵循并行开发防冲突红线，未触碰 `ai/`（含 `ai/observability/`）、`.github/workflows/`、`shared/`、`platform/`、`infrastructure/`、`apps/reconcilex/`、`apps/iam-admin/`，以及 M7 目标页 `views/dashboard/` 与 `views/analytics/`。
- **验收日期**：2026-12-29

---

## 一、核心交付清单

| 类别 | 文件路径 | 交付内容 |
| :--- | :--- | :--- |
| **API 契约与客户端** | `apps/eaop-console/src/types/ragMemory.ts`<br/>`apps/eaop-console/src/api/client.ts`<br/>`apps/eaop-console/src/api/ragMemory.ts`<br/>`apps/eaop-console/src/api/contracts.ts` | 新增 `RAG_API_BASE` (`/rag-api`) 与 `ragClient`（继承 RS256 Bearer、单飞 401 Refresh、`X-Trace-Id` 与有界 GET 重试）；1:1 映射 `ai/rag-engine/app/schemas/m6.py` 全部 4 大域接口（Knowledge Base、Hybrid RAG、5-Layer Memory、Tool Registry）。 |
| **企业知识库与文档管线** | `apps/eaop-console/src/views/knowledge/KnowledgeView.vue`<br/>`apps/eaop-console/src/views/knowledge/components/KnowledgeBasePanel.vue` | 接入 `/api/v1/ai/knowledge-bases/*`：知识库 CRUD、ACL 范围配置（`TENANT_ALL`/`ORG_SCOPED`/`ROLE_SCOPED`）、本地文件上传（MD/TXT/JSON/CSV/HTML 文本与 PDF/DOCX/XLSX Base64）及正文粘贴入库、文档列表（SHA-256 / Chunk 数 / 索引状态）与切片抽屉预览。 |
| **Hybrid RAG 检索与溯源** | `apps/eaop-console/src/views/knowledge/components/HybridRagPanel.vue` | 接入 `POST /api/v1/ai/rag/query` 与 `GET /api/v1/ai/rag/audits`：支持多库筛选、Top-K、BM25/向量权重、M3 Reranker 开关；结构化展示 `citation_id`、`filename`、`section_title`、`page_anchor`、`score`/`rrf_score`/`rerank_score` 与零 `v-html` 的安全 `<mark>` 关键词高亮。 |
| **五层受控记忆与隐私治理** | `apps/eaop-console/src/views/knowledge/components/FiveLayerMemoryPanel.vue` | 接入 `/api/v1/ai/memories/*`：5 层记忆筛选与列表（展示 PII/凭据脱敏内容、置信度、TTL 剩余状态）、写入记忆、跨授权层语义检索测试、TTL 过期物理清理（`/cleanup`）、隐私一键擦除（`/erase` 同步清理 PG16 + Redis）与合规审计抽屉。 |
| **统一工具目录与租户授权** | `apps/eaop-console/src/views/knowledge/components/ToolRegistryPanel.vue`<br/>`apps/eaop-console/src/views/data-assets/DataAssetsView.vue`<br/>`apps/eaop-console/src/composables/useNavigation.ts` | 接入 `/api/v1/ai/tool-registry/*`：工具目录登记/编辑/删除（OpenAPI/MCP/REST/Function、风险等级、RPM 限流、SSRF 后端校验）、租户细粒度授权管理（`ROLE`/`USER`/`ORG`/`APP` + `max_rpm_override`）、受控试调用抽屉与调用审计；`DataAssetsView.vue` 新增 M6 实时知识/工具资产摘要卡片与直达入口。 |
| **Nginx 与 Vite 反向代理** | `apps/eaop-console/nginx.conf`<br/>`apps/eaop-console/vite.config.ts` | 新增 `/rag-api/` 反向代理至 `http://eaop-rag-memory-api:8098`（`client_max_body_size 25m`、保留 `security_headers.conf`）；严格落实 `v3.5.0-qsr` 无尾斜杠 403 规则 `^/(?:(?:iam|ai|agent|orch|rag)-api/)?(?:metrics|internal|api/v1/internal)(?:/|$)`。 |
| **安全与诚实状态合规** | 全局 M6 面板 | 严格执行集团总部只读监管模式（`auth.isSupervisory` 下展示警示横幅并禁用所有写操作按钮）与真实 IAM 权限门控；M6 离线或无数据时诚实展示空状态，严禁伪造假数据。 |

---

## 二、自动化静态检查、单测与构建验证

| 检查项 | 命令 | 结果 |
| :--- | :--- | :--- |
| **TypeScript 类型检查** | `npm run typecheck` (`vue-tsc --noEmit`) | **PASS**（0 错误） |
| **Vitest 单元测试（含 M6 7 项新单测）** | `npm test` (`vitest run`) | **PASS**（9/9 测试文件通过，**32/32 用例全部通过**，覆盖 Knowledge Base、离线诚实空状态、HQ 只读监管、Hybrid RAG 高亮、五层记忆 TTL 清理、工具目录与租户授权、DataAssetsView 及 Nginx `/rag-api/` 403 正则校验） |
| **生产构建** | `npm run build` (`vue-tsc --noEmit && vite build`) | **PASS**（产物正常输出至 `dist/`） |
| **Nginx 403 与代理核验** | `tests/rag_memory.spec.ts` 正则与配置断言 | **PASS**（拦截 `/rag-api/metrics`、`/rag-api/metrics/`、`/rag-api/internal`、`/rag-api/internal/`、`/rag-api/api/v1/internal` 等；放行 `/rag-api/health/ready` 与全部 `/rag-api/api/v1/ai/*` 业务接口） |

---

## 三、本地隔离联调与浏览器 E2E 验收

在本地隔离环境（临时 SQLite + 内存 Redis 运行真实 `ai/rag-engine` `create_app()` 于 `127.0.0.1:18098` + 隔离 RS256 IAM Stub 于 `127.0.0.1:18090` + Console Vite 开发服务于 `127.0.0.1:18092`，未触碰现网容器或 `E:\ReconcileX`）执行了完整 11 步端到端浏览器验收：

1. **登录与鉴权（`/login` -> `/dashboard`）**：PASS（RS256 JWKS 就绪，成功登录并进入工作台）。
2. **M6 健康与空状态（`/knowledge`）**：PASS（显示「M6 知识与记忆引擎在线」，无数据时诚实展示 `知识库: 0` 空状态）。
3. **新建知识库**：PASS（创建 `e2e_finance_sop` / `E2E 财务对账制度库`，列表实时刷新并自动选中）。
4. **文档上传与切分入库**：PASS（提交 `sop_approval.md`，状态 `INDEXED`，生成 `Chunk 数 = 1`）。
5. **切片抽屉预览**：PASS（打开 `查看切片` 抽屉，完整展示原文切片与锚点）。
6. **Hybrid RAG 混合检索与溯源高亮**：PASS（检索 `5万元 审批`，命中 `sop_approval.md`，返回 `Score 0.6909` / `BM25 #1` / `Vec #1` / `Rerank: 0.5933`，安全渲染 2 处 `<mark class="rag-highlight">` 高亮）。
7. **五层记忆写入、脱敏、TTL 清理与隐私一键擦除**：PASS（含手机号文本写入后以 `[REDACTED_PHONE]` 脱敏展示，执行 TTL 清理与隐私一键擦除后物理清空）。
8. **统一工具目录登记与租户授权**：PASS（登记 `reconcilex.e2e.read`，打开租户授权抽屉并成功授予 `ROLE / TENANT_ADMIN`）。
9. **数据资产中心实时汇总（`/data-assets`）**：PASS（展示「M6 知识与工具资产在线」，实时统计 `已授权知识库 1 个 · 已登记工具 1 个`）。
10. **异常监控**：**0 未捕获页面异常（uncaught page exceptions）**；`/login`、`/knowledge` 初始加载与 `/data-assets` 均 **0 console error**（所有 `/rag-api/*` 与 `/iam-api/*` 请求均为 `200 OK`）。

---

## 四、并行防冲突与安全红线核查

- `git diff --name-only origin/develop` 仅包含 `apps/eaop-console/`、`README.md` 与 `docs/audit/EAOP-M6-CONSOLE-UI-ACCEPTANCE.md`。
- `apps/eaop-console/src/views/dashboard/` 与 `apps/eaop-console/src/views/analytics/` 保持原状零改动。
- 严禁修改目录（`ai/`、`.github/workflows/`、`shared/`、`platform/`、`infrastructure/`、`apps/reconcilex/`、`apps/iam-admin/`）零改动。
- 已推送至 `origin/feature/m6-console-ui` 并停止，未合并 `develop`/`main`，未触碰现网生产容器与 `E:\ReconcileX`。
