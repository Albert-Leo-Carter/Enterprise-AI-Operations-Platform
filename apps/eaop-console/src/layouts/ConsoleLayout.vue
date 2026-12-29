<template>
  <div class="console-shell eaop-space-backdrop">
    <!-- Collapsible Futuristic Sidebar (12 Primary Modules) -->
    <aside class="console-sidebar" :class="{ 'is-collapsed': ui.sidebarCollapsed }">
      <div class="brand-header" @click="router.push('/dashboard')">
        <div class="brand-emblem">
          <span class="emblem-core">E</span>
        </div>
        <div v-show="!ui.sidebarCollapsed" class="brand-copy">
          <div class="brand-name">EAOP</div>
          <div class="brand-sub">Enterprise Intelligence</div>
        </div>
      </div>

      <nav class="nav-scroll" aria-label="EAOP 集团主导航">
        <div v-for="group in groupedNavItems" :key="group.key" class="nav-group">
          <div v-show="!ui.sidebarCollapsed" class="nav-group-title">{{ group.label }}</div>
          <router-link
            v-for="item in group.items"
            :key="item.path"
            :to="item.path"
            class="nav-item"
            :class="{ 'is-active': route.path === item.path }"
            :title="ui.sidebarCollapsed ? item.label : undefined"
          >
            <el-icon class="nav-icon"><component :is="item.icon" /></el-icon>
            <span v-show="!ui.sidebarCollapsed" class="nav-label">{{ item.label }}</span>
            <span v-if="item.badge && !ui.sidebarCollapsed" class="nav-stage-tag">{{ item.badge }}</span>
          </router-link>
        </div>
      </nav>

      <div class="sidebar-footer">
        <div v-if="!ui.sidebarCollapsed" class="tenant-telemetry">
          <div class="tenant-telemetry-top">
            <span class="tenant-title" :title="auth.profile?.tenant_name">{{ auth.profile?.tenant_name || '—' }}</span>
            <el-tag size="small" :type="tenantMeta.tone" effect="dark">{{ tenantMeta.label }}</el-tag>
          </div>
          <div class="tenant-code-line font-mono-code">
            {{ auth.profile?.tenant_code || '—' }} · RS256 IAM
          </div>
        </div>
        <button type="button" class="collapse-btn" @click="ui.toggleSidebar" :title="ui.sidebarCollapsed ? '展开导航' : '收起导航'">
          <el-icon><component :is="ui.sidebarCollapsed ? 'Expand' : 'Fold'" /></el-icon>
          <span v-show="!ui.sidebarCollapsed">收起侧边栏</span>
        </button>
      </div>
    </aside>

    <!-- Main Right Shell -->
    <div class="console-main-wrap">
      <header class="console-topbar">
        <div class="topbar-left">
          <div class="context-block">
            <span class="ctx-k">当前租户</span>
            <el-select
              v-if="auth.canSwitchTenant"
              :model-value="auth.profile?.tenant_code"
              size="small"
              class="tenant-switcher"
              :loading="switching"
              @change="handleSwitchTenant"
            >
              <el-option
                v-for="t in auth.switchableTenants"
                :key="t.tenant_id"
                :label="`${t.tenant_name} (${t.tenant_type === 'GROUP_HQ' ? '总部' : '子公司'})`"
                :value="t.tenant_code"
              />
            </el-select>
            <div v-else class="ctx-static">
              <el-tooltip
                :content="auth.profile?.tenant_name || '—'"
                placement="bottom"
                :show-after="200"
                :disabled="!auth.profile?.tenant_name"
              >
                <strong class="tenant-static-name">{{ auth.profile?.tenant_name || '—' }}</strong>
              </el-tooltip>
              <el-tag size="small" :type="tenantMeta.tone" effect="plain" class="tenant-type-tag">{{ tenantMeta.label }}</el-tag>
            </div>
          </div>

          <span class="topbar-sep hide-md" />

          <div class="context-block hide-md">
            <span class="ctx-k">所属组织</span>
            <span class="ctx-v" :title="auth.primaryOrgName">{{ auth.primaryOrgName }}</span>
          </div>
        </div>

        <div class="topbar-right">
          <button type="button" class="search-trigger" @click="ui.searchOpen = true">
            <el-icon><Search /></el-icon>
            <span class="hide-md">全局搜索模块与系统…</span>
            <kbd class="kbd-hint hide-md">Ctrl K</kbd>
          </button>

          <button type="button" class="health-pill" @click="healthDrawer = true" title="查看平台健康状态">
            <StatusPulse
              :tone="iamHealthy ? 'live' : 'warning'"
              :label="iamHealthy ? 'IAM 在线' : '健康检查'"
            />
          </button>

          <el-tooltip :content="ui.reducedMotion ? '当前：节能静态模式（点击开启轻量动效）' : '当前：标准科技动效（点击切换节能模式）'">
            <button type="button" class="icon-btn" @click="ui.toggleReducedMotion" aria-label="切换动效模式">
              <el-icon><component :is="ui.reducedMotion ? 'Sunny' : 'MagicStick'" /></el-icon>
            </button>
          </el-tooltip>

          <el-badge :value="pendingNoticeCount" :hidden="pendingNoticeCount === 0" type="danger">
            <button type="button" class="icon-btn" @click="router.push('/notifications')" title="统一通知中心">
              <el-icon><Bell /></el-icon>
            </button>
          </el-badge>

          <el-dropdown trigger="click" @command="handleUserCommand">
            <div class="user-chip">
              <el-avatar :size="30" class="user-avatar">
                {{ (auth.profile?.display_name || 'U').slice(0, 1).toUpperCase() }}
              </el-avatar>
              <div class="user-meta hide-user-meta">
                <div class="user-name">{{ auth.profile?.display_name }}</div>
                <div class="user-role">{{ (auth.profile?.roles || []).join(' / ') || '标准成员' }}</div>
              </div>
              <el-icon><ArrowDown /></el-icon>
            </div>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="profile">个人身份与 IAM 权限</el-dropdown-item>
                <el-dropdown-item command="iam-admin">打开 IAM 管理后台 (:8091)</el-dropdown-item>
                <el-dropdown-item divided command="logout">安全退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </header>

      <!-- Group HQ Read-Only Supervisory Banner -->
      <div v-if="auth.isSupervisory" class="supervisory-strip">
        <div>
          <strong>集团总部只读监管视角</strong>：您当前正以集团总部授权身份监管子公司
          <code class="eaop-code-pill">{{ auth.profile?.tenant_code }}</code>（仅限只读巡检，写操作将由后端强制拦截）。
        </div>
        <el-button size="small" type="warning" plain :loading="switching" @click="returnToGroupHQ">
          返回集团总部
        </el-button>
      </div>

      <!-- Central Workspace (Unmounts immediately on logout to avoid transient 401 calls) -->
      <main class="console-workspace">
        <router-view
          v-if="auth.isAuthenticated && auth.profile"
          :key="auth.profile.tenant_id"
          v-slot="{ Component }"
        >
          <Transition name="eaop-route" mode="out-in">
            <component :is="Component" />
          </Transition>
        </router-view>
      </main>
    </div>

    <!-- Global Search Modal (Ctrl + K) -->
    <el-dialog v-model="ui.searchOpen" title="EAOP 全局快速导航与系统检索" width="560px" destroy-on-close>
      <el-input
        v-model="searchQuery"
        placeholder="输入模块名称、业务系统（如 ReconcileX）或关键字（如 LangGraph / RAG / IAM）"
        prefix-icon="Search"
        clearable
        autofocus
      />
      <div class="search-results">
        <div
          v-for="item in searchMatches"
          :key="item.path"
          class="search-result-row"
          @click="jumpFromSearch(item.path)"
        >
          <div class="search-row-left">
            <el-icon><component :is="item.icon" /></el-icon>
            <span>{{ item.label }}</span>
          </div>
          <span class="search-row-path font-mono-code">{{ item.path }}</span>
        </div>
        <el-empty v-if="searchMatches.length === 0" description="未匹配到当前账号可访问的模块" :image-size="60" />
      </div>
    </el-dialog>

    <!-- System Health Drawer -->
    <el-drawer v-model="healthDrawer" title="EAOP 三层架构运行健康遥测" size="440px">
      <div class="health-drawer-head">
        <span style="font-size: 12px; color: var(--eaop-text-secondary)">实时探活仅反映真实接口状态，不虚构未上线服务</span>
        <el-button size="small" :loading="ui.checkingHealth" @click="ui.refreshHealth">重新探活</el-button>
      </div>
      <div class="health-list">
        <div v-for="svc in ui.servicesHealth" :key="svc.key" class="health-item">
          <div class="health-item-top">
            <strong>{{ svc.name }}</strong>
            <StatusPulse
              :tone="svc.status === 'HEALTHY' ? 'live' : svc.status === 'EXTERNAL_LINK' ? 'info' : svc.status === 'NOT_CONNECTED' ? 'planned' : 'danger'"
              :pulse="svc.status === 'HEALTHY'"
              :label="svc.status"
            />
          </div>
          <div class="health-item-detail">{{ svc.detail }}</div>
        </div>
      </div>
    </el-drawer>

    <!-- Personal IAM Profile Dialog -->
    <el-dialog v-model="profileDialog" title="当前登录身份与生效权限（源自 EAOP IAM）" width="600px">
      <el-descriptions :column="2" border size="small">
        <el-descriptions-item label="姓名">{{ auth.profile?.display_name }}</el-descriptions-item>
        <el-descriptions-item label="邮箱">{{ auth.profile?.email }}</el-descriptions-item>
        <el-descriptions-item label="当前租户">
          {{ auth.profile?.tenant_name }} ({{ auth.profile?.tenant_code }})
        </el-descriptions-item>
        <el-descriptions-item label="租户层级">{{ tenantMeta.label }}</el-descriptions-item>
        <el-descriptions-item label="主属组织">{{ auth.primaryOrgName }}</el-descriptions-item>
        <el-descriptions-item label="已授权应用">
          {{ (auth.profile?.enabled_apps || []).join(', ') || '—' }}
        </el-descriptions-item>
        <el-descriptions-item label="当前角色" :span="2">
          <el-tag v-for="r in auth.profile?.roles || []" :key="r" size="small" style="margin: 2px 4px 2px 0">
            {{ r }}
          </el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="生效权限码" :span="2">
          <div class="perm-scroll">
            <el-tag v-for="p in auth.profile?.permissions || []" :key="p" size="small" type="info">
              {{ p }}
            </el-tag>
          </div>
        </el-descriptions-item>
      </el-descriptions>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import StatusPulse from '@/components/StatusPulse.vue'
