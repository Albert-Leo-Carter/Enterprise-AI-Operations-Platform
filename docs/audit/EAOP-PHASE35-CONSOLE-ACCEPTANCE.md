# EAOP Phase 3.5 — 阶段 B：EAOP Console 前端稳定性专项验收报告

> **项目名称**：Enterprise AI Operations Platform（EAOP）  
> **实施阶段**：Phase 3.5 — Stage B（Console 前端稳定性专项修复）  
> **特性分支**：`feature/phase35-console-hardening`（基于 `develop@fb57606` 切出）  
> **代码修复提交 SHA**：`217a8fd9a079d947c975d50cf5fb02c294267921`（短哈希 `217a8fd`）  
> **受保护基线状态**：`main == 4298f60`（未触碰）、`develop == fb57606`（未合并）、原始备份 `E:\ReconcileX` 未触碰、后端/数据库/虚拟机容器均未修改  
> **验收日期**：2026-12-25  
> **总体结论**：**PASS（阶段 B 代码、自动化测试、生产构建与本地受控浏览器全项验收通过；虚拟机容器重部署待后续阶段授权，标记为 `NOT TESTED`）**

---

## 一、执行边界与约束合规核查

| 约束要求 | 实际执行结果 | 判定 |
| --- | --- | --- |
| 独立特性分支 `feature/phase35-console-hardening` | 基于 `develop@fb57606` 创建，仅修改 `apps/eaop-console/` 与本报告 | **PASS** |
| 禁止修改 `main` 与 `develop` | `main` 保持 `4298f60`，`develop` 保持 `fb57606`，未执行合并 | **PASS** |
| 禁止修改后端业务逻辑（IAM / ReconcileX / Model Gateway / Agent Engine） | `git diff --name-only develop` 零变更涉及 `platform/`、`ai/`、`shared/`、`apps/reconcilex/`、`apps/iam-admin/` | **PASS** |
| 禁止修改数据库与虚拟机容器 | 零 SSH 写操作、零 Docker / PostgreSQL / Redis 变更 | **PASS** |
| 禁止删除现有测试或屏蔽浏览器异常日志 | 保留全部 17 项既有 Vitest 用例并新增 4 项专项回归测试；`EChartBox.vue` 零异常吞噬 | **PASS** |
| 敏感信息与内网地址脱敏 | 提交前扫描 0 命中密码、私钥、Token 与内网 IP | **PASS** |

---

## 二、修改文件清单

| 编号 | 文件路径 | 变更类型 | 对应专项 | 摘要说明 |
| --- | --- | --- | --- | --- |
| 1 | `apps/eaop-console/src/views/agents/components/AgentRunWorkbench.vue` | 修改 | B1 | HITL 审批表横向滚动容器、`184px` 不透明固定操作列、按钮 `flex-nowrap`、工具名/拦截原因单行省略与 Tooltip |
| 2 | `apps/eaop-console/src/layouts/ConsoleLayout.vue` | 修改 | B2 | 顶部租户名称单行省略与完整名称 Tooltip、多断点响应式空间分配（含 `<=768px` 侧边栏紧凑图标态），保留总部切换与监管警示条 |
| 3 | `apps/eaop-console/src/components/EChartBox.vue` | 修改 | B3 | 根因重构 `ResizeObserver` 生命周期：监听 `containerRef` 与 `empty`、0×0 保护、单实例防重、尺寸去重、`rAF` 清理、`visibilitychange` 同步与卸载回收 |
| 4 | `apps/eaop-console/src/views/ai-platform/AiPlatformView.vue` | 修改 | B3 | 为 8 个非默认 `<el-tab-pane>` 启用 `lazy` 懒加载，避免隐藏 Tab 在 `0×0` 面板上预挂载表格与图表 |
| 5 | `apps/eaop-console/tests/phase35_console_hardening.spec.ts` | 新增 | B1/B2/B3 | 新增 4 项回归测试覆盖 HITL 审批表与 SoD 交互、顶部超长租户名省略与总部监管回归、`EChartBox` 全生命周期与 `AiPlatformView` Tab 懒加载 |
| 6 | `docs/audit/EAOP-PHASE35-CONSOLE-ACCEPTANCE.md` | 新增 | 交付文档 | 本阶段专项验收报告 |

