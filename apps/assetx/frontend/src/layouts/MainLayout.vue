<template>
  <div class="assetx-shell">
    <!-- Desktop Sidebar -->
    <aside class="assetx-sidebar" aria-label="主导航">
      <div class="assetx-brand">
        <div class="assetx-brand-badge">ASTX</div>
        <div class="assetx-brand-text">
          <div class="assetx-brand-name">AssetX</div>
          <div class="assetx-brand-sub">EAOP 企业资产管理平台</div>
        </div>
      </div>

      <nav class="assetx-nav">
        <router-link
          v-for="item in navItems"
          :key="item.path"
          :to="item.path"
          class="assetx-nav-item"
          :class="{ active: route.path === item.path }"
        >
          <el-icon><component :is="item.icon" /></el-icon>
          <span>{{ item.label }}</span>
        </router-link>
      </nav>

      <div class="assetx-sidebar-footer">
        <div class="assetx-health-row" data-testid="assetx-health-indicator">
          <span class="assetx-dot" :class="healthStatusClass" />
          <span class="assetx-health-text">后端就绪：{{ healthLabel }}</span>
        </div>
      </div>
    </aside>

    <!-- Mobile Drawer Navigation (390px narrow screen support) -->
    <el-drawer
      v-model="mobileNavOpen"
      direction="ltr"
      size="260px"
      :with-header="false"
      class="assetx-mobile-drawer"
    >
      <div class="assetx-mobile-sidebar">
        <div class="assetx-brand">
          <div class="assetx-brand-badge">ASTX</div>
          <div class="assetx-brand-text">
            <div class="assetx-brand-name">AssetX</div>
            <div class="assetx-brand-sub">EAOP 企业资产管理平台</div>
          </div>
        </div>
        <nav class="assetx-nav">
          <router-link
            v-for="item in navItems"
            :key="item.path"
            :to="item.path"
            class="assetx-nav-item"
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
    <div class="assetx-main-wrapper">
      <header class="assetx-header">
        <div class="assetx-header-left">
          <el-button
            class="assetx-mobile-menu-btn"
            data-testid="mobile-nav-toggle"
            text
            @click="mobileNavOpen = true"
            aria-label="打开导航菜单"
          >
            <el-icon :size="20"><Menu /></el-icon>
          </el-button>
          <div class="assetx-breadcrumb-title">{{ currentTitle }}</div>
        </div>

        <div class="assetx-header-right">
          <el-select
            v-if="auth.canSwitchTenant"
            :model-value="auth.profile?.tenant_code"
            size="small"
            class="assetx-tenant-select"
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

          <span class="assetx-user-name">{{ auth.profile?.display_name || auth.profile?.email || '已登录' }}</span>

          <el-button size="small" plain data-testid="logout-btn" @click="handleLogout">退出</el-button>
        </div>
      </header>

      <!-- Mandatory HQ Supervisory Read-Only Banner -->
      <div v-if="auth.isSupervisory" class="assetx-hq-banner" data-testid="hq-supervisory-banner" role="alert">
        <el-alert
          type="warning"
          show-icon
          :closable="false"
          title="当前处于集团总部只读监管模式（GROUP_HQ_SUPERVISORY_VIEW）：可跨子公司审计查询全部固定/无形资产台账、折旧流水、调拨处置审批单、实物盘点与 AI 研判报告，所有写操作均已严格禁用。"
        />
      </div>

      <!-- View Outlet -->
      <main class="assetx-content">
        <router-view :key="`${route.fullPath}-${auth.tenantVersion}`" />
      </main>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Box, Coin, Cpu, Menu, Switch } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
import { checkAssetXHealthReadyApi } from '@/api/assetx'
import { extractErrorMessage } from '@/api/client'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const mobileNavOpen = ref(false)
const switchingTenant = ref(false)
const healthState = ref<'checking' | 'ready' | 'degraded'>('checking')

const navItems = [
  { path: '/assets', label: '资产全生命周期台账', icon: Box },
  { path: '/depreciation', label: '折旧引擎与多币种', icon: Coin },
  { path: '/transfers-disposals', label: '调拨处置与审批', icon: Switch },
  { path: '/inventory-ai', label: '盘点与 AI 研判', icon: Cpu },
]

const currentTitle = computed(() => (route.meta.title as string) || 'AssetX')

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
    const res = await checkAssetXHealthReadyApi()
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
.assetx-shell {
  display: flex;
  min-height: 100vh;
  width: 100%;
  overflow-x: hidden;
}

.assetx-sidebar {
  width: 240px;
  flex-shrink: 0;
  background: var(--assetx-sidebar-bg);
  color: var(--assetx-sidebar-text);
  display: flex;
  flex-direction: column;
  padding: 18px 14px;
}

.assetx-mobile-sidebar {
  height: 100%;
  background: var(--assetx-sidebar-bg);
  color: var(--assetx-sidebar-text);
  display: flex;
  flex-direction: column;
  padding: 18px 14px;
}

.assetx-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 4px 6px 20px;
  border-bottom: 1px solid rgba(148, 163, 184, 0.16);
}

.assetx-brand-badge {
  width: 38px;
  height: 36px;
  border-radius: 8px;
  background: linear-gradient(135deg, #059669, #10b981);
  color: #fff;
  font-weight: 800;
  font-size: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.assetx-brand-name {
  font-size: 15px;
  font-weight: 700;
  color: #f8fafc;
}

.assetx-brand-sub {
  font-size: 11px;
  color: #94a3b8;
}

.assetx-nav {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 16px;
  flex: 1;
}

.assetx-nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 8px;
  color: var(--assetx-sidebar-text);
  text-decoration: none;
  font-size: 14px;
  font-weight: 500;
  transition: background 0.15s ease, color 0.15s ease;
}

.assetx-nav-item:hover {
  background: rgba(255, 255, 255, 0.06);
  color: #ffffff;
}

.assetx-nav-item.active {
  background: rgba(5, 150, 105, 0.28);
  color: #6ee7b7;
}

.assetx-sidebar-footer {
  padding-top: 12px;
  border-top: 1px solid rgba(148, 163, 184, 0.16);
}

.assetx-health-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: #94a3b8;
}

.assetx-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #94a3b8;
}
.assetx-dot.is-ready {
  background: #22c55e;
}
.assetx-dot.is-degraded {
  background: #ef4444;
}

.assetx-main-wrapper {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.assetx-header {
  min-height: 56px;
  background: #ffffff;
  border-bottom: 1px solid var(--assetx-border);
  padding: 8px 18px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.assetx-header-left {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.assetx-mobile-menu-btn {
  display: none;
  padding: 4px 6px;
}

.assetx-breadcrumb-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--assetx-text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.assetx-header-right {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.assetx-tenant-select {
  width: 190px;
}

.assetx-user-name {
  font-size: 13px;
  color: var(--assetx-muted);
  max-width: 150px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.assetx-hq-banner {
  padding: 12px 18px 0;
}

.assetx-content {
  flex: 1;
  padding: 18px;
  min-width: 0;
}

:deep(.assetx-mobile-drawer .el-drawer__body) {
  padding: 0;
}

@media (max-width: 900px) {
  .assetx-sidebar {
    display: none;
  }
  .assetx-mobile-menu-btn {
    display: inline-flex;
  }
  .assetx-header {
    padding: 8px 12px;
  }
  .assetx-content {
    padding: 12px;
  }
  .assetx-tenant-select {
    width: 140px;
  }
  .assetx-user-name {
    display: none;
  }
}
</style>
