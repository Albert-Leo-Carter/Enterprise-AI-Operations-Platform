# EAOP QSR W1 阶段验收报告（集成基线、公共能力与测试体系）

> **验收日期**：2026-12-29｜**执行窗口**：W1（独立审查 Worktree `untitled-worktree`）  
> **验收结论**：**本地交付项完成（L1/L2 PASS），L4–L7 远端 CI 实测日志待人工在 GitHub Actions 核对后最终签发**。

---

## 一、交付分支与提交清单

| 分支 | 用途 | 关键提交 SHA | 推送状态 |
|---|---|---|---|
| `docs/qsr-phase35-audit` | 8 份 QSR 审计与规划报告归档（基于 `develop@fb57606`） | `730afb3` | 已推送 `origin` |
| `fix/qsr-w1-shared-ci-t01` | W1 专项代码：`T-01` 修复、`shared/platform_core`、`shared/iam_sdk` 加固、7 条 Fail-Closed CI | `dbfeded` | 已推送 `origin` |
| `integration/qsr-phase35` | 集团统一集成基线（`develop` + Stage B + C1 + C3 + QSR 文档 + C2R + W1） | `afeae52`（含代码）；随后追加本批 W1 验收文档提交 | 已推送 `origin` |

---

## 二、W1-01 ~ W1-08 完成情况核对

| 任务编号 | 内容 | 完成状态 | 核心证据 |
|---|---|---|---|
| **W1-01** | 工作区、分支、磁盘与工具链基线核查 | **DONE** | 确认 `main@4298f60`、`develop@fb57606`、C2R `b271cff`、C3 `c6350de`；主仓库与 C2R Worktree 均空闲干净；`E:\` 剩余 `29.9 GB` |
| **W1-02** | 8 份审计与规划报告归档至 `docs/qsr-phase35-audit` | **DONE** | 敏感信息扫描 0 命中；提交 `730afb3` 并推送至 `origin` |
| **W1-03** | 构建 `integration/qsr-phase35` 统一集成分支 | **DONE** | `--no-ff` 整合 Stage B + C1 + C3 + docs + C2R（未重复合 C2），逐行解决 4 个冲突文件并统一 `probe_health()`/`check_health()`/`reset_connection(expected_client=None)` |
| **W1-04** | 修复 `T-01`（Critical）PG16 FORCE RLS 测试假阳性 | **DONE（代码完成，L4 CI 待核对）** | `ai/model-gateway/tests/test_iam_security_rls.py` 已加 `begin_nested()` SAVEPOINT、8 表 FORCE RLS 检查、Tenant A=1 持久性、Tenant B 四类操作阻断、无上下文 fail-closed 及一次性探针表破坏性负向对照 |
| **W1-05** | `shared/` 公共能力治理 | **DONE（L2 9/9 PASS）** | 加固 `shared/iam_sdk`（JWKS 15s 冷却+单飞、4096 有界 LRU 缓存、`fail_closed_on_redis_error`）；新增 `shared/platform_core`（`ssrf`/`rls`/`redaction`/`health`）及 9 项安全单测 |
| **W1-06** | 测试与 CI/CD 真实性整改 | **DONE（L1 28/28 YAML PASS）** | 7 条工作流补 `permissions: {contents: read}`、自身 `pull_request.paths`、40 位 SHA 锁定、`timeout-minutes`、`EAOP_REQUIRE_LIVE_PG16=1` Fail-Closed；`ci-reconcilex.yml` 补 live PG16/Redis7 Job；M3/M4 CI 撤销审计表 `UPDATE/DELETE` 授权 |
| **W1-07** | 全量基线回归与远端 CI 触发 | **PARTIAL（L1/L2 PASS，L4–L7 待核远端 CI 日志）** | 详见 `docs/audit/EAOP-QSR-CI-VERIFICATION.md`；因匿名 GitHub API 限流，未在终端自动抓取远端 CI 原始日志 |
| **W1-08** | W2–W5 标准任务交接书与 6 份正式交付物 | **DONE** | 全部 6 份交付物已生成并入库 `integration/qsr-phase35` |

---

## 三、原始 40 项缺陷最新状态与剩余数量

- **W1 实际修复（4 项）**：`T-01`（Critical，待 L4 CI 验真）、`CI-01`（含 `T-03`）、`T-02`、`INT-01`（4 文件代码冲突已解；Redis 双轨模板收敛留 W5）。
- **集成基线吸收（2 项，禁止重复修）**：`M4-03`、`MGW-05`。
- **剩余 `OPEN` 待修复（34 项）**：**3 项 Critical**（`M4-01`、`MGW-01`、`IAM-CLI-01`）+ **31 项 High**（含 3 项 `PARTIALLY_FIXED`），已全部分配至 W2–W5（见 `EAOP-QSR-W2-W5-HANDOFF.md`）。

---

## 四、现网与他窗口零修改证明

1. `main` 分支保持 `4298f60`（未动）；`develop` 分支保持 `fb57606`（未动）。
2. 主仓库 Worktree（`E:/Enterprise-AI-Operations-Platform`）保持 `feature/phase35-pg16-reliability@c6350de` 干净无改动。
3. C2R Worktree（`E:/EAOP-worktree-c2-remediation`）保持 `feature/phase35-docker-remediation@b271cff` 干净无改动。
4. 未执行任何 `git reset --hard`、`git push --force`、历史分支 rebase、生产 DB/Redis/Docker 变更或 `E:\ReconcileX` 写入。
5. 未切换 `CON-02` 前端认证方式，未启动 W2–W5、C4 或 M5。

---

## 五、停止与等待授权

W1 阶段已停止。请人工在 GitHub Actions 核对 `integration/qsr-phase35` 的 7 条实时 CI 原始日志后，再授权启动 **W2（IAM/Admin）** 与 **W3（ReconcileX）** 并行修复窗口。
