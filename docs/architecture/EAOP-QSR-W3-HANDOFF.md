# EAOP QSR-W3 开发窗口任务交接书（ReconcileX）

> **编制日期**：2026-12-29｜**状态**：待人工授权启动（禁止自动启动）｜**并行关系**：可与 **W2（IAM/Admin）** 并行开发。

---

## 一、分支与工作区规范

| 项 | 约定 |
|---|---|
| **统一集成基线分支** | `integration/qsr-phase35`（代码验证 SHA：`1e27cef`，拉取分支前以最新推送 HEAD 为准） |
| **专属开发分支** | `fix/qsr-w3-reconcilex`（**必须**从 `integration/qsr-phase35` 创建，严禁从 `main` 拉取） |
| **专属 Worktree** | 待人工确认释放 C2R Worktree 后复用 `E:\EAOP-worktree-c2-remediation`，或新建 `E:\EAOP-worktree-qsr-w3`（核查 `E:\` 剩余 `>= 15 GB`） |
| **允许修改目录** | `apps/reconcilex/` |
| **禁止修改目录** | `shared/`（W1 唯一负责）、`.github/workflows/`（W1 唯一负责）、`platform/iam/`、`apps/iam-admin/`、`ai/`、`infrastructure/`、`apps/eaop-console/` |

---

## 二、负责修复缺陷清单（7 High + 关联 Medium）

| 缺陷编号 | 级别 | 核心整改要求 |
|---|---|---|
| **`RX-01`** | **High** | `app/core/iam_bridge.py` 仅当 `iam_user_id is None` 允许按邮箱回填，严禁覆写已有绑定或自动复活禁用账号；`INSERT ... ON CONFLICT` 保证 JIT 幂等；`resolve_iam_tenant_context` 校验 `is_token_revoked(claims.jti)`；`AUTH_MODE` 启动与运行期强校验白名单 `{"local","hybrid","iam"}`（fail-closed）。 |
| **`RX-02`** | **High** | SFTP 连接器接入 `eaop_platform_core.ssrf.validate_sftp_host`（DNS 解析防 SSRF）；`ParamikoSftpTransport` 改为先 `start_client()` 校 Host Key 指纹，通过后再 `auth_publickey`/`auth_password`。 |
| **`RX-03`** | **High** | `apps/reconcilex/nginx/nginx.conf` 改为 `X-Forwarded-For $remote_addr`（或受控 `set_real_ip_from`），`apps/reconcilex/docker-compose.yml` 收紧 `--forwarded-allow-ips` 为内网代理网段；登录限流增无 IP 维度上限（注：C2R 蓝图侧同步由 W5 收紧）。 |
| **`RX-04`** | **High** | `GET /auth/me` 优先返回 `ctx.roles`/`ctx.permissions`；`verify_password` 捕获全部 Argon2 异常并恒定时间返回 `False`；`AUTH_MODE=iam` 时 `/auth/login` 返回 403。 |
| **`RX2-01`** | **High** | `run_batch_standardization_sync` 与 `_execute_reconciliation_job_locked` 在分块/分阶段处理中周期刷新 `TaskCheckpoint.last_heartbeat_at`；看门狗重置前校验 Redis 分布式锁是否存活（**严禁单靠调大 `stale_seconds` 掩盖心跳缺失**）。 |
| **`RX2-02`** | **High** | `reverify_batch_resolution_sync` 与 `run_cluster_ai_sync` 补齐 `acquire_distributed_lock` + `.with_for_update()` 行锁与幂等状态机，杜绝 `task_acks_late=True` 重投递重复写库与 LLM 成本放大。 |
| **`RX2-03`** | **High** | `OpenAICompatibleProvider.diagnose()` 序列化 `context` 前**强制调用** `eaop_platform_core.redaction.mask_pii_dict(context)`；单测仅允许使用合成脱敏样例，**严禁提交真实客户数据给外部 LLM**。 |
| 关联 Medium | Medium | 同步推荐修复：`RX-05`（JSON 导入 `parse_float=str, parse_int=str`）、`RX-06`（HTTP 流式限长）、`RX-07`（CORS 配置化 + `check_redis_health()` 关连接）、`RX2-04`（4 个 Beat 多租户循环 `try/except` 隔离）、`RX2-05`（AI 低置信度 L2 策略 + `httpx.HTTPError` 重试）。 |

---

## 三、公共契约、验收门槛与资源排期

- **公共契约接入**：直接复用 `eaop_platform_core.ssrf` 与 `eaop_platform_core.redaction`（见 `docs/architecture/EAOP-QSR-SHARED-CONTRACT.md`）；不得重复造轮子；如需改 `shared/` 或 `.github/workflows/ci-reconcilex.yml`，提交给 **W1** 统一修改。
- **验收门槛**：
  1. `ci-reconcilex.yml` 全部 3 个 Job 全绿，其中 `reconcilex-live-pg16-redis7`（`EAOP_REQUIRE_LIVE_PG16=1`）0 skipped。
  2. 新增单测覆盖：IAM `/auth/me`、`/auth/login` 恒定时间 401/403、SFTP DNS SSRF + Host Key 先验、长任务运行中心跳与锁保活、批量复核/聚类 AI 并发锁幂等、外部 LLM PII 脱敏拦截。
  3. 前端 `apps/reconcilex/frontend` Typecheck + 生产构建全绿（不切换 `CON-02` Cookie 认证）。
  4. 仅以 `--no-ff` 合并回 `integration/qsr-phase35`，严禁动 `develop`/`main`。
- **虚拟机隔离测试排期**：**Slot 2**（在 W2 完成隔离 PG16/Redis 测试后串行接入，严禁与 W2 共享端口或容器）。
