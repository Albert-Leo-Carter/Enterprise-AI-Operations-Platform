<script setup lang="ts">
import { onMounted, ref } from 'vue'
import AppLayout from '@/components/AppLayout.vue'
import ModalDialog from '@/components/ModalDialog.vue'
import MoneyText from '@/components/MoneyText.vue'
import PaginationBar from '@/components/PaginationBar.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import {
  getCarryoverSummaryApi,
  listCarryoversApi,
  reopenCarryoverApi,
} from '@/api/carryovers'
import { useAuthStore } from '@/stores/auth'
import type { CarryoverSummary, CrossPeriodCarryover } from '@/types/api'
import {
  calcDaysDiff,
  extractApiError,
  formatDateTime,
  formatShortId,
  getCarryoverStatusMeta,
  getReconScopeMeta,
} from '@/utils/formatters'

const auth = useAuthStore()

const summary = ref<CarryoverSummary>({
  open_count: 0,
  open_amount: '0.0000',
  settled_count: 0,
  settled_amount: '0.0000',
  expired_count: 0,
  expired_amount: '0.0000',
  cancelled_count: 0,
})

const items = ref<CrossPeriodCarryover[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const statusFilter = ref('')
const businessKeyFilter = ref('')
const overdueOnly = ref(false)
const loading = ref(false)
const errorMsg = ref('')
const successMsg = ref('')

// Reopen Modal
const reopenOpen = ref(false)
const reopenTarget = ref<CrossPeriodCarryover | null>(null)
const reopenReason = ref('')
const reopening = ref(false)

const todayStr = new Date().toISOString().slice(0, 10)

function sideLabel(side: string): string {
  const m: Record<string, string> = { LEFT: '基准侧', RIGHT: '核对侧', THIRD: 'ERP 侧' }
  return m[side] || side
}

function agingMeta(item: CrossPeriodCarryover): { text: string; tone: 'blue' | 'amber' | 'red' | 'green' | 'gray' } {
  if (item.status === 'SETTLED') {
    const settleDate = item.settled_biz_date || (item.settled_at ? item.settled_at.slice(0, 10) : null)
    const days = settleDate ? calcDaysDiff(item.origin_biz_date, settleDate) : 0
    return { text: `T+${Math.max(0, days)} 冲销`, tone: 'green' }
  }
  if (item.status === 'CANCELLED') {
    return { text: '已退回', tone: 'gray' }
  }
  const remain = calcDaysDiff(todayStr, item.target_settle_date)
  if (remain < 0 || item.status === 'EXPIRED_UNSETTLED') {
    return { text: `已超期 ${Math.abs(remain)} 天`, tone: 'red' }
  }
  if (remain <= 3) {
    return { text: `剩余 ${remain} 天`, tone: 'amber' }
  }
  return { text: `剩余 ${remain} 天`, tone: 'blue' }
}

async function load() {
  loading.value = true
  errorMsg.value = ''
  try {
    const [sum, list] = await Promise.all([
      getCarryoverSummaryApi(),
      listCarryoversApi({
        status: statusFilter.value || undefined,
        business_key: businessKeyFilter.value.trim() || undefined,
        overdue_only: overdueOnly.value || undefined,
        page: page.value,
        page_size: pageSize.value,
      }),
    ])
    summary.value = sum
    items.value = list.items
    total.value = list.total
  } catch (err) {
    errorMsg.value = extractApiError(err, '加载跨期挂账台账失败')
  } finally {
    loading.value = false
  }
}

function openReopenModal(item: CrossPeriodCarryover) {
  reopenTarget.value = item
  reopenReason.value = '超期仍未收到对端到账流水，需退回人工排查并联系渠道核实'
  reopenOpen.value = true
}

async function confirmReopen() {
  if (!reopenTarget.value || !reopenReason.value.trim()) return
  reopening.value = true
  errorMsg.value = ''
  successMsg.value = ''
  try {
    await reopenCarryoverApi(reopenTarget.value.id, reopenReason.value.trim())
    reopenOpen.value = false
    successMsg.value = `挂账单 ${reopenTarget.value.match_business_key} 已退回异常工作台重新排查。`
    await load()
  } catch (err) {
    errorMsg.value = extractApiError(err, '退回异常工作台失败')
  } finally {
    reopening.value = false
  }
}

onMounted(load)
</script>

<template>
  <AppLayout>
    <div class="page-header">
      <div>
        <h1 class="page-title">跨期挂账滚存台账</h1>
        <p class="page-desc">追踪因 T+1 / 跨月结算时差入池的在途挂账，后续批次到达自动冲销，超期自动触发红牌预警。</p>
      </div>
      <div class="page-actions">
        <button class="btn btn-outline" :disabled="loading" @click="load">刷新台账</button>
      </div>
    </div>

    <div v-if="errorMsg" class="alert-error">{{ errorMsg }}</div>
    <div v-if="successMsg" class="alert-success">{{ successMsg }}</div>

    <div class="kpi-grid-3">
      <div class="kpi-card">
        <div class="kpi-label">
          <span>在途待核销挂账池</span>
          <span class="badge badge-amber">在途</span>
        </div>
        <div class="kpi-value">{{ summary.open_count }} 笔</div>
        <div class="kpi-foot">
          <span>待冲销总额 <MoneyText :amount="summary.open_amount" tone="neutral" /></span>
        </div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label">
          <span>已自动跨期冲销</span>
          <span class="badge badge-green">已平账</span>
        </div>
        <div class="kpi-value" style="color: #059669">{{ summary.settled_count }} 笔</div>
        <div class="kpi-foot">
          <span>已冲销金额 <MoneyText :amount="summary.settled_amount" /></span>
        </div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label">
          <span>超期未达预警</span>
          <span class="badge" :class="summary.expired_count > 0 ? 'badge-red' : 'badge-gray'">预警</span>
        </div>
        <div class="kpi-value" :style="{ color: summary.expired_count > 0 ? '#dc2626' : '#0f172a' }">
          {{ summary.expired_count }} 笔
        </div>
        <div class="kpi-foot">
          <span>超期金额 <MoneyText :amount="summary.expired_amount" tone="danger" /></span>
          <span>已退回 {{ summary.cancelled_count }} 笔</span>
        </div>
      </div>
    </div>

    <section class="card card-flush">
      <div class="toolbar">
        <div class="toolbar-group">
          <select
            v-model="statusFilter"
            class="select select-sm"
            style="width: 175px"
            @change="page = 1; load()"
          >
            <option value="">全部挂账状态</option>
            <option value="OPEN_CARRYOVER">在途待核销</option>
            <option value="SETTLED">已自动跨期冲销</option>
            <option value="EXPIRED_UNSETTLED">超期未达预警</option>
            <option value="CANCELLED">已退回人工排查</option>
          </select>
          <input
            v-model="businessKeyFilter"
            class="input input-sm"
            style="width: 220px"
            placeholder="按业务单号精确/模糊筛选..."
            @keyup.enter="page = 1; load()"
          />
          <label class="check-inline">
            <input v-model="overdueOnly" type="checkbox" @change="page = 1; load()" />
            <span>仅查看超期/逾截止日挂账</span>
          </label>
          <button class="btn btn-outline btn-sm" @click="page = 1; load()">查询</button>
        </div>
        <span class="muted" style="font-size: 12.5px">共 {{ total }} 条台账记录</span>
      </div>

      <div class="table-wrap">
        <table class="table">
          <thead>
            <tr>
              <th>业务单号</th>
              <th>核对方向</th>
              <th class="col-num">预期金额</th>
              <th>业务/截止日</th>
              <th>状态</th>
              <th>冲销与关联</th>
              <th style="width: 96px">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in items" :key="item.id">
              <td>
                <div class="cell-primary mono">{{ item.match_business_key }}</div>
                <div class="cell-sub">
                  <StatusBadge :meta="getReconScopeMeta(item.recon_scope)" />
                </div>
              </td>
              <td class="col-nowrap">
                <span>{{ sideLabel(item.anchor_side) }}</span>
                <span class="muted" style="margin: 0 4px">→</span>
                <strong>{{ sideLabel(item.waiting_side) }}</strong>
              </td>
              <td class="col-num col-nowrap"><MoneyText :amount="item.expected_amount" tone="neutral" /></td>
              <td class="col-nowrap">
                <div>{{ item.origin_biz_date }} ~ {{ item.target_settle_date }}</div>
                <div class="cell-sub">
                  <StatusBadge :label="agingMeta(item).text" :tone="agingMeta(item).tone" />
                </div>
              </td>
              <td><StatusBadge :meta="getCarryoverStatusMeta(item.status)" dot /></td>
              <td>
                <template v-if="item.settled_amount">
                  <div class="col-nowrap"><MoneyText :amount="item.settled_amount" /></div>
                  <div class="cell-sub">
                    <RouterLink to="/recon-jobs">冲销 {{ formatShortId(item.settled_job_id) }}</RouterLink>
                  </div>
                  <div v-if="item.settled_at" class="cell-sub muted">
                    {{ formatDateTime(item.settled_at).slice(0, 16) }}
                  </div>
                </template>
                <template v-else>
                  <RouterLink to="/recon-jobs" class="muted" style="font-size: 12px">
                    来源 {{ formatShortId(item.origin_job_id) }}
                  </RouterLink>
                </template>
              </td>
              <td class="col-nowrap">
                <button
                  v-if="
                    (item.status === 'OPEN_CARRYOVER' || item.status === 'EXPIRED_UNSETTLED') &&
                    auth.hasPermission('resolution:propose')
                  "
                  class="btn btn-danger-outline btn-sm"
                  @click="openReopenModal(item)"
                >
                  退回异常
                </button>
                <span v-else class="muted" style="font-size: 12px">已完结</span>
              </td>
            </tr>
            <tr v-if="!loading && items.length === 0">
              <td colspan="7" class="empty-state">
                <div class="empty-state-title">暂无符合条件的跨期挂账记录</div>
                <div class="empty-state-desc">在异常工作台将跨期差异确认挂账后，将自动进入本滚存台账跟踪。</div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <PaginationBar
        :total="total"
        :page="page"
        :page-size="pageSize"
        @update:page="(p) => { page = p; load() }"
        @update:page-size="(s) => { pageSize = s; page = 1; load() }"
      />
    </section>

    <!-- Reopen Modal -->
    <ModalDialog
      :open="reopenOpen"
      title="退回挂账单至异常工作台"
      :subtitle="reopenTarget ? `业务单号：${reopenTarget.match_business_key} · 金额 ¥${reopenTarget.expected_amount}` : ''"
      width="520px"
      @close="reopenOpen = false"
    >
      <div class="alert-warning" style="margin-bottom: 12px">
        退回后该挂账单将置为「已退回」，并重新打开关联异常供财务人员执行调账或外部核查。
      </div>
      <div class="form-group">
        <label class="field-label">退回原因说明 *</label>
        <textarea v-model="reopenReason" class="textarea" rows="3" required />
      </div>
      <template #footer>
        <button class="btn btn-outline" type="button" @click="reopenOpen = false">取消</button>
        <button
          class="btn btn-danger"
          type="button"
          :disabled="reopening || !reopenReason.trim()"
          @click="confirmReopen"
        >
          {{ reopening ? '正在退回...' : '确认退回异常台' }}
        </button>
      </template>
    </ModalDialog>
  </AppLayout>
</template>

<style scoped>
.check-inline {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: var(--text-secondary);
  cursor: pointer;
}
</style>
