# EAOP Phase 3 — M3 + M4 + Console 部署版本整合与 CentOS 实机上线实施方案

> **项目名称**：Enterprise AI Operations Platform (EAOP)  
> **GitHub 仓库**：`https://github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform.git`  
> **当前分支基线**：`develop = a0ab7b4`（已合入 `feature/m3-m4-console-vm-deploy` `5119392`），`main = 4298f60`（严格未修改）  
> **文档状态**：上线前最终核查与实施方案（**等待虚拟机正式部署授权**）  
> **核查日期**：2026-12-25  

---

## 0. 状态边界总览（严格区分七大类事实）

| 类别 | 状态 | 真实事实摘要 |
|---|---|---|
| **1. 代码实现与 `develop` 整合** | **PASS** | `feature/m3-m4-console-vm-deploy`（`5119392`）已通过 `--no-ff` 合入 `develop`（`a0ab7b4`）并推送 `origin/develop`；仅含 7 个批准文件，受保护目录与历史迁移改动为 `0`，`main` 维持 `4298f60` 未变更。 |
| **2. `develop` CI 自动化测试** | **PASS** | 4 个 GitHub Actions Workflow / 全部 **10 个 Jobs** 均 `success`（exit `0`），含 M3 `30/30` 与 M4 `18/18` 真实 PG16 + Redis 7 全量回归、Console `vue-tsc` + Vitest `17/17` + Vite Build。 |
| **3. Docker 镜像构建与 Nginx 实测** | **PASS（CI） / NOT TESTED（VM）** | GitHub Actions Ubuntu Runner 真实 Docker Daemon 构建 `eaop-ai-api:ci`、`eaop-agent-api:ci`、`eaop-console:ci` 全部通过（非 root `appuser`、零 `.env`、`nginx -t`、11 项 403、3 路径反代与 2 项 SSE 全通过）；**CentOS 虚拟机尚未执行任何镜像构建**。 |
| **4. CentOS 虚拟机只读核查** | **PASS（只读）** | 实机只读确认 Docker `26.1.4`、磁盘 `70%`（10 GB 可用）、内存 `9.7 GiB` 可用、13 个 EAOP 核心容器全健康且 `RestartCount=0`、端口 `8092`/`8095`/`8096` 空闲、PG16 与 Redis 7 健康；并识别出 `firewalld not running` 与 Redis `acl users = default` 两项上线前必控安全风险。 |
| **5. 尚未执行的部署项目** | **NOT EXECUTED** | 尚未创建 `eaop_ai` 逻辑库与角色、尚未执行 Alembic `0001`/`0002`、尚未配置 Redis ACL、尚未在虚拟机拉取/构建/启动 `eaop-ai-api` / `eaop-agent-api` / `eaop-console`、尚未合并 `main`、尚未启动 M5。 |
| **6. 部署风险** | **IDENTIFIED** | 已识别 6 项核心部署风险（见第 6 节），含 Redis 逻辑分库非安全边界、主机 `firewalld` 未运行、磁盘 70% 水位与建库/密钥管理约束。 |
| **7. 失败回滚方案** | **READY** | 具备独立数据库一致性备份 + SHA256 校验、非破坏性容器/Compose 快速下线、保留全部现有 13 个 EAOP 容器与卷零中断的完整回滚预案（见第 7 节）。 |

---

## 一、代码实现与 `feature → develop` 合并记录

### 1.1 合并前后基线与分支保护

- **远端拉取校验**：合并前执行 `git fetch origin`，确认 `main == origin/main == 4298f60e816d568df119ab3160ce5a4eb67cb9b8`，`develop == origin/develop == 22de805700517f6df7bc11fa36feadde630f5da9`，`feature/m3-m4-console-vm-deploy == origin/feature/m3-m4-console-vm-deploy == 51193921b0a080f5e5e18be6cf623f5833538803`，远端无冲突新提交。
- **非快进合并提交**：
  - 分支：`develop`
  - Merge Commit SHA：**`a0ab7b45a97facb991414528d698171eab11df05`**（`a0ab7b4`）
  - 命令：`git merge --no-ff feature/m3-m4-console-vm-deploy`
  - 远端推送：`git push origin develop` 成功（未执行 `--force`，未删除 `feature/m3-m4-console-vm-deploy`，未触碰 `main`）。
- **变更文件清点（共 7 个文件，均在授权范围内）**：
  1. `A .dockerignore` — Monorepo 根级镜像构建过滤，阻断 `.env`、`*.pem`、`*.key`、`*.db`、`node_modules`、`backups` 等进入上下文。
  2. `M ai/model-gateway/Dockerfile` — 基于 `python:3.12-slim-bookworm`，纳入 `shared/iam_sdk` 与 `PYTHONPATH=/app:/shared/iam_sdk`，白名单精准 `COPY`，保持非 root `appuser`（UID `10001`）与 `/health/ready` 探针。
  3. `M ai/model-gateway/docker-compose.yml` — 构建上下文升级为 Monorepo 根目录 `context: ../..`、`dockerfile: ai/model-gateway/Dockerfile`。
  4. `M ai/agent-engine/Dockerfile` — 基础镜像统一对齐 `python:3.12-slim-bookworm`，改为白名单精准 `COPY`，保持非 root `appuser`（UID `10001`）、LangGraph/Checkpoint/Redis 租约逻辑与 `/health/live` 探针不变。
  5. `M apps/eaop-console/nginx.conf` — 新增 `/agent-api/` → `eaop-agent-api:8096` 动态反代；将 `/iam-api/`、`/ai-api/`、`/agent-api/` 统一改为 Docker 内置 DNS（`resolver 127.0.0.11`）动态解析；透传 `Authorization`、`X-Trace-Id`、`X-EAOP-App-Id`；开启 SSE 无缓冲传输；加固 11 条 `/metrics` 与 `/internal/` `403` 阻断规则。
  6. `A .github/workflows/ci-deploy-readiness.yml` — 真实 Docker 构建、容器导入检查、Nginx 403/反代/SSE 实测与 M3+M4 共存 PG16/Redis7 全量回归流水线。
  7. `A docs/audit/EAOP-M3-M4-CONSOLE-DEPLOYMENT-READINESS.md` — 前序配置修复与就绪审计报告。
