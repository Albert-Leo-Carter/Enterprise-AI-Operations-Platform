# EAOP Phase 3 — M3 + M4 + EAOP Console CentOS 虚拟机正式部署验收报告

> **项目名称**：Enterprise AI Operations Platform (EAOP)  
> **GitHub 仓库**：`https://github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform.git`  
> **部署基线分支**：`develop`（部署最终提交 **`0e98dcb`**；`main` 严格维持 **`4298f60`** 未修改）  
> **独立 Compose 项目**：`eaop-phase3`（`eaop-ai-api` `:8095`、`eaop-agent-api` `:8096`、`eaop-console` `:8092`）  
> **部署定位声明**：现有 EAOP 平台的受控上线与实机联调验收，**不代表**已具备完整集团高可用多活/异地灾备生产标准。  
> **验收日期**：2026-12-25  

---

## 0. 总体状态汇总矩阵（严格区分 PASS / FAIL / BLOCKED / NOT TESTED）

| 序号 | 验收阶段 / 项目 | 结论 | 真实核验依据 |
|---|---|---|---|
| 1 | `M3-VM-01` 部署前只读巡检（15 项） | **PASS** | CentOS 7.9.2009、Docker `26.1.4`、Compose `v2.27.1`、根分区可用 `10179M`（`70%`）、13 原容器全健康、`8092/8095/8096` 空闲、IAM JWKS / ReconcileX `/health/ready` / IAM Admin 全 `200` |
| 2 | `M3-VM-02` 一致性备份与恢复可读校验 | **PASS** | `~/backups/eaop_phase3_pre_deploy_20261225_121654Z/`（`chmod 700`）；`eaop_iam.dump` `105K`、`pg_restore --list` `189` 项可读、14/14 文件 `SHA256SUMS` 校验通过、零明文密钥 |
| 3 | `M3-VM-03` PG16 `eaop_ai` 建库与双链迁移 | **PASS** | 独立库 `eaop_ai`、`eaop_ai_owner`/`eaop_ai_app`（`NOSUPERUSER NOBYPASSRLS NOINHERIT`）、M3 `0001` (`alembic_version`) + M4 `0002` (`alembic_version_agent`) 共存、17 业务表全 `FORCE RLS`、52 索引、4 Append-Only 触发器、跨租户与跨库 `eaop_iam` 拒绝 |
| 4 | `M3-VM-04` Redis 7 DB 1/2 最小权限 ACL 隔离 | **PASS** | 零重启 `eaop-iam-redis`（`RestartCount=0`）；创建 `eaop_ai_gw`（DB 1 `~eaop:ai:gateway:*`）与 `eaop_ai_agent`（DB 2 `~eaop:ai:agent:*`）；定位并修复 `redis-py` `INCRBY`/`DECRBY` 协议权限；双向跨前缀、IAM DB 0、`FLUSHDB`/`FLUSHALL`/`KEYS`/`CONFIG` 全部返回 `NOPERM`；DB 1 `10 keys` & DB 2 `10 keys` 全带 TTL 实盘核验 |
| 5 | `M3-VM-05 / 06` 独立 Compose 部署与内网限制 | **PASS** | `eaop-phase3` 按序启动 `eaop-ai-api` → `eaop-agent-api` → `eaop-console` 全部 `healthy`（`RestartCount=0`）；`8095`/`8096` 仅 `127.0.0.1`；`:8092` 仅内网接口 + Nginx L7 内网白名单；11/11 条 `/metrics` 与 `/internal/` 返回 `403` |
| 6 | `M3-VM-07` IAM RS256 实机联调 | **PASS** | JWKS、三层租户登录、Refresh 轮换防重放 `401`、登出吊销 M3/M4 `401`、伪造 `X-Tenant-Id` `403`、总部只读监管切换 读 `200`/写 `403` |
| 7 | `M3-VM-07` Model Gateway 实机联调（**受控 Mock**） | **PASS（MOCK_PROVIDER）** | 供应商/健康检查、MultiFernet 加密掩码 `sk-****9999` 与主密钥轮换、USD+CNY 多币种 `Decimal` 核算、JSON + SSE 流式双模式、Redis DB 1 滑动窗口限流、Append-Only 审计日志 |
| 8 | `M3-VM-07` Agent Engine 实机联调 | **PASS** | 实测捕获并修复 M4 PG16 FORCE RLS `Session.after_begin` 缺陷（`5c449b9` → `0e98dcb`）；跨容器调用真实 `eaop-ai-api:8095`；LangGraph 5 节点拓扑 + 8 个 PG16 检查点、幂等提交、多任务隔离、Redis DB 2 Lua 租约/Fencing、HITL + SoD 禁止自批（`409 SOD_VIOLATION`）、`CANCELLED` 禁止续跑、`FAILED` 与 `recover-stale` |
| 9 | `M3-VM-07` EAOP Console 真实浏览器 8 项验收 | **PASS** | 8/8 项实机浏览器交互与抓包验收全部通过（见第 9 节，记录 2 项轻量 UI 排版待优化项） |
| 10 | `M3-VM-08` 原有 13 容器零回归与日志脱敏扫描 | **PASS** | 原有 13 个 EAOP 容器 `RestartCount=0` 且保持原始启动时间、36 卷与 16 网络完好、ReconcileX/IAM/IAM Admin 全 `200`、3 新容器日志敏感信息泄露数 `0` |
| 11 | `M3-VM-09` 非破坏性回滚方案落盘 | **PASS** | `~/eaop-phase3/scripts/rollback_phase3.sh`（`chmod 700`）已安装并校验 SHA256，严禁 `-v` 与删存量资源 |
| 12 | 真实外部付费大模型上游调用 | **NOT TESTED** | 未配置任何真实付费供应商 API Key；所有模型调用均明确运行于受控 `MOCK_PROVIDER` |
| 13 | 虚拟机/Redis 重启后 ACL 自动持久化 | **NOT TESTED** | 因本阶段禁止修改或重启 `eaop-iam-redis` Compose，当前 ACL 处于内存生效态并配有 `restore_redis_acl.sh`（详见第 5 节与第 15 节） |
| 14 | 合并 `main` 与 M5 Multi-Agent 开发 | **NOT TESTED** | 本阶段明确不授权；`main` 保持 `4298f60` |

