# EAOP Phase 3.5 — C1：Redis 7 稳定性、ACL 持久化与内存预算设计方案

> **适用范围**：EAOP 共享 Redis 7 基础设施（`eaop-iam-redis`）及 M3 Model Gateway（`ai/model-gateway/`）、M4 Agent Engine（`ai/agent-engine/`）  
> **特性分支**：`feature/phase35-redis-reliability`  
> **编制日期**：2026-12-25  
> **生产保护声明**：本阶段对现网 `eaop-iam-redis` **严格只读**，严禁未经维护窗口审批擅自重启或修改配置；全部验证在独立隔离的 Redis 7 测试容器（`eaop-redis-c1-test`，独立网络/卷/端口 `127.0.0.1:6391`）中实测完成。

---

## 一、现网 `eaop-iam-redis` 只读基线核查

于 2026-12-25 对 CentOS 虚拟机 `eaop-iam-redis` 执行只读巡检（`RestartCount` 前后保持 `0`）：

| 巡检维度 | 现网只读观测值 | 风险与差距诊断 |
| --- | --- | --- |
| 镜像与版本 | `redis:7-alpine`（Redis `7.4.11`） | 正常，支持 Redis 7 ACL、AOF、Lua |
| 运行状态与健康 | `running (healthy)`，`RestartCount=0`，运行 `3` 天（`300,138s`） | 稳定运行，不可擅自中断 |
| 端口与网络 | 仅 `127.0.0.1:6380 -> 6379/tcp`，`eaop_iam_net` | 符合最小暴露要求 |
| 持久化配置 | `appendonly=yes`、`appendfsync=everysec`、`save="3600 1 300 100 60 10000"`、`aof_current_size=69,497 B` | RDB+AOF 双持久化健康 |
| 内存与淘汰策略 | `used_memory=1.62M`、`rss=10.56M`、`peak=1.70M`、`maxmemory=0B`、`maxmemory-policy=noeviction`、`Docker MemLimit=0` | **中风险**：缺少 `maxmemory` 上限与容器内存护栏，极端突发流量可能冲击宿主机内存 |
| ACL 持久化 | `config_file=""`、`aclfile=""`；内存存在 `default`、`eaop_ai_gw`、`eaop_ai_agent` 三个用户 | **高风险**：容器重建/重启后 `eaop_ai_gw` 与 `eaop_ai_agent` 将丢失（目前依赖手工执行 `restore_redis_acl.sh`） |
| 实盘 Keyspace | `db0: keys=18, expires=6`（IAM）；`db1: 0`（M3 限流键均已按 TTL 正常过期）；`db2: keys=5, expires=5`（M4 7 天 Fencing 键） | 键空间干净，无无界泄露键 |

---

## 二、ACL 安全架构与边界澄清

### 2.1 安全边界诚实说明

在 Redis 7.4 ACL 机制中，**不能将逻辑分库（DB 0 / DB 1 / DB 2）误认为独立安全边界**：
- Redis 7 ACL 控制的是**命令权限**与**键名前缀模式（`~pattern`）**，不支持对 `SELECT <db>` 参数值做逐库号拦截。
- 因此，EAOP 采用**双层纵深隔离**：
  1. **服务端强制安全边界（Redis 7 ACL Key Prefix + Command Allowlist）**：
     - `eaop_iam_app`（面向后续 IAM 迁移）：仅允许 `~eaop:iam:*` 与 IAM 最小命令集。
     - `eaop_ai_gw`：仅允许 `~eaop:ai:gateway:*`，严格限定 M3 滑动窗口最小命令集（`+ping +select +hello +client|setinfo +zremrangebyscore +zcard +zrange +zadd +incr +incrby +decr +decrby +set +get +del +ttl +pttl +expire +pexpire +multi +exec`），**不包含** `@scripting`/`EVAL` 与任何危险管理命令。
     - `eaop_ai_agent`：仅允许 `~eaop:ai:agent:*`，限定 M4 分布式租约与 Lua 原子脚本最小命令集（`+ping +select +hello +client|setinfo +set +get +del +exists +incr +incrby +decr +decrby +ttl +pttl +expire +pexpire +eval +evalsha +script|load`）。
     - 显式 `-@all` 拒绝全部高危命令：`FLUSHDB`、`FLUSHALL`、`KEYS`、`SCAN`（对 AI 用户禁止）、`CONFIG`、`ACL`、`DEBUG`、`SHUTDOWN`、`SAVE`、`BGSAVE`、`SLAVEOF`、`REPLICAOF`、`MODULE`、`MIGRATE`、`SWAPDB`。
  2. **运维键空间卫生边界（Logical DB Separation）**：
     - `DB 0`：EAOP IAM 安全状态（JTI/SID 吊销、token_version、AuthZ 缓存、登录限流）。
     - `DB 1`：M3 Model Gateway 限流与并发槽位。
     - `DB 2`：M4 Agent Engine 分布式租约、Fencing Token、并发计数与取消信号。

