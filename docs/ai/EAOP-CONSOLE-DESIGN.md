# EAOP 集团统一门户（EAOP Console）设计系统与产品规范

- **产品英文名称**：EAOP Enterprise Intelligence Center
- **产品中文名称**：EAOP 集团企业智能运营中心
- **工程路径**：`apps/eaop-console/`
- **架构层位**：第一层（集团统一门户），独立部署于 `eaop-console`（默认端口 `8092`），认证与租户上下文 100% 依赖 `platform/iam/`。
- **文档版本**：v1.0（M1 架构与设计评审稿）

---

## 一、设计理念与美学准则

EAOP 集团统一门户定位为 **Futuristic Enterprise Intelligence Center（面向集团高管、AI 平台架构师与授权运营官的企业级 AI 运营指挥中心）**，融合 **Premium Dark Enterprise SaaS**、**AI Operations Command Center** 与 **Enterprise AI Control Plane** 视觉语言。

### 必须坚持的设计特征
1. **克制的高级科技感**：以深空蓝与午夜黑建立沉稳高对比画布，以电光蓝与科技青作为主信息交互色，以微量星云紫标识 AI 推理、Agent 与 LangGraph 能力。
2. **玻璃拟态与细腻层次**：通过半透明磨砂卡片（Glassmorphism）、1px 极细微光边框与柔和径向环境光建立空间深度，而非粗重的实心边框或低质亮色渐变。
3. **动态秩序与实时呼吸感**：页面背景嵌入低不透明度静态/轻量动态科技坐标网格与极少量柔和环境光粒子（CSS/Canvas < 1% CPU 占用），用微弱脉冲点（Status Pulse）表达服务健康与 Agent 运行态。
4. **效率至上与零虚构数据**：高信息密度排版，所有数字指标采用等宽对齐（`tabular-nums`）；所有指标必须绑定真实后端 API，未上线/未接入模块明确呈现 `PLANNED` 标识或诚实空状态，**绝对禁止用假数据撑场面**。

### 明确禁止的反模式
- 禁止传统白底模板后台或千篇一律的“蓝色顶栏 + 灰白表格”风格；
- 禁止高饱和刺眼霓虹灯、全屏闪烁动画、强文字发光（`text-shadow` 眩光）；
- 禁止无意义卡片堆砌或牺牲表单/表格可读性换取花哨特效；
- 禁止把 ReconcileX 对账明细业务表单直接硬编码进门户（严格遵守三层架构边界）。

---

## 二、统一 Design System 与 Design Tokens

所有样式 Token 集中定义于 `apps/eaop-console/src/styles/tokens.css`，Element Plus Dark 主题变量与 Tailwind 主题扩展全部映射到同一套 CSS Custom Properties，确保全站 100% 视觉一致。

### 2.1 色彩体系（Color Palette）
```css
:root {
  /* 1. 深空背景层级（Deep Space & Midnight Canvas） */
  --eaop-bg-void: #030712;           /* 最底层深空画布 */
  --eaop-bg-base: #060d1f;           /* 主工作区午夜深空蓝 */
  --eaop-bg-elevated: #0b152c;       /* 侧边栏 / 抽屉 / 弹窗基底 */
  --eaop-bg-glass: rgba(13, 25, 48, 0.66);       /* 半透明玻璃拟态卡片 */
  --eaop-bg-glass-hover: rgba(19, 36, 68, 0.78); /* 卡片悬浮态 */

  /* 2. 主辅强调色（Electric Blue / Tech Cyan / AI Violet） */
  --eaop-primary: #38bdf8;           /* 电光天蓝（核心交互与聚焦） */
  --eaop-primary-strong: #2563eb;    /* 皇家电光蓝（主按钮/激活态） */
  --eaop-cyan: #22d3ee;              /* 科技青（数据流/链路/实时指标） */
  --eaop-ai-violet: #8b5cf6;         /* 星云紫（仅用于 AI/Agent/LangGraph 语义） */
  --eaop-ai-violet-soft: rgba(139, 92, 246, 0.16);

  /* 3. 语义状态色（Telemetry & Risk） */
  --eaop-success: #10b981;           /* 健康 / 运行成功 / 已上线 */
  --eaop-warning: #f59e0b;           /* 待审批 / 监管只读 / 延迟预警 */
  --eaop-danger: #ef4444;            /* 故障 / 熔断 / 越权拦截 */
  --eaop-planned: #64748b;           /* 规划中模块标识（PLANNED） */

  /* 4. 文本与边框层级 */
  --eaop-text-primary: #f1f5f9;      /* 高对比主文字 */
  --eaop-text-secondary: #94a3b8;    /* 次要说明与表头 */
  --eaop-text-muted: #64748b;        /* 辅助元数据 */
  --eaop-border-subtle: rgba(148, 163, 184, 0.14);
  --eaop-border-glow: rgba(56, 189, 248, 0.32);
  --eaop-border-ai: rgba(139, 92, 246, 0.36);

  /* 5. 圆角、间距与光影规范 */
  --eaop-radius-sm: 6px;
  --eaop-radius-md: 12px;
  --eaop-radius-lg: 16px;
  --eaop-blur-glass: blur(14px);
  --eaop-shadow-card: 0 10px 30px -12px rgba(2, 6, 23, 0.72), inset 0 1px 0 rgba(255, 255, 255, 0.05);
  --eaop-shadow-hover: 0 14px 36px -10px rgba(37, 99, 235, 0.28), 0 0 0 1px rgba(56, 189, 248, 0.32);
}
```

