import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { bootstrapTenantApi, fetchMeApi, loginApi, logoutApi } from '@/api/auth'
import type { UserProfile } from '@/types/api'

export const useAuthStore = defineStore('auth', () => {
  const token = ref<string | null>(localStorage.getItem('reconcilex_token'))
  const profile = ref<UserProfile | null>(null)

  const isAuthenticated = computed(() => Boolean(token.value))
  const permissionSet = computed(() => new Set(profile.value?.permissions ?? []))

  function hasPermission(perm: string): boolean {
    return permissionSet.value.has(perm)
  }

  function setSession(accessToken: string, userProfile: UserProfile) {
    token.value = accessToken
    profile.value = userProfile
    localStorage.setItem('reconcilex_token', accessToken)
  }

  async function login(tenant_code: string, email: string, password: string) {
    const res = await loginApi({ tenant_code, email, password })
    setSession(res.access_token, res.profile)
  }

  async function bootstrapTenant(payload: {
    tenant_code: string
    tenant_name: string
    admin_email: string
    admin_name: string
    admin_password: string
  }) {
    const res = await bootstrapTenantApi(payload)
    setSession(res.access_token, res.profile)
  }

  async function hydrate() {
    if (!token.value) return
    try {
      profile.value = await fetchMeApi()
    } catch {
      clearSession()
    }
  }

  async function refreshProfile() {
    if (!token.value) return
    profile.value = await fetchMeApi()
  }

  function clearSession() {
    token.value = null
    profile.value = null
    localStorage.removeItem('reconcilex_token')
  }

  async function logout() {
    try {
      if (token.value) {
        await logoutApi()
      }
    } catch {
      // Ignore network/token errors when logging out
    } finally {
      clearSession()
    }
  }

  return {
    token,
    profile,
    isAuthenticated,
    hasPermission,
    login,
    bootstrapTenant,
    hydrate,
    refreshProfile,
    logout,
  }
})
