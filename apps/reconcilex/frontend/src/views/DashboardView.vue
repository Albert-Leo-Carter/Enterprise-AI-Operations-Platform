<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import AppLayout from '@/components/AppLayout.vue'
import MoneyText from '@/components/MoneyText.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import {
  getAnalyticsOverviewApi,
  listDataSourcesApi,
  listImportBatchesApi,
} from '@/api/dataCenter'
import { listJobsApi } from '@/api/reconciliation'
import { useAuthStore } from '@/stores/auth'
import type {
  AnalyticsOverview,
  DataSource,
  ImportBatch,
  ReconciliationJob,
} from '@/types/api'
import {
  extractApiError,
  getBatchStatusMeta,
  getExceptionTypeMeta,
  getJobStatusMeta,
  getReconScopeMeta,
} from '@/utils/formatters'

const auth = useAuthStore()

const loading = ref(true)
const errorMsg = ref('')
const windowDays = ref(30)

const overview = ref<AnalyticsOverview>({
  engine: 'postgresql',
  window_days: 30,
  total_jobs: 0,
  total_batches: 0,
  completed_batches: 0,
  active_sources_by_type: { ORDER: 0, PAYMENT: 0, ERP: 0 },
  total_matched_amount: '0.0000',
  total_carryover_settled_amount: '0.0000',
  total_net_diff_amount: '0.0000',
  overall_match_rate_pct: '0.00',
  open_exceptions_count: 0,
  unresolved_exceptions_count: 0,
  total_exceptions_count: 0,
  pending_single_approvals: 0,
  pending_batch_approvals: 0,
  carryover_open_count: 0,
  carryover_open_amount: '0.0000',
  carryover_settled_count: 0,
  carryover_settled_amount: '0.0000',
  carryover_expired_count: 0,
  carryover_expired_amount: '0.0000',
  daily_trend: [],
  exception_breakdown: [],
  carryover_aging: [],
})

const sources = ref<DataSource[]>([])
const batches = ref<ImportBatch[]>([])
const jobs = ref<ReconciliationJob[]>([])

const canApprove = computed(
  () => auth.hasPermission('approval:approve_l1') || auth.hasPermission('approval:approve_l2')
)

const sourceNameMap = computed(() => {
  const map: Record<string, DataSource> = {}
  for (const s of sources.value) map[s.id] = s
  return map
})

const totalActiveSources = computed(() => {
  const s = overview.value.active_sources_by_type
  return (s.ORDER || 0) + (s.PAYMENT || 0) + (s.ERP || 0)
})

const totalPendingApprovals = computed(
  () => overview.value.pending_single_approvals + overview.value.pending_batch_approvals
)

const exceptionBreakdownRows = computed(() => {
  const total = Math.max(overview.value.total_exceptions_count, 1)
  return overview.value.exception_breakdown.map((m) => ({
    ...m,
    meta: getExceptionTypeMeta(m.exception_type),
    pct: Math.round((m.count / total) * 100),
  }))
})

// Pure SVG trend chart coordinates (match rate 0..100%)
const trendChart = computed(() => {
  const pts = overview.value.daily_trend
  const width = 520
  const height = 170
  const padL = 36
  const padR = 18
  const padT = 16
  const padB = 28
  const plotW = width - padL - padR
  const plotH = height - padT - padB

  if (pts.length === 0) {
    return { width, height, padL, padT, plotH, points: [], polyline: '', area: '' }
  }

  const coords = pts.map((p, idx) => {
    const x =
      pts.length === 1 ? padL + plotW / 2 : padL + (idx / (pts.length - 1)) * plotW
    const rateNum = Math.min(100, Math.max(0, Number(p.match_rate_pct || 0)))
    const y = padT + plotH - (rateNum / 100) * plotH
    return {
      x: Math.round(x * 10) / 10,
      y: Math.round(y * 10) / 10,
      rateNum,
      label: p.biz_date.slice(5),
      point: p,
    }
  })

  const polyline = coords.map((c) => `${c.x},${c.y}`).join(' ')
  const baseY = padT + plotH
  const area = `${coords[0].x},${baseY} ${polyline} ${coords[coords.length - 1].x},${baseY}`

  return { width, height, padL, padT, plotH, points: coords, polyline, area }
})

