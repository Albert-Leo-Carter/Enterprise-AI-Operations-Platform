<template>
  <div class="notice-page">
    <div class="eaop-page-header">
      <div>
        <h1 class="eaop-page-title">统一通知中心</h1>
        <p class="eaop-page-subtitle">
          聚合集团真实待审批人员变更、异常登录安全告警与未来 AI 高风险 HITL 审批提醒（全部源自真实后端事件）。
        </p>
      </div>
      <el-button size="small" :loading="loading" @click="loadNotices">刷新通知</el-button>
    </div>

    <div class="notice-grid">
      <GlassCard>
        <div class="panel-head">
          <div>
            <h3>待审批人员变更提醒（{{ pendingChanges.length }}）</h3>
            <span>来源：GET /iam-api/api/v1/personnel-changes?status=PENDING</span>
          </div>
          <el-button link type="primary" @click="openIam('/personnel-changes')">前往 IAM 审批台 →</el-button>
        </div>

        <div v-if="pendingChanges.length > 0" class="notice-list">
          <div v-for="item in pendingChanges" :key="item.id" class="notice-card">
            <div class="notice-top">
              <strong>{{ item.target_user_name }} ({{ item.target_user_email }})</strong>
              <el-tag size="small" type="warning">{{ CHANGE_TYPE_META[item.change_type] || item.change_type }}</el-tag>
            </div>
            <div class="notice-body">
              {{ item.source_tenant_code }} → {{ item.target_tenant_code }} · 申请人：{{ item.requester_name }}
            </div>
            <div class="notice-foot tabular-num">{{ formatDateTime(item.created_at) }} · {{ item.reason }}</div>
          </div>
        </div>
        <el-empty v-else description="当前暂无待审批人员变更通知" :image-size="64" />
      </GlassCard>

      <GlassCard>
        <div class="panel-head">
          <div>
            <h3>安全登录异常与重放告警（{{ failedLogins.length }}）</h3>
            <span>来源：GET /iam-api/api/v1/audit/login-logs?event_type=LOGIN_FAILED</span>
          </div>
          <el-button link type="primary" @click="openIam('/login-audit')">查看全部登录审计 →</el-button>
        </div>

        <div v-if="failedLogins.length > 0" class="notice-list">
          <div v-for="lg in failedLogins" :key="lg.id" class="notice-card is-danger">
            <div class="notice-top">
              <strong class="font-mono-code">{{ lg.login_identifier }}</strong>
              <el-tag size="small" type="danger">{{ LOGIN_EVENT_META[lg.event_type]?.label || lg.event_type }}</el-tag>
            </div>
            <div class="notice-body">原因：{{ lg.failure_reason || '凭证校验失败' }} · 来源 IP：{{ lg.client_ip || '—' }}</div>
            <div class="notice-foot tabular-num">{{ formatDateTime(lg.created_at) }} · Trace: {{ lg.trace_id }}</div>
          </div>
        </div>
        <el-empty v-else description="当前租户暂无登录失败或令牌重放告警" :image-size="64" />
      </GlassCard>
    </div>

    <GlassCard variant="ai">
      <div class="panel-head">
        <div>
          <h3>AI 平台高风险审批与模型故障告警</h3>
          <span>契约：M3 模型熔断通知 + M5 LangGraph HITL 人工审批通知</span>
        </div>
        <ContractBadge kind="NOT_CONNECTED" text="待 M3/M5 接入" />
      </div>
      <el-empty description="AI 通知通道待 M3/M5 后端交付后自动推送（不虚构告警条目）" :image-size="56" />
    </GlassCard>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import GlassCard from '@/components/GlassCard.vue'
import ContractBadge from '@/components/ContractBadge.vue'
import { EXTERNAL_PORTALS } from '@/api/contracts'
import { listLoginLogsApi, listPersonnelChangesApi } from '@/api/iam'
import { useAuthStore } from '@/stores/auth'
import type { LoginLogSummary, PersonnelChangeSummary } from '@/types/iam'
import { CHANGE_TYPE_META, formatDateTime, LOGIN_EVENT_META } from '@/utils/format'

const auth = useAuthStore()
const loading = ref(false)
const pendingChanges = ref<PersonnelChangeSummary[]>([])
const failedLogins = ref<LoginLogSummary[]>([])

function openIam(subPath: string): void {
  window.open(`${EXTERNAL_PORTALS.iamAdminUrl}${subPath}`, '_blank', 'noopener,noreferrer')
}

async function loadNotices(): Promise<void> {
  loading.value = true
  try {
    const tasks: Promise<void>[] = []
    if (auth.hasPermission('iam:personnel_change:read')) {
      tasks.push(
        listPersonnelChangesApi('PENDING')
          .then((res) => {
            pendingChanges.value = res
          })
          .catch(() => {
            pendingChanges.value = []
          })
      )
    }
    if (auth.hasPermission('iam:login_log:read')) {
      tasks.push(
        listLoginLogsApi({ event_type: 'LOGIN_FAILED', page: 1, page_size: 8 })
          .then((res) => {
            failedLogins.value = res.items
          })
          .catch(() => {
            failedLogins.value = []
          })
      )
    }
    await Promise.allSettled(tasks)
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  void loadNotices()
})
</script>

<style scoped>
.notice-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.notice-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.panel-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 10px;
  margin-bottom: 14px;
}

.panel-head h3 {
  margin: 0;
  font-size: 14px;
  color: var(--eaop-text-primary);
}

.panel-head span {
  font-size: 11px;
  color: var(--eaop-text-muted);
}

.notice-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.notice-card {
  padding: 12px 14px;
  border-radius: 8px;
  background: rgba(3, 7, 18, 0.45);
  border: 1px solid var(--eaop-border-subtle);
  border-left: 3px solid var(--eaop-warning);
}

.notice-card.is-danger {
  border-left-color: var(--eaop-danger);
}

.notice-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-bottom: 5px;
  font-size: 13px;
}

.notice-body {
  font-size: 12px;
  color: var(--eaop-text-secondary);
}

.notice-foot {
  margin-top: 4px;
  font-size: 11px;
  color: var(--eaop-text-muted);
}

@media (max-width: 1080px) {
  .notice-grid {
    grid-template-columns: 1fr;
  }
}
</style>
