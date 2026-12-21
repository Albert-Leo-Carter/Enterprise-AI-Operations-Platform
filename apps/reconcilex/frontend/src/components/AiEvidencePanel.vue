<script setup lang="ts">
import MoneyText from './MoneyText.vue'
import StatusBadge from './StatusBadge.vue'
import type { AiAnalysisRun } from '@/types/api'
import { getActionTypeMeta, getRiskLevelMeta } from '@/utils/formatters'

defineProps<{
  analysis: AiAnalysisRun
}>()

const emit = defineEmits<{
  (e: 'adopt', action: AiAnalysisRun['suggested_actions'][number]): void
}>()
</script>

<template>
  <div class="ai-panel">
    <div class="ai-header">
      <div class="ai-title-row">
        <StatusBadge
          :label="analysis.status === 'COMPLETED' ? '归因完成' : analysis.status"
          :tone="analysis.status === 'COMPLETED' ? 'green' : 'red'"
          dot
        />
        <strong class="ai-category">{{ analysis.root_cause_category || '待进一步核查' }}</strong>
      </div>
      <div class="ai-meta">
        <span>模型: {{ analysis.model_name }}</span>
        <span>·</span>
        <span>置信度: <strong>{{ analysis.confidence_score || '-' }}</strong></span>
      </div>
    </div>

    <p class="ai-summary">{{ analysis.root_cause_summary }}</p>

    <div class="guardrail-box">
      <strong>安全护栏校验：</strong>
      <span :class="analysis.guardrail_report.passed ? 'ok' : 'bad'">
        {{ analysis.guardrail_report.passed ? '已通过（AI 仅只读取证并生成草案，零写账权限）' : '已触发拦截' }}
      </span>
      <span v-if="analysis.guardrail_report.errors?.length" class="bad">
        · {{ analysis.guardrail_report.errors.join('; ') }}
      </span>
    </div>

    <div v-if="analysis.suggested_actions.length > 0" class="ai-section">
      <div class="sec-title">建议处置方案（需人工采纳并经分级审批生效）</div>
      <div v-for="(act, idx) in analysis.suggested_actions" :key="idx" class="action-card">
        <div class="action-info">
          <div class="action-tags">
            <StatusBadge :meta="getActionTypeMeta(act.action_type)" />
            <StatusBadge :meta="getRiskLevelMeta(act.risk_level)" />
            <span class="action-amount">
              建议调账额: <MoneyText :amount="act.adjustment_amount" />
            </span>
          </div>
          <div class="rationale">{{ act.rationale }}</div>
        </div>
        <button class="btn btn-outline btn-sm" @click="emit('adopt', act)">采纳至处置单</button>
      </div>
    </div>

    <div v-if="analysis.evidence_chain.length > 0" class="ai-section">
      <div class="sec-title">只读取证链（{{ analysis.evidence_chain.length }} 条证据）</div>
      <div class="ev-list">
        <div v-for="ev in analysis.evidence_chain" :key="ev.record_id" class="ev-row">
          <code>{{ ev.system_type }}</code>
          <span>{{ ev.summary }}</span>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.ai-panel {
  border: 1px solid #bfdbfe;
  background: linear-gradient(180deg, #eff6ff 0%, #f8fbff 100%);
  border-radius: 9px;
  padding: 14px;
}

.ai-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.ai-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.ai-category {
  font-size: 13.5px;
  color: var(--text-main);
}

.ai-meta {
  font-size: 12px;
  color: var(--text-muted);
  display: flex;
  align-items: center;
  gap: 6px;
}

.ai-summary {
  font-size: 13px;
  margin: 10px 0;
  color: var(--text-main);
  line-height: 1.6;
}

.guardrail-box {
  font-size: 12px;
  padding: 7px 10px;
  background: #ffffff;
  border: 1px solid #dbeafe;
  border-radius: 6px;
}

.ok {
  color: #059669;
  font-weight: 600;
}

.bad {
  color: #dc2626;
  font-weight: 600;
}

.ai-section {
  margin-top: 12px;
}

.sec-title {
  font-size: 12px;
  font-weight: 700;
  color: var(--text-secondary);
  margin-bottom: 6px;
}

.action-card {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  background: #ffffff;
  border: 1px solid #dbeafe;
  border-radius: 7px;
  padding: 10px 12px;
  margin-bottom: 6px;
}

.action-info {
  min-width: 0;
}

.action-tags {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.action-amount {
  font-size: 12px;
  color: var(--text-secondary);
  margin-left: 4px;
}

.rationale {
  font-size: 12px;
  color: var(--text-muted);
  margin-top: 5px;
}

.ev-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.ev-row {
  font-size: 12px;
  color: var(--text-secondary);
  display: flex;
  align-items: baseline;
  gap: 8px;
}
</style>
