<template>
  <div class="finx-shell">
    <!-- Desktop Sidebar -->
    <aside class="finx-sidebar" aria-label="主导航">
      <div class="finx-brand">
        <div class="finx-brand-badge">FINX</div>
        <div class="finx-brand-text">
          <div class="finx-brand-name">FinanceX</div>
          <div class="finx-brand-sub">EAOP 金融风控平台</div>
        </div>
      </div>

      <nav class="finx-nav">
        <router-link
          v-for="item in navItems"
          :key="item.path"
          :to="item.path"
          class="finx-nav-item"
          :class="{ active: route.path === item.path }"
        >
          <el-icon><component :is="item.icon" /></el-icon>
          <span>{{ item.label }}</span>
        </router-link>
      </nav>

      <div class="finx-sidebar-footer">
        <div class="finx-health-row" data-testid="finx-health-indicator">
          <span class="finx-dot" :class="healthStatusClass" />
          <span class="finx-health-text">后端就绪：{{ healthLabel }}</span>
        </div>
      </div>
    </aside>

    <!-- Mobile Drawer Navigation (390px narrow screen support) -->
    <el-drawer
      v-model="mobileNavOpen"
      direction="ltr"
      size="260px"
      :with-header="false"
      class="finx-mobile-drawer"
    >
      <div class="finx-mobile-sidebar">
        <div class="finx-brand">
          <div class="finx-brand-badge">FINX</div>
          <div class="finx-brand-text">
            <div class="finx-brand-name">FinanceX</div>
            <div class="finx-brand-sub">EAOP 金融风控平台</div>
          </div>
        </div>
        <nav class="finx-nav">
          <router-link
            v-for="item in navItems"
            :key="item.path"
            :to="item.path"
            class="finx-nav-item"
            :class="{ active: route.path === item.path }"
            @click="mobileNavOpen = false"
          >
            <el-icon><component :is="item.icon" /></el-icon>
            <span>{{ item.label }}</span>
          </router-link>
        </nav>
      </div>
    </el-drawer>

    <!-- Main Area -->
    <div class="finx-main-wrapper">
      <header class="finx-header">
        <div class="finx-header-left">
          <el-button
            class="finx-mobile-menu-btn"
            data-testid="mobile-nav-toggle"
            text
            @click="mobileNavOpen = true"
            aria-label="打开导航菜单"
          >
            <el-icon :size="20"><Menu /></el-icon>
          </el-button>
          <div class="finx-breadcrumb-title">{{ currentTitle }}</div>
        </div>

        <div class="finx-header-right">
          <el-select
            v-if="auth.canSwitchTenant"
            :model-value="auth.profile?.tenant_code"
            size="small"
            class="finx-tenant-select"
            data-testid="tenant-switcher"
            :loading="switchingTenant"
            @change="handleSwitchTenant"
          >
            <el-option
              v-for="t in auth.switchableTenants"
              :key="t.tenant_code"
              :label="`${t.tenant_name} (${t.tenant_code})`"
              :value="t.tenant_code"
            />
          </el-select>
          <el-tag v-else-if="auth.profile" size="small" type="info" effect="plain">
            {{ auth.profile.tenant_code }}
          </el-tag>

          <el-tag v-if="auth.isSupervisory" size="small" type="warning" effect="dark" data-testid="hq-badge">
            总部只读监管
          </el-tag>

          <span class="finx-user-name">{{ auth.profile?.display_name || auth.profile?.email || '已登录' }}</span>

          <el-button size="small" plain data-testid="logout-btn" @click="handleLogout">退出</el-button>
        </div>
      </header>

      <!-- Mandatory HQ Supervisory Read-Only Banner -->
      <div v-if="auth.isSupervisory" class="finx-hq-banner" data-testid="hq-supervisory-banner" role="alert">
        <el-alert
          type="warning"
          show-icon
          :closable="false"
          title="当前处于集团总部只读监管模式（GROUP_HQ_SUPERVISORY_VIEW）：可跨子公司审计查询全部金融风控数据，所有授信变更、放款释放、规则发布、案件处置与 AI 研判触发等写操作均已严格禁用。"
        />
      </div>

      <!-- View Outlet -->
      <main class="finx-content">
        <router-view :key="`${route.fullPath}-${auth.tenantVersion}`" />
      </main>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Cpu, CreditCard, Lock, Menu, Warning } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
import { checkFinxHealthReadyApi } from '@/api/finx'
import { extractErrorMessage } from '@/api/client'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const mobileNavOpen = ref(false)
const switchingTenant = ref(false)
const healthState = ref<'checking' | 'ready' | 'degraded'>('checking')

