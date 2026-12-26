# EAOP Phase 3.5 — 阶段 C2：Docker 可靠性专项验收报告

> **项目名称**：Enterprise AI Operations Platform（EAOP）  
> **实施阶段**：Phase 3.5 — 阶段 C2（Docker 可靠性专项：`C2-01 → C2-08`）  
> **特性分支**：`feature/phase35-docker-reliability`（基于 `develop@fb57606` 切出）  
> **基础设施与脚本提交 SHA**：`f61011d77d6fc786de5ef790fe874b1633c3b9e5`（短哈希 `f61011d`）  
> **配套交付文档**：`docs/ops/EAOP-REDIS-PRODUCTION-MAINTENANCE-PLAN.md`（现网 Redis 独立维护窗口方案，待单独授权）  
> **验收日期**：2026-12-26  
> **并发协调与全项复核状态**：已确认本窗口（`1a4b90f3-4ca8-4868-aed5-7685f1c10c76`）为 C2 唯一主执行窗口（前序并发窗口 `349e12bb-79b2-4c82-9a25-d4c494908b4f` 已转入 `RUN_STATE_IDLE`），完整保留前序提交（`f61011d` / `d5e0eeb` / `b0da575`），并补充完成 **16 个全量 EAOP 容器可靠性架构审查** 与 **C2-T01 至 C2-T08 逐项隔离演练（全部记录前后容器 ID、镜像 SHA、RestartCount、健康状态与资源变化）**。  
> **总体结论**：**隔离环境专项演练全项 PASS（C2-T01～C2-T08 8/8 PASS；C2-01～C2-08 PASS）；现网 16 个 EAOP 容器架构审查识别出 7 项现网待整改项（FAIL，属存量现状，需维护窗口授权整改）；现网配置变更、现网容器重启、真实宿主机重启与合并 `develop`/`main` 严格未执行（NOT TESTED）**

---

## 一、C2 执行范围与五维验证状态矩阵

严格区分 **代码实现 / 自动化测试 / 隔离 Docker 实测 / CentOS 现网只读检查 / CentOS 现网变更部署**：

| 验证维度 | 覆盖范围 | 结论 | 关键核验依据 |
| --- | --- | --- | --- |
| **1. 代码与配置实现** | M3/M4 Compose 日志轮转加固、统一 Phase 3 加固蓝图、`rollback_phase3.sh` 升级（单服务+全量+前置检查+SHA 审计）、隔离测试栈 | **PASS** | 提交 `f61011d`，3 份 Compose `docker compose config -q` 全通过，零敏感信息 |
| **2. 自动化测试回归** | M3 pytest + Redis 7 + Alembic、M4 pytest + Redis 7 + Alembic、Console `vue-tsc` + Vitest + Vite Build | **PASS** | M3 `29 passed, 1 skipped`（exit 0）；M4 `17 passed, 1 skipped`（exit 0）；Console `vue-tsc`/Vitest `5/17`/`vite build` 全 exit 0 |
| **3. 隔离 Docker 实测** | C2-02 日志轮转、C2-03 健康失败/异常崩溃/M4 恢复、C2-06 六容器重建与 PG16/Redis AOF 持久化、C2-07 单服务与全量回滚 | **PASS** | 独立项目 `eaop-c2-test`、`eaop_c2_test_net`、独立卷全项 `PASS`，测后 100% 清理（`C2_LEFTOVERS=0`） |
| **4. CentOS 现网只读检查** | Docker/Compose 版本、33 容器资产、3 个 Phase 3 容器深度巡检、日志敏感扫描、双采样 CPU/内存、端口与 403 探针、现有 `rollback_phase3.sh` 审计 | **PASS** | 现网 16 EAOP + 7 非 EAOP 容器全运行，`RestartCount=0`，日志泄露 `0`，8/8 内部路径 `403` |
| **5. CentOS 现网变更部署** | 将日志轮转配置应用至现网 3 容器、替换现网 `~/eaop-phase3/scripts/rollback_phase3.sh`、现网 `eaop-iam-redis` 持久化改造 | **NOT TESTED** | 按 C2 强制红线严禁未经单独授权重建现网容器或修改现网 Redis，已输出独立维护方案待审批 |

---

## 二、C2-01：Git 与 CentOS Docker 资产基线

### 2.1 Git 基线

- `main == 4298f60e816d568df119ab3160ce5a4eb67cb9b8`（未触碰）
- `develop == fb57606fd6169088184e866c9fd4f90ce9922a30`（未触碰）
- `feature/phase35-redis-reliability == bdef94c30318c2b1c432dd9eae29284b559890ec`（C1 完好保留，含 `EAOP-PHASE35-C1-REDIS-ACCEPTANCE.md`）
- 本阶段分支：`feature/phase35-docker-reliability`（自 `develop@fb57606` 创建）
- 原始备份：`E:\ReconcileX` 完好未触碰

### 2.2 CentOS 虚拟机现网 Docker 基线（只读）

- **Docker Engine**：`26.1.4`（API `1.45`，`linux/amd64`）；**Docker Compose**：`v2.27.1`
- **根分区基线**：`/dev/sda2` 总量 `35G`，已用 `24G`，可用 **`9.3G`（`72%`）**
- **Docker 资源盘点**：Images `37`（`8.777GB`）、Containers `33`（`23` 运行 / `10` 历史已退）、Local Volumes `36`（`3.584GB`）、Networks `16`、Build Cache `307.2MB`
- **Daemon 配置（`/etc/docker/daemon.json`）**：仅配置 `registry-mirrors`，**未配置全局日志轮转**

### 2.3 Phase 3 三个现网容器深度巡检表

| 维度 | `eaop-ai-api` | `eaop-agent-api` | `eaop-console` |
| --- | --- | --- | --- |
| Container ID（前 12 位） | `237c04a8a75e` | `a6d64e530127` | `f20a84b0d61e` |
| 镜像标签与 SHA（前 12 位） | `eaop-ai-api:phase3-95cfcca` (`4a6bc4297fc4`) | `eaop-agent-api:phase3-0e98dcb` (`8e5255a84a29`) | `eaop-console:phase3-95cfcca` (`00218d0b0804`) |
| 启动时间与状态 | `2026-12-25T12:32:57Z` / `running (healthy)` | `2026-12-25T12:58:05Z` / `running (healthy)` | `2026-12-25T12:33:32Z` / `running (healthy)` |
| `RestartCount` / `RestartPolicy` | `0` / `unless-stopped` | `0` / `unless-stopped` | `0` / `unless-stopped` |
| CPU / 内存限额 | `1.0 CPU` / `512 MiB` | `1.5 CPU` / `768 MiB` | `0.5 CPU` / `128 MiB` |
| 稳态 CPU / 内存实占 | `0.19%–0.21%` / `83.51 MiB (16.31%)` | `0.17%–0.18%` / `114.3 MiB (14.88%)` | `0.00%` / `3.965 MiB (3.10%)` |
| 端口映射 | `127.0.0.1:8095->8095` | `127.0.0.1:8096->8096` | `<VM_LAN_IP>:8092->80` + `127.0.0.1:8092->80` |
| 网络与挂载 | `eaop_iam_net`，无宿主机挂载 | `eaop_iam_net`，无宿主机挂载 | `eaop_iam_net`，只读挂载 `console-nginx.conf:ro` |
| 安全配置 | `user=10001:10001`、`CapDrop=ALL`、`no-new-privileges` | `user=10001:10001`、`CapDrop=ALL`、`no-new-privileges` | `CapDrop=ALL` + 最小 Nginx 能力、`no-new-privileges`（worker 降权 `nginx`） |
| 现网日志配置与体积 | `json-file` / **`LogOpt={}`（无上限）** / `81.5 KB (1,206 行)` | `json-file` / **`LogOpt={}`（无上限）** / `68.0 KB (983 行)` | `json-file` / **`LogOpt={}`（无上限）** / `195.9 KB (884 行)` |

---

## 三、C2 配置与脚本修改清单

