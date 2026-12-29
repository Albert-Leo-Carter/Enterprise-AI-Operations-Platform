<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { getRoleMeta } from '@/utils/formatters'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

const mobileNavOpen = ref(false)
watch(
  () => route.fullPath,
  () => {
    mobileNavOpen.value = false
  }
)

const currentGroup = computed(() => String(route.meta.group || '工作台'))
const currentTitle = computed(() => String(route.meta.title || 'ReconcileX'))
const primaryRole = computed(() => {
  const roles = auth.profile?.roles ?? []
  return roles.length > 0 ? getRoleMeta(roles[0]) : { label: '成员', tone: 'gray' as const }
})
const avatarInitial = computed(() => {
  const name = auth.profile?.full_name || auth.profile?.email || 'U'
  return name.trim().slice(0, 1).toUpperCase()
})

const showDataAccessGroup = computed(
  () => auth.hasPermission('datasource:read') || auth.hasPermission('import:read')
)
const showApprovalCenter = computed(
  () =>
    auth.hasPermission('approval:approve_l1') ||
    auth.hasPermission('approval:approve_l2') ||
    auth.hasPermission('audit_log:read')
)
const showGovernanceGroup = computed(
  () => auth.hasPermission('audit_log:read') || auth.hasPermission('tenant:manage_users')
)

async function onLogout() {
  await auth.logout()
  router.push('/login')
}
</script>

