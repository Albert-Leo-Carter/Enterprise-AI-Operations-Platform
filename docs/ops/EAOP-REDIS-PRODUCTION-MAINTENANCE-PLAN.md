# EAOP 现网 `eaop-iam-redis` 持久化与内存治理独立维护窗口方案

> **文档定位**：EAOP 现网共享 Redis 7 容器（`eaop-iam-redis`）从当前「内存态 ACL + `maxmemory=0B`」平滑升级为「只读 `users.acl` 文件持久化 + `maxmemory 256mb` + `noeviction` + 日志轮转」的独立变更实施方案。  
> **当前审批状态**：**待独立授权（PENDING APPROVAL）**。  
> **严格声明**：Phase 3.5 阶段 C1（隔离容器实测）与阶段 C2（Docker 可靠性专项）**均未对现网 `eaop-iam-redis` 执行任何配置修改或重启操作**；C1 隔离验证通过**不等于**现网 Redis 改造已完成。必须取得明确维护窗口授权后，方可按本方案执行。

---

## 一、现网 `eaop-iam-redis` 只读配置基线

基线核查时间：2026-12-25（只读巡检，`RestartCount` 全程保持 `0`）：

| 检查项 | 现网只读基线值 | 目标加固值 | 变更影响 |
| --- | --- | --- | --- |
| 容器与镜像 | `eaop-iam-redis`（`redis:7-alpine`，Redis `7.4.11`） | 保持同一镜像，不升级大版本 | 无协议破坏 |
| 运行状态与时长 | `running (healthy)`，`RestartCount=0`，`StartedAt=2026-12-22T03:05:44Z` | 窗口内受控重建一次（预计中断 `< 5s`） | 短暂连接闪断，IAM/M3/M4 均已具备兜底与自动重连 |
| 网络与端口 | `eaop_iam_net`，仅 `127.0.0.1:6380 -> 6379/tcp` | 保持不变 | 零网络暴露变更 |
| 持久化 | `appendonly=yes`、`appendfsync=everysec`、`save="3600 1 300 100 60 10000"`、`aof_current_size=69,497 B` | 保持 `appendonly yes` + `everysec` + `aof-use-rdb-preamble yes` | 保留既有卷 `eaop_iam_redis_data`，数据零丢失 |
| 内存与淘汰策略 | `used_memory=1.62M`、`rss=10.56M`、`maxmemory=0B`、`maxmemory_policy=noeviction`、`MemLimit=0` | `maxmemory 256mb`、`maxmemory-policy noeviction`、`Docker mem_limit: 512m` | 防止突发流量冲击宿主机内存，保持安全键零驱逐 |
| ACL 持久化 | `config_file=""`、`aclfile=""`（`eaop_ai_gw` / `eaop_ai_agent` 仅存于内存） | 挂载 `redis.conf:ro` 与 `users.acl:ro`（`aclfile /usr/local/etc/redis/users.acl`） | 彻底消除容器/宿主机重启后 ACL 丢失风险 |
| 容器日志轮转 | `LogDriver=json-file`，`LogOpt={}`（无上限） | `json-file`：`max-size=10m`、`max-file=5` | 日志磁盘上限收敛至 `50 MB` |
| 实盘 Keyspace | `db0: 18`（IAM）、`db1: 0`（M3）、`db2: 5`（M4 7 天 Fencing） | 窗口后全部键完整保留 | 零业务清库 |

---

## 二、ACL 持久化挂载方案

1. **宿主机受控配置目录**：
   - 路径：`~/eaop-iam/redis-config/`（目录权限 `chmod 700`）。
   - 配置文件：基于仓库已通过 C1 隔离容器实测验证的 `infrastructure/docker/redis-reliability/redis.conf` 与 `users.acl.template` 渲染。
