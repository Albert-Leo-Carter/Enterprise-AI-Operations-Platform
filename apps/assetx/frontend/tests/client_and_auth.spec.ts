import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import axios, { type AxiosAdapter, type InternalAxiosRequestConfig } from 'axios'
import {
  assetxHttpClient,
  clearTokens,
  resetInflightRefreshForTest,
  saveTokens,
} from '@/api/client'
import { deriveAssetXPermissions, useAuthStore } from '@/stores/auth'
import type { IAMUserProfile } from '@/types/iam'

function makeProfile(overrides: Partial<IAMUserProfile> = {}): IAMUserProfile {
  return {
    user_id: '00000000-0000-0000-0000-000000000001',
    tenant_id: '00000000-0000-0000-0000-000000000010',
    tenant_code: 'SUB-ASSET-01',
    tenant_name: 'Asset Subsidiary 01',
    tenant_type: 'SUBSIDIARY',
    is_hq_supervisory_session: false,
    email: 'ops@assetx.local',
    display_name: 'Asset Ops',
    identity_type: 'HUMAN',
    must_change_password: false,
    orgs: [],
    roles: ['ASSETX_ADMIN'],
    permissions: [],
    enabled_apps: ['eaop_assetx'],
    available_tenants: [],
    ...overrides,
  }
}

describe('AssetX HTTP client & IAM auth store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    clearTokens()
    resetInflightRefreshForTest()
    vi.restoreAllMocks()
  })

  it('automatically injects Idempotency-Key on write requests and omits it on GET', async () => {
    saveTokens('tok-valid', 'ref-valid')
    const captured: InternalAxiosRequestConfig[] = []
    const origAdapter = assetxHttpClient.defaults.adapter
    assetxHttpClient.defaults.adapter = (async (config) => {
      captured.push(config)
      return { data: { code: 'OK', data: [], trace_id: 't1' }, status: 200, statusText: 'OK', headers: {}, config }
    }) as AxiosAdapter

    try {
      await assetxHttpClient.get('/api/v1/assetx/assets')
      await assetxHttpClient.post('/api/v1/assetx/assets', { asset_code: 'AST-1' })

      expect(captured).toHaveLength(2)
      expect(captured[0].headers['Idempotency-Key']).toBeUndefined()
      expect(String(captured[1].headers['Idempotency-Key'])).toMatch(/^assetx-/)
      expect(captured[1].headers['X-EAOP-App-Id']).toBe('eaop_assetx')
    } finally {
      assetxHttpClient.defaults.adapter = origAdapter
    }
  })

  it('coalesces concurrent 401 responses into a single-flight Refresh Token request', async () => {
    saveTokens('expired-access', 'valid-refresh')
    let refreshCount = 0

    const postSpy = vi.spyOn(axios, 'post').mockImplementation(async (url) => {
      if (String(url).includes('/api/v1/auth/refresh')) {
        refreshCount += 1
        await new Promise((r) => setTimeout(r, 25))
        return {
          data: {
            code: 'OK',
            trace_id: 'ref-1',
            data: {
              access_token: 'fresh-access-token',
              refresh_token: 'fresh-refresh-token',
              token_type: 'bearer',
              expires_in: 900,
              refresh_expires_in: 86400,
              session_id: 'sess-1',
              profile: makeProfile(),
            },
          },
        }
      }
      throw new Error(`Unexpected post to ${url}`)
    })

    const origAdapter = assetxHttpClient.defaults.adapter
    assetxHttpClient.defaults.adapter = (async (config) => {
      const authHeader = String(config.headers.Authorization || '')
      if (authHeader.includes('expired-access')) {
        const err = new axios.AxiosError('Unauthorized', '401', config, undefined, {
          status: 401,
          statusText: 'Unauthorized',
          headers: {},
          config,
          data: { code: 'ASSETX_UNAUTHORIZED', message: 'Expired token' },
        })
        throw err
      }
      return {
        data: { code: 'OK', data: { ok: true }, trace_id: 't2' },
        status: 200,
        statusText: 'OK',
        headers: {},
        config,
      }
    }) as AxiosAdapter

    try {
      const [r1, r2, r3] = await Promise.all([
        assetxHttpClient.get('/api/v1/assetx/assets'),
        assetxHttpClient.get('/api/v1/assetx/transfers'),
        assetxHttpClient.get('/api/v1/assetx/disposals'),
      ])
      expect(refreshCount).toBe(1)
      expect(r1.status).toBe(200)
      expect(r2.status).toBe(200)
      expect(r3.status).toBe(200)
    } finally {
      assetxHttpClient.defaults.adapter = origAdapter
      postSpy.mockRestore()
    }
  })

  it('enforces GROUP_HQ_SUPERVISORY_VIEW as strictly read-only', () => {
    const auth = useAuthStore()
    auth.applyTokenPair({
      access_token: 'hq-tok',
      refresh_token: 'hq-ref',
      token_type: 'bearer',
      expires_in: 900,
      refresh_expires_in: 86400,
      session_id: 'sess-hq',
      profile: makeProfile({
        tenant_code: 'GROUP-HQ',
        tenant_type: 'GROUP_HQ',
        is_hq_supervisory_session: true,
        roles: ['GROUP_HQ_SUPERVISORY_VIEW', 'ASSETX_ADMIN'],
      }),
    })

    expect(auth.isSupervisory).toBe(true)
    expect(auth.hasPermission('assetx:asset:read')).toBe(true)
    expect(auth.hasPermission('assetx:depreciation:read')).toBe(true)
    expect(auth.canWrite('assetx:asset:manage')).toBe(false)
    expect(auth.canWrite('assetx:depreciation:run')).toBe(false)
    expect(auth.canWrite('assetx:transfer:approve')).toBe(false)
    expect(auth.canWrite('assetx:disposal:manage')).toBe(false)
  })

  it('derives least-privilege permissions for ASSETX_APPROVER vs ASSETX_OPERATOR', () => {
    const approverPerms = deriveAssetXPermissions(makeProfile({ roles: ['ASSETX_APPROVER'] }))
    expect(approverPerms.has('assetx:transfer:approve')).toBe(true)
    expect(approverPerms.has('assetx:disposal:approve')).toBe(true)
    expect(approverPerms.has('assetx:depreciation:run')).toBe(false)

    const operatorPerms = deriveAssetXPermissions(makeProfile({ roles: ['ASSETX_OPERATOR'] }))
    expect(operatorPerms.has('assetx:depreciation:run')).toBe(true)
    expect(operatorPerms.has('assetx:inventory:manage')).toBe(true)
    expect(operatorPerms.has('assetx:transfer:approve')).toBe(false)
  })
})
