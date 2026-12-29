# EAOP 历史验收报告可信度治理与纠正记录（QSR-05）

> **编制日期**：2026-12-29｜**治理原则**：**严格保留所有历史验收文档与原始证据，绝不删除或篡改**；通过本独立纠正文档对已发现的 7 处实质偏差建档降级，并明确重新验收门槛。

---

## 一、集团统一验收证据 8 级分级体系

此后所有 EAOP 阶段验收必须在结论栏显式标注所达到的最高证据层级，**严禁将低层级证据冒充高层级 PASS**：

| 级别 | 证据类型 | 可证明范围 | 不可证明范围 |
|---:|---|---|---|
| **L1** | 静态代码审查 | 逻辑结构、安全反模式、配置文本 | 运行时并发、真实数据库/网络行为 |
| **L2** | Mock 单元测试 | 纯函数逻辑、分支覆盖 | PG16 RLS、Redis Lua 原子性、容器探针 |
| **L3** | SQLite 测试 | 基本 ORM/Schema/路由逻辑 | PG16 `FORCE RLS`、行锁、触发器、COPY |
| **L4** | 真实 PostgreSQL 16 集成测试 | 非特权角色 RLS、行锁、事务、迁移权限 | Redis 故障转移、容器运维 |
| **L5** | 真实 Redis 7 集成测试 | Lua 原子脚本、ACL、断连重连、并发租约 | 多容器编排、Nginx 路由 |
| **L6** | Docker 隔离环境实测 | 镜像启动、健康探针、零凭据暴露、备份恢复 | 前端真实交互与现网负载 |
| **L7** | 真实浏览器 E2E | 前端认证、路由守卫、SSE、UI 元数据保真 | CentOS 宿主机内核与网络策略 |
| **L8** | CentOS 现网验证 | 维护窗口发布、回滚、真实网络与磁盘 | — |

---

## 二、Phase 3.5 历史验收报告 7 处实质偏差纠正台账