<template>
  <div class="layout">
    <div v-if="mobileNavOpen" class="sidebar-backdrop" @click="mobileNavOpen = false" />
    <aside class="sidebar" :class="{ 'mobile-open': mobileNavOpen }">
      <div class="brand">
        <div class="brand-logo">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4">
            <path d="M4 7h11M4 12h16M4 17h9" stroke-linecap="round" />
            <circle cx="18" cy="17" r="3" />
          </svg>
        </div>
        <div class="brand-text">
          <div class="brand-name">ReconcileX</div>
          <div class="brand-sub">企业级业财对账平台</div>
        </div>
        <button
          type="button"
          class="sidebar-close-btn"
          aria-label="关闭导航菜单"
          @click="mobileNavOpen = false"
        >
          ×
        </button>
      </div>

      <nav class="nav">
        <RouterLink to="/" class="nav-item" exact-active-class="active">
          <svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9">
            <rect x="3" y="3" width="7" height="7" rx="1.5" />
            <rect x="14" y="3" width="7" height="7" rx="1.5" />
            <rect x="3" y="14" width="7" height="7" rx="1.5" />
            <rect x="14" y="14" width="7" height="7" rx="1.5" />
          </svg>
          <span>工作台总览</span>
        </RouterLink>

        <div v-if="showDataAccessGroup" class="nav-group">数据接入与标准化</div>
        <RouterLink v-if="auth.hasPermission('datasource:read')" to="/data-sources" class="nav-item" active-class="active">
          <svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9">
            <ellipse cx="12" cy="5" rx="8" ry="3" />
            <path d="M4 5v14c0 1.66 3.58 3 8 3s8-1.34 8-3V5" />
            <path d="M4 12c0 1.66 3.58 3 8 3s8-1.34 8-3" />
          </svg>
          <span>数据源配置</span>
        </RouterLink>
        <RouterLink v-if="auth.hasPermission('datasource:read')" to="/mapping-templates" class="nav-item" active-class="active">
          <svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9">
            <path d="M4 7h6M4 17h6M14 7h6M14 17h6M10 7l4 10M10 17l4-10" stroke-linecap="round" />
          </svg>
          <span>字段映射与试跑</span>
        </RouterLink>
        <RouterLink v-if="auth.hasPermission('import:read')" to="/import-batches" class="nav-item" active-class="active">
          <svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9">
            <path d="M12 3v12m0-12l-4 4m4-4l4 4" stroke-linecap="round" stroke-linejoin="round" />
            <path d="M4 17v2a2 2 0 002 2h12a2 2 0 002-2v-2" stroke-linecap="round" />
          </svg>
          <span>账单导入与去重</span>
        </RouterLink>
        <RouterLink v-if="auth.hasPermission('datasource:read')" to="/connectors" class="nav-item" active-class="active">
          <svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9">
            <path d="M10 13a5 5 0 007.54.54l3-3a5 5 0 00-7.07-7.07l-1.72 1.71" stroke-linecap="round" />
            <path d="M14 11a5 5 0 00-7.54-.54l-3 3a5 5 0 007.07 7.07l1.71-1.71" stroke-linecap="round" />
          </svg>
          <span>自动化连接器</span>
        </RouterLink>

        <div class="nav-group">确定性对账引擎</div>
        <RouterLink to="/recon-rules" class="nav-item" active-class="active">
          <svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9">
            <path d="M4 6h16M4 12h16M4 18h16" stroke-linecap="round" />
            <circle cx="9" cy="6" r="2" fill="currentColor" />
            <circle cx="15" cy="12" r="2" fill="currentColor" />
            <circle cx="11" cy="18" r="2" fill="currentColor" />
          </svg>
          <span>对账规则配置</span>
        </RouterLink>
        <RouterLink to="/recon-jobs" class="nav-item" active-class="active">
          <svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9">
            <path d="M9 11l3 3L22 4" stroke-linecap="round" stroke-linejoin="round" />
            <path d="M21 12v7a2 2 0 01-2 2H5a2 2 0 01-2-2V5a2 2 0 012-2h11" stroke-linecap="round" />
          </svg>
          <span>对账任务与匹配</span>
        </RouterLink>
        <RouterLink to="/carryovers" class="nav-item" active-class="active">
          <svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9">
            <circle cx="12" cy="12" r="9" />
            <path d="M12 7v5l3 2" stroke-linecap="round" />
          </svg>
          <span>跨期挂账台账</span>
        </RouterLink>

        <div class="nav-group">异常闭环与风控</div>
        <RouterLink to="/exceptions" class="nav-item" active-class="active">
          <svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9">
            <path d="M12 9v4m0 4h.01" stroke-linecap="round" />
            <path d="M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z" />
          </svg>
          <span>异常与 AI 归因台</span>
        </RouterLink>
        <RouterLink
          v-if="showApprovalCenter"
          to="/approvals"
          class="nav-item"
          active-class="active"
        >
          <svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9">
            <path d="M12 2l7 4v6c0 5-3.5 8.5-7 10-3.5-1.5-7-5-7-10V6l7-4z" />
            <path d="M9 12l2 2 4-4" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
          <span>分级审批中心</span>
        </RouterLink>

        <div v-if="showGovernanceGroup" class="nav-group">安全治理与配置</div>
        <RouterLink v-if="auth.hasPermission('audit_log:read')" to="/audit-logs" class="nav-item" active-class="active">
          <svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9">
            <path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z" />
            <path d="M14 2v6h6M8 13h8M8 17h6" stroke-linecap="round" />
          </svg>
          <span>审计追溯日志</span>
        </RouterLink>
        <RouterLink v-if="auth.hasPermission('audit_log:read')" to="/cold-archives" class="nav-item" active-class="active">
          <svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9">
            <path d="M21 8v13H3V8M1 3h22v5H1z" stroke-linejoin="round" />
            <path d="M10 12h4" stroke-linecap="round" />
          </svg>
          <span>冷归档与系统观测</span>
        </RouterLink>
        <RouterLink v-if="auth.hasPermission('tenant:manage_users')" to="/users" class="nav-item" active-class="active">
          <svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9">
            <path d="M17 21v-2a4 4 0 00-4-4H5a4 4 0 00-4 4v2" />
            <circle cx="9" cy="7" r="4" />
            <path d="M23 21v-2a4 4 0 00-3-3.87M16 3.13a4 4 0 010 7.75" />
          </svg>
          <span>成员角色与策略</span>
        </RouterLink>
      </nav>

      <div class="sidebar-footer">
        <div class="tenant-card">
          <div class="tenant-head">
            <span class="tenant-dot" title="PostgreSQL RLS 行级隔离运行中" />
            <span class="tenant-name" :title="auth.profile?.tenant_name || ''">
              {{ auth.profile?.tenant_name || '未登录租户' }}
            </span>
          </div>
          <div class="tenant-meta" :title="auth.profile?.tenant_code || ''">
            编码: {{ auth.profile?.tenant_code || '-' }}
          </div>
        </div>
      </div>
    </aside>

    <div class="main-wrap">
      <header class="topbar">
        <div class="topbar-left">
          <button
            type="button"
            class="mobile-menu-btn"
            aria-label="展开导航菜单"
            @click="mobileNavOpen = !mobileNavOpen"
          >
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <path d="M4 6h16M4 12h16M4 18h16" stroke-linecap="round" />
            </svg>
          </button>
          <div class="breadcrumb">
            <span class="crumb-group">{{ currentGroup }}</span>
            <span class="crumb-sep">/</span>
            <span class="crumb-current">{{ currentTitle }}</span>
          </div>
        </div>

        <div class="topbar-right">
          <div class="user-chip">
            <span class="user-avatar">{{ avatarInitial }}</span>
            <div class="user-meta">
              <div class="user-name">{{ auth.profile?.full_name || '操作员' }}</div>
              <div class="user-role">{{ primaryRole.label }}</div>
            </div>
          </div>
          <button class="btn btn-outline btn-sm" @click="onLogout">退出登录</button>
        </div>
      </header>

      <main class="content">
        <slot />
      </main>
    </div>
  </div>
</template>

<style scoped>
.layout {
  display: flex;
  min-height: 100vh;
}

.sidebar {
  width: 244px;
  flex-shrink: 0;
  background: var(--bg-sidebar);
  color: #cbd5e1;
  display: flex;
  flex-direction: column;
  padding: 14px 12px 12px;
  position: sticky;
  top: 0;
  height: 100vh;
  overflow-y: auto;
}

.brand {
  display: flex;
  align-items: center;
  gap: 11px;
  padding: 2px 8px 12px;
  border-bottom: 1px solid rgba(148, 163, 184, 0.14);
}