- **保护项复核**：`platform/iam/`、`shared/iam_sdk/`、`apps/reconcilex/`、`apps/iam-admin/`、`ai/model-gateway/migrations/`、`ai/agent-engine/migrations/` 零修改；原始备份 `E:\ReconcileX` 完整保留；敏感密钥与大文件扫描 `0` 命中。

---

## 二、`develop` 分支全量 CI 自动化测试实测结果（Commit `a0ab7b4`）

`develop` 推送后共触发 **4 个 GitHub Actions Workflow、10 个 Jobs**，全部 `completed / success`，以下均为下载真实 Job 日志逐项核验后的实际退出码与通过数：

| Workflow | Run ID | Job 名称 | Job ID | 真实日志核验结果 | 退出码 |
|---|---|---|---|---|---|
| **CI - EAOP M3/M4/Console Deployment Readiness** | `51770777294` | Docker Build (M3 + M4 + Console), Non-Root & Nginx Proxy/403 Verification | `160047386721` | `eaop-ai-api:ci` / `eaop-agent-api:ci` / `eaop-console:ci` 构建成功；`M3_CONTAINER_IMPORT_OK`、`M4_CONTAINER_IMPORT_OK`、`nginx -t` 通过、11/11 `BLOCKED_CHECK -> 403`、3 路径反代 + Query + 头透传 + 2 项 SSE 通过（`ALL_NGINX_PROXY_SSE_AND_403_CHECKS_PASSED`） | `0` |
| **CI - EAOP M3/M4/Console Deployment Readiness** | `51770777294` | Full M3 + M4 Regression on Live PG16 & Redis 7 | `160047386251` | 同库共存迁移 `0001_init_model_gateway` + `0002_init_agent_engine` 成功；M3 **`30 passed in 1.18s`**（0 skipped）；M4 **`18 passed in 9.77s`**（0 skipped） | `0` |
| **CI - EAOP M3/M4/Console Deployment Readiness** | `51770777294` | EAOP Console TypeScript, Vitest & Vite Build | `160047386613` | `vue-tsc --noEmit` + Vitest + Vite Build 全部通过 | `0` |
| **CI - EAOP Model Gateway (M3)** | `51770777266` | Model Gateway 16-Category Unit & Security Suite | `160047386430` | Alembic 0001 `upgrade/downgrade/upgrade` + `28 passed, 2 skipped in 0.93s`（离线门控 2 项由 PG16/Redis7 Job 覆盖） | `0` |
| **CI - EAOP Model Gateway (M3)** | `51770777266` | Model Gateway Live PG16 FORCE RLS, Append-Only Triggers & Redis 7 ACL | `160047386108` | 真实 PG16 + Redis 7 定向集成 **`10 passed in 0.68s`**（0 skipped） | `0` |
| **CI - EAOP Model Gateway (M3)** | `51770777266` | EAOP Console TypeScript, Vitest & Build | `160047386431` | `success` | `0` |
| **CI - EAOP Agent Engine (M4)** | `51770777270` | Agent Engine 21-Category Unit, Security & Recovery Suite | `160047387351` | Alembic 0002 `upgrade/downgrade/upgrade` + `16 passed, 2 skipped in 8.45s`（离线门控 2 项由 PG16/Redis7 Job 覆盖） | `0` |
| **CI - EAOP Agent Engine (M4)** | `51770777270` | Agent Engine Live PG16 FORCE RLS, Append-Only Triggers & Coexistence | `160047387340` | 真实 PG16 + Redis 7 定向集成 **`10 passed in 8.39s`**（0 skipped；PG16 Append-Only 触发器实测阻断 `UPDATE agent_tool_calls`） | `0` |
| **CI - EAOP Agent Engine (M4)** | `51770777270` | EAOP Console TypeScript, Vitest & Production Build | `160047386837` | `success` | `0` |
| **CI - EAOP Console** | `51770777347` | EAOP Console TypeScript, Vitest & Production Build | `160047386342` | `vue-tsc --noEmit` 0 错误；Vitest **`Test Files 5 passed (5) / Tests 17 passed (17)`**（`5.15s`）；Vite `built in 9.03s` | `0` |

---

## 三、CentOS 虚拟机部署前最终只读核查结果（零变更实测）

> 核查时间：`2026-12-25T11:16:18Z`；核查账号：`reconcilex_ops`（专用低权限运维账号）；**所有命令严格只读，零容器变更、零数据修改、零镜像清理**。

### 3.1 主机、Docker 引擎与资源容量

