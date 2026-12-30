# EAOP Phase 4 业务应用 #4 — IndustrialX 工业智能平台后端实现规范

- **服务名称**：`eaop-industrialx-api`
- **监听端口**：`8103`
- **源码目录**：`apps/industrialx/backend/`
- **研发分支**：`feature/industrialx`（基线 `origin/develop@df8c8e9`）
- **逻辑数据库**：`eaop_industrialx`（独立 PG16 逻辑库，独立 `alembic_version = 0001_init_industrialx`，双非超管 `NOBYPASSRLS` 角色 `eaop_indx_owner` / `eaop_indx_app`）
- **Redis 前缀**：`eaop:indx:`（默认 Fail-Closed）

---

## 1. 总体分层与依赖合规性

IndustrialX 位于 EAOP 三层架构的 **第三层（独立业务应用层 `apps/`）**，严格遵守 `EAOP-MODULE-BOUNDARY-AND-DEPENDENCY.md` 与 `EAOP-PG16-MODULE-INTEGRATION-CONTRACT.md`：

- **强制复用底座**：
  - `shared/platform_core`：`Session.after_begin` RLS 监听（`eaop_platform_core.rls`）、就绪探针评估（`eaop_platform_core.health`）、AI 出站与审计 PII/凭证脱敏（`eaop_platform_core.redaction`）、外呼 SSRF 防护（`eaop_platform_core.ssrf`）。
  - `shared/iam_sdk`：RS256 JWKS 零信任验签、吊销检查、强制拦截 `X-Tenant-Id` 伪造与总部 `GROUP_HQ_SUPERVISORY_VIEW` 只读监管视图。
- **跨服务 HTTP 契约**：
  - 全部外呼均使用 `httpx.AsyncClient(trust_env=False, follow_redirects=False)` 并先执行短事务 `commit()` 与 SSRF 校验。
  - 高风险停线维护工单审批对接 `platform/approval`（`POST /api/v1/approvals/requests`，携带 `snapshot_payload` 与 `expected_snapshot_sha256`）。
  - AI 故障根因诊断对接 M3 `ai/model-gateway`（`POST /api/v1/ai/chat/completions`），上游不可用或未配置时无缝降级至确定性工业规则诊断引擎（`DETERMINISTIC_FALLBACK`）。

---

## 2. 四大工业智能核心领域（`/api/v1/indx/*`）

### 2.1 产线与设备资产台账（`/api/v1/indx/equipment`）
- **产线与设备主数据**：支持产线登记（`POST/GET /equipment/lines`）与设备资产台账管理（`POST/GET /equipment`、`GET /equipment/{equipment_id}`），维护健康评分（`0.00–100.00`）。
- **四态状态机（`RUNNING | MAINTENANCE | STOPPED | DECOMMISSIONED`）**：
  - `POST /equipment/{equipment_id}/transition` 控制受控状态迁移，`DECOMMISSIONED` 为不可逆终态。
  - **报废全链路阻断**：设备进入 `DECOMMISSIONED` 后，全链路阻断新建工单、提交历史 `DRAFT` 工单、审批/开工/结案以及传感器遥测写入，统一返回 **`409 INDX_EQUIPMENT_DECOMMISSIONED`**。

### 2.2 工业遥测采集与异常预警（`/api/v1/indx/telemetry`、`/api/v1/indx/alerts`）
- **版本化阈值/漂移规则**：支持 `TEMPERATURE`、`VIBRATION`、`CURRENT`、`OEE`、`PRESSURE`、`RPM` 六类工业指标，支持告警阈值、严重阈值与相对基线漂移百分比阈值；同规则码发布新版本自动递增版本号并停用旧版本。
- **`Idempotency-Key` 防重与冲突拦截**：
  - 同键同规范化 SHA-256 载荷返回幂等回放（`idempotent_replay: true`），不重复写入遥测或告警。
  - 同键异载荷返回 **`409 INDX_IDEMPOTENCY_CONFLICT`**。
- **自动异常告警与健康度联动**：命中规则自动生成 `indx_anomaly_alerts` 告警并扣减设备健康评分；支持告警确认（`/acknowledge`）与闭环解决（`/resolve`）。
- **不可变遥测流水**：`indx_telemetry_records` 绑定 PG16 `BEFORE UPDATE OR DELETE` Append-Only 触发器，禁止事后篡改或删除历史传感器记录。

