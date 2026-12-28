# EAOP 整改统一集成、发布与回滚预案（QSR-08）

> **编制日期**：2026-12-29｜**适用范围**：EAOP 全集团 QSR 整改落地、`develop`/`main` 受控合并、CentOS 生产维护窗口分波次发布及回滚，以及 C4 / M5 准入评估。  
> **安全红线**：本预案仅为发布规划；未经人工明确审批，**不得执行任何 `develop`/`main` 合并、生产容器重启、数据库变更或现网写入**。

---

## 一、十阶段统一整改与发布路线

```mermaid
flowchart LR
  S1["S1 缺陷复核<br/>与基线锁定"] --> S2["S2 P0 Critical<br/>专项修复"]
  S2 --> S3["S3 分模块<br/>High 缺陷修复"]
  S3 --> S4["S4 独立集成分支<br/>纳入 B/C1/C2R/C3/QSR"]
  S4 --> S5["S5 全量真实环境<br/>集成回归 L4-L7"]
  S5 --> S6["S6 独立代码复审<br/>与 COR-01~07 核销"]
  S6 --> S7["S7 人工授权<br/>合并 develop"]
  S7 --> S8["S8 人工授权<br/>合并 main"]
  S8 --> S9["S9 审批 CentOS 窗口<br/>分波次部署"]
  S9 --> S10["S10 评估 C4 / M5<br/>后续建设准入"]
```

