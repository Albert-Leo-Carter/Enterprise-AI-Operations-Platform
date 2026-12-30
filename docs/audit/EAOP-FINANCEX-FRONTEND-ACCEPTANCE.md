# EAOP Phase 4 — FinanceX 金融风控平台独立前端验收报告

- **分支**：`feature/financex-frontend`（基线 `origin/develop@df8c8e9`）
- **交付范围**：
  - 独立前端工程：`apps/financex/frontend/`（Vue 3 + TypeScript + Element Plus + Vite + Vitest）
  - 安全反代与容器：`apps/financex/nginx/nginx.conf`、`apps/financex/nginx/security_headers.conf`、`apps/financex/frontend/Dockerfile`、`apps/financex/docker-compose.yml`
  - CI 强门禁：`.github/workflows/ci-financex.yml`（新增 `financex-frontend-build` Job，复用 `ci-supplychainx.yml` 已验证的 `actions/setup-node@1d0ff469b7ec7b3cb9d8673fde0c81c44821de2a`，0 `continue-on-error`）
- **并行防冲突红线合规性**：零改动 `apps/financex/backend/`、`apps/industrialx/`、`apps/supplychainx/`、`apps/eaop-console/`、`README.md`、`data/`、`platform/`、`ai/`、`shared/`、`infrastructure/`、`tests/scripts/`、`apps/reconcilex/`、`apps/iam-admin/`。

---

## 1. 核心架构与安全特性验收

| 验收项 | 实现方式 | 验证结果 |
|---|---|---|
| 集团 IAM RS256 登录与租户切换 | `src/api/iam.ts` + `src/stores/auth.ts` 对接 `/iam-api/api/v1/auth/{login,me,refresh,switch-tenant,logout}` | **PASS**（单测 + 真实 RS256 JWKS E2E） |
| 并发 401 单飞 Refresh | `src/api/client.ts` 全局 `inflightRefresh` 合并并发 401 刷新，杜绝 Refresh Token 重放熔断 | **PASS**（`client_and_auth.spec.ts` 3 并发 401 仅触发 1 次刷新） |
| 总部只读监管模式 (`GROUP_HQ_SUPERVISORY_VIEW`) | `MainLayout.vue` 顶部警示横幅 + `auth.canWrite()` 全局禁用全部写操作按钮 | **PASS**（单测 + E2E 切换 `GROUP-HQ` 实测） |
| 写操作 `Idempotency-Key` 注入 | `finxHttpClient` 请求拦截器自动对所有 `POST/PUT/PATCH/DELETE` 注入幂等键；交易评估支持显式填写并测试幂等回放 | **PASS**（单测 + 真实后端交易评估验证） |
| 抽屉竞态防串显 | `src/composables/useDrawerGuard.ts` 使用单调递增请求序号 + `AbortController` 取消在途请求，忽略乱序旧响应 | **PASS**（`drawer_and_format.spec.ts` 乱序与关闭取消双用例） |
| 390px 窄屏抽屉导航 | `MainLayout.vue` 在 `<=900px` 自动隐藏桌面侧边栏并启用 `<el-drawer>` 移动导航菜单 | **PASS**（E2E `390x844` 实测无溢出） |
| Nginx 防伪造 `X-Forwarded-For` 与 403 封堵 | `apps/financex/nginx/nginx.conf` 强制 `proxy_set_header X-Forwarded-For $remote_addr;`；统一封堵 `/metrics\|/internal\|/api/v1/internal`（有无尾斜杠均 403）；独立 `security_headers.conf` | **PASS**（CI 纳入 `nginx -t` 强门禁） |
| 非 root 容器与可信代理收敛 | `apps/financex/frontend/Dockerfile` 使用 `appuser`（UID 10001）监听 `8080`；`docker-compose.yml` 通过 `${TRUSTED_PROXY_IPS}` 收敛可信代理 | **PASS** |

---

## 2. 四大金融风控工作台验收（零假数据、诚实空态）

1. **客户授信与多币种额度台账（`/credit-limits`）**：
   - 接入 `GET/POST /api/v1/finx/credit-limits`、`POST /{id}/drawdowns`、`POST /{id}/release`、`POST /{id}/status`、`POST /{id}/unfreeze-approve`、`GET /{id}/ledger`。
   - 严格按 `totals_by_currency` 分币种卡片展示精确 `Decimal` 总额/已用/可用，杜绝跨币种混加；占用与释放内置前端超额防线提示。
   - 冻结/吊销（终态不可逆）强制二次确认；解冻审批弹窗内置 SHA-256 快照展示与 SoD 自审前端拦截；不可变额度流水抽屉接入 `useDrawerGuard` 防串显。
