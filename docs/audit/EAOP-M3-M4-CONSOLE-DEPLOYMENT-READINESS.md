# EAOP Phase 3 — M3 + M4 + Console 部署前配置修复与就绪验收报告

> **项目名称**：Enterprise AI Operations Platform (EAOP)  
> **审计范围**：Phase 3 部署前配置修复（待授权项 1 — 仅限代码与配置修复，不含 CentOS 虚拟机实机部署）  
> **开发分支**：`feature/m3-m4-console-vm-deploy`（基于 `develop` 基线 `22de805`）  
> **保护基线**：`main = 4298f60`（未修改），`develop = 22de805`（未修改），原始备份 `E:\ReconcileX`（未修改），CentOS 虚拟机容器/数据卷/数据库（零变更）  
> **验收日期**：2026-12-25  

---

## 一、总体就绪结论

| 验收维度 | 状态 | 验证环境与真实依据 |
|---|---|---|
| 三处部署前配置修复 + 根目录 `.dockerignore` | **PASS** | `910b1fc` + `554cdec`，全部落地并经自动化验证 |
| M3 Model Gateway 全量回归（含真实 PG16 + Redis 7） | **PASS** | 本地 `28 passed, 2 skipped`；CI 真实 PG16 + Redis 7 **`30 passed, 0 skipped, 0 failed`**（Run `51761738853` / Job `160018322742`） |
| M4 Agent Engine 全量回归（含真实 PG16 + Redis 7） | **PASS** | 本地 `16 passed, 2 skipped`；CI 真实 PG16 + Redis 7 **`18 passed, 0 skipped, 0 failed`**（Run `51761738853` / Job `160018322742`） |
| EAOP Console TypeScript / Vitest / Vite Build | **PASS** | `vue-tsc --noEmit` 0 错误；Vitest **`5 files / 17 passed`**；Vite Build `2352 modules`（Job `160018323087`） |
| EAOP Console Nginx 语法、三路径反代、11 项 403 与 SSE 流式 | **PASS** | `nginx -t` 通过；11 条 `/metrics` & `/internal/` 返回 `403`；`/iam-api/` `/ai-api/` `/agent-api/` 头透传与 SSE 流实测通过（Job `160018323152`） |
| Docker 镜像构建（CI Ubuntu Runner 真实 Docker Daemon） | **PASS** | `eaop-ai-api:ci`、`eaop-agent-api:ci`、`eaop-console:ci` 全部构建成功、非 root `appuser`、零 `.env`、`shared/iam_sdk` 导入成功 |
| Docker 镜像构建（Windows 开发机本机） | **NOT TESTED** | 本机 Windows 未安装 Docker Desktop（已改由 GitHub Actions CI Docker Daemon 完成实机构建） |
| CentOS 虚拟机实机部署与线上联调 | **NOT TESTED** | 本阶段**未获授权**执行虚拟机构建或部署，虚拟机容器、镜像与数据卷严格零触碰 |
| 真实外部付费大模型上游调用 | **NOT TESTED** | 未接入付费供应商真实密钥，沿用安全受控 Mock / Provider 契约测试 |

---

## 二、三处部署前配置修复详情

### 1. M3 Model Gateway Dockerfile 与 Compose 构建上下文

- **修改文件**：
  - `ai/model-gateway/Dockerfile`
  - `ai/model-gateway/docker-compose.yml`
  - `.dockerignore`（仓库根目录新建）
- **原问题**：原 `docker-compose.yml` 构建上下文为 `.`（`ai/model-gateway`），无法访问 Monorepo 顶层的 `shared/iam_sdk`，导致容器运行时 `import eaop_iam_sdk` 失败、无法执行 IAM RS256 JWKS 验签；同时原根目录缺少 `.dockerignore`，存在误复制大体积或敏感文件的风险。
- **修复内容**：
  1. 将 `ai/model-gateway/docker-compose.yml` 构建配置调整为 `context: ../..`、`dockerfile: ai/model-gateway/Dockerfile`。
  2. 在 `ai/model-gateway/Dockerfile` 中统一基于 `python:3.12-slim-bookworm`，设置 `PYTHONPATH=/app:/shared/iam_sdk`，采用精准白名单 `COPY` 仅打入 `requirements.txt`、`shared/iam_sdk`、`alembic.ini`、`migrations`、`app`；保留 `USER appuser`（UID `10001`）、`EXPOSE 8095`、`HEALTHCHECK`（`/health/ready`）与 `uvicorn` 入口。
  3. 新增根级 `.dockerignore`，显式排除 `.git`、`.github`、`**/.env`、`*.pem`、`*.key`、`*.db`、`*.log`、`**/node_modules`、`**/dist`、`backups`、`docs`、`tests`、`samples`，杜绝密钥与无关目录进入镜像上下文。