---

## 三、修复前后对比分析

### B1：HITL 审批表格窄屏布局重叠（`AgentRunWorkbench.vue`）

- **修复前问题**：
  1. 审批表格固定右侧操作列宽度不足且缺少显式 `min-width >= 176px`，操作按钮未强制 `flex-nowrap`，窄屏下按钮容易换行挤压。
  2. 全局主题变量 `--el-fill-color-blank` 为半透明值（`rgba(11, 21, 44, 0.65)`），导致 Element Plus 右侧固定列（`td.el-table-fixed-column--right`）在横向滚动时背景半透明，底层「拦截原因」文本透底并与「批准并续跑 / 驳回」按钮视觉重叠。
  3. 缺少独立横向滚动外层容器，且 `tool_name` / `reason` 缺少统一 Tooltip 交互保障。
- **修复后结果**：
  1. 外层包裹 `.approval-table-scroll`（`overflow-x: auto`），表格显式设置 `class="hitl-approval-table"`，总宽超出容器时平滑横向滚动。
  2. 操作列设置 `width="184" min-width="184" fixed="right" class-name="hitl-action-col"`；按钮组 `.hitl-action-btns` 使用 `display: inline-flex; flex-wrap: nowrap; gap: 10px; white-space: nowrap`。
  3. 对 `.hitl-approval-table :deep(td.el-table-fixed-column--right)` 强制涂覆不透明深色背景 `var(--eaop-bg-elevated)`（`#0b152c`），表头与悬浮态采用不透明 `var(--eaop-bg-surface)`（`#0f1c38`）并辅以左边界阴影，彻底消除滚动透底重叠。
  4. `tool_name`（`min-width="185"`）与 `reason`（`min-width="240"`）显式包裹 `<el-tooltip>` 并做单行省略；完整保留 `status`（审批状态）、`risk_level`（风险级别）、`created_at` 与 `reason`（拦截原因）列，未做任何隐藏。

### B2：顶部租户名称过长与窄屏状态栏挤压（`ConsoleLayout.vue`）

- **修复前问题**：
  1. 子公司静态租户名称缺少独立单行截断容器与 Tooltip，当租户名较长（如 `EAOP Isolation Test Subsidiary`）时易导致状态栏换行或拥挤。
  2. 首次浏览器复测在 `640×800` 窄屏下进一步暴露根因：`248px` 左侧边栏未在窄屏紧凑化，叠加右侧状态区 `309px` 与次要字段占宽，导致 `.tenant-static-name` 被压缩至不可见（`0px`）且相邻 `子公司` 标签右缘裁切。
- **修复后结果**：
  1. 子公司静态租户名称包裹 `<el-tooltip :content="auth.profile?.tenant_name || '—'" placement="bottom" :show-after="200">` 与 `<strong class="tenant-static-name">`，强制单行省略（`white-space: nowrap; overflow: hidden; text-overflow: ellipsis`）。
  2. 优化顶部栏分级响应式策略：`<=1120px` 隐藏次要「所属组织」块与分隔线并收敛间距；`<=960px` 折叠右侧 `.user-meta` 文本；`<=820px` 隐藏「当前租户」前缀标签；`<=768px` 将左侧边栏自动紧凑为图标态（`var(--eaop-sidebar-collapsed)`，实测 `68px`）并收紧顶栏留白；`<=560px` 隐藏健康胶囊保底展示租户身份。
  3. 完整保留集团总部 `.tenant-switcher` 租户切换逻辑、子公司只读身份标识与 `.supervisory-strip` 集团总部只读监管警示条。

### B3：`ResizeObserver` 生命周期与隐藏 Tab 尺寸根因修复（`EChartBox.vue` + `AiPlatformView.vue`）

- **修复前问题**：
  1. `EChartBox.vue` 仅在 `onMounted` 时绑定一次 `ResizeObserver`，未响应 `containerRef`（`v-if="!empty"` 切换导致 DOM 挂载/销毁）与 `empty` 状态变化；也未在 `0×0` 隐藏容器中拦截 `echarts.init` / `resize`，且未做尺寸变化去重、`requestAnimationFrame` 取消清理及 `document` `visibilitychange` 同步。
  2. `AiPlatformView.vue` 的 9 个 `<el-tab-pane>` 未配置 `lazy`，进入默认 Tab 时即提前渲染其余 8 个隐藏面板内的表格与 ECharts 容器（`0×0` 尺寸），触发同步布局重排与 `ResizeObserver` 告警风险。
