# EAOP Phase 3.5 — C3-07 PostgreSQL 16 恢复库与 M3 / M4 业务回归验收报告

> **阶段编号**：EAOP Phase 3.5 — `C3-07`（严格按 `C3-07-01 → C3-07-08` 顺序执行完毕并暂停）
> **Git 分支**：`feature/phase35-pg16-reliability`（完整保留 C3-02 至 C3-06 全部提交，未触碰 `develop`、`main`、C2R 独立 Worktree 与 `E:\ReconcileX` 原始备份）
> **验收日期**：2026-12-27（UTC）
> **总体结论**：**C3-07 八项子任务、全隔离恢复库 + Redis 7 + M3 Model Gateway + M4 Agent Engine 全链路 HTTP/SSE 业务回归、Alembic 版本兼容、FORCE RLS/Append-Only/SoD 门禁、事务回滚、断连自动重连、58 项自动化测试、安全扫描及现网 16 容器零扰动核验全部 `PASS`（`0 FAIL`、`0 BLOCKED`）**；**真实商业 LLM 上游**、**`C3-08`（C3 总验收）** 及 **现网生产数据库/服务变更** 均明确标记为 **`NOT TESTED`**，现已停止等待人工审核与 `C3-08` 单独授权。

---

## 一、C3-07 执行结论矩阵（`PASS / FAIL / NOT TESTED / BLOCKED`）

