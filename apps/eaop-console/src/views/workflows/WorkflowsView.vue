<template>
  <div class="wf-page">
    <div class="eaop-page-header">
      <div>
        <h1 class="eaop-page-title">工作流中心</h1>
        <p class="eaop-page-subtitle">
          对接 <code>platform/workflow/</code>、<code>platform/approval/</code> 与 LangGraph HITL 审批门控 · 严禁重复建设 IAM 已有人员审批业务逻辑。
        </p>
      </div>
      <el-button size="small" type="primary" plain @click="openIamApprovals">
        前往 IAM Admin 处理人员变更审批 (:8091)
      </el-button>
    </div>

    <div class="wf-kpi-grid">
      <KpiMetricCard
        label="IAM 人员变更待审批"
        :value="iamPendingCount"
        unit="单"
        subtitle="真实联动 IAM（处理统一跳转 apps/iam-admin）"
        icon="Stamp"
        accent="warning"
        :source-kind="iamPendingCount !== null ? 'LIVE_IAM' : 'NOT_CONNECTED'"
        :source-label="iamPendingCount !== null ? 'IAM 实测' : '无权限'"
      />
      <KpiMetricCard label="LangGraph 挂起人工审批" :value="null" subtitle="M5 HITL interrupt() 审批单" icon="Connection" accent="ai" source-kind="NOT_CONNECTED" source-label="待 M5" />
      <KpiMetricCard label="定时与事件自动化流" :value="null" subtitle="Cron / Event Trigger 工作流" icon="Timer" accent="cyan" source-kind="PLANNED" source-label="规划中" />
      <KpiMetricCard label="待重试失败工作流" :value="null" subtitle="支持从 PG 检查点精准重试" icon="RefreshRight" accent="danger" source-kind="NOT_CONNECTED" source-label="待 M5" />
    </div>

    <GlassCard>
      <el-tabs v-model="activeTab">
        <el-tab-pane label="工作流与自动化目录" name="flows">
          <el-table :data="[]" border empty-text="集团统一工作流引擎（platform/workflow）与 LangGraph 编排流将于 M5 及后续阶段接入">
            <el-table-column label="工作流名称" min-width="200" />
            <el-table-column label="触发方式（手动/定时/事件）" width="190" />
            <el-table-column label="关联引擎" width="140" />
            <el-table-column label="最近运行状态" width="140" />
            <el-table-column label="失败重试策略" width="150" />
          </el-table>
        </el-tab-pane>

        <el-tab-pane label="IAM 人员审批实时待办（只读联动）" name="iam-pending">
          <el-alert
            title="依据 M2 架构红线：门户仅提供只读待办概览与直达入口，所有升职/降职/空降/跨子公司审批操作统一在专属治理台 apps/iam-admin 执行。"
            type="info"
            show-icon
            :closable="false"
            style="margin-bottom: 12px"
          />
          <el-table :data="iamPendingList" v-loading="loading" size="small" border>
            <el-table-column prop="target_user_name" label="目标员工" width="140" />
            <el-table-column label="变更类型" min-width="170">
              <template #default="{ row }">{{ CHANGE_TYPE_META[row.change_type] || row.change_type }}</template>
            </el-table-column>
            <el-table-column label="租户流转" min-width="190">
              <template #default="{ row }">{{ row.source_tenant_code }} → {{ row.target_tenant_code }}</template>
            </el-table-column>
            <el-table-column prop="requester_name" label="申请人" width="140" />
            <el-table-column label="提交时间" width="165">
              <template #default="{ row }">
                <span class="tabular-num">{{ formatDateTime(row.created_at) }}</span>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>
      </el-tabs>
    </GlassCard>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import GlassCard from '@/components/GlassCard.vue'
import KpiMetricCard from '@/components/KpiMetricCard.vue'
import { EXTERNAL_PORTALS } from '@/api/contracts'
import { listPersonnelChangesApi } from '@/api/iam'
import { useAuthStore } from '@/stores/auth'
import type { PersonnelChangeSummary } from '@/types/iam'
import { CHANGE_TYPE_META, formatDateTime } from '@/utils/format'

const auth = useAuthStore()
const activeTab = ref('flows')
const loading = ref(false)
const iamPendingCount = ref<number | null>(null)
const iamPendingList = ref<PersonnelChangeSummary[]>([])

function openIamApprovals(): void {
  window.open(`${EXTERNAL_PORTALS.iamAdminUrl}/personnel-changes`, '_blank', 'noopener,noreferrer')
}

onMounted(async () => {
  if (!auth.hasPermission('iam:personnel_change:read')) return
  loading.value = true
  try {
    const items = await listPersonnelChangesApi('PENDING')
    iamPendingList.value = items
    iamPendingCount.value = items.length
  } catch {
    iamPendingCount.value = null
  } finally {
    loading.value = false
  }
})
</script>

<style scoped>
.wf-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.wf-kpi-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 14px;
}
</style>