- **修复后结果**：
  1. `EChartBox.vue` 通过 `watch(containerRef, ..., { flush: 'post' })` 与 `watch(() => [props.option, props.empty], ...)` 精准管理挂载、更新与销毁；跟踪 `observedEl` 防止同一元素重复注册 `ResizeObserver`。
  2. 封装 `getContainerSize()` 守卫 `width <= 0 || height <= 0`，在隐藏 Tab 或 `0×0` 状态下延迟初始化/跳过无效 `resize`；通过 `lastWidth` / `lastHeight` 去重避免重复触发 ECharts 重绘；通过 `scheduleSync()` 合并同一帧内多次回调并在销毁/切换 `empty` 时严格调用 `cancelAnimationFrame(rafId)`。
  3. 注册与清理 `document` `visibilitychange` 监听，当页面从隐藏恢复可见时重新同步容器尺寸；`onBeforeUnmount` 时完整释放 `visibilitychange`、`ResizeObserver`、`rAF` 与 ECharts 实例；**全程未通过捕获或屏蔽异常日志掩盖错误**。
  4. `AiPlatformView.vue` 对 `models`、`routing`、`keys`、`analytics`、`health`、`logs`、`quotas`、`playground` 全部 8 个非默认 Tab 启用 `lazy` 懒加载。

---

## 四、自动化测试与构建结果

> **执行位置**：`apps/eaop-console/`（在完成 B2 `640×800` 二次根因修复后，按验收纪律**全量重新执行**全部检查，记录完整退出码）

| 检查项 | 执行命令 | 结果摘要 | 退出码 | 判定 |
| --- | --- | --- | --- | --- |
| TypeScript 类型检查 | `npm run typecheck` (`vue-tsc --noEmit`) | 0 errors | `0` | **PASS** |
| Vitest 全量单元测试与回归测试 | `npm run test` (`vitest run`) | **Test Files 6 passed (6) \| Tests 21 passed (21)**（耗时 `8.11s`） | `0` | **PASS** |
| Vite 生产构建 | `npm run build` (`vue-tsc --noEmit && vite build`) | `2352 modules transformed`，`dist/` 产物生成完成（耗时 `15.90s`） | `0` | **PASS** |

### Vitest 6 个测试文件明细（21 / 21 PASS）

1. `tests/client.spec.ts` — 3 tests passed
2. `tests/views.spec.ts` — 3 tests passed
3. `tests/agent_engine.spec.ts` — 3 tests passed
4. `tests/ai_gateway.spec.ts` — 4 tests passed
5. `tests/auth_router_nav.spec.ts` — 4 tests passed
6. `tests/phase35_console_hardening.spec.ts`（新增）— **4 tests passed**：
   - B1：验证 HITL 审批表 `.approval-table-scroll`、操作列 `width=184` & `fixed=right`、`.hitl-action-btns` 按钮不隐藏状态与原因，及点击批准触发真实 API 调用。
   - B2：验证超长子公司租户名称单行省略与 Tooltip 内容，并验证集团总部账号 `.tenant-switcher` 与 `.supervisory-strip` 完整保留。
   - B3 (`EChartBox`)：验证 `0×0` 隐藏容器跳过 `echarts.init`、单 `ResizeObserver` 防重、相同尺寸去重、尺寸变更合并至单次 `rAF`、不可见/恢复 `visibilitychange` 重同步、`empty` 切换回收与 `unmount` 时 `disconnect` / `cancelAnimationFrame` / `dispose` 全清理。
   - B3 (`AiPlatformView`)：验证默认 Tab 仅挂载首面板、非默认 `analytics` 面板仅在切换激活后懒加载渲染 `EChartBox`。

---

## 五、真实浏览器实测结果