import { EXTERNAL_PORTALS } from '@/api/contracts'
import { extractErrorMessage } from '@/api/client'
import { listPersonnelChangesApi } from '@/api/iam'
import { useConsoleNavigation } from '@/composables/useNavigation'
import { useAuthStore } from '@/stores/auth'
import { useConsoleStore } from '@/stores/console'
import { TENANT_TYPE_META } from '@/utils/format'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const ui = useConsoleStore()
const { visibleNavItems, groupedNavItems } = useConsoleNavigation()

const switching = ref(false)
const healthDrawer = ref(false)
const profileDialog = ref(false)
const searchQuery = ref('')
const pendingNoticeCount = ref(0)

const tenantMeta = computed(() => {
  const t = auth.profile?.tenant_type || 'SUBSIDIARY'
  return TENANT_TYPE_META[t] || { label: t, tone: 'info' as const }
})

const iamHealthy = computed(() =>
  ui.servicesHealth.some((s) => s.key === 'iam' && s.status === 'HEALTHY')
)

const searchMatches = computed(() => {
  const kw = searchQuery.value.trim().toLowerCase()
  if (!kw) return visibleNavItems.value
  return visibleNavItems.value.filter(
    (item) =>
      item.label.toLowerCase().includes(kw) ||
      item.path.toLowerCase().includes(kw) ||
      item.keywords.some((k) => k.toLowerCase().includes(kw))
  )
})