| 序号 | 历史报告与位置 | 原始宣称 | 代码实际状态 | 原宣称层级 → 实际有效层级 | 纠正状态与重新验收要求 |
|---|---|---|---|---|---|
| **COR-01** | `docs/audit/EAOP-PHASE35-C1-REDIS-ACCEPTANCE.md:L10,L60,L88`（C1 分支） | 并发防重复执行全部 PASS（12 并发 `winners=1`） | `coordinator.py:224-278` 与 `rate_limiter.py:177-206` 在 Redis 故障/鉴权拒绝时静默降级 `memory_fallback`，多副本脑裂；C1 `main.py` 仅按 DB 判 `ready` | L5 并发 PASS → **条件性 L5（仅 Redis 正常时有效）** | **降级为 PARTIAL_PASS**；需新增生产 fail-closed 开关并通过「Redis 断连/ACL 拒绝 → 明确返 503、零脑裂」L5 实测后重验。 |
| **COR-02** | `docs/audit/EAOP-C2-REMEDIATION-ACCEPTANCE.md:L16,L47-48`（C2R 分支） | C2R-02 `/health/ready` 10 场景单测全 PASS | `health.py:L84/L99` 在 `HEALTH_REQUIRE_REDIS=false` 时仍判 `status != "error"` 致降级开关失效，单测零引用该变量 | L2 完整 PASS → **L2 不完整覆盖** | **降级为 PARTIAL_PASS**；修复逻辑并补齐 `HEALTH_REQUIRE_REDIS=false` + Redis 故障返 200 的 L2/L5 实测。 |
| **COR-03** | `docs/audit/EAOP-C2-REMEDIATION-ACCEPTANCE.md:L17,L62`（C2R 分支） | C2R-03 16 容器差异化 `HEALTHCHECK` 蓝图 PASS | `docker-compose.reconcilex.c2r.yml:L312` 的 `celery-beat` 探针 `/proc` 匹配自身命令行，进程崩溃仍永久 `healthy` | L6 蓝图 PASS → **L1 静态失效（假阳性）** | **降级为 FAIL**；修复探针排除自身/父 PID 并完成「kill beat 进程 → 容器转 unhealthy」L6 实测。 |
| **COR-04** | `docs/audit/EAOP-C2-REMEDIATION-ACCEPTANCE.md:L17,L20,L62`（C2R 分支） | C2R 蓝图安全加固、零越权暴露 | `docker-compose.reconcilex.c2r.yml:L97` 仍保留 `--forwarded-allow-ips '*'` 允许伪造 `X-Forwarded-For` | L6 安全加固 PASS → **存在 High 级残留** | **降级为 PARTIAL_PASS**；收紧为受控内网 CIDR 并在 L6 验证伪造 XFF 无法绕过登录限流。 |
| **COR-05** | `EAOP-PHASE35-C3-04-RESTORE-ACCEPTANCE.md:L16`、`C3-HANDOFF.md:L19,L95`（C3 分支） | `pg16_restore_verify.sh` 逻辑恢复全流程实测 PASS，可作生产前置校验 | `ON_ERROR_STOP=0 >/dev/null 2>&1` 静默吞错；多实例 `sort \| head -n 1` 选错 `globals_*.sql`；`pg_restore` 后零库内 SQL 校验（8 项门禁不在交付脚本内） | L6 生产就绪 PASS → **L6 仅演练外置脚本通过，交付脚本不合格** | **降级为 FAIL**；修复脚本吞错/globals 匹配并内置表数/RLS/无效索引/Alembic 断言，以真实双实例备份目录完成 L6 重验。 |
| **COR-06** | `EAOP-PHASE35-C3-FINAL-ACCEPTANCE.md:L16,L110`、`C3-HANDOFF.md:L18,L95`（C3 分支） | `pg16_backup.sh` 支持 Pre-Wave 生产备份归档 | 备份 `.dump`/`globals_*.sql` 全明文无静态加密；`manifest.json` 未联动 MultiFernet 密钥托管元数据；先 `chmod` 后 `stat` 审计失效 | L6 生产归档 PASS → **L6 明文原型（未达生产合规）** | **降级为 PARTIAL_PASS**；补齐 `age`/`gpg` 加密流水线、密钥托管元数据与权限先检后建，完成 L6 重验。 |
| **COR-07** | `EAOP-PHASE35-C3-07-M3-M4-REGRESSION-ACCEPTANCE.md:L16,L21`、`C3-FINAL-ACCEPTANCE.md:L36,L77` | C3-07 回归栈最小权限 `eaop_ai_app`、零密钥泄漏且对齐 C2R | `docker-compose.c3-m3-m4-regression.yml` 命令行明文传 `--requirepass`/`redis-cli -a`，且运行态 API 注入 `eaop_ai_owner` 凭据 | L6 零暴露/最小权限 PASS → **与宣称直接矛盾** | **降级为 FAIL**；移除运行态 `MIGRATION_DATABASE_URL`、改用 C2R Unix Socket 无参探针，通过 `docker inspect` + `ps` 零明文审计重验。 |

---

## 三、历史 M3/ReconcileX Phase 3 验收补充说明

- **M3 Model Gateway Phase 3**：`test_iam_security_rls.py` 存在 `T-01` 假阳性，原“PG16 FORCE RLS 实测通过”宣称降级为 **待重验（PENDING_REVERIFY）**，须修复 SAVEPOINT 并覆盖 8 表后重新签发 L4 证据。
- **ReconcileX Phase 2.5/3**：CI 实际仅跑 L3（SQLite），L4（PG16 RLS）为离线手动验证；须接入 CI L4/L5 自动化后方可视为持续有效。

---

## 四、重新验收闭环流程

1. 所有 `FAIL` / `PARTIAL_PASS` 项在 QSR 对应整改分支修复后，须在统一集成分支按 L4/L5/L6 级别生成**新的带时间戳与提交 SHA 的实测证据**。
2. 新验收报告须引用本纠正文档编号（`COR-01` ~ `COR-07`）逐项核销，禁止直接修改历史文件覆盖旧结论。
