# EAOP QSR-W3 集团集成交接单（Integration Handoff）

- **交付模块**：`apps/reconcilex/`（EAOP 集团独立业务应用 — 跨系统智能对账平台）
- **交付分支**：`fix/qsr-w3-reconcilex`
- **基线提交**：`integration/qsr-phase35@69a120b`
- **交接目标**：EAOP 集团总控集成窗口（合并至 `integration/qsr-phase35` 及后续 W5/C2R 容器化统一集成）
- **交接日期**：2026-12-29

---

## 1. 变更范围与边界合规证明

### 1.1 全部改动文件清单（仅限 `apps/reconcilex/` 与 4 份 W3 审计文档）
- **后端核心与安全（10 文件）**：
  - `apps/reconcilex/backend/app/core/platform_bridge.py`（新增）
  - `apps/reconcilex/backend/app/core/config.py`
  - `apps/reconcilex/backend/app/core/iam_bridge.py`
  - `apps/reconcilex/backend/app/core/security.py`
  - `apps/reconcilex/backend/app/core/tenant.py`
  - `apps/reconcilex/backend/app/db/session.py`
  - `apps/reconcilex/backend/app/api/deps.py`
  - `apps/reconcilex/backend/app/api/v1/auth.py`
  - `apps/reconcilex/backend/app/main.py`
  - `apps/reconcilex/backend/app/services/auth_service.py`
- **连接器与标准化引擎（3 文件）**：
  - `apps/reconcilex/backend/app/engines/connectors/security.py`
  - `apps/reconcilex/backend/app/engines/connectors/transports.py`
  - `apps/reconcilex/backend/app/engines/standardizer/pipeline.py`
- **并发、长任务心跳与后台任务（14 文件）**：
  - `apps/reconcilex/backend/app/services/task_heartbeat.py`（新增）
  - `apps/reconcilex/backend/app/services/standardization_runner.py`
  - `apps/reconcilex/backend/app/services/recon_service.py`
  - `apps/reconcilex/backend/app/services/batch_ops_service.py`
  - `apps/reconcilex/backend/app/services/exception_service.py`
  - `apps/reconcilex/backend/app/services/carryover_service.py`
  - `apps/reconcilex/backend/app/services/import_service.py`
  - `apps/reconcilex/backend/app/services/connector_service.py`
  - `apps/reconcilex/backend/app/services/archive_service.py`
  - `apps/reconcilex/backend/app/tasks/ingest_tasks.py`
  - `apps/reconcilex/backend/app/tasks/recon_tasks.py`
  - `apps/reconcilex/backend/app/tasks/ai_tasks.py`
  - `apps/reconcilex/backend/app/tasks/connector_tasks.py`
  - `apps/reconcilex/backend/app/tasks/recovery_tasks.py`
- **AI 脱敏与安全护栏（3 文件）**：
  - `apps/reconcilex/backend/app/ai/pii.py`
  - `apps/reconcilex/backend/app/ai/llm_gateway.py`
  - `apps/reconcilex/backend/app/ai/guardrails.py`
- **前端定向幂等键保护（4 文件）**：
  - `apps/reconcilex/frontend/src/api/client.ts`
  - `apps/reconcilex/frontend/src/api/dataCenter.ts`
  - `apps/reconcilex/frontend/src/api/reconciliation.ts`
  - `apps/reconcilex/frontend/src/api/connectors.ts`
- **部署代理配置（2 文件）**：
  - `apps/reconcilex/nginx/nginx.conf`
  - `apps/reconcilex/docker-compose.yml`
- **自动化测试（2 文件）**：
  - `apps/reconcilex/backend/tests/test_qsr_w3_security_concurrency_and_ai.py`（新增）
  - `apps/reconcilex/backend/tests/test_pg16_live_rls.py`
- **审计交付文档（4 文件）**：
  - `docs/audit/EAOP-QSR-W3-IMPLEMENTATION.md`
  - `docs/audit/EAOP-QSR-W3-ACCEPTANCE.md`
  - `docs/audit/EAOP-QSR-W3-DEFECT-CLOSURE-MATRIX.md`
  - `docs/audit/EAOP-QSR-W3-INTEGRATION-HANDOFF.md`

