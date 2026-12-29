<template>
  <el-container class="admin-shell">
    <el-aside v-if="!isMobile" width="236px" class="admin-sidebar">
      <div class="brand">
        <div class="brand-logo">EA</div>
        <div>
          <div class="brand-title">EAOP 集团 IAM</div>
          <div class="brand-sub">统一身份认证与权限中心</div>
        </div>
      </div>

      <el-menu
        :default-active="route.path"
        router
        background-color="#0f172a"
        text-color="#cbd5e1"
        active-text-color="#ffffff"
        class="sidebar-menu"
      >
        <el-menu-item
          v-for="item in visibleMenus"
          :key="item.path"
          :index="item.path"
        >
          <el-icon><component :is="item.icon" /></el-icon>
          <span>{{ item.label }}</span>
        </el-menu-item>
      </el-menu>

      <div class="sidebar-footer">
        <div class="tenant-pill">
          <span class="tenant-pill-name">{{ auth.profile?.tenant_name || '—' }}</span>
          <el-tag size="small" :type="tenantTypeMeta.tag" effect="dark">{{ tenantTypeMeta.label }}</el-tag>
        </div>
        <div class="tenant-pill-code">代码：{{ auth.profile?.tenant_code }} · RS256 / PG16 RLS</div>
      </div>
    </el-aside>

    <!-- 窄屏（<=768px，如 390px 移动端）抽屉导航 -->
    <el-drawer
      v-if="isMobile"
      v-model="mobileNavOpen"
      direction="ltr"
      size="240px"
      :with-header="false"
      class="mobile-nav-drawer"
    >
      <div class="admin-sidebar mobile-sidebar-inner">
        <div class="brand">
          <div class="brand-logo">EA</div>
          <div>
            <div class="brand-title">EAOP 集团 IAM</div>
            <div class="brand-sub">统一身份认证与权限中心</div>
          </div>
        </div>

        <el-menu
          :default-active="route.path"
          router
          background-color="#0f172a"
          text-color="#cbd5e1"
          active-text-color="#ffffff"
          class="sidebar-menu"
          @select="mobileNavOpen = false"
        >
          <el-menu-item
            v-for="item in visibleMenus"
            :key="item.path"
            :index="item.path"
          >
            <el-icon><component :is="item.icon" /></el-icon>
            <span>{{ item.label }}</span>
          </el-menu-item>
        </el-menu>

        <div class="sidebar-footer">
          <div class="tenant-pill">
            <span class="tenant-pill-name">{{ auth.profile?.tenant_name || '—' }}</span>
            <el-tag size="small" :type="tenantTypeMeta.tag" effect="dark">{{ tenantTypeMeta.label }}</el-tag>
          </div>
          <div class="tenant-pill-code">代码：{{ auth.profile?.tenant_code }} · RS256 / PG16 RLS</div>
        </div>
      </div>
    </el-drawer>

    <el-container class="admin-main-wrap">
      <el-header height="60px" class="admin-topbar">
        <div class="topbar-left">
          <el-button
            v-if="isMobile"
            circle
            size="small"
            class="mobile-nav-trigger"
            title="打开导航菜单"
            @click="mobileNavOpen = true"
          >
            <el-icon><Menu /></el-icon>
          </el-button>
          <div class="context-chip">
            <span class="chip-label">当前租户</span>
            <template v-if="auth.canSwitchTenant">
              <el-select
                :model-value="auth.profile?.tenant_code"
                size="small"
                style="width: 210px"
                :loading="switching"
                @change="handleSwitchTenant"
              >
                <el-option
                  v-for="t in switchableTenants"
                  :key="t.tenant_id"
                  :label="`${t.tenant_name} (${t.tenant_type === 'GROUP_HQ' ? '总部' : '子公司'})`"
                  :value="t.tenant_code"
                />
              </el-select>
            </template>
            <template v-else>
              <strong>{{ auth.profile?.tenant_name }}</strong>
              <el-tag size="small" :type="tenantTypeMeta.tag" style="margin-left: 6px">
                {{ tenantTypeMeta.label }}
              </el-tag>
            </template>
          </div>

          <el-divider v-if="!isMobile" direction="vertical" />

          <div v-if="!isMobile" class="context-chip">
            <span class="chip-label">所属组织</span>
            <span>{{ auth.primaryOrgName }}</span>
          </div>
        </div>

        <div class="topbar-right">
          <el-badge :value="pendingNoticeCount" :hidden="pendingNoticeCount === 0" type="danger">
            <el-button circle size="small" @click="openNotifications" title="通知中心">
              <el-icon><Bell /></el-icon>
            </el-button>
          </el-badge>

          <el-dropdown trigger="click" @command="handleUserCommand">
            <div class="user-trigger">
              <el-avatar :size="30" class="user-avatar">
                {{ (auth.profile?.display_name || 'U').slice(0, 1).toUpperCase() }}
              </el-avatar>
              <div class="user-meta">
                <div class="user-name">{{ auth.profile?.display_name }}</div>
                <div class="user-role">{{ (auth.profile?.roles || []).join(' / ') || '无角色' }}</div>
              </div>
              <el-icon><ArrowDown /></el-icon>
            </div>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="profile">个人信息与权限</el-dropdown-item>
                <el-dropdown-item command="settings">修改密码与会话管理</el-dropdown-item>
                <el-dropdown-item divided command="logout">安全退出</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </el-header>

      <div v-if="auth.isSupervisory" class="supervisory-banner">
        <div>
          <strong>集团总部只读监管视角</strong>：您当前正以集团总部授权身份监管子公司
          <code>{{ auth.profile?.tenant_code }}</code>（仅限只读巡检与审计，严禁越权篡改子公司业务或审批）。
        </div>
        <el-button size="small" type="warning" plain :loading="switching" @click="returnToGroupHQ">
          返回集团总部
        </el-button>
      </div>

      <el-main class="admin-content">
        <router-view v-if="auth.isAuthenticated && auth.profile" :key="auth.profile.tenant_id" />
      </el-main>
    </el-container>

    <!-- 通知中心抽屉（100% 来自真实待审批人员变更 + 登录风险告警） -->
    <el-drawer v-model="noticeDrawer" title="安全与审批通知中心" size="420px">
      <div v-loading="loadingNotices">
        <h4 style="margin: 0 0 10px">待审批人员变更（{{ pendingChanges.length }}）</h4>
        <el-empty v-if="pendingChanges.length === 0" description="暂无待审批变更单" :image-size="60" />
        <div v-for="p in pendingChanges" :key="p.id" class="notice-item" @click="goToPersonnelChanges">
          <div class="notice-head">
            <strong>{{ p.target_user_name }}</strong>
            <el-tag size="small" :type="CHANGE_TYPE_LABELS[p.change_type]?.tag || 'info'">
              {{ CHANGE_TYPE_LABELS[p.change_type]?.label || p.change_type }}
            </el-tag>
          </div>
          <div class="notice-desc">{{ p.source_tenant_code }} → {{ p.target_tenant_code }} · {{ p.reason }}</div>
        </div>

        <el-divider />
        <h4 style="margin: 0 0 10px">最近异常登录事件（{{ recentAlerts.length }}）</h4>
        <el-empty v-if="recentAlerts.length === 0" description="近期无异常登录记录" :image-size="60" />
        <div v-for="lg in recentAlerts" :key="lg.id" class="notice-item">
          <div class="notice-head">
            <span>{{ lg.login_identifier }}</span>
            <el-tag size="small" type="danger">{{ LOGIN_EVENT_LABELS[lg.event_type]?.label || lg.event_type }}</el-tag>
          </div>
          <div class="notice-desc">{{ formatDateTime(lg.created_at) }} · IP: {{ lg.client_ip || '—' }}</div>
        </div>
      </div>
    </el-drawer>

    <!-- 个人信息对话框 -->
    <el-dialog v-model="profileDialog" title="当前登录身份与生效权限" width="580px">
      <el-descriptions :column="2" border size="small">
        <el-descriptions-item label="姓名">{{ auth.profile?.display_name }}</el-descriptions-item>
        <el-descriptions-item label="邮箱">{{ auth.profile?.email }}</el-descriptions-item>
        <el-descriptions-item label="当前租户">{{ auth.profile?.tenant_name }} ({{ auth.profile?.tenant_code }})</el-descriptions-item>
        <el-descriptions-item label="租户层级">{{ tenantTypeMeta.label }}</el-descriptions-item>
        <el-descriptions-item label="主属组织">{{ auth.primaryOrgName }}</el-descriptions-item>
        <el-descriptions-item label="已开通应用">{{ (auth.profile?.enabled_apps || []).join(', ') }}</el-descriptions-item>
        <el-descriptions-item label="当前角色" :span="2">
          <el-tag v-for="r in auth.profile?.roles || []" :key="r" size="small" style="margin-right: 6px">
            {{ r }}
          </el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="生效权限码" :span="2">
          <div style="max-height: 180px; overflow-y: auto; display: flex; flex-wrap: wrap; gap: 6px">
            <el-tag v-for="p in auth.profile?.permissions || []" :key="p" size="small" type="info">{{ p }}</el-tag>
          </div>
        </el-descriptions-item>
      </el-descriptions>
    </el-dialog>
  </el-container>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { extractErrorMessage } from '@/api/client'