| 文件路径 | 变更类型 | 说明 |
| --- | --- | --- |
| `ai/model-gateway/docker-compose.yml` | 修改 | 补充 `json-file` 日志轮转（`max-size: 10m`, `max-file: 5`）、非 root `10001:10001`、`cap_drop: [ALL]`、`no-new-privileges`、`cpus: 1.0`、`healthcheck` 与版本化镜像变量 |
| `ai/agent-engine/docker-compose.yml` | 修改 | 补充 `json-file` 日志轮转（`max-size: 10m`, `max-file: 5`）、非 root `10001:10001`、`cap_drop: [ALL]`、`no-new-privileges`、`cpus: 1.5`、`healthcheck` 与版本化镜像变量 |
| `infrastructure/docker/phase3-reliability/docker-compose.phase3.hardened.yml` | 新增 | 统一 Phase 3 三服务加固蓝图（`x-eaop-logging: 10m x 5`、版本化镜像变量 `${AI_API_IMAGE}`/`${AGENT_API_IMAGE}`/`${CONSOLE_IMAGE}`、内网绑定变量化），用于后续授权窗口统一升级现网 |
| `infrastructure/scripts/rollback_phase3.sh` | 新增 | 升级版非破坏性回滚脚本：前置校验、项目白名单守卫（仅允许 `eaop-phase3` 或 `eaop-c2-*`）、`--dry-run`、前后容器 ID 与 Image SHA 审计日志、单服务/全量版本回滚、保留上一版本与当前版本镜像、后置健康等待、兼容 `--mode stop-only` |
| `infrastructure/docker/phase3-reliability/docker-compose.c2-test.yml`、`console-c2-nginx.conf`、`c2_mock_iam.py`、`README.md` | 新增 | 完全隔离的 C2 六容器实测栈（复用本地镜像、独立网络与卷、内置隔离 RS256 JWKS Mock 服务，零触碰现网 IAM/PG16/Redis） |
| `docs/ops/EAOP-REDIS-PRODUCTION-MAINTENANCE-PLAN.md` | 新增 | 现网 `eaop-iam-redis` 独立维护窗口变更与回滚方案（待审批） |

---

## 四、C2-02：日志可靠性与轮转实测结果（PASS）

1. **现网 3 容器日志敏感信息扫描（只读）**：
   - `eaop-ai-api`（`81,546 B / 1,206 行`）：`jwt=0, auth_hdr=0, api_key=0, priv_key=0, env_secret=0, pii=0, tracebacks=0`
   - `eaop-agent-api`（`67,953 B / 983 行`）：`jwt=0, auth_hdr=0, api_key=0, priv_key=0, env_secret=0, pii=0, tracebacks=0`
   - `eaop-console`（`195,898 B / 884 行`）：`jwt=0, auth_hdr=0, api_key=0, priv_key=0, env_secret=0, pii=0, tracebacks=0`
2. **磁盘影响评估**：
   - 现网 `LogOpt={}` 存在无限增长隐患；加固为 `max-size: 10m`、`max-file: 5` 后，单容器磁盘上限严格锁定为 `50 MB`，三容器合计上限 `150 MB`（仅占 `35G` 根分区的 `0.42%`）。
3. **隔离容器日志轮转实测**：
   - 独立容器 `eaop-c2-logrot-test` 配置 `json-file`（`max-size=100k, max-file=3`，理论上限 `300 KB`），连续写入 `6,000` 条编号日志（总计约 `660 KB`）。
   - 实测结果：`RETAINED_BYTES=166,007 B`（`1,523` 行，`FIRST_RETAINED=C2_LOGROT_LINE_4478`，`LAST_RETAINED=C2_LOGROT_LINE_6000`）；最早日志 `C2_LOGROT_LINE_0001` 已被自动轮转回收（`HAS_0001=0`），最新日志通过 `docker logs --tail 5` 正常可读（`HAS_6000=1`）→ **`C2_02_LOG_ROTATION_TEST=PASS`**。
   - 同时在隔离 `eaop-c2-test` 三容器核验 `LogConfig=json-file:{"max-file":"5","max-size":"10m"}` 生效。

---

## 五、C2-03：容器异常恢复与 M4 Agent 状态恢复实测（PASS）

在完全隔离的 `eaop-c2-test` 栈（独立 PG16 `eaop_ai_c2` + 独立 Redis 7 + 隔离 RS256 Mock IAM + M3 + M4 + Console）中完成全部 10 项恢复验证：

| 验证场景 | 实测过程与真实输出 | 判定 |
| --- | --- | --- |
| **连续健康检查失败与恢复** | `eaop-c2-hc-test`（`interval=2s, retries=3`）：`initial=healthy` → 移除探针文件后转为 `unhealthy/streak=3` → 恢复探针文件后自愈为 `healthy/streak=0` | **PASS** |
| **非零异常退出自动重启** | `eaop-c2-crash-test`（`--restart unless-stopped`）模拟进程异常退出 `exit 137`：Docker 自动重启，`status=running, RestartCount=1` | **PASS** |
| **`unless-stopped` 运维停机语义验证** | 实测确认：宿主机显式 `docker kill` 触发手动停止标记（不自动拉起），而容器内 PID 1 退出立即触发 `unless-stopped` 自动重启 | **PASS** |
| **M3 / M4 主进程退出自动恢复** | 向 `eaop-c2-ai-api` 与 `eaop-c2-agent-api` 容器内 PID 1 触发退出：双容器均自动拉起恢复 `running/healthy`，`RestartCount=0 → 1`，`/health/ready` 均恢复 `200`（`database=ok`），PG16/Redis 7 与 M3 推理接口（`HTTP 200`）立即可用 | **PASS** |
| **M4 僵尸 Worker 恢复与 Fencing 递增** | 将已跑完的带工具任务模拟为崩溃僵死（`status=RUNNING, lease_expires_at=-5m`）并触发 `eaop-c2-agent-api` 重启后调用 `POST /runs/recover-stale`：`recovered_count=1`，恢复为 `SUCCEEDED`，`fencing_token` 由 `1 → 2`（Redis `fence=2`） | **PASS** |
| **Checkpoint 保留与工具副作用防重** | `checkpoints_preserved=8`，恢复前后 `agent_tool_calls` 数量严格保持 `[1, 1]` 无重复调用；直调隔离 PG16 上的 `ToolExecutor` 重放同一 `(run_id, step, tool_call_id)` 命中已成功收据（`reused_from_receipt=True`），下游 HTTP 调用严格仅 **`1`** 次 | **PASS** |
| **Redis 租约安全释放** | 恢复完成后查询隔离 Redis 7：`eaop:ai:agent:lock:<run_id>` 为 `None`（`lock_released=true`） | **PASS** |
| **`CANCELLED` 与 `FAILED` 恢复规则** | `CANCELLED` 任务未被 `recover-stale` 误恢复，且直调 `POST /resume` 被拒绝返回 **`HTTP 409`**；`FAILED` 任务（未授权工具导致）在补授工具权限后调用 `POST /resume` 从检查点续跑成功转为 **`SUCCEEDED`** | **PASS** |

---

## 六、C2-04 & C2-05：资源容量、网络与安全隔离核验（PASS）

### 6.1 CPU / 内存 / 磁盘评估

- **CPU**：现网双采样稳态：`eaop-ai-api` `0.19%–0.21%`（限额 `1.0 CPU`）、`eaop-agent-api` `0.17%–0.18%`（限额 `1.5 CPU`）、`eaop-console` `0.00%`（限额 `0.5 CPU`）。注：单次瞬时采样可观测到 ~`44%` 短脉冲，系 15 秒周期 Python 健康探针子进程瞬时启动所致，非持续负载。
- **内存**：现网三容器合计实占 `201.8 MiB`（限额合计 `1,408 MiB`，利用率 `14.3%`）；隔离容器自动重启后实测内存：`eaop-c2-ai-api` `85.38 MiB (16.68%)`、`eaop-c2-agent-api` `106.9 MiB (13.92%)`、`eaop-c2-console` `3.695 MiB (2.89%)`，与重启前一致，无 OOM 与内存泄露迹象。
- **磁盘与三级告警红线**：根分区维持 **`72%`（可用 `9.3 GB`）**，低于 `75%` 预警线、`80%` 高风险线与 `85%` 强制停建红线；应用日志轮转后三容器长期日志上限仅 `150 MB`。