---

## 一、Git 版本、实机修复与部署构件校验（SHA256）

- **初始部署基线**：`develop = 95cfcca96dc941f7822f77668a658c248d7793b2`
- **实机联调发现并修复的真实生产 Bug**：
  - 修复分支：`fix/m4-pg16-rls-after-begin`（提交 `5c449b9`）→ `--no-ff` 合并入 `develop`（提交 **`0e98dcb4c4156c023448ab05f643d300712a8f42`**）。
  - **根因**：`ai/agent-engine/app/core/rls.py` 缺少与 M3 对齐的 SQLAlchemy `@event.listens_for(Session, "after_begin")` 监听钩子；在真实 PG16 `FORCE RLS` 下，`session.commit()` 结束事务后紧跟的 `session.refresh(row)` 开启新事务未重绑 `app.current_tenant_id`，导致写入后刷新报错 `InvalidRequestError`。
  - **验证**：补充 PG16 `session.refresh` 回归测试，本地 M4 回归 `16 passed, 2 skipped`（exit `0`），推送 `origin/develop` 后触发 GitHub Actions Run `51788482707`（3/3 Jobs `success`）与 Run `51788482735`（3/3 Jobs `success`，含真实 PG16 + Redis 7 全量回归与 Docker/Nginx 验证）。