import { listLoginLogsApi, listPersonnelChangesApi } from '@/api/iam'
import type { LoginLogSummary, PersonnelChangeSummary } from '@/types/iam'
import { CHANGE_TYPE_LABELS, formatDateTime, LOGIN_EVENT_LABELS, TENANT_TYPE_LABELS } from '@/utils/format'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const switching = ref(false)
const noticeDrawer = ref(false)
const profileDialog = ref(false)
const loadingNotices = ref(false)
const pendingChanges = ref<PersonnelChangeSummary[]>([])
const recentAlerts = ref<LoginLogSummary[]>([])
const isMobile = ref(typeof window !== 'undefined' ? window.innerWidth <= 768 : false)
const mobileNavOpen = ref(false)

function updateViewportMode() {
  if (typeof window === 'undefined') return
  isMobile.value = window.innerWidth <= 768
  if (!isMobile.value) {
    mobileNavOpen.value = false
  }
}

interface MenuItem {
  path: string
  label: string
  icon: string
  anyPerms?: string[]
}

const ALL_MENUS: MenuItem[] = [
  { path: '/dashboard', label: '集团运营总览', icon: 'Odometer' },
  { path: '/organizations', label: '组织架构', icon: 'Share', anyPerms: ['iam:org:read'] },
  {
    path: '/subsidiaries',
    label: '子公司管理',
    icon: 'OfficeBuilding',
    anyPerms: ['iam:group:switch_subsidiary', 'iam:platform:manage_tenants'],
  },
  { path: '/users', label: '用户管理', icon: 'User', anyPerms: ['iam:user:read'] },
  { path: '/roles', label: '角色管理', icon: 'UserFilled', anyPerms: ['iam:role:read'] },
  { path: '/permissions', label: '权限管理', icon: 'Key', anyPerms: ['iam:role:read'] },
  { path: '/personnel-changes', label: '人员变更审批', icon: 'Stamp', anyPerms: ['iam:personnel_change:read'] },
  { path: '/login-audit', label: '登录审计', icon: 'DocumentChecked', anyPerms: ['iam:login_log:read'] },
  { path: '/security-audit', label: '安全审计', icon: 'Lock', anyPerms: ['iam:audit_log:read'] },
  { path: '/settings', label: '系统配置', icon: 'Setting' },
]

