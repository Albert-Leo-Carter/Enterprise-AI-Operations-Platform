import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import axios, { AxiosError, type AxiosAdapter, type InternalAxiosRequestConfig } from 'axios'
import {
  clearTokens,
  finxHttpClient,
  resetInflightRefreshForTest,
  saveTokens,
} from '@/api/client'
import { deriveFinxPermissions, useAuthStore } from '@/stores/auth'
import type { IAMUserProfile } from '@/types/iam'

function makeProfile(overrides: Partial<IAMUserProfile> = {}): IAMUserProfile {
  return {
    user_id: '00000000-0000-0000-0000-000000000010',
    tenant_id: '00000000-0000-0000-0000-000000000001',
    tenant_code: 'SUB-SH-01',
    tenant_name: '上海子公司',
    tenant_type: 'SUBSIDIARY',
    is_hq_supervisory_session: false,
    email: 'risk@example.com',
    display_name: '风控专员',
    identity_type: 'LOCAL',
    must_change_password: false,
    orgs: [],
    roles: ['FINX_RISK_OPERATOR'],
    permissions: [],
    enabled_apps: ['eaop_financex'],
    available_tenants: [],
    ...overrides,
  }
}

describe('FinanceX HTTP client & IAM auth store', () => {
  const originalFinxAdapter = finxHttpClient.defaults.adapter

  beforeEach(() => {
    setActivePinia(createPinia())
    localStorage.clear()
    clearTokens()
    resetInflightRefreshForTest()
  })

  afterEach(() => {
    finxHttpClient.defaults.adapter = originalFinxAdapter
    vi.restoreAllMocks()
  })

  it('auto-injects Idempotency-Key and X-Trace-Id on write requests, but not Idempotency-Key on GET', async () => {
    saveTokens('access-1', 'refresh-1')
    const capturedHeaders: Array<Record<string, unknown>> = []

    const mockAdapter: AxiosAdapter = async (config: InternalAxiosRequestConfig) => {
      capturedHeaders.push({
        method: config.method,
        idempotencyKey: config.headers['Idempotency-Key'],
        traceId: config.headers['X-Trace-Id'],
        auth: config.headers.Authorization,
      })
      return {
        data: { code: 'OK', data: {}, trace_id: 't1' },
        status: 200,
        statusText: 'OK',
        headers: {},
        config,
      }
    }
    finxHttpClient.defaults.adapter = mockAdapter

    await finxHttpClient.get('/api/v1/finx/credit-limits')
    await finxHttpClient.post('/api/v1/finx/credit-limits', { customer_code: 'C1' })

    expect(capturedHeaders[0].idempotencyKey).toBeUndefined()
    expect(String(capturedHeaders[0].traceId)).toMatch(/^finx-/)
    expect(capturedHeaders[0].auth).toBe('Bearer access-1')

    expect(String(capturedHeaders[1].idempotencyKey)).toMatch(/^finx-/)
    expect(String(capturedHeaders[1].traceId)).toMatch(/^finx-/)
  })

  it('deduplicates concurrent 401 responses via single-flight refresh token rotation', async () => {
    saveTokens('expired-access', 'valid-refresh')

    const refreshPostSpy = vi.spyOn(axios, 'post').mockResolvedValueOnce({
      data: {
        code: 'OK',
        message: 'ok',
        trace_id: 'r1',
        data: {
          access_token: 'fresh-access-2',
          refresh_token: 'fresh-refresh-2',
          token_type: 'bearer',
          expires_in: 900,
          refresh_expires_in: 86400,
          session_id: 'sid-1',
          profile: makeProfile(),
        },
      },
    })

    const mockAdapter: AxiosAdapter = async (config: InternalAxiosRequestConfig) => {
      if (config.headers.Authorization === 'Bearer expired-access') {
        const err = new AxiosError('Unauthorized', 'ERR_BAD_REQUEST', config, null, {
          data: { code: 'UNAUTHORIZED', message: 'expired' },
          status: 401,
          statusText: 'Unauthorized',
          headers: {},
          config,
        })
        return Promise.reject(err)
      }
      return {
        data: { code: 'OK', data: { ok: true }, trace_id: 't2' },
        status: 200,
        statusText: 'OK',
        headers: {},
        config,
      }
    }
    finxHttpClient.defaults.adapter = mockAdapter

    const [r1, r2, r3] = await Promise.all([
      finxHttpClient.get('/api/v1/finx/credit-limits'),
      finxHttpClient.get('/api/v1/finx/risk-rules'),
      finxHttpClient.get('/api/v1/finx/cases'),
    ])

    expect(refreshPostSpy).toHaveBeenCalledTimes(1)
    expect(r1.status).toBe(200)
    expect(r2.status).toBe(200)
    expect(r3.status).toBe(200)
  })

  it('enforces strict read-only permissions for GROUP_HQ_SUPERVISORY_VIEW', () => {
    const hqProfile = makeProfile({
      tenant_type: 'GROUP_HQ',
      tenant_code: 'GROUP-HQ',
      is_hq_supervisory_session: true,
      roles: ['GROUP_HQ_SUPERVISORY_VIEW', 'FINX_ADMIN'],
    })

    const perms = deriveFinxPermissions(hqProfile)
    expect(perms.has('finx:credit:read')).toBe(true)
    expect(perms.has('finx:hq_supervisory')).toBe(true)
    expect(perms.has('finx:credit:manage')).toBe(false)
    expect(perms.has('finx:credit:approve')).toBe(false)
    expect(perms.has('finx:case:manage')).toBe(false)
    expect(perms.has('finx:ai:analyze')).toBe(false)

    const auth = useAuthStore()
    auth.profile = hqProfile
    expect(auth.isSupervisory).toBe(true)
    expect(auth.canWrite('finx:credit:manage')).toBe(false)
    expect(auth.canWrite('finx:rule:manage')).toBe(false)
    expect(auth.canWrite('finx:case:approve')).toBe(false)
    expect(auth.canWrite('finx:ai:analyze')).toBe(false)
  })

  it('derives least-privilege permissions for FINX_RISK_APPROVER vs FINX_AUDITOR', () => {
    const approverPerms = deriveFinxPermissions(makeProfile({ roles: ['FINX_RISK_APPROVER'] }))
    expect(approverPerms.has('finx:credit:approve')).toBe(true)
    expect(approverPerms.has('finx:case:approve')).toBe(true)
    expect(approverPerms.has('finx:rule:manage')).toBe(false)

    const auditorPerms = deriveFinxPermissions(makeProfile({ roles: ['FINX_AUDITOR'] }))
    expect(auditorPerms.has('finx:credit:read')).toBe(true)
    expect(auditorPerms.has('finx:credit:manage')).toBe(false)
    expect(auditorPerms.has('finx:ai:analyze')).toBe(false)
  })
})