| 阶段 / 项 | 验证内容 | 核心实测结果与退出码 | 结论 |
| :---: | --- | --- | :---: |
| `C3-07-01` | 执行前只读基线检查 | `feature/phase35-pg16-reliability@d40c13f` 与远端 `0 0` 同步；C2R (`b271cff`)、`E:\ReconcileX` 完好；C3-03/04/05/06 历史归档 `SHA256SUMS` 全通过；VM 剩余 `9.4G`（`72%`）、端口 `15440/16381/18095/18096` 空闲、4 份镜像均本地缓存、锁定 `C3-07-T0` 16 容器基线 | **PASS** |
| `C3-07-02` | 搭建全隔离恢复库与 M3/M4 环境 | 从 C3-03 只读物理基础备份 `pg_verifybackup` 验证通过后拉起非 root `eaop-c3-pg-reg`（`false\|off`）、`eaop-c3-redis-reg`（DB 1/2）、`eaop-c3-jwks-reg`（临时 RS256 JWKS，零接触现网 IAM）、`eaop-c3-m3-api` 与 `eaop-c3-m4-api`，五容器 `13,727 ms` 内全部 `healthy` | **PASS** |
| `C3-07-03` | Alembic 版本兼容与角色权限 | 只读 `alembic current` 确认 M3 `0001_init_model_gateway (head)`、M4 `0002_init_agent_engine (head)`（零生产迁移）；运行态 `DATABASE_URL` 均为最小权限 `eaop_ai_app`；`PRIV_ESCALATED_ROLES=0` | **PASS** |
| `C3-07-04` | M3 Model Gateway HTTP/SSE 回归（`MOCK_PROVIDER`） | `/health/live` & `/health/ready=200`；读取恢复库供应商/模型/历史调用日志；注册隔离 `c307_mock_provider` 与 `c307-mock-chat`（MultiFernet 密钥加密，API 响应与日志均 **0 明文泄漏**）；真实 HTTP JSON（`40.6 ms`）与 SSE 流式（`60.5 ms`，`message_start→content_delta×4→usage→message_complete`）调用成功并写入 `ai_model_call_logs`（`21→23`）及多币种成本分析 | **PASS** |
| `C3-07-05` | M4 Agent Engine 全链路回归（真实调用隔离 M3） | `/health/ready=200`；读取恢复库历史 Agent 与 `2` 条历史 Checkpoint；执行新 Run（`01a2b5ce-355d-715b-bb40-7c1ea48595ad`，`ALLOW_MOCK_GATEWAY_FALLBACK=false`，`301.7 ms`，**`SUCCEEDED`**）并落库 **`5`** 条 `agent_checkpoints` + **`4`** 条 `agent_run_events`；高风险工具触发 `WAITING` 暂停、发起人自审批返回 **`HTTP 409 SOD_VIOLATION`**、第二审批人审批自动续跑至 **`SUCCEEDED`** 且留存 `agent_tool_calls` 审计 | **PASS** |
| `C3-07-06` | FORCE RLS、Append-Only 与跨租户拒绝 | 子公司 `sub_west` JWT 列表查询全部返回 `0`（`providers/call_logs/agents/runs`）；跨租户直查 HQ `run_id`/`agent_id` 均返回 **`404`**；伪造 `X-Tenant-Id` 头在 M3/M4 均返回 **`403`**；DB 层未设租户见 `0` 行、跨租户 `INSERT` 被 `FORCE RLS` 拒绝；表主 `eaop_ai_owner` 对 `ai_model_call_logs`/`agent_run_events`/`agent_tool_calls` 的 `DELETE` 全部被 `append-only` 触发器阻断 | **PASS** |
| `C3-07-07` | 断连重连、幂等重复请求与事务回滚 | 相同 `Idempotency-Key` 重复请求返回同一 `run_id`（`idempotent_reused=true`、`db_count=1`）；多语句事务内触发主键 `UniqueViolation` 完整回滚（`leaked_rows=0`）；仅重启隔离 `eaop-c3-pg-reg`（`2,572 ms`）而**不重启 M3/M4**（`M3_RC=0→0`、`M4_RC=0→0`），PG 就绪后 M3 **`153 ms`**、M4 **`193 ms`** 自动恢复 `/health/ready=ok`，且随即完成新的 M3 JSON 调用（`200`）与 M4 Agent Run（`01a2b5ce-578f-709e-8852-551ce4b6a657`，`SUCCEEDED`） | **PASS** |
| `C3-07-08` | 自动化测试、安全扫描、清理与交付 | VM 归档 `/home/reconcilex_ops/eaop-c3-07-archive/` 5 份证据 `SHA256SUMS` 全通过（`88 KB`，`0700`）且容器日志零密钥泄漏；C3-03 至 C3-06 历史归档 100% 完好；精确销毁 5 容器 / 1 网络 / 2 卷 / `~/eaop-c3-07-work`（零 `prune`）；现网 16 容器零扰动；58 项测试全通过；安全扫描零泄漏并推送分支 | **PASS** |
| **边界声明 1** | 真实商业 LLM 上游（OpenAI/Qwen/DeepSeek/Gemini/Claude） | 本阶段严禁未经授权连接商业付费上游，仅使用确定性 `MOCK_PROVIDER` | **NOT TESTED** |
| **边界声明 2** | `C3-08`（C3 全阶段总验收与合并 `develop`/`main`） | 等待本阶段人工审核后另行授权启动 | **NOT TESTED** |
| **边界声明 3** | 现网生产数据库（`eaop-iam-postgres`/`reconcilex-postgres`）及现网 M3/M4 服务 | 全程零接触、零迁移、零重启 | **NOT TESTED** |
| **失败 / 受阻统计** | `FAIL` / `BLOCKED` 计数 | 无任何失败或隐藏用例 | **`0 FAIL` / `0 BLOCKED`** |

---

## 二、自动化测试与语法校验结果

- **Bash 语法校验**（`bash -n`）：`pg16_backup.sh`、`pg16_restore_verify.sh`、`pg16_pitr_verify.sh` 退出码 `0|0|0`。
- **Pytest 全量回归**（5 套测试套件）：**`58 passed in 53.85s`**（退出码 `0`，`0 failed`，`0 skipped`）：
  - `tests/scripts/test_pg16_backup_restore.py`：`38 passed`
  - `tests/scripts/test_pg16_restore_compose_and_gates.py`：`4 passed`
  - `tests/scripts/test_pg16_crash_recovery_gates.py`：`3 passed`
  - `tests/scripts/test_pg16_pitr_gates.py`：`11 passed`
  - `tests/scripts/test_pg16_c307_m3_m4_regression_gates.py`（新增）：`2 passed`（含 5 容器隔离编排加固/零生产引用/最小权限检查，以及 M3/M4/Alembic/RLS/Append-Only/SoD/回滚/重连全证据门禁与 8 项突变拦截回归测试）

---

## 三、C3-07-08 现网零扰动核验对照表（`C3-07-T0` vs 清理后）

