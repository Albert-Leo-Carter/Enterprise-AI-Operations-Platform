<script setup lang="ts">
import StatusBadge from './StatusBadge.vue'
import type { ApprovalRecord, BatchApprovalRecord } from '@/types/api'
import { formatDateTime, formatShortId, getResolutionStatusMeta } from '@/utils/formatters'

defineProps<{
  requiredLevels: number
  currentLevel: number
  status: string
  approvals: Array<ApprovalRecord | BatchApprovalRecord>
}>()
</script>

<template>
  <div class="timeline">
    <div class="progress-row">
      <span class="progress-label">审批进度：<strong>{{ currentLevel }} / {{ requiredLevels }} 级</strong></span>
      <StatusBadge :meta="getResolutionStatusMeta(status)" />
    </div>
    <div v-if="approvals.length > 0" class="steps">
      <div v-for="rec in approvals" :key="rec.id" class="app-step">
        <span class="badge" :class="rec.decision === 'APPROVED' ? 'badge-green' : 'badge-red'">
          L{{ rec.approval_level }} {{ rec.decision === 'APPROVED' ? '通过' : '驳回' }}
        </span>
        <span class="step-meta">
          审批人 <code>{{ formatShortId(rec.approver_id) }}</code>
          · {{ formatDateTime(rec.decided_at) }}
          <template v-if="rec.comment"> · “{{ rec.comment }}”</template>
        </span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.timeline {
  font-size: 12px;
}

.progress-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.progress-label {
  color: var(--text-secondary);
}

.steps {
  margin-top: 6px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.app-step {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.step-meta {
  color: var(--text-muted);
}
</style>
