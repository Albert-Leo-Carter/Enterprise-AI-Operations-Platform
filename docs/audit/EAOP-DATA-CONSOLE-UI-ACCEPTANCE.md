# EAOP Console `/data-assets` 工作台接入 Phase 4 企业统一数据平台验收报告

**分支**：`feature/data-console-ui`（基于 `origin/develop` `3bf715f`）  
**验收日期**：2026-12-29  
**后端对接服务**：`eaop-data-platform-api`（`data/` · 端口 `8093` · `/data-api`）  
**交付范围**：仅限 `apps/eaop-console/`、`tests/scripts/test_w5_c2r_int01_gates.py`、`README.md` 与本验收文档（严格遵守并行防冲突红线，未触碰 `data/`、`apps/supplychainx/`、`platform/`、`ai/`、`shared/`、`.github/`、`infrastructure/`、`apps/reconcilex/`、`apps/iam-admin/`）。

---

## 1. 交付清单与核心能力核验

### 1.1 API 客户端、反向代理与 CON-01 403 安全门禁
- **`apps/eaop-console/src/api/client.ts`**：新增 `DATA_API_BASE` (`/data-api`) 与 `dataClient`（自动注入 `X-EAOP-App-Id: eaop_console`、RS256 Bearer Token、`X-Trace-Id`，继承单飞 401 Refresh Token 轮换与有界 GET 瞬态重试）。
- **`apps/eaop-console/src/types/dataPlatform.ts` & `src/api/dataPlatform.ts`**：严格对齐 `data/` 五大子域真实 Pydantic v2 契约（`/health/ready` 及 `/api/v1/data/{integrations,metadata,governance,quality,lineage}/*`）。
- **`apps/eaop-console/nginx.conf` & `vite.config.ts`**：
  - 新增 `location /data-api/` 反向代理至 `http://eaop-data-platform-api:8093`（开发环境支持 `VITE_DATA_PROXY_TARGET`，默认 `http://127.0.0.1:8093`）。
  - 统一 CON-01 403 正则已补入 `data`：`^/(?:(?:iam|ai|agent|orch|rag|obs|wf|data)-api/)?(?:metrics|internal|api/v1/internal)(?:/|$)`。
- **`tests/scripts/test_w5_c2r_int01_gates.py`**：补充 `/data-api/internal`、`/data-api/metrics`、`/data-api/api/v1/internal` 403 拦截断言与合法业务端点放行断言。

### 1.2 `/data-assets` 五大数据子域工作台（零假数据 + 总部只读监管 + 竞态防串显）
保留已有 **M6 企业知识库与统一工具目录实时统计入口（`/rag-api`）** 与 **ReconcileX 数据接入桥接卡片**，点亮五大真实数据子域面板：
1. **数据集成（`DataIntegrationPanel.vue`）**：连接器登记（SFTP/HTTP/DB、SSRF 白名单提示、SFTP Host Key 指纹强校验、MultiFernet 凭据不回显）、同步任务触发（自动生成幂等键 + `Idempotency-Key` Header）、连接器详情抽屉（单调序号 `detailRequestSeq` 防竞态串显）与分页表格。
2. **统一元数据（`DataMetadataPanel.vue`）**：库/Schema/表/字段目录多条件检索（keyword / domain / pii_level / business_owner）、PII 敏感分级标签、资产登记与版本更新、字段与版本变更历史抽屉（单调序号 `drawerRequestSeq` 防竞态串显）与分页表格。
3. **数据治理（`DataGovernancePanel.vue`）**：字段分级分类策略管理、脱敏规则管理与实时脱敏预览（`POST /masking/preview`）、跨租户共享策略与实时访问决策评估（`POST /share-policies/evaluate` ALLOW/DENY 反馈）以及不可变治理审计流水（Append-Only 分页表格）。
4. **数据质量（`DataQualityPanel.vue`）**：支持 `COMPLETENESS` / `UNIQUENESS` / `RANGE` / `REGEX` / `DECIMAL_PRECISION` 5 类质量规则配置、DuckDB 实时探查执行、评分卡片及历史趋势图（复用 `EChartBox.vue`，无探查记录时诚实空态不伪造趋势数据）。
5. **血缘图谱（`DataLineagePanel.vue`）**：表级（`TABLE`）/字段级（`FIELD`）节点登记、血缘边登记（明确拦截并高亮提示 `409 DATA_LINEAGE_CYCLE_DETECTED` 防环错误）、下游影响面（Impact）与上游溯源（Provenance）分层视图（单调序号 `analysisRequestSeq` 防竞态串显）。
6. **总部只读监管模式与权限控制**：当 `is_hq_supervisory_session=true` 或包含 `GROUP_HQ_SUPERVISORY_VIEW` 角色时，顶部展示只读监管横幅，强制禁用五大子域全部写操作按钮；非监管角色依据后端 `data:{integration,metadata,governance,quality,lineage}:{read,manage,execute}` 权限与角色映射控制操作可见性与可用性。