| 核验维度 | `C3-07-T0` 演练前基线 | `C3-07-08` 清理后实测 | 差异 |
| --- | --- | --- | :---: |
| 16 个 EAOP 现网容器状态 | 全部 `running`，10/10 `healthy`，`RestartCount=0` | 全部 16 个容器 **ID、`StartedAt`（纳秒级）、`RestartCount=0`、健康态完全一致** | **0** |
| 容器总数 / 运行数 | `33` / `23` | `33` / `23`（`C3_CONTAINER_LEFTOVERS=0`） | **0** |
| Docker 数据卷总数 | `36`（`3.597 GB`） | `36`（`3.598 GB`，`C3_VOLUME_LEFTOVERS=0`） | **0** |
| Docker 网络总数 | `16` | `16`（`C3_NETWORK_LEFTOVERS=0`） | **0** |
| Docker 镜像总数 | `37`（`8.777 GB`） | `37`（`8.777 GB`，零新镜像拉取） | **0** |
| 临时目录与 4 个隔离高位端口 | 不存在 / `15440,16381,18095,18096` 未监听 | `WORKDIR_EXISTS=NO`、`PORTS_OPEN=0` | **0** |
| 现网核心服务日志 C3-07 痕迹 | `0` | `IAM_PG=0`、`REC_PG=0`、`IAM_REDIS=0`、`LIVE_M3=0`、`LIVE_M4=0` | **0** |
| 宿主机根分区 `/`（`/dev/sda2`） | `35G` / `24G` 用 / `9.4G` 可用（`72%`） | `35G` / `24G` 用 / `9.4G` 可用（`72%`） | **0%** |
| 历史归档（C3-03 至 C3-06） | 全部 `SHA256SUMS` 通过 | 清理后全量重新校验 100% 完好 | **0** |
| 受保护分支与目录 | `develop=fb57606`、`main=4298f60`、C2R=`b271cff`、`E:\ReconcileX` 完整 | 全部未受任何修改 | **0** |

---

## 四、归档证据与 SHA256 清单

### 4.1 虚拟机受控非 Git 归档（`/home/reconcilex_ops/eaop-c3-07-archive/`，权限 `0700`，5 份文件共 `88 KB`）

| 归档文件 | SHA256 |
| --- | --- |
| `c3_07_m3_m4_regression_report.json` | `25b3015a5b33339053a027c2af48bb5679bba9c9530b9c6d0fad7a9e88e87281` |
| `logs/c3_07_02_03_setup_and_alembic.log` | `b233f991054de210aa0e63683e2f53559b88fd778795bd05747b9eedf615a78d` |
| `logs/c3_07_04_07_business_regression.log` | `c882f5bf61f4fef2bb0cb135ab268b8553f2ec310b2e1aa71aff792c9b997e5c` |
| `logs/eaop_c3_m3_api.log` | `06998c2831cde30de542916a978999b72d2978579c4340248b34a554d89366de` |
| `logs/eaop_c3_m4_api.log` | `4df9fadfcd5d754088a441f80894a300a9d077a46228c9f65f238456e94b8805` |

### 4.2 Git 仓库交付物（`feature/phase35-pg16-reliability`）

- 隔离五容器回归编排：`infrastructure/compose/docker-compose.c3-m3-m4-regression.yml`
- 实测业务回归证据 JSON：`docs/audit/evidence/c3_07_m3_m4_regression_report.json`
- 自动化门禁测试（全量 58 passed）：`tests/scripts/test_pg16_c307_m3_m4_regression_gates.py`
- M3/M4 恢复库业务回归技术报告：`docs/ops/EAOP-PG16-M3-M4-RECOVERY-REGRESSION.md`
- C3-07 专项验收报告：`docs/audit/EAOP-PHASE35-C3-07-M3-M4-REGRESSION-ACCEPTANCE.md`

---

## 五、下一阶段 C3-08 建议（待单独授权）

至此 `C3-01` 至 `C3-07` 七项子阶段已全部实机 `PASS`。审核通过后请另行授权启动 **`C3-08`（EAOP Phase 3.5 C3 PostgreSQL 16 数据可靠性总验收与交付汇总）**，汇总 C3 全链路证据、核查 C2R 协同接口规范、输出 C3 总验收报告及待审批的生产维护窗口准入清单。