async function loadPendingBadge(): Promise<void> {
  if (!auth.isAuthenticated || !auth.hasPermission('iam:personnel_change:read')) {
    pendingNoticeCount.value = 0
    return
  }
  try {
    const items = await listPersonnelChangesApi('PENDING')
    pendingNoticeCount.value = items.length
  } catch {
    pendingNoticeCount.value = 0
  }
}

async function handleSwitchTenant(targetCode: string): Promise<void> {
  if (!targetCode || targetCode === auth.profile?.tenant_code) return
  switching.value = true
  try {
    await auth.switchTenant(targetCode)
    ElMessage.success(`已切换租户上下文至「${auth.profile?.tenant_name}」`)
    await loadPendingBadge()
    const anyPerms = route.meta.anyPerms as string[] | undefined
    if (anyPerms && !auth.hasAnyPermission(anyPerms)) {
      await router.replace('/dashboard')
    }
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '租户切换已被后端安全策略拒绝'))
  } finally {
    switching.value = false
  }
}

async function returnToGroupHQ(): Promise<void> {
  const hq = auth.switchableTenants.find((t) => t.tenant_type === 'GROUP_HQ')
  if (hq) {
    await handleSwitchTenant(hq.tenant_code)
  }
}

function jumpFromSearch(path: string): void {
  ui.searchOpen = false
  searchQuery.value = ''
  void router.push(path)
}

