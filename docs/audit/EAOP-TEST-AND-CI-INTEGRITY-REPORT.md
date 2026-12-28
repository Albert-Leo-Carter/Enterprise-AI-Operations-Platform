# EAOP 测试套件与 CI/CD 真实性治理报告（QSR-04E）

> **编制日期**：2026-12-29｜**治理目标**：消除 SQLite/Mock 掩盖 PG16/Redis 缺陷的假阳性现象，在集团全部 CI 流水线建立 Fail-Closed 安全测试门禁。

---

## 一、全集团 Test-vs-Prod 诚实度矩阵

| 集团模块 | 当前单测底座 | CI 实时 PG16 / Redis7 状态 | 掩盖的真实生产缺陷 | 关键缺失安全回归 |
|---|---|---|---|---|
| **IAM** (`platform/iam`) | SQLite + 内存状态 | 有，但仅裸 SQL 测 2/11 张表；Redis 仅测 `setex/exists` 未调 `redis_store` | `sync_reconcilex.py` 漏设 RLS（`IAM-CLI-01`）；API 层 RLS 漏设；真实 Redis 吊销失效 | 跨租户 `/auth/refresh`；`iam_refresh_sessions` PG16 RLS；`sync_reconcilex` PG16 非特权实测 |
| **ReconcileX** (`apps/reconcilex`) | SQLite + `CELERY_TASK_ALWAYS_EAGER=true` | **无（CI 100% 静默 skip）** | `pg_advisory_xact_lock`、COPY FORCE RLS、append-only、看门狗误杀、Celery 重投递竞态 | IAM RS256 调 `/auth/me`；PG16 并发锁；Celery 心跳与锁防重入 |
| **Model Gateway** (`ai/model-gateway`) | SQLite `:memory:` + FakeRedis | 有，但 **RLS 测试假阳性（`T-01`）** + CI 过宽 `GRANT DELETE` | 7/8 张表 RLS、append-only 触发器、密钥行锁并发阻塞（`MGW-01`） | 8 表 PG16 RLS + 负向对照；`/rerank` & `/embeddings` 配额；Failover 异币种预算；5 并发慢请求行锁测试 |
| **Agent Engine** (`ai/agent-engine`) | SQLite + MockGateway + FakeRedis | 有（唯一正确用 savepoint 测 RLS），但 CI 过宽 `GRANT DELETE` | API 层 PG16 RLS；多工具并行调用 | 多工具混合门控（`M4-01`）；SSRF DNS/302；HITL 跨租户/低权防提权 |
| **EAOP Console / IAM Admin / ReconcileX FE** | Vitest + Mock Axios/Fetch | 无后端联调；`ci-iam`/`ci-reconcilex` 前端仅 build 无单测 | `UsersView` 剥离绑定元数据（`IAM-UI-01`）；跨标签页刷新竞态；`EChartBox` 卸载竞态 | `UsersView` 载荷完整回传；`//evil.com` 重定向拒绝；SSE 401 重试与卸载 `abort` |
| **Phase 3.5 C3 PG16** | Mock `docker`/`stat`/`psql` + 静态 JSON | 未接入主 CI | `pg16_restore_verify.sh` 吞错/错选 globals/零库内校验；`pg16_backup.sh` 先 chmod 后 stat | 真实 `postgres:16-bookworm` 容器端到端 backup → restore → SQL 断言 |

---

## 二、典型假阳性与 CI 失真缺陷根因剖析

