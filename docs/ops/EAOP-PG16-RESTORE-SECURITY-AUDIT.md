# EAOP PostgreSQL 16 恢复后八项业务安全门禁审计报告（C3-04-05）

> **所属阶段**：EAOP Phase 3.5 — C3-04-05（八项业务安全门禁验证）
> **验证对象**：独立恢复目标实例 `eaop-c3-pg-restore`（逻辑恢复）与 `eaop-c3-pg-phys-restore`（物理恢复）
> **安全审计原则**：绝不以单一连通性或 HTTP 200 判定恢复成功；全部门禁均通过真实 SQL / 最小权限应用角色 / 负向篡改与跨租户攻击用例实测。

---

## 一、八项业务安全门禁总览

| 门禁编号 | 门禁名称 | 测试目标 | 结论 |
| :---: | --- | --- | :---: |
| **Gate 1** | 数据库结构完整性 | 验证三库 Schema、69 张表、扩展与序列同源基线 100% 一致 | **PASS** |
| **Gate 2** | 数据行数及业务数据一致性 | 验证 94 行数据零丢失及 IAM/AI/ReconcileX 核心财务与治理不变量 | **PASS** |
| **Gate 3** | 主外键、索引、约束完整性 | 验证 233 索引与 210 约束有效，实测非法外键与重复主键写入被拦截 | **PASS** |
| **Gate 4** | IAM 角色、权限及租户隔离 | 验证 6 个业务角色无特权提升（`NOBYPASSRLS`）及 HQ/子公司 RBAC 权限矩阵 | **PASS** |
| **Gate 5** | PostgreSQL `FORCE RLS` 隔离 | 以 `*_app` 最小权限角色实测未设上下文、跨租户读与跨租户写全部被数据库拦截 | **PASS** |
| **Gate 6** | Append-Only 审计及防篡改 | 实测 `*_app` 与表 `*_owner` 对全部核心不可变审计表 `UPDATE`/`DELETE` 双重拒绝 | **PASS** |
| **Gate 7** | Alembic 迁移版本兼容性 | 通过 4 个真实业务镜像执行 `alembic current` 确认全部处于 `(head)` | **PASS** |
| **Gate 8** | 恢复后读写、事务及业务查询 | 实测提交持久化、回滚原子性、索引扫描及并发连接池无泄漏 | **PASS** |

---

## 二、逐项详细验证记录