> **实测方式**：在不触碰 CentOS 虚拟机容器的前提下，通过本地受控 Vite 预览服务（`http://127.0.0.1:5178/`）反代至现有运行中的后端 API（Host-observed origin：`http://127.0.0.1:5178`，`blocked_origins: none`），完成全套多视口交互验收，验收结束后已彻底终止本地临时预览服务。  
> **证据说明**：`webview_browser` 运行环境限制了 `page.evaluate` / `page.on('console')` / `getComputedStyle` 脚本注入，因此控制台零报错基于浏览器 HUD `ConsoleErrors` 实时计数核验，固定列不透明背景与布局无重叠结合真实 DOM 边界框坐标（`boundingBox`）与视觉截图确认，并辅以 Vitest 单元测试对 `ResizeObserver` 与样式契约做代码级断言。

### 5.1 浏览器验收项汇总

| 验收项 | 视口与场景 | 实测几何与交互数据 | 判定 |
| --- | --- | --- | --- |
| **B2 顶部租户名（标准窄桌面）** | `1024×768`，子公司账号 `sub_iso_test` | `header.console-topbar`: `776×60px` 单行；`.tenant-static-name`: `199.77×17.33px` 单行无换行；`子公司` 标签 `51.33×20px` 无裁切，距右侧区 `39.13px`；悬浮触发完整 Tooltip `EAOP Isolation Test Subsidiary` | **PASS** |
| **B2 顶部租户名（超窄屏）** | `640×800`，子公司账号 `sub_iso_test` | 侧边栏自动紧凑至 `68px`；`header.console-topbar`: `572×60px` 单行；`.tenant-static-name`: `isVisible=true`，`168×17.33px` 单行省略；`子公司` 标签 `51.33×20px` 完整无裁切，距右侧区 `35.33px`；`640×800` 下悬浮 Tooltip 正常弹出完整名称 | **PASS** |
| **B2 总部切换与只读监管条** | `1024×768` & `640×800`，集团总部账号 `group_hq` | `.tenant-switcher` 在 `1024×768`（`196×24px`，间隙 `84.13px`）与 `640×800`（`168×24px`，间隙 `94.66px`）均完整无裁切；切换至 `sub_iso_test` 后 `.supervisory-strip` 完整显示，点击「返回集团总部」正常恢复 | **PASS** |
| **B1 HITL 审批表（标准窄桌面）** | `1024×768`，`/agents` | `.approval-table-scroll` `651.33×216.67px`，内表 `963px`；操作列 `184px`（`>=176px`）；「批准并续跑」（`y=513.47`）与「驳回」（`y=513.47`）单行 `0px` 垂直偏差；固定右列不透明遮蔽无透底、零重叠；悬浮 `.hitl-tool-pill` 正常显示 Tooltip | **PASS** |
| **B1 HITL 审批表（窄屏横向滚动）** | `720×800`，`/agents` | `.approval-table-scroll` 视口 `547.33px`、内表 `963px`；横向滚动 `180px` 后 `innerBodyBox.x` 由 `117.33px` 平滑移至 `-62.67px`；右侧操作列稳定锚定 `184px` 且不透明遮蔽滚动中的「拦截原因」/「状态」，按钮保持单行（`y=559.76`，`0px` 偏差）零重叠 | **PASS** |
| **B1 HITL 真实按钮交互（SoD 拦截）** | `1024×768`，点击 `PENDING` 行「批准并续跑」 | 真实发送 `POST /agent-api/api/v1/ai/approvals/.../review` 返回 **HTTP `409 Conflict`**（`SOD_VIOLATION`），界面清晰弹出 `[SOD_VIOLATION] Separation of Duties violation: run initiator cannot review their own high-risk approval`，审批单状态安全保持 `PENDING` | **PASS** |
| **B3 ECharts Tab 懒加载与反复切换** | `1024×768`，`/ai-platform` | 默认 Tab `1. 供应商管理` 与 `2. 模型注册中心` 下 `canvas=0`（确认懒加载生效）；切入 `5/6. Token 与多币种成本` 渲染 `651×250px`；切至 `8. 调用日志` / `在线推理` 后多次切回仍稳定为 `651×250px` | **PASS** |
| **B3 视口缩放与可见性隐藏恢复** | `1024×768 ↔ 768×768` + 切页隐藏恢复 | 视口缩至 `768×768` 时图表平滑自适应至 `595×250px`（初测无折叠侧边栏时为 `415×250px`），恢复 `1024×768` 时准确回到 `651×250px`；经新建标签页遮挡并切回后图表保持 `651×250px` 正常显示 | **PASS** |
| **浏览器控制台与 `ResizeObserver` 零告警** | 全流程（初测 + 修复后复测） | 浏览器 HUD `ConsoleErrors = 0`，**`ResizeObserver` 告警/错误 = `0`**（注：SoD 交互产生的预期业务响应 `HTTP 409` 除外） | **PASS** |