- **受保护分支与备份**：`main == origin/main == 4298f60e816d568df119ab3160ce5a4eb67cb9b8`（零变更）；`E:\ReconcileX` 原始备份完好。
- **关键部署文件 SHA256 记录**：
  - `.dockerignore`：`9b84c4b70b42aae6765eebc44c8c26891727281cb34673b6c9694ee715c4e18a`
  - `ai/model-gateway/Dockerfile`：`0c90b52f05114c2aa651857c62835d66f671518d6d8884a4b36b423642076e66`
  - `ai/agent-engine/Dockerfile`：`2ed73018db5e785df869f78ab2b99581f2b172c546271ae81ffa7f8cadee38db`
  - `apps/eaop-console/Dockerfile`：`dbb311e5560a257b444ce925df2ca3913b9203f9e1497a9d0498d611a17453e3`
  - `apps/eaop-console/nginx.conf`：`699787ac6550151c6ad2f7936229141d0e79fb9dd0d842be5e5670c2ba128d47`
  - `~/eaop-phase3/docker-compose.yml`（最终 `0e98dcb` 版）：`47640584827cb1ab4fbd8b9049f9e12e727e250f0450f4c9be4ad2b34f2c83be`
  - `~/eaop-phase3/console-nginx.conf`（叠加内网白名单）：`837e95d5c9fa13f36dde292c0d15be2ce8159a5f44be896d547c9340a588bac1`
  - `~/eaop-phase3/scripts/rollback_phase3.sh`：`d77bbbe4dd05047358386b979a431d9a79435a04c734dcf1160d1bb15c1dd82b`

---

## 二、Docker 镜像构建记录（CentOS 虚拟机实机构建）

全部镜像基于虚拟机本地预缓存的基础镜像层（`python:3.12-slim-bookworm`、`node:22-alpine`、`nginx:1.27-alpine`）构建，采用不可变 Git SHA 版本标签（不使用未经验证的 `latest`）：

| 服务 | 版本化镜像标签 | Image ID | 镜像体积 | 安全基线 | 构建结论 |
|---|---|---|---|---|---|
| Model Gateway | `eaop-ai-api:phase3-95cfcca` | `4a6bc4297fc4` | `266 MB` | 非 root `appuser`（UID `10001`）、零 `.env`、含 `shared/iam_sdk` | **PASS** |
| Agent Engine | `eaop-agent-api:phase3-0e98dcb` | `8e5255a84a29` | `320 MB` | 非 root `appuser`（UID `10001`）、零 `.env`、含 `shared/iam_sdk` + `0e98dcb` RLS 修复 | **PASS** |
| EAOP Console | `eaop-console:phase3-95cfcca` | `00218d0b0804` | `51.2 MB` | `nginx:1.27-alpine` 两阶段构建、Vite `2352 modules`、`nginx -t` 通过 | **PASS** |

---

## 三、三个新增容器运行状态（独立 Compose 项目 `eaop-phase3`）

| 容器名 | 镜像标签 | 运行状态 | 健康状态 | `RestartCount` | 权限与资源限制 | 宿主机端口绑定与网络 |
|---|---|---|---|---|---|---|
| `eaop-ai-api` | `eaop-ai-api:phase3-95cfcca` | `running` | `healthy` | `0` | `user=10001:10001`、`cap_drop=ALL`、`no-new-privileges`、`512m / 1.0 CPU` | `127.0.0.1:8095->8095/tcp`；`eaop_iam_net` |
| `eaop-agent-api` | `eaop-agent-api:phase3-0e98dcb` | `running` | `healthy` | `0` | `user=10001:10001`、`cap_drop=ALL`、`no-new-privileges`、`768m / 1.5 CPU` | `127.0.0.1:8096->8096/tcp`；`eaop_iam_net` |
| `eaop-console` | `eaop-console:phase3-95cfcca` | `running` | `healthy` | `0` | `cap_drop=ALL` + 最小 Nginx 能力、`no-new-privileges`、`128m / 0.5 CPU` | `<VM_LAN_IP>:8092->80/tcp` + `127.0.0.1:8092->80/tcp`（叠加 Nginx L7 内网 CIDR 白名单）；`eaop_iam_net` |

- 内部服务间调用全部走 Docker 内部服务名（`http://eaop-iam-api:8090`、`http://eaop-ai-api:8095`、`http://eaop-agent-api:8096`），严禁通过公网 IP 互通；Console 使用 Docker 内置 DNS `resolver 127.0.0.11` 动态解析三路上游，11/11 条 `/metrics` 与 `/internal/` 路径实测返回 `403`。

---

## 四、PG16 数据库初始化、迁移与最小权限验证结果（PASS）