- **验证结果**：CI Docker 实机构建 `eaop-ai-api:ci` 通过；容器内实测 `whoami == appuser`、`/app/.env` 不存在、`python -c "import eaop_iam_sdk, app.main"` 输出 `M3_CONTAINER_IMPORT_OK EAOP Unified Model Gateway`。

### 2. M4 Agent Engine Dockerfile 基础镜像对齐与上下文收紧

- **修改文件**：`ai/agent-engine/Dockerfile`
- **原问题**：基础镜像为 `python:3.12-slim`（未锁定 Debian Bookworm 版本），与虚拟机已有镜像层及 M3/IAM 的 `python:3.12-slim-bookworm` 不一致（会多拉取 ~130 MB 基础层）；且 `COPY ai/agent-engine /app` 过于宽泛。
- **修复内容**：
  1. 将基础镜像统一对齐为 `python:3.12-slim-bookworm`。
  2. 保持全部 Python 依赖版本、LangGraph 执行逻辑、Checkpoint 持久化、Redis 租约、非 root `USER appuser`（UID `10001`）、`EXPOSE 8096`、`HEALTHCHECK`（`/health/live`）与启动命令完全不变。
  3. 改为白名单精准复制 `shared/iam_sdk`、`alembic.ini`、`migrations`、`app`，结合根 `.dockerignore` 确保零 `.env`/测试文件进入镜像。
- **验证结果**：CI Docker 实机构建 `eaop-agent-api:ci` 通过；容器内实测 `whoami == appuser`、`/app/.env` 不存在、`python -c "import eaop_iam_sdk, langgraph, app.main"` 输出 `M4_CONTAINER_IMPORT_OK EAOP Unified Agent Engine`。

### 3. EAOP Console Nginx 反代扩展、动态 DNS 修复与安全拦截加固

- **修改文件**：`apps/eaop-console/nginx.conf`
- **原问题**：
  1. 缺少 `/agent-api/` → `eaop-agent-api:8096` 反代规则及对应 `/metrics`、`/internal/` 403 拦截；
  2. 首轮 CI 实测（Run `51757451230`）暴露了一个真实运行时缺陷：`/iam-api/` 仍使用静态 `proxy_pass http://eaop-iam-api:8090/;`，导致独立 `nginx -t` 报错 `host not found in upstream "eaop-iam-api"`，且当 `eaop-iam-api` 容器重建更换 IP 时 Nginx 会缓存失效 IP 引发 502。
- **修复内容（含 `554cdec` 根因修复）**：
  1. 新增 `location /agent-api/` 动态反代至 `http://eaop-agent-api:8096`（通过 Docker 内置 DNS `resolver 127.0.0.11 valid=30s ipv6=off` + `set $agent_upstream` + `rewrite ^/agent-api/(.*)$ /$1 break`），关闭缓冲（`proxy_buffering off`、`proxy_cache off`、`chunked_transfer_encoding on`、`proxy_read_timeout 180s`）以支持 SSE 与长时运行。
  2. 同步将 `/iam-api/` 改为动态 Docker DNS 解析模式（`set $iam_upstream http://eaop-iam-api:8090`），彻底解决离线 `nginx -t` 失败及 IAM 重建 IP 漂移问题；为 `/iam-api/`、`/ai-api/`、`/agent-api/` 统一透传 `Authorization`、`X-Trace-Id`、`X-EAOP-App-Id` 与 `Connection ""`。
  3. 全面加固 11 条 `^~` 前缀阻断规则，对 `/metrics`、`/internal/` 以及三大 API 前缀下的 `/metrics`、`/internal/`、`/api/v1/internal/` 统一返回 `403`。
  4. **零信任租户防伪造防线**：IAM（`platform/iam`）完全不信任 `X-Tenant-Id` 请求头，租户严格源自 RS256 JWT `tid`；M3（`ai/model-gateway/app/core/iam_auth.py`）与 M4（`ai/agent-engine/app/core/iam_auth.py`）在验证 RS256 JWT + 实时 `/auth/me` 后，若请求携带与 JWT `tid` 不一致的 `X-Tenant-Id`，后端主动返回 **HTTP `403 Forbidden`**（已由 M3/M4 自动化安全测试直接验证）。

---

## 三、全量自动化回归与 CI 实测证据

### 1. M3 Model Gateway（`ai/model-gateway`）