- **Host-Verified 截图证据**：
  - 初测收尾截图：`browser_evidence/93f2fabe-bdbc-40ec-93ea-98e6f4de5ee7/final_step_43.png`
  - 修复后复测收尾截图：`browser_evidence/93f2fabe-bdbc-40ec-93ea-98e6f4de5ee7/final_step_69.png`（确认 `1024×768` 下顶部状态栏单行整齐、ECharts 图表清晰渲染）

---

## 六、未测试项目（NOT TESTED）

以下项目按阶段 B 范围边界**刻意未执行**，如实标记为 `NOT TESTED`：

| 项目 | 当前状态 | 原因说明 |
| --- | --- | --- |
| CentOS 虚拟机 `eaop-console` Docker 镜像重建与容器上线 | **NOT TESTED** | 阶段 B 明确禁止修改虚拟机现有容器，当前虚拟机仍运行 `phase3-95cfcca` 镜像 |
| `feature/phase35-console-hardening → develop` 合并及 `develop → main` 发布 | **NOT TESTED** | 阶段 B 明确禁止合并 `develop` 与 `main`，需待人工审核批准 |
| Nginx 生产静态构建产物在虚拟机 8092 端口的实机回放 | **NOT TESTED** | 需待镜像重建并部署至 CentOS 虚拟机后验证（本次仅完成本地 Vite Build 产成校验与本地受控预览反代实测） |
| Redis ACL 持久化、Docker 容器重启恢复、PG16 恢复演练、Model Gateway / Agent Engine 后端加固 | **NOT TESTED** | 属于 Phase 3.5 后续阶段，阶段 B 严禁越界启动 |

---

## 七、剩余风险与后续建议

1. **Chunk 体积提示（低风险 / 既有现象）**：`vite build` 正常完成（exit 0），但 `vendor-echarts`（`1,036 kB`，gzip `343 kB`）与 `vendor-element`（`1,098 kB`，gzip `346 kB`）沿用原有分包策略，后续迭代可考虑对 ECharts 改为按需模块引入以进一步压缩首屏下载体积。
2. **极窄移动端菜单展开能力（低风险 / 已知边界）**：当前在 `<=768px` 视口下侧边栏通过纯 CSS 自动紧凑为 `68px` 图标导航态（保留全部模块图标点击跳转与顶部完整身份展示），适合企业运维平板与窄窗口分屏；若未来有手机端完整文字导航抽屉需求，可在后续版本补充移动端 Drawer 菜单。
3. **测试日志噪声（无功能风险）**：Vitest 运行 `agent_engine.spec.ts` / `ai_gateway.spec.ts` 时，jsdom 针对未 mock 的底层离线探测 XHR 输出 `AggregateError` stderr 属于既有离线容错用例预期行为，不影响测试结果（21/21 PASS）。
4. **下一步待授权事项**：待您审核本报告后，可授权将 `feature/phase35-console-hardening` 合入 `develop`，或按顺序进入 Phase 3.5 下一专项（Redis ACL / Docker 韧性 / PG16 备份恢复演练 / 后端稳定性加固），并在 Phase 3.5 统一阶段安排 `eaop-console` 镜像更新上线。

---

## 八、Git 提交与分支记录

- **特性分支**：`feature/phase35-console-hardening`
- **基线分支**：`develop`（`fb57606fd6169088184e866c9fd4f90ce9922a30`）
- **代码与回归测试提交 SHA**：`217a8fd9a079d947c975d50cf5fb02c294267921`
- **提交信息**：`fix(console): harden HITL table layout, topbar tenant ellipsis, and EChartBox ResizeObserver lifecycle`
- **验收报告提交**：紧随代码提交追加于同一特性分支 `feature/phase35-console-hardening` 并推送至 `origin/feature/phase35-console-hardening`
