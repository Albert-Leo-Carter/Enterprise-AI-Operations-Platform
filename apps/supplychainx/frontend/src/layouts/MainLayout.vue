<template>
  <div class="scx-shell">
    <!-- Desktop Sidebar -->
    <aside class="scx-sidebar" aria-label="主导航">
      <div class="scx-brand">
        <div class="scx-brand-badge">SCX</div>
        <div class="scx-brand-text">
          <div class="scx-brand-name">SupplyChainX</div>
          <div class="scx-brand-sub">EAOP 供应链智能平台</div>
        </div>
      </div>

      <nav class="scx-nav">
        <router-link
          v-for="item in navItems"
          :key="item.path"
          :to="item.path"
          class="scx-nav-item"
          :class="{ active: route.path === item.path }"
        >
          <el-icon><component :is="item.icon" /></el-icon>
          <span>{{ item.label }}</span>
        </router-link>
      </nav>

      <div class="scx-sidebar-footer">
        <div class="scx-health-row" data-testid="scx-health-indicator">
          <span class="scx-dot" :class="healthStatusClass" />
          <span class="scx-health-text">后端就绪：{{ healthLabel }}</span>
        </div>
      </div>
    </aside>

    <!-- Mobile Drawer Navigation (390px narrow screen support) -->
    <el-drawer
      v-model="mobileNavOpen"
      direction="ltr"
      size="260px"
      :with-header="false"
      class="scx-mobile-drawer"
    >
      <div class="scx-mobile-sidebar">
        <div class="scx-brand">
          <div class="scx-brand-badge">SCX</div>
          <div class="scx-brand-text">
            <div class="scx-brand-name">SupplyChainX</div>
            <div class="scx-brand-sub">EAOP 供应链智能平台</div>
          </div>
        </div>
        <nav class="scx-nav">
          <router-link
            v-for="item in navItems"
            :key="item.path"
            :to="item.path"
            class="scx-nav-item"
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
    <div class="scx-main-wrapper">
      <!-- Top Header -->
      <header class="scx-header">
        <div class="scx-header-left">
          <el-button
            class="scx-mobile-menu-btn"
            data-testid="mobile-nav-toggle"
            text
            @click="mobileNavOpen = true"
            aria-label="打开导航菜单"
          >
            <el-icon :size="20"><Menu /></el-icon>
          </el-button>
          <div class="scx-breadcrumb-title">{{ currentTitle }}</div>
        </div>

        <div class="scx-header-right">
          <el-select
            v-if="auth.canSwitchTenant"
            :model-value="auth.profile?.tenant_code"
            size="small"
            class="scx-tenant-select"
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

          <span class="scx-user-name">{{ auth.profile?.display_name || auth.profile?.email || '已登录' }}</span>

          <el-button size="small" plain data-testid="logout-btn" @click="handleLogout">退出</el-button>
        </div>
      </header>

      <!-- Mandatory HQ Supervisory Read-Only Banner -->
      <div v-if="auth.isSupervisory" class="scx-hq-banner" data-testid="hq-supervisory-banner" role="alert">
        <el-alert
          type="warning"
          show-icon
          :closable="false"
          title="当前处于集团总部只读监管模式（GROUP_HQ_SUPERVISORY_VIEW）：可跨子公司审计查询全部供应链数据，所有新增、审批、出入库与状态变更等写操作均已严格禁用。"
        />
      </div>

      <!-- View Outlet -->
      <main class="scx-content">
        <router-view :key="`${route.fullPath}-${auth.tenantVersion}`" />
      </main>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Box, Document, Menu, OfficeBuilding, Warning } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
import { checkScxHealthReadyApi } from '@/api/scx'
import { extractErrorMessage } from '@/api/client'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const mobileNavOpen = ref(false)
const switchingTenant = ref(false)
const healthState = ref<'checking' | 'ready' | 'degraded'>('checking')

const navItems = [
  { path: '/suppliers', label: '供应商主数据', icon: OfficeBuilding },
  { path: '/procurement', label: '采购与三单匹配', icon: Document },
  { path: '/inventory', label: '多仓库存与预警', icon: Box },
  { path: '/risk', label: '风险与 AI 研判', icon: Warning },
]

const currentTitle = computed(() => (route.meta.title as string) || 'SupplyChainX')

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
    const res = await checkScxHealthReadyApi()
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
.scx-shell {
  display: flex;
  min-height: 100vh;
  width: 100%;
  overflow-x: hidden;
}

.scx-sidebar {
  width: 236px;
  flex-shrink: 0;
  background: var(--scx-sidebar-bg);
  color: var(--scx-sidebar-text);
  display: flex;
  flex-direction: column;
  padding: 18px 14px;
}

.scx-mobile-sidebar {
  height: 100%;
  background: var(--scx-sidebar-bg);
  color: var(--scx-sidebar-text);
  display: flex;
  flex-direction: column;
  padding: 18px 14px;
}

.scx-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 4px 6px 20px;
  border-bottom: 1px solid rgba(148, 163, 184, 0.16);
}

.scx-brand-badge {
  width: 36px;
  height: 36px;
  border-radius: 8px;
  background: linear-gradient(135deg, #0ea5e9, #2563eb);
  color: #fff;
  font-weight: 800;
  font-size: 13px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.scx-brand-name {
  font-size: 15px;
  font-weight: 700;
  color: #f8fafc;
}

.scx-brand-sub {
  font-size: 11px;
  color: #94a3b8;
}

.scx-nav {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 16px;
  flex: 1;
}

.scx-nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 8px;
  color: var(--scx-sidebar-text);
  text-decoration: none;
  font-size: 14px;
  font-weight: 500;
  transition: background 0.15s ease, color 0.15s ease;
}

.scx-nav-item:hover {
  background: rgba(255, 255, 255, 0.06);
  color: #ffffff;
}

.scx-nav-item.active {
  background: rgba(14, 165, 233, 0.18);
  color: #38bdf8;
}

.scx-sidebar-footer {
  padding-top: 12px;
  border-top: 1px solid rgba(148, 163, 184, 0.16);
}

.scx-health-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: #94a3b8;
}

.scx-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #94a3b8;
}
.scx-dot.is-ready {
  background: #22c55e;
}
.scx-dot.is-degraded {
  background: #ef4444;
}

.scx-main-wrapper {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.scx-header {
  min-height: 56px;
  background: #ffffff;
  border-bottom: 1px solid var(--scx-border);
  padding: 8px 18px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.scx-header-left {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.scx-mobile-menu-btn {
  display: none;
  padding: 4px 6px;
}

.scx-breadcrumb-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--scx-text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.scx-header-right {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.scx-tenant-select {
  width: 190px;
}

.scx-user-name {
  font-size: 13px;
  color: var(--scx-muted);
  max-width: 150px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.scx-hq-banner {
  padding: 12px 18px 0;
}

.scx-content {
  flex: 1;
  padding: 18px;
  min-width: 0;
}

:deep(.scx-mobile-drawer .el-drawer__body) {
  padding: 0;
}

@media (max-width: 900px) {
  .scx-sidebar {
    display: none;
  }
  .scx-mobile-menu-btn {
    display: inline-flex;
  }
  .scx-header {
    padding: 8px 12px;
  }
  .scx-content {
    padding: 12px;
  }
  .scx-tenant-select {
    width: 140px;
  }
  .scx-user-name {
    display: none;
  }
}
</style>