async function loadDashboard() {
  loading.value = true
  errorMsg.value = ''
  try {
    const [ov, ds, b, j] = await Promise.all([
      getAnalyticsOverviewApi(windowDays.value),
      auth.hasPermission('datasource:read') ? listDataSourcesApi(true) : Promise.resolve([]),
      auth.hasPermission('import:read') ? listImportBatchesApi(undefined, 5) : Promise.resolve([]),
      listJobsApi(5),
    ])
    overview.value = ov
    sources.value = ds
    batches.value = b
    jobs.value = j
  } catch (err) {
    errorMsg.value = extractApiError(err, '加载指挥中心聚合指标失败')
  } finally {
    loading.value = false
  }
}

function setWindow(days: number) {
  windowDays.value = days
  loadDashboard()
}

onMounted(loadDashboard)
</script>

<template>
  <AppLayout>
    <div class="page-header">
      <div>
        <h1 class="page-title">业财对账指挥中心</h1>
        <p class="page-desc">
          基于 PostgreSQL 16 精确聚合（全租户零采样失真），实时洞察平账率趋势、未平账敞口与跨期挂账账龄。
        </p>
      </div>
      <div class="page-actions">
        <div class="tab-bar">
          <button type="button" class="tab-btn" :class="{ active: windowDays === 7 }" @click="setWindow(7)">
            近 7 天
          </button>
          <button type="button" class="tab-btn" :class="{ active: windowDays === 30 }" @click="setWindow(30)">
            近 30 天
          </button>
          <button type="button" class="tab-btn" :class="{ active: windowDays === 90 }" @click="setWindow(90)">
            近 90 天
          </button>
        </div>
        <button class="btn btn-outline" :disabled="loading" @click="loadDashboard">刷新</button>
        <RouterLink to="/recon-jobs" class="btn btn-primary">发起对账任务</RouterLink>
      </div>
    </div>

    <div v-if="errorMsg" class="alert-error">{{ errorMsg }}</div>

    <!-- 6-Card Server-Aggregated Executive KPI Strip -->
    <div class="kpi-grid-3">
      <div class="kpi-card">
        <div class="kpi-label">
          <span>累计已匹配金额</span>
          <span class="badge badge-green">综合平账率 {{ overview.overall_match_rate_pct }}%</span>
        </div>
        <div class="kpi-value"><MoneyText :amount="overview.total_matched_amount" /></div>
        <div class="kpi-foot">
          <span>跨期自动冲销 <MoneyText :amount="overview.total_carryover_settled_amount" /></span>
          <span>共 {{ overview.total_jobs }} 个任务</span>
        </div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label">
          <span>未平账净敞口</span>
          <RouterLink to="/exceptions" class="kpi-link">查看异常 →</RouterLink>
        </div>
        <div class="kpi-value"><MoneyText :amount="overview.total_net_diff_amount" tone="danger" /></div>
        <div class="kpi-foot">
          <span>待排查 OPEN: <strong style="color: #dc2626">{{ overview.open_exceptions_count }}</strong> 笔</span>
          <span>未闭环 {{ overview.unresolved_exceptions_count }} / 总 {{ overview.total_exceptions_count }} 笔</span>
        </div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label">
          <span>在途跨期挂账池</span>
          <RouterLink to="/carryovers" class="kpi-link">挂账台账 →</RouterLink>
        </div>
        <div class="kpi-value"><MoneyText :amount="overview.carryover_open_amount" tone="neutral" /></div>
        <div class="kpi-foot">
          <span>在途 {{ overview.carryover_open_count }} 笔 · 已冲销 {{ overview.carryover_settled_count }} 笔</span>
          <span v-if="overview.carryover_expired_count > 0" style="color: #dc2626; font-weight: 600">
            超期 {{ overview.carryover_expired_count }} 笔
          </span>
          <span v-else style="color: #059669">无超期预警</span>
        </div>
      </div>

      <div v-if="canApprove" class="kpi-card">
        <div class="kpi-label">
          <span>待我审批单据</span>
          <RouterLink to="/approvals" class="kpi-link">前往审批 →</RouterLink>
        </div>
        <div class="kpi-value" :style="{ color: totalPendingApprovals > 0 ? '#b45309' : '#0f172a' }">
          {{ totalPendingApprovals }} 单
        </div>
        <div class="kpi-foot">
          <span>单笔待批 {{ overview.pending_single_approvals }} 单</span>
          <span>批量待批 {{ overview.pending_batch_approvals }} 单</span>
        </div>
      </div>

      <div v-else class="kpi-card">
        <div class="kpi-label">
          <span>账单导入批次</span>
          <RouterLink to="/import-batches" class="kpi-link">导入中心 →</RouterLink>
        </div>
        <div class="kpi-value">{{ overview.total_batches }} 批</div>
        <div class="kpi-foot">
          <span>已完成 {{ overview.completed_batches }} 批</span>
          <span>SHA-256 幂等防重</span>
        </div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label">
          <span>已接入活跃数据源</span>
          <RouterLink v-if="auth.hasPermission('datasource:read')" to="/data-sources" class="kpi-link">配置 →</RouterLink>
        </div>
        <div class="kpi-value">{{ totalActiveSources }} 个</div>
        <div class="kpi-foot">
          <span>
            订单 {{ overview.active_sources_by_type.ORDER || 0 }} ·
            支付 {{ overview.active_sources_by_type.PAYMENT || 0 }} ·
            ERP {{ overview.active_sources_by_type.ERP || 0 }}
          </span>
        </div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label">
          <span>当前审批风控策略</span>
          <RouterLink v-if="auth.hasPermission('tenant:manage_users')" to="/users" class="kpi-link">调整阈值 →</RouterLink>
        </div>
        <div class="kpi-value policy-val">
          L1 ≤ ¥{{ Number(auth.profile?.approval_policy?.low_risk_threshold || '10000').toLocaleString() }}
        </div>
        <div class="kpi-foot">
          <span>高危双复核 &gt; ¥{{ Number(auth.profile?.approval_policy?.high_risk_threshold || '50000').toLocaleString() }}</span>
          <span>SoD 强制隔离</span>
        </div>
      </div>
    </div>

    <!-- Visual Analytics Row -->
    <div class="grid-2" style="margin-bottom: 18px">
      <section class="card">
        <div class="card-header">
          <div>
            <h2 class="card-title">业务日平账率趋势（近 {{ windowDays }} 天）</h2>
            <div class="card-subtitle">按对账业务日聚合统计自动平账率（含跨期冲销）</div>
          </div>
          <span class="badge badge-gray">PG16 聚合</span>
        </div>

        <div v-if="trendChart.points.length === 0" class="empty-state" style="padding: 30px 12px">
          <div class="empty-state-title">时间窗口内暂无对账趋势数据</div>
          <div class="empty-state-desc">发起对账任务后，此处将自动绘制按日平账率折线与差额走势。</div>
        </div>

        <div v-else>
          <svg
            :viewBox="`0 0 ${trendChart.width} ${trendChart.height}`"
            class="trend-svg"
            role="img"
            aria-label="对账平账率趋势图"
          >
            <defs>
              <linearGradient id="rxAreaGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stop-color="#2563eb" stop-opacity="0.22" />
                <stop offset="100%" stop-color="#2563eb" stop-opacity="0.02" />
              </linearGradient>
            </defs>
            <!-- Horizontal gridlines -->
            <g stroke="#e2e8f0" stroke-width="1" stroke-dasharray="3 3">
              <line :x1="trendChart.padL" :x2="trendChart.width - 18" :y1="trendChart.padT" :y2="trendChart.padT" />
              <line
                :x1="trendChart.padL"
                :x2="trendChart.width - 18"
                :y1="trendChart.padT + trendChart.plotH / 2"
                :y2="trendChart.padT + trendChart.plotH / 2"
              />
              <line
                :x1="trendChart.padL"
                :x2="trendChart.width - 18"
                :y1="trendChart.padT + trendChart.plotH"
                :y2="trendChart.padT + trendChart.plotH"
              />
            </g>
            <g fill="#64748b" font-size="10.5">
              <text x="4" :y="trendChart.padT + 4">100%</text>
              <text x="10" :y="trendChart.padT + trendChart.plotH / 2 + 4">50%</text>
              <text x="16" :y="trendChart.padT + trendChart.plotH + 4">0%</text>
            </g>

            <polygon v-if="trendChart.points.length > 1" :points="trendChart.area" fill="url(#rxAreaGrad)" />
            <polyline
              v-if="trendChart.points.length > 1"
              :points="trendChart.polyline"
              fill="none"
              stroke="#1d4ed8"
              stroke-width="2.4"
              stroke-linejoin="round"
            />

            <g v-for="(pt, idx) in trendChart.points" :key="pt.point.biz_date">
              <circle :cx="pt.x" :cy="pt.y" r="4.5" fill="#1d4ed8" stroke="#ffffff" stroke-width="2">
                <title>
                  {{ pt.point.biz_date }} · 平账率 {{ pt.point.match_rate_pct }}% · 净差额 ¥{{ pt.point.net_diff_amount }}
                </title>
              </circle>
              <text
                v-if="trendChart.points.length <= 8 || idx === 0 || idx === trendChart.points.length - 1 || idx % 3 === 0"
                :x="pt.x"
                :y="trendChart.height - 6"
                text-anchor="middle"
                fill="#64748b"
                font-size="10.5"
              >
                {{ pt.label }}
              </text>
            </g>
          </svg>

          <div class="trend-legend">
            <div v-for="p in overview.daily_trend.slice(-4)" :key="p.biz_date" class="legend-chip">
              <span class="muted col-nowrap">{{ p.biz_date }}</span>
              <strong class="col-nowrap">{{ p.match_rate_pct }}%</strong>
              <span class="muted col-nowrap">差额 <MoneyText :amount="p.net_diff_amount" tone="danger" /></span>
            </div>
          </div>
        </div>
      </section>

      <section class="card">
        <div class="card-header">
          <div>
            <h2 class="card-title">全量异常类型分布与挂账账龄</h2>
            <div class="card-subtitle">数据库全表精确聚合统计（含累计绝对差额）</div>
          </div>
          <RouterLink to="/exceptions" class="btn btn-ghost btn-sm">进入工作台</RouterLink>
        </div>

        <div v-if="exceptionBreakdownRows.length === 0" class="empty-state" style="padding: 18px 12px">
          <div class="empty-state-title">当前无异常差异</div>
          <div class="empty-state-desc">所有已执行对账任务均已平账闭环。</div>
        </div>

        <div v-else class="breakdown-list">
          <div v-for="item in exceptionBreakdownRows" :key="item.exception_type" class="breakdown-row">
            <div class="breakdown-left">
              <StatusBadge :meta="item.meta" />
              <span class="muted" style="font-size: 12px">{{ item.count }} 笔</span>
            </div>
            <div class="breakdown-bar-wrap">
              <div class="progress-track">
                <div class="progress-fill" :style="{ width: `${Math.max(item.pct, 4)}%` }" />
              </div>
            </div>
            <div class="breakdown-amt">
              <MoneyText :amount="item.abs_diff_amount" tone="danger" />
            </div>
          </div>
        </div>

        <div class="aging-section">
          <div class="aging-title">在途跨期挂账账龄分层</div>
          <div class="aging-grid">
            <div v-for="bk in overview.carryover_aging" :key="bk.bucket" class="aging-card">
              <div class="muted" style="font-size: 11.5px">{{ bk.label }}</div>
              <div class="aging-val">
                <strong :style="{ color: bk.bucket === 'OVERDUE' && bk.count > 0 ? '#dc2626' : '#0f172a' }">
                  {{ bk.count }} 笔
                </strong>
                <MoneyText :amount="bk.amount" style="font-size: 12px" />
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>

    <!-- Operational Tables -->
    <div class="stack-lg">
      <section class="card card-flush">
        <div class="card-header card-header-bordered">
          <div>
            <h2 class="card-title">最近对账任务</h2>
            <div class="card-subtitle">展示最近 5 次确定性对账任务的匹配与敞口状态</div>
          </div>
          <RouterLink to="/recon-jobs" class="btn btn-outline btn-sm">管理全部任务</RouterLink>
        </div>
        <div class="table-wrap">
          <table class="table">
            <thead>
              <tr>
                <th>对账规则与范围</th>
                <th>业务日期区间</th>
                <th>任务状态</th>
                <th class="col-num">匹配组 / 金额</th>
                <th class="col-num">待处理异常</th>
                <th class="col-num">未平账净差额</th>
                <th style="width: 130px">快捷操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="j in jobs.slice(0, 5)" :key="j.id">
                <td>
                  <div class="cell-primary">{{ j.rule_snapshot?.name || '-' }}</div>
                  <div class="cell-sub">
                    <StatusBadge :meta="getReconScopeMeta(String(j.rule_snapshot?.recon_scope || ''))" />
                  </div>
                </td>
                <td class="col-nowrap">{{ j.biz_date_start }} ~ {{ j.biz_date_end }}</td>
                <td><StatusBadge :meta="getJobStatusMeta(j.status)" dot /></td>
                <td class="col-num">
                  <div>{{ j.matched_count }} 组 · <MoneyText :amount="j.matched_amount" /></div>
                  <div v-if="(j.carryover_settled_count || 0) > 0" class="cell-sub" style="color: #059669">
                    + 跨期冲销 {{ j.carryover_settled_count }} 笔 (<MoneyText :amount="j.carryover_settled_amount || '0.0000'" />)
                  </div>
                </td>
                <td class="col-num">
                  <span :style="{ color: j.unresolved_exception_count > 0 ? '#dc2626' : '#059669', fontWeight: 600 }">
                    {{ j.unresolved_exception_count }}
                  </span>
                  <span class="muted"> / {{ j.exception_count }}</span>
                </td>
                <td class="col-num"><MoneyText :amount="j.net_diff_amount" tone="danger" /></td>
                <td class="col-nowrap">
                  <RouterLink
                    v-if="j.exception_count > 0"
                    :to="{ path: '/exceptions', query: { job_id: j.id } }"
                    class="btn btn-outline btn-sm"
                  >
                    排查异常
                  </RouterLink>
                  <RouterLink v-else to="/recon-jobs" class="btn btn-ghost btn-sm">
                    查看明细
                  </RouterLink>
                </td>
              </tr>
              <tr v-if="jobs.length === 0">
                <td colspan="7" class="empty-state">暂无对账任务</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="card card-flush">
        <div class="card-header card-header-bordered">
          <div>
            <h2 class="card-title">最近账单导入批次</h2>
            <div class="card-subtitle">展示最近 5 个标准化入库批次的校验与金额汇总</div>
          </div>
          <RouterLink v-if="auth.hasPermission('import:read')" to="/import-batches" class="btn btn-outline btn-sm">
            进入导入中心
          </RouterLink>
        </div>
        <div class="table-wrap">
          <table class="table">
            <thead>
              <tr>
                <th>账单文件名</th>
                <th>所属数据源</th>
                <th>业务日期范围</th>
                <th>导入状态</th>
                <th class="col-num">有效 / 重复 / 错误</th>
                <th class="col-num">标准化净额</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="b in batches.slice(0, 5)" :key="b.id">
                <td class="cell-primary">{{ b.file_name }}</td>
                <td>
                  <span v-if="sourceNameMap[b.data_source_id]">
                    {{ sourceNameMap[b.data_source_id].name }}
                    <span class="muted">({{ sourceNameMap[b.data_source_id].code }})</span>
                  </span>
                  <span v-else class="muted">{{ b.data_source_id.slice(0, 8) }}</span>
                </td>
                <td class="col-nowrap">{{ b.business_date_start }} ~ {{ b.business_date_end }}</td>
                <td><StatusBadge :meta="getBatchStatusMeta(b.status)" dot /></td>
                <td class="col-num">
                  <span style="color: #059669; font-weight: 600">{{ b.valid_rows }}</span>
                  <span class="muted"> / </span>
                  <span :style="{ color: b.duplicate_rows > 0 ? '#b45309' : '#64748b' }">{{ b.duplicate_rows }}</span>
                  <span class="muted"> / </span>
                  <span :style="{ color: b.error_rows > 0 ? '#dc2626' : '#64748b', fontWeight: b.error_rows > 0 ? 700 : 400 }">
                    {{ b.error_rows }}
                  </span>
                </td>
                <td class="col-num"><MoneyText :amount="b.total_amount" tone="neutral" /></td>
              </tr>
              <tr v-if="batches.length === 0">
                <td colspan="6" class="empty-state">暂无账单导入记录</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </div>
  </AppLayout>