---

## 2. 自动化门禁与构建测试结果

| 验证项 | 执行命令 | 实测结果 |
| :--- | :--- | :--- |
| TypeScript 类型检查 | `npx vue-tsc --noEmit` | **PASS（0 错误）** |
| Console 全量 Vitest 单元测试 | `npx vitest run` | **PASS（13 个测试文件 / 59 个用例全部通过，含新增 `tests/data_assets.spec.ts` 7 项专项测试）** |
| 生产构建 | `npx vite build` | **PASS（2403 modules，`DataAssetsView` 产物体积 92.29 kB / gzip 23.91 kB）** |
| CON-01 Nginx 403 门禁回归 | `pytest tests/scripts/test_w5_c2r_int01_gates.py -v` | **PASS（4/4 通过，含 `/data-api/internal` 与 `/data-api/metrics` 403 断言）** |

---

## 3. 本地隔离全链路浏览器 E2E 验收（`data/` `:18093` + Console `:18092`）

在不触碰现网容器与 `E:\ReconcileX` 的前提下，于本地隔离启动 `data/` 真实后端（`:18093` + 独立临时 SQLite 库 + 本地 RS256 IAM 验签桩 `:18090`）及 Console Vite 前端（`:18092`），完成全链路浏览器实测：

1. **连接器登记与幂等同步**：登记 SFTP 连接器 `erp_sftp_e2e`（绑定 `SHA256:...` 指纹）并触发同步，验证同步记录 `SUCCEEDED`（1/1 行，SHA-256 校验和 `0cf3d91d91957c85`）。
2. **统一元数据目录与版本抽屉**：登记资产 `eaop_erp.public.orders_e2e`，打开「字段与版本」抽屉验证字段清单与 `v1` 版本快照。
3. **数据治理策略、脱敏预览与不可变审计**：创建分类策略 `cls_phone_e2e`，验证 `CLASSIFICATION_POLICY_CREATED` 写入不可变审计流水，并执行实时脱敏预览返回 `[REDACTED_PHONE]` / `[REDACTED_EMAIL]`。
4. **DuckDB 数据质量探查与评分趋势**：创建 `DECIMAL_PRECISION` 规则 `qr_amt_e2e`，执行 DuckDB 实时探查，验证综合评分更新为 `100.00%`（1/1 规则通过）并记录至探查历史表。
5. **血缘图谱与 409 防环校验**：登记 `raw_orders`、`dwd_orders` 两节点并建立 `raw_orders -> dwd_orders` 边；尝试登记反向环边 `dwd_orders -> raw_orders` 触发 `409 DATA_LINEAGE_CYCLE_DETECTED` 并正确渲染红色防环提示；执行下游影响面分析（Impact）验证 `dwd_orders` 出现在 `Hop 1`。
6. **总部只读监管模式（`GROUP_HQ_SUPERVISORY_VIEW`）**：切换登录 `group_hq` 监管账号，验证顶部黄色只读监管横幅展示，且五大子域全部写操作按钮均处于禁用状态。
7. **前端稳定性**：全程 **0 `console.error`**、**0 未捕获 JS `pageerror` 异常**。