### 2.2 字体、间距与图标规范
- **无衬线字体栈**：`'Inter', 'Plus Jakarta Sans', 'PingFang SC', 'Microsoft YaHei', system-ui, sans-serif`
- **等宽数据/代码字体栈**：`'JetBrains Mono', ui-monospace, SFMono-Regular, Consolas, monospace`
- **数字排版强制规则**：所有 KPI 数值、Token 数、成本（Decimal 精确位）、延迟毫秒数、时间戳必须施加 `.tabular-num { font-variant-numeric: tabular-nums; }`，避免实时刷新抖动。
- **间距基准**：4px 网格体系（卡片内边距 `18px–20px`，栅格间距 `16px`，区块间距 `20px`）。
- **图标体系**：统一使用 `@element-plus/icons-vue` 线性矢量图标（1.5px 描边风格），配合自定义极简 SVG 品牌徽标与节点图标，不混用多套风格冲突的图标库。

### 2.3 玻璃拟态卡片、动画与 ECharts 图表规范
- **GlassCard 组件规范**：
  - 背景 `var(--eaop-bg-glass)` + `backdrop-filter: var(--eaop-blur-glass)`；
  - 顶边 1px 极淡电光渐变高亮线（`linear-gradient(90deg, transparent, rgba(56,189,248,0.45), transparent)`）；
  - 悬浮态（可点击卡片）仅做 `translateY(-2px)` + 细微边框提亮（`transition: all 220ms cubic-bezier(0.22, 1, 0.36, 1)`）。
- **背景视觉与动画克制准则**：
  - 仅在登录页与主壳层底层渲染极淡 32px 科技点阵网格（opacity `0.06`）与 2 处极柔和径向环境光晕（电光蓝 + 星云紫），尊重系统 `prefers-reduced-motion: reduce` 自动降级为静态背景；
  - 路由切换使用 160ms 轻量淡入上移过渡（`fade-slide-up`）；
  - 实时在线与运行中节点使用 2s 呼吸脉冲圆点（`status-pulse`）。
- **ECharts 统一科技主题（`src/styles/echartsTheme.ts`）**：
  - 透明画布背景、极淡虚线坐标轴（`rgba(148,163,184,0.12)`）、固定主色序列 `['#38bdf8', '#22d3ee', '#8b5cf6', '#10b981', '#f59e0b', '#f43f5e']`；
  - 面积折线图使用平滑纵向渐变填充（顶部 `0.28` 不透明度平滑衰减至底部 `0.00`）；
  - 暗色玻璃拟态 Tooltip（`backgroundColor: 'rgba(6, 13, 31, 0.92)'`, `borderColor: 'rgba(56, 189, 248, 0.35)'`）。

### 2.4 响应式规范与技术栈兼容约定
- **技术栈**：Vue 3.5 + TypeScript 5.7 + Vite 6 + Element Plus 2.9（启用 `element-plus/theme-chalk/dark/css-vars.css` 并覆写暗色 Token）+ Pinia 2.3 + Vue Router 4.5 + Axios 1.7 + **ECharts 5** + **@vueuse/core** + **Tailwind CSS 3**。
- **Tailwind CSS 与 Element Plus 防冲突配置**：`tailwind.config.ts` 中显式设置 `corePlugins: { preflight: false }`，防止 Tailwind Reset 破坏 Element Plus 按钮/表单默认样式。
- **响应式断点**：
  - `≥ 1440px`（指挥中心标准屏）：248px 展开侧边栏 + 4/5 列 KPI 网格 + 双栏/三栏 ECharts 画布；
  - `1024px–1439px`（笔记本标准屏）：自动支持侧边栏一键折叠至 68px 图标轨 + 2/3 列自适应栅格；
  - `< 1024px`：抽屉式导航 + 单列堆叠卡片，保证核心运维操作不溢出。

