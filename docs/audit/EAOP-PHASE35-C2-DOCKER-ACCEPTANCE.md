# EAOP Phase 3.5 — 阶段 C2：Docker 可靠性专项验收报告

> **项目名称**：Enterprise AI Operations Platform（EAOP）  
> **实施阶段**：Phase 3.5 — 阶段 C2（Docker 可靠性专项：`C2-01 → C2-08`）  
> **特性分支**：`feature/phase35-docker-reliability`（基于 `develop@fb57606` 切出）  
> **基础设施与脚本提交 SHA**：`f61011d77d6fc786de5ef790fe874b1633c3b9e5`（短哈希 `f61011d`）  
> **配套交付文档**：`docs/ops/EAOP-REDIS-PRODUCTION-MAINTENANCE-PLAN.md`（现网 Redis 独立维护窗口方案，待单独授权）  
> **验收日期**：2026-12-26  
> **总体结论**：**PASS（C2-01 至 C2-08 代码/配置/脚本加固、隔离 Docker 全链路实测、全量回归及现网资产零损伤保护核验全部通过；现网 3 个 Phase 3 容器日志轮转重建与现网 Redis 持久化变更未在 C2 执行，诚实标记为 `NOT TESTED`）**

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