| 指标 | 实测结果 | 上线评估 |
|---|---|---|
| 操作系统与内核 | CentOS 7（`Linux 3.10.0-1160.el7.x86_64`） | 正常 |
| Docker Engine 版本 | **`ServerVersion=26.1.4`**，`API=1.45`，`linux/amd64` | 正常 |
| CPU / 内存 | `4 vCPU`；RAM `15G total / 5.5G used / 9.7G available`；Swap `4.0G`（`0B used`） | 充裕（新增 3 容器总内存上限 `1.4 GiB`） |
| 根分区磁盘（`df -h`） | `/dev/sda2`: `35G` 总量，`23G` 已用，**`10G` 可用（`70%`）**；`/boot` `16%` | 满足上线条件（预计新增 0.8–1.4 GB，需监控低于 85%） |
| `docker system df` | Images `33 total / 22 active / 8.435GB`；Containers `30 total / 20 active / 247.8MB`；Volumes `36 total / 13 active / 3.555GB`；Build Cache `0B` | 保持零清理，保护全部存量卷与非 EAOP 项目 |
| **本地已缓存基础镜像** | `python:3.12-slim-bookworm`（`124MB`）、`node:22-alpine`（`168MB`）、`nginx:1.27-alpine`（`48.2MB`）、`postgres:16-bookworm`（`453MB`）、`redis:7-alpine`（`39.1MB`） | **五大基础镜像均已在虚拟机本地缓存，部署时无需额外拉取基础层** |
| 目标端口占用（`ss -tln`） | **`8092=FREE`**、**`8095=FREE`**、**`8096=FREE`** | 全部空闲无冲突 |
| 主机 `firewalld` 状态 | **`firewall-cmd --state` → `not running`** | **重要发现**：Console `8092` 内网访问限制不能依赖主机 `firewalld`，必须在 Nginx 侧及绑定策略落地强制白名单 |

### 3.2 EAOP 13 个核心常驻容器与存量业务保护状态

- **ReconcileX 9 个常驻容器（全部 `running`，`RestartCount=0`）**：
  - `reconcilex-postgres`（`healthy`，`127.0.0.1:5432`，`reconcilex_backend_net`）
  - `reconcilex-redis`（`healthy`，`127.0.0.1:6379`，`reconcilex_backend_net`）
  - `reconcilex-api`（`healthy`，`APP_ENV=production`，**`AUTH_MODE=hybrid`**，`eaop_iam_net + reconcilex_backend_net`）
  - `reconcilex-worker-reconcile`（`MemLimit=4GiB`）、`reconcilex-worker-ai`、`reconcilex-worker-reverify`、`reconcilex-worker-ingest`、`reconcilex-celery-beat`
  - `reconcilex-nginx`（`0.0.0.0:8088`，`http://127.0.0.1:8088/healthz` → **`200`**）
- **EAOP IAM 3 个常驻容器 + IAM Admin 1 个常驻容器（全部 `running / healthy`，`RestartCount=0`）**：
  - `eaop-iam-postgres`（`PostgreSQL 16.16`，`127.0.0.1:5433`，`eaop_iam_net`）
  - `eaop-iam-redis`（`Redis 7.4.11`，`127.0.0.1:6380`，`eaop_iam_net`）
  - `eaop-iam-api`（`127.0.0.1:8090`，`/health/ready` → **`200`**，`eaop_iam_net`）
  - `eaop-iam-admin`（`0.0.0.0:8091`，`/healthz` → **`200`**，`eaop_iam_net`）
- **其他存量容器与资源（全部原样保护，零触碰）**：Dify（`docker-nginx-1`、`docker-worker_beat-1`、`docker-redis-1`、`docker-web-1`、`docker-weaviate-1`、`docker-sandbox-1`）、`searxng`、以及所有已停止容器、`36` 个 Docker Volumes（含 `eaop_iam_pg_data`、`eaop_iam_redis_data`、`reconcilex_*` 及 18 个存量卷）与 `16` 个 Docker Networks。

### 3.3 共享基础设施实机只读快照

- **`eaop-iam-postgres`（PG 16.16）**：
  - 现存非模板数据库：`eaop_iam`（`9663 kB`）、`postgres`（`7559 kB`）——**`eaop_ai` 尚未创建**。
  - 现存角色：`eaop_iam_owner`（`NOBYPASSRLS`）、`eaop_iam_app`（`NOBYPASSRLS`）、`postgres`（superuser）——**`eaop_ai_owner` / `eaop_ai_app` 尚未创建**。
- **`eaop-iam-redis`（Redis 7.4.11）**：
  - `PING → PONG`，`uptime_in_days: 3`，`used_memory_human: 1.31M`，`aof_enabled: 1`，`rdb_last_bgsave_status: ok`，`databases: 16`。
  - Keyspace：`db0: keys=12`（IAM 使用），`db1` 与 `db2` 均为空。
  - **关键安全现状**：`maxmemory_human: 0B`（`noeviction`），**`acl users` 当前仅有 `default`**（通过 `--requirepass` 认证，无独立受限 ACL 用户，且未配置 `aclfile`）。

---

## 四、`eaop_ai` 数据库与 Redis 隔离方案复核（静态源码审核，未执行建库）

### 4.1 Alembic 迁移与独立版本表核查

