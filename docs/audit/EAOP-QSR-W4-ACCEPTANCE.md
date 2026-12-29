# EAOP QSR-W4 验收测试报告（Model Gateway M3 + Agent Engine M4）

- **工作包**：EAOP QSR-W4（M3 Model Gateway + M4 Agent Engine）
- **验证分支**：`fix/qsr-w4-ai-m3-m4`（代码验证点：`d0972f7` / `515163a`）
- **基线提交**：`origin/integration/qsr-phase35@196cc6e`
- **验收日期**：2026-12-29
- **综合结论**：**PASS（本地单测、Alembic 往返迁移、远端 GitHub Actions 三套 Workflow 含实时 PG16 + Redis 7 + Docker 非 root 构建全部 100% 绿灯）**

---

## 1. 本地验证汇总（隔离 venv `Python 3.11.9`）

| 验证项 | 命令与目录 | 结果 | 关键覆盖点 |
| :--- | :--- | :---: | :--- |
| **M3 Model Gateway 全量单测与安全回归** | `ai/model-gateway`: `pytest -q` | **43 passed, 4 skipped, 0 failed** | 包含新增 `test_w4_security_regressions.py`（7 项 `MGW-01..08` / `T-06` 回归）；4 项 skipped 均为实时 PG16/Redis7 专属用例（在远端 CI 以 Fail-Closed 模式实跑） |
| **M4 Agent Engine 全量单测与安全回归** | `ai/agent-engine`: `pytest -q` | **31 passed, 2 skipped, 0 failed** | 包含新增 `test_w4_security_regressions.py`（7 项 `M4-01/02/04/05/07/08` / `T-05` 回归）；2 项 skipped 均为实时 PG16/Redis7 专属用例 |
| **M3 Alembic 0001 迁移往返** | `alembic upgrade head -> downgrade base -> upgrade head` | **PASS（exit 0）** | 零 DDL 破坏，PG16 FORCE RLS 与 Append-Only 触发器保持完整 |
| **M4 Alembic 0002 迁移往返** | `alembic upgrade head -> downgrade base -> upgrade head` | **PASS（exit 0）** | 与 M3 共享 `eaop_ai` 零冲突 |

---

## 2. 远端 GitHub Actions 实时 PG16 + Redis 7 + Docker 构建验收证据

全部 3 套必需 Workflow 在 `fix/qsr-w4-ai-m3-m4` 上均 100% 绿灯，且以 `EAOP_REQUIRE_LIVE_PG16=1` Fail-Closed 强校验执行：

| Workflow | Run ID | Commit | Job 明细 | 结论 |
| :--- | :---: | :---: | :--- | :---: |
| **`CI - EAOP Model Gateway (M3)`** | `52437948568` | `515163a` | 1. `Model Gateway 16-Category Unit & Security Suite (L2/L3)` — **success**<br>2. `Model Gateway Live PG16 FORCE RLS, Negative Control & Redis 7 (L4/L5, Fail-Closed)` — **success**（含 `T-01` 负向对照、`MGW-01` 实时 PG16 5 并发慢请求无行锁阻塞、`MGW-03` 实时 Redis 7 两阶段原子 Lua）<br>3. `EAOP Console TypeScript, Vitest & Build` — **success** | **SUCCESS** |
| **`CI - EAOP Agent Engine (M4)`** | `52436672290` | `d0972f7` | 1. `Agent Engine 21-Category Unit, Security & Recovery Suite (L2/L3)` — **success**<br>2. `Agent Engine Live PG16 FORCE RLS, Append-Only & Coexistence (L4/L5, Fail-Closed)` — **success**（含 M3+M4 共存、PG16 FORCE RLS、Redis 7 Lua 租约）<br>3. `EAOP Console TypeScript, Vitest & Production Build` — **success** | **SUCCESS** |
| **`CI - EAOP M3/M4/Console Deployment Readiness`** | `52437948733` | `515163a` | 1. `Full M3 + M4 Regression on Live PG16 & Redis 7` — **success**<br>2. `Docker Build (M3 + M4 + Console), Non-Root & Nginx Proxy/403 Verification` — **success**（验证 `Dockerfile` 打包 `/shared/platform_core` 与非 root 启动）<br>3. `EAOP Console TypeScript, Vitest & Vite Build` — **success** | **SUCCESS** |

---

## 3. 关键安全与可靠性验收点核查

1. **`MGW-01` 实时 PG16 5 并发慢请求无行锁阻塞实测**：
   - 在 `ai/model-gateway/tests/test_iam_security_rls.py::test_live_pg16_five_concurrent_slow_invocations_no_row_lock_blocking` 中，使用真实 PG16 最小连接池（`pool_size=2, max_overflow=0`）并发发起 5 个耗时 0.4s 的模拟 LLM 调用。
   - 若外部 HTTP 期间持有连接或 `ai_provider_api_keys` 行锁，总耗时必 `>= 1.2s`（行锁串行时 `>= 2.0s`）；实测在实时 PG16 上 `< 1.1s` 全量并行完成并通过，证明外部 HTTP 期间零 DB 事务/行锁/连接池占用。
2. **`M4-01` 四组多工具混合场景与执行器纵深防御**：
   - `[低危, 未授权]`、`[低危, 禁用]` 整批阻断且零工具执行；`[低危, 高危]` 审批前零执行、审批后全执行；`[高危A, 高危B]` 生成双审批单且需全批通过才续跑；直接调用 `execute_authorized_tool` 传缺单/越权/篡改参数哈希全部抛出 `ForbiddenError`。
3. **`M4-02` / `MGW-02` 共享 `eaop_platform_core.ssrf` DNS 与 302 防护**：
   - DNS 解析到 `127.0.0.1`、`10.0.0.42`、`::ffff:127.0.0.1`、`::ffff:169.254.169.254` 全部阻断；HTTP 302 重定向阻断；非白名单 `INTERNAL_REST` 目标零 RS256 Bearer JWT 泄露。
4. **`M4-04` HITL 防提权与禁无单 `/resume`**：
   - 含 `PENDING` 审批的 `WAITING` Run 手动 `/resume` 返 409；跨租户审批返 404；管理员审批低权用户发起的 Run 后 `auto_resume` 严格按发起人权限交集执行，不继承管理员权限。
5. **`MGW-03` 实时 Redis 7 两阶段原子 Lua & `M4-05` Fail-Closed 503**：
   - 实时 Redis 7 验证多作用域限流在后段拒绝时前段零污染；M4 配置 `REDIS_URL` 且 Redis 故障时返回 503 `UPSTREAM_UNAVAILABLE`，杜绝 `memory_fallback` 脑裂。
6. **无付费商业模型调用承诺**：
   - 全部本地与 CI 测试严格使用 `mock` / 本地 `httpx.MockTransport` stub，零调用任何商业付费 LLM API。
