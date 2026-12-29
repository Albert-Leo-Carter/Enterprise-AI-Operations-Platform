# EAOP QSR-W2 集成交接书（提交集团架构协调窗口复审）

> **编制日期**：2026-12-29  
> **源开发分支**：`origin/fix/qsr-w2-iam-admin`（代码验证点 `ba3008a`，文档提交后见最终 HEAD）  
> **目标集成分支**：`integration/qsr-phase35`（当前基线 `69a120b`，**本窗口严禁擅自合并**）  
> **工作区复用说明**：经用户指令正式授权复用 `E:\EAOP-worktree-c2-remediation`，原 C2R 分支 `feature/phase35-docker-remediation@b271cff` 100% 保留未改写。

---

## 一、合并前置条件核验清单

| 核验项 | 状态 | 实证依据 |
|---|---|---|
| 基于 `integration/qsr-phase35@69a120b` 创建 | **PASS** | `1e27cef`、`69a120b`、`b271cff` 均为祖先提交 |
| 严守模块文件边界（零改动 `shared/`、`.github/workflows/`、`apps/reconcilex/`、`ai/`、`infrastructure/`、`apps/eaop-console/`） | **PASS** | 全部代码改动仅位于 `platform/iam/` 与 `apps/iam-admin/` |
| 复用 W1 公共底座且兼容 `shared/iam_sdk` & `shared/platform_core` | **PASS** | `sync_reconcilex.py` 复用 `eaop_platform_core.rls.apply_sync_rls_context`；只读复测 `shared/` 9/9 通过；`test_pg16_live_rls_iam.py` 实测 `IAMVerifier` Redis 7 Fail-Closed |
| Alembic 单 head 且兼容 PG16 `VARCHAR(32)` 迁移版本表 | **PASS** | `0002_session_token_version`（26 字符），本地升降级与 CI PG16 Step 6 均通过 |
| 远端 CI `CI - EAOP Platform IAM` 全部 Job 绿灯（含实时 PG16 + Redis 7） | **PASS** | Run `#7` (`52430421321`, `ba3008a`)：3/3 Jobs `Success`（`162188194921` / `162188194575` / `162188195046`，0 errors） |
| 前端 Typecheck / Vitest / Vite Build / 浏览器 4 条链路实测 | **PASS** | `vue-tsc` 0 errors、Vitest 6/6、Vite Build PASS、4 条浏览器链路 + 实时 API `403` PASS |
| 与 W3（ReconcileX）并行零冲突 | **PASS** | 未修改 `apps/reconcilex/`，未占用 CentOS 虚拟机共享测试容器 |
| 现网与历史分支零扰动 | **PASS** | `main@4298f60`、`develop@fb57606`、`integration/qsr-phase35@69a120b`、`feature/phase35-docker-remediation@b271cff` 均原封不动 |

---

## 二、建议集成合并指令（由集团架构协调窗口人工复审后执行）

```bash
# 仅在集团架构协调窗口复审通过后执行，严禁合并至 develop 或 main
git checkout integration/qsr-phase35
git merge --no-ff fix/qsr-w2-iam-admin -m "merge(qsr-w2): integrate IAM & IAM Admin security remediation (IAM-CLI-01..03, IAM-01..04, IAM-UI-01, T-04)"
```

---

## 三、跨模块变更申请（提交 W1 / 架构协调窗口统一处理）

本窗口严格遵守 W2-07 边界纪律，**未修改** `.github/workflows/` 或 `shared/`。提交以下 **1 项非阻塞跨模块优化建议**：

| 编号 | 目标文件（归属 W1） | 变更诉求 | 原因与收益 |
|---|---|---|---|
| **CMR-W2-01** | `.github/workflows/ci-iam.yml`（`iam-admin-console-build` Job） | 在 `npm run typecheck` 后、`npm run build` 前增加一步 `- name: Run IAM Admin Vitest suite` 执行 `npm test` | W2 已为 `apps/iam-admin` 补齐 `vitest` 依赖、`vitest.config.ts` 及 6 个 `IAM-UI-01`/SoD 单测（本地 `6 passed`），接入 CI 可永久防止角色绑定元数据回退。 |

---

## 四、下游与后续模块接口契约确认

1. **对 W3（ReconcileX）与 W4（M3/M4）的兼容性**：
   - `POST /api/v1/internal/authz/check` 与 `GET /api/v1/internal/users/{user_id}/effective-authz` 请求/响应 Schema **100% 向后兼容**；`IAM-03` 仅收紧内部 `role_scopes` 按权限精确匹配逻辑，不破坏任何合法部门内审批调用。
   - `platform/iam/app/cli/sync_reconcilex.py` 现完整兼容 ReconcileX 开启 PG16 `ENABLE + FORCE ROW LEVEL SECURITY` 后的非特权同步场景，且兼容旧 `--reconcilex-db-url` 与新 `--reconcilex-db-url-env` 参数。
2. **对现网维护窗口的数据库升级要求（暂未执行）**：
   - 未来获得生产维护窗口授权部署 IAM 新版本时，需在维护窗口内先以 `eaop_iam_owner` 执行 `alembic upgrade head`（升级至 `0002_session_token_version`，为 `iam_refresh_sessions` 补齐默认值为 `1` 的 `token_version` 列，向后兼容现有活跃会话平滑过渡），再滚动发布新版 `eaop-iam-api` 与 `eaop-iam-admin`。
3. **严禁自动启动项**：本窗口在推送最终文档提交后立即停止，不自动启动 W4、W5、C4 或 M5，不合并任何主干/集成分支。
