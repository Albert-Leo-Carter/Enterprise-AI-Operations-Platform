<template>
  <div class="indx-shell">
    <!-- Desktop Sidebar -->
    <aside class="indx-sidebar" aria-label="主导航">
      <div class="indx-brand">
        <div class="indx-brand-badge">INDX</div>
        <div class="indx-brand-text">
          <div class="indx-brand-name">IndustrialX</div>
          <div class="indx-brand-sub">EAOP 工业智能平台</div>
        </div>
      </div>

      <nav class="indx-nav">
        <router-link
          v-for="item in navItems"
          :key="item.path"
          :to="item.path"
          class="indx-nav-item"
          :class="{ active: route.path === item.path }"
        >
          <el-icon><component :is="item.icon" /></el-icon>
          <span>{{ item.label }}</span>
        </router-link>
      </nav>

      <div class="indx-sidebar-footer">
        <div class="indx-health-row" data-testid="indx-health-indicator">
          <span class="indx-dot" :class="healthStatusClass" />
          <span class="indx-health-text">后端就绪：{{ healthLabel }}</span>
        </div>
      </div>
    </aside>

    <!-- Mobile Drawer Navigation (390px narrow screen support) -->
    <el-drawer
      v-model="mobileNavOpen"
      direction="ltr"
      size="260px"
      :with-header="false"
      class="indx-mobile-drawer"
    >
      <div class="indx-mobile-sidebar">
        <div class="indx-brand">
          <div class="indx-brand-badge">INDX</div>
          <div class="indx-brand-text">
            <div class="indx-brand-name">IndustrialX</div>
            <div class="indx-brand-sub">EAOP 工业智能平台</div>
          </div>
        </div>
        <nav class="indx-nav">
          <router-link
            v-for="item in navItems"
            :key="item.path"
            :to="item.path"
            class="indx-nav-item"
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
    <div class="indx-main-wrapper">
      <header class="indx-header">
        <div class="indx-header-left">
          <el-button
            class="indx-mobile-menu-btn"
            data-testid="mobile-nav-toggle"
            text
            @click="mobileNavOpen = true"
            aria-label="打开导航菜单"
          >
            <el-icon :size="20"><Menu /></el-icon>
          </el-button>
          <div class="indx-breadcrumb-title">{{ currentTitle }}</div>
        </div>

        <div class="indx-header-right">
          <el-select
            v-if="auth.canSwitchTenant"
            :model-value="auth.profile?.tenant_code"
            size="small"
            class="indx-tenant-select"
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

          <span class="indx-user-name">{{ auth.profile?.display_name || auth.profile?.email || '已登录' }}</span>

          <el-button size="small" plain data-testid="logout-btn" @click="handleLogout">退出</el-button>
        </div>
      </header>

      <!-- Mandatory HQ Supervisory Read-Only Banner -->
      <div v-if="auth.isSupervisory" class="indx-hq-banner" data-testid="hq-supervisory-banner" role="alert">
        <el-alert
          type="warning"
          show-icon
          :closable="false"
          title="当前处于集团总部只读监管模式（GROUP_HQ_SUPERVISORY_VIEW）：可跨子公司审计查询全部工业产线、设备台账、遥测预警、维护工单与 AI 诊断报告，所有写操作均已严格禁用。"
        />
      </div>

      <!-- View Outlet -->
      <main class="indx-content">
        <router-view :key="`${route.fullPath}-${auth.tenantVersion}`" />
      </main>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Cpu, Menu, Monitor, Odometer, Tools } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
import { checkIndxHealthReadyApi } from '@/api/indx'
import { extractErrorMessage } from '@/api/client'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const mobileNavOpen = ref(false)
const switchingTenant = ref(false)
const healthState = ref<'checking' | 'ready' | 'degraded'>('checking')

const navItems = [
  { path: '/equipment', label: '产线与设备台账', icon: Monitor },
  { path: '/telemetry', label: '遥测采集与预警', icon: Odometer },
  { path: '/work-orders', label: '维护工单与审批', icon: Tools },
  { path: '/ai-diagnostics', label: 'AI 故障根因诊断', icon: Cpu },
]

const currentTitle = computed(() => (route.meta.title as string) || 'IndustrialX')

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
    const res = await checkIndxHealthReadyApi()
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
.indx-shell {
  display: flex;
  min-height: 100vh;
  width: 100%;
  overflow-x: hidden;
}

.indx-sidebar {
  width: 240px;
  flex-shrink: 0;
  background: var(--indx-sidebar-bg);
  color: var(--indx-sidebar-text);
  display: flex;
  flex-direction: column;
  padding: 18px 14px;
}

.indx-mobile-sidebar {
  height: 100%;
  background: var(--indx-sidebar-bg);
  color: var(--indx-sidebar-text);
  display: flex;
  flex-direction: column;
  padding: 18px 14px;
}

.indx-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 4px 6px 20px;
  border-bottom: 1px solid rgba(148, 163, 184, 0.16);
}

.indx-brand-badge {
  width: 38px;
  height: 36px;
  border-radius: 8px;
  background: linear-gradient(135deg, #0284c7, #0ea5e9);
  color: #fff;
  font-weight: 800;
  font-size: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.indx-brand-name {
  font-size: 15px;
  font-weight: 700;
  color: #f8fafc;
}

.indx-brand-sub {
  font-size: 11px;
  color: #94a3b8;
}

.indx-nav {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 16px;
  flex: 1;
}

.indx-nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 8px;
  color: var(--indx-sidebar-text);
  text-decoration: none;
  font-size: 14px;
  font-weight: 500;
  transition: background 0.15s ease, color 0.15s ease;
}

.indx-nav-item:hover {
  background: rgba(255, 255, 255, 0.06);
  color: #ffffff;
}

.indx-nav-item.active {
  background: rgba(2, 132, 199, 0.28);
  color: #7dd3fc;
}

.indx-sidebar-footer {
  padding-top: 12px;
  border-top: 1px solid rgba(148, 163, 184, 0.16);
}

.indx-health-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: #94a3b8;
}

.indx-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #94a3b8;
}
.indx-dot.is-ready {
  background: #22c55e;
}
.indx-dot.is-degraded {
  background: #ef4444;
}

.indx-main-wrapper {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.indx-header {
  min-height: 56px;
  background: #ffffff;
  border-bottom: 1px solid var(--indx-border);
  padding: 8px 18px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.indx-header-left {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.indx-mobile-menu-btn {
  display: none;
  padding: 4px 6px;
}

.indx-breadcrumb-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--indx-text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.indx-header-right {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.indx-tenant-select {
  width: 190px;
}

.indx-user-name {
  font-size: 13px;
  color: var(--indx-muted);
  max-width: 150px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.indx-hq-banner {
  padding: 12px 18px 0;
}

.indx-content {
  flex: 1;
  padding: 18px;
  min-width: 0;
}

:deep(.indx-mobile-drawer .el-drawer__body) {
  padding: 0;
}

@media (max-width: 900px) {
  .indx-sidebar {
    display: none;
  }
  .indx-mobile-menu-btn {
    display: inline-flex;
  }
  .indx-header {
    padding: 8px 12px;
  }
  .indx-content {
    padding: 12px;
  }
  .indx-tenant-select {
    width: 140px;
  }
  .indx-user-name {
    display: none;
  }
}
</style>