### 6.2 端口、安全与网络隔离（现网只读实测）

- **端口绑定**：`8095`、`8096` 仅监听 `127.0.0.1`（`EXTERNAL_BIND_CHECK_8095_8096=0`）；`8092` 仅绑定内网网卡 + `127.0.0.1` 并叠加 `console-nginx.conf` L7 白名单（`4` 条规则）。
- **容器安全**：三容器均 `Privileged=false`、`CapDrop=ALL`、`no-new-privileges:true`、`DOCKER_SOCK_MOUNTS=0`、`DotEnvInContainer=0`；M3/M4 以非 root `10001:10001` 运行，Console Nginx worker 以非 root `nginx` 运行（后续 P3 可考虑迁移 `nginx-unprivileged:1.27-alpine` 消除 master 进程绑定 80 端口需求）。
- **链路与 403 探针**：`CONSOLE_AI_READY=200`、`CONSOLE_AGENT_READY=200`、`CONSOLE_IAM_JWKS=200`、`M4_TO_M3_INTERNAL=200`、`M4_TO_IAM_INTERNAL=200`、`M3_TO_IAM_INTERNAL=200`；`/metrics`、`/internal/test` 及 `/ai-api/`、`/agent-api/`、`/iam-api/` 下共 **8/8 条内部路径全部返回 `HTTP 403`**。

---

## 七、C2-06：容器重建与数据持久化实测（PASS）

在隔离栈 `eaop-c2-test` 中清晰区分四层生命周期（容器可随时销毁重建、镜像不可变版本化、数据卷独立持久挂载、数据库逻辑库与 AOF 日志独立存活）：

- **重建前快照**：PG16 `eaop_ai_c2` 行数 `providers=2, models=1, call_logs=7, agents=1, runs=3, checkpoints=26, tool_calls=4`；Redis DB 2 写入 `eaop:c2:persist:marker = C2_PERSIST_OK_2026`（AOF `everysec`）。
- **全量销毁并重建**：执行 `docker rm -f` 删除全部 6 个隔离容器（保留 `eaop_c2_pg_data` 与 `eaop_c2_redis_data` 卷），随后 `docker compose up -d` 重新拉起并全部达到 `healthy`。
- **重建后核验**：
  - PG16 行数 **`providers=2, models=1, call_logs=7, agents=1, runs=3, checkpoints=26, tool_calls=4`**（7/7 表 100% 精确一致）。
  - Redis AOF 键返回 **`C2_PERSIST_OK_2026`**（100% 恢复）。
  - 通过重建后的 Console → M3/M4 API 均返回 `200`，成功读取历史供应商与运行记录（`C2_06_API_RECOVERY=PASS`）。

---

## 八、C2-07：加固版 `rollback_phase3.sh` 隔离回滚实测（PASS）

对现网既有 `~/eaop-phase3/scripts/rollback_phase3.sh` 审计发现其仅支持三服务全量停机，缺少前置校验、SHA 审计记录与单服务/版本化镜像回退能力；新建加固版 `infrastructure/scripts/rollback_phase3.sh` 并在隔离栈（`v1` 原镜像 SHA vs 轻量标签 `v2` 候选镜像 SHA）中完成全部 6 项演练：

| 演练场景 | 验证内容与实测结果 | 判定 |
| --- | --- | --- |
| `--dry-run` 前置检查 | 校验 Docker、Compose、项目白名单（拒绝非 `eaop-phase3`/`eaop-c2-*`）、目标镜像存在性并记录快照，容器保持 `v2` 未改动（`RB_DRY_RUN=PASS`） | **PASS** |
| **M3 单服务回滚** | `--service eaop-ai-api` 精确回退 `v2 (e487cb8c93db) → v1 (4a6bc4297fc4)`；`eaop-c2-agent-api` 保持 `v2` 且 `StartedAt` 不变（零连带重启）；`/ai-api/health/ready` 返回 `200`（`RB_SINGLE_M3=PASS`） | **PASS** |
| **M4 单服务回滚** | `--service eaop-agent-api` 精确回退 `v2 (c6e7054fad8f) → v1 (8e5255a84a29)`；`eaop-c2-console` 保持 `v2` 且 `StartedAt` 不变；`/agent-api/health/ready` 返回 `200`（`RB_SINGLE_M4=PASS`） | **PASS** |
| **Console 单服务回滚** | `--service eaop-console` 精确回退 `v2 (76bace202bcc) → v1 (00218d0b0804)`；`/healthz` `200`，`/metrics` `403`（`RB_SINGLE_CONSOLE=PASS`） | **PASS** |
| **三服务整体回滚** | 升回 `v2` 后执行 `--service all` 整体回退至 `v1` 全部 3 个 SHA；IAM+M3+M4+Console 端到端调用 `200`（`RB_FULL_STACK_E2E=PASS`）；3 个 `v2` 镜像全部保留未删除（`RB_PREVIOUS_IMAGES_PRESERVED=PASS`）；`rollback_audit.log` 记录 `27` 行前后 SHA 审计 | **PASS** |
| **紧急 `--mode stop-only`** | 仅停机并移除 3 个 Phase 3 容器，隔离 PG16/Redis 容器、数据卷与网络 100% 保留运行（`RB_STOP_ONLY_SAFE=PASS`） | **PASS** |

---

## 九、C2-08：全量回归、安全扫描与现网资产保护复核

### 9.1 全量自动化回归与语法校验（真实退出码）

| 检查套件 | 命令与范围 | 实测结果 | 退出码 | 判定 |
| --- | --- | --- | --- | --- |
| **M3 Model Gateway** | `pytest -v`（含实时隔离 Redis 7）+ `alembic heads` | **29 passed, 1 skipped**（`1.91s`）；`0001_init_model_gateway (head)` | `0` / `0` | **PASS** |
| **M4 Agent Engine** | `pytest -v`（含实时隔离 Redis 7）+ `alembic heads` | **17 passed, 1 skipped**（`13.41s`）；`0002_init_agent_engine (head)` | `0` / `0` | **PASS** |
| **EAOP Console 前端** | `vue-tsc --noEmit` + `vitest run` + `vite build` | 0 TS errors；**5 passed (5) \| 17 passed (17)**；`2352 modules`（`13.00s`） | `0` / `0` / `0` | **PASS** |
| **Compose YAML 校验** | `docker compose config -q`（3 份加固 Compose） | `PHASE3_COMPOSE_CONFIG=PASS`、`M3_COMPOSE_CONFIG=PASS`、`M4_COMPOSE_CONFIG=PASS` | `0` | **PASS** |

*(注：M3 与 M4 各自唯一 1 条 `SKIPPED` 为 PG16 环境变量门控测试 `AI_PG16_TEST_URL`，C2 未修改任何数据库表或迁移；C2 分支基于 `develop@fb57606`，不包含尚在独立分支中的阶段 B/C1 新增测试。)*

### 9.2 安全扫描结果

- 代码/Compose/脚本敏感信息正则扫描：`C2_INFRA_SECRET_SCAN=CLEAN`（0 命中 API Key / JWT / DB 密码 / Redis 密码 / 私钥 / 内网 IP）。
- 现网 3 镜像 `.env` 排查：`DotEnvInContainer=0`（3/3）。
- 现网 3 容器全量日志敏感字段扫描：0 泄露（3/3）。

### 9.3 现网原有资产保护前后对比核验（100% 零损伤）

