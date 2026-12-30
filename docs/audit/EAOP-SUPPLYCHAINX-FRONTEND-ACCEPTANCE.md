# EAOP Phase 4 — SupplyChainX 供应链智能平台独立前端验收报告

- **分支**：`feature/supplychainx-frontend`（基线 `origin/develop@9802925`）
- **交付范围**：
  - 独立前端工程：`apps/supplychainx/frontend/`（Vue 3 + TypeScript + Element Plus + Vite + Vitest）
  - 安全反代与容器：`apps/supplychainx/nginx/nginx.conf`、`apps/supplychainx/nginx/security_headers.conf`、`apps/supplychainx/frontend/Dockerfile`、`apps/supplychainx/docker-compose.yml`
  - CI 强门禁：`.github/workflows/ci-supplychainx.yml`（新增 `supplychainx-frontend-build` Job，0 `continue-on-error`）
- **并行防冲突红线合规性**：零改动 `apps/supplychainx/backend/`、`apps/financex/`、`apps/eaop-console/`、`README.md`、`data/`、`platform/`、`ai/`、`shared/`、`infrastructure/`、`tests/scripts/`、`apps/reconcilex/`、`apps/iam-admin/`。

---

## 1. 核心架构与安全特性验收

| 验收项 | 实现方式 | 验证结果 |
|---|---|---|
| 集团 IAM RS256 登录与租户切换 | `src/api/iam.ts` + `src/stores/auth.ts` 对接 `/iam-api/api/v1/auth/{login,me,refresh,switch-tenant,logout}` | **PASS**（单测 + 真实 RS256 JWKS E2E） |
| 并发 401 单飞 Refresh | `src/api/client.ts` 全局 `inflightRefresh` 合并并发 401 刷新，杜绝 Refresh Token 重放熔断 | **PASS**（`client_and_auth.spec.ts` 3 并发 401 仅触发 1 次刷新） |
| 总部只读监管模式 (`GROUP_HQ_SUPERVISORY_VIEW`) | `MainLayout.vue` 顶部警示横幅 + `auth.canWrite()` 全局禁用全部写操作按钮 | **PASS**（单测 + E2E 切换 `GROUP-HQ` 实测） |
| 写操作 `Idempotency-Key` 注入 | `scxHttpClient` 请求拦截器自动对所有 `POST/PUT/PATCH/DELETE` 注入幂等键；PO 创建支持显式查看与重新生成 | **PASS**（单测 + 真实后端下单验证） |
| 抽屉竞态防串显 | `src/composables/useDrawerGuard.ts` 使用单调递增请求序号 + `AbortController` 取消在途请求，忽略乱序旧响应 | **PASS**（`drawer_and_format.spec.ts` 乱序与关闭取消双用例） |
| 390px 窄屏抽屉导航 | `MainLayout.vue` 在 `<=900px` 自动隐藏桌面侧边栏并启用 `<el-drawer>` 移动导航菜单 | **PASS**（E2E `390x844` 实测无溢出） |
| Nginx 防伪造 `X-Forwarded-For` 与 403 封堵 | `apps/supplychainx/nginx/nginx.conf` 强制 `proxy_set_header X-Forwarded-For $remote_addr;`；统一封堵 `/metrics\|/internal\|/api/v1/internal`（有无尾斜杠均 403）；独立 `security_headers.conf` | **PASS**（CI 纳入 `nginx -t` 强门禁） |
| 非 root 容器与可信代理收敛 | `apps/supplychainx/frontend/Dockerfile` 使用 `appuser`（UID 10001）监听 `8080`；`docker-compose.yml` 通过 `${TRUSTED_PROXY_IPS}` 收敛可信代理 | **PASS** |

---

## 2. 四大业务工作台验收（零假数据、诚实空态）