2. **关键实测安全规范（已在 C1 隔离 Redis 7.4.11 中实证）**：
   - **纯规则语法**：Redis 7.4 `aclfile` 解析器**拒绝 `#` 注释行**且要求 LF 换行，渲染后的 `users.acl` 每一非空行必须严格以 `user <username>` 开头。
   - **SHA-256 哈希落盘**：全部口令采用 `#<sha256_hex>` 形式写入 `users.acl`，**严禁**明文口令落盘。
   - **容器内读取权限**：`redis:7-alpine` 容器内主进程以 UID `999` 运行；挂载只读文件时须将宿主机目录设为 `chmod 700` 并将仅含哈希的 `users.acl` / `redis.conf` 设为 `chmod 644`（或具备 root 权限时 `chown 999:999` + `chmod 600`）。
   - **只读挂载**：在 `platform/iam/docker-compose.yml` 中以 `:ro` 挂载 `/usr/local/etc/redis/redis.conf:ro` 与 `/usr/local/etc/redis/users.acl:ro`，启动命令改为 `["redis-server", "/usr/local/etc/redis/redis.conf"]`。

---

## 三、ACL 权限变更清单

| ACL 用户 | 作用 DB（连接层约定） | 服务端强制 Key 前缀 | 允许最小命令集 | 变更说明与拒绝高危命令 |
| --- | --- | --- | --- | --- |
| `default` | 运维管理与 IAM 过渡兼容 | `~* &*` | `+@all`（复用既有 `REDIS_PASSWORD` 的 SHA-256 哈希） | 保持与现网 `eaop-iam-api` 零修改兼容；待后续阶段切至 `eaop_iam_app` 后可进一步收紧 |
| `eaop_iam_app` | DB 0（未来 IAM 专用） | `~eaop:iam:*` | `+ping +select +hello +client\|setinfo +get +set +setex +del +exists +incr +incrby +expire +ttl +scan +multi +exec` | 新增预置最小权限账户，拒绝 `FLUSHDB`/`FLUSHALL`/`CONFIG`/`ACL`/`EVAL` |
| `eaop_ai_gw` | DB 1（M3 Model Gateway） | `~eaop:ai:gateway:*` | `+ping +select +hello +client\|setinfo +zremrangebyscore +zcard +zrange +zadd +incr +incrby +decr +decrby +set +get +del +ttl +pttl +expire +pexpire +multi +exec` | 与现网内存态兼容并补充只读探测所需的 `+get +del +ttl +pttl`；**拒绝** `EVAL`/`KEYS`/`SCAN`/`FLUSHDB`/`FLUSHALL`/`CONFIG`/`ACL` |
| `eaop_ai_agent` | DB 2（M4 Agent Engine） | `~eaop:ai:agent:*` | `+ping +select +hello +client\|setinfo +set +get +del +exists +incr +incrby +decr +decrby +ttl +pttl +expire +pexpire +eval +evalsha +script\|load` | 与现网内存态兼容并补充 `+ttl +pttl +pexpire` 支持精度租约验证；**拒绝** `KEYS`/`SCAN`/`FLUSHDB`/`FLUSHALL`/`CONFIG`/`ACL`/`BGSAVE` |

> **安全边界提示**：逻辑分库（DB 0/1/2）用于键空间运维卫生；跨业务安全隔离由 Redis 7 ACL 前缀（`~eaop:iam:*`、`~eaop:ai:gateway:*`、`~eaop:ai:agent:*`）在服务端强制执行。

---

## 四、`maxmemory 256mb` 与 `noeviction` 风险评估

1. **为什么严禁改为 `volatile-*` 或 `allkeys-*`**：
   - IAM 令牌吊销键（`eaop:iam:revoked:jti:*`、`eaop:iam:revoked:sid:*`）与 M4 分布式运行锁（`eaop:ai:agent:lock:*`）均携带 TTL。若启用 `volatile-lru`/`volatile-ttl`，内存承压时会静默驱逐未过期吊销键或活跃锁，导致已登出 JWT 重放或双 Worker 重复执行外部工具。
   - 保持 `noeviction`（fail-closed）是安全底线。
