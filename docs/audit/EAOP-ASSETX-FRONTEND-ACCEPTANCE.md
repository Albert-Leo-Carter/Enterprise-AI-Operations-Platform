# EAOP Phase 4 收官前端 — AssetX 企业资产管理平台独立前端验收报告

- **应用名称**：`eaop-assetx-frontend`（AssetX 企业资产管理平台独立前端工程）
- **研发分支**：`feature/assetx-frontend`（基线 `origin/develop@f978c3c`）
- **交付范围**：
  - `apps/assetx/frontend/`（Vue 3 + TypeScript + Element Plus + Pinia + Vite + Vitest）
  - `apps/assetx/nginx/{nginx.conf,security_headers.conf}`
  - `apps/assetx/frontend/Dockerfile`（非 root UID/GID `10001`，`nginx:1.27-alpine`，端口 `8080`）
  - `apps/assetx/docker-compose.yml`（Backend `:8104` + Frontend `:8105 -> 8080`，`${TRUSTED_PROXY_IPS}` 收敛）
  - `.github/workflows/ci-assetx.yml`（新增 `assetx-frontend-build` 强门禁 Job，0 `continue-on-error`）
  - `docs/audit/EAOP-ASSETX-FRONTEND-ACCEPTANCE.md`

---

## 1. 安全底座与架构合规检查

| 检查项 | 实现位置 | 验收状态 |
|---|---|---|
| 集团 IAM RS256 登录 & 单飞 401 Refresh | `src/api/client.ts`、`src/api/iam.ts`、`src/stores/auth.ts` | PASS（Vitest 验证并发 401 仅触发 1 次 refresh） |
| 租户切换与租户级视图重载 | `src/layouts/MainLayout.vue`（`tenantVersion` key 刷新） | PASS（浏览器 E2E 实测 `SUB-ASSET-01 -> GROUP-HQ`） |
| 总部只读监管模式 (`GROUP_HQ_SUPERVISORY_VIEW`) | `src/stores/auth.ts`、`src/layouts/MainLayout.vue` | PASS（警示横幅、只读徽标与全写操作按钮禁用） |
| 写操作自动携带 `Idempotency-Key` | `src/api/client.ts`（`post/put/patch/delete` 自动注入 `assetx-*`，GET 不注入） | PASS（Vitest 断言验证） |
| 390px 窄屏抽屉导航 | `src/layouts/MainLayout.vue`（`@media (max-width: 900px)` + `el-drawer`） | PASS（390x844 视口零横向溢出，抽屉正常展开） |
| 抽屉竞态防串显守卫 | `src/composables/useDrawerGuard.ts`（`AbortController` + 递增序号令牌） | PASS（Vitest 乱序响应与关闭丢弃验证） |
| Nginx 安全代理与内部路径拦截 | `apps/assetx/nginx/nginx.conf`、`security_headers.conf` | PASS（`X-Forwarded-For $remote_addr`、无尾斜杠 `/metrics\|/internal\|/api/v1/internal` 403、独立安全头） |
| 非 root 容器与 Compose 代理收敛 | `apps/assetx/frontend/Dockerfile`、`docker-compose.yml` | PASS（UID/GID `10001`、`${TRUSTED_PROXY_IPS}`） |

---

## 2. 四大企业资产工作台验收结果（零假数据、诚实空态）

1. **固定与无形资产全生命周期台账（`/assets`）**：
   - 对接 `POST/GET /api/v1/assetx/assets`、`GET /assets/{id}`、`POST /assets/{id}/transition`、`POST/GET /assets/{id}/assign(ments)` 与 `/health/ready`。
   - 实时计算固定/无形资产数量、状态分布与按 ISO 币种精确分组的 `Decimal` 账面净值汇总（空列表诚实展示 `—`）。
   - 流转至不可逆终态 `DISPOSED` 时提供高风险阻断提示、资产编号二次输入校验与 `ElMessageBox` 二次确认；报废后永久锁定状态流转按钮（`已报废锁定`）并在详情抽屉展示 `ASSETX_ASSET_DISPOSED` 锁定警示。
2. **确定性折旧引擎与多币种台账（`/depreciation`）**：
   - 对接 `POST /api/v1/assetx/depreciation/run` 与 `GET /api/v1/assetx/depreciation/entries`。
   - 支持直线法（`STRAIGHT_LINE`）与双倍余额递减法（`DOUBLE_DECLINING`）按账期携带 `Idempotency-Key` 幂等计提，明确区分 `HTTP 201 新建计提批次` 与 `HTTP 200 幂等重放 (idempotent_replay: true)`。
   - 严格按 ISO 币种分币种聚合折旧总额与期末净值，并提供受 `useDrawerGuard` 保护的 PG16 Append-Only 不可变折旧流水抽屉。
