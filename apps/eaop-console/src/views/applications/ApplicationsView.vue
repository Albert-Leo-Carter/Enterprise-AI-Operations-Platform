<template>
  <div class="apps-page">
    <div class="eaop-page-header">
      <div>
        <h1 class="eaop-page-title">业务系统中心</h1>
        <p class="eaop-page-subtitle">
          EAOP v4.2.0-ga 集团 5 大独立业务系统与 Go ModelGate Proxy 数据面统一入口 · 实时聚合 `/health/ready` 探活状态，严格遵循三层边界与租户 IAM 授权。
        </p>
      </div>

      <div class="header-actions">
        <el-radio-group v-model="probeFilter" size="small">
          <el-radio-button value="ALL">全部服务 ({{ allServices.length }})</el-radio-button>
          <el-radio-button value="ONLINE">在线 ONLINE ({{ onlineCount }})</el-radio-button>
          <el-radio-button value="OFFLINE">离线 / 降级 ({{ offlineOrDegradedCount }})</el-radio-button>
        </el-radio-group>
        <el-button size="small" plain :loading="probing" @click="refreshHealth">
          重新探活
        </el-button>
      </div>
    </div>

    <el-alert
      v-if="auth.isSupervisory"
      class="hq-supervisory-banner"
      type="warning"
      :closable="false"
      show-icon
      title="当前处于集团总部只读监管视角（GROUP_HQ_SUPERVISORY_VIEW）：可巡检各业务系统实时在线状态与门户入口，业务写操作由目标系统后端强制拦截。"
    />

    <el-alert
      v-if="!probing && onlineCount === 0"
      class="offline-honest-banner"
      type="info"
      :closable="false"
      show-icon
      title="当前暂无业务系统或 ModelGate Proxy 返回 /health/ready=200（诚实离线态，严禁伪造在线指标）。请确认目标容器或本地服务已启动后点击「重新探活」。"
    />

    <GlassCard class="boundary-banner">
      <div class="boundary-grid">
        <div class="boundary-tier">
          <span class="tier-tag">第一层</span>
          <strong>集团统一门户（EAOP Console :8092）</strong>
          <span>负责统一身份体验、驾驶舱与 AI 控制面，实时聚合探活与门户直达</span>
        </div>
        <div class="boundary-arrow">→</div>
        <div class="boundary-tier">
          <span class="tier-tag tier-ai">第二层</span>
          <strong>共享技术平台 + Go 数据面（IAM / AI / ModelGate :8112）</strong>
          <span>RS256 认证、租户隔离、Go 1.23 高并发 SSE 代理与 TaskFlow/DataSync</span>
        </div>
        <div class="boundary-arrow">→</div>
        <div class="boundary-tier">
          <span class="tier-tag tier-live">第三层</span>
          <strong>5 大独立业务系统（:8088 / :8101–:8104）</strong>
          <span>ReconcileX · SupplyChainX · FinanceX · IndustrialX · AssetX 全栈 GA</span>
        </div>
      </div>
    </GlassCard>

    <div class="summary-strip">
      <div class="summary-pill">
        <span class="summary-label">5 大业务系统在线</span>
        <strong class="summary-val tabular-num">{{ businessOnlineCount }} / {{ businessApps.length }}</strong>
      </div>
      <div class="summary-pill">
        <span class="summary-label">Go ModelGate Proxy (:8112)</span>
        <strong class="summary-val font-mono-code">{{ probeStatusLabel(healthMap.modelgate?.status) }}</strong>
      </div>
      <div class="summary-pill">
        <span class="summary-label">最近全量探活时间</span>
        <strong class="summary-val tabular-num">{{ lastCheckedAt ? formatDateTime(lastCheckedAt) : '探活中…' }}</strong>
      </div>
    </div>

    <div v-if="filteredServices.length === 0" class="empty-filter-box">
      <el-empty description="当前筛选条件下暂无匹配的业务系统或数据面服务（可切换至「全部服务」查看完整清单）" />
    </div>

    <div v-else class="apps-grid">
      <GlassCard
        v-for="app in filteredServices"
        :key="app.app_code"
        :variant="healthMap[app.health_probe_key]?.status === 'ONLINE' ? 'highlight' : 'default'"
        hoverable
        class="app-card"
        :data-app-code="app.app_code"
      >
        <div class="app-card-head">
          <div>
            <div class="app-code-row">
              <code class="eaop-code-pill">{{ app.app_code }}</code>
              <span class="app-domain">{{ app.domain }}</span>
              <el-tag v-if="app.is_data_plane" size="small" type="info" effect="plain">Go 1.23 数据面</el-tag>
            </div>
            <h3 class="app-name">{{ app.name }}</h3>
          </div>
          <StatusPulse
            :tone="probePulseTone(healthMap[app.health_probe_key]?.status)"
            :pulse="healthMap[app.health_probe_key]?.status === 'ONLINE'"
            :label="probeStatusLabel(healthMap[app.health_probe_key]?.status)"
          />
        </div>

        <p class="app-desc">{{ app.description }}</p>

        <div class="cap-list">
          <span v-for="cap in app.capabilities" :key="cap" class="cap-pill">{{ cap }}</span>
        </div>

        <div class="app-meta-grid">
          <div class="meta-cell">
            <span class="meta-k">版本与服务端口</span>
            <span class="meta-v font-mono-code">{{ app.version_label }}</span>
          </div>
          <div class="meta-cell">
            <span class="meta-k">/health/ready 探活详情</span>
            <span class="meta-v font-mono-code probe-detail-text">
              {{ formatProbeDetail(healthMap[app.health_probe_key]) }}
            </span>
          </div>
          <div class="meta-cell">
            <span class="meta-k">租户授权状态</span>
            <el-tag
              size="small"
              :type="isAppAuthorized(app) ? 'success' : 'warning'"
              effect="plain"
            >
              {{ authorizationLabel(app) }}
            </el-tag>
          </div>
          <div class="meta-cell">
            <span class="meta-k">{{ app.is_data_plane ? '技术栈与代码层' : '本租户最近访问' }}</span>
            <span class="meta-v tabular-num">
              <template v-if="app.is_data_plane">
                {{ app.runtime_stack || app.owner_layer }}
              </template>
              <template v-else>
                {{ lastVisitMap[app.app_code] ? formatDateTime(lastVisitMap[app.app_code]) : '尚未访问' }}
              </template>
            </span>
          </div>
        </div>

        <div class="app-card-footer">
          <template v-if="app.is_data_plane">
            <div class="footer-btn-group">
              <el-button type="primary" size="small" plain @click="router.push('/ai-platform')">
                打开 AI 模型网关
              </el-button>
              <el-button
                v-if="app.entry_url"
                size="small"
                :disabled="healthMap[app.health_probe_key]?.status === 'OFFLINE'"
                @click="openModelGateHealth(app)"
              >
                直达数据面端点
              </el-button>
            </div>
            <span class="entry-url font-mono-code">{{ app.entry_url }}</span>
          </template>
          <template v-else>
            <el-button
              type="primary"
              :disabled="!isAppAuthorized(app)"
              @click="launchApp(app)"
            >
              {{ isAppAuthorized(app) ? '进入业务工作台' : '当前租户/角色未授权' }}
            </el-button>
            <span class="entry-url font-mono-code">{{ app.entry_url }}</span>
          </template>
        </div>
      </GlassCard>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import GlassCard from '@/components/GlassCard.vue'
