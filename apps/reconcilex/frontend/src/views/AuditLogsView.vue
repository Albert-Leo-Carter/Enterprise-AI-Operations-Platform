<script setup lang="ts">
import { onMounted, ref } from 'vue'
import AppLayout from '@/components/AppLayout.vue'
import PaginationBar from '@/components/PaginationBar.vue'
import SlideDrawer from '@/components/SlideDrawer.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { listAuditLogsApi } from '@/api/dataCenter'
import type { AuditLogItem } from '@/types/api'
import {
  copyText,
  extractApiError,
  formatDateTime,
  formatShortId,
  getActorTypeMeta,
  getAuditActionMeta,
  getResourceTypeLabel,
} from '@/utils/formatters'

const items = ref<AuditLogItem[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)

const actorType = ref('')
const resourceType = ref('')
const search = ref('')
const loading = ref(false)
const errorMsg = ref('')
const copiedTrace = ref('')

// Snapshot Drawer
const drawerOpen = ref(false)
const selectedLog = ref<AuditLogItem | null>(null)

async function load() {
  loading.value = true
  errorMsg.value = ''
  try {
    const res = await listAuditLogsApi({
      actor_type: actorType.value || undefined,
      resource_type: resourceType.value || undefined,
      search: search.value.trim() || undefined,
      page: page.value,
      page_size: pageSize.value,
    })
    items.value = res.items
    total.value = res.total
  } catch (err) {
    errorMsg.value = extractApiError(err, '加载审计日志失败')
  } finally {
    loading.value = false
  }
}

function resetFilters() {
  actorType.value = ''
  resourceType.value = ''
  search.value = ''
  page.value = 1
  load()
}

function openSnapshot(log: AuditLogItem) {
  selectedLog.value = log
  drawerOpen.value = true
}

async function onCopy(text: string) {
  const ok = await copyText(text)
  if (ok) {
    copiedTrace.value = text
    setTimeout(() => {
      if (copiedTrace.value === text) copiedTrace.value = ''
    }, 1500)
  }
}

function formatJson(obj: Record<string, unknown> | null): string {
  if (!obj || Object.keys(obj).length === 0) return '（无变更字段 / 空快照）'
  return JSON.stringify(obj, null, 2)
}

onMounted(load)
</script>

