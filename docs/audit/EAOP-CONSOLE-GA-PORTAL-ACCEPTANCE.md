# EAOP Console GA 统一门户收口验收报告（`feature/console-ga-portal`）

- **基线版本**：`v4.2.0-ga`（`origin/develop@4f899b6`）
- **交付分支**：`feature/console-ga-portal`
- **验收日期**：2026-12-31
- **并行防冲突红线合规**：仅变更 `apps/eaop-console/`、`tests/scripts/test_w5_c2r_int01_gates.py` 与本验收报告，**零触碰** `README.md`、`infrastructure/`、`docs/ops/`、`docs/architecture/`、`apps/{reconcilex,iam-admin,supplychainx,financex,industrialx,assetx}/`、`platform/`、`ai/`、`data/`、`shared/`、`.github/` 及现网容器/`E:\ReconcileX`。

---

## 1. 交付范围与实现摘要

### 1.1 API 客户端与安全拦截器（`apps/eaop-console/src/api/`）
- **`client.ts`**：新增 `taskflowClient`（`baseURL: /taskflow-api`）与 `datasyncClient`（`baseURL: /datasync-api`），完整继承 `attachGatewayInterceptors`（RS256 Bearer 注入、单飞 401 Refresh Token 轮换、`X-Trace-Id` 透传、有界 GET 瞬态重试），并扩展 `parseApiError` 兼容 Go TaskFlow（`{ error: { code, message } }`）与 Go DataSync（`{ error_code, message }`）错误契约。
- **`taskflow.ts` & `types/taskflow.ts`**：对接 Go 1.23 TaskFlow（`:8110`）`/health/ready`、`/api/v1/taskflow/jobs`（列表/启停）、`/api/v1/taskflow/runs`（列表/详情与执行日志/携带 `Idempotency-Key` 幂等触发/取消）、`/api/v1/taskflow/dlq`（列表/死信重投）。
- **`datasync.ts` & `types/datasync.ts`**：对接 Go 1.23 DataSync（`:8111`）`/health/ready`、`/api/v1/datasync/connectors`（列表/连通性测试）、`/api/v1/datasync/pipelines`（列表/携带 `Idempotency-Key` 幂等触发同步）、`/api/v1/datasync/sync-runs`（列表/详情与批次账本）。
- **`portalHealth.ts`**：通过同源 `/portal-health/<service>`（严格符合 `security_headers.conf` 中 `connect-src 'self'` CSP）并行聚合并测量 ReconcileX（`:8088`）、SupplyChainX（`:8101`）、FinanceX（`:8102`）、IndustrialX（`:8103`）、AssetX（`:8104`）及 Go ModelGate Proxy（`:8112`）的真实 `/health/ready` 延迟与状态，探针不可达时诚实返回 `OFFLINE`。

### 1.2 Nginx 与 Vite 反向代理及 CON-01 403 加固
- **`apps/eaop-console/nginx.conf`**：
  - 新增 `/taskflow-api/`（`http://eaop-taskflow-api:8110`）与 `/datasync-api/`（`http://eaop-datasync-api:8111`）反代路由，透传 `Authorization`、`X-Trace-Id`、`X-EAOP-App-Id`、`Idempotency-Key`。
  - 统一 CON-01 403 正则升级为 `^/(?:(?:iam|ai|agent|orch|rag|obs|wf|data|taskflow|datasync)-api/)?(?:metrics|internal|api/v1/internal)(?:/|$)`，无尾斜杠与带尾斜杠均返回 `403` 并继承 `security_headers.conf`。
  - 新增 6 条精确匹配只读 `/portal-health/{reconcilex,supplychainx,financex,industrialx,assetx,modelgate}` 探活转发，仅映射上游 `/health/ready`，不暴露任何内部路径。
- **`apps/eaop-console/vite.config.ts`**：同步新增 `/taskflow-api`、`/datasync-api` 及 `/portal-health/*` 本地开发代理。
- **`tests/scripts/test_w5_c2r_int01_gates.py`**：在 `test_w5_con01_console_nginx_regex_and_security_headers` 中补充 `taskflow` 与 `datasync` 的 403 阻断断言及合法业务路由放行断言。

### 1.3 两大门户页面点亮（零假数据 / 诚实空态 / 总部只读拦截）
- **业务系统中心（`apps/eaop-console/src/views/applications/ApplicationsView.vue` & `contracts.ts`）**：
  - 移除 SupplyChainX / FinanceX / IndustrialX / AssetX 过时 `PLANNED` 标识，升级为 `v4.2.0-ga` 全栈 5 大业务系统（`:8088`、`:8101`、`:8102`、`:8103`、`:8104`）+ Go ModelGate Proxy（`:8112`）实时探活卡片、能力说明与门户直达入口。
  - 支持 `ALL / ONLINE / OFFLINE` 筛选与防竞态刷新；服务全离线时展示诚实离线提示横幅（`0 / 5`），严禁伪造在线态。
- **任务运行中心（`apps/eaop-console/src/views/tasks/TasksView.vue`）**：
  - 接入 Go TaskFlow（作业、运行实例、死信队列 DLQ）与 Go DataSync（连接器 Hub、同步管道、同步运行流水）双引擎实时看板。
  - 支持幂等触发、死信重投、TaskFlow 运行日志抽屉与 DataSync 批次账本抽屉；抽屉内置单调递增序列号守卫（`tfDrawerSeq` / `dsDrawerSeq`），彻底防止慢请求晚归串显。
  - 总部只读监管视角（`GROUP_HQ_SUPERVISORY_VIEW`）展示醒目只读横幅并禁用所有写操作按钮（`幂等触发`、`停用`/`启用`、`取消运行`、`死信重投`、`测试连通`、`幂等触发同步`）。

---

## 2. 自动化门禁与全链路验收结果

| 验收项 | 执行命令 / 范围 | 结果 |
| --- | --- | --- |
| TypeScript 类型检查 | `cd apps/eaop-console && npx vue-tsc --noEmit` | **PASS（0 错误）** |
| Vitest 全量单测 | `cd apps/eaop-console && npx vitest run` | **PASS（14 个测试文件 / 64 个用例全通过）** |
| 新增专项单测 | `apps/eaop-console/tests/console_ga_portal.spec.ts` | **PASS（5/5 通过：Nginx CON-01 403、5 大业务系统+ModelGate 在线/离线空态、TaskFlow/DataSync 离线空态、HQ 只读禁用、双抽屉竞态防串显）** |
| 生产构建 | `cd apps/eaop-console && npx vite build` | **PASS（2406 modules，18.21s）** |
| CON-01 Nginx 门禁 | `pytest tests/scripts/test_w5_c2r_int01_gates.py -v` | **PASS（4/4 通过）** |
| 本地隔离浏览器 E2E | `http://127.0.0.1:18092`（构建产物 `dist/` + 隔离 Mock 网关） | **PASS（`/applications` 5/5 + ModelGate 在线且零 `PLANNED`；`/tasks` TaskFlow 审计日志抽屉与 DataSync 批次账本抽屉正常下钻；0 console error、0 未捕获异常）** |

---

## 3. 停止条件核验
- 已完成全部代码开发、单测、构建、pytest 门禁与本地隔离浏览器 E2E 验收。
- 仅推送 `origin/feature/console-ga-portal`，**未**合并 `develop` / `main`，**未**触碰任何现网生产容器与 `E:\ReconcileX`。