2. **容量冗余评估**：
   - 当前实测用量 `1.62 MB`（仅占 `256 MB` 的 `0.63%`）。
   - 5 万用户 / 1,000 RPS 突发 / 10 万 Agent Run/日（7 天 Fencing 键）合计峰值约 `124.7 MB`，`256 MB` 提供 **2.05×** 数据集安全余量。
   - 容器层配置 `mem_limit: 512m` 为 `BGREWRITEAOF` / `BGSAVE` fork 提供 `2×` Copy-on-Write 缓冲。
3. **OOM 触发风险缓释**：
   - 同步接入监控告警：`used_memory / maxmemory >= 70%`（`179 MB`）Warning，`>= 85%`（`218 MB`）Critical。
   - 当 Agent 日运行量超 5 万或 Gateway QPS 超 500 时，拆建独立 `eaop-ai-redis` 物理分离安全域与 AI 协调域。
   - 若万一触达 `256mb` `OOM` 错误，IAM 内存降级与 M3/M4 连接池异常捕获可保证进程不崩溃并快速告警，而非静默放行失效令牌。

---

## 五、配置与数据备份及 SHA256 校验规范

执行变更前（T-15m），在独立目录 `~/backups/redis_maint_<YYYYMMDD_HHMMSSZ>/`（`chmod 700`）保存以下完整备份并生成 `SHA256SUMS`：

1. 触发 `redis-cli BGSAVE` 并等待 `rdb_bgsave_in_progress=0` 且 `rdb_last_bgsave_status=ok`。
2. 只读导出 `eaop_iam_redis_data` 卷中的 `appendonlydir/`（完整 AOF 文件）与 `dump.rdb` 归档为 `eaop_iam_redis_data.tar.gz`（`chmod 600`）。
3. 备份变更前 `platform/iam/docker-compose.yml` 为 `docker-compose.pre-maint.yml`。
4. 备份变更前只读遥测快照（`INFO memory`、`INFO persistence`、`INFO keyspace`、`CONFIG GET *`、脱敏 `ACL LIST`）为 `pre_maint_telemetry.txt`。
5. 校验即将启用的 `redis.conf`、`users.acl` 与所有备份文件生成 `SHA256SUMS` 并执行 `sha256sum -c SHA256SUMS` 确认 100% 校验通过。

---

## 六、维护窗口实施步骤（预计总窗口 10 分钟，Redis 闪断 `< 5s`）

| 阶段 | 时间点 | 操作内容 | 验收门禁 |
| --- | --- | --- | --- |
| **1. 窗口前准备** | T-15m | 通知业务方维护窗口；确认无正在执行的高风险审批或批量迁移；确认 `df -h /` 可用空间 `>= 5 GB` | 前置巡检通过 |
| **2. 备份与校验** | T-10m | 执行第五节完整备份并验证 `sha256sum -c SHA256SUMS`；记录变更前 `db0/db1/db2` 键数量与代表键 | `SHA256SUMS` 100% PASS |
| **3. 预渲染并沙箱预验** | T-5m | 在 `~/eaop-iam/redis-config/` 渲染 `redis.conf` 与 `users.acl`（SHA-256 哈希、纯 `user` 行、LF 换行）；用临时 `--rm` 容器验证 `redis-server /usr/local/etc/redis/redis.conf --test-memory` 或短暂干跑解析零报错 | 零 ACL 语法报错 |
| **4. 受控重建容器** | T0 | 更新 `platform/iam/docker-compose.yml`（挂载只读配置、`mem_limit: 512m`、`json-file 10m×5`）；仅执行 `docker compose up -d --no-deps iam-redis`（**绝不使用 `down -v`**，保留 `eaop_iam_redis_data` 卷） | 新容器 `< 5s` 进入 `healthy` |
| **5. AOF 恢复核验** | T+1m | 核查 `CONFIG GET aclfile maxmemory maxmemory-policy appendonly`、`INFO persistence`（`aof_enabled=1`）、`INFO keyspace`（`db0`/`db2` 既有键完整恢复）与 `ACL LIST`（4 用户自动从文件加载） | 配置、ACL 与 AOF 键 100% 匹配 |
| **6. 三方联调验证** | T+3m | 执行第七节 IAM、M3、M4 三方真实连接与业务探针，并确认 `eaop-iam-redis` 日志无告警、无重启 | 三方探针 100% PASS |
| **7. 观察收尾** | T+5m~T+10m | 持续观察 `docker stats`、`INFO memory`、`eaop-iam-api`/`eaop-ai-api`/`eaop-agent-api` 日志 5 分钟，归档维护记录 | 零报错、窗口关闭 |

