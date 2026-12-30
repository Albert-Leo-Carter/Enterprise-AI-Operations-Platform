# EAOP Phase 4 — IndustrialX 工业智能平台独立前端验收报告

- **应用名称**：`eaop-industrialx-frontend`（IndustrialX 独立前端工程）
- **研发分支**：`feature/industrialx-frontend`（基线 `origin/develop@9ddfe07`）
- **交付范围**：
  - `apps/industrialx/frontend/`（Vue 3 + TypeScript + Element Plus + Pinia + Vite + Vitest）
  - `apps/industrialx/nginx/{nginx.conf,security_headers.conf}`
  - `apps/industrialx/frontend/Dockerfile`（非 root UID/GID `10001`，`nginx:1.27-alpine`，端口 `8080`）
  - `apps/industrialx/docker-compose.yml`（Backend `:8103` + Frontend `:8104 -> 8080`，`${TRUSTED_PROXY_IPS}` 收敛）
  - `.github/workflows/ci-industrialx.yml`（新增 `industrialx-frontend-build` 强门禁 Job，0 `continue-on-error`）
  - `docs/audit/EAOP-INDUSTRIALX-FRONTEND-ACCEPTANCE.md`

---

## 1. 安全底座与架构合规检查

| 检查项 | 实现位置 | 验收状态 |
|---|---|---|
| 集团 IAM RS256 登录 & 单飞 401 Refresh | `src/api/client.ts`、`src/api/iam.ts`、`src/stores/auth.ts` | PASS（Vitest 验证并发 401 仅触发 1 次 refresh） |
| 租户切换与租户级视图重载 | `src/layouts/MainLayout.vue`（`tenantVersion` key 刷新） | PASS（浏览器 E2E 实测 `SUB-PLANT-01 -> GROUP-HQ`） |
| 总部只读监管模式 (`GROUP_HQ_SUPERVISORY_VIEW`) | `src/stores/auth.ts`、`src/layouts/MainLayout.vue` | PASS（警示横幅、徽标展示与全写操作按钮禁用） |
| 写操作自动携带 `Idempotency-Key` | `src/api/client.ts`（`post/put/patch/delete` 自动注入 `indx-*`，GET 不注入） | PASS（Vitest 断言验证） |
| 390px 窄屏抽屉导航 | `src/layouts/MainLayout.vue`（`@media (max-width: 900px)` + `el-drawer`） | PASS（390x844 视口零横向溢出，抽屉正常展开） |
| 抽屉竞态防串显守卫 | `src/composables/useDrawerGuard.ts`（`AbortController` + 递增序号令牌） | PASS（Vitest 乱序响应与关闭丢弃验证） |
| Nginx 安全代理与内部路径拦截 | `apps/industrialx/nginx/nginx.conf`、`security_headers.conf` | PASS（`X-Forwarded-For $remote_addr`、无尾斜杠 `/metrics\|/internal\|/api/v1/internal` 403、CSP/HSTS 独立头） |
| 非 root 容器与 Compose 代理收敛 | `apps/industrialx/frontend/Dockerfile`、`docker-compose.yml` | PASS（UID/GID `10001`、`${TRUSTED_PROXY_IPS}`） |

---

## 2. 四大工业智能工作台验收结果（零假数据、诚实空态）

1. **产线与设备资产台账（`/equipment`）**：
   - 对接 `POST/GET /api/v1/indx/equipment/lines`、`POST/GET /api/v1/indx/equipment`、`GET /api/v1/indx/equipment/{id}`、`POST /api/v1/indx/equipment/{id}/transition` 与 `/health/ready`。
   - 实时计算产线数、设备数与在役平均健康分（空列表展示 `—`）。
   - 设备报废（`DECOMMISSIONED`）提供不可逆高风险警示横幅、设备编码二次输入校验与 `ElMessageBox` 二次确认；报废后永久锁定状态流转按钮并展示 `INDX_EQUIPMENT_DECOMMISSIONED` 全链路阻断提示。
2. **工业遥测采集与异常预警（`/telemetry`）**：
   - 对接 `POST/GET /api/v1/indx/telemetry/rules`、`POST /api/v1/indx/telemetry/ingest`、`GET /api/v1/indx/telemetry`、`GET /api/v1/indx/alerts`、`POST /api/v1/indx/alerts/{id}/{acknowledge,resolve}`。
   - 支持版本化阈值/漂移规则发布、带 `Idempotency-Key` 传感器指标采集、异常告警确认与闭环解决，以及基于 `useDrawerGuard` 的 PG16 Append-Only 不可变遥测流水抽屉。
