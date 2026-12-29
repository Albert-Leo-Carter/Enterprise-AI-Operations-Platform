# EAOP QSR-W1 最终验收报告（W1-FINAL）

> **验收日期**：2026-12-29｜**最终统一集成分支**：`integration/qsr-phase35`（代码验证 SHA `1e27cef`，本批文档提交后见最终 HEAD）  
> **最终结论**：**W1 验收通过（CONDITIONAL PASS — 全部 7 条远端 CI 工作流 / 17 个 Job 100% 绿灯，建议人工抽检已登录 GitHub Actions 原始 pytest stdout 行后正式签发 W2/W3 启动授权）**。

---

## 一、十项核心交付指标总览

1. **实际 CI 工作流数量**：**7 条**（6 条既有 + 1 条新增 `ci-shared-core.yml`），0 处 `continue-on-error` 或 `|| true`。
2. **全部有效 Run ID 与 Job ID**：共 17 个 Job 全部 `Success`（0 errors），完整映射表见 `docs/audit/EAOP-QSR-CI-VERIFICATION.md` 第三节（`afeae52` 4 条 8 Job + `1e27cef` 3 条 9 Job）。
3. **真实 PG16 测试结果**：
   - IAM Live PG16 FORCE RLS & Redis 7（Job `161874592539`）：**Success (`47s`)**
   - ReconcileX Live PG16 FORCE RLS & Redis 7（Job `161885352151`，新增）：**Success (`1m 7s`)**
   - Model Gateway Live PG16 FORCE RLS + T-01 负向对照 + Redis 7（Job `161885351733`）：**Success (`42s`)**
   - Agent Engine Live PG16 FORCE RLS + Append-Only + Coexistence（Job `161874592710`）：**Success (`1m 3s`)**
   - Deployment Readiness Full M3 + M4 Live PG16 & Redis 7（Job `161885352987`）：**Success (`1m 3s`)**
4. **真实 Redis 7 测试结果**：IAM（`161874592539`）、ReconcileX（`161885352151`）、Model Gateway（`161885351733`）、Agent Engine（`161874592710`）、M3+M4 Full Regression（`161885352987`）全部在 `redis:7-alpine` 服务容器下 **Success**。
5. **`T-01` 负向对照验证证据**：`ai/model-gateway/tests/test_iam_security_rls.py` 在 `1e27cef` 经由 `CI - EAOP Model Gateway (M3)`（Job `161885351733`）与 `Deployment Readiness`（Job `161885352987`）双重实时 PG16 验证通过，确认：① 非超管 `NOBYPASSRLS` 角色 `eaop_ai_app`；② 全部 8 张 M3 表 `ENABLE + FORCE RLS`；③ `begin_nested()` SAVEPOINT 隔离 Append-Only 异常且不回滚外层事务；④ Tenant A 持久可见、Tenant B 四类操作阻断、无上下文 fail-closed；⑤ 一次性探针表破坏 RLS 后隔离断言确能检出泄露（`leaked_count == 1`）并安全清理。
6. **Fail-Closed CI 门禁验证证据**：首轮推送 `afeae52` 时，M3 表名/列名错误与 ReconcileX 缺默认授权导致 3 个实时 PG16 Job 真实报红（exit code 1，未回退 SQLite、未静默跳过）；修复 `382b7b3` 合并 `1e27cef` 后 3 条工作流 9 个 Job 全部转绿（0 errors）。
7. **最新 40 项缺陷状态**：3 项已闭环（`T-01`、`CI-01` 含 `T-03`、`T-02`）+ 4 项部分修复（`INT-01`、`M4-05`、`MGW-03`、`CON-01`）+ 2 项基线吸收并过 CI（`M4-03`、`MGW-05`）+ 31 项 `OPEN` = **40 项**；剩余净待修复 **35 项**（3 Critical + 32 High），详见 `docs/audit/EAOP-QSR-DEFECT-STATUS-MATRIX.md`。
8. **最终统一集成分支 SHA**：代码验证点 `1e27cef`（`fix/qsr-w1-shared-ci-t01@382b7b3`），随本批 W1-FINAL 文档提交更新为最终 HEAD。
9. **W2 / W3 并行开发任务书**：已拆分为两份独立可执行交接书：`docs/architecture/EAOP-QSR-W2-HANDOFF.md` 与 `docs/architecture/EAOP-QSR-W3-HANDOFF.md`。
10. **未完成事项与剩余风险**：
    - GitHub Web 未登录导致未能自动抓取展开的步级 pytest stdout 原文（需人工登录抽检 Run `52341386866`、`52341387427`）。
    - C3 `tests/scripts/` Bash 回归尚未接入 Linux CI（留 W5 随 C3 修复一并接入）。
    - 剩余 **3 项 Critical**（`M4-01`、`MGW-01`、`IAM-CLI-01`）与 **32 项 High** 均仍处于 `OPEN`/`PARTIALLY_FIXED`，**当前禁止合并 `develop`/`main` 或部署生产**。

---

## 二、现网与他窗口零修改证明

- `main` (`4298f60`)、`develop` (`fb57606`) 零修改；主仓库 Worktree（`E:/Enterprise-AI-Operations-Platform`）与 C2R Worktree（`E:/EAOP-worktree-c2-remediation`）均干净未动；零现网 DB/Redis/Docker 变更、零 `E:\ReconcileX` 写入、零密钥/Token 泄露。

**W1-FINAL 已停止，等待人工审核并正式授权启动 W2 与 W3。**