1. **供应商主数据治理（`/suppliers`）**：
   - 接入 `GET/POST /api/v1/scx/suppliers`、`GET /api/v1/scx/suppliers/{id}`、`PATCH /qualification`、`POST /status`。
   - 严格遵循后端状态机（`BLACKLISTED`/`DEACTIVATED` 不可回退 `ACTIVE`），对停用/拉黑提供二次确认（`ElMessageBox.confirm`）与采购阻断提示。
2. **多币种采购订单与三单匹配（`/procurement`）**：
   - 严格按 `totals_by_currency` 分币种卡片展示精确 `Decimal` 金额，杜绝跨币种混加。
   - 幂等下单、高额单 SHA-256 审批快照展示，并对制单人自审执行前端 SoD 拦截（`[data-testid="sod-self-approval-alert"]` + 禁用审批按钮）。
   - 收货三单匹配（PO vs Receipt vs Invoice）校验剩余可收数量并区分 `MATCHED` 与 `AMOUNT_VARIANCE`。
3. **多仓库存台账与预警（`/inventory`）**：
   - 实时展示在手/预占/可用/安全库存，出入库弹窗内置前端防超扣拦截，不可变流水抽屉只读展示 Append-Only 账本。
   - 支持手动触发 `/api/v1/scx/alerts/scan` 扫描缺货/安全库存/呆滞预警并执行确认/解决。
4. **供应链风险与 AI 智能研判（`/risk`）**：
   - 触发研判后清晰标注 `DETERMINISTIC_FALLBACK`（确定性规则引擎降级）与 `MODEL_GATEWAY`（M3 AI 网关）来源，并展示出站脱敏摘要（`redacted_prompt_summary`）。

---

## 3. 自动化构建、单测与本地全链路 E2E 证据

### 3.1 静态类型检查、单元测试与生产构建
- `npx vue-tsc --noEmit`：**0 错误**（exit code 0）
- `npx vitest run`：**3 个测试文件 / 11 个测试用例全部通过**（0 Vue/Router 警告）
  - `tests/client_and_auth.spec.ts` (4 passed)
  - `tests/drawer_and_format.spec.ts` (4 passed)
  - `tests/workbenches.spec.ts` (3 passed)
- `npx vite build`：**构建成功**（1703 modules transformed，耗时 7.39s）

### 3.2 本地隔离全链路浏览器 E2E 验收（后端 `:18101` + 前端 `:18102`）
在隔离环境启动临时 RS256 IAM（`:18090`）+ 真实 SupplyChainX 后端（`:18101`，独立 SQLite）+ SupplyChainX 前端（`:18102`），浏览器全链路验证 7 项场景全部通过：

1. **RS256 登录**：`SUB-SH-01` / `admin@eaop.local` 登录成功并跳转 `/suppliers`。
2. **供应商治理**：确认 `/health/ready` 显示「后端就绪：正常」与诚实空态；创建 `SUP-CN-001` 并打开详情抽屉核验。
3. **多币种高额 PO 与 SoD 拦截**：创建高额人民币采购单 `PO-2026-0001`（含税总额 `CNY 67,800.00`），进入 `PENDING_APPROVAL`；打开审批抽屉确认前端 SoD 自审告警显示且批准按钮已禁用。
4. **多仓库存与不可变流水**：执行 `WH-SH-01 / SKU-001` 入库 `25`，核验实时库存余额与不可变流水抽屉记录。
5. **风险研判与降级标注**：对 `SUP-CN-001` 触发风险研判，确认研判报告明确标注 `DETERMINISTIC_FALLBACK`（`deterministic-rules-v1`）与脱敏摘要。
6. **总部只读监管切换**：通过租户切换器切至 `GROUP-HQ`，确认总部只读监管横幅出现且全部写操作按钮禁用。
7. **390px 窄屏抽屉导航**：视口调整至 `390x844`，点击移动导航按钮正常展开侧边抽屉菜单。

- **Console Error 计数**：`0`
- **未捕获页面异常计数**：`0`