import StatusPulse from '@/components/StatusPulse.vue'
import {
  BUSINESS_APPLICATIONS_CATALOG,
  MODELGATE_PROXY_CATALOG_ITEM,
  getLocalAppLastVisit,
  recordLocalAppVisit,
} from '@/api/contracts'
import {
  probeAllPortalServicesHealthApi,
  type PortalHealthProbeResult,
  type PortalProbeStatus,
  type PortalServiceKey,
} from '@/api/portalHealth'
import { useAuthStore } from '@/stores/auth'
import type { BusinessApplicationItem } from '@/types/console'
import { formatDateTime } from '@/utils/format'

const router = useRouter()
const auth = useAuthStore()

const probeFilter = ref<'ALL' | 'ONLINE' | 'OFFLINE'>('ALL')
const probing = ref(false)
const lastCheckedAt = ref<string | null>(null)
const lastVisitMap = reactive<Record<string, string | null>>({})
const healthMap = reactive<Partial<Record<PortalServiceKey, PortalHealthProbeResult>>>({})

const businessApps = BUSINESS_APPLICATIONS_CATALOG
const allServices: readonly BusinessApplicationItem[] = [
  ...BUSINESS_APPLICATIONS_CATALOG,
  MODELGATE_PROXY_CATALOG_ITEM,
]

let probeRequestSeq = 0

const onlineCount = computed(
  () => allServices.filter((s) => healthMap[s.health_probe_key]?.status === 'ONLINE').length
)

const businessOnlineCount = computed(
  () => businessApps.filter((s) => healthMap[s.health_probe_key]?.status === 'ONLINE').length
)