| 测试批次 | 环境 | 命令 | 结果 | 关键覆盖项 |
|---|---|---|---|---|
| 本地全量回归 | Windows + Python 3.11 | `pytest -v -rs` | `28 passed, 2 skipped, 0 failed`（`2.13s`，exit `0`） | 9 大 Provider Adapter、路由/熔断/故障切换、MultiFernet 加密与密钥脱敏、Decimal 多币种成本核算、SSE 流式及断连释放、IAM RS256 与防伪造 `X-Tenant-Id` 403；2 项 PG16/Redis7 实机用例按环境变量门控跳过 |
| **CI 真实 PG16 + Redis 7 全量回归** | Ubuntu + `postgres:16-bookworm` + `redis:7-alpine`（Run `51761738853` / Job `160018322742`） | `pytest -v -rs`（`AI_PG16_TEST_APP_URL` + `AI_REDIS7_TEST_URL`） | **`30 passed, 0 skipped, 0 failed`**（`1.38s`，exit `0`） | 全量 30 项零跳过，包含：`test_live_pg16_force_rls_and_append_only_triggers`（`NOBYPASSRLS` 强制 RLS + Append-Only 触发器）、`test_live_redis7_sliding_window_and_acl_prefix`（真实 Redis 7 滑动窗口 + 前缀隔离）、Alembic `0001` 与 `0002` 同库共存验证 |

### 2. M4 Agent Engine（`ai/agent-engine`）

| 测试批次 | 环境 | 命令 | 结果 | 关键覆盖项 |
|---|---|---|---|---|
| 本地全量回归 | Windows + Python 3.11 | `pytest -v -rs` | `16 passed, 2 skipped, 0 failed`（`15.91s`，exit `0`） | 9 态 FSM、Agent 版本管理、LangGraph StateGraph 条件路由、Checkpoint 持久化与断点续跑（跳过已完成节点）、工具回执幂等防重复副作用、HITL + SoD、SSRF 防护、IAM RS256 跨租户隔离与 `X-Tenant-Id` 403；2 项 PG16/Redis7 实机用例门控跳过 |
| **CI 真实 PG16 + Redis 7 全量回归** | Ubuntu + `postgres:16-bookworm` + `redis:7-alpine`（Run `51761738853` / Job `160018322742`） | `pytest -v -rs`（`AI_PG16_TEST_APP_URL` + `AI_REDIS7_TEST_URL`） | **`18 passed, 0 skipped, 0 failed`**（`9.72s`，exit `0`） | 全量 18 项零跳过，包含：`test_live_pg16_agent_force_rls_and_append_only_triggers`（PG16 `NOBYPASSRLS` FORCE RLS + Append-Only 触发器阻断 `UPDATE agent_tool_calls`）、`test_live_redis7_lua_lease_ttl_fencing_and_isolation`（真实 Redis 7 Lua 原子租约 + TTL + Fencing 防过期持锁者覆盖）、`test_tool_receipt_idempotency_prevents_duplicate_side_effects_on_recovery` |

### 3. EAOP Console（`apps/eaop-console`）与 Nginx 实时路由验证

| 检查项 | 执行环境 | 真实结果 |
|---|---|---|
| `npm run typecheck` (`vue-tsc --noEmit`) | 本地 + CI Job `160018323087` | **PASS**（`0` 类型错误） |
| `npm run test` (Vitest) | 本地 + CI Job `160018323087` | **PASS**（`Test Files 5 passed (5)`，`Tests 17 passed (17)`，CI `5.46s`） |
| `npm run build` (`vite build`) | 本地 + CI Job `160018323087` | **PASS**（`2352 modules transformed`，CI `10.52s`） |
| `nginx -t` 语法与配置校验 | CI Job `160018323152`（`eaop-console:ci`） | **PASS**（`syntax is ok` / `test is successful`） |
| `/healthz` 健康探针 | CI Job `160018323152`（独立 Docker 网络实测） | **PASS**（HTTP `200`） |
| 11 条敏感端点阻断（`/metrics`、`/internal/*`、`/{iam,ai,agent}-api/metrics`、`/{iam,ai,agent}-api/(api/v1/)internal/*`） | CI Job `160018323152`（独立 Docker 网络实测） | **PASS**（11/11 全部返回 HTTP `403`） |
| 三路径反代 + Query 透传 + 请求头透传（`/iam-api/`、`/ai-api/`、`/agent-api/`） | CI Job `160018323152`（3 个独立上游 Stub 容器实测） | **PASS**（`Authorization`、`X-Trace-Id`、`X-EAOP-App-Id` 与 `?probe=*` 原样到达对应上游服务） |
| SSE 流式长连接透传（`/ai-api/sse-probe`、`/agent-api/sse-probe`） | CI Job `160018323152` | **PASS**（实时收到 `event: message_start`，无缓冲阻塞） |

