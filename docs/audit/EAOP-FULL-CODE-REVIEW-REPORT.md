# EAOP 全集团代码质量与安全审查终版报告

> **专项编号**：EAOP Quality & Security Remediation (QSR)  
> **归档日期**：2026-12-29  
> **审查基线**：`main@4298f60` + `develop@fb57606` + Phase 3.5 全部未合并分支（Stage B `0a7127f`、C1 `bdef94c`、C2 `1b4d923`、C2R `b271cff`、C3 `c6350de`）  
> **审查模式**：严格只读双轮并行审计（11 个专职视角），全部 Critical 与核心 High 缺陷均已执行源码直验。  
> **关联文档**：
> - 完整缺陷台账：`docs/audit/EAOP-SECURITY-DEFECT-REGISTER.md`
> - 跨分支复核报告：`docs/audit/EAOP-CROSS-BRANCH-DEFECT-VERIFICATION.md`
> - 测试与 CI 诚实度报告：`docs/audit/EAOP-TEST-AND-CI-INTEGRITY-REPORT.md`
> - 历史验收报告纠正记录：`docs/audit/EAOP-ACCEPTANCE-EVIDENCE-CORRECTION.md`
> - 集团公共能力治理：`docs/architecture/EAOP-SHARED-CAPABILITY-GOVERNANCE.md`
> - QSR 整改架构与实施计划：`docs/architecture/EAOP-QUALITY-SECURITY-REMEDIATION-PLAN.md`
> - 发布与回滚预案：`docs/ops/EAOP-REMEDIATION-RELEASE-AND-ROLLBACK-PLAN.md`

---

## 一、总体结论与门禁判定

| 评估维度 | 结论 | 核心依据 |
|---|---|---|
| **`main@4298f60` 直接上线** | **不通过（BLOCKED）** | 存在 **4 项 Critical** 阻断缺陷（M4 多工具门控绕过、M3 密钥解密长事务行锁、IAM 同步 CLI 漏设 PG16 RLS、M3 PG16 RLS 测试假阳性）及多项 High 安全/可用性缺陷；且 `main` 缺失 `develop` 的 PG16 RLS `after_begin` 修复、Dockerfile 修复及 Console `/agent-api/` 代理。 |
| **Phase 3.5 直接合并** | **不通过（BLOCKED）** | C1 与 C2R 在 4 个核心 Python 文件和 2 套 Redis 模板上存在必然冲突与接口断裂；C1/C2R/C3 自身存在 7 项 High 级缺陷；多份 Phase 3.5 验收报告存在 7 处实质偏差。 |
| **缺陷复核总盘点** | **40 项独立缺陷（4 Critical + 36 High）** | 对应初版报告的 37 栏位（展开 `C3-01~C3-04` 为 4 项独立缺陷）。跨分支复核后：**`CONFIRMED` 35 项**（4 Critical + 31 High）、**`PARTIALLY_FIXED` 3 项**（High）、**`FIXED_IN_FEATURE` 2 项**（High）、`FALSE_POSITIVE` 0 项。 |
| **整体工程评价** | **集团底座已成型，短板集中于安全边界、并发状态机与测试真实性** | PG16 `FORCE RLS`（fail-closed）、MultiFernet 密钥体系、IAM 集团-子公司治理模型、ReconcileX 金融对账主链路架构扎实；按 QSR 分阶段整改闭环后可达到生产准入条件。 |

---

## 二、集团级 11 大模块审查全景