---

## 七、IAM、M3、M4 三方连接与 AOF 恢复验证清单

1. **AOF 与 ACL 持久化核验**：
   - `CONFIG GET aclfile` == `/usr/local/etc/redis/users.acl`
   - `CONFIG GET maxmemory` == `268435456`（`256mb`），`CONFIG GET maxmemory-policy` == `noeviction`
   - `INFO persistence`：`aof_enabled:1`，`aof_last_bgrewrite_status:ok`
   - `INFO keyspace`：变更前 `db0` 与 `db2` 全部持久化键数量一致
2. **IAM 验证（DB 0）**：
   - `GET http://127.0.0.1:8090/health/ready` 返回 `200`（`redis: "ok"`）
   - 执行一次受控测试账号登录 → 刷新 → 登出吊销，确认 `eaop:iam:revoked:jti:*` 正常写入 DB 0 且旧令牌立即失效（`401`）
3. **M3 Model Gateway 验证（DB 1，`eaop_ai_gw`）**：
   - `GET http://127.0.0.1:8095/health/ready` 返回 `200`
   - 发起一次受控 Mock 推理请求，确认 DB 1 生成带 TTL 的 `eaop:ai:gateway:{rpm,tpm,conc}:*` 键，且 `eaop_ai_gw` 访问 `eaop:iam:*` / `FLUSHDB` 仍返回 `NOPERM`
4. **M4 Agent Engine 验证（DB 2，`eaop_ai_agent`）**：
   - `GET http://127.0.0.1:8096/health/ready` 返回 `200`
   - 发起一次受控 Agent 只读任务，确认 DB 2 Lua 锁正常获取并安全释放、Fencing Token 严格续增，且 `eaop_ai_agent` 访问 `eaop:ai:gateway:*` / `FLUSHDB` 仍返回 `NOPERM`

---

## 八、失败回滚步骤（RTO `< 60s`，零数据损失）

若步骤 4–6 中任一门禁失败，立即按以下无损流程回滚：

1. 将 `~/backups/redis_maint_<ts>/docker-compose.pre-maint.yml` 还原至 `platform/iam/docker-compose.yml`。
2. 执行 `docker compose up -d --no-deps iam-redis`（保留原有 `eaop_iam_redis_data` 卷，严禁删除卷）。
3. 等待 `eaop-iam-redis` 进入 `healthy` 后，执行既有幂等脚本 `~/eaop-phase3/scripts/restore_redis_acl.sh` 恢复内存态 `eaop_ai_gw` 与 `eaop_ai_agent` ACL 用户。
4. 若怀疑 AOF 文件异常（极低概率），先停止 `eaop-iam-redis`，保留现卷快照副本后用 `~/backups/redis_maint_<ts>/eaop_iam_redis_data.tar.gz` 恢复数据目录并重启。
5. 重新验证 `127.0.0.1:8090/health/ready`、`8095/health/ready`、`8096/health/ready` 全部恢复 `200` 后结束回滚并分析根因。
