<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">安全审计</h2>
        <p class="page-subtitle">
          完整记录租户内所有组织变更、权限授权、人员变更审批、密钥轮换与管理员敏感操作，受 PostgreSQL 16 Append-Only 触发器保护，严禁通过任何管理接口修改或删除。
        </p>
      </div>
      <el-button @click="loadLogs" :loading="loading">刷新审计</el-button>
    </div>

    <div class="eaop-card">
      <div class="toolbar">
        <el-input
          v-model="actionFilter"
          placeholder="按动作码精确筛选（如 ROLE_PERMS_UPDATED）"
          clearable
          style="width: 280px"
          @keyup.enter="handleSearch"
        />
        <el-select
          v-model="resourceTypeFilter"
          placeholder="全部资源类型"
          clearable
          style="width: 210px"
          @change="handleSearch"
        >
          <el-option v-for="rt in resourceTypes" :key="rt.value" :label="rt.label" :value="rt.value" />
        </el-select>
        <el-button type="primary" @click="handleSearch">查询</el-button>
        <el-tag type="danger" effect="plain" style="margin-left: auto">
          不可篡改审计 · 仅支持只读追溯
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
        <el-table-column prop="action" label="审计动作" min-width="210">
          <template #default="{ row }">
            <code class="action-code">{{ row.action }}</code>
          </template>
        </el-table-column>
        <el-table-column prop="resource_type" label="资源类型" width="170">
          <template #default="{ row }">
            <el-tag size="small" type="info" effect="plain">{{ row.resource_type }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="资源 ID" width="145">
          <template #default="{ row }">
            <code>{{ formatShortId(row.resource_id) }}</code>
          </template>
        </el-table-column>
        <el-table-column label="操作主体" width="165">
          <template #default="{ row }">
            <div>{{ row.actor_type }}</div>
            <div class="sub-mono">{{ formatShortId(row.actor_id) }}</div>
          </template>
        </el-table-column>
        <el-table-column prop="client_ip" label="来源 IP" width="135">
          <template #default="{ row }">{{ row.client_ip || '—' }}</template>
        </el-table-column>
        <el-table-column label="Trace ID" width="135">
          <template #default="{ row }">
            <code>{{ formatShortId(row.trace_id) }}</code>
          </template>
        </el-table-column>
        <el-table-column label="变更快照" width="110" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openSnapshot(row)">查看详情</el-button>
          </template>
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
          @size-change="handleSearch"
        />
      </div>
    </div>

    <el-drawer v-model="drawerVisible" title="安全审计变更快照（只读）" size="560px">
      <template v-if="activeRow">
        <el-descriptions :column="1" border size="small" style="margin-bottom: 16px">
          <el-descriptions-item label="审计 ID"><code>{{ activeRow.id }}</code></el-descriptions-item>
          <el-descriptions-item label="发生时间">{{ formatDateTime(activeRow.created_at) }}</el-descriptions-item>
          <el-descriptions-item label="动作">{{ activeRow.action }}</el-descriptions-item>
          <el-descriptions-item label="资源类型 / ID">
            {{ activeRow.resource_type }} / <code>{{ activeRow.resource_id || '—' }}</code>
          </el-descriptions-item>
          <el-descriptions-item label="操作者">
            {{ activeRow.actor_type }} / <code>{{ activeRow.actor_id }}</code>
          </el-descriptions-item>
          <el-descriptions-item label="来源 IP">{{ activeRow.client_ip || '—' }}</el-descriptions-item>
          <el-descriptions-item label="Trace ID"><code>{{ activeRow.trace_id }}</code></el-descriptions-item>
        </el-descriptions>

        <div class="snapshot-section">
          <div class="snapshot-title">变更前快照（before_state）</div>
          <pre class="code-block">{{ activeRow.before_state ? JSON.stringify(activeRow.before_state, null, 2) : '（无变更前状态）' }}</pre>
        </div>

        <div class="snapshot-section">
          <div class="snapshot-title">变更后快照（after_state）</div>
          <pre class="code-block">{{ activeRow.after_state ? JSON.stringify(activeRow.after_state, null, 2) : '（无变更后状态）' }}</pre>
        </div>
      </template>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { extractErrorMessage } from '@/api/client'
import { listAuditLogsApi } from '@/api/iam'
import type { AuditLogSummary } from '@/types/iam'
import { formatDateTime, formatShortId } from '@/utils/format'

const loading = ref(false)
const loadError = ref('')
const logs = ref<AuditLogSummary[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const actionFilter = ref('')
const resourceTypeFilter = ref('')

const resourceTypes = [
  { value: 'personnel_change_request', label: '人员变更审批单' },
  { value: 'user', label: '用户与成员关系' },
  { value: 'role', label: '角色与授权' },
  { value: 'org_unit', label: '组织架构节点' },
  { value: 'tenant', label: '租户与安全策略' },
  { value: 'sod_policy', label: 'SoD 职责分离策略' },
  { value: 'signing_key', label: 'RS256 签名密钥' },
  { value: 'application', label: '接入应用' },
]

const drawerVisible = ref(false)
const activeRow = ref<AuditLogSummary | null>(null)

function openSnapshot(row: AuditLogSummary) {
  activeRow.value = row
  drawerVisible.value = true
}

async function loadLogs() {
  loading.value = true
  loadError.value = ''
  try {
    const res = await listAuditLogsApi({
      action: actionFilter.value.trim() || undefined,
      resource_type: resourceTypeFilter.value || undefined,
      page: page.value,
      page_size: pageSize.value,
    })
    logs.value = res.items
    total.value = res.total
  } catch (err) {
    loadError.value = extractErrorMessage(err, '加载安全审计日志失败')
  } finally {
    loading.value = false
  }
}

function handleSearch() {
  page.value = 1
  void loadLogs()
}

onMounted(() => {
  void loadLogs()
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

.action-code {
  font-size: 12px;
  color: #0f172a;
  background: #f1f5f9;
  padding: 2px 6px;
  border-radius: 4px;
}

.sub-mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11px;
  color: #6b7280;
}

.pager {
  margin-top: 14px;
  display: flex;
  justify-content: flex-end;
}

.snapshot-section {
  margin-top: 14px;
}

.snapshot-title {
  font-size: 13px;
  font-weight: 600;
  margin-bottom: 6px;
  color: #0f172a;
}
</style>