| 集团模块 | 审查覆盖范围 | Critical | High（含已修/部分修） | 核心风险画像 |
|---|---|---:|---:|---|
| **IAM** | `platform/iam`、`shared/iam_sdk`、CLI、迁移、测试 | 1 | 6 | 同步 CLI 漏设 RLS 静默漏同步；跨租户 Refresh 残留；角色/人事审批提权；Data Scope 跨角色并集越权；缺行锁；PG16/Redis 实测覆盖不足 |
| **IAM Admin** | `apps/iam-admin`（全部 11 视图、Store、Nginx） | 0 | 1 | `UsersView.vue` 编辑角色静默剥离 `org_unit_id`/`expires_at` 并拉平 `data_scope`；令牌存 `localStorage`、缺 CSP |
| **ReconcileX** | `apps/reconcilex`（后端/前端/Celery/AI/连接器/CI） | 0 | 8 | IAM 桥接覆写绑定/登出未吊销/`AUTH_MODE` fail-open；SFTP SSRF 与 Host Key 时序错；XFF+`*` 绕过限流；`/auth/me` 空权限与 `/auth/login` 500；长任务看门狗误杀；批量复核/聚类 AI 缺锁；外部 LLM 漏 PII 脱敏；CI 100% 跳过 PG16 |
| **Model Gateway (M3)** | `ai/model-gateway`（全部核心代码、适配器、测试、CI） | 2 | 6 | 密钥解密长事务 PG 行锁；PG16 RLS 测试假阳性；SSRF 绕过；Redis 限流非原子；Rerank/Failover 绕过配额；Claude 缓存重复扣减少计费；Dockerfile/就绪探针缺陷（已在未合并分支修） |
| **Agent Engine (M4)** | `ai/agent-engine`（LangGraph、工具、租约、HITL、CI） | 1 | 5 | 多工具调用仅检 `pending[0]` 绕过 5 层门控与 HITL；SSRF 缺 DNS + 任意 URL 透传用户 JWT；HITL 审批人身份提权；分布式租约脑裂与 Fencing TOCTOU；`main` 缺 `after_begin` RLS（`develop` 已修） |
| **EAOP Console** | `apps/eaop-console`（门户、Nginx、Stage B） | 0 | 2 | `main` 缺 `/agent-api/` 代理（`develop` 已补但留 `/internal` 尾斜杠漏拦）；双令牌明文 `localStorage` 缺 CSP；Stage B `EChartBox` 卸载竞态与 `setOption` 丢帧（Medium） |
| **Redis Reliability (C1)** | `feature/phase35-redis-reliability` | 0 | 1（与 C2R 冲突） | 与 C2R 4 文件冲突及双轨配置漂移；`RunCoordinator` 仍保留生产 `memory_fallback` 脑裂 |
| **Docker Reliability (C2/C2R)** | `feature/phase35-docker-remediation` | 0 | 2 | `HEALTH_REQUIRE_REDIS=false` 逻辑错误失效；`celery-beat` 探针 `/proc` 自匹配假健康；蓝图残留 `--forwarded-allow-ips '*'` |
| **PG16 Reliability (C3)** | `feature/phase35-pg16-reliability` | 0 | 4 | `pg16_restore_verify.sh` 静默吞错、多实例选错 globals、恢复后零库内校验；CLI 暴露明文密码与运行态注入 owner 凭据；备份明文无加密 |
| **Shared SDK** | `shared/iam_sdk` | 0 | 0（2 Medium） | 未知 `kid` 无节流回源放大；`_authz_cache` 无界增长；Redis 故障 fail-open |
| **CI/CD** | `.github/workflows/ci-*.yml` | 0 | 1（含 T-03） | 5 个工作流均遗漏 `pull_request.paths` 自身路径、缺 `permissions:`、Action 未锁 SHA；M3/M4 CI 过宽 `GRANT DELETE` |

---

## 三、五大跨模块共性系统性缺陷

