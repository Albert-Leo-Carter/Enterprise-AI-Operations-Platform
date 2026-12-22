<template>
  <div class="apps-page">
    <div class="eaop-page-header">
      <div>
        <h1 class="eaop-page-title">业务系统中心</h1>
        <p class="eaop-page-subtitle">
          第三层集团独立业务应用统一入口 · 严格遵循三层职责边界，访问前校验当前租户与 IAM 授权，规划系统明确标注 PLANNED。
        </p>
      </div>

      <el-radio-group v-model="statusFilter" size="small">
        <el-radio-button value="ALL">全部系统 ({{ apps.length }})</el-radio-button>
        <el-radio-button value="LIVE">已上线 LIVE ({{ liveCount }})</el-radio-button>
        <el-radio-button value="PLANNED">规划中 PLANNED ({{ plannedCount }})</el-radio-button>
      </el-radio-group>
    </div>

    <GlassCard class="boundary-banner">
      <div class="boundary-grid">
        <div class="boundary-tier">
          <span class="tier-tag">第一层</span>
          <strong>集团统一门户（EAOP Console）</strong>
          <span>负责统一身份体验、驾驶舱与 AI 控制面，不承载具体业务明细逻辑</span>
        </div>
        <div class="boundary-arrow">→</div>
        <div class="boundary-tier">
          <span class="tier-tag tier-ai">第二层</span>
          <strong>集团共享技术平台（IAM + AI + Data）</strong>
          <span>RS256 认证、租户隔离、模型网关与 Agent 引擎跨业务复用</span>
        </div>
        <div class="boundary-arrow">→</div>
        <div class="boundary-tier">
          <span class="tier-tag tier-live">第三层</span>
          <strong>独立业务应用（ReconcileX 等）</strong>
          <span>独立数据模型、独立部署边界，按当前租户权限精确隔离</span>
        </div>
      </div>
    </GlassCard>

    <div class="apps-grid">
      <GlassCard
        v-for="app in filteredApps"
        :key="app.app_code"
        :variant="app.status === 'LIVE' ? 'highlight' : 'default'"
        hoverable
        class="app-card"
      >
        <div class="app-card-head">
          <div>
            <div class="app-code-row">
              <code class="eaop-code-pill">{{ app.app_code }}</code>
              <span class="app-domain">{{ app.domain }}</span>
            </div>
            <h3 class="app-name">{{ app.name }}</h3>
          </div>
          <StatusPulse
            :tone="app.status === 'LIVE' ? 'live' : 'planned'"
            :pulse="app.status === 'LIVE'"
            :label="app.status"
          />
        </div>

        <p class="app-desc">{{ app.description }}</p>

        <div class="cap-list">
          <span v-for="cap in app.capabilities" :key="cap" class="cap-pill">{{ cap }}</span>
        </div>

        <div class="app-meta-grid">
          <div class="meta-cell">
            <span class="meta-k">当前版本 / 阶段</span>
            <span class="meta-v font-mono-code">{{ app.version_label }}</span>
          </div>
          <div class="meta-cell">
            <span class="meta-k">租户授权状态</span>
            <el-tag
              size="small"
              :type="isAppAuthorized(app) ? 'success' : app.status === 'PLANNED' ? 'info' : 'warning'"
              effect="plain"
            >
              {{ authorizationLabel(app) }}
            </el-tag>
          </div>
          <div class="meta-cell">
            <span class="meta-k">代码归属层</span>
            <span class="meta-v font-mono-code">{{ app.owner_layer }}</span>
          </div>
          <div class="meta-cell">
            <span class="meta-k">本租户最近访问</span>
            <span class="meta-v tabular-num">{{ lastVisitMap[app.app_code] ? formatDateTime(lastVisitMap[app.app_code]) : '尚未访问' }}</span>
          </div>
        </div>

        <div class="app-card-footer">
          <template v-if="app.status === 'LIVE' && app.entry_url">
            <el-button
              type="primary"
              :disabled="!isAppAuthorized(app)"
              @click="launchApp(app)"
            >
              {{ isAppAuthorized(app) ? '进入业务工作台' : '当前租户/角色未授权' }}
            </el-button>
            <span class="entry-url font-mono-code">{{ app.entry_url }}</span>
          </template>
          <template v-else>
            <el-button disabled>规划建设中（PLANNED）</el-button>
            <span class="planned-note">尚未部署上线，严禁模拟业务接口</span>
          </template>
        </div>
      </GlassCard>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import GlassCard from '@/components/GlassCard.vue'
