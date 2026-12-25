# EAOP Phase 3.5 — 阶段 C1：Redis 7 稳定性与 ACL 持久化专项验收报告

> **项目名称**：Enterprise AI Operations Platform（EAOP）  
> **实施阶段**：Phase 3.5 — 阶段 C1（Redis 7 稳定性专项）  
> **特性分支**：`feature/phase35-redis-reliability`（基于 `develop@fb57606` 切出）  
> **代码与配置提交 SHA**：`615dc1f0f9185e395534b95dfdaea8443633bd29`（短哈希 `615dc1f`）  
> **设计方案文档**：`docs/ops/EAOP-REDIS-RELIABILITY-DESIGN.md`  
> **受保护基线核查**：`main == 4298f60`（未触碰）、`develop == fb57606`（未合并）、`E:\ReconcileX` 原始备份完好、`eaop-iam-redis` 全程严格只读（`RestartCount=0`、`StartedAt=2026-12-22T03:05:44Z`）  
> **验收日期**：2026-12-25  
> **总体结论**：**PASS（C1 代码加固、隔离 Redis 7.4.11 容器全项实测、M3/M4 全量回归及实时 Redis 7 集成测试全部通过；现网 `eaop-iam-redis` 持久化挂载切换待审批维护窗口，诚实标记为 `NOT TESTED`）**

---

## 一、安全约束与资产保护核查

| 约束要求 | 核查结果 | 判定 |
| --- | --- | --- |
| 独立特性分支 `feature/phase35-redis-reliability` | 仅修改 M3/M4 Redis 协调层、测试、`infrastructure/docker/redis-reliability/` 及 C1 文档 | **PASS** |
| 禁止修改 `main` / `develop` / 历史 Alembic 迁移 / IAM / ReconcileX / `shared/iam_sdk` | `git diff --name-only develop` 零变更涉及上述受保护路径 | **PASS** |
| 现网 `eaop-iam-redis` 只读、不擅自重启 | 全程只读巡检；C1 结束复核 `RestartCount=0`，`StartedAt` 保持 `2026-12-22T03:05:44Z` | **PASS** |
| 隔离测试容器使用独立网络、卷、端口并干净回收 | 使用 `eaop-redis-c1-test` / `eaop_c1_redis_test_net` / `eaop_c1_redis_test_data` / `127.0.0.1:6391`；测试完成后按显式对象名清理，现网 16 个 EAOP 容器、36 卷、16 网络、72% 磁盘零受扰 | **PASS** |
| 零真实密钥、零明文口令、零内网 IP 提交 | 提交前正则扫描 `C1_SECRET_SCAN=CLEAN`（0 命中） | **PASS** |

---

## 二、现网 `eaop-iam-redis` 只读基线与内存预算结论

### 2.1 只读巡检基线

- **版本与状态**：`redis:7-alpine`（Redis `7.4.11`），`running (healthy)`，`RestartCount=0`，运行 `3` 天（`300,138s`），仅绑定 `127.0.0.1:6380`。
- **持久化现状**：`appendonly=yes`、`appendfsync=everysec`、`save="3600 1 300 100 60 10000"`、`aof_current_size=69,497 B`。
- **内存现状**：`used_memory=1.62M`、`used_memory_rss=10.56M`、`peak=1.70M`、`maxmemory=0B`、`maxmemory_policy=noeviction`、`Docker MemLimit=0`。
- **Keyspace 现状**：`db0: keys=18, expires=6`（IAM）；`db1: 0`（M3 限流键均正常过期）；`db2: keys=5, expires=5`（M4 7 天 Fencing 键）。
- **已识别风险**：① `aclfile` 为空，`eaop_ai_gw`/`eaop_ai_agent` 仅驻留内存；② `maxmemory=0B` 且无容器内存上限。

### 2.2 内存预算与淘汰策略评估结论（详算见 `docs/ops/EAOP-REDIS-RELIABILITY-DESIGN.md`）

