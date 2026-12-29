# EAOP QSR W2 + W3 联合复审与集成验收报告

> **验收日期**：2026-12-29｜**目标集成分支**：`integration/qsr-phase35`｜**代码集成点**：`4810f5d`（合并 W2 `252bea0` + 合并 W3 `1059cb5` + `CMR-W2-01` `4810f5d`）  
> **验收结论**：**PASS（W2 + W3 双分支合规、契约一致、零冲突合入，集成后实时 GitHub Actions CI 全部绿灯）**。

---

## 一、边界合规与跨模块契约复审结果

| 复审项 | 结果 | 实证依据 |
|---|---|---|
| 基线一致性 | **PASS** | `origin/fix/qsr-w2-iam-admin` (`f28184b`) 与 `origin/fix/qsr-w3-reconcilex` (`f698040`) 共同祖先均为 `69a120b` |
| 目录边界与零重叠 | **PASS** | W2 仅改动 `platform/iam/`、`apps/iam-admin/`、`docs/`（25 文件，越界=0）；W3 仅改动 `apps/reconcilex/`、`docs/`（42 文件，越界=0）；两分支文件重叠=**0** |
| 敏感信息与内网 IP 扫描 | **PASS** | W2 命中 0；W3 命中 10 处均为 RFC1918 代理网段配置默认值（`172.16.0.0/12,10.0.0.0/8,127.0.0.1`）或合成测试样例，零真实凭据/生产 IP 泄露 |
| IAM ↔ ReconcileX 跨模块契约 | **PASS** | W2 `sync_reconcilex.py` 使用 `eaop_platform_core.rls.apply_sync_rls_context` 保持 UUIDv7/Argon2id 一致性并在停用时递增 `token_version`+吊销会话；W3 `iam_bridge.py` 接入 `IAMVerifier(..., fail_closed_on_redis_error=...)`、检查 `is_token_revoked(claims.jti)`、拒覆写既有绑定、用 `ON CONFLICT DO NOTHING` 实现幂等投影；双端契约完全对齐 |
| `CMR-W2-01` 评估与落位 | **APPLIED** | 已核验 `apps/iam-admin/package.json` `"test": "vitest run"` 非监听模式；已在 `.github/workflows/ci-iam.yml` 的 `iam-admin-console-build` 中接入 `npm test`（`4810f5d`） |

---

## 二、集成后远端 GitHub Actions 实时 CI 证据（`integration/qsr-phase35@4810f5d`）

| Workflow | Run # | Run ID | 触发提交 | Job Name | Job ID | 结论 | 耗时 |
|---|---:|---|---|---|---|---|---|
| `CI - EAOP Platform IAM` | `#8` | `52432346382` | `4810f5d` | `IAM Unit, Security & Group-Subsidiary Governance Tests (L2/L3)` | `162194773108` | **Success** | `44s` |
| `CI - EAOP Platform IAM` | `#8` | `52432346382` | `4810f5d` | `IAM Live PostgreSQL 16 FORCE RLS & Redis 7 Tests (L4/L5, Fail-Closed)` | `162194772715` | **Success** | `45s` |
| `CI - EAOP Platform IAM` | `#8` | `52432346382` | `4810f5d` | `IAM Admin Console TypeScript Check & Production Build`（含 `CMR-W2-01` Vitest） | `162194773102` | **Success** | `32s` |
| `CI - ReconcileX` | `#10` | `52432346512` | `4810f5d` | `ReconcileX Unit & SQLite Suite (L2/L3)` | `162194773261` | **Success** | `51s` |
| `CI - ReconcileX` | `#10` | `52432346512` | `4810f5d` | `ReconcileX Live PG16 FORCE RLS & Redis 7 Suite (L4/L5, Fail-Closed)` | `162194773539` | **Success** | `1m 4s` |
| `CI - ReconcileX` | `#10` | `52432346512` | `4810f5d` | `ReconcileX Frontend Typecheck & Build` | `162194772962` | **Success** | `23s` |

*(注：其余 5 条工作流未触及路径，继续保持 `afeae52` / `1e27cef` 全绿基线；全集团 7 条工作流 / 17 个 Job 均 0 errors。)*

---

## 三、登记移交 W5 / C2R 的运维对接项（来自 W2 & W3 交接单）

1. **ReconcileX 生产镜像打包契约（高优先级，已写入 `EAOP-QSR-W5-HANDOFF.md`）**：生产构建 `reconcilex-backend` 镜像时须调整构建上下文或将 `shared/platform_core` 与 `shared/iam_sdk` 打包入 `/app/vendor/platform_core` 与 `/app/vendor/iam_sdk`。
2. **ReconcileX 生产 `.env` 新增项与 SFTP 要求**：`CORS_ALLOW_ORIGINS`（禁 `*`）、`TRUSTED_PROXY_IPS`（与 C2R 蓝图 `RX-03` 收口对齐）、`ALLOWED_CONNECTOR_HOSTS`、`IAM_FAIL_CLOSED_ON_REDIS_ERROR=true`，以及非开发环境 SFTP 强制配置 `host_key_fingerprint_sha256`。
3. **IAM 生产维护窗口迁移要求（暂不执行）**：未来发布 IAM 时须先以 `eaop_iam_owner` 执行 `alembic upgrade head`（升级至 `0002_session_token_version`，向后兼容默认值 `1`）。

---

## 四、现网与主干零触碰证明

- `main@4298f60`、`develop@fb57606` 零修改；未触碰现网容器、现网 DB/Redis、`E:\ReconcileX` 及其他并行 Worktree。
- 因 M3/M4 仍存在 2 项 Critical（`M4-01`、`MGW-01`），**严禁合入 `develop`/`main`**，等待人工审批后启动 **W4** 与 **W5**。
