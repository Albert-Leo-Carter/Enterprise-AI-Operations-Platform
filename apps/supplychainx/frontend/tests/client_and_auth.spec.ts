import { beforeEach, describe, expect, it, vi } from 'vitest'
import axios from 'axios'
import { createPinia, setActivePinia } from 'pinia'
import {
  clearTokens,
  getStoredAccessToken,
  resetInflightRefreshForTest,
  saveTokens,
  scxHttpClient,
} from '@/api/client'
import { deriveScxPermissions, useAuthStore } from '@/stores/auth'
import type { IAMUserProfile } from '@/types/iam'

function makeProfile(overrides: Partial<IAMUserProfile> = {}): IAMUserProfile {
  return {
    user_id: '00000000-0000-0000-0000-000000000001',
    tenant_id: '00000000-0000-0000-0000-000000000010',
    tenant_code: 'SUB-SH-01',
    tenant_name: '上海子公司',
    tenant_type: 'SUBSIDIARY',
    is_hq_supervisory_session: false,
    email: 'buyer@eaop.local',
    display_name: '张采购',
    identity_type: 'HUMAN',
    must_change_password: false,
    orgs: [],
    roles: ['SCX_ADMIN'],
    permissions: [],
    enabled_apps: ['eaop_supplychainx'],
    available_tenants: [],
    ...overrides,
  }
}

describe('IAM Auth Store, HQ Read-Only Enforcement & Single-Flight 401 Refresh', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    localStorage.clear()
    clearTokens()
    resetInflightRefreshForTest()
    vi.restoreAllMocks()
  })

  it('derives read-only permissions and disables all writes in GROUP_HQ_SUPERVISORY_VIEW', () => {
    const auth = useAuthStore()
    auth.profile = makeProfile({
      tenant_type: 'GROUP_HQ',
      is_hq_supervisory_session: true,
      roles: ['GROUP_HQ_SUPERVISORY_VIEW', 'SCX_ADMIN'],
      permissions: ['scx:supplier:manage', 'scx:po:approve'],
    })

    expect(auth.isSupervisory).toBe(true)
    expect(auth.hasPermission('scx:supplier:read')).toBe(true)
    expect(auth.hasPermission('scx:po:read')).toBe(true)
    expect(auth.canWrite('scx:supplier:manage')).toBe(false)
    expect(auth.canWrite('scx:po:manage')).toBe(false)
    expect(auth.canWrite('scx:po:approve')).toBe(false)
    expect(auth.canWrite('scx:inventory:manage')).toBe(false)
    expect(auth.canWrite('scx:risk:analyze')).toBe(false)
  })

  it('grants full write permissions for SCX_ADMIN in subsidiary session', () => {
    const perms = deriveScxPermissions(makeProfile({ roles: ['SCX_ADMIN'] }))
    expect(perms.has('scx:supplier:manage')).toBe(true)
    expect(perms.has('scx:po:approve')).toBe(true)
    expect(perms.has('scx:inventory:manage')).toBe(true)
    expect(perms.has('scx:risk:analyze')).toBe(true)
  })

  it('automatically attaches Idempotency-Key on write requests', async () => {
    saveTokens('tok-valid', 'ref-valid')
    let capturedIdempKey: string | undefined

    const originalAdapter = scxHttpClient.defaults.adapter
    scxHttpClient.defaults.adapter = async (config) => {
      capturedIdempKey = config.headers?.['Idempotency-Key'] as string | undefined
      return {
        data: { code: 'OK', message: 'success', data: {}, trace_id: 't1' },
        status: 201,
        statusText: 'Created',
        headers: {},
        config,
      }
    }

    try {
      await scxHttpClient.post('/api/v1/scx/suppliers', { supplier_code: 'S1' })
      expect(capturedIdempKey).toBeTruthy()
      expect(capturedIdempKey?.startsWith('scx-')).toBe(true)
    } finally {
      scxHttpClient.defaults.adapter = originalAdapter
    }
  })

  it('coalesces concurrent 401 responses into a single refresh request (single-flight)', async () => {
    saveTokens('expired-access', 'valid-refresh')
    let refreshCalls = 0

    const postSpy = vi.spyOn(axios, 'post').mockImplementation(async () => {
      refreshCalls += 1
      await new Promise((r) => setTimeout(r, 20))
      return {
        data: {
          code: 'OK',
          message: 'success',
          trace_id: 't-ref',
          data: {
            access_token: 'fresh-access',
            refresh_token: 'fresh-refresh',
            token_type: 'Bearer',
            expires_in: 900,
            refresh_expires_in: 86400,
            session_id: 'sess-1',
            profile: makeProfile(),
          },
        },
      }
    })

    const originalAdapter = scxHttpClient.defaults.adapter
    scxHttpClient.defaults.adapter = async (config) => {
      const authHeader = String(config.headers?.Authorization || '')
      if (authHeader === 'Bearer expired-access') {
        const err = new axios.AxiosError('Unauthorized', '401', config, null, {
          status: 401,
          statusText: 'Unauthorized',
          headers: {},
          config,
          data: { code: 'SCX_UNAUTHORIZED', message: 'expired' },
        })
        throw err
      }
      return {
        data: { code: 'OK', message: 'success', data: { ok: true }, trace_id: 't-ok' },
        status: 200,
        statusText: 'OK',
        headers: {},
        config,
      }
    }

    try {
      const [r1, r2, r3] = await Promise.all([
        scxHttpClient.get('/api/v1/scx/suppliers'),
        scxHttpClient.get('/api/v1/scx/inventory'),
        scxHttpClient.get('/api/v1/scx/alerts'),
      ])
      expect(r1.status).toBe(200)
      expect(r2.status).toBe(200)
      expect(r3.status).toBe(200)
      expect(refreshCalls).toBe(1)
      expect(getStoredAccessToken()).toBe('fresh-access')
    } finally {
      scxHttpClient.defaults.adapter = originalAdapter
      postSpy.mockRestore()
    }
  })
})