1. **淘汰策略必须保持 `noeviction`**：因共享实例承载带 TTL 的 IAM 令牌吊销键（`eaop:iam:revoked:{jti,sid}:*`）与 M4 分布式运行锁（`eaop:ai:agent:lock:*`），若改为 `volatile-lru` / `volatile-ttl` / `allkeys-*`，内存承压时会静默驱逐未过期吊销键或活跃锁，造成 **JWT 吊销绕过与重复工具执行副作用**。
2. **定量峰值评估与推荐上限**：
   - IAM (DB 0)：5 万员工 / 5 千活跃会话峰值 ≈ `19.0 MB`。
   - M3 Gateway (DB 1，TTL `65s–180s`)：1000 RPS 突发窗口峰值 ≈ `13.5 MB`。
   - M4 Agent (DB 2，锁 `5–60s`、并发 `300s`、取消 `3600s`、`fence` 7 天)：1 万 Run/日 ≈ `10.5 MB`；10 万 Run/日 ≈ `93.0 MB`。
   - **推荐配置**：`maxmemory 256mb` + `maxmemory-policy noeviction` + Docker `mem_limit: 512m`（预留 `2×` CoW fork 余量）+ `70%` Warning / `85%` Critical 告警；日均 Run 超 5 万或 QPS 超 500 时独立拆分 `eaop-ai-redis`。
3. **ACL 边界诚实声明**：Redis 7 ACL 强制拦截的是**命令集**与**键前缀（`~eaop:ai:gateway:*`、`~eaop:ai:agent:*`、`~eaop:iam:*`）**；DB 0 / DB 1 / DB 2 属于应用连接层逻辑分库卫生边界，不替代前缀 ACL 安全边界。

---

## 三、代码加固与交付物清单

| 路径 | 类型 | 核心变更 |
| --- | --- | --- |
| `infrastructure/docker/redis-reliability/redis.conf` | 新增 | 生产级 Redis 7 配置（`appendonly yes`、`everysec`、`maxmemory 256mb`、`noeviction`、`aclfile /usr/local/etc/redis/users.acl`） |
| `infrastructure/docker/redis-reliability/users.acl.template` | 新增 | 纯 Redis 7 `aclfile` 语法模板（零注释行、SHA-256 哈希占位符、`default` / `eaop_iam_app` / `eaop_ai_gw` / `eaop_ai_agent` 最小权限集） |
| `infrastructure/docker/redis-reliability/docker-compose.test.yml` | 新增 | 独立隔离 Redis 7 测试栈（`eaop-redis-c1-test`，`127.0.0.1:6391`，独立卷与网络，`mem_limit: 512m`） |
| `infrastructure/docker/redis-reliability/verify_redis_c1.py` | 新增 | 10 项全流程隔离 Redis 7 自动化验证脚本（含真实容器重启与 12 并发竞争） |
| `infrastructure/docker/redis-reliability/README.md` | 新增 | 配置说明与 Redis 7 `aclfile` 语法注意事项 |
| `docs/ops/EAOP-REDIS-RELIABILITY-DESIGN.md` | 新增 | C1 设计、定量内存预算与 `eaop-iam-redis` 维护窗口变更 SOP |
| `ai/model-gateway/app/routing/rate_limiter.py` | 修改 | 启用 `socket_keepalive` / `health_check_interval=30` / `retry_on_timeout`；新增 `reset_connection()`、`check_health()`、`last_backend` 与断连自动清理单次重连恢复 |
| `ai/model-gateway/app/main.py` | 修改 | `/health/ready` 真实探测 Redis `PING` 状态（`ok` / `degraded` / `in_memory_fallback`） |
| `ai/agent-engine/app/runtime/coordinator.py` | 修改 | 启用保活与断连自动重连；修复过期 Worker 释放锁失败仍误扣活跃并发计数器缺陷（仅 `released == 1` 时以原子 `_LUA_SAFE_DECR` 递减）；新增 `_LUA_FENCING_NEXT` 保障冷重启 `min_fencing_token` 单调递增 |
| `ai/agent-engine/app/services/run_service.py` | 修改 | `execute_run()` 调用 `acquire_run_lease()` 时透传 PG16 持久化 `min_fencing_token=int(run.fencing_token or 0)` |
| `ai/agent-engine/app/main.py` | 修改 | `/health/ready` 真实探测 Redis `PING` 状态 |
| `ai/model-gateway/tests/test_rate_limiter.py` | 修改 | 新增断连清理与重连恢复单元测试；增强实时 Redis 7 集成测试与作用域清理 |
| `ai/agent-engine/tests/test_concurrency_and_recovery.py` | 修改 | 新增过期 Worker 并发保护、冷重启 Fencing 下界与健康重连单元测试；增强实时 Redis 7 集成测试（含 8 路并发竞争） |