const visibleMenus = computed(() =>
  ALL_MENUS.filter((m) => !m.anyPerms || auth.hasAnyPermission(m.anyPerms))
)

const switchableTenants = computed(() => auth.switchableTenants)

const tenantTypeMeta = computed(() => {
  const t = auth.profile?.tenant_type || 'SUBSIDIARY'
  return TENANT_TYPE_LABELS[t] || { label: t, tag: 'info' as const }
})

const pendingNoticeCount = computed(() => pendingChanges.value.length)

async function loadNoticeSummary() {
  if (!auth.isAuthenticated) return
  loadingNotices.value = true
  try {
    if (auth.hasPermission('iam:personnel_change:read')) {
      pendingChanges.value = await listPersonnelChangesApi('PENDING')
    } else {
      pendingChanges.value = []
    }
    if (auth.hasPermission('iam:login_log:read')) {
      const res = await listLoginLogsApi({ event_type: 'LOGIN_FAILED', page: 1, page_size: 5 })
      recentAlerts.value = res.items
    } else {
      recentAlerts.value = []
    }
  } catch {
    // Non-blocking notice loader
  } finally {
    loadingNotices.value = false
  }
}

function openNotifications() {
  noticeDrawer.value = true
  loadNoticeSummary()
}

function goToPersonnelChanges() {
  noticeDrawer.value = false
  router.push('/personnel-changes')
}

async function handleSwitchTenant(targetCode: string) {
  if (!targetCode || targetCode === auth.profile?.tenant_code) return
  switching.value = true
  try {
    await auth.switchTenant(targetCode)
    ElMessage.success(`已无感切换至租户「${auth.profile?.tenant_name}」`)
    await loadNoticeSummary()
    if (route.path !== '/dashboard') {
      const anyPerms = route.meta.anyPerms as string[] | undefined
      if (anyPerms && !auth.hasAnyPermission(anyPerms)) {
        router.push('/dashboard')
      }
    }
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '租户切换被安全策略拒绝'))
  } finally {
    switching.value = false
  }
}