| 模块 | 迁移目录与版本 | 独立版本表 | 业务表数量 | PG16 FORCE RLS | Append-Only 触发器与函数 |
|---|---|---|---|---|---|
| **M3 Model Gateway** | `ai/model-gateway/migrations/versions/0001_init_model_gateway.py` | `alembic_version`（默认） | **8 张**：`ai_model_providers`、`ai_provider_api_keys`、`ai_key_access_audits`、`ai_models`、`ai_model_pricing_versions`、`ai_routing_policies`、`ai_tenant_quotas`、`ai_model_call_logs` | **8/8 全部 `ENABLE + FORCE ROW LEVEL SECURITY`**（严格校验 `tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid`） | 2 张不可变审计/账单表（`ai_model_call_logs`、`ai_key_access_audits`）绑定 `BEFORE UPDATE OR DELETE` 触发器 → `eaop_ai_prevent_audit_mutation()` |
| **M4 Agent Engine** | `ai/agent-engine/migrations/versions/0002_init_agent_engine.py` | **`alembic_version_agent`**（在 `ai/agent-engine/migrations/env.py` 第 21 行显式隔离） | **9 张**：`agent_definitions`、`agent_versions`、`agent_tools`、`agent_runs`、`agent_checkpoints`、`agent_run_events`、`agent_tool_calls`、`agent_approvals`、`agent_session_memories` | **9/9 全部 `ENABLE + FORCE ROW LEVEL SECURITY`**（与 M3 同构严格租户上下文断言） | 2 张不可变审计/工具调用表（`agent_run_events`、`agent_tool_calls`）绑定 `BEFORE UPDATE OR DELETE` 触发器 → 独立函数 `eaop_agent_prevent_audit_mutation()` |

- **共存核查结论**：M3 与 M4 在共享逻辑库 `eaop_ai` 中表名、索引名、触发器名、函数名及 Alembic 版本表（`alembic_version` vs `alembic_version_agent`）**零冲突**，且已在 CI 真实 PG16 上完成同库升级回归。

### 4.2 数据库角色最小权限设计（`eaop_ai_owner` vs `eaop_ai_app`）

为防止 RLS 被超级用户或 `BYPASSRLS` 绕过，并实现 DDL/DML 职责分离，授权上线阶段将按以下最小权限模型初始化（**本阶段仅评审，未执行**）：

1. **创建两个严格非特权角色**：
   ```sql
   CREATE ROLE eaop_ai_owner LOGIN PASSWORD '<STRONG_RANDOM_OWNER_PWD>'
     NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOINHERIT;
   CREATE ROLE eaop_ai_app   LOGIN PASSWORD '<STRONG_RANDOM_APP_PWD>'
     NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOINHERIT;
   ```
2. **创建独立逻辑库 `eaop_ai` 并收紧 `PUBLIC` 默认权限**：
   ```sql
   CREATE DATABASE eaop_ai OWNER eaop_ai_owner ENCODING 'UTF8';
   REVOKE ALL ON DATABASE eaop_ai FROM PUBLIC;
   GRANT CONNECT ON DATABASE eaop_ai TO eaop_ai_owner, eaop_ai_app;
   ```
   连接 `eaop_ai` 后执行：
   ```sql
   REVOKE ALL ON SCHEMA public FROM PUBLIC;
   ALTER SCHEMA public OWNER TO eaop_ai_owner;
   GRANT USAGE, CREATE ON SCHEMA public TO eaop_ai_owner;
   GRANT USAGE ON SCHEMA public TO eaop_ai_app;
   ```
3. **执行迁移与最小表级授权（纵深防御）**：
   - 使用 `eaop_ai_owner` 依次执行 M3 `alembic upgrade head`（`0001_init_model_gateway`）与 M4 `alembic upgrade head`（`0002_init_agent_engine`）。
   - 对运行时角色 `eaop_ai_app` 实施表级最小授权：
     - **13 张可读写业务表**：仅授予 `SELECT, INSERT, UPDATE, DELETE`（零 `TRUNCATE`、零 `REFERENCES`、零 `TRIGGER`、零 `DDL`）。
     - **4 张 Append-Only 审计表**（`ai_model_call_logs`、`ai_key_access_audits`、`agent_run_events`、`agent_tool_calls`）：**仅授予 `SELECT, INSERT`**（在 PG16 触发器之外叠加 RBAC 权限拒绝 `UPDATE`/`DELETE`）。
     - **2 张迁移版本表**（`alembic_version`、`alembic_version_agent`）：对 `eaop_ai_app` **零授权**。
   - **建库后必做安全自检**：使用 `eaop_ai_app` 连接确认 `SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'eaop_ai_app'` 均为 `f`，未设置 `app.current_tenant_id` 时查询业务表返回 `0` 行，且对 `ai_model_call_logs` / `agent_tool_calls` 执行 `UPDATE` 报错拒绝。

### 4.3 `eaop_ai` 初始化失败回滚方案

- **情况 A（新建库阶段失败，零业务数据写入）**：
  - 停止新服务容器 → 以 `postgres` 终止 `eaop_ai` 残留连接 → 仅对新建的 `eaop_ai` 逻辑库执行受控清理（或执行 M4 `alembic downgrade base` + M3 `alembic downgrade base`）；**严禁触碰 `eaop_iam` 库、`eaop_iam_owner`/`eaop_iam_app` 角色及任何数据卷**。
- **情况 B（上线后出现异常，已有部分 AI 运行数据）**：
  - **严禁自动执行 `alembic downgrade`（会丢弃表数据）**；先对 `eaop_ai` 做逻辑导出留证，仅停止 `eaop-console`/`eaop-agent-api`/`eaop-ai-api` 三个新容器，保持数据库只读留存供根因分析；`eaop_iam` 与 ReconcileX 全程零受影响。

