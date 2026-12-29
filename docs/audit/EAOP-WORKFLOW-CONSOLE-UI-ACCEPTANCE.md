# EAOP Console `/workflows` 工作台验收报告

**文档编号**：`EAOP-WORKFLOW-CONSOLE-UI-ACCEPTANCE`  
**分支**：`feature/workflow-console-ui`（基于 `origin/develop@ade7389`）  
**交付范围**：`apps/eaop-console/`、`tests/scripts/test_w5_c2r_int01_gates.py`、`README.md`、本验收报告  
**日期**：2026-12-29

---

## 1. 交付物与契约对齐清单

### 1.1 `/wf-api` 客户端与 Nginx / Vite 代理
- **`apps/eaop-console/src/api/client.ts`**：新增 `WF_API_BASE`（默认 `/wf-api`）与 `wfClient` 实例，通过 `attachGatewayInterceptors(wfClient)` 原生继承 RS256 Bearer 令牌注入、单飞 401 Refresh Token 轮换、`X-Trace-Id` 链路标识与有界 GET 瞬态重试。
- **`apps/eaop-console/src/types/workflow.ts` & `apps/eaop-console/src/api/workflow.ts`**：严格对齐 `platform/workflow/app/api/v1/workflows.py`、`platform/approval/approval_engine/router.py` 与 `/health/ready` 真实契约；`startWorkflowInstanceApi` / `createApprovalRequestApi` 自动携带 `Idempotency-Key` 请求头防重。
- **`apps/eaop-console/nginx.conf` & `apps/eaop-console/vite.config.ts`**：
  - 新增 `/wf-api/` 反向代理至 `http://eaop-workflow-approval-api:8094`（本地开发代理默认 `http://127.0.0.1:8094`，支持 `VITE_WF_PROXY_TARGET` 覆盖）。
  - 统一 CON-01 403 拦截正则已补入 `wf`：`^/(?:(?:iam|ai|agent|orch|rag|obs|wf)-api/)?(?:metrics|internal|api/v1/internal)(?:/|$)`。
- **`tests/scripts/test_w5_c2r_int01_gates.py`**：补充 `wf` 前缀以及 `/wf-api/internal`、`/wf-api/metrics`、`/wf-api/api/v1/internal` 403 拦截断言，同时校验 `/wf-api/health/ready`、`/wf-api/api/v1/workflows/instances`、`/wf-api/api/v1/approvals/requests` 正常放行。

### 1.2 `views/workflows/` 工作台核心能力（零假数据 + 总部只读监管 + 真实权限控制）
- **`WorkflowsView.vue`**：
  - 探测 `/wf-api/health/ready`，未连接时展示诚实离线空态，严禁展示任何虚构流程或审批数据；保留 `IAM 人员审批实时待办（只读联动）` 与 `apps/iam-admin` 直达入口。
  - 总部只读监管视角（`isSupervisory` 或 `GROUP_HQ_SUPERVISORY_VIEW`）展示 `.hq-supervisory-banner` 并强制禁用全部写按钮。
- **`WorkflowDefinitionsInstancesPanel.vue`**：
  - **版本化流程定义（FSM / DAG）**：支持按 `workflow_code` 筛选、分页、查看拓扑定义抽屉、新建版本化定义（自动递增版本号）、一键发起流程实例（自动生成并可重新生成 `Idempotency-Key`）。
  - **流程实例 8 态生命周期监控**：支持 `DRAFT | PENDING | RUNNING | WAITING_APPROVAL | SUCCEEDED | REJECTED | CANCELLED | TIMEOUT` 筛选、分页、竞态防串显序列号守卫、PG16 Checkpoint 检查点与 Append-Only 状态迁移流水抽屉、断点恢复与取消实例操作。
