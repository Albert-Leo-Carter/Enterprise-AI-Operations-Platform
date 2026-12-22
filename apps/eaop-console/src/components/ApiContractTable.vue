<template>
  <GlassCard>
    <div class="contract-head">
      <div>
        <h3 class="contract-title">{{ title }}</h3>
        <p class="contract-desc">{{ description }}</p>
      </div>
      <ContractBadge kind="CONTRACT_READY" />
    </div>

    <el-table :data="contracts" size="small" border>
      <el-table-column label="方法" width="90">
        <template #default="{ row }">
          <el-tag size="small" :type="methodTone(row.method)" effect="dark" class="font-mono-code">
            {{ row.method }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="endpoint" label="标准接口路径" min-width="250">
        <template #default="{ row }">
          <code class="eaop-code-pill">{{ row.endpoint }}</code>
        </template>
      </el-table-column>
      <el-table-column prop="summary" label="接口能力契约" min-width="260" />
      <el-table-column prop="required_permission" label="后端强制权限" width="190">
        <template #default="{ row }">
          <code class="perm-pill font-mono-code">{{ row.required_permission }}</code>
        </template>
      </el-table-column>
      <el-table-column label="后端接入状态" width="160">
        <template #default="{ row }">
          <el-tag size="small" type="warning" effect="plain">{{ stageLabel(row.stage) }}</el-tag>
        </template>
      </el-table-column>
    </el-table>
  </GlassCard>
</template>

<script setup lang="ts">
import GlassCard from './GlassCard.vue'
import ContractBadge from './ContractBadge.vue'
import type { ApiContractDescriptor, BackendContractStage } from '@/types/console'

defineProps<{
  title: string
  description: string
  contracts: readonly ApiContractDescriptor[]
}>()

function methodTone(method: ApiContractDescriptor['method']): 'primary' | 'success' | 'warning' | 'danger' | 'info' {
  if (method === 'GET') return 'primary'
  if (method === 'POST') return 'success'
  if (method === 'SSE') return 'warning'
  if (method === 'DELETE') return 'danger'
  return 'info'
}

function stageLabel(stage: BackendContractStage): string {
  const map: Record<BackendContractStage, string> = {
    LIVE_IAM: '已接入 LIVE',
    NOT_CONNECTED_M3: '未接入 · M3 交付',
    NOT_CONNECTED_M4: '未接入 · M4 交付',
    NOT_CONNECTED_M5: '未接入 · M5 交付',
    NOT_CONNECTED_M6: '未接入 · M6 交付',
    NOT_CONNECTED_M7: '未接入 · M7 交付',
    PLANNED_PHASE4: '规划中 · Phase 4',
  }
  return map[stage]
}
</script>

<style scoped>
.contract-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  margin-bottom: 14px;
  flex-wrap: wrap;
}

.contract-title {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--eaop-text-primary);
}

.contract-desc {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--eaop-text-secondary);
}

.perm-pill {
  font-size: 11px;
  color: var(--eaop-ai-violet-bright);
}
</style>