### 4.4 Redis DB 1 / DB 2 隔离核查与 ACL 权限风险明确声明

通过逐行源码审计确认两服务实际调用的 Redis 前缀、TTL 与命令集：

| 服务 | 目标逻辑库 | 强制 Key 前缀 | 实际使用命令集（源码核验） | 禁止命令核验 |
|---|---|---|---|---|
| **M3 Model Gateway**（`ai/model-gateway/app/routing/rate_limiter.py`） | **DB 1** | `eaop:ai:gateway:` | `PING`, `SELECT`, `ZREMRANGEBYSCORE`, `ZCARD`, `ZRANGE`, `ZADD`, `INCR`, `DECR`, `SET`, `EXPIRE`, `PEXPIRE`, `MULTI/EXEC`（所有 Key 带 60s–180s TTL） | 代码零调用 `FLUSHDB` / `FLUSHALL` / `KEYS` / `CONFIG` |
| **M4 Agent Engine**（`ai/agent-engine/app/runtime/coordinator.py`） | **DB 2** | `eaop:ai:agent:` | `PING`, `SELECT`, `SET`, `GET`, `DEL`, `EXISTS`, `INCR`, `DECR`, `EXPIRE`, `EVAL`（Lua 原子续租与 compare-and-delete 释放；所有 Key 带 TTL） | 代码零调用 `FLUSHDB` / `FLUSHALL` / `KEYS` / `CONFIG` |

> **强制安全声明：Redis 逻辑分库（DB 1 / DB 2）绝非独立安全边界！**
> 1. 当前虚拟机 `eaop-iam-redis` 仅启用了 `--requirepass` 与内置 `default` 全权限用户（`acl users` = `default`），且未设置 `maxmemory`。如果 M3/M4 直接复用 `default` 密码连接 DB 1/DB 2，一旦任一 AI 容器被攻陷，攻击者仍可通过 `SELECT 0` 读取或篡改 IAM 吊销/会话键，甚至执行 `FLUSHALL` 或 `CONFIG` 影响 IAM 现网服务。
> 2. **IAM 实时校验解耦**：M3 与 M4 在生产 `.env` 中将 **`IAM_REDIS_URL=` 留空**，统一通过内网 HTTP `GET http://eaop-iam-api:8090/api/v1/auth/me`（带单飞合并缓存）校验令牌状态，**彻底消除 M3/M4 访问 DB 0 的业务需求**。
> 3. **Redis ACL 落地方案与权限风险决策项（上线前须确认选择）**：
>    - **方案 R1（推荐，安全闭环 — 需一次受控维护窗口更新 `eaop-iam-redis` 挂载只读 `users.acl`）**：在不影响 IAM 数据卷的前提下，为 `eaop-iam-redis` 挂载 `users.acl` 并开启 `maxmemory 512mb`（`volatile-lru` 或针对限流安全策略评估），新增专用最小权限 ACL 用户：
>      - `eaop_ai_gw`：`on >... ~eaop:ai:gateway:* -@all +ping +select +zremrangebyscore +zcard +zrange +zadd +incr +decr +set +expire +pexpire +multi +exec`
>      - `eaop_ai_agent`：`on >... ~eaop:ai:agent:* -@all +ping +select +set +get +del +exists +incr +decr +expire +eval +evalsha`
>      - **须知技术边界**：Redis 7 ACL 按 Key 前缀和命令授权，无法单独禁止 `SELECT 0`；但因 IAM 键不匹配 `eaop:ai:gateway:*` 或 `eaop:ai:agent:*`，两个 ACL 用户在协议层无法读写任何 DB 0 IAM 键，且彻底封禁 `FLUSHDB`/`FLUSHALL`/`KEYS`/`CONFIG`/`SHUTDOWN`。
>    - **方案 R2（零改动 IAM 容器的过渡上线 — 须明确签收残余风险）**：首期保持 `eaop-iam-redis` 零重启不改配置，使用 DB 1 / DB 2 逻辑隔离；必须书面记录「共享 `default` 密码属于已知残余安全风险（中-高）」，并在最近一次计划维护窗口内升级至方案 R1 或独立 AI Redis 实例。

---

## 五、M3 + M4 + Console 完整部署实施方案

### 5.1 架构拓扑、Docker Compose 网络与端口规划

全部 3 个新服务复用既有外置内网桥接网络 **`eaop_iam_net`**，不新建任何数据库或 Redis 容器，不触碰 ReconcileX 专网（`reconcilex_backend_net` / `reconcilex_frontend_net`）。

| 服务 | 容器名 | 独立 Compose 项目名 | 宿主机端口绑定 | 访问边界约束 | 连接网络 |
|---|---|---|---|---|---|
| **M3 Model Gateway** | `eaop-ai-api` | `eaop-model-gateway` | **`127.0.0.1:8095:8095`** | **严禁公网与 LAN 直接暴露**，仅回环运维自检与 `eaop_iam_net` 内部调用 | `eaop_iam_net` |
| **M4 Agent Engine** | `eaop-agent-api` | `eaop-agent-engine` | **`127.0.0.1:8096:8096`** | **严禁公网与 LAN 直接暴露**，仅回环运维自检与 `eaop_iam_net` 内部调用 | `eaop_iam_net` |
| **EAOP Console** | `eaop-console` | `eaop-console` | **`<VM_LAN_IP>:8092:80`**（通过 `EAOP_CONSOLE_BIND_HOST` 显式锁定内网网卡，默认禁止无约束公网暴露） | **强制限流至指定企业内网 CIDR**（因主机 `firewalld` 未运行，部署时叠加 Nginx 只读挂载 `allowlist.inc`：`allow 127.0.0.1; allow <DESIGNATED_CORP_LAN_CIDR>; deny all;`，且 `/metrics` 与 `/internal/` 全返回 `403`） | `eaop_iam_net` |