| 保护资产 | C2 执行前基线 | C2 清理后实测 | 判定 |
| --- | --- | --- | --- |
| 根分区 `/dev/sda2` | `24G / 35G`（`72%`，可用 `9.3G`） | `24G / 35G`（`72%`，可用 `9.3G`） | **PASS** |
| Docker 数据卷总数 | `36` | **`36`**（含显式清理 2 枚 C2-02 临时匿名卷，零触碰既有卷） | **PASS** |
| Docker 网络总数 | `16` | **`16`** | **PASS** |
| 总容器 / 运行容器数 | `33` / `23` | **`33` / `23`**（`C2_LEFTOVERS=0`） | **PASS** |
| 原有 13 个 EAOP 核心容器 | 全运行，`RestartCount=0` | 全运行，`RestartCount=0`，原始 `StartedAt` 不变（ReconcileX `:8088` / IAM `:8090` / IAM Admin `:8091` 全 `200`） | **PASS** |
| 现网 3 个 Phase 3 容器 | 全 `healthy`，`RestartCount=0` | 全 `healthy`，`RestartCount=0`，原始 `StartedAt` 不变（`:8095` / `:8096` / `:8092` 全 `200`） | **PASS** |
| 现网 `eaop-iam-redis` | `healthy`，`RestartCount=0`，`2026-12-22T03:05:44Z` | `healthy`，`RestartCount=0`，`2026-12-22T03:05:44Z`（零修改） | **PASS** |
| 非 EAOP 项目（Dify/Weaviate/SearXNG） | `7` 个运行中 | **`7`** 个运行中（零触碰） | **PASS** |
| 本地原始备份 `E:\ReconcileX` | 完好 | 完好（`Test-Path = True`） | **PASS** |

---

## 十、未测试项目（NOT TESTED）、剩余风险与下一阶段建议

### 10.1 诚实标记为 `NOT TESTED` 的项目

1. **现网 3 个 Phase 3 容器日志轮转配置上线重建**：`NOT TESTED`（C2 禁止擅自重建现网容器；待审批后使用 `docker-compose.phase3.hardened.yml` 受控滚动重建）。
2. **现网 `~/eaop-phase3/scripts/rollback_phase3.sh` 覆盖更新**：`NOT TESTED`（待审批后同步至宿主机并留存 SHA256）。
3. **现网 `eaop-iam-redis` 持久化 `users.acl` + `maxmemory 256mb` 改造**：`NOT TESTED`（已单独提交 `docs/ops/EAOP-REDIS-PRODUCTION-MAINTENANCE-PLAN.md` 等待独立维护窗口审批）。
4. **C3（PG16 三库备份恢复演练）、C4（后端结构化日志/Prometheus 指标/并发故障演练）、`develop`/`main` 合并、Phase 4 M5**：`NOT TESTED`（严格暂停等待下一步授权）。

### 10.2 剩余风险

1. **现网 3 容器与 `eaop-iam-redis` 日志目前仍为 `LogOpt={}`（中风险）**：在批准维护窗口重建前，需定期监控日志增长与 75% 磁盘预警线。
2. **现网 `eaop-iam-redis` 仍处于内存 ACL + `maxmemory=0B` 状态（中风险）**：见 `EAOP-REDIS-PRODUCTION-MAINTENANCE-PLAN.md`，建议纳入最近计划维护窗口一并解决。
3. **`eaop-console` master 进程使用 `NET_BIND_SERVICE` 绑定 80 端口（低风险）**：worker 已降权为 `nginx` 用户且 `CapDrop=ALL`；后续升级可选用 `nginxinc/nginx-unprivileged:1.27-alpine`（内部 8080 端口）实现全进程非 root。

### 10.3 Git 提交与下一阶段建议

- **特性分支**：`feature/phase35-docker-reliability`（已推送 `origin/feature/phase35-docker-reliability`）
  - 基础设施/Compose/回滚脚本提交：`f61011d77d6fc786de5ef790fe874b1633c3b9e5`（`f61011d`）
  - 配套 Redis 维护方案与本验收报告提交：追加于同一特性分支
- **下一步建议顺序**：审阅本报告与《Redis 独立维护窗口方案》后，按需授权：① 进入 **C3（PG16 三库备份与恢复演练）**；② 择机批准独立维护窗口统一落盘现网 Redis 持久化与 Phase 3 容器日志轮转。

---

## 十一、C2 并发会话协调与既有草稿/提交审查（2026-12-26 主执行窗口核查）

为消除多窗口并发操作同一仓库与 CentOS 虚拟机的冲突风险，主执行窗口（`1a4b90f3-4ca8-4868-aed5-7685f1c10c76`）在启动 `C2-T01 ～ C2-T08` 前严格执行了只读协调与草稿盘点：

1. **会话并发状态核验（`PASS`）**：
   - 通过只读会话状态核查确认，前序会话 `349e12bb-79b2-4c82-9a25-d4c494908b4f` 已于 `2026-12-26 01:19:25 CST` 进入 `RUN_STATE_IDLE`，当前仅本窗口处于 `RUN_STATE_RUNNING`。
   - 前序会话在收尾前已自行清理其测试容器（含 `eaop-c2-redis-reg`）与 `~/eaop-c2-test`，本窗口全程未清理任何归属未明资源，亦未覆盖、删除或重置任何既有文件或提交。
2. **既有 C2 交付物盘点与完成度区分（保留前序提交 `f61011d` / `d5e0eeb` / `b0da575`）**：

| 任务类别 | 具体内容 | 协调时状态 | 说明 |
| --- | --- | --- | --- |
| **已完成（前序窗口提交）** | M3/M4 Compose 加固、`docker-compose.phase3.hardened.yml`、`rollback_phase3.sh`、`docker-compose.c2-test.yml`、Redis 维护方案、`C2-01 ～ C2-08` 报告初稿 | **DONE**（提交 `f61011d` / `d5e0eeb` / `b0da575`，100% 保留） | 仅覆盖 Phase 3 三个容器的重点验证，未覆盖全量 16 个 EAOP 容器审查及部分故障恢复专项 |
| **进行中（协调时）** | 无 | **IDLE** | 虚拟机 `C2_CONTAINERS=0`，无残留测试网络/卷/目录 |
| **未完成（本主窗口补齐）** | ① 现有 16 个运行中 + 3 个一次性 EAOP 容器全维可靠性架构审查；② `/health/ready` 假健康缺陷实证；③ 宿主机乱序冷启动（应用早于 DB/Redis 10s 启动 + Redis ACL 持久化恢复）；④ 32 MiB 显式 OOM 隔离与自动恢复；⑤ `C2-T01 ～ C2-T08` 全项执行前后容器 ID / 镜像 SHA / RestartCount / 健康状态 / 资源变化台账 | **本轮全部补齐并验收（见第十二至十四节）** | 使用独立隔离项目 `eaop-c2-verify`（零重复冲突、测后显式名称回收、零 `prune`） |

---

## 十二、现有 16 个 EAOP 运行容器全维可靠性架构审查（只读实测）

基于 CentOS 虚拟机（`AI100`，Linux `3.10.0-1160.el7.x86_64`，Docker `26.1.4`，Compose `v2.27.1`，`StorageDriver=overlay2`，`CgroupDriver=cgroupfs` cgroup v1，`LiveRestoreEnabled=false`，`docker.service=enabled/active`，`containerd.service=disabled/active`）全量只读 `docker inspect` 与源码审查，逐维判定 **PASS / FAIL / NOT TESTED**：

### 12.1 16 个常驻 EAOP 容器 + 3 个一次性容器现状矩阵（T0 只读基线 `2026-12-25T17:23:39Z`）