### 1.2 受保护目录与并发工作区零触碰证明
- `platform/`、`apps/iam-admin/`、`apps/eaop-console/`、`ai/`、`shared/`、`.github/`、`infrastructure/`：**0 文件变更**。
- 并行 Worktree `E:/EAOP-worktree-c2-remediation` (`fix/qsr-w2-iam-admin`) 与集团总控 Worktree (`integration/qsr-phase35`)：**完全隔离、零交叉改动**。
- 原始项目备份 `E:\ReconcileX`：**完全未触碰**。
- 历史分支 `feature/phase35-pg16-reliability`、`develop`、`main`：**完整保留，零变更**。

---

## 2. 跨模块集成依赖与运维注意事项（供总控 / W5 / C2R 对接）

1. **Docker 镜像打包 `shared/platform_core` 契约（高优先级对接项）**：
   - 在 Monorepo 源码目录与 GitHub Actions CI（`ci-reconcilex.yml`）中，`app/core/platform_bridge.py` 自动向上解析 `<repo>/shared/platform_core` 生效。
   - 现有 `apps/reconcilex/docker-compose.yml` 构建上下文为 `./backend`；后续构建新版本生产镜像 `reconcilex-backend` 时，需由 W5/C2R 同步调整为 Monorepo 构建上下文或将 `shared/platform_core` 与 `shared/iam_sdk` 一并打包至镜像 `/app/vendor/platform_core` 和 `/app/vendor/iam_sdk`。
2. **新增环境变量与生产配置默认值**：
   - `CORS_ALLOW_ORIGINS`（逗号分隔）：非开发环境严禁包含 `*`，生产 `.env` 必须配置明确来源（如集团控制台或 ReconcileX 域名）。
   - `TRUSTED_PROXY_IPS`（默认 `172.16.0.0/12,10.0.0.0/8,127.0.0.1`）：用于 `uvicorn --forwarded-allow-ips`，需与部署网关/Nginx 容器子网一致。
   - `ALLOWED_CONNECTOR_HOSTS`（可选白名单）：如生产需连接特定内网 SFTP/HTTP 合作方，可通过该配置显式放行，禁止放宽全局 SSRF 防护。
   - `IAM_FAIL_CLOSED_ON_REDIS_ERROR`（默认 `true`）：非开发环境 Redis 异常时 IAM 吊销检查保持 Fail-Closed。
   - SFTP 连接器在非开发环境强制要求配置 `host_key_fingerprint_sha256`（SHA256 指纹固定）。
3. **数据库迁移兼容性**：
   - 本阶段无新增 Alembic 迁移，当前 Head 保持 `0005_add_iam_identity_mapping`，与现网数据库完全兼容，可平滑升级应用层镜像。
4. **后续集团统一 AI 网关演进建议**：
   - ReconcileX 当前仍通过 `app/ai/llm_gateway.py`（已加固 `RX2-03` Fail-Closed PII 出站脱敏与 `RX2-05` 护栏）调用配置模型；后续阶段规划统一迁移至集团 `ai/model-gateway/`，届时可复用本阶段已完成的 `app/ai/pii.py` 前置脱敏契约。

---

## 3. 集成合并门禁清单

| 检查项 | 状态 | 说明 |
| :--- | :---: | :--- |
| 基线对齐 `integration/qsr-phase35@69a120b` | PASS | 无分叉冲突 |
| 后端全量单测 + W3 新增 13 项回归 | PASS | 86 passed, 0 failed |
| 隔离 PG16 FORCE RLS + Redis 7（Fail-Closed） | PASS | 9 passed, 0 skipped, 0 failed |
| 双活 Celery Worker 多租户并发与 Watchdog | PASS | `LIVE_CELERY_MULTIWORKER_PASS` |
| 前端 TypeScript 检查 + Vite 生产构建 | PASS | 退出码 0（170 modules） |
| Nginx `nginx -t` + `docker compose config -q` | PASS | 均退出码 0 |
| 本地隔离浏览器 E2E 验收（7/7） | PASS | 0 console error, 0 HTTP error |
| 敏感信息 / 内网 IP / 私钥扫描 | PASS | `SECRET_AND_LAN_IP_SCAN_CLEAN` |
| 现网 16 容器 + 磁盘零扰动核验 | PASS | 隔离资源 100% 清理，现网 0 变化 |
| 推送 `origin/fix/qsr-w3-reconcilex` 与 GitHub CI | 待提交推送后确认 | 详见提交报告 |