### 实测捕获并解决的真实工程缺陷

1. **Redis 7.4 `aclfile` 语法陷阱**：首轮隔离容器启动实测暴露 Redis 7.4 `aclfile` 解析器拒绝 `#` 注释行（报 `should start with user keyword followed by the username`）。已立即移除模板中全部注释行、保证纯 LF 换行并补充进维护窗口 SOP，提前避免未来生产窗口启动失败。
2. **M4 过期 Worker 误扣活跃并发计数缺陷**：代码审计发现 `RunCoordinator.release_run_lease()` 原先在 `_LUA_SAFE_RELEASE` 返回 `0`（非持锁者）时仍执行 `decr(concurrency_keys)`。已修复为仅在 `released == 1` 时通过原子 `_LUA_SAFE_DECR` 递减，并在隔离 Redis 7 中实测验证。

---

## 四、独立隔离 Redis 7.4.11 容器实测结果（`verify_redis_c1.py`）

- **执行环境**：CentOS 虚拟机独立容器 `eaop-redis-c1-test`（`redis:7-alpine` 7.4.11，`127.0.0.1:6391`，独立网络 `eaop_c1_redis_test_net`，独立数据卷 `eaop_c1_redis_test_data`，`mem_limit: 512m`）
- **脚本退出码**：**`VERIFY_C1_EXIT=0`**（**10 / 10 PASS，0 FAIL**，耗时 `11s`）

| 编号 | 验证项目 | 关键实测指标 | 判定 |
| --- | --- | --- | --- |
| 01 | `users.acl` 文件持久化与加固配置 | `aclfile=/usr/local/etc/redis/users.acl`，`maxmemory=268435456`（`256mb`），`maxmemory-policy=noeviction`，`appendonly=yes`，`appendfsync=everysec`，加载全部 4 用户 | **PASS** |
| 02 | DB 0 / DB 1 / DB 2 隔离 | `db0_iam=1`，`db1_gw=1`，`db2_agent=1`，`cross_db_leaks=0` | **PASS** |
| 03 | 双向用户与键前缀隔离 | `eaop_ai_gw` ↔ `eaop_ai_agent` ↔ `eaop_iam_app` 跨前缀及无前缀读写 **10 / 10 探针返回 `NOPERM`** | **PASS** |
| 04 | 高危命令拒绝 | `FLUSHDB`、`FLUSHALL`、`KEYS *`、`SCAN`、`CONFIG GET`、`ACL LIST`、`BGSAVE` 及 `eaop_ai_gw` `EVAL` 共 **17 / 17 探针返回 `NOPERM`** | **PASS** |
| 05 | 真实容器重启后 ACL 与 AOF 恢复 | `docker restart eaop-redis-c1-test`（重启 `0.747s` + 就绪 `0.14s`）；4 个 ACL 用户自动重加载，DB 0/1/2 数据经 AOF 完整恢复 | **PASS** |
| 06 | M3 滑动窗口限流与断连重连 | `CLIENT KILL USER eaop_ai_gw` 强制踢断后透明自动重连（`health=ok`，`last_backend=redis`），并发限制与 60s 滑动窗口 RPM 正常拦截 | **PASS** |
| 07 | M4 Lua 租约安全释放与并发计数保护 | `initial_ttl=10s`；伪造 `owner_token` 释放返回 `False`、原锁完好且 `conc_after_stale=1` 未被误扣；合法持锁者释放返回 `True` 且 `conc_after_owner=0` | **PASS** |
| 08 | TTL 自动过期、断连重连与 Fencing 单调递增 | 真实 `pexpire` 到期自动消失；`CLIENT KILL USER eaop_ai_agent` 重连后 Fencing 递增至 `3`；删除 `fence` 键模拟冷重启传 `min_fencing_token=10` 返回 `11`（序列 `[1, 2, 3, 11]`） | **PASS** |
| 09 | 并发竞争与防重复执行 | 12 个并发 Worker 同时抢占同一 `run_id` 租约：**`winners=1`，`conflicts=11`** | **PASS** |
| 10 | 活跃连接池遭遇容器重启后的业务恢复 | 持有连接池的 `GatewayRateLimiter` 与 `RunCoordinator` 经历第 2 次真实 `docker restart`（`0.757s` + `0.096s`）后自动重连；M3 AOF 滑动窗口继续拦截第 3 次请求，M4 Fencing Token 延续递增至 `2` | **PASS** |