</template>

<style scoped>
.kpi-link {
  font-size: 12px;
  font-weight: 600;
  color: var(--primary);
}

.policy-val {
  font-size: 20px;
}

.trend-svg {
  width: 100%;
  height: auto;
  display: block;
}

.trend-legend {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(215px, 1fr));
  gap: 8px;
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px solid var(--border-color);
}

.legend-chip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  font-size: 12px;
  padding: 6px 10px;
  background: #fafbfd;
  border: 1px solid var(--border-color);
  border-radius: 6px;
}

.breakdown-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-bottom: 16px;
}

.breakdown-row {
  display: grid;
  grid-template-columns: 160px 1fr 110px;
  align-items: center;
  gap: 10px;
}

.breakdown-left {
  display: flex;
  align-items: center;
  gap: 8px;
}

.breakdown-amt {
  text-align: right;
  font-size: 12.5px;
}

.aging-section {
  padding-top: 14px;
  border-top: 1px solid var(--border-color);
}

.aging-title {
  font-size: 12.5px;
  font-weight: 700;
  color: var(--text-secondary);
  margin-bottom: 8px;
}

.aging-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}

.aging-card {
  padding: 9px 11px;
  border-radius: 7px;
  border: 1px solid var(--border-color);
  background: #fafbfd;
}

.aging-val {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 6px;
  margin-top: 4px;
  font-size: 13px;
}
</style>
