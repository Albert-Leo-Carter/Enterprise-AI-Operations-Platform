import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import {
  clearTokens,
  getStoredAccessToken,
  registerAuthCallbacks,
  saveTokens,
} from '@/api/client'
import { fetchMeApi, loginApi, logoutApi, switchTenantApi } from '@/api/iam'
import type { IAMUserProfile, TokenPairResponse } from '@/types/iam'

const READ_ONLY_PERMISSIONS = [
  'scx:supplier:read',
  'scx:po:read',
  'scx:receipt:read',
  'scx:inventory:read',
  'scx:alert:read',
  'scx:risk:read',
  'scx:hq_supervisory',
]

const ALL_SCX_PERMISSIONS = [
  'scx:supplier:read',
  'scx:supplier:manage',
  'scx:po:read',
  'scx:po:manage',
  'scx:po:approve',
  'scx:receipt:read',
  'scx:receipt:manage',
  'scx:inventory:read',
  'scx:inventory:manage',
  'scx:alert:read',
  'scx:alert:manage',
  'scx:risk:read',
  'scx:risk:analyze',
]

export function deriveScxPermissions(profile: IAMUserProfile | null): Set<string> {
  if (!profile) return new Set()
  const roles = new Set(profile.roles ?? [])
  if (profile.is_hq_supervisory_session || roles.has('GROUP_HQ_SUPERVISORY_VIEW')) {
    return new Set(READ_ONLY_PERMISSIONS)
  }

  const perms = new Set(profile.permissions ?? [])
  const hasAny = (candidates: string[]) => candidates.some((r) => roles.has(r))

  if (hasAny(['PLATFORM_SUPER_ADMIN', 'GROUP_ADMIN', 'TENANT_ADMIN', 'SCX_ADMIN'])) {
    ALL_SCX_PERMISSIONS.forEach((p) => perms.add(p))
  } else if (hasAny(['PLATFORM_SECURITY_AUDITOR', 'GROUP_AUDITOR', 'AUDITOR', 'SCX_AUDITOR'])) {
    ;['scx:supplier:read', 'scx:po:read', 'scx:receipt:read', 'scx:inventory:read', 'scx:alert:read', 'scx:risk:read'].forEach(
      (p) => perms.add(p)
    )
  } else {
    if (hasAny(['SCX_PROCUREMENT_MANAGER', 'PROCUREMENT_APPROVER', 'FINANCE_APPROVER'])) {
      ;[
        'scx:supplier:read',
        'scx:supplier:manage',
        'scx:po:read',
        'scx:po:manage',
        'scx:po:approve',
        'scx:receipt:read',
        'scx:risk:read',
        'scx:risk:analyze',
      ].forEach((p) => perms.add(p))
    }
    if (hasAny(['SCX_BUYER', 'SCX_OPERATOR', 'TENANT_OPERATOR', 'BUSINESS_OPERATOR'])) {
      ;[
        'scx:supplier:read',
        'scx:supplier:manage',
        'scx:po:read',
        'scx:po:manage',
        'scx:receipt:read',
        'scx:receipt:manage',
        'scx:inventory:read',
        'scx:inventory:manage',
        'scx:alert:read',
        'scx:alert:manage',
        'scx:risk:read',
        'scx:risk:analyze',
      ].forEach((p) => perms.add(p))
    }
    if (hasAny(['SCX_WAREHOUSE_OPERATOR', 'WAREHOUSE_MANAGER'])) {
      ;[
        'scx:supplier:read',
        'scx:po:read',
        'scx:receipt:read',
        'scx:receipt:manage',
        'scx:inventory:read',
        'scx:inventory:manage',
        'scx:alert:read',
        'scx:alert:manage',
      ].forEach((p) => perms.add(p))
    }
    if (hasAny(['SCX_ANALYST', 'SYSTEM_AI_AGENT'])) {
      ;[
        'scx:supplier:read',
        'scx:po:read',
        'scx:receipt:read',
        'scx:inventory:read',
        'scx:alert:read',
        'scx:risk:read',
        'scx:risk:analyze',
      ].forEach((p) => perms.add(p))
    }
  }
  return perms
}

export const useAuthStore = defineStore('scx-auth', () => {
  const accessToken = ref<string | null>(getStoredAccessToken())
  const profile = ref<IAMUserProfile | null>(null)
  const hydrated = ref(false)
  const tenantVersion = ref(0)

  const isAuthenticated = computed(() => Boolean(accessToken.value))
  const isSupervisory = computed(
    () =>
      Boolean(profile.value?.is_hq_supervisory_session) ||
      (profile.value?.roles ?? []).includes('GROUP_HQ_SUPERVISORY_VIEW')
  )
  const permissionSet = computed(() => deriveScxPermissions(profile.value))

  const switchableTenants = computed(() =>
    (profile.value?.available_tenants ?? []).filter((t) => t.can_switch)
  )
  const canSwitchTenant = computed(() => switchableTenants.value.length > 1)

  function hasPermission(perm: string): boolean {
    if (isSupervisory.value && !READ_ONLY_PERMISSIONS.includes(perm)) {
      return false
    }
    return permissionSet.value.has(perm)
  }

  function canWrite(perm: string): boolean {
    if (isSupervisory.value) return false
    return permissionSet.value.has(perm)
  }

  function applyTokenPair(pair: TokenPairResponse): void {
    accessToken.value = pair.access_token
    profile.value = pair.profile
    hydrated.value = true
    saveTokens(pair.access_token, pair.refresh_token)
  }

  function clearSession(): void {
    accessToken.value = null
    profile.value = null
    hydrated.value = false
    clearTokens()
  }

  async function login(tenant_code: string, identifier: string, password: string): Promise<void> {
    const pair = await loginApi({ tenant_code, identifier, password })
    applyTokenPair(pair)
    tenantVersion.value += 1
  }

  async function hydrate(): Promise<void> {
    if (!accessToken.value) {
      hydrated.value = true
      return
    }
    try {
      profile.value = await fetchMeApi()
    } catch {
      clearSession()
    } finally {
      hydrated.value = true
    }
  }

  async function switchTenant(targetTenantCode: string): Promise<void> {
    const pair = await switchTenantApi(targetTenantCode)
    applyTokenPair(pair)
    tenantVersion.value += 1
  }

  async function logout(): Promise<void> {
    try {
      if (accessToken.value) {
        await logoutApi()
      }
    } catch {
      // Ignore expired tokens during logout
    } finally {
      clearSession()
    }
  }

  registerAuthCallbacks({
    onExpired: () => {
      clearSession()
      if (typeof window !== 'undefined' && window.location.pathname !== '/login') {
        window.location.href = '/login'
      }
    },
    onRefreshed: (pair) => {
      applyTokenPair(pair)
    },
  })

  return {
    accessToken,
    profile,
    hydrated,
    tenantVersion,
    isAuthenticated,
    isSupervisory,
    permissionSet,
    switchableTenants,
    canSwitchTenant,
    hasPermission,
    canWrite,
    applyTokenPair,
    clearSession,
    login,
    hydrate,
    switchTenant,
    logout,
  }
})
