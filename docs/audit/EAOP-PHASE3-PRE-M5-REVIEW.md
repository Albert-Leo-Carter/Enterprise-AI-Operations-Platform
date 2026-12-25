# EAOP Phase 3 Pre-M5 全局架构审查与运维治理总报告

**基线版本**：`main = 4298f60`（本报告归档于独立评审分支 `docs/pre-m5-architecture-and-ops-review`，严守“禁止直接修改 `main`”原则）  
**审查日期**：2026-12-25  
**总体结论**：**PASS（架构健康、三层边界清晰、CentOS 磁盘已安全降至 `70%` / `10G` 可用、M5 设计方案就绪，满足 M5 正式立项前全部前置条件）**

---

## 1. M5-PRE-01 ～ M5-PRE-12 全阶段执行台账

| 阶段 | 执行内容 | 实际结果与状态 | 风险与未完成事项 |
|---|---|---|---|
| **M5-PRE-01** | 本地 Monorepo 全目录只读审查 | **PASS**：核实 6 大已实现模块（`reconcilex`、`iam`、`iam_sdk`、`iam-admin`、`eaop-console`、`model-gateway`、`agent-engine`）及全部规划占位目录 | 识别出 Phase 1 遗留 5 个 `platform/*` 占位目录已由 `platform/iam/` 吸收 |
| **M5-PRE-02** | M1–M4 全局架构与跨模块依赖审查 | **PASS**：0 循环依赖、0 业务绕过网关直连大模型 SDK、`shared/iam_sdk` 三端复用 | 提出 7 项非阻塞演进建议（含 `iam_auth` 下沉 SDK、ReconcileX AI 后续对接 M3 网关） |
| **M5-PRE-03** | IAM / Model Gateway / Agent Engine 边界与数据库复核 | **PASS**：3 大逻辑库与 4 条独立 Alembic 演化链清晰无冲突；全部 PG16 `FORCE RLS` + Append-Only 触发器完备 | M4 响应 DTO 可在后续迭代由 `dict` 升级为强类型 Pydantic Model |
| **M5-PRE-04** | EAOP Console 设计系统与 UX 复核 | **PASS**：唯一集团门户、11 类 Design Tokens、`reducedMotion`、全响应式、100% 真实 API 与诚实规划态 | 识别出 `views/*.vue` 54 处内联色值与 1 条良性 `ResizeObserver` 提示，列作 P3 打磨项 |
| **M5-PRE-05** | M5 Multi-Agent 总体架构与未来扩展规划 | **PASS**：完成 `ai/orchestration/` 三大编排模式、A2A 协议、Multi-Agent State、权限收缩、HITL SoD、独立 `alembic_version_orch` 与 6 张表设计；完成 M6/M7/Phase 4 边界契约 | 严格停留于设计态，**未启动 M5 编码** |
| **M5-PRE-06** | CentOS 虚拟机实时只读巡检 | **PASS**：实测 `/dev/sda2` `35G` 已用 `31G`、剩余 `2.5G`（`93%`）；实测 `/dev/sda` 整盘 `60G` 含 `20G` 未分配空间；30 容器、75 镜像、36 卷、16 网络全部查清 | 发现 Dify 6 容器与 `searxng` 因 `restart=always` 处于运行态 |
| **M5-PRE-07** | Docker 全资产 A/B/C 三类归属划分 | **PASS**：EAOP 13 常驻 + 3 退出容器、8 卷、3 核心网络划为 A 类绝对保护；Dify/SearXNG/ai-talent/cbp-window/crossborder 划为 B 类；18 匿名/无标签卷划为 C 类 `UNKNOWN` | 所有涉及用户数据的卷与运行中非 EAOP 容器均隔离保护 |
| **M5-PRE-08** | 零风险首批清理计划与交叉依赖核验 | **PASS**：脚本交叉核验 30 个悬空镜像与 13 个公开仓非 EAOP 镜像对 30 个容器 `overlap=set()` | 零误删风险 |
| **M5-PRE-09** | 分 4 批执行官方安全清理命令 | **PASS**：清理 Build Cache `1.481 GB` + 30 个悬空镜像 + 12 个公开仓闲置镜像（`hello-world` 多标签自动安全跳过）；**0 容器删、0 卷删、0 网络删** | 二阶段可选清理（Dify/ai-talent 等）留待单独审批 |
| **M5-PRE-10** | 清理后全量健康检查与磁盘复测 | **PASS**：根分区由 **`93%`（`2.5G` 空）降至 `70%`（`10G` 空，净释放 `+7.5G`）**；EAOP 13 核心容器、8 卷、ReconcileX `:8088`、IAM `:8090`、IAM Admin `:8091` 全部健康 | 无异常 |
| **M5-PRE-11** | 6 篇集团级文档归档（独立分支） | **PASS**：全部 6 篇文档落盘且零密钥/零内网 IP 泄露，`main` 保持 `4298f60` 未修改 | — |
| **M5-PRE-12** | 输出总审查报告并暂停待授权 | **PASS**：已完成并暂停 | 待用户决策下一步路径 |