### 2.2 持久化文件方案

标准化交付物位于 `infrastructure/docker/redis-reliability/`：
- `redis.conf`：开启 `appendonly yes`、`appendfsync everysec`、`aof-use-rdb-preamble yes`、`maxmemory 256mb`、`maxmemory-policy noeviction`、`aclfile /usr/local/etc/redis/users.acl`、`protected-mode yes`、`tcp-keepalive 60`。
- `users.acl.template`：全量占位符模板（零明文密码），运维部署时渲染为宿主机 `chmod 600` 只读挂载文件。

---

## 三、内存预算、TTL 与淘汰策略评估（针对 `maxmemory=0B` / `noeviction`）

### 3.1 为什么严禁在共享实例启用 `volatile-*` / `allkeys-*` 淘汰策略

共享 `eaop-iam-redis` 同时承载 **安全吊销态** 与 **分布式互斥锁**：
1. **IAM JWT/Session 吊销键（`eaop:iam:revoked:jti:*`、`eaop:iam:revoked:sid:*`）全部带有 TTL**。若启用 `volatile-lru` 或 `volatile-ttl`，内存承压时 Redis 会静默驱逐未过期吊销键，导致已退出或被封禁的 RS256 令牌重新生效——属于 **P0 认证绕过漏洞**。
2. **M4 分布式运行锁（`eaop:ai:agent:lock:<run_id>`）全部带有 TTL（5s–60s）**。若被内存淘汰，第二个 Worker 将同时抢占同一任务并触发重复外部工具调用副作用。
3. **结论**：共享 `eaop-iam-redis` **必须坚持 `maxmemory-policy noeviction`**（fail-closed，拒绝盲目驱逐安全键），并通过合理 `maxmemory` 上限、严格有界 TTL 与 70%/85% 监控告警保障安全余量。

### 3.2 分业务 Key 级 TTL 与峰值内存预算表