### 5.2 各服务部署目录与镜像构建方案（授权后在虚拟机执行）

- 在虚拟机建立独立同步目录 `~/eaop-platform/`（存放与 `develop` 对齐的精简构建上下文：`shared/iam_sdk/`、`ai/model-gateway/`、`ai/agent-engine/`、`apps/eaop-console/` 与根 `.dockerignore`），**绝不覆盖**现有 `~/eaop-iam/`、`~/eaop-iam-admin/`、`~/reconcilex/`。
- **M3 Model Gateway**：`docker compose -f ai/model-gateway/docker-compose.yml build`（`context: ../..`，复用本地已缓存 `python:3.12-slim-bookworm`，预计增量约 250–350 MB）。
- **M4 Agent Engine**：`docker compose -f ai/agent-engine/docker-compose.yml build`（`context: ../..`，复用本地已缓存 `python:3.12-slim-bookworm`，预计增量约 350–450 MB）。
- **EAOP Console**：`docker compose -f apps/eaop-console/docker-compose.yml build`（复用本地已缓存 `node:22-alpine` + `nginx:1.27-alpine`，最终运行镜像约 55 MB）。
- **总磁盘增量预估**：约 `0.8 – 1.4 GB`，部署后根分区使用率预计由 `70%` 升至 `~73% – 75%`（远低于 `85%` 告警红线）。

### 5.3 环境变量与密钥管理方案

- 所有生产 `.env` 文件由运维脚本在虚拟机本地动态生成随机高强度密钥（`openssl rand` / `Fernet.generate_key()`），文件权限严格设置为 **`chmod 600`**，归属 `reconcilex_ops:reconcilex_ops`，**严禁提交 Git、严禁打入镜像、严禁输出至日志**。
- 关键生产环境变量对照（严禁照搬 `.env.example` 的 `127.0.0.1` 或 SQLite）：
  - **M3（`ai/model-gateway/.env`）**：
    - `APP_ENV=production`、`DEBUG=false`、`HOST=0.0.0.0`、`PORT=8095`
    - `DATABASE_URL=postgresql+asyncpg://eaop_ai_app:<APP_PWD>@eaop-iam-postgres:5432/eaop_ai`
    - `SYNC_DATABASE_URL=postgresql+psycopg://eaop_ai_app:<APP_PWD>@eaop-iam-postgres:5432/eaop_ai`
    - `MIGRATION_DATABASE_URL` 仅在迁移一次性命令时通过临时环境传入（使用 `eaop_ai_owner`），**不持久化写入运行时容器 `.env`**，确保运行时容器绝对无法获取 Owner 凭据！
    - `REDIS_URL=redis://:<REDIS_CRED>@eaop-iam-redis:6379/1`（启用 ACL 时改为 `redis://eaop_ai_gw:<GW_ACL_PWD>@eaop-iam-redis:6379/1`）、`REDIS_KEY_PREFIX=eaop:ai:gateway:`
    - `GATEWAY_ENCRYPTION_KEYS=<GENERATED_FERNET_KEY>`、`GATEWAY_ENCRYPTION_KEY_ID=mk-v1`
    - `IAM_BASE_URL=http://eaop-iam-api:8090`、`IAM_ISSUER=https://iam.eaop.internal`、`IAM_REDIS_URL=`
    - `ALLOW_MOCK_PROVIDER=true`（首期受控联调模式，不连接外部付费大模型；正式接入前再评估关闭或按租户管控）
    - `CORS_ALLOW_ORIGINS=http://<VM_LAN_IP>:8092`
  - **M4（`ai/agent-engine/.env`）**：
    - `APP_ENV=production`、`DEBUG=false`、`HOST=0.0.0.0`、`PORT=8096`
    - `DATABASE_URL=postgresql+asyncpg://eaop_ai_app:<APP_PWD>@eaop-iam-postgres:5432/eaop_ai`
    - `SYNC_DATABASE_URL=postgresql+psycopg://eaop_ai_app:<APP_PWD>@eaop-iam-postgres:5432/eaop_ai`（同上，运行时 `.env` 不存放 `eaop_ai_owner` 凭据）
    - `REDIS_URL=redis://:<REDIS_CRED>@eaop-iam-redis:6379/2`（启用 ACL 时改为 `redis://eaop_ai_agent:<AGENT_ACL_PWD>@eaop-iam-redis:6379/2`）、`REDIS_KEY_PREFIX=eaop:ai:agent:`
    - `MODEL_GATEWAY_URL=http://eaop-ai-api:8095`、`ALLOW_MOCK_GATEWAY_FALLBACK=false`
    - `IAM_BASE_URL=http://eaop-iam-api:8090`、`IAM_ISSUER=https://iam.eaop.internal`、`IAM_REDIS_URL=`
    - `CORS_ALLOW_ORIGINS=http://<VM_LAN_IP>:8092`
  - **Console（`apps/eaop-console/.env`）**：
    - `EAOP_CONSOLE_BIND_HOST=<VM_LAN_IP>`、`EAOP_CONSOLE_PORT=8092`、`EAOP_IAM_NETWORK=eaop_iam_net`