2. **实时交易风控规则与反欺诈试算（`/risk-rules`）**：
   - 接入 `GET/POST /api/v1/finx/risk-rules`、`GET/POST /risk-rules/blacklist`、`POST /transactions/evaluate`、`GET /transactions/evaluations`。
   - 支持版本化规则配置（`SINGLE_TXN_LIMIT`、`VELOCITY_WINDOW`、`BLACKLIST`、`CROSS_CURRENCY_COUNTERPARTY`）与反欺诈黑名单管理。
   - 实时试算台清晰展示 `ALLOW` / `MANUAL_REVIEW` / `BLOCK` 决策标签、风险评分、命中规则明细、幂等回放标志及自动生成的预警/案件 ID。
3. **风险案件处置与集团审批（`/cases`）**：
   - 接入 `GET /api/v1/finx/cases`、`GET /cases/{id}`、`POST /cases/{id}/{attach-receipt,request-release,approval-decision,close}` 及 `GET/POST /api/v1/finx/alerts`。
   - 结案弹窗强制校验 `receipt_verified`（未挂载核验回执时显示 `FINX_RECEIPT_REQUIRED` 告警并禁用提交）；高风险放行集团审批弹窗展示 SHA-256 快照并强制拦截申请人自审（`FINX_SOD_VIOLATION`）。
4. **AI 智能风控研判与合规报告（`/ai-assessments`）**：
   - 接入 `GET/POST /api/v1/finx/ai-assessments`。
   - 触发研判后清晰标注 `DETERMINISTIC_FALLBACK`（离线确定性规则引擎降级）与 `MODEL_GATEWAY` 来源，并在合规报告抽屉完整展示脱敏出站摘要（`redacted_prompt_summary`）、合规检查项与处置建议。

---

## 3. 自动化构建、单测与本地全链路 E2E 证据

### 3.1 静态类型检查、单元测试与生产构建
- `npx vue-tsc --noEmit`：**0 错误**（exit code 0）
- `npx vitest run`：**3 个测试文件 / 11 个测试用例全部通过**
  - `tests/client_and_auth.spec.ts` (4 passed)
  - `tests/drawer_and_format.spec.ts` (4 passed)
  - `tests/workbenches.spec.ts` (3 passed)
- `npx vite build`：**构建成功**（1702 modules transformed，耗时 22.56s）

### 3.2 本地隔离全链路浏览器 E2E 验收（后端 `:18102` + 前端 `:18103`）
在隔离环境启动临时 RS256 IAM（`:18092`）+ 真实 FinanceX 后端（`:18102`，独立 SQLite）+ FinanceX 前端（`:18103`），浏览器全链路验证 8 项场景全部通过：

1. **RS256 登录与初始状态**：`SUB-SH-01` / `admin@eaop.local` 登录成功并跳转 `/credit-limits`，侧边栏显示「后端就绪：正常」与诚实空态。
2. **多币种授信台账与不可变流水**：创建 `CUST-CN-001`（`CNY 500,000.00`）与 `CUST-US-001`（`USD 100,000.00`），确认按币种分列汇总卡片独立展示；执行 `120,000.00` 放款占用后可用额度精确更新为 `380,000.00`，打开不可变流水抽屉确认 `GRANT`/`UTILIZE` 流水记录。
3. **实时风控规则与交易反欺诈试算**：发布 `RULE-CNY-100K`（`SINGLE_TXN_LIMIT` / `CNY 100,000.00` / `BLOCK` / 权重 `85.00`），试算 `TXN-2026-8888`（`CNY 150,000.00`），命中 `BLOCK`（85.00 分）并自动生成风险案件。
4. **风险案件强制回执门禁与 SoD 拦截**：在 `/cases` 点击无回执案件的「结案」，确认弹出 `FINX_RECEIPT_REQUIRED` 告警且确认结案按钮禁用；发起高风险放行后进入 `PENDING_APPROVAL`，点击「集团审批放行」确认触发 `FINX_SOD_VIOLATION` 前端自审拦截且提交按钮禁用；详情抽屉完整展示 SHA-256 业务快照。
5. **AI 研判脱敏与降级来源标注**：对 `CUST-CN-001` 触发 AI 研判（含测试手机号 `13800138000`），确认报告标注 `DETERMINISTIC_FALLBACK` 且 `redacted_prompt_summary` 中手机号已脱敏为 `[REDACTED_PHONE]`。
6. **总部只读监管切换**：通过顶部租户切换器切至 `GROUP-HQ`，确认 `GROUP_HQ_SUPERVISORY_VIEW` 警示横幅出现且全部写操作按钮禁用。
7. **390px 窄屏抽屉导航**：视口调整至 `390x844`，点击移动导航按钮正常展开侧边抽屉菜单，4 大工作台导航项显示清晰无溢出。

- **Console Error 计数**：`0`
- **未捕获页面异常计数**：`0`