| Compose 项目 | 容器名 | Container ID | Image SHA（前 12 位） | 重启策略 / `RC` | 健康检查 | 日志轮转 | 资源限制 (`Mem / CPU / PIDs`) | 启动依赖与关键备注 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `reconcilex` | `reconcilex-postgres` | `78864d2e65fd` | `2124713147eb` | `unless-stopped` / `0` | `healthy` (`pg_isready`, `start_period=0s`) | **无（`{}`）** | **无 / 无 / 无** | 无 |
| `reconcilex` | `reconcilex-redis` | `a680e74948d5` | `4df5c34dc412` | `unless-stopped` / `0` | `healthy` (`redis-cli`, `start_period=0s`) | **无（`{}`）** | **无 / 无 / 无** | 健康探针命令存在明文口令插值风险 |
| `reconcilex` | `reconcilex-api` | `0add17bb9c1d` | `7f792666f282` | `unless-stopped` / `0` | `healthy`（仅 `/health/live`） | **无（`{}`）** | **无 / 无 / 无** | 跨网依赖 `eaop-iam-api`（Hybrid） |
| `reconcilex` | `reconcilex-nginx` | `48c0ebf19b79` | `6769dc3a703c` | `unless-stopped` / `0` | **`none`（缺失）** | **无（`{}`）** | **无 / 无 / 无** | `api:healthy`；`nginx.conf` 静态 `proxy_pass` 无动态 DNS |
| `reconcilex` | `reconcilex-worker-reconcile` | `e6e30ab7eb0e` | `8be00a1e5918` | `unless-stopped` / `0` | **`none`（缺失）** | **无（`{}`）** | `4 GiB` / **无 / 无** | 镜像版本漂移（与 `reconcilex-api` `7f792666f282` 不一致） |
| `reconcilex` | `reconcilex-worker-ai` | `dcac4e174c60` | `8be00a1e5918` | `unless-stopped` / `0` | **`none`（缺失）** | **无（`{}`）** | **无 / 无 / 无** | 镜像版本漂移（`8be00a1e5918`） |
| `reconcilex` | `reconcilex-worker-reverify` | `e03f7230ba57` | `8be00a1e5918` | `unless-stopped` / `0` | **`none`（缺失）** | **无（`{}`）** | **无 / 无 / 无** | 镜像版本漂移（`8be00a1e5918`） |
| `reconcilex` | `reconcilex-worker-ingest` | `ea171e68b6d8` | `8be00a1e5918` | `unless-stopped` / `0` | **`none`（缺失）** | **无（`{}`）** | **无 / 无 / 无** | 镜像版本漂移（`8be00a1e5918`） |
| `reconcilex` | `reconcilex-celery-beat` | `4c5fd37c8c17` | `8be00a1e5918` | `unless-stopped` / `0` | **`none`（缺失）** | **无（`{}`）** | **无 / 无 / 无** | 镜像版本漂移（`8be00a1e5918`） |
| `eaop-iam` | `eaop-iam-postgres` | `3c52f42d1031` | `2124713147eb` | `unless-stopped` / `0` | `healthy` (`pg_isready`, `start_period=0s`) | **无（`{}`）** | **无 / 无 / 无** | 承载 `eaop_iam` 与 `eaop_ai` 双逻辑库 |
| `eaop-iam` | `eaop-iam-redis` | `557b344b8d28` | `4df5c34dc412` | `unless-stopped` / `0` | `healthy` (`redis-cli`, `start_period=0s`) | **无（`{}`）** | **无 / 无 / 无** | ACL 未持久化（C1）；健康探针命令存在口令插值风险 |
| `eaop-iam` | `eaop-iam-api` | `ce0762148d52` | `4719afa11bac` | `unless-stopped` / `0` | `healthy`（仅 `/health/live`） | **无（`{}`）** | **无 / 无 / 无** | 后端 `/health/ready` 支持 `503`，但探针未切至 `/health/ready` |
| `eaop-iam-admin` | `eaop-iam-admin` | `d64cc1cfb5fd` | `41800b1720a3` | `unless-stopped` / `0` | `healthy` (`/healthz`) | **无（`{}`）** | **无 / 无 / 无** | `nginx.conf` 静态 `proxy_pass http://eaop-iam-api:8090/` 无动态 DNS |
| `eaop-phase3` | `eaop-ai-api` | `237c04a8a75e` | `4a6bc4297fc4` | `unless-stopped` / `0` | `healthy`（仅校验 HTTP `200`） | **无（`{}`）** | `512m / 1.0` / **无** | 跨项目依赖 `eaop-iam` PG/Redis/IAM；`/health/ready` 假健康缺陷 |
| `eaop-phase3` | `eaop-agent-api` | `a6d64e530127` | `8e5255a84a29` | `unless-stopped` / `0` | `healthy`（仅校验 HTTP `200`） | **无（`{}`）** | `768m / 1.5` / **无** | `eaop-ai-api:healthy`；`/health/ready` 假健康缺陷 |
| `eaop-phase3` | `eaop-console` | `f20a84b0d61e` | `00218d0b0804` | `unless-stopped` / `0` | `healthy` (`/healthz`) | **无（`{}`）** | `128m / 0.5` / **无** | `eaop-ai-api`、`eaop-agent-api`；已配置 `resolver 127.0.0.11` 动态 DNS |
| *(一次性 ×3)* | `reconcilex-migrate`、`reconcilex-frontend-builder`、`eaop-iam-migrate` | `a322624e56ff` / `9c6f91c1e6c7` / `3fd5df442b29` | `8be00a1e5918` / `93648839f8fc` / `71f5b4aaba31` | `no` / `0` (`Exited 0`) | `none` | 无 | 无 | 一次性迁移/构建容器，按保护规则留存审计 |

### 12.2 六大架构可靠性维度审查判定（严格区分 `PASS / FAIL / NOT TESTED`）

| 审查维度 | 现网判定 | 关键事实与工程缺陷（均基于实机只读与源码核验） |
| --- | --- | --- |
| **1. 容器重启策略** | **PASS** | 16/16 常驻 EAOP 容器均为 `unless-stopped`；3/3 一次性任务为 `no` 且正常 `Exited (0)`；所有 16 个常驻容器 `RestartCount=0`、`OOMKilled=false` |
| **2. 健康检查覆盖与有效性** | **FAIL（现网待整改）** | ① **假健康缺陷（高危，已在 `C2-T01` 实测复现）**：`ai/model-gateway/app/main.py` 与 `ai/agent-engine/app/main.py` 的 `/health/ready` 在 PostgreSQL 断连时仍返回 **`HTTP 200`**（仅 JSON 为 `status: "degraded", database: "error"`），导致仅校验 `r.status==200` 的现网 Compose 探针误判为 `healthy`；② **6/16 容器无 `HEALTHCHECK`**（`reconcilex-nginx` 及 5 个 Celery Worker/Beat）；③ `reconcilex-api` 与 `eaop-iam-api` 的 Docker 探针仅探测 `/health/live` 而未接入其已实现 `503` 的 `/health/ready` |
| **3. 日志轮转与磁盘保护** | **FAIL（现网待整改）** | **0/16** 现网 EAOP 容器配置 `max-size`/`max-file`，且 `/etc/docker/daemon.json` 未配置全局 `log-opts`；根分区 `35G`（当前 `72%`）长期运行存在无界日志写满磁盘风险 |
| **4. 资源限制与抗噪隔离** | **FAIL（现网待整改）** | **12/16** 现网 EAOP 容器无 `mem_limit`、**13/16** 无 `cpus`、**16/16** 无 `pids_limit`；同机非 EAOP 容器（Dify 6 容器 + SearXNG，均 `restart: always`）同样无任何内存/CPU 限额，存在同机 OOM 相互拖垮风险 |
| **5. 启动依赖与宿主机重启恢复** | **FAIL（现网待整改）** | ① 宿主机重启时 `dockerd` 并行拉起全部 `unless-stopped` 容器，**不遵循 Compose `depends_on`**；② 跨项目强依赖：`eaop-phase3` 依赖 `eaop-iam` 的 PG16/Redis/IAM API；③ **与 C1 联动风险**：现网 `eaop-iam-redis` 尚未持久化 `users.acl`，宿主机重启后 `eaop_ai_gw` / `eaop_ai_agent` ACL 用户立即丢失；④ `apps/reconcilex/nginx/nginx.conf` 与 `apps/iam-admin/nginx.conf` 使用静态 `proxy_pass`（无 `resolver 127.0.0.11`），后端重建换 IP 后将持续 502；⑤ `reconcilex-worker-*` 与 `reconcilex-api` 存在镜像漂移；⑥ `LiveRestoreEnabled=false`，重启 `dockerd` 会同时中断全部 33 个容器中的 23 个运行态容器 |
| **6. 安全探针凭据暴露与蓝图改进项** | **FAIL（现网待整改）** | ① `reconcilex-redis` 与 `eaop-iam-redis` 的 `HEALTHCHECK` 将口令插值写入容器命令配置，可通过 `docker inspect` / `docker events` 向 `docker` 组用户暴露（后续维护窗口应改为容器环境变量或挂载只读文件，且不硬编码于探针命令行）；② 后续维护窗口启用 `docker-compose.phase3.hardened.yml` 时，建议一并升级探针为 JSON 校验（`status=="ready" and database=="ok"`）、增加 `pids_limit` 与 `stop_grace_period` |
| **7. 现网变更与真实宿主机 `reboot`** | **NOT TESTED** | 未经独立维护窗口授权，严禁触碰现网配置、现网容器及宿主机重启 |