const navItems = [
  { path: '/credit-limits', label: '客户授信与额度', icon: CreditCard },
  { path: '/risk-rules', label: '交易规则与反欺诈', icon: Lock },
  { path: '/cases', label: '风险案件与审批', icon: Warning },
  { path: '/ai-assessments', label: 'AI 研判与合规', icon: Cpu },
]

const currentTitle = computed(() => (route.meta.title as string) || 'FinanceX')

const healthLabel = computed(() => {
  if (healthState.value === 'ready') return '正常'
  if (healthState.value === 'degraded') return '异常'
  return '检测中'
})

const healthStatusClass = computed(() => ({
  'is-ready': healthState.value === 'ready',
  'is-degraded': healthState.value === 'degraded',
  'is-checking': healthState.value === 'checking',
}))

async function probeHealth(): Promise<void> {
  try {
    const res = await checkFinxHealthReadyApi()
    healthState.value = res.status === 'ready' || res.status === 'ok' ? 'ready' : 'degraded'
  } catch {
    healthState.value = 'degraded'
  }
}

async function handleSwitchTenant(targetCode: string): Promise<void> {
  if (!targetCode || targetCode === auth.profile?.tenant_code) return
  switchingTenant.value = true
  try {
    await auth.switchTenant(targetCode)
    ElMessage.success(`已切换租户至 ${targetCode}`)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '切换租户失败'))
  } finally {
    switchingTenant.value = false
  }
}

async function handleLogout(): Promise<void> {
  await auth.logout()
  await router.replace('/login')
}

onMounted(() => {
  void probeHealth()
})
</script>

<style scoped>
.finx-shell {
  display: flex;
  min-height: 100vh;
  width: 100%;
  overflow-x: hidden;
}

.finx-sidebar {
  width: 240px;
  flex-shrink: 0;
  background: var(--finx-sidebar-bg);
  color: var(--finx-sidebar-text);
  display: flex;
  flex-direction: column;
  padding: 18px 14px;
}

.finx-mobile-sidebar {
  height: 100%;
  background: var(--finx-sidebar-bg);
  color: var(--finx-sidebar-text);
  display: flex;
  flex-direction: column;
  padding: 18px 14px;
}

.finx-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 4px 6px 20px;
  border-bottom: 1px solid rgba(148, 163, 184, 0.16);
}

.finx-brand-badge {
  width: 38px;
  height: 36px;
  border-radius: 8px;
  background: linear-gradient(135deg, #4f46e5, #2563eb);
  color: #fff;
  font-weight: 800;
  font-size: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.finx-brand-name {
  font-size: 15px;
  font-weight: 700;
  color: #f8fafc;
}

.finx-brand-sub {
  font-size: 11px;
  color: #94a3b8;
}

.finx-nav {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 16px;
  flex: 1;
}

.finx-nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 8px;
  color: var(--finx-sidebar-text);
  text-decoration: none;
  font-size: 14px;
  font-weight: 500;
  transition: background 0.15s ease, color 0.15s ease;
}

.finx-nav-item:hover {
  background: rgba(255, 255, 255, 0.06);
  color: #ffffff;
}

.finx-nav-item.active {
  background: rgba(79, 70, 229, 0.24);
  color: #a5b4fc;
}

.finx-sidebar-footer {
  padding-top: 12px;
  border-top: 1px solid rgba(148, 163, 184, 0.16);
}

.finx-health-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: #94a3b8;
}

.finx-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #94a3b8;
}
.finx-dot.is-ready {
  background: #22c55e;
}
.finx-dot.is-degraded {
  background: #ef4444;
}

.finx-main-wrapper {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.finx-header {
  min-height: 56px;
  background: #ffffff;
  border-bottom: 1px solid var(--finx-border);
  padding: 8px 18px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.finx-header-left {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.finx-mobile-menu-btn {
  display: none;
  padding: 4px 6px;
}

.finx-breadcrumb-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--finx-text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.finx-header-right {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.finx-tenant-select {
  width: 190px;
}

.finx-user-name {
  font-size: 13px;
  color: var(--finx-muted);
  max-width: 150px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.finx-hq-banner {
  padding: 12px 18px 0;
}

.finx-content {
  flex: 1;
  padding: 18px;
  min-width: 0;
}

:deep(.finx-mobile-drawer .el-drawer__body) {
  padding: 0;
}

@media (max-width: 900px) {
  .finx-sidebar {
    display: none;
  }
  .finx-mobile-menu-btn {
    display: inline-flex;
  }
  .finx-header {
    padding: 8px 12px;
  }
  .finx-content {
    padding: 12px;
  }
  .finx-tenant-select {
    width: 140px;
  }
  .finx-user-name {
    display: none;
  }
}
</style>