### 5.4 资源限制与健康检查方案

| 服务 | 内存上限（`mem_limit`） | 建议 CPU 上限（`cpus`） | 健康检查探针（Docker `HEALTHCHECK`） | 就绪验收标准 |
|---|---|---|---|---|
| `eaop-ai-api` | `512m` | `1.0` | `GET http://127.0.0.1:8095/health/ready`（30s/5s/3 retries） | HTTP `200`，数据库与 IAM JWKS 可达 |
| `eaop-agent-api` | `768m` | `1.5` | `GET http://127.0.0.1:8096/health/live`（30s/5s/3 retries） + 部署后外部复核 `/health/ready` | HTTP `200`，`eaop_ai` + Redis DB 2 + `eaop-ai-api` 可达 |
| `eaop-console` | `128m` | `0.5` | `wget -q -O /dev/null http://127.0.0.1/healthz`（30s/5s/3 retries） | HTTP `200`，`/metrics` 与 `/internal/` 返回 `403`，三路径反代正常 |
| **合计新增上限** | **`1.4 GiB`**（当前可用 `9.7 GiB`） | `3.0`（弹性上限，4 vCPU 宿主机） | — | 现有 13 容器健康状态与 `RestartCount=0` 不变 |

### 5.5 数据库部署前备份与恢复方案

1. **强制前置一致性备份**（无有效备份及可读性校验严禁进入建库与迁移）：
   - 备份目录：`~/backups/phase3_m3_m4_predeploy_<UTC_TIMESTAMP>/`（权限 `700`，位于宿主机独立路径，不入 Git、不在任何 Docker Volume 内）。
   - 备份内容：
     - `eaop-iam-postgres` 全实例 `pg_dumpall --globals-only`（角色元数据，不含日志回显）+ `eaop_iam` 逻辑库一致性自定义格式备份 `pg_dump -Fc --no-owner`；
     - `eaop-iam-redis` 现存配置快照与 AOF 状态记录；
     - 当前 `docker ps -a`、`docker images`、`docker network ls`、`df -h` 基线清单。
   - **可读性强制验证**：对 `eaop_iam.dump` 执行 `pg_restore --list` 验证 TOC 完整可读，记录文件字节数并生成 `SHA256SUMS`。
2. **恢复验证策略**：仅当发生不可逆误操作破坏 `eaop_iam` 时，才启用离线只读临时实例验证 `pg_restore` 恢复能力，绝不在未停写状态下覆盖线上数据库。

### 5.6 严格容器启动顺序与上线后验证清单

授权正式上线时必须严格按以下顺序串行推进，每步验证通过后再进入下一步：

1. **Step 1**：执行 5.5 节强制备份与 SHA256/可读性校验。
2. **Step 2**：在 `eaop-iam-postgres` 初始化 `eaop_ai` 逻辑库与 `eaop_ai_owner`/`eaop_ai_app`（`NOBYPASSRLS`）。
3. **Step 3**：构建 `eaop-ai-api` 与 `eaop-agent-api` 镜像；使用临时一次性 `docker run --rm` 传入 `eaop_ai_owner` 凭据依次执行 M3 `alembic upgrade head` 与 M4 `alembic upgrade head`；执行最小表级授权与 PG16 FORCE RLS / Append-Only 只读自检。
4. **Step 4**：启动 **`eaop-ai-api`**（`127.0.0.1:8095`），等待 `healthy` 并确认 `curl http://127.0.0.1:8095/health/ready` 返回 `200`。
5. **Step 5**：启动 **`eaop-agent-api`**（`127.0.0.1:8096`），等待 `healthy` 并确认 `/health/live` 与 `/health/ready` 均返回 `200`。
6. **Step 6**：构建并启动 **`eaop-console`**（`<VM_LAN_IP>:8092`，挂载内网 IP 白名单），等待 `healthy`。
7. **Step 7（实机全链路 E2E 验收）**：
   - 验证 `/metrics` 与 `/internal/` 全部 11 条路径返回 `403`；
   - 验证非白名单 IP 访问 `:8092` 被 Nginx 拒绝（`403`），授权内网访问返回 `200`；
   - 验证 `8095` 与 `8096` 仅监听 `127.0.0.1`（外部不可直连）；
   - 使用真实 IAM RS256 令牌跑通：Console 登录 → `/ai-api/` Mock 模型列表与 SSE 流式对话 → `/agent-api/` Agent 注册、运行、Checkpoint 查询、工具权限与 HITL 审批 → 伪造跨租户 `X-Tenant-Id` 返回 `403`；
   - 回归验证现有 13 个 EAOP 容器（含 ReconcileX `AUTH_MODE=hybrid`、`eaop-iam-api`、`eaop-iam-admin`）全部 `healthy`、`RestartCount=0` 且 `df -h /` 低于 `85%`。

---

## 六、部署风险登记表