---

## 十三、隔离环境全项故障演练实测台账（`C2-T01` ～ `C2-T08`，8/8 逐项执行 PASS）

全部演练在完全独立的隔离栈 **`eaop-c2-verify`**（独立网络 `eaop_c2_verify_net`、独立数据卷 `eaop_c2_verify_pg_data` / `eaop_c2_verify_redis_data`、独立回环端口 `127.0.0.1:19433/19392/19090/19095/19096/19092`、复用本地已缓存镜像、零触碰现网任何资产）中逐项完成，**零跳过、零异常、零现网扰动**。隔离栈容器均启用 `json-file (max-size=10m, max-file=5)`、`mem_limit`/`cpus`/`pids_limit`、`stop_grace_period`、JSON 语义校验型 `/health/ready` 探针，以及 C1 规范的只读 `redis.conf` + `users.acl` 持久化配置。

### 13.1 `C2-T01` ～ `C2-T08` 总览判定表

| 编号 | 演练项目 | 判定 | 核心实测指标与验证结论 |
| --- | --- | --- | --- |
| **C2-T01** | 加固配置生效与假健康探针拦截验证 | **PASS** | 6/6 隔离容器 `LogConfig(10m×5)`、`Memory`、`NanoCpus`、`PidsLimit(128/256)`、`StopTimeout(10/15s)`、`RestartPolicy=unless-stopped` 全部生效；停库后实证实测 M3/M4 原始 `/health/ready` 返回 `HTTP 200 + {"status":"degraded","database":"error"}`（复现架构缺陷），而 JSON 语义探针在 **1–3s** 内精准标记 `eaop-c2-verify-ai-api` 与 `eaop-c2-verify-agent-api` 为 `unhealthy(streak=3)`，PG 恢复后 **1–2s** 零干预自愈为 `healthy(streak=0)` |
| **C2-T02** | 容器异常退出（非零 `Exit 137` 与主进程退出）自动恢复 | **PASS** | **T02A**：隔离崩溃容器首启 `os._exit(137)`（`C2_CRASH_BOOT1_EXIT_137`），`unless-stopped` 自动重启后进入 `C2_CRASH_BOOT2_HEALTHY`（4s `healthy`，`RestartCount: 0→1`）；**T02B**：向隔离 M3/M4 容器内 PID 1 触发退出，双容器原地自动重启（容器 ID 与镜像 SHA 不变，`RestartCount: 0→1`），1–4s 恢复 `healthy`，经 Console 反代 `/ai-api/health/ready` 与 `/agent-api/health/ready` 均返回 `HTTP 200` |
| **C2-T03** | 受控 `docker restart` 与 Console 动态 DNS 零重载解析 | **PASS** | 依次对隔离 `ai-api`、`agent-api`、`console` 执行 `docker restart`（均 `1s` 内优雅完成停启，4–5s 恢复 `healthy`）；随后仅 `--force-recreate` 重建 `eaop-ai-api`（容器 ID `42c50ef8ac35 → 9bd004fee544`）而保持 `eaop-console` 零重启（`StartedAt` 不变），6s 后经 Console 代理 `/ai-api/health/ready` 直接返回 `HTTP 200`（零 502） |
| **C2-T04** | 宿主机重启乱序冷启动仿真 + PG16/Redis ACL/AOF 持久化 | **PASS** | 预写入真实 M3 PG16 数据（`providers=1, models=1, call_logs=1`）与 Redis DB1/DB2 ACL 标记键（验证跨前缀 `NOPERM`）；全停 6 容器后故意**先启动 4 个应用/网关容器并静置 12s**（PG16/Redis 仍停机，应用正确进入 `starting/unhealthy`），随后延迟拉起 PG16/Redis。全栈 6 容器全部重新分配了不同桥接子网 IP（`.2↔.6` 等全位移），**无需人工重启任何应用容器**，1–4s 内全栈自愈 `healthy`（`RestartCount=0`）；PG16 行数精确保持 `1/1/1`，Redis 自动从 `users.acl` 重载全部 3 用户、`C2_REBOOT_AOF_OK`/`C2_GW_AOF_OK` 100% 恢复、`FLUSHDB` 与跨前缀读仍返回 `NOPERM`，Console 四路探针全 `HTTP 200` |
| **C2-T05** | `json-file` 日志轮转上限实测 | **PASS** | 隔离容器 `eaop-c2-verify-logrot`（`max-size=100k, max-file=3`）连续输出 `8,000` 行（约 `800 KB`）；实测保留 `156,954 B`（`1,554` 行），首行 `C2_LOGROT_LINE_6447`、末行 `C2_LOGROT_LINE_8000`（`has_0001=0, has_8000=1`），旧日志自动轮转淘汰且最新日志完整可读 |
| **C2-T06** | 内存超限（`32 MiB` OOM）隔离与自动恢复 | **PASS** | **T06A**：一次性容器 `eaop-c2-verify-oom-once`（`--memory 32m --memory-swap 32m`）触发内核 cgroup OOMKill，精准观测 `OOMKilled=true, ExitCode=137`；**T06B**：`unless-stopped` 容器 `eaop-c2-verify-oom-rec` 首启 OOM 被杀后自动重启进入 `C2_OOM_BOOT2_RECOVERED`（4s `healthy`，`RestartCount: 0→1`，稳态 `2.949 MiB / 32 MiB`）；宿主机 Swap 保持 `0 / 4095 MiB`，同栈 6 容器零受扰（`RestartCount=0`） |
| **C2-T07** | `rollback_phase3.sh` 版本化非破坏性回滚全场景演练 | **PASS** | 构建轻量 `v2` 候选镜像（SHA：`ai 690c7fab508c`、`agent a543a1ded875`、`console 882da59b5352`），完整执行 6 项演练：① `--dry-run` 零变更；② 单服务回滚 `eaop-ai-api`（兄弟容器 `StartedAt` 不变）；③ 单服务回滚 `eaop-agent-api`；④ 单服务回滚 `eaop-console`（`/metrics` `403`、`/ai-api` & `/agent-api` `200`）；⑤ 升回 `v2` 后 `--service all` 全栈回退 `v1`，3 枚 `v2` 镜像全部保留未删除、`rollback_audit.log` 记录 `20` 行前后 SHA；⑥ `--mode stop-only` 仅移除 3 个 Phase 3 隔离容器，隔离 PG/Redis/MockIAM/卷/网络 100% 完好 |
| **C2-T08** | 显式名称回收隔离资源与现网 16 容器零影响复核 | **PASS** | 仅按显式名称删除 `eaop-c2-verify-*` 容器、3 枚 `eaop-c2-*:v2` 测试镜像、2 枚测试卷、1 个测试网络与 `~/eaop-c2-verify`（**全程零 `prune`**）；现网复核 `containers=33 (running=23)`、`images=37 (8.777 GB)`、`vols=36`、`nets=16`、`c2_leftovers=0`、根分区 `72%`，**16/16 现网 EAOP 容器 ID/SHA/`StartedAt`/`RestartCount=0` 零变化，7/7 现网健康探针全部 `HTTP 200`** |