| 业务模块 / DB | Key 模式 | 数据结构 | TTL 策略 | 单 Key 估算 | 当前规模峰值 | 企业中大规模峰值（5 万员工 / 1000 RPS / 10 万 Run/日） |
| --- | --- | --- | --- | --- | --- | --- |
| **IAM (DB 0)** | `eaop:iam:uver:<uid>` | String | 持久（无 TTL） | ~120 B | < 0.01 MB | 50k 用户 ≈ **6.0 MB** |
| **IAM (DB 0)** | `eaop:iam:revoked:{jti,sid}:*` | String | `60s–3600s` | ~130 B | < 0.01 MB | 30k 吊销/时 ≈ **3.9 MB** |
| **IAM (DB 0)** | `eaop:iam:authz:*` | String (JSON) | `300s` | ~1.5 KB | < 0.10 MB | 5k 活跃会话 ≈ **7.5 MB** |
| **IAM (DB 0)** | `eaop:iam:ratelimit:*` | String | `300s` | ~160 B | < 0.01 MB | 10k 失败窗口 ≈ **1.6 MB** |
| **M3 Gateway (DB 1)** | `eaop:ai:gateway:rpm:<scope>` | ZSET | `65s`（`65000ms`） | ~64 B/请求 | < 0.10 MB | 1000 RPS × 60s ≈ **4.5 MB** |
| **M3 Gateway (DB 1)** | `eaop:ai:gateway:tpm:<scope>` | ZSET | `65s`（`65000ms`） | ~72 B/请求 | < 0.10 MB | 1000 RPS × 60s（含 `:adj:`）≈ **8.5 MB** |
| **M3 Gateway (DB 1)** | `eaop:ai:gateway:conc:<scope>` | String | `180s` | ~120 B | < 0.01 MB | 2k 活跃配额维度 ≈ **0.24 MB** |
| **M4 Agent (DB 2)** | `eaop:ai:agent:lock:<run_id>` | String | `5s–60s` | ~140 B | < 0.01 MB | 2k 并发运行 ≈ **0.28 MB** |
| **M4 Agent (DB 2)** | `eaop:ai:agent:conc:*` | String | `max(ttl×3, 300s)` | ~120 B | < 0.01 MB | 5k 维度 ≈ **0.60 MB** |
| **M4 Agent (DB 2)** | `eaop:ai:agent:cancel:<run_id>` | String | `3600s` | ~110 B | < 0.01 MB | 5k 取消信号/时 ≈ **0.55 MB** |
| **M4 Agent (DB 2)** | `eaop:ai:agent:fence:<run_id>` | String | **`604800s`（7 天）** | ~130 B | < 0.01 MB | 1 万 Run/日×7 天 ≈ **9.1 MB**；10 万 Run/日×7 天 ≈ **91.0 MB** |
| **合计数据集** | — | — | 仅 `uver` 无 TTL，AI 键 100% 有界 TTL | — | **~1.62 MB**（实测） | **~42.8 MB**（1 万 Run/日） / **~124.7 MB**（10 万 Run/日） |

### 3.3 推荐内存预算与容量红线

- **推荐 `maxmemory`**：**`256mb`**（覆盖 10 万 Run/日 + 1000 RPS 突发峰值的 **2.0×** 数据集安全余量，且防止单实例失控挤占宿主机 15.65 GB 内存）。
- **推荐 Docker `mem_limit`**：**`512m`**（按 Redis 官方建议保留 `2× maxmemory` 用于 `BGREWRITEAOF` / `BGSAVE` fork 期间的 Copy-on-Write 页面缓冲与内存碎片开销）。
- **告警分级阈值**：
  - Warning：`used_memory / maxmemory >= 70%`（`179 MB`）触发扩容或清理评估。
  - Critical：`used_memory / maxmemory >= 85%`（`218 MB`）触发紧急介入（排查异常大 ZSET 或 `fence` 积压）。
- **中长期演进建议（Phase 4+）**：当 Agent 日运行量超过 5 万次或 Gateway QPS 超过 500 时，拆分独立 `eaop-ai-redis` 容器与 `eaop-iam-redis` 物理隔离，彻底分离安全吊销域与 AI 计算协调域。

---

## 四、应用层代码加固设计（M3 + M4）

基于第一阶段代码审查发现的真实缺陷，实施最小化、向后兼容的专项加固：

1. **M3 `ai/model-gateway/app/routing/rate_limiter.py` & `app/main.py`**：
   - Redis 连接池启用 `socket_keepalive=True`、`health_check_interval=30`、`retry_on_timeout=True`。
   - 新增 `reset_connection()` 与 `check_health()`（真实 `PING` 探活，严禁泄露连接串密码），并在 `acquire()` / `reconcile_actual_tokens()` / `release()` 捕获连接中断时立即清理失效连接池并降级至内存兜底，确保 Redis 重启后**首次请求即可自动重连恢复**，避免二次等待死连接超时。
   - `/health/ready` 真实返回 `redis: "ok" | "degraded" | "in_memory_fallback"`。
   - 严格保持 `eaop_ai_gw` 最小非 Lua 命令集，不引入新特权命令。
