<template>
  <div class="panel-wrap">
    <div class="toolbar">
      <div class="toolbar-info">
        <span class="toolbar-title">模型健康与熔断器实时监控</span>
        <span class="toolbar-desc">展示各供应商探活状态、单模型熔断器（CLOSED / OPEN）、连续失败计数与滚动 EMA 延迟</span>
      </div>
      <el-button size="small" @click="emit('refresh')">刷新实时监控</el-button>
    </div>

    <div class="monitor-grid">
      <div class="monitor-box">
        <h4>模型熔断与延迟矩阵（{{ snapshot?.models.length ?? 0 }}）</h4>
        <el-table :data="snapshot?.models ?? []" border size="small" empty-text="暂无已注册模型">
          <el-table-column prop="model_name" label="模型" min-width="140">
            <template #default="{ row }">
              <code class="eaop-code-pill">{{ row.model_name }}</code>
            </template>
          </el-table-column>
          <el-table-column prop="model_type" label="类型" width="95" />
          <el-table-column label="健康状态" width="105">
            <template #default="{ row }">
              <el-tag
                size="small"
                :type="row.health_status === 'HEALTHY' ? 'success' : row.health_status === 'UNHEALTHY' ? 'danger' : 'info'"
              >
                {{ row.health_status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="熔断器" width="105">
            <template #default="{ row }">
              <el-tag size="small" :type="row.circuit_breaker.state === 'OPEN' ? 'danger' : 'success'">
                {{ row.circuit_breaker.state }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="连续失败" width="85">
            <template #default="{ row }">
              <span class="tabular-num">{{ row.circuit_breaker.consecutive_failures }}</span>
            </template>
          </el-table-column>
          <el-table-column label="EMA 延迟" width="95">
            <template #default="{ row }">
              <span class="tabular-num">{{ row.circuit_breaker.ema_latency_ms || row.avg_latency_ms }} ms</span>
            </template>
          </el-table-column>
        </el-table>
      </div>

      <div class="monitor-box">
        <h4>供应商探活快照（{{ snapshot?.providers.length ?? 0 }}）</h4>
        <el-table :data="snapshot?.providers ?? []" border size="small" empty-text="暂无已注册供应商">
          <el-table-column prop="code" label="编码" width="130">
            <template #default="{ row }">
              <code class="eaop-code-pill">{{ row.code }}</code>
            </template>
          </el-table-column>
          <el-table-column prop="provider_type" label="协议" width="115" />
          <el-table-column label="健康" width="105">
            <template #default="{ row }">
              <el-tag
                size="small"
                :type="row.health_status === 'HEALTHY' ? 'success' : row.health_status === 'UNHEALTHY' ? 'danger' : 'info'"
              >
                {{ row.health_status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="last_health_message" label="最近探活摘要" min-width="150" show-overflow-tooltip>
            <template #default="{ row }">{{ row.last_health_message || '—' }}</template>
          </el-table-column>
        </el-table>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import type { GatewayHealthMonitorSnapshot } from '@/types/aiGateway'

defineProps<{
  snapshot: GatewayHealthMonitorSnapshot | null
}>()

const emit = defineEmits<{
  refresh: []
}>()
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
.toolbar-desc {
  font-size: 12px;
  color: var(--eaop-text-muted);
}
.monitor-grid {
  display: grid;
  grid-template-columns: 1.2fr 1fr;
  gap: 14px;
}
.monitor-box {
  padding: 14px;
  border-radius: 10px;
  background: rgba(3, 7, 18, 0.48);
  border: 1px solid var(--eaop-border-subtle);
}
.monitor-box h4 {
  margin: 0 0 10px;
  font-size: 13px;
  color: var(--eaop-text-primary);
}
@media (max-width: 1024px) {
  .monitor-grid {
    grid-template-columns: 1fr;
  }
}
</style>