- **部署前一致性备份**：`/home/reconcilex_ops/backups/eaop_phase3_pre_deploy_20261225_121654Z/`（目录 `700`、文件 `600`），含 `eaop_iam.dump`（`105K`，`pg_restore --list` 验证 `189` 项可读）、无密码元数据 `pg16_globals_no_passwords.sql`、Alembic 版本、脱敏 Compose 与 `SHA256SUMS`（14/14 校验通过）。
- **独立逻辑库与非特权角色**：
  - 新建 `eaop_ai`（`REVOKE ALL FROM PUBLIC`），新建 `eaop_ai_owner` 与 `eaop_ai_app`（均核验 `rolsuper=f, rolcreatedb=f, rolcreaterole=f, rolbypassrls=f, rolinherit=f`）。
  - 建库阶段发现 `psql` `set_config` 回显了首版初始口令后，**立即在启动任何容器前对 `eaop_ai_owner` 与 `eaop_ai_app` 实施了静默密码轮换**（零回显），并将运行时 `.env`（`chmod 600`）严格限定仅持有 `eaop_ai_app`，绝不存放 `eaop_ai_owner` 凭据。
- **双链迁移共存核验**：
  - M3：`alembic_version` = **`0001_init_model_gateway`**（8 张业务表）。
  - M4：`alembic_version_agent` = **`0002_init_agent_engine`**（9 张业务表）。
  - 合计 **17 张业务表 + 2 张版本表**、**52 个索引**、**17/17 表 `ENABLE + FORCE ROW LEVEL SECURITY`**、**4/4 张不可变表绑定 `BEFORE UPDATE OR DELETE` 触发器**。
- **表级纵深授权与实机探针**：
  - `eaop_ai_app` 对 13 张可读写表仅授 `SELECT, INSERT, UPDATE, DELETE`；对 4 张 Append-Only 审计表仅授 `SELECT, INSERT`；对两张 Alembic 版本表**零授权**。
  - 实机回滚探针证明：`TENANT_A_SEES=1`、`TENANT_B_SEES=0`、`UNSET_TENANT_SEES=0`；`eaop_ai_app` `UPDATE ai_model_call_logs` 报错 `permission denied`；`eaop_ai_owner` `UPDATE agent_tool_calls` 被 PG16 触发器拒绝（`strictly append-only`）；`eaop_ai_app` 查询 `eaop_iam.iam_users` 报错 `permission denied for table iam_users`。

---

## 五、Redis 7 DB 1 / DB 2 最小权限 ACL 隔离实测结果（PASS）

- 在**不重启 `eaop-iam-redis`**（`RestartCount=0`，IAM DB 0 全程无损）的前提下，通过 `ACL SETUSER` 创建最小权限独立用户：
  - `eaop_ai_gw`（DB 1，仅允许 `~eaop:ai:gateway:*` 与最小限流命令集 `+ping +select +hello +client|setinfo +zremrangebyscore +zcard +zrange +zadd +incr +incrby +decr +decrby +set +expire +pexpire +multi +exec`）
  - `eaop_ai_agent`（DB 2，仅允许 `~eaop:ai:agent:*` 与最小租约/Lua 命令集 `+ping +select +hello +client|setinfo +set +get +del +exists +incr +incrby +decr +decrby +expire +eval +evalsha +script|load`）
- **实机联调捕获的关键协议细节**：首轮联调核查 Keyspace 时发现 `redis-py` 将 `.incr()`/`.decr()` 编码为 `INCRBY`/`DECRBY`，导致限流与租约静默降级；在严格保持 Key 前缀与危险命令禁令不变的前提下补充 `+incrby +decrby` 并复测通过。
- **隔离实测结果**：
  - `eaop_ai_gw` 访问 `eaop:ai:agent:*`、IAM DB 0 键、`FLUSHDB`、`FLUSHALL`、`KEYS *`、`CONFIG GET` 全部返回 `NOPERM`。
  - `eaop_ai_agent` Lua compare-and-delete 错令牌返回 `0`、正令牌返回 `1`；访问 `eaop:ai:gateway:*`、IAM DB 0 键、`FLUSHDB`、`FLUSHALL`、`KEYS *`、`CONFIG GET` 全部返回 `NOPERM`。
  - E2E 后实盘 Keyspace：`db1: keys=10, expires=10`（全为 `eaop:ai:gateway:{rpm,tpm,conc}:*`），`db2: keys=10, expires=10`（全为 `eaop:ai:agent:{fence,conc,cancel}:*`）。