async function handleUserCommand(cmd: string): Promise<void> {
  if (cmd === 'profile') {
    profileDialog.value = true
  } else if (cmd === 'iam-admin') {
    window.open(EXTERNAL_PORTALS.iamAdminUrl, '_blank', 'noopener,noreferrer')
  } else if (cmd === 'logout') {
    try {
      await ElMessageBox.confirm(
        '确认安全退出 EAOP 集团运营中心？退出后当前 RS256 令牌将立即写入 Redis 吊销。',
        '安全退出',
        { type: 'warning' }
      )
    } catch {
      return
    }
    await auth.logout()
    await router.replace('/login')
  }
}

function onKeyDown(e: KeyboardEvent): void {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault()
    ui.searchOpen = !ui.searchOpen
  }
}

onMounted(() => {
  window.addEventListener('keydown', onKeyDown)
  void ui.refreshHealth()
  void loadPendingBadge()
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeyDown)
})
</script>

<style scoped>
.console-shell {
  display: flex;
  height: 100vh;
  width: 100%;
  overflow: hidden;
}

.console-sidebar {
  width: var(--eaop-sidebar-width);
  flex-shrink: 0;
  background: rgba(8, 15, 32, 0.88);
  backdrop-filter: blur(16px);
  border-right: 1px solid var(--eaop-border-subtle);
  display: flex;
  flex-direction: column;
  transition: width var(--eaop-duration-base) var(--eaop-ease-standard);
  z-index: 20;
}

.console-sidebar.is-collapsed {
  width: var(--eaop-sidebar-collapsed);
}

.brand-header {
  height: var(--eaop-topbar-height);
  display: flex;
  align-items: center;
  gap: 11px;
  padding: 0 16px;
  border-bottom: 1px solid var(--eaop-border-subtle);
  cursor: pointer;
}

