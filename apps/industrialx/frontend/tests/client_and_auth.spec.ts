import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import axios, { AxiosError, type AxiosAdapter, type InternalAxiosRequestConfig } from 'axios'
import {
  clearTokens,
  indxHttpClient,
  resetInflightRefreshForTest,
  saveTokens,
} from '@/api/client'
import { deriveIndxPermissions, useAuthStore } from '@/stores/auth'
import type { IAMUserProfile } from '@/types/iam'

function makeProfile(overrides: Partial<IAMUserProfile> = {}): IAMUserProfile {
  return {
    user_id: '00000000-0000-0000-0000-000000000010',
    tenant_id: '00000000-0000-0000-0000-000000000001',
    tenant_code: 'SUB-PLANT-01',
    tenant_name: '华东制造一厂',
    tenant_type: 'SUBSIDIARY',
    is_hq_supervisory_session: false,
    email: 'engineer@example.com',
    display_name: '设备工程师',
    identity_type: 'LOCAL',
    must_change_password: false,
    orgs: [],
    roles: ['INDX_MAINTENANCE_ENGINEER'],
    permissions: [],
    enabled_apps: ['eaop_industrialx'],
    available_tenants: [],
    ...overrides,
  }
}

describe('IndustrialX HTTP client & IAM auth store', () => {
  const originalAdapter = indxHttpClient.defaults.adapter

  beforeEach(() => {
    setActivePinia(createPinia())
    localStorage.clear()
    clearTokens()
    resetInflightRefreshForTest()
  })

  afterEach(() => {
    indxHttpClient.defaults.adapter = originalAdapter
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
    indxHttpClient.defaults.adapter = mockAdapter

    await indxHttpClient.get('/api/v1/indx/equipment')
    await indxHttpClient.post('/api/v1/indx/telemetry/ingest', { equipment_id: 'eq-1' })

    expect(capturedHeaders[0].idempotencyKey).toBeUndefined()
    expect(String(capturedHeaders[0].traceId)).toMatch(/^indx-/)
    expect(capturedHeaders[0].auth).toBe('Bearer access-1')

    expect(String(capturedHeaders[1].idempotencyKey)).toMatch(/^indx-/)
    expect(String(capturedHeaders[1].traceId)).toMatch(/^indx-/)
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
    indxHttpClient.defaults.adapter = mockAdapter

    const [r1, r2, r3] = await Promise.all([
      indxHttpClient.get('/api/v1/indx/equipment'),
      indxHttpClient.get('/api/v1/indx/alerts'),
      indxHttpClient.get('/api/v1/indx/work-orders'),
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
      roles: ['GROUP_HQ_SUPERVISORY_VIEW', 'INDX_ADMIN'],
    })

    const perms = deriveIndxPermissions(hqProfile)
    expect(perms.has('indx:equipment:read')).toBe(true)
    expect(perms.has('indx:hq_supervisory')).toBe(true)
    expect(perms.has('indx:equipment:manage')).toBe(false)
    expect(perms.has('indx:telemetry:ingest')).toBe(false)
    expect(perms.has('indx:workorder:approve')).toBe(false)
    expect(perms.has('indx:ai:diagnose')).toBe(false)

    const auth = useAuthStore()
    auth.profile = hqProfile
    expect(auth.isSupervisory).toBe(true)
    expect(auth.canWrite('indx:equipment:manage')).toBe(false)
    expect(auth.canWrite('indx:telemetry:ingest')).toBe(false)
    expect(auth.canWrite('indx:workorder:manage')).toBe(false)
    expect(auth.canWrite('indx:workorder:approve')).toBe(false)
    expect(auth.canWrite('indx:ai:diagnose')).toBe(false)
  })

  it('derives least-privilege permissions for INDX_MAINTENANCE_APPROVER vs INDX_AUDITOR', () => {
    const approverPerms = deriveIndxPermissions(makeProfile({ roles: ['INDX_MAINTENANCE_APPROVER'] }))
    expect(approverPerms.has('indx:workorder:approve')).toBe(true)
    expect(approverPerms.has('indx:equipment:manage')).toBe(true)
    expect(approverPerms.has('indx:telemetry:rule_manage')).toBe(false)

    const auditorPerms = deriveIndxPermissions(makeProfile({ roles: ['INDX_AUDITOR'] }))
    expect(auditorPerms.has('indx:equipment:read')).toBe(true)
    expect(auditorPerms.has('indx:equipment:manage')).toBe(false)
    expect(auditorPerms.has('indx:ai:diagnose')).toBe(false)
  })
})
