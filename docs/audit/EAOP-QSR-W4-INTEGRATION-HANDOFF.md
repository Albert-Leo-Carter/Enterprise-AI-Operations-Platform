# EAOP QSR-W4 集团集成交接单（Integration Handoff）

- **交付模块**：`ai/model-gateway/`（M3）+ `ai/agent-engine/`（M4）
- **交付分支**：`fix/qsr-w4-ai-m3-m4`
- **基线提交**：`origin/integration/qsr-phase35@196cc6e`
- **交接目标**：EAOP 集团总控复审与 `integration/qsr-phase35` 集成窗口
- **交接日期**：2026-12-29

---

## 1. 变更范围与并行防冲突边界证明

### 1.1 全部改动文件清单（仅限 `ai/model-gateway/`、`ai/agent-engine/` 与 4 份 W4 审计报告）
- **M3 Model Gateway（16 文件）**：
  - `ai/model-gateway/Dockerfile`（打包 `shared/platform_core` 至 `/shared/platform_core` 并加入 `PYTHONPATH`）
  - `ai/model-gateway/app/core/platform_bridge.py`（新增）
  - `ai/model-gateway/app/core/iam_auth.py`
  - `ai/model-gateway/app/security/ssrf.py`
  - `ai/model-gateway/app/adapters/base.py`
  - `ai/model-gateway/app/adapters/claude.py`
  - `ai/model-gateway/app/adapters/gemini.py`
  - `ai/model-gateway/app/adapters/ollama.py`
  - `ai/model-gateway/app/routing/rate_limiter.py`
  - `ai/model-gateway/app/services/registry_service.py`
  - `ai/model-gateway/app/services/invocation_service.py`
  - `ai/model-gateway/app/services/analytics_service.py`
  - `ai/model-gateway/app/api/v1/invoke.py`
  - `ai/model-gateway/tests/test_adapters.py`
  - `ai/model-gateway/tests/test_crypto_keys.py`
  - `ai/model-gateway/tests/test_iam_security_rls.py`
  - `ai/model-gateway/tests/test_rate_limiter.py`
  - `ai/model-gateway/tests/test_w4_security_regressions.py`（新增）
- **M4 Agent Engine（14 文件）**：
  - `ai/agent-engine/Dockerfile`（打包 `shared/platform_core` 至 `/shared/platform_core` 并加入 `PYTHONPATH`）
  - `ai/agent-engine/app/core/platform_bridge.py`（新增）
  - `ai/agent-engine/app/core/config.py`
  - `ai/agent-engine/app/core/iam_auth.py`
  - `ai/agent-engine/app/core/security.py`
  - `ai/agent-engine/app/clients/model_gateway.py`
  - `ai/agent-engine/app/runtime/coordinator.py`
  - `ai/agent-engine/app/runtime/langgraph_engine.py`
  - `ai/agent-engine/app/services/run_service.py`
  - `ai/agent-engine/app/tools/executor.py`
  - `ai/agent-engine/tests/conftest.py`
  - `ai/agent-engine/tests/test_concurrency_and_recovery.py`
  - `ai/agent-engine/tests/test_tools_and_hitl.py`
  - `ai/agent-engine/tests/test_w4_security_regressions.py`（新增）
- **W4 审计交付报告（4 文件）**：
  - `docs/audit/EAOP-QSR-W4-IMPLEMENTATION.md`
  - `docs/audit/EAOP-QSR-W4-ACCEPTANCE.md`
  - `docs/audit/EAOP-QSR-W4-DEFECT-CLOSURE-MATRIX.md`
  - `docs/audit/EAOP-QSR-W4-INTEGRATION-HANDOFF.md`

### 1.2 并行防冲突与受保护红线零触碰证明
- **与 W5 明确划界**：`ai/model-gateway/app/core/health.py` 与 `ai/agent-engine/app/core/health.py`（`C2R-01`）：**0 字节修改**，与 W5 零合并冲突。
- **公共与受保护目录**：`shared/`、`.github/workflows/`、`platform/`、`apps/`、`infrastructure/`、`tests/scripts/`：**0 文件变更**。
- **现网与外部路径**：未触碰现网容器、现网 DB/Redis、`E:\ReconcileX` 及其他 Worktree；未合入 `integration/qsr-phase35`/`develop`/`main`。

---

## 2. 跨模块集成与运维配置说明（供总控 / W5 / 后续部署参考）

1. **新增配置项**：
   - `COORDINATOR_FAIL_CLOSED_ON_REDIS_ERROR`（Agent Engine，默认 `True`）：当生产环境配置了 `REDIS_URL` 时，Redis 不可达或认证失败将直接返回 HTTP 503（`UPSTREAM_UNAVAILABLE`），杜绝静默降级至进程内内存锁引发多实例脑裂。未配置 `REDIS_URL` 的本地单机/测试环境仍可正常使用内存协调器。
2. **安全白名单配置提示**：
   - `ALLOWED_INTERNAL_TOOL_HOSTS`（Agent Engine）：仅在该白名单内的内网主机才允许 `INTERNAL_REST` 工具透传用户 RS256 Bearer JWT，上线前请按实际内网业务服务域名（如 ReconcileX 内部域名）显式配置。
   - `ALLOWED_INTERNAL_ENDPOINTS`（Model Gateway）：仅在该白名单内的内网模型主机（如内网 Ollama/vLLM）才允许跳过公网 DNS/私有 IP SSRF 拦截。
3. **公共契约兼容性**：
   - `GatewayRateLimiter` 与 `RunCoordinator` 完整保留 W1 统一的 `probe_health()`、`check_health()`、`reset_connection(expected_client=None)` 与 `reset_redis_connection(expected_client=None)` 契约，与 W5（`C2R-01`）无缝兼容。
4. **数据库迁移兼容性**：
   - 本批次无新增 Alembic 迁移（M3 保持 `0001_init_model_gateway`、M4 保持 `0002_init_agent_engine`），与现有 `eaop_ai` Schema 100% 兼容。

---

## 3. 集成合并门禁清单

| 检查项 | 状态 | 证据 |
| :--- | :---: | :--- |
| 基于 `origin/integration/qsr-phase35@196cc6e` 拉取专属分支 | PASS | `fix/qsr-w4-ai-m3-m4` |
| 2 项 Critical + 8 项 High（含 T-05/T-06）+ 4 项关联 Medium 全部关闭 | PASS | 见 `EAOP-QSR-W4-DEFECT-CLOSURE-MATRIX.md` |
| `ai/*/app/core/health.py` 与受保护目录零修改 | PASS | `git diff --name-only origin/integration/qsr-phase35` 核验 |
| 本地 M3/M4 单测与 Alembic 迁移往返 | PASS | M3 43 passed / M4 31 passed / Alembic 0001 & 0002 exit 0 |
| `CI - EAOP Model Gateway (M3)`（含实时 PG16 + Redis 7） | PASS | Run `52437948568` (`success`) |
| `CI - EAOP Agent Engine (M4)`（含实时 PG16 + Redis 7） | PASS | Run `52436672290` (`success`) |
| `CI - EAOP M3/M4/Console Deployment Readiness`（含 Docker 构建） | PASS | Run `52437948733` (`success`) |
