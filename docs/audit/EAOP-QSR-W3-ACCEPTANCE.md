# EAOP QSR-W3 工程与安全验收报告

- **工作包**：EAOP QSR-W3 — ReconcileX 业务安全、并发与后台任务专项整改
- **验收分支**：`fix/qsr-w3-reconcilex`（基线 `integration/qsr-phase35@69a120b`）
- **验收日期**：2026-12-29
- **总体结论**：**PASS（隔离测试环境全链路通过，等待集团总控集成复审；生产部署与付费商业大模型上游保持 NOT TESTED）**

---

## 1. 分层验证总览（严格区分实测态与未测态）

| 验证层级 | 验证项目 | 执行环境 | 结果 | 关键证据与数量 |
| :--- | :--- | :--- | :--- | :--- |
| **L1 静态与构建** | 前端 TypeScript 类型检查 + Vite 生产构建 | 本地 Windows Node/Vite | **PASS** | `vue-tsc --noEmit && vite build` 退出码 `0`（170 modules, 2.55s） |
| **L1 静态与配置** | Nginx 反向代理语法验证 (`nginx -t`) | VM 隔离容器 `nginx:1.27-alpine` | **PASS** | `syntax is ok` / `test is successful`，确认 `$remote_addr` 生效 |
| **L1 静态与配置** | Docker Compose 配置校验 (`compose config -q`) | VM Docker Compose v2 | **PASS** | `COMPOSE_CONFIG_OK`，渲染 `--forwarded-allow-ips "172.16.0.0/12,10.0.0.0/8,127.0.0.1"` |
| **L2/L3 单元与集成** | 后端全量 Pytest（基线 73 + W3 新增 13） | 本地 Python 3.11 + SQLite/DuckDB/Mock | **PASS** | **`86 passed, 9 skipped (live PG16/Redis7), 0 failed`**（退出码 `0`，33.39s） |
| **L4 真实 PG16 + Redis 7** | Alembic `0001 -> 0005` + `test_pg16_live_rls.py`（`EAOP_REQUIRE_LIVE_PG16=1`） | VM 隔离容器 `eaop-w3-pg` (PG16) + `eaop-w3-redis` (Redis 7 密码认证) | **PASS** | **`9 passed, 0 skipped, 0 failed`**（退出码 `0`，2.02s），非特权 `reconcilex_app` (`NOSUPERUSER NOBYPASSRLS`) + `pool_pre_ping=True` |
| **L5 真实双活 Celery Worker** | 双容器独立 Celery Worker 多租户 RLS、并发锁互斥、重投幂等、停用租户熔断与 Watchdog 租约保护 | VM 隔离容器 `eaop-w3-worker-1` & `eaop-w3-worker-2` + 隔离 PG16/Redis 7 | **PASS** | `LIVE_CELERY_MULTIWORKER_PASS`：双租户零串读、并发批次复核/集群 AI 精确单次落库、停用租户 `PermissionError` 阻断、Watchdog 跳过活跃长租约任务并终止耗尽任务 |
| **L6 浏览器端到端** | ReconcileX Web 全流程 E2E（登录、驾驶舱、数据源、对账任务、异常工作台 AI 归因脱敏、审计日志、登出吊销） | 本地隔离后端 (`127.0.0.1:8000`) + Vite (`127.0.0.1:5173`)，零接触现网 | **PASS** | 7/7 步骤通过，`0` JS 控制台错误，`0` 4xx/5xx 失败响应（宿主校验访问域 `http://127.0.0.1:5173`） |
| **安全与资产审计** | 敏感信息/内网 IP/密钥扫描 + 受保护目录边界核验 | 本地 Git 工作区 | **PASS** | `SECRET_AND_LAN_IP_SCAN_CLEAN`（38 文件 0 命中）；7 个受保护目录 `0` 改动 |
| **现网零扰动核验** | CentOS 虚拟机槽位 2 清理后 T1 快照比对 | CentOS VM 只读核查 | **PASS** | `ZERO_W3_CONTAINERS`、`ZERO_W3_NETWORKS`、磁盘 72% (9.3G 可用) 不变、现网 16 个 EAOP 核心容器与 14 个非 EAOP 容器零重启 |
| **受控外延项** | 现网生产容器重建/灰度发布 | 现网生产环境 | **NOT TESTED** | 本阶段严禁触碰现网容器与生产数据库 |
| **受控外延项** | 真实付费商业大模型 API 联调 | 外部商业 LLM 供应商 | **NOT TESTED** | 严禁未授权接入真实付费模型；已通过 Mock HTTP 实测出站 JSON 载荷脱敏与 Fail-Closed 拦截 |
| **受控外延项** | 独立 Docker 镜像构建打包 `vendor/platform_core` | CI / 镜像构建阶段 | **NOT TESTED** | Monorepo/CI 自动加载 `shared/platform_core`；容器独立构建需 W5/C2R 同步挂载/复制 `shared/platform_core` |