3. **预测性维护工单与集团审批（`/work-orders`）**：
   - 对接 `POST/GET /api/v1/indx/work-orders`、`GET /{id}`、`POST /{id}/{spare-parts,submit,approval-decision,start,attach-completion-receipt,close}`。
   - 多币种 `Decimal` 备件成本按币种精确分组汇总展示（`cost_totals_by_currency`，严禁跨币种相加）。
   - 高风险停线 / `CRITICAL` 工单提交后展示 64 位 `approval_snapshot_sha256` 快照与前端 SoD 自审拦截（`INDX_SOD_VIOLATION`，禁用批准/驳回按钮）。
   - 结案前强制核验完工验收回执，未挂载回执时显示 `INDX_COMPLETION_RECEIPT_REQUIRED` 警示并禁用结案按钮。
4. **AI 智能故障根因诊断（`/ai-diagnostics`）**：
   - 对接 `POST/GET /api/v1/indx/ai-diagnostics`。
   - 支持按 `EQUIPMENT | ALERT | WORK_ORDER` 触发诊断，显式标注 `DETERMINISTIC_FALLBACK` 确定性规则降级来源，并在报告抽屉展示 `redacted_prompt_summary` 脱敏出站摘要。

---

## 3. 自动化检查与端到端实测证据

### 3.1 静态检查、单测与生产构建
- `npx vue-tsc --noEmit`：**0 errors**（PASS）
- `npx vitest run`：**3 test files, 12/12 tests passed**（PASS）
  - `tests/client_and_auth.spec.ts`（4 tests）
  - `tests/drawer_and_format.spec.ts`（4 tests）
  - `tests/workbenches.spec.ts`（4 tests）
- `npx vite build`：**1702 modules transformed, dist/ 产物生成成功**（PASS）

### 3.2 本地隔离全链路浏览器 E2E 验收（Backend `:18103` + Frontend `:18104` + RS256 IAM `:18090`）
- **Console Errors**：`0`
- **Uncaught Page Errors**：`0`
- **实测覆盖**：
  1. 未登录访问 `/` 自动跳转 `/login?redirect=/equipment`，RS256 登录成功进入工作台，侧边栏就绪探针显示 `后端就绪：正常`。
  2. 创建产线 `LINE-SMT-01`、设备 `EQ-CNC-001` 与 `EQ-OLD-002`；将 `EQ-OLD-002` 经二次确认流转至 `DECOMMISSIONED` 并验证按钮锁定为 `已报废锁定`。
  3. 发布规则 `TEMP-HIGH-01`（警 `75.00` / 严 `90.00`），采集 `EQ-CNC-001` 温度 `96.50`，自动触发 `CRITICAL` 告警 `ALT-4ACA0B8D85`，完成确认与闭环解决，并在不可变遥测流水抽屉核验 `96.50 °C` 流水记录。
  4. 创建停线工单 `WO-59399B2396`，录入 `CNY 2,401.00` 与 `USD 350.00` 两币种备件明细，验证分币种展示；提交进入 `PENDING_APPROVAL`，验证 64 位 SHA-256 快照与 `INDX_SOD_VIOLATION` 前端自审拦截。创建常规工单 `WO-A92C8F1826`，验证无回执时 `INDX_COMPLETION_RECEIPT_REQUIRED` 禁结案提示，挂载 `RCPT-E2E-01` 后成功结案 `CLOSED`。
  5. 触发 `EQ-CNC-001` AI 故障诊断，返回 `THERMAL_OVERLOAD`（`HIGH`、`84.00%`），正确展示 `DETERMINISTIC_FALLBACK` 降级标签与脱敏出站摘要。
  6. 租户切换至 `GROUP-HQ`，验证 `GROUP_HQ_SUPERVISORY_VIEW` 警示横幅、只读徽标与写按钮禁用。
  7. `390x844` 窄屏视口下验证移动端汉堡按钮、抽屉导航切换与零横向溢出。

---

## 4. 并行防冲突红线核查

本次提交严格限定于 `apps/industrialx/{frontend,nginx,docker-compose.yml}`、`.github/workflows/ci-industrialx.yml` 与 `docs/audit/EAOP-INDUSTRIALX-FRONTEND-ACCEPTANCE.md`，未触碰 `apps/industrialx/backend/`、`apps/assetx/`、`apps/financex/`、`apps/supplychainx/`、`apps/eaop-console/`、`README.md`、`data/`、`platform/`、`ai/`、`shared/`、`infrastructure/`、`tests/scripts/`、`apps/reconcilex/`、`apps/iam-admin/` 及任何现网生产容器。
