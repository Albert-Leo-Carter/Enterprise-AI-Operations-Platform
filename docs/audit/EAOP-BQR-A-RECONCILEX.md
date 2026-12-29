# EAOP BQR-A — ReconcileX 业务账务正确性与冷归档专项整改报告

- **分支**: `fix/bqr-reconcilex-accounting`（基于最新 `origin/develop`）
- **允许修改范围**: 仅限 `apps/reconcilex/` 与 `docs/audit/EAOP-BQR-A-RECONCILEX.md`
- **日期**: 2026-12-29

---

## 1. 整改清单与闭环验证

| 编号 | 级别 | 整改项 | 关键变更文件 | 回归测试 | 状态 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **RX01** | P1 | 禁止无回执直接平账（`REQUEST_REIMPORT` / `TRIGGER_ERP_SYNC`） | `app/engines/reverify/engine.py`<br>`app/services/exception_service.py`<br>`app/services/batch_ops_service.py`<br>`tests/test_full_e2e_integration.py`<br>`tests/test_v11_carryover_rollover.py` | `test_rx01_reverify_engine_blocks_reimport_and_erp_sync_without_receipt`<br>`test_rx01_api_single_and_batch_require_real_reimport_and_erp_sync` | CLOSED |
| **RX02** | P1 | 子集匹配多解禁止重复扣款 + 无容差恒等式校验 | `app/engines/reconciler/engine.py`<br>`app/services/recon_service.py` | `test_rx02_subset_multi_solution_no_double_deduction_and_exact_identity` | CLOSED |
| **RX03** | P1 | 币种贯穿去重、批次汇总与对账匹配，拒绝混币/跨币直平 | `app/engines/standardizer/pipeline.py`<br>`app/services/standardization_runner.py`<br>`app/engines/reconciler/engine.py`<br>`app/services/recon_service.py` | `test_rx03_currency_in_dedup_hash_mixed_batch_rejected_and_cross_currency_unmatched`<br>`test_rx03_api_rejects_cross_currency_recon_job` | CLOSED |
| **RX04** | P1 | 主池严格按任务 `biz_date_start/end` 过滤 | `app/services/recon_service.py` | `test_rx04_main_pool_date_filter_single_day_cross_month_and_boundaries` | CLOSED |
| **RX05** | P1 | 部分调账复核失败后余量持久化与作废恢复（杜绝 409 锁死） | `app/services/exception_service.py`<br>`app/api/v1/exceptions.py`<br>`app/schemas/exception.py` | `test_rx05_and_rx06_partial_adjustment_recovery_void_and_pending_reverify_filter` | CLOSED |
| **RX06** | P2 | 已批待复核（`PENDING_REVERIFY`）筛选与单笔复核入口对齐 | `app/services/exception_service.py`<br>`frontend/src/views/ExceptionWorkbenchView.vue`<br>`frontend/src/utils/formatters.ts` | `test_rx05_and_rx06_partial_adjustment_recovery_void_and_pending_reverify_filter` + `vue-tsc` / `vite build` | CLOSED |
| **RX07** | — | JSON 浮点精度保持（W3 `RX-05` 已修，回归确认） | `app/engines/standardizer/pipeline.py` | `test_rx07_json_exact_decimal_no_float64_drift` | VERIFIED |
| **RX08** | P1 | 先落库提交冷归档记录与审计日志，再执行可重试热文件清理 | `app/services/archive_service.py` | `test_rx08_commit_before_prune_preserves_hot_files_on_db_commit_failure` | CLOSED |
| **RX09** | P2 | 定时归档 SQL 排除已核验批次并推进游标（防止 51+ 批次漏扫） | `app/services/archive_service.py` | `test_rx09_scheduled_archive_excludes_verified_batches_and_reaches_51_plus` | CLOSED |
| **UI03** | P3 | 窄屏（390px）侧栏抽屉化/可折叠 | `frontend/src/components/AppLayout.vue` | `vue-tsc --noEmit` + `vite build` | CLOSED |

---

## 2. 核心修复说明

1. **RX01（执行回执核验）**：
   - `verify_exception_resolution` 将 `REQUEST_REIMPORT` / `TRIGGER_ERP_SYNC` 与纯非资金标记动作解耦，要求 `execution_receipt_verified=True` 且基于真实新入账流水重算 `after_diff == 0.0000`；未收到真实回执前严禁将 `after_diff` 置零。
   - 批量处置审批在 `REQUEST_REIMPORT` / `TRIGGER_ERP_SYNC` 场景下不再自动触发立即复核闭环，保持 `APPROVED` 与异常 `PENDING_REVERIFY` 待新流水到账后复核。
2. **RX02（多解解耦与单次计入守恒）**：
   - S4 多解 `AMBIGUOUS_MATCH` 设为 `diff_amount = 0.0000` 且标记 `counts_toward_diff: False`，原流水留待 S5 一次性计入差额；引擎末端按 `transaction_id` 校验每笔流水在计入差额异常中最多出现一次，严格保证无容差恒等式 `left_total_amount - right_total_amount == net_diff_amount`。
3. **RX03（全链路币种隔离）**：
   - 去重哈希与复合键纳入 `currency`；标准化阶段拒绝同一批次混合多币种；对账引擎 S1/S2/S3/S4/S5/S5A 全阶段要求币种一致；任务创建阶段拦截跨币种/混币种任务（HTTP 422）。
4. **RX04（账期边界过滤）**：
   - `_load_tx_records` 严格按任务 `biz_date_start` 与 `biz_date_end` 过滤主池流水，覆盖单日、跨月及源时区边界时间。
5. **RX05（部分调账与作废恢复）**：
   - 部分调账复核失败后自动持久化剩余差额到异常记录并将旧处置单置为 `PARTIALLY_APPLIED`、重新开放异常为 `OPEN`，支持后续分次补齐；同时新增 `POST /api/v1/exceptions/{exception_id}/resolutions/{resolution_id}/void` 支持作废待执行/待审单据，彻底杜绝 409 永久锁死。
6. **RX06 & UI03（前后端状态与窄屏适配）**：
   - 统一异常筛选、状态字典与单笔复核入口为 `PENDING_REVERIFY`（后端兼容旧 `APPROVED` 查询别名），送审表单仅在 `OPEN` / `AI_ANALYZED` / `REJECTED` 状态下展示。
   - `AppLayout.vue` 在 `<= 768px`（含 390px）将侧栏切换为抽屉导航并精简顶栏，避免主内容区截断。
7. **RX08 & RX09（冷归档原子性与防饥饿）**：
   - `archive_single_batch_sync` 改为先 `session.commit()` 持久化 `VERIFIED` 归档记录与审计日志，再在独立可重试分支中清理热文件并二次提交 `hot_source_pruned=True`。
   - `run_tenant_cold_archive_sync` 在 SQL 中通过 `~exists(ColdArchiveRecord.status == 'VERIFIED')` 排除已核验批次，并结合 `(business_date_end, created_at, id)` 游标分页推进，彻底消除 50 批次配额饥饿问题。

---

## 3. 验收命令与结果

- **后端全量 Pytest**: `pytest -q`（`apps/reconcilex/backend`）— 见本次提交验收输出（含 `tests/test_bqr_a_accounting_and_archive.py` 全部新回归测试）。
- **前端类型检查与构建**: `npx vue-tsc --noEmit` + `npx vite build`（`apps/reconcilex/frontend`）— 零报错通过。
- **防冲突红线校验**: `git diff --stat origin/develop` 仅包含 `apps/reconcilex/` 与 `docs/audit/EAOP-BQR-A-RECONCILEX.md`。