async function returnToGroupHQ() {
  const hq = switchableTenants.value.find((t) => t.tenant_type === 'GROUP_HQ')
  if (hq) {
    await handleSwitchTenant(hq.tenant_code)
  }
}

async function handleUserCommand(cmd: string) {
  if (cmd === 'profile') {
    profileDialog.value = true
  } else if (cmd === 'settings') {
    router.push('/settings')
  } else if (cmd === 'logout') {
    try {
      await ElMessageBox.confirm('确定安全退出当前会话？退出后当前 Access Token 将经由 Redis 立即吊销。', '安全退出', {
        type: 'warning',
      })
    } catch {
      return
    }
    await auth.logout()
    await router.replace('/login')
  }
}

onMounted(() => {
  updateViewportMode()
  if (typeof window !== 'undefined') {
    window.addEventListener('resize', updateViewportMode)
  }
  loadNoticeSummary()
})

onBeforeUnmount(() => {
  if (typeof window !== 'undefined') {
    window.removeEventListener('resize', updateViewportMode)
  }
})
</script>

<style scoped>
.admin-shell {
  height: 100vh;
  overflow: hidden;
}

.admin-sidebar {
  background: var(--eaop-sidebar-bg);
  color: #fff;
  display: flex;
  flex-direction: column;
  border-right: 1px solid #1e293b;
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 16px;
  border-bottom: 1px solid #1e293b;
}

.brand-logo {
  width: 34px;
  height: 34px;
  border-radius: 8px;
  background: linear-gradient(135deg, #2563eb, #1d4ed8);
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: 700;
  font-size: 14px;
  letter-spacing: 0.5px;
}

.brand-title {
  font-size: 15px;
  font-weight: 600;
  color: #f8fafc;
}

.brand-sub {
  font-size: 11px;
  color: #94a3b8;
  margin-top: 2px;
}

.sidebar-menu {
  flex: 1;
  border-right: none;
  overflow-y: auto;
  padding: 8px 0;
}

.sidebar-menu :deep(.el-menu-item) {
  height: 44px;
  line-height: 44px;
  margin: 2px 10px;
  border-radius: 6px;
}

.sidebar-menu :deep(.el-menu-item.is-active) {
  background: var(--eaop-sidebar-active) !important;
  font-weight: 500;
}

.sidebar-footer {
  padding: 12px 14px;
  border-top: 1px solid #1e293b;
  background: #0b1220;
}

.tenant-pill {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}

.tenant-pill-name {
  font-size: 12px;
  color: #e2e8f0;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.tenant-pill-code {
  margin-top: 4px;
  font-size: 11px;
  color: #64748b;
}

.admin-main-wrap {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.admin-topbar {
  background: #fff;
  border-bottom: 1px solid var(--eaop-border);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 20px;
}

.topbar-left,
.topbar-right {
  display: flex;
  align-items: center;
  gap: 14px;
}

.context-chip {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
}

.chip-label {
  color: var(--eaop-text-muted);
  font-size: 12px;
}

.user-trigger {
  display: flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
  padding: 4px 8px;
  border-radius: 6px;
}

.user-trigger:hover {
  background: #f1f5f9;
}

.user-avatar {
  background: #1d4ed8;
  color: #fff;
  font-weight: 600;
}

.user-meta {
  line-height: 1.25;
}

.user-name {
  font-size: 13px;
  font-weight: 600;
  color: #0f172a;
}

.user-role {
  font-size: 11px;
  color: var(--eaop-text-muted);
}

.supervisory-banner {
  background: #fff7ed;
  border-bottom: 1px solid #fed7aa;
  color: #9a3412;
  padding: 8px 20px;
  font-size: 13px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.admin-content {
  flex: 1;
  overflow-y: auto;
  padding: 20px;
}

.notice-item {
  padding: 10px 12px;
  border: 1px solid var(--eaop-border);
  border-radius: 6px;
  margin-bottom: 8px;
  cursor: pointer;
}

.notice-item:hover {
  background: #f8fafc;
}

.notice-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 4px;
}

.notice-desc {
  font-size: 12px;
  color: var(--eaop-text-muted);
}

.mobile-sidebar-inner {
  height: 100%;
}

:deep(.mobile-nav-drawer .el-drawer__body) {
  padding: 0;
  background: var(--eaop-sidebar-bg);
}

@media (max-width: 768px) {
  .admin-topbar {
    padding: 0 12px;
  }

  .topbar-left,
  .topbar-right {
    gap: 8px;
  }

  .chip-label,
  .user-meta {
    display: none;
  }

  .admin-content {
    padding: 12px;
  }
}
</style>