1. **`T-01`（Critical）PG16 RLS 假阳性**：`ai/model-gateway/tests/test_iam_security_rls.py:276-308` 在同一 `engine.begin()` 中 `INSERT` 后触发 `UPDATE` 报错但未使用 `begin_nested()`，PG16 事务中止并回滚 `INSERT`，使后续跨租户查询恒返回 0 行。
2. **`T-02`（High）ReconcileX CI 静默跳过**：`.github/workflows/ci-reconcilex.yml` 无 `services: postgres/redis`，`test_pg16_live_rls.py` 的 `skipif(not PG_APP_URL)` 静默跳过全部 PG16/Redis 集成测试，CI 依然绿灯。
3. **`T-03`（High）CI 过宽授权掩盖迁移权限缺陷**：`ci-model-gateway.yml:88` 与 `ci-agent-engine.yml:90` 手工执行 `GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES` 给 `eaop_ai_app`，掩盖 Alembic 迁移漏授最小权限及审计表误授 `DELETE` 风险。
4. **`CI-01`（High）工作流供应链与 PR 门禁绕过**：全部 5 个主工作流 `on.pull_request.paths` 均漏掉 `.github/workflows/ci-*.yml` 自身，未声明 `permissions: { contents: read }`，未锁定 Action 40 位 SHA，且 4 个工作流缺 `timeout-minutes`。
5. **`C3 F-09`（Medium）静态证据自检冒充自动化门禁**：C3 4 份 `*_gates.py` 仅校验已提交的静态 `docs/audit/evidence/*.json` 和 Markdown 文档关键字，未来破坏脚本或迁移不会触发告警。

---

## 三、集团统一 Fail-Closed 测试与 CI 治理标准

### 3.1 四条不可违背的红线
1. **禁止 SQLite 证明 PG16 能力**：凡涉及 `FORCE RLS`、Append-Only 触发器、`FOR UPDATE` 行锁、`pg_advisory_xact_lock`、`COPY FROM STDIN`、部分唯一索引的测试，**必须**在真实 `postgres:16-bookworm` 非特权角色（`NOBYPASSRLS`）下通过。
2. **禁止集成测试 Job 静默跳过**：在声明了 `services: postgres/redis` 的 CI Job 中，必须设置环境变量 `EAOP_REQUIRE_LIVE_PG16=1` / `EAOP_REQUIRE_LIVE_REDIS7=1`，当连接串缺失或不可达时直接 `pytest.fail()`（Fail-Closed），严禁 `pytest.skip()`。
3. **RLS 测试必须包含“正向可见 + 负向隔离 + 破坏对照”**：每张核心表须在独立事务中验证（a）源租户 `SELECT count == 1`、（b）他租户 `SELECT count == 0`、（c）`UPDATE`/`DELETE` 审计表在 `begin_nested()` 内报错且不影响主事务提交、（d）通过负向对照（如无 GUC 上下文或超管验证记录物理存在）证明数据确实已落库。
4. **最小权限迁移化**：撤销 CI 中手工 `GRANT DELETE ON ALL TABLES`，所有表级权限收敛至 Alembic 迁移或标准初始化 SQL，并在 CI 中断言 `information_schema.table_privileges` 不含审计表 `DELETE`/`UPDATE`。

### 3.2 全部 GitHub Actions 工作流统一加固清单
| 工作流 | 必改项 |
|---|---|
| 全部 5 个主 CI + `ci-deploy-readiness.yml` | ① 顶层加 `permissions: { contents: read }`；② `pull_request.paths` 加入工作流自身路径；③ 所有 `uses:` 锁定 40 位 commit SHA；④ 所有 job 补 `timeout-minutes`（默认 15-20）。 |
| `ci-reconcilex.yml` | 新增 `pg16-redis7-live` job（`postgres:16-bookworm` + `redis:7-alpine`），Fail-Closed 运行 `test_pg16_live_rls.py`；前端 job 补 Vitest 单测与安全审计。 |
| `ci-model-gateway.yml` | 修复 `T-01` 并覆盖 8 表 RLS + 5 并发密钥行锁测试 + `/rerank`/Failover 回归；移除手工 `GRANT DELETE`。 |
| `ci-agent-engine.yml` | 增 PG16 端到端多工具门控、HITL 防提权与 `after_begin` 回归；移除手工 `GRANT DELETE`。 |
| `ci-iam.yml` | PG16 Job 补齐 `iam_refresh_sessions` RLS、真实 `redis_store` 吊销与 `sync_reconcilex.py` 非特权实测；`iam-admin` job 补 Vitest 单测。 |
| `ci-eaop-console.yml` | 增加 `docker build` + `nginx -t` 校验与 `npm audit --audit-level=high`。 |
| 新增 `ci-pg16-dr-scripts.yml`（C3 合入时） | 使用真实 `postgres:16-bookworm` 容器跑端到端 `pg16_backup.sh` → `pg16_restore_verify.sh` → 库内完整性断言，取代纯静态 JSON 自检。 |