1. **SSRF DNS 解析校验全线缺失**：M4、M3、ReconcileX 均仅校验字面 IP 与 `.internal`，未调用 `socket.getaddrinfo`，同网段 Docker 服务名（如 `eaop-iam-api:8090`）与内网解析域名均可穿透。
2. **代理 IP 信任配置全集团失配**：ReconcileX（含 C2R）用 `$proxy_add_x_forwarded_for` + `--forwarded-allow-ips '*'` 导致任意伪造 IP 绕过限流；IAM 仅传 `--proxy-headers` 未配信任网段导致来源 IP 失真。
3. **跨租户令牌吊销、无界缓存与 `localStorage` 暴露**：IAM 全局登出/改密漏吊销跨租户 Refresh Session；三套前端全用 `localStorage` 存长效令牌且缺 CSP；IAM/M3/M4/SDK 多处进程内缓存无上限。
4. **Redis 故障静默降级为进程内字典**：IAM、M3、M4（含 C1）在 Redis 故障时静默回退本地内存，多副本下引发锁脑裂、Fencing 碰撞、限流失效与吊销失效。
5. **假阳性测试与分支双轨漂移**：M3 PG16 RLS 测试缺 savepoint 假阳性、ReconcileX CI 100% 跳过 PG16、IAM CLI 单测用 SQLite 掩盖 RLS、C3 4 份门禁仅验静态 JSON；C1 与 C2R 存在 4 文件必然冲突与双轨配置。

---

## 四、Medium / Low 缺陷汇总（归档备查）

- **IAM**：Redis 同步阻塞 + 60s 熔断降级（IAM-05）；`replace_role_permissions` 缺存量跨角色 SoD 校验（IAM-06）；SDK 未知 `kid` 放大与 `_authz_cache` 无界（IAM-07）；内部 AuthZ 未限 `caller_app` 且缺 `--forwarded-allow-ips`（IAM-09）；`sync_reconcilex.py` 命令行明文 DSN（IAM-CLI-03）；`init_platform.py` 跨租户邮箱静默提权超管（IAM-CLI-04）；`iam-admin/LoginView.vue` `redirect` 缺校验（IAM-UI-02）与单会话下线缺确认（IAM-UI-03）。
- **ReconcileX**：JSON 导入经 `float64` 破坏 `NUMERIC(18,4)`（RX-05）；HTTP 连接器非流式 OOM + DNS Rebinding（RX-06）；CORS 硬编码 `localhost` 与 `check_redis_health()` 连接池泄漏（RX-07）；4 个 Beat 多租户循环缺单租户异常隔离（RX2-04）；AI 缺 Prompt Injection 边界、低置信度降级绕过 L2、`ai_tasks.py` 重试漏 `httpx.HTTPError`（RX2-05）；前端写接口缺有效 `Idempotency-Key`（RX2-06）。
- **M4 / M3**：M4 缺 SSE 流式且同步长持 DB Session（M4-06）、任意非空角色默认赋 `ai:agent:run`（M4-07）、多步跨币种混加成本（M4-08）；M3 SSE 取消清理缺 `asyncio.shield`（MGW-07）、365 天全表分析易 OOM（MGW-08）、`chunked` 绕过请求体限制与 `/metrics` 无鉴权（MGW-09）、熔断器仅进程内生效（MGW-10）。
- **Console / Stage B / 运维脚本**：`EChartBox.vue` 卸载泄漏 `ResizeObserver` 与 `setOption` 丢帧（Stage B F-07/08）；`aiGateway.ts` SSE 原生 `fetch` 绕过 401 刷新（CON F-05）；Nginx `add_header` 覆盖与 `/internal` 尾斜杠绕过（CON F-04/C2R F-07）；`reset_connection()` 无引用比对误杀新池（C1/C2R F-06）；`rollback_c2_remediation.sh` `IMAGE_VAR` 未白名单校验及旧版 `rollback_phase3.sh` 冗余缺陷（C2R F-08）；`pg16_backup.sh` 先 `chmod` 后 `stat` 审计失效、失败目录永不回收、路径未解符号链接（C3 F-06）；PITR `archive_command` 缺 `fsync`（C3 F-05）。

---

## 五、后续行动指引

请结合《QSR 整改架构与实施计划》（`docs/architecture/EAOP-QUALITY-SECURITY-REMEDIATION-PLAN.md`）审阅 P0/P1 修复设计、并行窗口方案及发布路线，经人工审批后方可进入实际修复阶段。