- **持久化边界说明**：当前 `eaop-iam-redis` 未挂载 `--aclfile`，运行态 ACL 存于内存；已落盘幂等脚本 `~/eaop-phase3/scripts/restore_redis_acl.sh`（`chmod 700`），并建议在下一次计划维护窗口持久化 `users.acl`。

---

## 六、IAM RS256 实机联调结果（PASS）

经 `eaop-console` `/iam-api/` 实机验证：
- **JWKS 发现**：`GET /.well-known/jwks.json` 返回 `200`，活跃 RS256 公钥 `kid=iam-k-20261222-61d33e23`。
- **三层租户登录**：`platform`、`group_hq`、`sub_iso_test` 登录全部 `200`。
- **Refresh 轮换防重放**：`POST /auth/refresh` 轮换成功 `200`，重放旧 Refresh Token 被拦截返回 `401` 并吊销令牌族。
- **令牌吊销生效**：新会话调用 `POST /auth/logout` 后，立即访问 M3 `/ai-api/api/v1/ai/providers` 与 M4 `/agent-api/api/v1/ai/agents` 均返回 **`401`**。
- **防伪造 `X-Tenant-Id`**：携带跨租户伪造 `X-Tenant-Id` 请求 M3 与 M4 均被主动拦截返回 **`403`**。
- **总部监管只读切换**：`group_hq` 切换监管 `sub_iso_test` 后，读取返回 `200`，写入操作返回 **`403`**。
- *(注：存量生产用户动态改权测试未篡改线上 `eaop_iam` 账号角色，已由 IAM/M3/M4 CI 集成测试覆盖。)*

---

## 七、Model Gateway 实机联调结果（PASS — 受控 `MOCK_PROVIDER`）

> **诚实声明**：本阶段所有推理调用均运行于明确标记的受控 `MOCK_PROVIDER`（`provider_type="mock"`），**未连接任何真实付费大模型上游**（真实外部上游标记为 `NOT TESTED`）。

- 供应商注册与健康探测：`200`（`HEALTHY`、`ACTIVE`）。
- API Key 加密与轮换：响应严格脱敏（`sk-****9999`），无明文返回；`POST /api-keys/rotate-master` 主密钥轮换 `200`；`GET /key-audits` 持久化审计记录可见。
- 多模型与路由/配额：注册 `USD` 与 `CNY` 模型、优先级故障切换策略及租户配额；Redis DB 1 滑动窗口键实时落盘。
- JSON + SSE 双模式：`POST /chat/completions`（`stream=false` JSON `200`；`stream=true` `text/event-stream` 完整流式接收 `message_start`、`content_delta` x4、`usage`、`message_complete`）。
- 多币种 `Decimal` 成本与日志：`GET /analytics/usage-cost` 分币种精确统计 `USD` 与 `CNY`（不混加），`eaop_ai.ai_model_call_logs` 实库累计 `42+` 条不可变调用记录；`sub_iso_test` 跨租户列表为 `0`。

---

## 八、Agent Engine 实机联调结果（PASS）

