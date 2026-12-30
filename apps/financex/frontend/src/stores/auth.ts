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
  'finx:credit:read',
  'finx:rule:read',
  'finx:txn:read',
  'finx:alert:read',
  'finx:case:read',
  'finx:ai:read',
  'finx:hq_supervisory',
]

const ALL_FINX_PERMISSIONS = [
  'finx:credit:read',
  'finx:credit:manage',
  'finx:credit:approve',
  'finx:rule:read',
  'finx:rule:manage',
  'finx:txn:read',
  'finx:txn:evaluate',
  'finx:alert:read',
  'finx:alert:manage',
  'finx:case:read',
  'finx:case:manage',
  'finx:case:approve',
  'finx:ai:read',
  'finx:ai:analyze',
]

export function deriveFinxPermissions(profile: IAMUserProfile | null): Set<string> {
  if (!profile) return new Set()
  const roles = new Set(profile.roles ?? [])
  if (profile.is_hq_supervisory_session || roles.has('GROUP_HQ_SUPERVISORY_VIEW')) {
    return new Set(READ_ONLY_PERMISSIONS)
  }

  const perms = new Set(profile.permissions ?? [])
  const hasAny = (candidates: string[]) => candidates.some((r) => roles.has(r))

  if (hasAny(['PLATFORM_SUPER_ADMIN', 'GROUP_ADMIN', 'TENANT_ADMIN', 'FINX_ADMIN'])) {
    ALL_FINX_PERMISSIONS.forEach((p) => perms.add(p))
  } else if (hasAny(['PLATFORM_SECURITY_AUDITOR', 'GROUP_AUDITOR', 'AUDITOR', 'FINX_AUDITOR'])) {
    ;['finx:credit:read', 'finx:rule:read', 'finx:txn:read', 'finx:alert:read', 'finx:case:read', 'finx:ai:read'].forEach(
      (p) => perms.add(p)
    )
  } else {
    if (hasAny(['FINX_RISK_APPROVER', 'RISK_DIRECTOR', 'FINANCE_APPROVER', 'CREDIT_COMMITTEE'])) {
      ;[
        'finx:credit:read',
        'finx:credit:manage',
        'finx:credit:approve',
        'finx:rule:read',
        'finx:txn:read',
        'finx:alert:read',
        'finx:case:read',
        'finx:case:manage',
        'finx:case:approve',
        'finx:ai:read',
        'finx:ai:analyze',
      ].forEach((p) => perms.add(p))
    }
    if (hasAny(['FINX_RISK_OPERATOR', 'FINX_CREDIT_OFFICER', 'TENANT_OPERATOR', 'BUSINESS_OPERATOR'])) {
      ;[
        'finx:credit:read',
        'finx:credit:manage',
        'finx:rule:read',
        'finx:rule:manage',
        'finx:txn:read',
        'finx:txn:evaluate',
        'finx:alert:read',
        'finx:alert:manage',
        'finx:case:read',
        'finx:case:manage',
        'finx:ai:read',
        'finx:ai:analyze',
      ].forEach((p) => perms.add(p))
    }
    if (hasAny(['FINX_ANALYST', 'SYSTEM_AI_AGENT'])) {
      ;[
        'finx:credit:read',
        'finx:rule:read',
        'finx:txn:read',
        'finx:txn:evaluate',
        'finx:alert:read',
        'finx:case:read',
        'finx:ai:read',
        'finx:ai:analyze',
      ].forEach((p) => perms.add(p))
    }
  }
  return perms
}

export const useAuthStore = defineStore('finx-auth', () => {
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
  const permissionSet = computed(() => deriveFinxPermissions(profile.value))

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
