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

export const useAuthStore = defineStore('eaop-console-auth', () => {
  const accessToken = ref<string | null>(getStoredAccessToken())
  const profile = ref<IAMUserProfile | null>(null)
  const hydrated = ref(false)

  const isAuthenticated = computed(() => Boolean(accessToken.value))
  const permissionSet = computed(() => new Set(profile.value?.permissions ?? []))
  const isPlatform = computed(() => profile.value?.tenant_type === 'PLATFORM')
  const isGroupHQ = computed(() => profile.value?.tenant_type === 'GROUP_HQ')
  const isSubsidiary = computed(() => profile.value?.tenant_type === 'SUBSIDIARY')
  const isSupervisory = computed(() => Boolean(profile.value?.is_hq_supervisory_session))

  const switchableTenants = computed(() =>
    (profile.value?.available_tenants ?? []).filter((t) => t.can_switch)
  )
  const canSwitchTenant = computed(() => switchableTenants.value.length > 1)

  const primaryOrgName = computed(() => {
    const orgs = profile.value?.orgs ?? []
    const primary = orgs.find((o) => o.is_primary) || orgs[0]
    return primary ? primary.org_name : isSupervisory.value ? '集团总部监管视角' : '未分配主部门'
  })

  function hasPermission(perm: string): boolean {
    return permissionSet.value.has(perm)
  }

  function hasAnyPermission(perms: string[]): boolean {
    return perms.some((p) => permissionSet.value.has(p))
  }

  function hasAppEnabled(appCode: string): boolean {
    return (profile.value?.enabled_apps ?? []).includes(appCode)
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
  }

  async function logout(): Promise<void> {
    try {
      if (accessToken.value) {
        await logoutApi()
      }
    } catch {
      // Ignore already-expired tokens on logout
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
    isAuthenticated,
    isPlatform,
    isGroupHQ,
    isSubsidiary,
    isSupervisory,
    switchableTenants,
    canSwitchTenant,
    primaryOrgName,
    hasPermission,
    hasAnyPermission,
    hasAppEnabled,
    applyTokenPair,
    clearSession,
    login,
    hydrate,
    switchTenant,
    logout,
  }
})