### 2.3 预测性维护工单与集团审批（`/api/v1/indx/work-orders`）
- **多币种 `Decimal(18, 6)` 备件与维修成本核算**：
  - 全链路采用 `app/core/money.py`（`Decimal` + `ROUND_HALF_EVEN` 银行家舍入），备件明细 `line_total = quantity * unit_cost`。
  - `Money.__add__` / `Money.__sub__` 严禁跨币种直接相加（抛出 `400 INDX_CURRENCY_MISMATCH`）；工单汇总严格按币种分组输出 `cost_totals_by_currency`。
- **高风险停线维护集团审批（SHA-256 + SoD 403）**：
  - 涉及停线（`requires_line_stoppage=true`）或 `CRITICAL` 优先级工单提交时进入 `PENDING_APPROVAL`，生成规范化业务快照 SHA-256，并在短事务 `commit()` 后外呼集团审批中心。
  - 审批决策接口（`/approval-decision`）强制校验 **SoD 异人复核**（审批人不得为创建人或提交人，否则返回 **`403 INDX_SOD_VIOLATION`**）与 `expected_snapshot_sha256` 一致性（不一致返回 **`409 INDX_SNAPSHOT_MISMATCH`**）。
- **强制完工验收回执门禁**：
  - 结案接口（`POST /work-orders/{id}/close`）强制核验已挂载并校验通过的完工验收回执（`completion_receipt_verified == True` 且包含有效 `receipt_ref` 与 64 位 SHA-256 摘要），无验收回执结案返回 **`409 INDX_COMPLETION_RECEIPT_REQUIRED`**。

### 2.4 AI 智能故障根因诊断（`/api/v1/indx/ai-diagnostics`）
- **短事务提交 + 强制出站脱敏**：先在短读事务内汇聚设备台账、近期异常遥测、未关闭告警与工单上下文并执行 `await session.commit()`；随后强制经 `eaop_platform_core.redaction.mask_pii_dict` 与 `redact_sensitive_text` 脱敏运维人员邮箱、手机号、PLC 凭证/API Key 与 JWT，再通过 SSRF 白名单校验外呼 M3 Model Gateway。
- **确定性工业规则无缝降级**：当 `MODEL_GATEWAY_BASE_URL` 未配置、上游超时或返回非 200 时，无缝降级至确定性工业故障根因诊断引擎（`source_mode = "DETERMINISTIC_FALLBACK"`，识别轴承磨损过热、机械不平衡、热过载、电气过载、OEE 损失等根因）。

---

## 3. 数据库表清单（9 表全量 PG16 FORCE RLS + 2 张 Append-Only 表）

| 序号 | 表名 | 所属领域 | PG16 FORCE RLS | Append-Only 触发器 |
|---:|---|---|---:|---:|
| 1 | `indx_production_lines` | 产线主数据 | 是 | — |
| 2 | `indx_equipment_assets` | 设备资产台账与状态机 | 是 | — |
| 3 | `indx_telemetry_rules` | 版本化遥测阈值与漂移规则 | 是 | — |
| 4 | `indx_telemetry_records` | 工业传感器时序遥测流水 | 是 | **是 (`BEFORE UPDATE OR DELETE`)** |
| 5 | `indx_anomaly_alerts` | 异常预警记录 | 是 | — |
| 6 | `indx_work_orders` | 预测性维护工单与审批/回执 | 是 | — |
| 7 | `indx_work_order_spare_parts` | 多币种备件与维修成本明细 | 是 | — |
| 8 | `indx_ai_diagnostics` | AI 故障根因诊断报告 | 是 | — |
| 9 | `indx_work_order_audit_events` | 工单与安全审计事件流水 | 是 | **是 (`BEFORE UPDATE OR DELETE`)** |

---

## 4. 运维、可观测与容器基线

- **探针与指标**：`GET /health/live`（200）、`GET /health/ready`（PG16 `SELECT 1` + Redis 真实 `PING`，按 `HEALTH_REQUIRE_REDIS` 语义返回 200/503）、`GET /metrics`（`eaop_indx_*` Prometheus 指标）。
- **非 root 容器**：`apps/industrialx/backend/Dockerfile` 基于 `python:3.12-slim-bookworm`，创建 UID/GID `10001` 非 root 用户 `appuser`，暴露端口 `8103`。
- **CI 门禁**：`.github/workflows/ci-industrialx.yml` 包含 3 个强门禁 Job（0 `continue-on-error`）：单测与 Alembic 往返、真实 `postgres:16-bookworm` + `redis:7-alpine` 集成门禁、非 root Docker 构建检查。
