<template>
  <div class="panel-wrap">
    <div class="toolbar">
      <div class="toolbar-info">
        <span class="toolbar-title">模型调用审计日志（共 {{ logsPage.total }} 条 · Append-Only 只读）</span>
        <span class="toolbar-desc">每次调用生成唯一 Request ID，PG16 触发器禁止篡改与删除，用于集团成本对账与安全追溯</span>
      </div>
      <div class="toolbar-actions">
        <el-select v-model="statusFilter" clearable placeholder="状态筛选" size="small" style="width: 140px" @change="emitFilter">
          <el-option label="SUCCESS" value="SUCCESS" />
          <el-option label="FALLBACK_SUCCESS" value="FALLBACK_SUCCESS" />
          <el-option label="FAILED" value="FAILED" />
          <el-option label="CANCELLED" value="CANCELLED" />
        </el-select>
        <el-button size="small" @click="emitFilter">刷新</el-button>
      </div>
    </div>

    <el-table :data="logsPage.items" border size="small" empty-text="当前租户暂无调用日志">
      <el-table-column prop="request_id" label="Request ID" min-width="195">
        <template #default="{ row }">
          <code class="eaop-code-pill">{{ row.request_id }}</code>
        </template>
      </el-table-column>
      <el-table-column label="模型 / 策略" min-width="160">
        <template #default="{ row }">
          <div>{{ row.model_name }}</div>
          <div class="sub-label">
            {{ row.routing_strategy }}
            <span v-if="row.is_streaming"> · SSE</span>
            <span v-if="row.fallback_used"> · 降级切换</span>
          </div>
        </template>
      </el-table-column>
      <el-table-column prop="application_id" label="应用" width="115" />
      <el-table-column label="Tokens (In / Out)" width="135">
        <template #default="{ row }">
          <span class="tabular-num">{{ row.input_tokens }} / {{ row.output_tokens }}</span>
        </template>
      </el-table-column>
      <el-table-column label="精确成本" width="135">
        <template #default="{ row }">
          <span class="tabular-num">{{ row.total_cost }} {{ row.currency }}</span>
        </template>
      </el-table-column>
      <el-table-column label="耗时" width="80">
        <template #default="{ row }">
          <span class="tabular-num">{{ row.request_duration }}ms</span>
        </template>
      </el-table-column>
      <el-table-column label="状态" width="135">
        <template #default="{ row }">
          <el-tag
            size="small"
            :type="
              row.status === 'SUCCESS'
                ? 'success'
                : row.status === 'FALLBACK_SUCCESS'
                  ? 'warning'
                  : row.status === 'CANCELLED'
                    ? 'info'
                    : 'danger'
            "
          >
            {{ row.status }}
          </el-tag>
          <div v-if="row.error_category" class="sub-label">{{ row.error_category }}</div>
        </template>
      </el-table-column>
      <el-table-column label="调用时间" width="160">
        <template #default="{ row }">
          <span class="tabular-num">{{ formatDateTime(row.created_at) }}</span>
        </template>
      </el-table-column>
    </el-table>

    <div v-if="logsPage.total > logsPage.page_size" class="pager">
      <el-pagination
        layout="prev, pager, next, total"
        :total="logsPage.total"
        :page-size="logsPage.page_size"
        :current-page="logsPage.page"
        @current-change="onPageChange"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import type { GatewayCallLogsPage } from '@/types/aiGateway'
import { formatDateTime } from '@/utils/format'

defineProps<{
  logsPage: GatewayCallLogsPage
}>()

const emit = defineEmits<{
  query: [params: { status?: string; page: number }]
}>()

const statusFilter = ref<string>('')

function emitFilter(): void {
  emit('query', { status: statusFilter.value || undefined, page: 1 })
}

function onPageChange(page: number): void {
  emit('query', { status: statusFilter.value || undefined, page })
}
</script>

<style scoped>
.panel-wrap {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.toolbar-info {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.toolbar-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--eaop-text-primary);
}
.toolbar-desc,
.sub-label {
  font-size: 12px;
  color: var(--eaop-text-muted);
}
.toolbar-actions {
  display: flex;
  gap: 8px;
}
.pager {
  display: flex;
  justify-content: flex-end;
}
</style>