| 编号 | 风险描述 | 等级 | 影响范围 | 缓解与管控措施 |
|---|---|---|---|---|
| **R-01** | **Redis 7 无独立 ACL 用户（`acl users = default`）**：DB 1 / DB 2 逻辑分库无法阻断同密码客户端执行 `SELECT 0` 或 `FLUSHALL` | **高** | `eaop-iam-redis` / IAM 会话与吊销状态 | 禁止将逻辑分库视作安全边界；M3/M4 留空 `IAM_REDIS_URL`；建议在上线前批准方案 R1（配置最小权限 `eaop_ai_gw` / `eaop_ai_agent` ACL 用户并设置 `maxmemory`），或明确签收方案 R2 过渡风险窗口 |
| **R-02** | **CentOS 主机 `firewalld` 未运行**：若 Console 绑定 `0.0.0.0:8092` 将导致无防火墙拦截暴露 | **高** | `eaop-console` (`:8092`) | 强制在 Compose `.env` 设定 `EAOP_CONSOLE_BIND_HOST=<VM_LAN_IP>`，并挂载 Nginx L7 IP 白名单（`allow <DESIGNATED_CORP_LAN_CIDR>; deny all;`），杜绝非授权网段访问 |
| **R-03** | **根分区磁盘剩余 10 GB（70%）**：连续多轮镜像构建可能触发 85% 告警 | **中** | 虚拟机全机稳定性 | 三大基础镜像已全部预缓存（零基础层拉取）；上线后核对 `df -h / < 85%`；严禁使用 `docker system prune` 或删存量卷 |
| **R-04** | **`eaop_ai_owner` 凭据残留风险**：若将 Owner 密码留在运行容器 `.env` 中，会弱化非特权隔离 | **中** | `eaop_ai` 表结构与 RLS | 严格分离迁移与运行时凭据：`eaop_ai_owner` 仅用于一次性迁移命令，运行容器 `.env` 仅持 `eaop_ai_app`（`NOBYPASSRLS`） |
| **R-05** | **容器间地址错配**：误沿用 `.env.example` 的 `127.0.0.1` 会导致容器内无法访问 IAM/PG/Redis/Model Gateway | **中** | M3 / M4 启动与联调 | 上线前脚本强校验 `.env` 必须指向 `eaop-iam-postgres`、`eaop-iam-redis`、`eaop-iam-api:8090`、`eaop-ai-api:8095` |
| **R-06** | **上游付费模型误调用与计费风险** | **低-中** | 财务与外部密钥安全 | 首期强制使用 `ALLOW_MOCK_PROVIDER=true` 完成平台链路验收，不配置外部付费 API Key，付费上游继续标记 `NOT TESTED` |

---

## 七、部署失败回滚方案（零损伤现有 13 个 EAOP 容器）

如部署或实机验收任一环节失败，按以下无损步骤立即回滚：

1. **立即停止新增 3 个容器（逆序下线，严禁 `-v`）**：
   - `docker compose -f apps/eaop-console/docker-compose.yml stop && docker compose -f apps/eaop-console/docker-compose.yml rm -f`
   - `docker compose -f ai/agent-engine/docker-compose.yml stop && docker compose -f ai/agent-engine/docker-compose.yml rm -f`
   - `docker compose -f ai/model-gateway/docker-compose.yml stop && docker compose -f ai/model-gateway/docker-compose.yml rm -f`
2. **保护全部存量基础设施与数据**：
   - **绝不停止/重启/删除** `eaop-iam-postgres`、`eaop-iam-redis`、`eaop-iam-api`、`eaop-iam-admin`、ReconcileX 9 个容器、Dify/Weaviate/SearXNG 容器或任何 Docker Volume。
3. **清理受污染的 Redis 临时键（仅限安全前缀，严禁 `FLUSHDB`/`FLUSHALL`）**：
   - 仅在明确需要时按 `eaop:ai:gateway:*`（DB 1）或 `eaop:ai:agent:*`（DB 2）通过 `SCAN + DEL` 精准清理，绝不触碰 DB 0。
4. **数据库 `eaop_ai` 处置原则**：
   - 若上线验收前失败且无生产业务数据，可保留现场日志后由人工确认是否清理空库 `eaop_ai`；
   - 若已有业务数据，**严禁自动 `downgrade` 或 `DROP DATABASE`**，先执行 `pg_dump` 留存。
5. **回滚后必检**：
   - 验证 `http://127.0.0.1:8090/health/ready`、`http://127.0.0.1:8091/healthz`、`http://127.0.0.1:8088/healthz` 均为 `200`，且原有 13 个 EAOP 容器 `healthy`、`RestartCount=0`。

---

## 八、尚未执行事项与下一步待授权决策

当前严格停留在**上线前最终核查完成态**，以下事项**均未执行**，等待您的显式授权后方可启动：

1. **授权在 CentOS 虚拟机执行 Phase 3 正式部署**（同步 `develop` `a0ab7b4` 构建上下文 → 一致性备份 → 创建 `eaop_ai` 与角色 → 执行 Alembic `0001`/`0002` → 构建并启动 `eaop-ai-api` / `eaop-agent-api` / `eaop-console` → 实机 E2E 验收）。
2. **请确认两项安全配置决策**：
   - **Console `:8092` 授权内网 CIDR**：请确认允许访问 `:8092` 的具体企业内网网段（用于 Nginx L7 IP 白名单与 `EAOP_CONSOLE_BIND_HOST` 绑定）。
   - **Redis 7 ACL 策略选择**：选择 **方案 R1**（计划维护窗口内为 `eaop-iam-redis` 挂载只读 `users.acl` 并启用 `eaop_ai_gw` / `eaop_ai_agent` 最小权限 ACL + `maxmemory`）或 **方案 R2**（首期零重启 `eaop-iam-redis`，先以 DB 1/DB 2 逻辑隔离上线并登记残余风险待后续窗口治理）。
3. **继续暂缓项（本轮不执行）**：合并 `main`、清理任何 Docker 镜像或数据卷、接入外部付费大模型密钥、启动 M5 Multi-Agent Orchestration 开发。