---

## 三、集团门户总体布局（12 模块导航 + 顶部状态栏）

### 3.1 左侧 12 项导航结构（分组呈现，保持清晰信息层级）
| 组别 | 序号 | 导航名称 | 路由 | 所需权限（前端引导 + 后端强校验） |
| :--- | :---: | :--- | :--- | :--- |
| **集团指挥** | 1 | 集团运营总览 | `/dashboard` | 已认证 |
| | 2 | 业务系统中心 | `/applications` | 已认证 |
| **AI 智能中枢** | 3 | AI 智能平台 | `/ai-platform` | `ai:model:read`（未启用模块时展示引导空状态） |
| | 4 | Agent 工作空间 | `/agents` | `ai:agent:read` |
| | 5 | 多 Agent 编排 | `/orchestration` | `ai:agent:read` |
| | 6 | 企业知识库 | `/knowledge-base` | `ai:kb:read` |
| **数据与运行** | 7 | 数据资产中心 | `/data-assets` | 已认证（按租户权限聚合可见资产） |
| | 8 | 工作流中心 | `/workflows` | `ai:agent:read` 或 `iam:personnel_change:read` |
| | 9 | 任务运行中心 | `/tasks` | `ai:agent:read` |
| | 10 | 运营分析中心 | `/analytics` | `ai:observability:read` 或 `iam:audit_log:read` |
| **协作与治理** | 11 | 通知中心 | `/notifications` | 已认证 |
| | 12 | 集团管理中心 | `/governance` | `iam:org:read` / `iam:user:read` / `iam:group:switch_subsidiary` |

### 3.2 顶部状态栏（Height: 60px，玻璃拟态吸顶）
- **左侧**：EAOP 科技品牌徽标（`EAOP Enterprise Intelligence Center`）+ 当前集团/租户切换器（仅 `GROUP_HQ` 授权账号显示无感切换下拉，子公司仅展示只读徽章）+ 当前主属组织。
- **中部**：全局快捷搜索框（`Ctrl/⌘ + K`，检索已注册业务系统、Agent、模型、知识库与页面菜单）。
- **右侧**：实时系统健康指示灯（聚合 IAM `/health/ready` + AI Platform `/health/ready` + ReconcileX 状态）+ 通知中心红点抽屉（真实待审批单与告警）+ 用户头像与个人设置/安全退出菜单。
- **监管模式警示条**：当集团总部用户切入子公司只读监管视角（`is_hq_supervisory_session=true`）时，顶栏下方高亮显示琥珀色半透明横幅并提供「一键返回集团总部」。

---

## 四、核心页面信息架构与真实数据源契约

### 4.1 集团运营驾驶舱（`/dashboard`）
- **顶部关键指标卡（全部绑定真实 API，未就绪后端指标显式显示 `— / 待接入`，绝不造假）**：
  - 集团组织数（`GET /iam-api/api/v1/orgs/tree`）
  - 下属子公司数（`GET /iam-api/api/v1/tenants/subsidiaries` / `GET /iam-api/api/v1/tenants`）
  - 接入业务系统数（`GET /ai-api/api/v1/console/applications`：已上线 `1` / 规划 `4`）
  - AI Agent 数量、今日 Agent 执行次数、模型调用量、Token 消耗、AI 成本（精确 Decimal）、Agent 成功率、异常任务（`GET /ai-api/api/v1/ai/observability/overview`）
  - 待处理审批（聚合 IAM `PENDING` 人员变更 + AI `PENDING` HITL 审批）
  - 系统健康情况（实时探活 IAM + AI Platform + ReconcileX）
- **7 组科技感 ECharts 可视化**：
  1. 集团业务与 AI 运行趋势（双轴折线面积图）
  2. AI 模型调用趋势（分组柱状/折线图）
  3. Token 消耗趋势（Prompt vs Completion 堆叠面积图）
  4. Agent 执行状态分布（环形仪表图：成功/挂起审批/运行中/失败）
  5. 业务系统健康状态矩阵（脉冲状态卡 + 延迟指标）
  6. 集团组织与子公司分布（水平条形图，来自真实子公司用户/组织统计）
  7. 任务执行状态实时流（最近 10 条真实任务与审计动态）

