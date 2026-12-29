# EAOP Phase 4 业务应用 #2 — SupplyChainX 供应链智能平台后端实现规范

- **服务名称**：`eaop-supplychainx-api`
- **监听端口**：`8101`
- **源码目录**：`apps/supplychainx/backend/`
- **研发分支**：`feature/supplychainx`（基线 `origin/develop@3bf715f`）
- **逻辑数据库**：`eaop_supplychainx`（独立 PG16 逻辑库，独立 `alembic_version = 0001_init_supplychainx`，双非超管 `NOBYPASSRLS` 角色 `eaop_scx_owner` / `eaop_scx_app`）
- **Redis 前缀**：`eaop:scx:`（默认 Fail-Closed）

---

## 1. 总体分层与依赖合规性

SupplyChainX 位于 EAOP 三层架构的 **第三层（独立业务应用层 `apps/`）**，严格遵守 `EAOP-MODULE-BOUNDARY-AND-DEPENDENCY.md` 与 `EAOP-PG16-MODULE-INTEGRATION-CONTRACT.md`：

- **强制复用底座**：
  - `shared/platform_core`：`Session.after_begin` RLS 监听（`eaop_platform_core.rls`）、就绪探针评估（`eaop_platform_core.health`）、AI 出站与审计 PII 脱敏（`eaop_platform_core.redaction`）、外呼 SSRF 防护（`eaop_platform_core.ssrf`）。
  - `shared/iam_sdk`：RS256 JWKS 零信任验签、吊销检查、强制拦截 `X-Tenant-Id` 伪造与总部 `GROUP_HQ_SUPERVISORY_VIEW` 只读监管视图。
- **跨服务 HTTP 契约**：
  - 全部外呼均使用 `httpx.AsyncClient(trust_env=False, follow_redirects=False)` 并先执行短事务 `commit()` 与 SSRF 校验。
  - 高额采购单对接 `platform/approval`（`POST /api/v1/approvals/requests`，携带 `snapshot_payload` 与 `expected_snapshot_sha256`）。
  - 供应链风险归因对接 M3 `ai/model-gateway`（`POST /api/v1/ai/chat/completions`），无外网或上游异常时无缝降级至确定性规则引擎（`DETERMINISTIC_FALLBACK`）。

---

## 2. 四大核心业务领域（`/api/v1/scx/*`）

### 2.1 供应商与主数据治理（`/api/v1/scx/suppliers`）
- **档案与资质评分**：维护供应商档案、资质分（`0.00–100.00`）与风险等级自动映射（`LOW`/`MEDIUM`/`HIGH`/`CRITICAL`）。
- **状态机防线**：
  - 允许流转：`PENDING_REVIEW -> ACTIVE | DEACTIVATED`；`ACTIVE -> SUSPENDED | BLACKLISTED | DEACTIVATED`；`SUSPENDED -> ACTIVE | BLACKLISTED | DEACTIVATED`；`BLACKLISTED -> DEACTIVATED`。
  - `BLACKLISTED` 与 `DEACTIVATED` 严禁直接回退 `ACTIVE`。
- **阻断新单与杜绝复活旧单**：`assert_supplier_active_for_po()` 在采购单**创建、提交（DRAFT->PENDING/APPROVED）与审批通过**三个节点均实时校验供应商为 `ACTIVE`，否则返回 `409 SCX_SUPPLIER_BLOCKED`。

### 2.2 采购订单与入库三单匹配（`/api/v1/scx/purchase-orders`、`/api/v1/scx/receipts`）
- **多币种 `Decimal(18, 6)` 精确核算**：
  - 全链路使用 `app/core/money.py` 的 `Decimal` + `ROUND_HALF_EVEN`（银行家舍入）。
  - `Money.__add__` / `Money.__sub__` 严禁跨币种直接相加（抛出 `400 SCX_CURRENCY_MISMATCH`）；采购单列表聚合严格按币种分组输出 `totals_by_currency`。
- **`Idempotency-Key` 防重下单**：同键同负载幂等返回原 PO，同键异负载返回 `409 SCX_IDEMPOTENCY_CONFLICT`。
- **集团审批契约（SHA-256 快照 + SoD 异人复核）**：
  - 超币种阈值（默认 `CNY >= 50,000`、`USD/EUR >= 10,000`）自动进入 `PENDING_APPROVAL` 并生成规范化 JSON SHA-256 快照。
  - 审批决策强制校验 `identity.user_id != po.created_by`（`403 SCX_SOD_VIOLATION`）、`snapshot_sha256` 一致（`409 SCX_SNAPSHOT_MISMATCH`）与供应商仍处于 `ACTIVE`。