2. **M4 `ai/agent-engine/app/runtime/coordinator.py`、`app/services/run_service.py` & `app/main.py`**：
   - Redis 连接池启用 `socket_keepalive=True`、`health_check_interval=30`、`retry_on_timeout=True`，新增 `reset_connection()` 与 `check_health()`，实现断连清理与自动重连恢复。
   - **修复并发计数器误扣缺陷**：`release_run_lease()` 先检查 `_LUA_SAFE_RELEASE` 返回值，仅当 `released == 1`（确为当前持锁 Worker）时才通过原子 `_LUA_SAFE_DECR` 递减租户/Agent 并发计数器，彻底杜绝过期 Worker 误扣活跃 Worker 并发槽位与计数器下溢为负。
   - **增强 Fencing Token 冷重启单调递增保障**：`acquire_run_lease()` 支持 `min_fencing_token: int = 0`（由 `run_service.py` 传入 PG16 已持久化的 `run.fencing_token`），通过原子 Lua 脚本 `_LUA_FENCING_NEXT` 计算 `max(redis_current, floor) + 1` 并写入 7 天有界 TTL，即使 Redis 无 AOF 冷重启也保证 Fencing Token 严格单调递增。
   - `/health/ready` 真实探测 Redis 连通性并返回 `redis: "ok" | "degraded" | "in_memory_fallback"`。

---

## 五、现网 `eaop-iam-redis` 维护窗口变更申请方案（C1 阶段不自动执行）

因现网 `eaop-iam-redis` 同时服务 IAM DB 0（登录态与吊销）及 M3/M4（DB 1/2），持久化挂载 `redis.conf` 与 `users.acl` 需要一次性受控重建容器（预计闪断 `< 5s`），**本阶段严禁擅自执行**，需由运维/项目负责人批准独立维护窗口后按以下标准 SOP 执行：

1. **窗口前只读备份**：执行 `BGSAVE` 并拷贝 `eaop_iam_redis_data` 中 `appendonlydir/` 与 `dump.rdb` 至 `~/backups/redis_acl_migration_<ts>/`（`chmod 700`）并校验 SHA256。
2. **预渲染受控配置**：基于 `infrastructure/docker/redis-reliability/redis.conf` 与 `users.acl.template` 生成宿主机配置目录（`chmod 700`），填入与现网 `.env` 一致的 `default`、`eaop_ai_gw`、`eaop_ai_agent` 强口令（SHA256 哈希格式 `#<sha256>`，避免明文口令落盘）。**实测注意事项**：① Redis 7.4 `aclfile` 解析器不支持 `#` 注释行且须为 LF 换行，每一非空行必须以 `user <name>` 开头；② `redis:7-alpine` 容器内进程以 UID `999` 运行，挂载 `users.acl` 时需保证其位于 `chmod 700` 宿主机保护目录内且文件权限为 `644`（仅含 SHA256 哈希无明文），或在具备 root 维护权限时 `chown 999:999` + `chmod 600`。
3. **只读挂载与受控重建**：更新 `platform/iam/docker-compose.yml` 挂载 `redis.conf:ro` 与 `users.acl:ro`，设置 `mem_limit: 512m`，启动参数改为 `redis-server /usr/local/etc/redis/redis.conf`，执行 `docker compose up -d --no-deps iam-redis`。
4. **窗口后回归验证**：核查 `ACL LIST`、`CONFIG GET maxmemory maxmemory-policy aclfile appendonly`、`INFO keyspace`（DB 0/1/2 完整保留）、IAM `/health/ready`、M3 `/health/ready`、M4 `/health/ready` 全部 `ok`。
5. **回滚预案**：若新配置启动异常，立即切回原 Compose `command` 参数并恢复备份，运行既有 `~/eaop-phase3/scripts/restore_redis_acl.sh` 恢复内存态 ACL。
