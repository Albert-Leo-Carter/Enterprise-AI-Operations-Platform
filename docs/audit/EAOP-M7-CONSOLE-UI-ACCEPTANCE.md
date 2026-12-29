# EAOP Phase 3 M7-UI 验收报告：驾驶舱与运营分析中心接入 M7 AI Observability 实时图表

- **分支**：`feature/m7-console-ui`（基于 `origin/develop` / `02c4006`）
- **交付范围**：仅限 `apps/eaop-console/`、`README.md` 与本验收文档；严格遵循目录边界与安全红线，零触碰 `ai/`、`.github/workflows/`、`shared/`、`platform/`、`infrastructure/`、`apps/reconcilex/`、`apps/iam-admin/`。
- **验收日期**：2026-12-29

---

## 一、核心交付清单

| 类别 | 文件路径 | 交付内容 |
| :--- | :--- | :--- |
| **API 契约与 `/obs-api` 客户端** | `apps/eaop-console/src/types/observability.ts`<br/>`apps/eaop-console/src/api/client.ts`<br/>`apps/eaop-console/src/api/observability.ts`<br/>`apps/eaop-console/src/api/contracts.ts`<br/>`apps/eaop-console/src/stores/console.ts`<br/>`apps/eaop-console/src/types/console.ts` | 新增 `OBS_API_BASE` (`/obs-api`) 与 `obsClient`（继承 RS256 Bearer、单飞 401 Refresh、`X-Trace-Id` 与有界 GET 重试）；1:1 对接 `ai/observability/app/api/v1/observability.py` 全部真实接口（`/overview`、`/cost-ledger`、`export_format=csv`、`/traces`、`/traces/{trace_id}`、`/alerts/rules`、`/alerts/evaluate`、`/alerts`、`/evaluations/datasets`、`/evaluations`、`/evaluations/{run_id}`），并在顶栏状态栏集成 M7 `/health/ready` 探活。 |
| **Nginx 与 Vite 反向代理** | `apps/eaop-console/nginx.conf`<br/>`apps/eaop-console/vite.config.ts` | 新增 `/obs-api/` 反向代理至 `http://eaop-observability-api:8099`，保留 `include /etc/nginx/security_headers.conf;`；严格落实 `v3.5.0-qsr` 无尾斜杠 403 规则 `^/(?:(?:iam|ai|agent|orch|rag|obs)-api/)?(?:metrics|internal|api/v1/internal)(?:/|$)`。 |
| **集团运营驾驶舱（M7 接入）** | `apps/eaop-console/src/views/dashboard/DashboardView.vue`<br/>`apps/eaop-console/src/views/dashboard/DashboardChartsGrid.vue` | 接入 M7 `/overview` 与 `/alerts` 实时指标：跨 M3/M4/M5/M6 请求量、错误率、P50/P95/P99 延迟、严格按币种分列的 `Decimal(18,6)` 成本卡片、跨模块请求/延迟与 P50/P95/P99 延迟百分位 `EChartBox.vue` 实时图表、M7 实时告警流水面板；支持总部 `GROUP_HQ_SUPERVISORY_VIEW` 只读监管横幅与跨子公司只读下钻选择器；离线/无数据时诚实展示空状态，零假数据。 |
| **运营分析中心（M7 4 大分析域）** | `apps/eaop-console/src/views/analytics/AnalyticsView.vue`<br/>`apps/eaop-console/src/views/analytics/components/CostLedgerPanel.vue`<br/>`apps/eaop-console/src/views/analytics/components/TraceExplorerPanel.vue`<br/>`apps/eaop-console/src/views/analytics/components/AlertsPanel.vue`<br/>`apps/eaop-console/src/views/analytics/components/EvaluationsPanel.vue` | 采用懒加载分栏工作台（防隐藏 Tab ResizeObserver 抖动）完整落地 M7 4 大分析域：① **多币种成本总账**（按币种独立 `Decimal(18,6)` 汇总卡片 + `EChartBox.vue` 每日成本/Token 趋势 + 脱敏 CSV 导出）；② **跨服务 Trace 追踪**（多维检索 + Span 时间线瀑布抽屉 + `eaop_ai` 同库源表只读关联计数）；③ **告警规则与流水**（SSRF 校验规则 CRUD、启停开关、实时评估试触发与 Redis 冷却去重提示、Append-Only 告警流水）；④ **Golden Dataset 与 Eval 评测**（基准集管理、Eval Run 触发、准确率/忠实度/幻觉率 `EChartBox.vue` 图表与脱敏用例明细抽屉）。总部只读监管模式强制禁用所有写按钮并由后端强拦截。 |
| **文档与里程碑收口** | `README.md`<br/>`docs/audit/EAOP-M7-CONSOLE-UI-ACCEPTANCE.md` | 更新 `README.md` 标记 **Phase 3 M1–M7 全栈已完成**，产出本验收文档。 |

---

## 二、自动化静态检查、单测与构建验证