- Agent 注册与版本管理：通过 `/agent-api/` 注册 `ops_copilot_*`（`ALLOW_MOCK_GATEWAY_FALLBACK=false`，严格跨容器调用实时 `eaop-ai-api:8095`），更新配置后版本升级至 `v2`。
- 幂等提交与完整运行：相同 `idempotency_key` 重复提交返回完全一致的 `run_id`；低风险工具调用 `SUCCEEDED`，PG16 写入 `8` 个检查点、`6` 条执行事件、`1` 条工具调用记录与 `5` 节点 LangGraph 拓扑。
- 多任务状态隔离：`auto_start=false` 创建 `READY` 任务并手动 `start` 至 `SUCCEEDED`，两任务检查点集合严格互斥（`isdisjoint=True`）。
- HITL 审批与 SoD 禁止自批：高风险工具触发 `WAITING` 暂停并生成 `PENDING` 审批单；同一发起人尝试自审批被后端拦截返回 **`409 Conflict`（`code: "SOD_VIOLATION"`）**。
- `CANCELLED`、`FAILED` 与恢复接口：`POST /cancel` 置为 `CANCELLED` 后调用 `/resume` 被拒（`409`）；未授权工具调用落盘 `FAILED`；`POST /runs/recover-stale` 返回 `200`。
- 跨租户隔离：`sub_iso_test` 列表为 `0`，按 `run_id` 直查 `group_hq` 任务返回 **`404`**。
- *(注：长时运行主动超时 `TIMEOUT` 由 M4 单元/CI 覆盖，未在实机注入阻塞睡眠。)*

---

## 九、EAOP Console 真实浏览器 8 项专项验收结果（PASS）

通过独立浏览器对 `<CONSOLE_LAN_URL>:8092` 执行真实页面操作与网络抓包核验（宿主机事实核验：`visited_origins` 为目标内网地址、`blocked_origins: none`）：

| 编号 | 验收项 | 结论 | 真实页面与网络核验详情 |
|---|---|---|---|
| **1** | 登录后是否正确显示集团总部身份 | **PASS** | `/login` 显示 `IAM JWKS 就绪 (iam-k-20261222-61d33e23)`；以 `group_hq` / `hq_admin@eaop.internal` 登录后顶部栏显示 `当前租户 EAOP Group HQ (总部)`、右上角显示 `Group HQ Admin · GROUP_ADMIN`、侧边栏底部显示 `EAOP Group HQ · 集团总部 · group_hq · RS256 IAM` |
| **2** | Dashboard 的 KPI 是否来自真实 API（非静态模拟） | **PASS** | 核验全部 12 张 KPI 卡片：**11 张来自真实实时 API**（`orgs/tree` `1 个`、`tenants/subsidiaries` `2 家`、`personnel-changes` `1 单`、`users` `3/3 人`、三服务 `health/ready` `ONLINE`、`agent-observability/summary` `5 (5 活跃)` / `15 次` / `46.67%`、`analytics/usage-cost` `43 次` / `1,980 Tokens` / `0.006144 CNY · 0.011434 USD`），仅 `今日业务处理量` 1 张诚实标注 `— / 待 M7 接入`，零虚构静态数字 |
| **3** | Model Gateway 供应商、模型、调用日志是否正常 | **PASS** | `/ai-platform` 实测加载 `9` 个供应商、`16` 个模型（USD/CNY）、`43` 条调用审计日志与 `9` 个脱敏密钥（`sk-****9999`，零明文暴露） |
| **4** | JSON 和 SSE 两种调用方式是否正常 | **PASS** | 在 `在线推理 / SSE 调测` 选中 `eaop-mock-usd-44ba92`：JSON 模式 `POST /chat/completions` 返回 `200 application/json`（`36 tokens / 0.000278 USD`）；SSE 模式返回 `200 text/event-stream` 并实时渲染 `message_start`、`content_delta` x4、`usage`、`message_complete`（`27 tokens / 0.000195 USD`），明确为受控 `MOCK_PROVIDER` |
| **5** | Agent Workspace 是否能查看真实任务 | **PASS** | `/agents` 实测加载 `5` 个已注册 Agent 与 `15` 条真实运行任务（含 `SUCCEEDED` 7、`WAITING` 3、`FAILED` 2、`CANCELLED` 2、`READY` 1） |
| **6** | LangGraph 拓扑、Checkpoint、执行事件是否正确展示 | **PASS** | 下钻 `SUCCEEDED` 运行记录 `01a2ad4c-c25e-715a-8411-2f40fc45f8a8`：画布正确渲染 `5` 个 LangGraph 节点（`prepare_context` → `reason_model` → `tool_policy_gate` → `execute_tools` → `finalize_run`）及流转边；检查点表格展示 `8` 条 PG16 检查点；执行日志展示 `6` 条事件；工具调用展示 `1` 条 `SUCCEEDED` 记录 |
| **7** | 高风险操作是否出现 HITL 审批界面且禁止自审批 | **PASS** | `/agents` 审批面板展示 `5` 条高风险 `PENDING` 审批单与 `批准并续跑`/`驳回` 按钮；以发起人 `hq_admin@eaop.internal` 点击 `批准并续跑` 后，后端返回 `409 Conflict`，页面弹出 `[SOD_VIOLATION] Separation of Duties violation: run initiator cannot review their own high-risk approval` 错误提示，审批单保持 `PENDING` |
| **8** | 子公司账号是否看不到其他子公司的数据和菜单 | **PASS** | 退出 `group_hq` 后直接以子公司账号 `sub_iso_test` / `admin_iso@sub-iso.internal` 登录：顶部**不显示集团总部切换器**；Dashboard 显示 `下属子公司数量: — (仅总部/平台可见 · 隔离受限)`；`/ai-platform` 供应商/模型/日志均为 **`0`**；`/agents` Agent/任务/审批均为 **`0`**；IAM 接口仅返回 `sub_iso_test` 本租户 `4` 名用户与 `1` 个组织节点，**完全不可见** `group_hq`、`platform` 与 ReconcileX 子公司数据；`/administration` 仅呈现 6 张租户内 IAM 卡片，无跨子公司管理与平台租户管理入口 |