import StatusPulse from '@/components/StatusPulse.vue'
import {
  BUSINESS_APPLICATIONS_CATALOG,
  getLocalAppLastVisit,
  recordLocalAppVisit,
} from '@/api/contracts'
import { useAuthStore } from '@/stores/auth'
import type { BusinessApplicationItem } from '@/types/console'
import { formatDateTime } from '@/utils/format'

const auth = useAuthStore()
const statusFilter = ref<'ALL' | 'LIVE' | 'PLANNED'>('ALL')
const lastVisitMap = reactive<Record<string, string | null>>({})

const apps = BUSINESS_APPLICATIONS_CATALOG
const liveCount = apps.filter((a) => a.status === 'LIVE').length
const plannedCount = apps.filter((a) => a.status === 'PLANNED').length

const filteredApps = computed(() => {
  if (statusFilter.value === 'ALL') return apps
  return apps.filter((a) => a.status === statusFilter.value)
})

function isAppAuthorized(app: BusinessApplicationItem): boolean {
  if (app.status !== 'LIVE') return false
  const tenantEnabled = auth.hasAppEnabled(app.app_code)
  const hasPerm = app.required_permissions.length === 0 || auth.hasAnyPermission(app.required_permissions)
  return tenantEnabled && hasPerm
}

function authorizationLabel(app: BusinessApplicationItem): string {
  if (app.status === 'PLANNED') return '规划未开通'
  if (!auth.hasAppEnabled(app.app_code)) return `租户 ${auth.profile?.tenant_code} 未订阅`
  if (!auth.hasAnyPermission(app.required_permissions)) return '当前角色无访问权'
  return auth.isSupervisory ? '集团只读监管可用' : '已授权可用'
}

function launchApp(app: BusinessApplicationItem): void {
  if (!isAppAuthorized(app) || !app.entry_url) {
    ElMessage.warning('当前租户或角色未获该业务系统访问授权')
    return
  }
  const tenantCode = auth.profile?.tenant_code || 'default'
  lastVisitMap[app.app_code] = recordLocalAppVisit(tenantCode, app.app_code)
  window.open(app.entry_url, '_blank', 'noopener,noreferrer')
}

onMounted(() => {
  const tenantCode = auth.profile?.tenant_code || 'default'
  for (const app of apps) {
    lastVisitMap[app.app_code] = getLocalAppLastVisit(tenantCode, app.app_code)
  }
})
</script>

<style scoped>
.apps-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.boundary-banner {
  padding: 14px 18px;
}

.boundary-grid {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.boundary-tier {
  flex: 1;
  min-width: 210px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: var(--eaop-text-secondary);
}

.boundary-tier strong {
  color: var(--eaop-text-primary);
  font-size: 13px;
}

.tier-tag {
  align-self: flex-start;
  font-size: 10px;
  font-weight: 600;
  padding: 2px 7px;
  border-radius: 4px;
  color: var(--eaop-primary);
  background: var(--eaop-primary-soft);
}

.tier-ai {
  color: var(--eaop-ai-violet-bright);
  background: var(--eaop-ai-violet-soft);
}

.tier-live {
  color: #34d399;
  background: var(--eaop-success-soft);
}

.boundary-arrow {
  color: var(--eaop-text-muted);
  font-size: 18px;
  font-weight: 600;
}

.apps-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(410px, 1fr));
  gap: 16px;
}

.app-card {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.app-card-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 10px;
}

.app-code-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}

.app-domain {
  font-size: 12px;
  color: var(--eaop-text-secondary);
}

.app-name {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  color: var(--eaop-text-primary);
}

.app-desc {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--eaop-text-secondary);
}

.cap-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.cap-pill {
  font-size: 11px;
  padding: 3px 8px;
  border-radius: 6px;
  background: rgba(15, 28, 56, 0.72);
  border: 1px solid var(--eaop-border-subtle);
  color: var(--eaop-text-secondary);
}

.app-meta-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  padding: 12px;
  border-radius: 8px;
  background: rgba(3, 7, 18, 0.45);
  border: 1px solid var(--eaop-border-subtle);
}

.meta-cell {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.meta-k {
  font-size: 11px;
  color: var(--eaop-text-muted);
}

.meta-v {
  font-size: 12px;
  color: var(--eaop-text-primary);
}

.app-card-footer {
  margin-top: auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding-top: 8px;
  border-top: 1px solid var(--eaop-border-subtle);
}

.entry-url {
  font-size: 11px;
  color: var(--eaop-text-muted);
}

.planned-note {
  font-size: 12px;
  color: var(--eaop-text-muted);
}

@media (max-width: 600px) {
  .apps-grid {
    grid-template-columns: 1fr;
  }
}
</style>