### Gate 1：数据库结构完整性
- **测试目标**：确认逻辑恢复与物理恢复目标库均完整还原 `public` Schema、全部业务表、PostgreSQL 扩展与序列状态。
- **执行方法**：对 `eaop-c3-pg-restore` 与 `eaop-c3-pg-phys-restore` 运行统一目录采集 SQL，并通过离线 Python 脚本与 C3-03 基线 `baseline_c3_03.json` 逐项比对。
- **预期结果**：`eaop_iam=18` 表、`eaop_ai=19` 表、`reconcilex=32` 表（共 69 表），`schemas=["public"]`，扩展 `plpgsql 1.0`，`discrepancies=[]`。
- **实际结果**：逻辑恢复 `matched=true`、物理恢复 `matched=true`；三库表数 `18 / 19 / 32`、扩展 `plpgsql 1.0`、序列 `0`（全 UUIDv7 主键）完全一致。
- **证据文件**：[c3_04_baseline_diff.json](file:///E:/Enterprise-AI-Operations-Platform/docs/audit/evidence/c3_04_baseline_diff.json)、虚拟机 `/home/reconcilex_ops/eaop-c3-04-archive/baseline_c3_04_logical.json` 与 `baseline_c3_04_physical.json`。
- **结论**：**PASS**

### Gate 2：数据行数及业务数据一致性
- **测试目标**：确认三库逐表精确行数无丢失，且集团层级、AI 模型成本、对账 `Decimal(18,4)` 差额与 SoD 分离关系保持完整。
- **执行方法**：比对 69 张表逐表 `COUNT(*)`，并执行三库业务不变量 SQL 校验。
- **预期结果**：总行数 `94/94`（`42 / 22 / 30`，完整率 `100.0%`）；IAM `1 HQ | 2 Subsidiary | 1 PENDING PROMOTE_TO_HQ PCR`；AI 模型费用和 `0.001572 USD`、`2` 个 Checkpoint、`1` 条 `requested_by <> reviewed_by` 审批；ReconcileX `left - right - net_diff = 0.0000`、复核后差额 `0.0000`、`proposer_id <> approver_id`。
- **实际结果**：`LOGICAL_DIFF_MATCHED=True (100.0%)`、`PHYSICAL_DIFF_MATCHED=True (100.0%)`；`IAM_INVARIANTS=1|2|1`、`AI_INVARIANTS=0.001572|2|1`、`REC_INVARIANTS=0.0000|0.0000|1`。
- **证据文件**：`/home/reconcilex_ops/eaop-c3-04-archive/logs/c3_04_05_eight_gates.log`、[c3_04_baseline_diff.json](file:///E:/Enterprise-AI-Operations-Platform/docs/audit/evidence/c3_04_baseline_diff.json)。
- **结论**：**PASS**

### Gate 3：主外键、索引、约束完整性
- **测试目标**：验证全部 233 个索引与 210 个约束均处于有效态且在写入时真实强制生效。
- **执行方法**：核对索引/约束数量与 `pg_index.indisvalid AND indisready`，并向 `iam_tenant_memberships` 插入无效 `user_id`（外键负向测试）及向 `reconcilex.tenants` 插入重复主键（主键负向测试）。
- **预期结果**：`0` 个失效索引；非法外键返回非零错误并命中 `foreign key`；重复主键返回非零错误并命中 `duplicate key`。
- **实际结果**：`233/233` 索引有效（`invalid_indexes=0`），`210/210` 约束一致；`FK_REJECT_RC=1`（`violates foreign key constraint "iam_tenant_memberships_user_id_fkey"`）；`PK_REJECT_RC=1`（`duplicate key value violates unique constraint "tenants_pkey"`）。
- **证据文件**：`/home/reconcilex_ops/eaop-c3-04-archive/logs/c3_04_05_eight_gates.log`、`/home/reconcilex_ops/eaop-c3-04-archive/c3_04_07_business_regression.json`。
- **结论**：**PASS**

### Gate 4：IAM 角色、权限及租户隔离
- **测试目标**：确认恢复后业务数据库角色遵循最小权限原则（无 `SUPERUSER`/`BYPASSRLS`/`CREATEDB`/`CREATEROLE`），且集团总部与子公司 RBAC 权限准确隔离。
- **执行方法**：核查 `pg_roles` 属性、三库数据库 Owner 与 `information_schema.role_table_grants` 授权表，并执行 `iam_user_roles → iam_role_permissions → iam_permissions` 联表鉴权查询。
- **预期结果**：`PRIV_ESCALATED_ROLES=0`；`APPEND_ONLY_FORBIDDEN_GRANTS=0`；总部管理员具备 `ai:agent:run,iam:pcr:approve,iam:user:read`，东区子公司操作员仅具备 `recon:job:execute`（无审批与总部权限）。
- **实际结果**：`PRIV_ESCALATED_ROLES=0`；三库 `APPEND_ONLY_FORBIDDEN_GRANTS=0`；`HQ_DIRECTOR_PERMS=ai:agent:run,iam:pcr:approve,iam:user:read`；`SUB_EAST_OP_PERMS=recon:job:execute`。
- **证据文件**：`/home/reconcilex_ops/eaop-c3-04-archive/logs/c3_04_05_eight_gates.log`、`/home/reconcilex_ops/eaop-c3-04-archive/baseline_c3_04_logical.json`。
- **结论**：**PASS**

### Gate 5：PostgreSQL `FORCE ROW LEVEL SECURITY` 隔离
- **测试目标**：验证三库 57 张 `FORCE RLS` 表在恢复后对最小权限应用角色真实生效，防跨子公司越权读取与越权写入。
- **执行方法**：分别使用 `eaop_iam_app`、`eaop_ai_app`、`reconcilex_app` 连接目标库，测试：① 未设置 `app.current_tenant_id`；② 切换东区/西区子公司与总部租户上下文；③ 在西区上下文尝试向东区 `tenant_id` 伪造 `INSERT`。
- **预期结果**：未设上下文均返回 `0` 行；东区仅见东区（`2` 成员、`1` 关联 PCR、`0` 西区行）；西区仅见西区（`1` 成员、`0` 东区行、`0` 东区 PCR）；跨租户 `INSERT` 被 `WITH CHECK` 拒绝；`eaop_ai` 与 `reconcilex` 非本租户均返回 `0` 行。
- **实际结果**：全部断言通过：`IAM_UNSET_MEM=0`、`IAM_EAST_MEM=2`、`IAM_EAST_SEES_WEST=0`、`IAM_WEST_MEM=1`、`IAM_WEST_PCR=0`、`IAM_WEST_SEES_EAST=0`、`RLS_CROSS_TENANT_INSERT_RC=3`（`new row violates row-level security policy for table "iam_audit_logs"`）、`AI_WEST_RUNS=0`、`REC_OTHER_TX=0`。
- **证据文件**：`/home/reconcilex_ops/eaop-c3-04-archive/logs/c3_04_05_eight_gates.log`。
- **结论**：**PASS**

### Gate 6：Append-Only 审计及禁止篡改机制
- **测试目标**：验证三库 11 个 Append-Only 触发器与表权限撤权在恢复后形成纵深防线，防止应用账号甚至表 Owner 篡改或删除审计与财务流水。
- **执行方法**：对 `iam_audit_logs`、`iam_login_logs`、`ai_model_call_logs`、`agent_run_events`、`agent_tool_calls`、`audit_logs`、`approval_records`、`standardized_transactions` 分别以 `*_app` 角色与 `*_owner` 角色执行 `UPDATE` 与 `DELETE`。
- **预期结果**：所有 `*_app` 均返回非零并被表权限拒绝；所有 `*_owner` 均返回非零并被 `BEFORE UPDATE OR DELETE` 触发器拒绝（命中 `append-only` 异常）。
- **实际结果**：10 组 ×（`UPDATE` + `DELETE`）共 20 次篡改攻击 **100% 被拦截（全部 `rc=3`）**。
- **证据文件**：`/home/reconcilex_ops/eaop-c3-04-archive/logs/c3_04_05_eight_gates.log`。
- **结论**：**PASS**

### Gate 7：Alembic 迁移版本与数据库兼容性
- **测试目标**：验证恢复后的三库与 EAOP 现有四个业务服务镜像的 Alembic 迁移链完全兼容，无版本断链或版本表冲突。
- **执行方法**：在隔离网络 `eaop_c3_restore_net` 启动只读一次性容器（`eaop-iam-iam-api:latest`、`eaop-ai-api:phase3-95cfcca`、`eaop-agent-api:phase3-0e98dcb`、`reconcilex-backend:1.0.0`）执行 `alembic current`。
- **预期结果**：四条迁移链全部准确识别并输出 `(head)`。
- **实际结果**：
  - `eaop_iam` → `0001_init_eaop_iam (head)`
  - `eaop_ai` (M3) → `0001_init_model_gateway (head)`
  - `eaop_ai` (M4 `alembic_version_agent`) → `0002_init_agent_engine (head)`
  - `reconcilex` → `0005_add_iam_identity_mapping (head)`
- **证据文件**：`/home/reconcilex_ops/eaop-c3-04-archive/logs/c3_04_05_eight_gates.log`。
- **结论**：**PASS**

### Gate 8：数据库恢复后读写、事务及业务查询能力
- **测试目标**：验证恢复后的数据库不仅可读，且在最小权限角色与 RLS 约束下具备完整的事务提交、更新、删除、回滚原子性、索引扫描及并发连接池服务能力。
- **执行方法**：在 `eaop-c3-pg-restore` 执行 `psql` 事务提交/更新/读取/回滚验证及 `SQLAlchemy QueuePool` + `psycopg3` 12 并发跨租户回归测试。
- **预期结果**：提交更新可读（`probe_v2_updated`）、回滚后 0 行残留、索引扫描正常、并发连接池归还后 `checked_out_after=0`、测试后三库行数恢复至精确基线 `42/22/30`。
- **实际结果**：`GATE8_COMMIT_READ=probe_v2_updated`、`GATE8_AFTER_ROLLBACK_COUNT=0`、`c3_04_07_business_regression.json` 全部 `PASS`，三库行数精确保持 `42 / 22 / 30`。
- **证据文件**：`/home/reconcilex_ops/eaop-c3-04-archive/logs/c3_04_05_eight_gates.log`、`/home/reconcilex_ops/eaop-c3-04-archive/c3_04_07_business_regression.json`。
- **结论**：**PASS**