const offlineOrDegradedCount = computed(() =>
  allServices.filter((s) => {
    const st = healthMap[s.health_probe_key]?.status
    return st === 'OFFLINE' || st === 'DEGRADED'
  }).length
)

const filteredServices = computed(() => {
  if (probeFilter.value === 'ALL') return allServices
  if (probeFilter.value === 'ONLINE') {
    return allServices.filter((s) => healthMap[s.health_probe_key]?.status === 'ONLINE')
  }
  return allServices.filter((s) => {
    const st = healthMap[s.health_probe_key]?.status
    return st === 'OFFLINE' || st === 'DEGRADED'
  })
})

function probePulseTone(status?: PortalProbeStatus): 'live' | 'info' | 'warning' | 'danger' {
  if (status === 'ONLINE') return 'live'
  if (status === 'DEGRADED') return 'warning'
  if (status === 'OFFLINE') return 'danger'
  return 'info'
}

function probeStatusLabel(status?: PortalProbeStatus): string {
  if (status === 'ONLINE') return 'ONLINE · 就绪'
  if (status === 'DEGRADED') return 'DEGRADED · 降级'
  if (status === 'OFFLINE') return 'OFFLINE · 离线'
  return 'CHECKING…'
}

function formatProbeDetail(res?: PortalHealthProbeResult): string {
  if (!res) return '正在探测 /health/ready…'
  if (res.status === 'ONLINE') {
    return `${res.latency_ms ?? '-'}ms · ${res.detail}`
  }
  return res.detail
}

function isAppAuthorized(app: BusinessApplicationItem): boolean {
  if (app.is_data_plane) {
    return app.required_permissions.length === 0 || auth.hasAnyPermission(app.required_permissions)
  }
  const tenantEnabled = auth.hasAppEnabled(app.app_code)
  const hasPerm = app.required_permissions.length === 0 || auth.hasAnyPermission(app.required_permissions)
  return tenantEnabled && hasPerm
}

function authorizationLabel(app: BusinessApplicationItem): string {
  if (app.is_data_plane) {
    return isAppAuthorized(app) ? '共享平台可用' : '缺少 ai:model:read'
  }
  if (!auth.hasAppEnabled(app.app_code)) return `租户 ${auth.profile?.tenant_code || '-'} 未订阅`
  if (app.required_permissions.length > 0 && !auth.hasAnyPermission(app.required_permissions)) {
    return '当前角色无访问权'
  }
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

function openModelGateHealth(app: BusinessApplicationItem): void {
  if (!app.entry_url) return
  window.open(`${app.entry_url}/health/ready`, '_blank', 'noopener,noreferrer')
}

async function refreshHealth(): Promise<void> {
  const seq = ++probeRequestSeq
  probing.value = true
  try {
    const results = await probeAllPortalServicesHealthApi()
    if (seq !== probeRequestSeq) return
    for (const [key, value] of Object.entries(results) as Array<[PortalServiceKey, PortalHealthProbeResult]>) {
      healthMap[key] = value
    }
    lastCheckedAt.value = new Date().toISOString()
  } finally {
    if (seq === probeRequestSeq) {
      probing.value = false
    }
  }
}

onMounted(() => {
  const tenantCode = auth.profile?.tenant_code || 'default'
  for (const app of allServices) {
    lastVisitMap[app.app_code] = getLocalAppLastVisit(tenantCode, app.app_code)
  }
  void refreshHealth()
})
</script>

<style scoped>
.apps-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.header-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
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

.summary-strip {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}

.summary-pill {
  padding: 12px 16px;
  border-radius: 10px;
  background: rgba(15, 28, 56, 0.55);
  border: 1px solid var(--eaop-border-subtle);
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.summary-label {
  font-size: 11px;
  color: var(--eaop-text-muted);
}

.summary-val {
  font-size: 15px;
  color: var(--eaop-text-primary);
}

.empty-filter-box {
  padding: 24px 0;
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
  flex-wrap: wrap;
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

.probe-detail-text {
  word-break: break-word;
}

.app-card-footer {
  margin-top: auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding-top: 8px;
  border-top: 1px solid var(--eaop-border-subtle);
  flex-wrap: wrap;
}

.footer-btn-group {
  display: flex;
  align-items: center;
  gap: 8px;
}

.entry-url {
  font-size: 11px;
  color: var(--eaop-text-muted);
}

@media (max-width: 768px) {
  .summary-strip {
    grid-template-columns: 1fr;
  }

  .apps-grid {
    grid-template-columns: 1fr;
  }
}
</style>