### 4.2 业务系统中心（`/applications`）
严格区分 **已实现并上线** 与 **规划建设中（PLANNED）**：
| 系统 | 定位 | 真实状态标识 | 卡片交互 |
| :--- | :--- | :---: | :--- |
| **ReconcileX** | 跨系统智能对账与异常处理平台（V1.2.1 · `AUTH_MODE=hybrid`） | `LIVE · 已上线`（绿色脉冲） | 展示当前租户是否已开通 `reconcilex` 授权、一键打开工作台（`:8088`）、查看系统运行健康 |
| **SupplyChainX** | 供应链智能运营平台 | `PLANNED · 规划中`（灰蓝标签） | 展示目标定位与规划能力，禁用“进入系统”按钮并提示尚未上线 |
| **IndustrialX** | 工业智能运维平台 | `PLANNED · 规划中` | 同上，严禁伪装可用 |
| **FinanceX** | 金融业务与风险管理平台 | `PLANNED · 规划中` | 同上 |
| **AssetX** | 企业资产管理平台 | `PLANNED · 规划中` | 同上 |

### 4.3 AI 智能平台、Agent 工作空间与多 Agent 可视化编排
- **AI 智能平台（`/ai-platform`）**：供应商管理（支持新增 OpenAI-Compatible / Qwen / DeepSeek / Gemini / Claude / vLLM / Ollama，密钥仅掩码展示）、模型注册表、一键健康探活、路由与降级策略编辑器、实时模型调用/Token/Decimal 成本/平均延迟图表。
- **Agent 工作空间（`/agents`）**：Agent 卡片与表格双视图、创建/编辑抽屉（选择编排模式、默认模型、绑定知识库与工具白名单、风险等级与超时配置）、在线试运行面板（SSE 实时流输出 + 历史运行回放）。
- **多 Agent 可视化编排监控（`/orchestration`）**：
  - 采用 **ECharts Graph / 自定义精密 SVG 拓扑画布** 渲染 LangGraph 真实执行图谱；
  - 区分节点类型图标与光环色：**Agent 节点（星云紫）**、**模型节点（电光蓝）**、**工具节点（科技青）**、**条件分支（菱形琥珀）**、**人工审批门控（红色/琥珀盾牌）**；
  - 支持点击任意节点展开右侧抽屉查看 **输入/输出 JSON、耗时、Token、状态、失败堆栈、检查点 ID（`checkpoint_id`）**；
  - 当遇到 `WAITING_APPROVAL` 节点时，在画布顶部弹出 **HITL 人工审批操作栏**（严格执行 SoD 禁自批，由异人审批后恢复 LangGraph 检查点继续执行）。
  - *边界声明*：Phase 3 聚焦 **可视化执行监控、检查点回放与审批干预**；拖拽式低代码编排画布列为后续 Phase 4 扩展，不越界建设。

### 4.4 企业知识库、数据资产、工作流、任务运行、运营分析、通知与集团管理中心
- **企业知识库（`/knowledge-base`）**：知识库创建（绑定租户与访问角色范围）、文档上传与解析/切分/Embedding/索引状态流水线进度、Chunk 预览、**RAG 混合检索测试台**（调节 Top-K、BM25/向量权重、RRF/Reranker 开关，高亮命中文本与完整文档引用溯源）。
- **数据资产中心（`/data-assets`）**：清晰分栏展示「已接入真实数据源/连接器」（聚合 ReconcileX 真实连接器与 AI 知识源元数据）与「企业数据治理/数据质量/数据血缘（Phase 4 规划演进模块，诚实标明当前边界）」。
- **工作流中心（`/workflows`）**：汇总多 Agent 工作流模板、AI 高风险 HITL 审批队列、IAM 人员变更待办与失败任务重试入口。
- **任务运行中心（`/tasks`）**：跨 Agent 运行与知识库文档异步入库任务的统一实时队列监视器，支持按状态筛选、中止运行（Cancel）与从检查点重试（Resume）。
- **运营分析中心（`/analytics`）**：支持时间范围（24h / 7d / 30d）、租户/组织筛选，全面展示 AI 调用成本（Decimal 汇总）、Token 消耗趋势、Agent 成功率、模型 P50/P95 延迟、异常分布与系统健康，每张图表右下角显式标注真实数据来源接口。
- **通知中心（`/notifications`）**：集中呈现真实待审批 AI 动作、IAM 待审批人员变更、模型健康异常与安全登录告警。
- **集团管理中心（`/governance`）**：展示当前集团租户、组织树摘要、子公司概览与当前账号生效权限，并提供一键跳转至专属治理后台 `apps/iam-admin`（`:8091`）的深度集成入口，避免重复开发全套 IAM 表单。