---

## 2. 实测过程中发现并修复的隐蔽缺陷

实机验证阶段额外拦截并修复了 3 个仅靠单测/静态审查极难发现的真实生产隐患：
1. **PG16 连接池 `checkin` 钩子与 `psycopg3` `pool_pre_ping=True` 冲突（致命级）**：
   - **现象**：首次执行真机双活 Celery Worker 脚本时，第二次借用连接抛出 `psycopg.ProgrammingError: can't change 'autocommit' now: connection in transaction status INTRANS`。
   - **根因**：`checkin` 事件中执行 `SELECT set_config(...)` 隐式开启了新事务却未提交，导致连接以 `INTRANS` 状态归还池中。
   - **修复**：在 [session.py](file:///E:/Enterprise-AI-Operations-Platform/apps/reconcilex/backend/app/db/session.py) 中于 `set_config` 后显式 `dbapi_connection.commit()` 返回 `IDLE` 状态，并在 [test_pg16_live_rls.py](file:///E:/Enterprise-AI-Operations-Platform/apps/reconcilex/backend/tests/test_pg16_live_rls.py) 中强制开启 `pool_pre_ping=True` 永久回归覆盖。
2. **随机 UUID7 尾部数字触发 AI 出站脱敏 `cn_mobile` 误拦截（间歇故障级）**：
   - **现象**：端到端全量测试随机出现一次 `Residual sensitive pattern detected before external LLM egress: cn_mobile`。
   - **根因**：随机 UUID 尾段（如 `...a13812345678`）包含 11 位十进制数字且以 `1[3-9]` 开头，被 `(?<!\d)1[3-9]\d{9}(?!\d)` 误判为手机号。
   - **修复**：在 [pii.py](file:///E:/Enterprise-AI-Operations-Platform/apps/reconcilex/backend/app/ai/pii.py) 中保护规范 RFC-4122 UUID 不被脱敏破坏且在出站残留扫描前归一化 UUID，并新增专项回归断言。
3. **Celery `autoretry_for=(OSError,)` 误对 `PermissionError` 触发 3 次重试**：
   - **现象**：真机 Worker 日志显示停用租户抛出 `PermissionError` 后仍被 Celery 重试 3 次（因 Python 中 `PermissionError` 继承自 `OSError`）。
   - **修复**：在全部 5 个 Celery 任务装饰器显式声明 `dont_autoretry_for=(PermissionError,)`，停用/非法租户立即 Fail-Closed 终止。

---

## 3. 详细测试记录摘要

### 3.1 后端全量 Pytest（本地 SQLite/DuckDB/Mock）
- 命令：`pytest -v`（路径：`apps/reconcilex/backend`）
- 结果：**`86 passed, 9 skipped, 12 warnings in 33.39s`**，退出码 `0`。
- 新增 W3 专项测试文件：[test_qsr_w3_security_concurrency_and_ai.py](file:///E:/Enterprise-AI-Operations-Platform/apps/reconcilex/backend/tests/test_qsr_w3_security_concurrency_and_ai.py)（13 个完整场景用例，覆盖 `RX-01`～`RX-07`、`RX2-01`～`RX2-06` 与 W3-03）。

### 3.2 真实 PG16 FORCE RLS + Redis 7 隔离实测（Fail-Closed，0 Skipped）
- 隔离环境：`eaop-w3-pg` (`postgres:16-bookworm`, `127.0.0.1:15442`, tmpfs)、`eaop-w3-redis` (`redis:7.4.12-alpine`, `127.0.0.1:16382`, 密码认证)、独立网络 `eaop_w3_test_net`。
- 角色验证：`reconcilex_app` 核实 `rolsuper = False`, `rolbypassrls = False`。
- 迁移验证：`alembic upgrade head` 从空库顺序执行 `0001 -> 0002 -> 0003 -> 0004 -> 0005_add_iam_identity_mapping (head)`，退出码 `0`。
- Pytest 结果：`EAOP_REQUIRE_LIVE_PG16=1 pytest -v -rs tests/test_pg16_live_rls.py` → **`9 passed in 2.02s`**（`0 skipped, 0 failed`），包括新增 3 项 W3 实机测试：
  - `test_pg16_w303_celery_tenant_sync_session_rls_and_pool_hygiene`（`pool_size=1, pool_pre_ping=True` 物理单连接跨租户复用验证）
  - `test_redis7_w304_lock_lua_renew_fencing_and_stale_release`（原子 Lua 续租、单调 Fencing Token、防误删新持有者锁）
  - `test_pg16_redis7_w305_concurrent_lock_and_for_update_serialization`（4 线程 Barrier 同毫秒并发竞争 Redis 锁 + PG16 `FOR UPDATE`）

### 3.3 真实双活 Celery Worker 并发与看门狗实测
- 拓扑：`eaop-w3-worker-1` + `eaop-w3-worker-2`（各 `--concurrency=2`，订阅 `q_ingest,q_reconcile,q_ai_analysis,q_reverify`）直连隔离 PG16 (`reconcilex_app`) + Redis 7。
- 关键实测结论：
  - 并发双投 Tenant A & Tenant B `execute_batch_reverify_task`：每租户仅 1 个 Worker 执行 `VERIFIED`，竞争 Worker 返回 `{"skipped": true, "reason": "lock_held"}`，每租户精准生成 1 条 `ReverificationRun` 与 1 条 `CrossPeriodCarryover`，零跨租户泄露。
  - 并发双投 `analyze_cluster_task`（同 `trace_id`）：Worker 1 完成写入 1 条 `AiClusterRun`，Worker 2 毫秒级并发被分布式锁拦截（`Cluster AI analysis is already running for this cluster`），完成后再次重投同 `trace_id` 直接幂等返回同一 `ai_cluster_run_id`（耗时 25ms，数据库恒为 1 条记录）。
  - 停用租户任务：`PermissionError` 阻断。
  - 实时 Watchdog（Worker 2 执行 `recover_stalled_tasks`）：`active_long_running_skipped = 1`（持活跃 Redis 租约任务保持 `RUNNING`）、`exhausted_tasks = 1`（达到最大重试次数任务转 `FAILED`/`RECOVERY_EXHAUSTED` 并写入 `AuditLog`）、`failed_tenants = 0`。

### 3.4 浏览器端到端验收（本地隔离环境）
- 访问地址：`http://127.0.0.1:5173`（代理至本地隔离后端 `http://127.0.0.1:8000`，验收完成后立即销毁临时进程与临时库）。
- 7/7 全部 PASS：登录页渲染 → 租户登录与驾驶舱 KPI → 数据源列表 → 对账任务 → 异常工作台触发 AI 归因（页面及弹窗零明文 PII `13812345678`/`张三`）→ 审计日志列表 → 登出并拦截受保护路由直访。
- 控制台错误 `0`，失败 HTTP 响应 `0`。

### 3.5 现网零扰动与槽位清理证明
- 已精确销毁 `eaop-w3-pg`、`eaop-w3-redis`、`eaop-w3-worker-1`、`eaop-w3-worker-2`、`eaop_w3_test_net` 与 `/tmp/eaop-w3-stage`。
- T1 快照核实：根分区使用率维持 `72%`（可用 `9.3G`），残留 W3 容器/网络为 `0`，现网 16 个 EAOP 核心容器运行状态与连续运行天数（Up 3d / 6d / 7d）无任何变更。