---

## 四、Docker 构建验证汇总（诚实区分执行环境）

| 镜像 / 目标 | 本地 Windows 宿主机 | GitHub Actions CI Docker Daemon（Run `51761738853`） | CentOS 虚拟机 |
|---|---|---|---|
| `eaop-ai-api`（`ai/model-gateway/Dockerfile`） | **NOT TESTED**（无本地 Docker Desktop） | **PASS**（`python:3.12-slim-bookworm`，`appuser`，无 `.env`，`shared/iam_sdk` 导入正常） | **NOT TESTED**（未授权） |
| `eaop-agent-api`（`ai/agent-engine/Dockerfile`） | **NOT TESTED**（无本地 Docker Desktop） | **PASS**（`python:3.12-slim-bookworm`，`appuser`，无 `.env`，`shared/iam_sdk` + `langgraph` 导入正常） | **NOT TESTED**（未授权） |
| `eaop-console`（`apps/eaop-console/Dockerfile`） | **NOT TESTED**（无本地 Docker Desktop） | **PASS**（`nginx:1.27-alpine`，`nginx -t` + 3 路径反代 + 11 项 403 + 2 项 SSE 全通过） | **NOT TESTED**（未授权） |

> 注：本阶段新增独立 CI 流水线 `.github/workflows/ci-deploy-readiness.yml`，并在真实 Ubuntu Docker Runner 上执行了全部构建与容器联调，全程未触碰 CentOS 虚拟机。

---

## 五、安全、大文件与受保护目录审计

- **受保护目录与历史迁移零变更**：对比 `develop..HEAD`，`platform/iam/`、`shared/iam_sdk/`、`apps/reconcilex/`、`apps/iam-admin/`、`ai/model-gateway/migrations/`、`ai/agent-engine/migrations/` 改动文件数均为 **`0`**。
- **敏感密钥与大文件扫描**：所有变更文件无真实密码、API Key、JWT 私钥、Fernet 生产主密钥、内网 IP 或大体积二进制文件；`SECRET_HITS = 0`。
- **Dockerfile 安全审计**：
  - M3 与 M4 均锁定 `python:3.12-slim-bookworm`、显式非 root `USER appuser`、配置 `HEALTHCHECK`、使用精准白名单 `COPY` 并配合根 `.dockerignore`。
  - Console 镜像为两阶段构建（Node 22 构建 → `nginx:1.27-alpine` 静态产物），开启 `server_tokens off`、`X-Frame-Options: DENY`、`X-Content-Type-Options: nosniff`。
- **备份与主分支保护**：
  - `E:\ReconcileX` 原始备份目录完整存在且零触碰；
  - `main` 保持 `4298f60`，`develop` 保持 `22de805`，均未执行合并或推送。

---

## 六、部署前剩余风险（需在下一阶段决策与处置）

1. **CentOS 虚拟机根分区磁盘余量（中风险）**：虚拟机根分区当前使用率约 70%（剩余约 10 GB）。M3/M4 共享已缓存的 `python:3.12-slim-bookworm` 基础层，叠加 Python 依赖与 Console 静态产物预计新增约 0.8–1.4 GB；部署后需检查 `df -h /` 保持在 85% 安全红线以下，并严禁使用 `docker system prune`。
2. **共享 PG16 逻辑库与最小权限角色尚未建库（部署前置项）**：虚拟机 `eaop-iam-postgres`（`127.0.0.1:5433`）目前仅含 `eaop_iam`，尚未创建 `eaop_ai` 逻辑库以及 `eaop_ai_owner` / `eaop_ai_app`（均须为 `NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`）。
3. **共享 Redis 7 隔离方案待确认（中风险）**：虚拟机 `eaop-iam-redis`（`127.0.0.1:6380`）当前由 IAM 使用 DB 0（启用 `requirepass` 与 AOF）。部署 M3/M4 时建议采用 `DB 1`（前缀 `eaop:ai:gateway:`）与 `DB 2`（前缀 `eaop:ai:agent:`），并决定是否同步加载独立 Redis ACL 用户文件（若加载 ACL 需确认不中断现网 IAM 连接）。
4. **Console 端口 `8092` 暴露面与内网防火墙**：`apps/eaop-console/docker-compose.yml` 默认绑定 `0.0.0.0:8092:80`（可通过 `EAOP_CONSOLE_BIND_HOST` 控制）；而 `eaop-ai-api`（`127.0.0.1:8095`）与 `eaop-agent-api`（`127.0.0.1:8096`）严格仅绑定回环地址并通过 `eaop_iam_net` 与 Console/IAM 内网互通。
5. **生产 `.env` 密钥与模型上游策略**：虚拟机部署时必须在独立受限目录生成高强度随机数据库密码、MultiFernet 主密钥（`GATEWAY_ENCRYPTION_KEYS`），文件权限设为 `600`；默认保持 `ALLOW_MOCK_PROVIDER=true` 完成首轮联调，待显式授权后再通过页面加密录入真实模型供应商 Key。
6. **容器内 `IAM_BASE_URL` 与 `MODEL_GATEWAY_URL` 配置核对**：虚拟机 Compose 启动时，`.env` 须使用 Docker 内网服务名（`IAM_BASE_URL=http://eaop-iam-api:8090`、`MODEL_GATEWAY_URL=http://eaop-ai-api:8095`），切勿沿用 `.env.example` 中的 `127.0.0.1`。