---

## 五、M3 & M4 全量自动化回归测试结果（含实时 Redis 7 ACL 集成测试）

在连接实时隔离 Redis 7.4.11（DB 1 `eaop_ai_gw` / DB 2 `eaop_ai_agent`）下执行全量 pytest：

| 模块 | 命令 | 用例统计 | 退出码 | 判定 |
| --- | --- | --- | --- | --- |
| **M3 Model Gateway** (`ai/model-gateway`) | `pytest -v --tb=short`（`AI_REDIS7_TEST_URL=redis://eaop_ai_gw:***@.../1`） | **30 passed, 1 skipped**（耗时 `2.15s`） | `0` | **PASS** |
| **M4 Agent Engine** (`ai/agent-engine`) | `pytest -v --tb=short`（`AI_REDIS7_TEST_URL=redis://eaop_ai_agent:***@.../2`） | **18 passed, 1 skipped**（耗时 `13.52s`） | `0` | **PASS** |

- **Skipped 用例诚实说明**：M3 与 M4 各自唯一 1 条 `SKIPPED` 用例均为 PG16 环境变量门控测试（`AI_PG16_TEST_URL` 未在 C1 阶段设置）；**所有 Redis 7 集成测试与新增 C1 回归测试均为 100% 实跑 PASS**。

---

## 六、未测试项目（NOT TESTED）与现网维护窗口申请

| 项目 | 状态 | 说明 |
| --- | --- | --- |
| 现网 `eaop-iam-redis` 挂载 `redis.conf` + `users.acl` 重启切换 | **NOT TESTED** | 按 C1 强制约束禁止擅自重启现网 `eaop-iam-redis`，已形成完整维护窗口 SOP（见 `docs/ops/EAOP-REDIS-RELIABILITY-DESIGN.md` 第五节），需单独批准维护窗口后执行 |
| CentOS 虚拟机 `eaop-ai-api` / `eaop-agent-api` 镜像重建与上线 | **NOT TESTED** | 属于后续阶段发布，C1 严禁重建现网业务容器 |
| C1 期间 `AI_PG16_TEST_URL` 实库集成重跑 | **NOT TESTED** | C1 未修改任何数据库模型或迁移；PG16 专项将在 C3 与后续回归覆盖 |
| C2 Docker 可靠性 / C3 PG16 备份恢复 / C4 后端可观测性 | **NOT TESTED** | 严格遵循顺序暂停机制，等待授权后再启动 C2 |

---

## 七、剩余风险与运维建议

1. **现网 `eaop-iam-redis` 当前仍处于内存 ACL + `maxmemory=0B` 状态（中风险）**：在批准并执行计划维护窗口前，若宿主机意外断电或重启 `eaop-iam-redis`，仍需执行既有 `~/eaop-phase3/scripts/restore_redis_acl.sh` 恢复 ACL。建议在 Phase 3.5 收尾前安排一次 5 分钟受控维护窗口落盘 `users.acl` 与 `maxmemory 256mb`。
2. **宿主机内核参数告警（低风险）**：隔离容器日志观察到宿主机 `/proc/sys/net/core/somaxconn=128` 且 `vm.overcommit_memory=0`（Redis 发出非致命启动提示）。本阶段严格不修改宿主机 `/etc/sysctl.conf`，后续如进行生产主机 OS 调优可统一评估调整。
3. **高并发扩展规划（架构建议）**：若未来 Agent 运行量超过 5 万/日或网关 QPS 超 500，建议将 `eaop-ai-redis` 从 `eaop-iam-redis` 物理拆分，实现安全吊销域与 AI 限流协调域彻底隔离。

---

## 八、Git 分支与提交记录

- **特性分支**：`feature/phase35-redis-reliability`（推送至 `origin/feature/phase35-redis-reliability`）
- **代码、配置、测试与设计提交 SHA**：`615dc1f0f9185e395534b95dfdaea8443633bd29`（`615dc1f`）
- **本验收报告提交**：紧随代码提交追加于同一特性分支
- **受保护基线**：`develop == fb57606fd6169088184e866c9fd4f90ce9922a30`、`main == 4298f60e816d568df119ab3160ce5a4eb67cb9b8`（均未改动）