<template>
  <AppLayout>
    <div class="page-header">
      <div>
        <h1 class="page-title">不可篡改全链路审计日志</h1>
        <p class="page-desc">
          数据库只追加触发器（Append-Only）保护，完整留存登录鉴权、账单导入、规则变更、AI 归因与分级审批的前后状态快照。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn btn-outline" :disabled="loading" @click="load">刷新日志</button>
      </div>
    </div>

    <div v-if="errorMsg" class="alert-error">{{ errorMsg }}</div>

    <section class="card card-flush">
      <div class="toolbar">
        <div class="toolbar-group">
          <select
            v-model="actorType"
            class="select select-sm"
            style="width: 150px"
            @change="page = 1; load()"
          >
            <option value="">全部操作主体</option>
            <option value="USER">用户操作</option>
            <option value="SYSTEM">系统引擎</option>
            <option value="AI_AGENT">AI 归因代理</option>
          </select>

          <select
            v-model="resourceType"
            class="select select-sm"
            style="width: 165px"
            @change="page = 1; load()"
          >
            <option value="">全部资源类型</option>
            <option value="user">成员账号</option>
            <option value="tenant">租户配置</option>
            <option value="data_source">数据源</option>
            <option value="field_mapping_template">字段映射模板</option>
            <option value="import_batch">账单导入批次</option>
            <option value="reconciliation_rule">对账规则</option>
            <option value="reconciliation_job">对账任务</option>
            <option value="reconciliation_exception">对账异常</option>
            <option value="exception_cluster">异常聚类</option>
            <option value="exception_resolution">单笔处置单</option>
            <option value="batch_resolution">批量处置单</option>
            <option value="cross_period_carryover">跨期挂账单</option>
            <option value="data_connector">自动化连接器</option>
            <option value="connector_run">连接器拉取任务</option>
            <option value="cold_archive_record">冷归档台账</option>
            <option value="endpoint">API 鉴权网关</option>
          </select>

          <input
            v-model="search"
            class="input input-sm"
            style="width: 260px"
            placeholder="搜索动作编码 / Trace ID / 操作人 ID..."
            @keyup.enter="page = 1; load()"
          />

          <button class="btn btn-primary btn-sm" @click="page = 1; load()">检索</button>
          <button class="btn btn-ghost btn-sm" @click="resetFilters">重置</button>
        </div>

        <span class="muted" style="font-size: 12.5px">共 {{ total }} 条审计记录</span>
      </div>

      <div class="table-wrap">
        <table class="table table-clickable">
          <thead>
            <tr>
              <th style="width: 165px">操作时间</th>
              <th style="width: 150px">操作主体</th>
              <th style="min-width: 210px">业务动作</th>
              <th style="width: 125px">目标资源</th>
              <th style="width: 120px">来源 IP</th>
              <th style="width: 185px">Trace ID</th>
              <th style="width: 105px">快照详情</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="log in items" :key="log.id" @click="openSnapshot(log)">
              <td class="col-nowrap mono" style="font-size: 12.5px">
                {{ formatDateTime(log.created_at) }}
              </td>
              <td>
                <StatusBadge :meta="getActorTypeMeta(log.actor_type)" />
                <div class="cell-sub" :title="log.actor_display_name || log.actor_id">
                  <span v-if="log.actor_display_name">{{ log.actor_display_name }}</span>
                  <code v-else class="mono">{{ formatShortId(log.actor_id, 14) }}</code>
                </div>
              </td>
              <td>
                <div class="action-cell">
                  <StatusBadge :meta="getAuditActionMeta(log.action)" />
                  <span class="muted mono" style="font-size: 11px">{{ log.action }}</span>
                </div>
              </td>
              <td class="col-nowrap">
                <div>{{ getResourceTypeLabel(log.resource_type) }}</div>
                <div v-if="log.resource_id" class="cell-sub mono">{{ formatShortId(log.resource_id) }}</div>
              </td>
              <td class="col-nowrap mono muted" style="font-size: 12px">
                {{ log.client_ip || '-' }}
              </td>
              <td class="col-nowrap" @click.stop>
                <div class="trace-cell">
                  <code class="cell-truncate" style="max-width: 135px" :title="log.trace_id">
                    {{ log.trace_id }}
                  </code>
                  <button
                    type="button"
                    class="btn btn-ghost btn-sm"
                    style="padding: 2px 6px; font-size: 11px"
                    @click="onCopy(log.trace_id)"
                  >
                    {{ copiedTrace === log.trace_id ? '已复制' : '复制' }}
                  </button>
                </div>
              </td>
              <td class="col-nowrap" @click.stop>
                <button class="btn btn-outline btn-sm" @click="openSnapshot(log)">查看快照</button>
              </td>
            </tr>
            <tr v-if="!loading && items.length === 0">
              <td colspan="7" class="empty-state">
                <div class="empty-state-title">未检索到匹配的审计记录</div>
                <div class="empty-state-desc">请放宽筛选条件后重新检索。</div>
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

    <!-- Snapshot SlideDrawer -->
    <SlideDrawer
      :open="drawerOpen"
      :title="selectedLog ? getAuditActionMeta(selectedLog.action).label : '审计快照'"
      :subtitle="selectedLog ? `${selectedLog.action} · ${formatDateTime(selectedLog.created_at)}` : ''"
      width="740px"
      @close="drawerOpen = false"
    >
      <div v-if="selectedLog" class="stack-lg">
        <div class="meta-grid">
          <div class="meta-item">
            <span class="muted">审计记录 ID</span>
            <code class="mono">{{ selectedLog.id }}</code>
          </div>
          <div class="meta-item">
            <span class="muted">全链路 Trace ID</span>
            <code class="mono">{{ selectedLog.trace_id }}</code>
          </div>
          <div class="meta-item">
            <span class="muted">操作主体</span>
            <span>
              {{ getActorTypeMeta(selectedLog.actor_type).label }}
              <template v-if="selectedLog.actor_display_name"> · {{ selectedLog.actor_display_name }}</template>
              · <code>{{ selectedLog.actor_id }}</code>
            </span>
          </div>
          <div class="meta-item">
            <span class="muted">来源 IP 地址</span>
            <span class="mono">{{ selectedLog.client_ip || '内部任务 / 无外网 IP' }}</span>
          </div>
          <div class="meta-item">
            <span class="muted">资源类型</span>
            <span>{{ getResourceTypeLabel(selectedLog.resource_type) }} ({{ selectedLog.resource_type }})</span>
          </div>
          <div class="meta-item">
            <span class="muted">目标资源 ID</span>
            <code class="mono">{{ selectedLog.resource_id || '-' }}</code>
          </div>
        </div>

        <section>
          <div class="snap-title">变更前状态快照（Before State）</div>
          <pre class="json-pre">{{ formatJson(selectedLog.before_state) }}</pre>
        </section>

        <section>
          <div class="snap-title">变更后状态快照（After State）</div>
          <pre class="json-pre">{{ formatJson(selectedLog.after_state) }}</pre>
        </section>
      </div>
    </SlideDrawer>
  </AppLayout>
</template>

<style scoped>
.action-cell {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 3px;
}

.trace-cell {
  display: flex;
  align-items: center;
  gap: 4px;
}

.meta-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  padding: 14px;
  border-radius: 9px;
  border: 1px solid var(--border-color);
  background: #f8fafc;
}

.meta-item {
  display: flex;
  flex-direction: column;
  gap: 3px;
  font-size: 12px;
  word-break: break-all;
}

.snap-title {
  font-size: 13px;
  font-weight: 700;
  color: var(--text-main);
  margin-bottom: 8px;
}
</style>