- **如实记录的轻量前端视觉/浏览器待优化项（非阻塞）**：
  1. `/agents` HITL 审批表格在当前视口下右侧固定操作列按钮（`批准并续跑`/`驳回`）与 `拦截原因` 列文字存在轻微视觉重叠。
  2. `sub_iso_test` 长租户名（`EAOP Isolation Test Subsidiary`）在顶部导航栏中折行偏多（建议增加 `white-space: nowrap; text-overflow: ellipsis`）。
  3. `/ai-platform` 存在一条非阻塞浏览器控制台警告：`ResizeObserver loop completed with undelivered notifications.`。

---

## 十、原有 13 个核心容器零回归证明（PASS）

- **13 个原有 EAOP 容器全部运行中、`RestartCount=0` 且 `StartedAt` 保持部署前原时间戳（12 月 21–22 日）零重启**：
  - ReconcileX 9 容器：`reconcilex-postgres`、`reconcilex-redis`、`reconcilex-api`（`AUTH_MODE=hybrid`，`/health/ready` `200`，`users=19`）、4 个 Celery Worker、`reconcilex-celery-beat`、`reconcilex-nginx`（`:8088/healthz` `200`）。
  - EAOP IAM 3 容器：`eaop-iam-postgres`（`eaop_iam`: `14` 用户、`4` 租户）、`eaop-iam-redis`（DB 0 正常）、`eaop-iam-api`（`:8090/health/ready` `200`、JWKS `200`）。
  - IAM Admin 1 容器：`eaop-iam-admin`（`:8091/` `200`）。
- **基础设施与非 EAOP 项目零损伤**：原有 `36` 个 Docker Volumes、`16` 个 Docker Networks、以及 Dify/Weaviate/SearXNG 全部 `7` 个运行中容器完好保留。

---

## 十一、部署后资源占用实测（PASS）

| 指标 | 部署前（`M3-VM-01`） | 部署后（`M3-VM-08`） | 红线评估 |
|---|---|---|---|
| 根分区 `/dev/sda2`（35G） | `23G` 已用 / `10G` 可用（`70%`） | `24G` 已用 / **`9.3G` 可用（`72%`）** | 仅增 `+2%`，远低于 `85%` 红线 |
| 宿主机内存（15G） | `9.7G` 可用 / Swap `0B` | **`9.4G` 可用** / Swap `0B` | 充裕 |
| CPU 负载（4 vCPU） | `0.14, 0.15, 0.20` | `0.24, 0.61, 0.65` | 平稳 |
| 新增 3 容器实占内存 | — | `eaop-ai-api`: `80.45 MiB`（`15.7%`）；`eaop-agent-api`: `110.3 MiB`（`14.4%`）；`eaop-console`: `3.85 MiB`（`3.0%`）；**合计 `194.6 MiB`** | 远低于 `1.4 GiB` 上限 |

