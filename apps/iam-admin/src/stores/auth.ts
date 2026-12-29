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

export const useAuthStore = defineStore('iam-auth', () => {
  const accessToken = ref<string | null>(getStoredAccessToken())
  const profile = ref<IAMUserProfile | null>(null)
  const hydrated = ref(false)

  const isAuthenticated = computed(() => Boolean(accessToken.value))
  const permissionSet = computed(() => new Set(profile.value?.permissions ?? []))
  const isPlatform = computed(() => profile.value?.tenant_type === 'PLATFORM')
  const isGroupHQ = computed(() => profile.value?.tenant_type === 'GROUP_HQ')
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

  function applyTokenPair(pair: TokenPairResponse) {
    accessToken.value = pair.access_token
    profile.value = pair.profile
    hydrated.value = true
    saveTokens(pair.access_token, pair.refresh_token)
  }

  function clearSession() {
    accessToken.value = null
    profile.value = null
    hydrated.value = false
    clearTokens()
  }

  async function login(tenant_code: string, identifier: string, password: string) {
    const pair = await loginApi({ tenant_code, identifier, password })
    applyTokenPair(pair)
  }

  async function hydrate() {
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

  async function refreshProfile() {
    if (!accessToken.value) return
    profile.value = await fetchMeApi()
  }

  async function switchTenant(targetTenantCode: string) {
    const pair = await switchTenantApi(targetTenantCode)
    applyTokenPair(pair)
  }

  async function logout() {
    try {
      if (accessToken.value) {
        await logoutApi()
      }
    } catch {
      // Ignore expired token errors during logout
    } finally {
      clearSession()
    }
  }

  registerAuthCallbacks({
    onExpired: () => {
      clearSession()
      if (window.location.pathname !== '/login') {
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
    isSupervisory,
    switchableTenants,
    canSwitchTenant,
    primaryOrgName,
    hasPermission,
    hasAnyPermission,
    applyTokenPair,
    login,
    hydrate,
    refreshProfile,
    switchTenant,
    logout,
    clearSession,
  }
})