- **三单匹配（PO vs Receipt vs Invoice）**：
  - 校验币种一致、累计收货数不超过 `ordered_qty`（超收拦截 `409 SCX_THREE_WAY_MATCH_FAILED`）、发票金额与收货含税总额偏差在容差（默认 `0.010000`）内。
  - 仅当 `match_status == "MATCHED"` 时更新 PO 收货进度并自动入账多仓库存与只追加流水；存在金额差异时记录 `AMOUNT_VARIANCE` 且不入库。

### 2.3 多仓库存台账与预警（`/api/v1/scx/inventory`、`/api/v1/scx/alerts`）
- **并发防超扣**：`execute_inventory_movement()` 在 PG16 上使用 `SELECT ... FOR UPDATE` 行锁，配合 Redis 7 `eaop:scx:inv:lock:*` 分布式锁（Lua 安全释放）与进程内锁，严格校验 `available_qty = on_hand_qty - reserved_qty >= qty`，杜绝并发超卖或负库存。
- **不可变流水**：所有入库/扣减/预占/释放/盘点调整同步写入 `scx_inventory_ledger`（PG16 `BEFORE UPDATE OR DELETE` 只追加触发器保护）。
- **三类预警检测**：`/api/v1/scx/alerts/scan` 自动检测 `STOCKOUT`（`CRITICAL`）、`BELOW_SAFETY_STOCK`（`WARNING`）与 `SLOW_MOVING`（默认 >= 90 天无流水，`INFO`），避免重复生成未关闭告警。

### 2.4 供应链风险与 AI 智能研判（`/api/v1/scx/risk-assessments`）
- **短事务与强制脱敏**：先在短读事务内读取供应商/PO/库存告警上下文并执行 `await session.commit()`；随后强制通过 `eaop_platform_core.redaction.mask_pii_dict` 与 `redact_sensitive_text` 脱敏手机号、邮箱、银行卡号、API Key 与 JWT 后，再发起 M3 Model Gateway 外呼。
- **无外网确定性降级**：当 `MODEL_GATEWAY_BASE_URL` 未配置、网络不可达或上游返回非 200 时，自动使用确定性规则引擎生成风险评分、严重级别、归因摘要与处置建议（`source_mode = "DETERMINISTIC_FALLBACK"`）。

---

## 3. 数据库表清单（11 表全量 PG16 FORCE RLS + 2 张 Append-Only 表）

| 序号 | 表名 | 所属领域 | PG16 FORCE RLS | Append-Only 触发器 |
|---:|---|---|---:|---:|
| 1 | `scx_suppliers` | 供应商主数据 | 是 | — |
| 2 | `scx_purchase_orders` | 采购订单头 | 是 | — |
| 3 | `scx_purchase_order_lines` | 采购订单行 | 是 | — |
| 4 | `scx_receipts` | 收货单与三单匹配 | 是 | — |
| 5 | `scx_receipt_lines` | 收货单明细 | 是 | — |
| 6 | `scx_warehouses` | 多仓主数据 | 是 | — |
| 7 | `scx_inventory_balances` | 实时库存余额 | 是 | — |
| 8 | `scx_inventory_ledger` | 库存流水账 | 是 | **是 (`BEFORE UPDATE OR DELETE`)** |
| 9 | `scx_inventory_alerts` | 安全/缺货/呆滞预警 | 是 | — |
| 10 | `scx_risk_assessments` | 风险与 AI 归因记录 | 是 | — |
| 11 | `scx_audit_events` | 安全与业务审计日志 | 是 | **是 (`BEFORE UPDATE OR DELETE`)** |

---

## 4. 运维、可观测与容器基线

- **探针与指标**：`GET /health/live`（200）、`GET /health/ready`（PG16 `SELECT 1` + Redis 真实 `PING`，按 `HEALTH_REQUIRE_REDIS` 语义返回 200/503）、`GET /metrics`（`eaop_scx_*` Prometheus 指标）。
- **非 root 容器**：`apps/supplychainx/backend/Dockerfile` 使用 `python:3.12-slim-bookworm`，创建 UID/GID `10001` 非 root 用户 `appuser`，暴露端口 `8101`。
- **CI 门禁**：`.github/workflows/ci-supplychainx.yml` 包含 3 个强门禁 Job（0 `continue-on-error`）：单测与 Alembic 往返、真实 `postgres:16-bookworm` + `redis:7-alpine` 集成门禁、非 root Docker 构建检查。
