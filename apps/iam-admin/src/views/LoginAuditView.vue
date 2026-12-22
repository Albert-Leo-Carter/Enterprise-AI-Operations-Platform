<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">登录审计</h2>
        <p class="page-subtitle">
          基于 PostgreSQL 16 Append-Only 触发器防篡改保护：所有登录认证、令牌轮换、重放熔断与总部切换事件仅支持只读审计查询。
        </p>
      </div>
      <el-button @click="loadData" :loading="loading">刷新日志</el-button>
    </div>

    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">登录事件总计</div>
        <div class="kpi-value tabular-num">{{ stats.all }}</div>
        <div class="kpi-sub">当前租户真实入库日志</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">登录失败次数</div>
        <div class="kpi-value tabular-num" style="color: #dc2626">{{ stats.failed }}</div>
        <div class="kpi-sub">凭证错误、锁定或租户不匹配</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">重放盗用熔断告警</div>
        <div class="kpi-value tabular-num" style="color: #b91c1c">{{ stats.reuse }}</div>
        <div class="kpi-sub">Refresh Token 一次性轮换重放检测</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">总部跨子公司切换</div>
        <div class="kpi-value tabular-num" style="color: #d97706">{{ stats.switches }}</div>
        <div class="kpi-sub">集团总部进入/退出监管视角审计</div>
      </div>
    </div>

    <div class="eaop-card">
      <div class="toolbar">
        <el-select
          v-model="eventType"
          placeholder="全部事件类型"
          clearable
          style="width: 210px"
          @change="handleFilterChange"
        >
          <el-option
            v-for="(meta, key) in LOGIN_EVENT_LABELS"
            :key="key"
            :label="meta.label"
            :value="key"
          />
        </el-select>
        <el-input
          v-model="userIdFilter"
          placeholder="按用户 UUID 精准过滤"
          clearable
          style="width: 300px"
          @keyup.enter="handleFilterChange"
        />
        <el-button type="primary" @click="handleFilterChange">查询</el-button>
        <el-tag type="info" effect="plain" style="margin-left: auto">
          只读审计 · PG16 Append-Only 不可修改/删除
        </el-tag>
      </div>

      <el-alert
        v-if="loadError"
        :title="loadError"
        type="error"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
      />

      <el-table :data="logs" v-loading="loading" border stripe>
        <el-table-column label="时间" width="170">
          <template #default="{ row }">
            <span class="tabular-num">{{ formatDateTime(row.created_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="事件类型" width="150">
          <template #default="{ row }">
            <el-tag :type="LOGIN_EVENT_LABELS[row.event_type]?.tag || 'info'" size="small">
              {{ LOGIN_EVENT_LABELS[row.event_type]?.label || row.event_type }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="login_identifier" label="登录标识" min-width="200" show-overflow-tooltip />
        <el-table-column label="失败/拦截原因" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="row.failure_reason" style="color: #dc2626">{{ row.failure_reason }}</span>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column prop="client_ip" label="来源 IP" width="140">
          <template #default="{ row }">{{ row.client_ip || '—' }}</template>
        </el-table-column>
        <el-table-column label="会话 / 追踪 ID" min-width="180">
          <template #default="{ row }">
            <div class="mono-line">SID: {{ formatShortId(row.session_id) }}</div>
            <div class="mono-line muted">Trace: {{ formatShortId(row.trace_id) }}</div>
          </template>
        </el-table-column>
        <el-table-column prop="user_agent" label="客户端环境" min-width="190" show-overflow-tooltip>
          <template #default="{ row }">{{ row.user_agent || '—' }}</template>
        </el-table-column>
      </el-table>

      <div class="pager">
        <el-pagination
          v-model:current-page="page"
          v-model:page-size="pageSize"
          :total="total"
          :page-sizes="[20, 50, 100]"
          layout="total, sizes, prev, pager, next"
          @current-change="loadLogs"
          @size-change="handleFilterChange"
        />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { extractErrorMessage } from '@/api/client'
import { listLoginLogsApi } from '@/api/iam'
import type { LoginLogSummary } from '@/types/iam'
import { formatDateTime, formatShortId, LOGIN_EVENT_LABELS } from '@/utils/format'

const loading = ref(false)
const loadError = ref('')
const logs = ref<LoginLogSummary[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const eventType = ref('')
const userIdFilter = ref('')

const stats = reactive({
  all: 0,
  failed: 0,
  reuse: 0,
  switches: 0,
})

async function loadLogs() {
  loading.value = true
  loadError.value = ''
  try {
    const res = await listLoginLogsApi({
      event_type: eventType.value || undefined,
      user_id: userIdFilter.value.trim() || undefined,
      page: page.value,
      page_size: pageSize.value,
    })
    logs.value = res.items
    total.value = res.total
  } catch (err) {
    loadError.value = extractErrorMessage(err, '加载登录审计日志失败')
  } finally {
    loading.value = false
  }
}

async function loadStats() {
  try {
    const [allRes, failedRes, reuseRes, switchRes] = await Promise.all([
      listLoginLogsApi({ page: 1, page_size: 1 }),
      listLoginLogsApi({ event_type: 'LOGIN_FAILED', page: 1, page_size: 1 }),
      listLoginLogsApi({ event_type: 'TOKEN_REUSE_ALERT', page: 1, page_size: 1 }),
      listLoginLogsApi({ event_type: 'TENANT_SWITCH', page: 1, page_size: 1 }),
    ])
    stats.all = allRes.total
    stats.failed = failedRes.total
    stats.reuse = reuseRes.total
    stats.switches = switchRes.total
  } catch {
    // Keep last known totals on stats failure
  }
}

function handleFilterChange() {
  page.value = 1
  void loadLogs()
}

async function loadData() {
  await Promise.all([loadLogs(), loadStats()])
}

onMounted(() => {
  void loadData()
})
</script>

<style scoped>
.toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin-bottom: 14px;
}

.mono-line {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
}

.muted {
  color: #6b7280;
}

.pager {
  margin-top: 14px;
  display: flex;
  justify-content: flex-end;
}
</style>