.brand-logo {
  width: 34px;
  height: 34px;
  border-radius: 9px;
  background: linear-gradient(135deg, #2563eb, #0284c7);
  display: grid;
  place-items: center;
  color: #ffffff;
  flex-shrink: 0;
  box-shadow: 0 4px 12px rgba(37, 99, 235, 0.35);
}

.brand-text {
  min-width: 0;
}

.brand-name {
  font-weight: 700;
  font-size: 15.5px;
  color: #f8fafc;
  letter-spacing: -0.01em;
  line-height: 1.2;
}

.brand-sub {
  font-size: 11px;
  color: #94a3b8;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  margin-top: 2px;
}

.nav {
  margin-top: 8px;
  display: flex;
  flex-direction: column;
  gap: 1px;
  flex: 1;
}

.nav-group {
  margin: 10px 10px 3px;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: #64748b;
  text-transform: uppercase;
}

.nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 6.5px 10px;
  border-radius: 7px;
  color: #cbd5e1;
  text-decoration: none;
  font-size: 13px;
  font-weight: 500;
  white-space: nowrap;
  transition: background 0.14s ease, color 0.14s ease;
}

.nav-item:hover {
  background: var(--bg-sidebar-hover);
  color: #ffffff;
}

.nav-item.active {
  background: #1d4ed8;
  color: #ffffff;
  font-weight: 600;
  box-shadow: 0 2px 8px rgba(29, 78, 216, 0.35);
}

.nav-icon {
  width: 16px;
  height: 16px;
  flex-shrink: 0;
  opacity: 0.85;
}

.nav-item.active .nav-icon {
  opacity: 1;
}

.sidebar-footer {
  padding-top: 12px;
  margin-top: 12px;
  border-top: 1px solid rgba(148, 163, 184, 0.14);
}

.tenant-card {
  background: rgba(255, 255, 255, 0.05);
  border: 1px solid rgba(148, 163, 184, 0.12);
  border-radius: 8px;
  padding: 10px 11px;
}

.tenant-head {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
}

.tenant-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #10b981;
  flex-shrink: 0;
  box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.2);
}

.tenant-name {
  font-size: 12.5px;
  font-weight: 600;
  color: #f8fafc;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.tenant-meta {
  font-size: 11px;
  color: #94a3b8;
  margin-top: 4px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}

.main-wrap {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
  background: var(--bg-page);
}

.topbar {
  height: 56px;
  background: #ffffff;
  border-bottom: 1px solid var(--border-color);
  padding: 0 24px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  position: sticky;
  top: 0;
  z-index: 40;
}

.breadcrumb {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13.5px;
  min-width: 0;
}

.crumb-group {
  color: var(--text-muted);
  white-space: nowrap;
}

.crumb-sep {
  color: var(--border-strong);
}

.crumb-current {
  color: var(--text-main);
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.topbar-right {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-shrink: 0;
}

.user-chip {
  display: flex;
  align-items: center;
  gap: 9px;
  padding-right: 4px;
}

.user-avatar {
  width: 30px;
  height: 30px;
  border-radius: 50%;
  background: #dbeafe;
  color: #1d4ed8;
  font-size: 13px;
  font-weight: 700;
  display: grid;
  place-items: center;
  flex-shrink: 0;
}

.user-meta {
  line-height: 1.25;
}

.user-name {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-main);
}

.user-role {
  font-size: 11px;
  color: var(--text-muted);
}

.content {
  padding: 22px 26px 36px;
  max-width: 1440px;
  width: 100%;
  margin: 0 auto;
}

.topbar-left {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.mobile-menu-btn {
  display: none;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  border-radius: 7px;
  border: 1px solid var(--border-color);
  background: #ffffff;
  color: var(--text-main);
  cursor: pointer;
  flex-shrink: 0;
}

.sidebar-close-btn {
  display: none;
  margin-left: auto;
  width: 28px;
  height: 28px;
  border-radius: 6px;
  border: 1px solid rgba(148, 163, 184, 0.25);
  background: transparent;
  color: #e2e8f0;
  font-size: 18px;
  line-height: 1;
  cursor: pointer;
  flex-shrink: 0;
}

.sidebar-backdrop {
  display: none;
}

@media (max-width: 768px) {
  .sidebar {
    position: fixed;
    left: 0;
    top: 0;
    bottom: 0;
    z-index: 60;
    transform: translateX(-100%);
    transition: transform 0.2s ease;
    box-shadow: 0 12px 32px rgba(15, 23, 42, 0.35);
  }

  .sidebar.mobile-open {
    transform: translateX(0);
  }

  .sidebar-backdrop {
    display: block;
    position: fixed;
    inset: 0;
    z-index: 55;
    background: rgba(15, 23, 42, 0.45);
  }

  .mobile-menu-btn {
    display: inline-flex;
  }

  .sidebar-close-btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
  }

  .topbar {
    padding: 0 12px;
    gap: 10px;
  }

  .content {
    padding: 14px 12px 24px;
  }
}

@media (max-width: 480px) {
  .crumb-group,
  .crumb-sep,
  .user-meta {
    display: none;
  }

  .topbar-right {
    gap: 8px;
  }
}
</style>