### 各阶段执行细则与技术依赖说明
| 阶段 | 核心动作 | 准出硬门禁 |
|---|---|---|
| **第一阶段：基线锁定** | 归档本批 8 份 QSR 报告；基于 `develop@fb57606` 创建 `integration/qsr-phase35`；保留全部历史分支不覆盖。 | 人工审批 QSR 计划；Windows `E:\` 可用 `>= 15GB`。 |
| **第二阶段：P0 Critical 修复** | 优先交付 W1（`T-01` + `eaop_platform_core`）、`M4-01`、`MGW-01`、`IAM-CLI-01`；同步纳入 `develop` 已有 `M4-03`/`MGW-05` 修复。 | 4 项 Critical 全部通过 L4（真实 PG16）实测并关闭。 |
| **第三阶段：分模块 High 修复** | 按 Batch 1（W1/W2/W3）→ Batch 2（W4/W5）并行修复 34 项 High 缺陷。 | 各模块分支单测 + L4/L5/L6 回归全绿，零 `skip`。 |
| **第四阶段：独立集成分支收敛** | 在 `integration/qsr-phase35` 按严格顺序集成：**`develop` → Stage B → C1 → C2R rebase（解 `INT-01`）→ C3 → W1~W5**。 | 零文本冲突、零双轨冗余配置（清理旧 `rollback_phase3.sh` 等）。 |
| **第五阶段：全量真实集成回归** | 在隔离环境执行真实 PG16（非特权）、Redis 7、16 容器 Docker 栈、真实浏览器 E2E（Console + IAM Admin + ReconcileX）。 | L4/L5/L6/L7 全通过；`docker inspect`/`ps` 零明文凭据。 |
| **第六阶段：独立代码复审与核销** | 对照 `EAOP-SECURITY-DEFECT-REGISTER.md`（40 项）与 `EAOP-ACCEPTANCE-EVIDENCE-CORRECTION.md`（7 项 COR）逐项独立复审并签发新证据。 | 38 项净待修 + 2 项已修全部验证关闭；7 项 COR 全部核销。 |
| **第七阶段：合并 `develop`** | **需人工书面授权**；以 `--no-ff` 合并 `integration/qsr-phase35` → `develop` 并触发全部 CI。 | GitHub Actions 6 条工作流全绿（含 live PG16/Redis7）。 |
| **第八阶段：合并 `main`** | **需人工书面授权**；从验证通过的 `develop` 合并至 `main`，打正式版本 Tag（如 `v3.5.0-qsr`）。 | `main` 全量 CI 绿灯，镜像构建通过。 |
| **第九阶段：CentOS 分波次部署** | **需单独审批维护窗口**；按下方第二节四波次受控发布。 | 每波次健康探针 + 冒烟全通过才进入下一波次。 |
| **第十阶段：C4 / M5 准入评估** | 稳定观察 48~72 小时后，评审 C4（监控/可观测）与 M5 准入条件。 | 见第四节准入清单。 |

> **顺序调整说明**：技术上要求 **W1（`shared/platform_core` 与 `T-01`）与 C1/C2R 契约统一** 在第三阶段启动前落地，原因是 `M4-02`/`MGW-02`/`RX-02` 共用统一 SSRF、`M4-05`/`MGW-03` 依赖 C1+C2R 合并后的 `coordinator.py`/`rate_limiter.py`，提前锁定公共契约可彻底消除返工与二次合并冲突。

---

## 二、CentOS 生产维护窗口分波次部署与回滚方案

### 2.1 部署前强制前置门禁（Pre-Flight）
1. 核查 CentOS 宿主机磁盘剩余空间 `>= 25%`（且备份盘可用空间 `>= 3 倍` 当前三库总大小）。
2. 执行修复后的 `pg16_backup.sh` 完成全量加密备份，并**在隔离容器跑通修复后的 `pg16_restore_verify.sh`**（含库内表数/RLS/无效索引断言），记录备份 SHA256 与 MultiFernet `GATEWAY_ENCRYPTION_KEY_ID` 托管核对结果。
3. 严禁触碰 `E:\ReconcileX` 原始备份；严禁执行 `docker system prune` 清理现网镜像与数据卷。

### 2.2 四波次发布序列
| 波次 | 变更对象 | 关键操作 | 波次验证门禁 | 快速回滚动作 |
|---|---|---|---|---|
| **Wave 0** | 备份与基线快照 | 执行三库加密备份 + 隔离恢复验真；记录现网 16 容器当前镜像 Digest。 | `RESTORE_VERIFIED` + 密钥托管核对通过 | 无现网变更 |
| **Wave 1** | 基础设施层（PG16 迁移 + Redis 统一配置） | 以独立一次性迁移 Job 执行 IAM `token_version` 等增量迁移（**非运行态容器**）；滚动应用单一权威 Redis ACL/Unix Socket 探针配置。 | 迁移幂等完成；Redis ACL + 无参探针 `healthy` | 迁移遵循向后兼容加列原则；Redis 回切旧配置卷 |
| **Wave 2** | 控制面（IAM + IAM Admin） | 滚动更新 `eaop-iam-api` 与 `eaop-iam-admin`（保持旧版镜像标签不删）。 | `/health/ready` 200；跨租户刷新吊销、登录、角色编辑元数据保真冒烟通过 | 使用白名单校验后的 `rollback_c2_remediation.sh` 切回原 Digest |
| **Wave 3** | AI 平台（M3 Model Gateway + M4 Agent Engine） | 滚动更新 M3、M4 容器，启用 `HEALTH_REQUIRE_REDIS` 与 `COORDINATOR_FAIL_CLOSED_ON_REDIS_ERROR`。 | `/health/ready` 200；并发推理无行锁阻塞；多工具门控阻断冒烟通过 | 切回原 Digest + 保留原数据卷 |
| **Wave 4** | 业务与门户（ReconcileX + Celery + EAOP Console） | 滚动更新 ReconcileX API/Worker/Beat（逐个等待 `healthy`）与 Console Nginx（含新 `/internal` 正则封禁与 CSP）。 | `celery-beat` 真实进程探针 `healthy`；`/auth/me`、XFF 限流、Console `/agent-api/` 路由全绿 | 按服务切回原 Digest；Nginx 回切旧配置并 `nginx -s reload` |

### 2.3 立即触发回滚的熔断条件
- 任一核心服务 `/health/ready` 连续 3 次返回 503 超过 90 秒。
- PG16 连接池持续饱和或出现 `FORCE RLS` 误拦截合法租户请求。
- IAM 登录/刷新错误率 `> 1%` 或 ReconcileX `/auth/me` 权限异常。
- `docker inspect` / `ps` 审计发现任何新增明文凭据暴露。

---

## 三、生产环境风险清单与待人工审批事项

### 3.1 核心生产风险
1. **IAM `Refresh Token` 迁移至 `HttpOnly` Cookie（`CON-02`）**：涉及 IAM 与三套前端联调，发布波次须保证向后兼容过渡期（先双模支持再切 Cookie），避免现网已登录用户瞬间大面积掉线。
2. **Redis 生产开启 `FAIL_CLOSED`（`M4-05`/`COR-01`）**：Redis 故障时将由“静默脑裂”变为“明确 503 拒绝派发”，需提前确认 Redis 持久化与健康告警已就绪。
3. **备份静态加密与 MultiFernet 密钥托管（`C3-04`）**：加密公钥/私钥与 MultiFernet 历史主密钥须离线双人托管，防止密钥丢失导致备份不可恢复。

### 3.2 待人工审批事项（进入执行前必须签字确认）
1. **审批 1（QSR 启动授权）**：批准按 `EAOP-QUALITY-SECURITY-REMEDIATION-PLAN.md` 启动 QSR 实际代码修复（W1~W5）。
2. **审批 2（集成分支授权）**：批准基于 `develop@fb57606` 创建 `integration/qsr-phase35` 及最多 1~2 个临时 Worktree（复用现有 Worktree 为主）。
3. **审批 3（Cookie 迁移节奏）**：确认 `CON-02`（`localStorage` → `HttpOnly` Cookie + CSP）是纳入本次 QSR 同步上线，还是在 P1 阶段采用“双模过渡”分两步切换。
4. **审批 4（归档提交授权）**：确认是否将当前审查 Worktree 中已生成的 8 份 `docs/` 报告提交至独立文档分支（当前严格未提交、未推送）。

---

## 四、C4 与 M5 后续建设准入条件（第十阶段门禁）

仅当以下 5 项条件**全部满足**时，方可批准启动 C4 或 M5 新功能开发：
1. 缺陷台账 40 项中 4 Critical + 36 High 全部关闭（含 2 项已修项的合并后实测验真）。
2. 7 项历史验收偏差（`COR-01` ~ `COR-07`）全部签发 L4/L5/L6 新实测证据核销。
3. `develop` 与 `main` 均已合入 QSR + Phase 3.5 全部成果，6 条 CI 工作流连续绿灯且零静默跳过。
4. CentOS 四波次发布完成并稳定运行 `>= 48 小时`，无 P0/P1 告警。
5. 统一公共安全包 `shared/platform_core` 已就位，后续 C4/M5 模块强制复用。