### 13.2 `C2-T01` ～ `C2-T08` 逐项前后状态与资源变化明细台账

*(下表严格逐项记录每次演练执行前后的容器 ID、镜像 SHA、RestartCount、健康状态与宿主机/容器资源变化)*

| 演练编号 | 目标容器 | 执行前 (`ID / SHA / RC / Health / Mem`) | 故障中 / 关键中间态 | 执行后 (`ID / SHA / RC / Health / Mem`) | 宿主机与全局资源变化 (`Disk / MemAvail / Swap / Cont / Vol / Net`) |
| --- | --- | --- | --- | --- | --- |
| **C2-T01** | `c2-verify-postgres`<br/>`c2-verify-ai-api`<br/>`c2-verify-agent-api`<br/>`c2-verify-console` | `047658f760a9 / 2124713147eb / RC=0 / healthy / 44.01MiB`<br/>`42c50ef8ac35 / 4a6bc4297fc4 / RC=0 / healthy / 65.37MiB`<br/>`68ee74706568 / 8e5255a84a29 / RC=0 / healthy / 105.6MiB`<br/>`8534e6d69468 / 00218d0b0804 / RC=0 / healthy / 3.527MiB` | PG `exited(0)`；M3/M4 原始 `/health/ready` 返 `HTTP 200 (degraded)`；JSON 探针 1–3s 内将 M3/M4 置为 `unhealthy(streak=3)` | `047658f760a9 / 2124713147eb / RC=0 / healthy / 19.21MiB`<br/>`42c50ef8ac35 / 4a6bc4297fc4 / RC=0 / healthy / 65.7MiB`<br/>`68ee74706568 / 8e5255a84a29 / RC=0 / healthy / 95.82MiB`<br/>`8534e6d69468 / 00218d0b0804 / RC=0 / healthy / 3.598MiB` | Disk `72%→72%` (`9.2G`)；MemAvail `9255→9267 MiB`；Swap `0→0`；Cont `39→39`；Vol `38→38`；Net `17→17` |
| **C2-T02** | `c2-verify-crash` (T02A)<br/>`c2-verify-ai-api` (T02B)<br/>`c2-verify-agent-api` (T02B) | 新建 `d5ffd4fc00a3 / 313cf8f190a1 / RC=0`<br/>`42c50ef8ac35 / 4a6bc4297fc4 / RC=0 / healthy / 65.72MiB`<br/>`68ee74706568 / 8e5255a84a29 / RC=0 / healthy / 95.85MiB` | T02A 首启 `os._exit(137)`；T02B 容器内向 PID 1 发送 `SIGTERM` 退出 | T02A `d5ffd4fc00a3 / 313cf8f190a1 / RC=1 / healthy / 2.938MiB`（测后显式删除）<br/>`42c50ef8ac35 / 4a6bc4297fc4 / RC=1 / healthy / 65.37MiB`<br/>`68ee74706568 / 8e5255a84a29 / RC=1 / healthy / 104.1MiB` | Disk `72%→72%`；MemAvail `9253→9265 MiB`；Swap `0→0`；Cont `39→40→39`；Vol `38→38`；Net `17→17` |
| **C2-T03** | `c2-verify-ai-api`<br/>`c2-verify-agent-api`<br/>`c2-verify-console` | `42c50ef8ac35 / 4a6bc4297fc4 / RC=1 / healthy / 65.37MiB`<br/>`68ee74706568 / 8e5255a84a29 / RC=1 / healthy / 94.76MiB`<br/>`8534e6d69468 / 00218d0b0804 / RC=0 / healthy / 3.633MiB` | 3 服务依次 `docker restart`（各 `1s` 完成）；随后仅重建 `ai-api`（`42c50ef8ac35 → 9bd004fee544`），Console `StartedAt` 不变 | `9bd004fee544 / 4a6bc4297fc4 / RC=0 / healthy / 65.37MiB`<br/>`68ee74706568 / 8e5255a84a29 / RC=0 / healthy / 93.62MiB`<br/>`8534e6d69468 / 00218d0b0804 / RC=0 / healthy / 3.641MiB` | Disk `72%→72%`；MemAvail `9274→9270 MiB`；Swap `0→0`；Cont `39→39`；Vol `38→38`；Net `17→17` |
| **C2-T04** | 全栈 6 容器 (`postgres`, `redis`, `mock-iam`, `ai-api`, `agent-api`, `console`) | 6/6 `running (healthy)`, `RC=0`；PG 行数 `1/1/1`；Redis ACL `3` 用户 + 双 AOF 标记；子网尾段 PG `.6` / RD `.7` / IAM `.5` / AI `.4` / AG `.3` / CO `.2`（首轮前 `.2–.7` 全位移） | 全停 6 容器 → 先启 4 应用/网关 12s（PG/RD `exited`，AI/AG `starting/unhealthy`）→ 延迟拉起 PG/RD | 6/6 `running (healthy)`，**全部 `RC=0`**，零人工重启应用；ID 与 SHA 100% 不变（AI `9bd004fee544/4a6bc4297fc4` `65.57MiB`、AG `68ee74706568/8e5255a84a29` `93.86MiB`、PG `047658f760a9/2124713147eb` `19.99MiB`、RD `b8f0fdb98723/4df5c34dc412` `7.551MiB`）；PG `1/1/1` & Redis ACL/AOF 100% 一致 | Disk `72%→72%`；MemAvail `9220→9237 MiB`；Swap `0→0`；Cont `39→39`；Vol `38→38`；Net `17→17` |
| **C2-T05** | `c2-verify-logrot`（独立验证容器） + 6 隔离栈容器 | 6 隔离栈 `healthy / RC=0`；新建 `7217fa37489a / 313cf8f190a1`（`json-file: 100k×3`） | 持续输出 `8,000` 行（~`800 KB`）后正常 `Exited (0)`；保留 `156,954 B`（`1,554` 行，`6447→8000`） | 显式删除 `7217fa37489a`；6 隔离栈 ID/SHA/Health 零变化，`RC=0` | Disk `72%→72%`；MemAvail `9254→9252 MiB`；Swap `0→0`；Cont `39→40→39`；Vol `38→38`；Net `17→17` |
| **C2-T06** | `c2-verify-oom-once` (T06A)<br/>`c2-verify-oom-rec` (T06B)<br/>+ 6 隔离栈容器 | 6 隔离栈 `healthy / RC=0`；新建 `f95644125f00 / 313cf8f190a1` (`32m`) 与 `76fdf0ed9a01 / 313cf8f190a1` (`32m`, `unless-stopped`) | T06A 触发内核 OOM：`status=exited, oom=true, exit=137`；T06B 首启 OOM 后由 `unless-stopped` 自动拉起 | T06B `76fdf0ed9a01 / 313cf8f190a1 / RC=1 / healthy / 2.949MiB`（测后显式删除 T06A/T06B）；同栈 6 容器 ID/SHA/`StartedAt`/`RC=0` 零受扰 | Disk `72%→72%`；MemAvail `9252→9242 MiB`；Swap `0→0`；Cont `39→40→39`；Vol `38→38`；Net `17→17` |
| **C2-T07** | `c2-verify-ai-api`<br/>`c2-verify-agent-api`<br/>`c2-verify-console`<br/>`c2-verify-{postgres,redis,mock-iam}` | 升至 `v2` 基线：<br/>AI `774a409b0c9d / 690c7fab508c / RC=0 / healthy / 65.36MiB`<br/>AG `1afb64b05bb4 / a543a1ded875 / RC=0 / healthy / 101.4MiB`<br/>CO `e4bde588b668 / 882da59b5352 / RC=0 / healthy / 3.512MiB` | ① `--dry-run` 保持 `v2`；② 单回滚 AI `774a409b0c9d→1626bcd72639` (`4a6bc4297fc4`)；③ 单回滚 AG `1afb64b05bb4→db203693ac5a` (`8e5255a84a29`)；④ 单回滚 CO `e4bde588b668→553a34d9057e` (`00218d0b0804`)；⑤ 再升 `v2` 后 `--service all` 整体回退 `v1`（`cc3d6549bdc6` / `5d0307a24838` / `e2ea7f47e4a4`） | 全栈回滚后 3 服务全 `healthy / RC=0`（AI `65.37MiB`、AG `93.65MiB`、CO `3.527MiB`），3 枚 `v2` 镜像保留；`--mode stop-only` 仅移除 3 应用容器，PG(`047658f760a9`)/RD(`b8f0fdb98723`)/IAM(`3d3ea2d5110d`) 与卷/网 100% 保留运行 | Disk `72%→72%`；MemAvail `9239→9433 MiB`；Swap `0→0`；Images `37→40`（3 枚轻量 `v2`）；Cont `39→36`；Vol `38→38`；Net `17→17` |
| **C2-T08** | 显式回收全部 `eaop-c2-verify` 隔离资源 + 复核现网 16 EAOP 容器 | 回收前：`Cont=36 (Run=26)`, `Images=40`, `Vol=38`, `Net=17`, `c2_verify=3` | 按显式名称移除 3 剩余隔离容器、3 枚 `v2` 镜像、2 枚测试卷、1 测试网及 `~/eaop-c2-verify`（**0 `prune`**） | 回收后：`Cont=33 (Run=23)`, `Images=37 (8.777GB)`, `Vol=36`, `Net=16`, `c2_leftovers=0`；**16/16 现网 EAOP 容器 ID/SHA/`StartedAt`/`RC=0` 全不变，7/7 现网探针 `HTTP 200`** | Disk `72%→72%` (`9.2G` avail)；MemAvail `9595(T0)→9537(T8) MiB`；Swap `0→0`；全量计数与 T0 **100% 精确一致** |