3. **资产调拨、处置与集团审批（`/transfers-disposals`）**：
   - 对接 `/api/v1/assetx/transfers/*` 与 `/api/v1/assetx/disposals/*` 全生命周期接口。
   - 待集团审批单据展示 64 位 `approval_snapshot_sha256` 业务快照，提供 SHA-256 快照审批确认弹窗，并内置 `ASSETX_SOD_VIOLATION` 前端自审拦截（创建人或提交人禁用批准/驳回按钮）。
   - 结案前强制执行实物交接/处置回执门禁：未挂载回执时显示 `ASSETX_HANDOVER_RECEIPT_REQUIRED` 警示并禁用结案按钮，核验回执后方可结案。
4. **盘点与 AI 利用率/残值研判（`/inventory-ai`）**：
   - 对接 `POST/GET /api/v1/assetx/inventories`、`POST /inventories/{id}/reconcile` 与 `POST/GET /api/v1/assetx/ai-insights`。
   - 支持盘盈/盘亏/损坏差异登记与一键核销闭环；AI 研判显式标注 `DETERMINISTIC_FALLBACK` 降级来源并在报告抽屉展示经 `eaop_platform_core.redaction` 脱敏后的 `redacted_prompt_summary` 出站摘要。

---

## 3. 自动化检查与端到端实测证据

### 3.1 静态检查、单测与生产构建
- `npx vue-tsc --noEmit`：**0 errors**（PASS）
- `npx vitest run`：**3 test files, 12/12 tests passed**（PASS）
  - `tests/client_and_auth.spec.ts`（4 tests）
  - `tests/drawer_and_format.spec.ts`（4 tests）
  - `tests/workbenches.spec.ts`（4 tests）
- `npx vite build`：**1704 modules transformed, dist/ 产物生成成功**（PASS）

### 3.2 本地隔离全链路浏览器 E2E 验收（Backend `:18104` + Frontend `:18105` + RS256 IAM `:18090`）
- **Console Errors**：`0`
- **Uncaught Page Errors**：`0`
- **实测覆盖**：
  1. 未登录访问 `/` 自动跳转 `/login?redirect=/assets`，RS256 登录成功进入工作台，侧边栏就绪探针显示 `后端就绪：正常`。
  2. 建账固定资产 `AST-GPU-001`（CNY 120,000.00，直线法）、`AST-USD-002`（USD 10,000.00，双倍余额递减法）与 `AST-OLD-003`（CNY 5,000.00）；验证分币种净值展示（`CNY 125,000.00`、`USD 10,000.00`）；将 `AST-OLD-003` 经二次确认流转至 `DISPOSED` 并验证按钮锁定为 `已报废锁定`。
  3. 在 `/depreciation` 执行 `2026-12` 账期折旧计提：首次返回 `HTTP 201 新建计提批次`（`CNY 1,900.00` / `USD 333.33`）；同 `Idempotency-Key` 再次触发返回 `HTTP 200 幂等重放 (idempotent_replay: true)`；打开不可变流水抽屉核验 PG16 Append-Only 审计保护提示。
  4. 在 `/transfers-disposals` 创建高价值调拨单 `TR-E2E-001` 并提交进入 `PENDING_APPROVAL`，验证 64 位 SHA-256 快照与 `ASSETX_SOD_VIOLATION` 前端自审拦截；创建常规调拨单 `TR-E2E-002` 并提交进入 `APPROVED`，验证无回执时 `ASSETX_HANDOVER_RECEIPT_REQUIRED` 禁结案提示，核验回执 `HND-E2E-01` 后成功结案 `已结案`。
  5. 在 `/inventory-ai` 登记盘点差异单 `INV-E2E-001` 并核销闭环；发起带邮箱与手机号上下文的 AI 资产研判，验证 `DETERMINISTIC_FALLBACK` 降级来源标注及报告抽屉内 `redacted_prompt_summary` 中敏感 PII 已被替换为 `[REDACTED_EMAIL]` / `[REDACTED_PHONE]`。
  6. 租户切换至 `GROUP-HQ`，验证 `GROUP_HQ_SUPERVISORY_VIEW` 警示横幅、只读徽标与写按钮禁用。
  7. `390x844` 窄屏视口下验证移动端汉堡按钮、抽屉导航切换与零横向溢出。

---

## 4. 并行防冲突红线核查

本次提交严格限定于 `apps/assetx/{frontend,nginx,docker-compose.yml}`、`.github/workflows/ci-assetx.yml` 与 `docs/audit/EAOP-ASSETX-FRONTEND-ACCEPTANCE.md`，未触碰 `apps/assetx/backend/`、`ai/`、`apps/industrialx/`、`apps/financex/`、`apps/supplychainx/`、`apps/eaop-console/`、`README.md`、`data/`、`platform/`、`shared/`、`infrastructure/`、`tests/scripts/`、`apps/reconcilex/`、`apps/iam-admin/` 及任何现网生产容器与 `E:\ReconcileX`。
