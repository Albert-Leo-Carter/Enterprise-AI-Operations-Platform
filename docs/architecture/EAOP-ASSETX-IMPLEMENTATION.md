# EAOP Phase 4 业务应用 #5（收官业务应用）— AssetX 企业资产管理平台后端实现规范

- **服务名称**：`eaop-assetx-api`
- **监听端口**：`8104`
- **源码目录**：`apps/assetx/backend/`
- **研发分支**：`feature/assetx`（基线 `origin/develop@9ddfe07`，`v4.1.0-go-dualstack`）
- **逻辑数据库**：`eaop_assetx`（独立 PG16 逻辑库，独立 `alembic_version = 0001_init_assetx`，双非超管 `NOBYPASSRLS` 角色 `eaop_assetx_owner` / `eaop_assetx_app`）
- **Redis 前缀**：`eaop:assetx:`（默认 Fail-Closed）

---

## 1. 总体分层与依赖合规性

AssetX 位于 EAOP 三层架构的 **第三层（独立业务应用层 `apps/`）**，严格遵守 `EAOP-MODULE-BOUNDARY-AND-DEPENDENCY.md` 与 `EAOP-PG16-MODULE-INTEGRATION-CONTRACT.md`：

- **强制复用底座（零修改共享目录）**：
  - `shared/platform_core`：`Session.after_begin` RLS 监听（`eaop_platform_core.rls`）、就绪探针评估（`eaop_platform_core.health`）、AI 出站与审计 PII/凭证脱敏（`eaop_platform_core.redaction`）、外呼 SSRF 防护（`eaop_platform_core.ssrf`）。
  - `shared/iam_sdk`：RS256 JWKS 零信任验签、吊销检查、强制拦截 `X-Tenant-Id` 伪造与总部 `GROUP_HQ_SUPERVISORY_VIEW` 只读监管视图。
- **跨服务 HTTP 契约**：
  - 全部外呼均使用 `httpx.AsyncClient(trust_env=False, follow_redirects=False)` 并先执行短事务 `commit()` 与 SSRF 校验。
  - 高价值资产跨部门调拨与资产处置报废审批对接 `platform/approval`（`POST /api/v1/approvals/requests`，携带 `snapshot_payload` 与 `expected_snapshot_sha256`）。
  - AI 资产利用率与残值研判对接 M3 `ai/model-gateway`（`POST /api/v1/ai/chat/completions`），上游不可用或未配置时无缝降级至确定性规则引擎（`DETERMINISTIC_FALLBACK`）。

---

## 2. 四大企业资产管理核心领域（`/api/v1/assetx/*`）

### 2.1 固定与无形资产全生命周期台账（`/api/v1/assetx/assets`）
- **主数据台账**：支持固定资产（`FIXED`）与无形资产（`INTANGIBLE`）建账（`POST/GET /assets`、`GET /assets/{asset_id}`），维护租户内唯一资产编号（`asset_code`）与条码（`barcode`）、采购原值、残值率、残值（`Decimal(18, 6)`）、使用年限（月）、折旧方法与实时账面净值（`net_book_value`）。
- **四态状态机（`IN_USE | IDLE | MAINTENANCE | DISPOSED`）**：
  - `POST /assets/{asset_id}/transition` 控制受控状态迁移，`DISPOSED` 为严格不可逆终态。
  - **报废全链路阻断**：资产进入 `DISPOSED` 后，全链路阻断状态回退、新领用/分配（`POST /assets/{asset_id}/assign`）、新建调拨/处置单、旧 `DRAFT` 调拨/处置单提交以及显式折旧计提，统一返回 **`409 ASSETX_ASSET_DISPOSED`**。

### 2.2 确定性折旧引擎与多币种台账（`/api/v1/assetx/depreciation`）
- **确定性 `Decimal(18, 6)`（`ROUND_HALF_EVEN`）核算**：
  - 全链路采用 `app/core/money.py`（`Decimal` + `ROUND_HALF_EVEN` 银行家舍入）。
  - 支持直线法（`STRAIGHT_LINE`：`monthly = (acquisition_cost - salvage_value) / useful_life_months`）与双倍余额递减法（`DOUBLE_DECLINING`：`monthly = opening_nbv * (2 / useful_life_months)`），并严格保护残值下限（绝不计提至低于 `salvage_value`）。
  - `Money.__add__` / `Money.__sub__` 严禁跨币种直接相加/相减（抛出 **`400 ASSETX_CURRENCY_MISMATCH`**）；月度折旧汇总严格按 ISO 币种分组输出 `totals_by_currency`。
- **按账期 `Idempotency-Key` 幂等月度计提（`POST /depreciation/run`）**：
  - 同 `Idempotency-Key` + 规范化载荷 SHA-256 一致：返回 **`HTTP 200`** 幂等重放（`idempotent_replay: true`），绝不重复计提折旧。
  - 同 `Idempotency-Key` + 异载荷：返回 **`409 ASSETX_IDEMPOTENCY_CONFLICT`**。
  - 折旧流水写入 `assetx_depreciation_entries`（PG16 `BEFORE UPDATE OR DELETE` Append-Only 触发器 + `(tenant_id, asset_id, fiscal_period)` 唯一约束）。