---

## 十四、T0（演练前）vs T8（演练后）现网 16 个 EAOP 容器零扰动对照证明（PASS）

| 序号 | 现网 EAOP 容器 | Container ID（T0 == T8） | Image SHA（T0 == T8） | `RestartCount`（T0 → T8） | 原始 `StartedAt`（T0 == T8） | 实时健康 / 探针状态 | 判定 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `reconcilex-postgres` | `78864d2e65fd` | `2124713147eb` | `0 → 0` | `2026-12-21T07:58:21Z` | `running (healthy)` | **PASS** |
| 2 | `reconcilex-redis` | `a680e74948d5` | `4df5c34dc412` | `0 → 0` | `2026-12-21T07:58:22Z` | `running (healthy)` | **PASS** |
| 3 | `reconcilex-api` | `0add17bb9c1d` | `7f792666f282` | `0 → 0` | `2026-12-22T10:51:40Z` | `running (healthy)` / `:8088/health/ready 200` | **PASS** |
| 4 | `reconcilex-nginx` | `48c0ebf19b79` | `6769dc3a703c` | `0 → 0` | `2026-12-21T13:55:42Z` | `running` | **PASS** |
| 5 | `reconcilex-worker-reconcile` | `e6e30ab7eb0e` | `8be00a1e5918` | `0 → 0` | `2026-12-21T13:52:52Z` | `running` | **PASS** |
| 6 | `reconcilex-worker-ai` | `dcac4e174c60` | `8be00a1e5918` | `0 → 0` | `2026-12-21T13:52:52Z` | `running` | **PASS** |
| 7 | `reconcilex-worker-reverify` | `e03f7230ba57` | `8be00a1e5918` | `0 → 0` | `2026-12-21T13:52:52Z` | `running` | **PASS** |
| 8 | `reconcilex-worker-ingest` | `ea171e68b6d8` | `8be00a1e5918` | `0 → 0` | `2026-12-21T13:52:52Z` | `running` | **PASS** |
| 9 | `reconcilex-celery-beat` | `4c5fd37c8c17` | `8be00a1e5918` | `0 → 0` | `2026-12-21T13:52:52Z` | `running` | **PASS** |
| 10 | `eaop-iam-postgres` | `3c52f42d1031` | `2124713147eb` | `0 → 0` | `2026-12-22T03:33:29Z` | `running (healthy)` | **PASS** |
| 11 | `eaop-iam-redis` | `557b344b8d28` | `4df5c34dc412` | `0 → 0` | `2026-12-22T03:05:44Z` | `running (healthy)` | **PASS** |
| 12 | `eaop-iam-api` | `ce0762148d52` | `4719afa11bac` | `0 → 0` | `2026-12-22T11:37:08Z` | `running (healthy)` / `:8090/health/ready 200` | **PASS** |
| 13 | `eaop-iam-admin` | `d64cc1cfb5fd` | `41800b1720a3` | `0 → 0` | `2026-12-22T12:29:29Z` | `running (healthy)` / `:8091/healthz 200` | **PASS** |
| 14 | `eaop-ai-api` | `237c04a8a75e` | `4a6bc4297fc4` | `0 → 0` | `2026-12-25T12:32:57Z` | `running (healthy)` / `:8095/health/ready 200` | **PASS** |
| 15 | `eaop-agent-api` | `a6d64e530127` | `8e5255a84a29` | `0 → 0` | `2026-12-25T12:58:05Z` | `running (healthy)` / `:8096/health/ready 200` | **PASS** |
| 16 | `eaop-console` | `f20a84b0d61e` | `00218d0b0804` | `0 → 0` | `2026-12-25T12:33:32Z` | `running (healthy)` / `:8092/healthz 200` | **PASS** |

---

## 十五、C2 最终综合分类矩阵（PASS / FAIL / NOT TESTED）与暂停待授权项

| 类别 | 汇总条目 | 结论 |
| --- | --- | --- |
| **PASS** | 并发会话协调与独占确认；现网 16 个常驻 + 3 个一次性 EAOP 容器只读全量盘点；重启策略（16/16 `unless-stopped`）；`C2-01 ～ C2-08` 既有配置/回归/安全扫描；`C2-T01 ～ C2-T08` 全部 8 项隔离故障演练与恢复验证（含假健康拦截、非零崩溃恢复、受控重启与动态 DNS、乱序冷启动与 PG16/Redis ACL/AOF 持久化、日志轮转、32 MiB OOM 隔离恢复、版本化单服务/全栈/停机回滚、显式回收零残留）；T0 vs T8 现网 16 容器 / 36 卷 / 16 网络 / 37 镜像 / 72% 磁盘零扰动复核 | **PASS** |
| **FAIL（现网存量架构缺口，待维护窗口授权整改）** | ① M3/M4 `/health/ready` 断库仍返 `HTTP 200`（假健康风险，已在 `C2-T01` 实证）；② 现网 6/16 容器无 `HEALTHCHECK` 且 `reconcilex-api`/`eaop-iam-api` 探针仅测 `/health/live`；③ 现网 0/16 容器配置日志轮转且 `/etc/docker/daemon.json` 无全局 `log-opts`；④ 现网 12/16 容器无内存上限、13/16 无 CPU 上限、16/16 无 `pids_limit`；⑤ `reconcilex-nginx` 与 `eaop-iam-admin` 使用静态 Nginx `proxy_pass`；⑥ `reconcilex-worker-*` 存在镜像漂移（`8be00a1e5918`）；⑦ `reconcilex-redis` 与 `eaop-iam-redis` 健康探针命令存在明文口令插值暴露风险 | **FAIL（待授权维护窗口整改）** |
| **NOT TESTED（未授权严禁执行项）** | 现网 16 个 EAOP 容器重建或配置变更；`/etc/docker/daemon.json` 变更与 `dockerd` 重启；现网 `eaop-iam-redis` 持久化 `users.acl` 切换；真实 CentOS 宿主机 `reboot`；合并 `develop` / `main`；启动 C3 / C4 / M5 | **NOT TESTED** |

**C2 专项现正式暂停，严守现网零变更与分支隔离红线，等待您审阅本报告后的下一步授权指令。**