.brand-emblem {
  width: 34px;
  height: 34px;
  border-radius: 10px;
  background: linear-gradient(135deg, #2563eb 0%, #06b6d4 58%, #8b5cf6 100%);
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  box-shadow: 0 4px 16px rgba(37, 99, 235, 0.4);
}

.emblem-core {
  color: #ffffff;
  font-weight: 800;
  font-size: 16px;
  letter-spacing: -0.02em;
}

.brand-name {
  font-size: 15px;
  font-weight: 700;
  letter-spacing: 0.06em;
  color: var(--eaop-text-primary);
}

.brand-sub {
  font-size: 11px;
  color: var(--eaop-primary);
  letter-spacing: 0.02em;
}

.nav-scroll {
  flex: 1;
  overflow-y: auto;
  padding: 12px 10px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.nav-group-title {
  font-size: 11px;
  font-weight: 600;
  color: var(--eaop-text-muted);
  text-transform: uppercase;
  letter-spacing: 0.06em;
  padding: 0 10px 6px;
}

.nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  height: 38px;
  padding: 0 11px;
  border-radius: 8px;
  color: var(--eaop-text-secondary);
  text-decoration: none;
  font-size: 13px;
  font-weight: 500;
  margin-bottom: 2px;
  border: 1px solid transparent;
  transition: all var(--eaop-duration-fast) var(--eaop-ease-standard);
}

.nav-item:hover {
  color: var(--eaop-text-primary);
  background: rgba(56, 189, 248, 0.09);
}

.nav-item.is-active {
  color: #ffffff;
  background: linear-gradient(90deg, rgba(37, 99, 235, 0.34), rgba(56, 189, 248, 0.14));
  border-color: rgba(56, 189, 248, 0.36);
}

.nav-icon {
  font-size: 16px;
  flex-shrink: 0;
}

.nav-label {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.nav-stage-tag {
  font-size: 10px;
  font-family: var(--eaop-font-mono);
  color: var(--eaop-ai-violet-bright);
  background: var(--eaop-ai-violet-soft);
  border: 1px solid rgba(139, 92, 246, 0.32);
  padding: 1px 5px;
  border-radius: 4px;
}

.sidebar-footer {
  padding: 10px;
  border-top: 1px solid var(--eaop-border-subtle);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.tenant-telemetry {
  background: rgba(15, 28, 56, 0.6);
  border: 1px solid var(--eaop-border-subtle);
  border-radius: 8px;
  padding: 9px 10px;
}

.tenant-telemetry-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}

.tenant-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--eaop-text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.tenant-code-line {
  margin-top: 4px;
  font-size: 11px;
  color: var(--eaop-text-muted);
}

.collapse-btn {
  width: 100%;
  height: 34px;
  border-radius: 8px;
  border: 1px solid var(--eaop-border-subtle);
  background: rgba(15, 28, 56, 0.5);
  color: var(--eaop-text-secondary);
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  font-size: 12px;
  cursor: pointer;
  transition: all var(--eaop-duration-fast) var(--eaop-ease-standard);
}

.collapse-btn:hover {
  color: var(--eaop-text-primary);
  border-color: var(--eaop-border-glow);
}

.console-main-wrap {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.console-topbar {
  height: var(--eaop-topbar-height);
  flex-shrink: 0;
  background: rgba(8, 15, 32, 0.78);
  backdrop-filter: blur(14px);
  border-bottom: 1px solid var(--eaop-border-subtle);
  padding: 0 20px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  z-index: 15;
}

.topbar-left,
.topbar-right {
  display: flex;
  align-items: center;
  gap: 12px;
}

.topbar-left {
  flex: 1;
  min-width: 0;
  overflow: hidden;
}

.topbar-right {
  flex-shrink: 0;
}

.context-block {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  min-width: 0;
  max-width: 100%;
  white-space: nowrap;
}

.ctx-k {
  font-size: 11px;
  color: var(--eaop-text-muted);
  white-space: nowrap;
  flex-shrink: 0;
}

.ctx-v {
  color: var(--eaop-text-primary);
  font-weight: 500;
  max-width: 160px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ctx-static {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  max-width: 100%;
}

.tenant-static-name {
  display: block;
  flex: 1 1 auto;
  min-width: 0;
  max-width: clamp(200px, 28vw, 320px);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--eaop-text-primary);
}

.tenant-type-tag {
  flex-shrink: 0;
}

.tenant-switcher {
  width: clamp(190px, 24vw, 248px);
  flex-shrink: 1;
  min-width: 148px;
}

.topbar-sep {
  width: 1px;
  height: 18px;
  background: var(--eaop-border-subtle);
}

.search-trigger {
  height: 34px;
  padding: 0 12px;
  border-radius: 8px;
  border: 1px solid var(--eaop-border-subtle);
  background: rgba(15, 28, 56, 0.65);
  color: var(--eaop-text-secondary);
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  cursor: pointer;
  transition: border-color var(--eaop-duration-fast) var(--eaop-ease-standard);
}

.search-trigger:hover {
  border-color: var(--eaop-border-glow);
  color: var(--eaop-text-primary);
}

.kbd-hint {
  font-family: var(--eaop-font-mono);
  font-size: 10px;
  padding: 1px 5px;
  border-radius: 4px;
  border: 1px solid var(--eaop-border-medium);
  color: var(--eaop-text-muted);
}

.health-pill {
  height: 34px;
  padding: 0 11px;
  border-radius: 8px;
  border: 1px solid var(--eaop-border-subtle);
  background: rgba(15, 28, 56, 0.55);
  cursor: pointer;
}

.health-pill:hover {
  border-color: var(--eaop-border-glow);
}

.icon-btn {
  width: 34px;
  height: 34px;
  border-radius: 8px;
  border: 1px solid var(--eaop-border-subtle);
  background: rgba(15, 28, 56, 0.55);
  color: var(--eaop-text-secondary);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}

.icon-btn:hover {
  color: var(--eaop-primary);
  border-color: var(--eaop-border-glow);
}

.user-chip {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 4px 8px;
  border-radius: 8px;
  cursor: pointer;
}

.user-chip:hover {
  background: rgba(56, 189, 248, 0.08);
}

.user-avatar {
  background: linear-gradient(135deg, #2563eb, #8b5cf6);
  color: #fff;
  font-weight: 700;
}

.user-meta {
  line-height: 1.25;
}

.user-name {
  font-size: 13px;
  font-weight: 600;
  color: var(--eaop-text-primary);
  max-width: 128px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.user-role {
  font-size: 11px;
  color: var(--eaop-text-muted);
  max-width: 128px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.supervisory-strip {
  background: rgba(245, 158, 11, 0.14);
  border-bottom: 1px solid rgba(245, 158, 11, 0.34);
  color: #fde68a;
  padding: 8px 20px;
  font-size: 13px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.console-workspace {
  flex: 1;
  overflow-y: auto;
  padding: 20px 24px 28px;
}

.search-results {
  margin-top: 12px;
  max-height: 320px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.search-result-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 12px;
  border-radius: 8px;
  cursor: pointer;
  border: 1px solid transparent;
}

.search-result-row:hover {
  background: rgba(56, 189, 248, 0.1);
  border-color: var(--eaop-border-glow);
}

.search-row-left {
  display: flex;
  align-items: center;
  gap: 10px;
  color: var(--eaop-text-primary);
  font-size: 13px;
}

.search-row-path {
  font-size: 12px;
  color: var(--eaop-text-muted);
}

.health-drawer-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 14px;
}

.health-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.health-item {
  border: 1px solid var(--eaop-border-subtle);
  background: rgba(15, 28, 56, 0.5);
  border-radius: 10px;
  padding: 12px 14px;
}

.health-item-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}

.health-item-detail {
  font-size: 12px;
  color: var(--eaop-text-secondary);
}

.perm-scroll {
  max-height: 170px;
  overflow-y: auto;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

@media (max-width: 1120px) {
  .hide-md {
    display: none;
  }
  .console-topbar {
    padding: 0 14px;
    gap: 10px;
  }
  .topbar-left,
  .topbar-right {
    gap: 8px;
  }
  .tenant-static-name {
    max-width: clamp(180px, 34vw, 260px);
  }
  .tenant-switcher {
    width: clamp(180px, 30vw, 224px);
  }
}

@media (max-width: 960px) {
  .hide-user-meta {
    display: none;
  }
  .tenant-static-name {
    max-width: clamp(180px, 40vw, 260px);
  }
}

@media (max-width: 820px) {
  .hide-sm,
  .ctx-k {
    display: none;
  }
  .tenant-static-name {
    max-width: 100%;
  }
  .tenant-switcher {
    width: clamp(168px, 42vw, 220px);
  }
  .console-workspace {
    padding: 14px;
  }
}

@media (max-width: 768px) {
  .console-sidebar {
    width: var(--eaop-sidebar-collapsed);
  }
  .brand-header {
    justify-content: center;
    padding: 0;
  }
  .brand-copy,
  .nav-group-title,
  .nav-label,
  .nav-stage-tag,
  .tenant-telemetry,
  .collapse-btn span {
    display: none !important;
  }
  .nav-item {
    justify-content: center;
    padding: 0;
  }
  .console-topbar {
    padding: 0 12px;
    gap: 8px;
  }
  .topbar-left,
  .topbar-right {
    gap: 6px;
  }
  .tenant-static-name {
    max-width: 100%;
  }
  .tenant-switcher {
    width: clamp(160px, 44vw, 210px);
  }
}

@media (max-width: 640px) {
  .tenant-type-tag {
    display: none;
  }
  .health-pill {
    padding: 0 8px;
  }
}

@media (max-width: 560px) {
  .health-pill {
    display: none;
  }
  .search-trigger {
    padding: 0 9px;
  }
  .tenant-static-name {
    max-width: 100%;
  }
  .tenant-switcher {
    width: clamp(148px, 48vw, 196px);
  }
}
</style>