---

## 2. 本次产出文档导航

1. [EAOP-GLOBAL-ARCHITECTURE-REVIEW.md](../architecture/EAOP-GLOBAL-ARCHITECTURE-REVIEW.md) — M1–M4 全局架构与前端设计系统复核
2. [EAOP-MODULE-BOUNDARY-AND-DEPENDENCY.md](../architecture/EAOP-MODULE-BOUNDARY-AND-DEPENDENCY.md) — 全局 DAG 依赖、服务契约与 M5–Phase 4 扩展边界
3. [EAOP-PHASE3-M5-ORCHESTRATION-DESIGN.md](../architecture/EAOP-PHASE3-M5-ORCHESTRATION-DESIGN.md) — M5 Multi-Agent Orchestration 架构设计（仅设计态）
4. [EAOP-CENTOS-DOCKER-INVENTORY.md](../ops/EAOP-CENTOS-DOCKER-INVENTORY.md) — CentOS 虚拟机 Docker 全资产只读盘点清单
5. [EAOP-CENTOS-DOCKER-CLEANUP-REPORT.md](../ops/EAOP-CENTOS-DOCKER-CLEANUP-REPORT.md) — Docker 分批安全清理结果、健康验证与 `20G` 扩容方案
6. `docs/audit/EAOP-PHASE3-PRE-M5-REVIEW.md`（本报告）

---

## 3. 遗留风险与后续行动建议（待审批）

| 优先级 | 风险 / 待办项 | 建议处置路径 |
|---|---|---|
| **P1（部署前置）** | M3 Model Gateway、M4 Agent Engine、EAOP Console 均已在本地与 GitHub Actions CI（PG16/Redis7）验证通过，但尚未部署至 CentOS 虚拟机 | 当前根分区已具备 **`10G` 可用空间（`70%`）**；建议先审批本批审查文档合并，再择机决定「选项 A：先行部署 M3+M4+Console 至虚拟机（含在 `eaop-iam-postgres` 初始化 `eaop_ai` 库与角色）」或「选项 B：先在本地进入 M5 Multi-Agent 开发，后续统一部署」 |
| **P2（架构小整固）** | `iam_auth.py` 在 M3/M4 存在重复样板；`apps/eaop-console/src/views/` 存在 54 处内联色值 | 建议在启动 M5 编码前安排一次轻量 PR，将 FastAPI IAM 依赖下沉至 `shared/iam_sdk/`，并收敛 ECharts 调色板常量 |
| **P2（虚拟机空间长期规划）** | Dify 6 容器（`~4.2G`）与 `ai-talent-local` 历史镜像（`~2.1G`）仍占空间；底层 `/dev/sda` 有 `20G` 未分配空间 | 若确认 Dify/Weaviate 不再需要，可单独审批二阶段停机清镜像（保留用户数据目录），或在维护窗口挂载 `/dev/sda4` 20G 数据盘 |
| **P3（体验与兼容性）** | LangGraph 1.3.4 `AgentRunStatus` 未来版本 msgpack 严格模式提示；`/ai-platform` 1 条良性 `ResizeObserver` 提示 | 随下次 AI 平台迭代顺带消除 |

**本阶段在此正式暂停，未启动 M5 正式编码，未触碰 `main` 分支，等待您的下一步指令。**
