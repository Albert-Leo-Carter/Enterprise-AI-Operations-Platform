<template>
  <div class="assetx-page">
    <div class="assetx-page-header">
      <div>
        <h1 class="assetx-page-title">确定性折旧引擎与多币种台账</h1>
        <p class="assetx-page-subtitle">
          直线法 / 双倍余额递减法按账期 Idempotency-Key 幂等计提，Decimal(18, 6) 分币种汇总与 Append-Only 不可变折旧流水
        </p>
      </div>
    </div>

    <!-- KPI Cards -->
    <div class="assetx-kpi-grid">
      <div class="assetx-kpi-card">
        <div class="assetx-kpi-label">已查询折旧流水笔数</div>
        <div class="assetx-kpi-value" data-testid="kpi-dep-count">{{ entries.length }}</div>
        <div class="assetx-kpi-sub">
          <span>覆盖账期 {{ distinctPeriods }} 个</span>
        </div>
      </div>

      <div class="assetx-kpi-card">
        <div class="assetx-kpi-label">分币种折旧计提总额 (Decimal)</div>
        <div v-if="Object.keys(depTotalsByCurrency).length === 0" class="assetx-kpi-value">—</div>
        <div v-else class="assetx-ccy-pills" data-testid="kpi-dep-totals">
          <el-tag
            v-for="(amt, ccy) in depTotalsByCurrency"
            :key="ccy"
            type="warning"
            effect="plain"
            class="assetx-mono"
          >
            {{ formatCurrencyAmount(ccy, amt) }}
          </el-tag>
        </div>
        <div class="assetx-kpi-sub">
          <span>严格按 ISO 币种隔离核算</span>
        </div>
      </div>

      <div class="assetx-kpi-card">
        <div class="assetx-kpi-label">分币种期末净值汇总 (Closing NBV)</div>
        <div v-if="Object.keys(closingNbvByCurrency).length === 0" class="assetx-kpi-value">—</div>
        <div v-else class="assetx-ccy-pills" data-testid="kpi-closing-nbv">
          <el-tag
            v-for="(amt, ccy) in closingNbvByCurrency"
            :key="ccy"
            type="success"
            effect="plain"
            class="assetx-mono"
          >
            {{ formatCurrencyAmount(ccy, amt) }}
          </el-tag>
        </div>
        <div class="assetx-kpi-sub">
          <span>ROUND_HALF_EVEN 银行家舍入</span>
        </div>
      </div>
    </div>

    <!-- Monthly Idempotent Depreciation Runner -->
    <section class="assetx-card">
      <h3 class="assetx-section-title">按账期执行月度幂等折旧计提（POST /api/v1/assetx/depreciation/run）</h3>
      <div class="assetx-toolbar">
        <el-input
          v-model="runForm.fiscal_period"
          placeholder="账期 YYYY-MM"
          style="width: 140px"
          data-testid="dep-period-input"
        />

        <el-select
          v-model="runForm.method_filter"
          clearable
          placeholder="全部折旧方法"
          style="width: 210px"
          data-testid="dep-method-select"
        >
          <el-option label="直线法 (STRAIGHT_LINE)" value="STRAIGHT_LINE" />
          <el-option label="双倍余额递减 (DOUBLE_DECLINING)" value="DOUBLE_DECLINING" />
        </el-select>

        <el-input
          v-model="runForm.idempotency_key"
          placeholder="Idempotency-Key（留空自动生成）"
          style="width: 260px"
          data-testid="dep-idem-input"
        />

        <el-button size="small" plain @click="regenerateIdemKey">生成新 Key</el-button>

        <el-button
          type="primary"
          :loading="running"
          :disabled="!auth.canWrite('assetx:depreciation:run')"
          data-testid="run-depreciation-btn"
          @click="handleRunDepreciation"
        >
          执行月度折旧计提
        </el-button>
      </div>

      <!-- Last Run Result Banner -->
      <div v-if="lastRun" class="assetx-run-result" data-testid="dep-run-result">
        <div style="display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-bottom: 8px">
          <el-tag :type="lastRun.idempotent_replay ? 'warning' : 'success'" effect="dark" data-testid="dep-replay-badge">
            {{ lastRun.idempotent_replay ? 'HTTP 200 幂等重放 (idempotent_replay: true)' : 'HTTP 201 新建计提批次' }}
          </el-tag>
          <span class="assetx-mono" style="font-size: 13px">
            账期 {{ lastRun.fiscal_period }} · 处理资产 {{ lastRun.assets_processed }} 项
          </span>
          <span class="assetx-mono" style="font-size: 12px; color: #64748b">
            Key: {{ lastRun.idempotency_key }}
          </span>
        </div>

        <div class="assetx-ccy-pills" style="margin-bottom: 6px">
          <el-tag
            v-for="(amt, ccy) in lastRun.totals_by_currency"
            :key="ccy"
            type="success"
            effect="plain"
            class="assetx-mono"
          >
            {{ formatCurrencyAmount(ccy, amt, 6) }}
          </el-tag>
          <span v-if="Object.keys(lastRun.totals_by_currency || {}).length === 0" style="font-size: 12px; color: #64748b">
            本账期无可计提资产或均已计提完成
          </span>
        </div>

        <div class="assetx-sha-box">Payload SHA-256: {{ lastRun.payload_sha256 }}</div>
      </div>
    </section>

    <!-- Append-Only Depreciation Entries Table -->
    <section class="assetx-card">
      <div class="assetx-toolbar">
        <el-input
          v-model="filters.fiscal_period"
          clearable
          placeholder="按账期过滤 (YYYY-MM)"
          style="width: 170px"
          @keyup.enter="loadEntries"
          @clear="loadEntries"
        />
        <el-input
          v-model="filters.currency"
          clearable
          placeholder="按币种过滤 (CNY/USD)"
          style="width: 160px"
          @keyup.enter="loadEntries"
          @clear="loadEntries"
        />
        <el-button :loading="loading" @click="loadEntries">查询折旧流水</el-button>
      </div>

      <el-alert v-if="loadError" type="error" :title="loadError" show-icon :closable="false" style="margin-bottom: 12px" />

      <div class="assetx-table-scroll">
        <el-table :data="entries" v-loading="loading" stripe border empty-text="当前条件暂无折旧流水记录">
          <el-table-column prop="fiscal_period" label="账期" width="100" />
          <el-table-column label="资产编号" min-width="130">
            <template #default="{ row }">
              <span class="assetx-mono" style="font-weight: 600">{{ row.asset_code }}</span>
            </template>
          </el-table-column>
          <el-table-column label="折旧方法" width="135">
            <template #default="{ row }">
              <el-tag size="small" effect="plain">
                {{ row.depreciation_method === 'DOUBLE_DECLINING' ? '双倍余额递减' : '直线法' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="期初净值" min-width="140" align="right">
            <template #default="{ row }">
              <span class="assetx-mono">{{ formatCurrencyAmount(row.currency, row.opening_nbv) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="本期折旧额" min-width="140" align="right">
            <template #default="{ row }">
              <span class="assetx-mono" style="color: #b45309; font-weight: 600">
                {{ formatCurrencyAmount(row.currency, row.depreciation_amount) }}
              </span>
            </template>
          </el-table-column>
          <el-table-column label="期末净值" min-width="140" align="right">
            <template #default="{ row }">
              <span class="assetx-mono">{{ formatCurrencyAmount(row.currency, row.closing_nbv) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="幂等键" min-width="170">
            <template #default="{ row }">
              <span class="assetx-mono" style="font-size: 11px; color: #475569">{{ row.idempotency_key }}</span>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="120" fixed="right">
            <template #default="{ row }">
              <el-button
                size="small"
                link
                type="primary"
                data-testid="open-dep-ledger-drawer"
                @click="openEntryDrawer(row)"
              >
                不可变流水
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <!-- Append-Only Depreciation Ledger Drawer (Race-Condition Guarded) -->
    <el-drawer
      v-model="entryDrawer.visible.value"
      title="Append-Only 不可变折旧流水明细"
      size="520px"
      @close="entryDrawer.close()"
    >
      <div v-loading="entryDrawer.loading.value">
        <el-alert
          type="info"
          show-icon
          :closable="false"
          style="margin-bottom: 14px"
          data-testid="append-only-banner"
          title="PG16 Append-Only 审计保护：assetx_depreciation_entries 已启用 BEFORE UPDATE OR DELETE 触发器，折旧流水永久不可篡改或删除。"
        />
        <template v-if="entryDrawer.data.value">
          <el-descriptions :column="1" border size="small">
            <el-descriptions-item label="流水 ID">
              <span class="assetx-mono">{{ entryDrawer.data.value.id }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="计提批次 Run ID">
              <span class="assetx-mono">{{ entryDrawer.data.value.run_id }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="资产编号 / 账期">
              <span class="assetx-mono">{{ entryDrawer.data.value.asset_code }} · {{ entryDrawer.data.value.fiscal_period }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="折旧方法">
              {{ entryDrawer.data.value.depreciation_method }}
            </el-descriptions-item>
            <el-descriptions-item label="期初净值 (Decimal 6)">
              <span class="assetx-mono">
                {{ formatCurrencyAmount(entryDrawer.data.value.currency, entryDrawer.data.value.opening_nbv, 6) }}
              </span>
            </el-descriptions-item>
            <el-descriptions-item label="本期折旧额 (Decimal 6)">
              <span class="assetx-mono" style="font-weight: 700; color: #b45309">
                {{ formatCurrencyAmount(entryDrawer.data.value.currency, entryDrawer.data.value.depreciation_amount, 6) }}
              </span>
            </el-descriptions-item>
            <el-descriptions-item label="累计折旧 (Decimal 6)">
              <span class="assetx-mono">
                {{ formatCurrencyAmount(entryDrawer.data.value.currency, entryDrawer.data.value.accumulated_depreciation, 6) }}
              </span>
            </el-descriptions-item>
            <el-descriptions-item label="期末净值 (Decimal 6)">
              <span class="assetx-mono" style="font-weight: 700">
                {{ formatCurrencyAmount(entryDrawer.data.value.currency, entryDrawer.data.value.closing_nbv, 6) }}
              </span>
            </el-descriptions-item>
            <el-descriptions-item label="Idempotency-Key">
              <span class="assetx-mono">{{ entryDrawer.data.value.idempotency_key }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="Trace ID">
              <span class="assetx-mono">{{ entryDrawer.data.value.trace_id || '—' }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="入账时间">
              {{ formatDateTime(entryDrawer.data.value.created_at) }}
            </el-descriptions-item>
          </el-descriptions>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { listDepreciationEntriesApi, runDepreciationApi } from '@/api/assetx'
import { extractErrorMessage } from '@/api/client'
import { useDrawerGuard } from '@/composables/useDrawerGuard'
import { useAuthStore } from '@/stores/auth'
import type { DepreciationEntry, DepreciationMethod, DepreciationRunResult } from '@/types/assetx'
import {
  createIdempotencyKey,
  currentFiscalPeriod,
  formatCurrencyAmount,
  formatDateTime,
  isValidFiscalPeriod,
  sumAmountsByCurrency,
} from '@/utils/format'

const auth = useAuthStore()

const entries = ref<DepreciationEntry[]>([])
const loading = ref(false)
const loadError = ref('')
const running = ref(false)
const lastRun = ref<DepreciationRunResult | null>(null)

const filters = reactive({
  fiscal_period: '',
  currency: '',
})

const runForm = reactive({
  fiscal_period: currentFiscalPeriod(),
  method_filter: '' as '' | DepreciationMethod,
  idempotency_key: createIdempotencyKey('dep'),
})

const distinctPeriods = computed(() => new Set(entries.value.map((e) => e.fiscal_period)).size)

const depTotalsByCurrency = computed(() =>
  sumAmountsByCurrency(entries.value.map((e) => ({ currency: e.currency, amount: e.depreciation_amount })))
)

const closingNbvByCurrency = computed(() =>
  sumAmountsByCurrency(entries.value.map((e) => ({ currency: e.currency, amount: e.closing_nbv })))
)

function regenerateIdemKey(): void {
  runForm.idempotency_key = createIdempotencyKey('dep')
}

async function loadEntries(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    entries.value = await listDepreciationEntriesApi({
      fiscal_period: filters.fiscal_period.trim() || undefined,
      currency: filters.currency.trim() || undefined,
    })
  } catch (err) {
    loadError.value = extractErrorMessage(err, '加载折旧流水失败')
  } finally {
    loading.value = false
  }
}

async function handleRunDepreciation(): Promise<void> {
  const period = runForm.fiscal_period.trim()
  if (!isValidFiscalPeriod(period)) {
    ElMessage.warning('账期格式必须为 YYYY-MM（例如 2026-12）')
    return
  }
  const key = runForm.idempotency_key.trim() || createIdempotencyKey('dep')
  runForm.idempotency_key = key

  running.value = true
  try {
    const result = await runDepreciationApi(
      {
        fiscal_period: period,
        method_filter: runForm.method_filter || null,
        idempotency_key: key,
      },
      key
    )
    lastRun.value = result
    if (result.idempotent_replay) {
      ElMessage.info(`幂等重放（HTTP 200）：已返回历史批次结果，未重复计提`)
    } else {
      ElMessage.success(`折旧计提完成：共处理 ${result.assets_processed} 项资产`)
    }
    await loadEntries()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '月度折旧计提失败'))
  } finally {
    running.value = false
  }
}

const entryDrawer = useDrawerGuard<DepreciationEntry>()

function openEntryDrawer(row: DepreciationEntry): void {
  void entryDrawer.openWith(
    async (signal) => {
      const freshList = await listDepreciationEntriesApi(
        { fiscal_period: row.fiscal_period, currency: row.currency, limit: 200 },
        signal
      )
      return freshList.find((item) => item.id === row.id) || row
    },
    (err) => extractErrorMessage(err, '加载不可变折旧流水失败')
  )
}

onMounted(() => {
  void loadEntries()
})
</script>

<style scoped>
.assetx-run-result {
  background: #f8fafc;
  border: 1px solid var(--assetx-border);
  border-radius: 8px;
  padding: 12px;
}
</style>