---

## 七、下一阶段 CentOS 虚拟机正式部署操作清单（待人工授权）

获得明确部署授权后，按以下受控顺序执行（全程零破坏现有 13 个 EAOP 容器、ReconcileX Hybrid 及其他业务容器）：

1. **分支合入与基准核对**
   - 审核并决定是否将 `feature/m3-m4-console-vm-deploy` 合并入 `develop`（再同步至虚拟机部署目录）。
2. **部署前只读复核与强制一致性备份（无有效备份不得变更）**
   - 核对虚拟机 `df -h`、端口 `8092`/`8095`/`8096` 空闲状态、现有容器健康状态。
   - 在虚拟机 `~/backups/phase3_m3_m4_predeploy_<timestamp>/` 下对 `eaop-iam-postgres` 执行一致性 `pg_dump` 备份，生成 SHA256 校验值并验证备份可读。
3. **在 `eaop-iam-postgres` 上增量创建 `eaop_ai` 与非超级用户角色**
   - 创建 `eaop_ai` 逻辑库、`eaop_ai_owner`、`eaop_ai_app`（均配置 `NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`）。
   - 不触碰 `eaop_iam` 库及任何 ReconcileX 数据库。
4. **准备受控 `.env`（权限 `600`，不入 Git）并执行 Alembic 共存迁移**
   - 编写 `ai/model-gateway/.env`（`DATABASE_URL` 指向 `eaop-iam-postgres:5432/eaop_ai`、`REDIS_URL` 指向 `eaop-iam-redis:6379/1`、`IAM_BASE_URL=http://eaop-iam-api:8090`、新生成 `GATEWAY_ENCRYPTION_KEYS`）。
   - 编写 `ai/agent-engine/.env`（`DATABASE_URL` 指向 `eaop_ai`、`REDIS_URL` 指向 `eaop-iam-redis:6379/2`、`MODEL_GATEWAY_URL=http://eaop-ai-api:8095`、`IAM_BASE_URL=http://eaop-iam-api:8090`）。
   - 依次执行 M3 `alembic upgrade head`（`0001_init_model_gateway`）与 M4 `alembic upgrade head`（`0002_init_agent_engine`），随后对 `eaop_ai_app` 授予 `SELECT, INSERT, UPDATE, DELETE` 表级最小权限。
5. **构建并启动 3 个新增容器（独立 Compose 项目，复用 `eaop_iam_net`）**
   - 启动 `eaop-ai-api`（`127.0.0.1:8095`），验证 `/health/ready` 为 `200`。
   - 启动 `eaop-agent-api`（`127.0.0.1:8096`），验证 `/health/live` 与 `/health/ready` 为 `200`。
   - 启动 `eaop-console`（`:8092`），验证 `/healthz` 为 `200`。
6. **实机全链路验收**
   - 验证 `/metrics` 与 `/internal/` 全路径返回 `403`；
   - 使用真实 IAM RS256 令牌通过 `:8092/iam-api/`、`:8092/ai-api/`、`:8092/agent-api/` 跑通登录、模型列表、Mock SSE 流式对话、Agent 创建/执行/Checkpoint 查看、以及跨租户伪造 `X-Tenant-Id` 返回 `403`；
   - 验证现有 `eaop-iam-api`、`eaop-iam-admin`、`reconcilex-api`（`AUTH_MODE=hybrid`）及全部原有容器无任何异常或重启；
   - 复核虚拟机磁盘使用率与容器内存占用。
7. **快速无损回滚预案**
   - 若任一验证异常，仅执行对应新 Compose 项目的 `docker compose stop` / `rm`（严禁 `-v`、严禁删旧容器与卷），现有 IAM 与 ReconcileX 全程不受影响。