- **`ApprovalCenterPanel.vue`**：
  - **集团多级审批中心**：待办审批列表展示 Decimal(18,6) 精确金额与币种、分级标签、发起人、SHA-256 业务快照摘要、当前审批级次与串联/会签进度，支持状态/来源应用筛选、分页与竞态防串显守卫。
  - **防误操作确认与 SoD 前端拦截**：当 `requested_by === currentUserId` 时显式标记 `SoD 禁自审` 并禁用批准/驳回按钮；异人审批时弹出二次确认摘要（核对金额、币种、发起人与完整 64 位 `snapshot_sha256`）并随决策提交防篡改校验。
  - **合规转审/委托弹窗**：前端拦截转回原发起人（SoD）与转给本人，自动参考当前级次授权角色与自身角色交集。
  - **不可变审批决策流水抽屉**：展示 `appr_tasks` 多级串联/会签进度、`appr_decisions` PG16 Append-Only 决策记录及只读业务快照载荷。

---

## 2. 自动化门禁与构建验证结果

| 验证项 | 执行命令 | 结果 |
| :--- | :--- | :--- |
| TypeScript 类型检查 | `npm --prefix apps/eaop-console run typecheck` (`vue-tsc --noEmit`) | **PASS（0 错误）** |
| Console Vitest 全量单测 | `npm --prefix apps/eaop-console run test` (`vitest run`) | **PASS（12 个测试文件 / 52 项用例全绿，含 `tests/workflows.spec.ts` 7 项专项测试）** |
| Console 生产构建 | `npm --prefix apps/eaop-console run build` (`vite build`) | **PASS（2387 modules transformed，0 报错）** |
| W5 CON-01 Nginx 403 门禁 | `pytest tests/scripts/test_w5_c2r_int01_gates.py -v` | **PASS（4/4 passed）** |

---

## 3. 本地隔离全链路浏览器 E2E 验收记录

- **隔离环境**：独立运行真实 `platform/workflow/app/main.py`（监听 `127.0.0.1:18094`，独立临时 SQLite 库 + RS256 JWKS）+ 隔离 Mock IAM（`127.0.0.1:18090`）+ Console Vite Dev Server（`127.0.0.1:18092`，`VITE_WF_PROXY_TARGET=http://127.0.0.1:18094`），未触碰任何现网生产容器与 `E:\ReconcileX`。
- **实测全链路**：
  1. 以 `sub_alpha` / `reviewer@alpha.internal` 登录并进入 `/workflows`，确认在线脉冲 `工作流与审批引擎在线`。
  2. 核验 `finance_payment_dag` (`v1`, `DAG`, `PUBLISHED`) 与 `PAY-E2E-2026-001` (`WAITING_APPROVAL`) 真实展示；打开 `检查点抽屉` 成功渲染 2 条 Checkpoint 快照与 5 条状态迁移事件。
  3. 切换至 `集团多级审批中心`：
     - 本人发起的 `PAY-SELF-SOD-002`（`28800.000000 CNY`）正确渲染 `SoD 禁自审` 标签并禁用批准/驳回按钮。
     - 他人发起的 `Alpha 子公司大额货款拨付审批`（`125000.500000 CNY`）正确渲染发起人 `initiator@alpha.internal` 与 SHA-256 摘要；打开 `决策流水` 抽屉确认 Append-Only 审计提示与多级进度表。
     - 点击 `批准` 核对二次确认弹窗金额与完整 SHA-256 后提交 `POST /wf-api/api/v1/approvals/requests/{id}/decisions`，返回 HTTP `200`，审批单流转为 `APPROVED` 并从待办列表移除，关联工作流实例同步由 `WAITING_APPROVAL` 恢复推进（实测因超时窗口到达触发真实 8 态 `RUNNING → TIMEOUT` 终态流转）。
  4. **浏览器异常统计**：`0` console errors、`0` uncaught page exceptions。

---

## 4. 并行防冲突红线自查

经 `git status` / `git diff --name-only origin/develop` 核查，本次改动严格限定在 `apps/eaop-console/`、`tests/scripts/test_w5_c2r_int01_gates.py`、`README.md` 与 `docs/audit/EAOP-WORKFLOW-CONSOLE-UI-ACCEPTANCE.md`，**零修改** `data/`、`platform/`、`ai/`、`shared/`、`.github/`、`infrastructure/`、`apps/reconcilex/`、`apps/iam-admin/`。