---

## 十二、容器日志敏感信息扫描（PASS）

对 `eaop-ai-api`、`eaop-agent-api`、`eaop-console` 全部运行日志执行自动化扫描（匹配 `EAOP_AI_OWNER_PASSWORD`、`EAOP_AI_APP_PASSWORD`、`EAOP_REDIS_GW_PASSWORD`、`EAOP_REDIS_AGENT_PASSWORD`、`GATEWAY_ENCRYPTION_KEYS` 以及 `sk-mock-nonprod-verify`、`Bearer eyJ`、`BEGIN PRIVATE KEY` 正则）：
- **`CONTAINER_LOG_SECRET_LEAKS = 0`**。

---

## 十三、回滚方案（`M3-VM-09` 已落盘）

已安装幂等非破坏性脚本 `~/eaop-phase3/scripts/rollback_phase3.sh`（`chmod 700`）：
1. 逆序停止并移除**仅本次新增**的 3 个容器（`eaop-console` → `eaop-agent-api` → `eaop-ai-api`），**严禁使用 `docker compose down -v`**，不触碰任何存量容器、网络与数据卷。
2. 支持可选参数 `--revoke-redis-acl` 仅移除 `eaop_ai_gw` / `eaop_ai_agent` 两个 ACL 用户，绝不触碰 IAM DB 0 或执行 `FLUSHDB`/`FLUSHALL`。
3. 严禁自动执行 `DROP DATABASE eaop_ai` 或自动 `alembic downgrade`（避免误删已写入的运行与审计数据）；若涉及 `eaop_iam` 紧急恢复，严格依据 `~/backups/eaop_phase3_pre_deploy_20261225_121654Z/RESTORE_RUNBOOK.md` 先在临时校验库 `pg_restore` 核对后再决策。

---

## 十四、未测试项目清单（诚实标记 `NOT TESTED`）

- **真实外部付费大模型供应商上游调用**（OpenAI / Qwen / DeepSeek / Gemini / Claude 真实 API Key 推理与计费）：**`NOT TESTED`**。
- **虚拟机 / `eaop-iam-redis` 重启后 Redis ACL 自动恢复持久化**：**`NOT TESTED`**（当前为内存生效 + 手动/脚本恢复）。
- **多 Worker 高可用故障切换、压测极限与异地灾备**：**`NOT TESTED`**。
- **`develop → main` 正式封版合并**：**`NOT TESTED`**（本阶段未授权）。
- **M5 Multi-Agent 编排**：**`NOT TESTED`**（本阶段未启动）。

---

## 十五、遗留风险与后续建议

1. **Redis 7 ACL 持久化（中风险）**：建议在下次计划维护窗口为 `eaop-iam-redis` 挂载只读 `users.acl` 并配置合理 `maxmemory`，将当前内存生效的 `eaop_ai_gw`/`eaop_ai_agent` 固化为重启持久化配置。
2. **主机防火墙与 Console 访问治理（中风险）**：虚拟机 `firewalld` 仍处于 `not running`；虽然 Console 已绑定内网网卡并启用 Nginx L7 内网 CIDR 白名单，仍建议后续统一纳入企业边界防火墙/安全组策略管理。
3. **两处轻量前端 UI 排版修复（低风险）**：优化 `/agents` HITL 表格列宽/固定操作列重叠问题，以及顶部租户名称过长时的单行省略展示。
4. **生产模型上游接入治理**：接入真实模型供应商密钥前，需先完成预算熔断审批、关闭或按租户管控 `ALLOW_MOCK_PROVIDER`，并通过多主密钥轮换演练验证 MultiFernet 密钥生命周期。
5. **后续推进顺序建议**：待您审阅本验收报告并批准后，可按序推进：① 修复上述 2 处轻量 UI 排版细节；② 审核并将 `develop`（`0e98dcb` + 本验收报告）合并至 `main`；③ 在稳定运行的 M3+M4 基座上正式规划并启动 M5 Multi-Agent Orchestration。