| 检查项 | 命令 | 结果 |
| :--- | :--- | :--- |
| **TypeScript 类型检查** | `npm run typecheck` (`vue-tsc --noEmit`) | **PASS**（0 错误） |
| **Vitest 单元测试（含 M7 8 项新单测）** | `npm test` (`vitest run`) | **PASS**（10/10 测试文件通过，**40/40 用例全部通过**，覆盖驾驶舱在线/离线空态、总部 `GROUP_HQ_SUPERVISORY_VIEW` 只读横幅与写按钮禁用、多币种成本总账与脱敏 CSV 导出、Trace 检索与 Span 抽屉、告警规则与试触发、Golden Dataset 与 Eval 看板、`obsClient` 配置及 Nginx `/obs-api/` 403 正则校验） |
| **生产构建** | `npm run build` (`vue-tsc --noEmit && vite build`) | **PASS**（产物正常输出至 `dist/`，耗时 15.95s） |
| **Nginx 403 与代理核验** | `tests/observability.spec.ts` 正则与配置断言 | **PASS**（强拦截 `/obs-api/metrics`、`/obs-api/metrics/`、`/obs-api/internal`、`/obs-api/internal/`、`/obs-api/api/v1/internal`、`/obs-api/api/v1/internal/sync`；正常放行 `/obs-api/health/ready` 与全部 `/obs-api/api/v1/ai/observability/*` 业务接口） |

---

## 三、本地隔离联调与浏览器全链路 E2E 验收

在本地完全隔离环境（临时 SQLite + 内存 `ObsRedisStore` 运行真实 `ai/observability` `create_app()` 于 `127.0.0.1:18099` + 隔离 RS256 IAM Stub 于 `127.0.0.1:18090` + Console Vite 开发服务于 `127.0.0.1:18092`，零触碰现网容器与 `E:\ReconcileX`）执行了完整浏览器 E2E 验收：

1. **登录与鉴权（`/login` -> `/dashboard`）**：**PASS**（`sub_alpha` 账号通过 RS256 JWT 登录并跳转驾驶舱）。
2. **集团运营驾驶舱（`/dashboard`）**：**PASS**（展示「M7 观测在线」、跨模块请求量 `3 次` / `2 条独立调用链` / `3 个模块`、错误率 `33.33%`、P50 `620ms` / P95 `1394 ms` / P99 `1462.8ms`、多币种 `Decimal(18,6)` 成本分账卡片 `CNY 0.060000` 与 `USD 0.016500`，5 处 ECharts `<canvas>` 正常渲染）。
3. **运营分析中心 · 多币种成本总账（`/analytics` Tab 1）**：**PASS**（展示 `CNY 0.060000` 与 `USD 0.016500` 汇总卡片、按账期/模块/模型明细行与 `1067x250` ECharts 成本/Token 趋势图）。
4. **运营分析中心 · 跨服务 Trace 追踪与 Span 时间线抽屉（Tab 2）**：**PASS**（列出 `tr_e2e_m7_001` 与 `tr_e2e_m7_002`，点击 `Span 时间线` 成功展开抽屉并展示 `hybrid_rag_search` 145ms 与 `chat_completions` 620ms 瀑布条）。
5. **运营分析中心 · 告警规则管理与试触发（Tab 3）**：**PASS**（新建 `e2e_p95_rule` 规则（阈值 `500`、`CRITICAL`），点击「立即评估试触发」后实时触发 1 条新告警并写入不可变告警流水表 `1394.000000 / 500.000000`）。
6. **运营分析中心 · Golden Dataset 与 Eval 评测（Tab 4）**：**PASS**（新建 `e2e_golden_ds` 基准数据集并启动 Eval Run，实时产出 `1/1 (100.0%)` 准确率、`100.0%` 忠实度、`0.0%` 幻觉率、`0.000100 USD` 成本，ECharts 指标趋势图 `1067x240` 正常渲染）。
7. **集团总部只读监管模式（`GROUP_HQ_SUPERVISORY_VIEW`）**：**PASS**（通过顶栏切换至 `EAOP 集团总部 (只读监管)` 后，`/analytics` 与 `/dashboard` 均高亮显示只读监管横幅；`/dashboard` 展示跨子公司下钻选择器；`/analytics` 内「新建告警规则」「立即评估试触发」「新建 Golden Dataset」「执行 Eval Run 评测」全部写按钮均为 `disabled=true`）。
8. **异常与请求监控**：全程 **0 console error**、**0 未捕获页面异常（uncaught page exceptions）**、**0 失败 HTTP 请求**（50 次网络请求全部正常响应）。

---

## 四、目录边界与安全红线核查

- `git diff --name-only origin/develop` 仅包含 `apps/eaop-console/`、`README.md` 与 `docs/audit/EAOP-M7-CONSOLE-UI-ACCEPTANCE.md`。
- 严禁修改目录（`ai/`、`.github/workflows/`、`shared/`、`platform/`、`infrastructure/`、`apps/reconcilex/`、`apps/iam-admin/`）保持零改动。
- 已推送至 `origin/feature/m7-console-ui` 并停止，未合并 `develop`/`main`，未触碰现网生产容器与 `E:\ReconcileX`。