### 2.3 资产调拨、处置与集团审批（`/api/v1/assetx/transfers`、`/api/v1/assetx/disposals`）
- **跨部门调拨与处置审批（SHA-256 快照 + SoD 403）**：
  - 高价值资产调拨（账面净值 `>= HIGH_VALUE_APPROVAL_THRESHOLD` 或显式 `force_group_approval=true`）及资产处置报废提交时进入 `PENDING_APPROVAL`，生成规范化业务快照 SHA-256，并在短事务 `commit()` 后外呼集团审批中心。
  - 审批决策接口（`/approval-decision`）强制校验 **SoD 异人复核**（审批人不得为创建人或提交人，否则返回 **`403 ASSETX_SOD_VIOLATION`**）与 `expected_snapshot_sha256` 一致性（不一致返回 **`409 ASSETX_SNAPSHOT_MISMATCH`**）。
  - 资产处置单按同币种计算 `gain_loss_amount = proceeds_amount - net_book_value`（跨币种返回 **`400 ASSETX_CURRENCY_MISMATCH`**）。
- **强制实物交接/处置回执门禁**：
  - 调拨结案（`POST /transfers/{id}/complete`）与处置结案（`POST /disposals/{id}/complete`）强制核验已挂载并校验通过的实物交接/处置回执（有效 `receipt_ref` 与 64 位 SHA-256 摘要），无回执结案统一返回 **`409 ASSETX_HANDOVER_RECEIPT_REQUIRED`**。
  - 处置单结案后永久将主资产流转至不可逆终态 `DISPOSED`。

### 2.4 盘点与 AI 资产利用率/残值研判（`/api/v1/assetx/inventories`、`/api/v1/assetx/ai-insights`）
- **实物盘点与差异记录**：支持登记盘点结果与盘盈（`SURPLUS`）/盘亏（`SHORTAGE`）/损坏（`DAMAGED`）/账实相符（`MATCHED`）记录及核销闭环（`POST /inventories/{count_id}/reconcile`）。
- **短事务 `commit()` + 出站脱敏 + SSRF 防护 + 确定性降级**：
  - Phase 1 短读事务汇聚资产台账、近期折旧流水、领用次数与未核销盘点差异后立即 `await session.commit()`。
  - Phase 2 强制经 `eaop_platform_core.redaction.mask_pii_dict` 与 `redact_sensitive_text` 脱敏保管人邮箱、手机号与敏感密钥，再经 `eaop_platform_core.ssrf.validate_endpoint_url` 校验后外呼 M3 Model Gateway。
  - 上游未配置、超时或返回非 200 时无缝降级至确定性资产利用率与残值研判引擎（`source_mode = "DETERMINISTIC_FALLBACK"`）。

---

## 3. 数据库表清单（9 表全量 PG16 FORCE RLS + 2 张 Append-Only 表）

| 序号 | 表名 | 所属领域 | PG16 FORCE RLS | Append-Only 触发器 |
|---:|---|---|---:|---:|
| 1 | `assetx_assets` | 固定与无形资产主台账与状态机 | 是 | — |
| 2 | `assetx_asset_assignments` | 资产领用与保管人历史 | 是 | — |
| 3 | `assetx_depreciation_runs` | 月度折旧幂等批次头表 | 是 | — |
| 4 | `assetx_depreciation_entries` | 不可变折旧流水明细台账 | 是 | **是 (`BEFORE UPDATE OR DELETE`)** |
| 5 | `assetx_transfers` | 跨部门资产调拨与审批/交接回执 | 是 | — |
| 6 | `assetx_disposals` | 资产处置报废与审批/处置回执 | 是 | — |
| 7 | `assetx_inventory_counts` | 实物盘点与盘盈/盘亏差异记录 | 是 | — |
| 8 | `assetx_ai_insights` | AI 资产利用率与残值研判报告 | 是 | — |
| 9 | `assetx_audit_events` | 资产与安全审计事件流水 | 是 | **是 (`BEFORE UPDATE OR DELETE`)** |

---

## 4. 运维、可观测与容器基线

- **探针与指标**：`GET /health/live`（200）、`GET /health/ready`（PG16 `SELECT 1` + Redis 真实 `PING`，按 `HEALTH_REQUIRE_REDIS` 语义返回 200/503）、`GET /metrics`（`eaop_assetx_*` Prometheus 指标）。
- **非 root 容器**：`apps/assetx/backend/Dockerfile` 基于 `python:3.12-slim-bookworm`，创建 UID/GID `10001` 非 root 用户 `appuser`，暴露端口 `8104`。
- **CI 门禁**：`.github/workflows/ci-assetx.yml` 包含 3 个强门禁 Job（0 `continue-on-error`）：单测与 Alembic 往返、真实 `postgres:16-bookworm` + `redis:7-alpine` 集成门禁、非 root Docker 构建检查。
