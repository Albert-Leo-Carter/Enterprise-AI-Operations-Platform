import { beforeEach, describe, expect, it, vi } from 'vitest'
import axios, { AxiosError, type AxiosAdapter, type InternalAxiosRequestConfig } from 'axios'
import {
  clearTokens,
  extractErrorMessage,
  getStoredAccessToken,
  getStoredRefreshToken,
  iamHttpClient,
  parseApiError,
  registerAuthCallbacks,
  resetInflightRefreshForTest,
  saveTokens,
} from '@/api/client'
import type { TokenPairResponse } from '@/types/iam'

function buildMockTokenPair(access: string, refresh: string): TokenPairResponse {
  return {
    access_token: access,
    refresh_token: refresh,
    token_type: 'bearer',
    expires_in: 900,
    refresh_expires_in: 604800,
    session_id: 'sid-new',
    profile: {
      user_id: 'u-1',
      tenant_id: 't-hq',
      tenant_code: 'group_hq',
      tenant_name: 'EAOP Group HQ',
      tenant_type: 'GROUP_HQ',
      is_hq_supervisory_session: false,
      email: 'hq_admin@eaop.internal',
      display_name: 'HQ Admin',
      identity_type: 'HUMAN',
      must_change_password: false,
      orgs: [],
      roles: ['GROUP_ADMIN'],
      permissions: ['iam:org:read'],
      enabled_apps: ['eaop_iam', 'reconcilex'],
      available_tenants: [],
    },
  }
}

describe('EAOP Console Unified API Client', () => {
  beforeEach(() => {
    localStorage.clear()
    resetInflightRefreshForTest()
    vi.restoreAllMocks()
  })

  it('stores and clears tokens safely without throwing', () => {
    saveTokens('acc-1', 'ref-1')
    expect(getStoredAccessToken()).toBe('acc-1')
    expect(getStoredRefreshToken()).toBe('ref-1')
    clearTokens()
    expect(getStoredAccessToken()).toBeNull()
    expect(getStoredRefreshToken()).toBeNull()
  })

  it('coalesces concurrent 401 responses into a single Refresh Token call (Single-Flight)', async () => {
    saveTokens('expired-access', 'valid-refresh-1')
    const refreshedSpy = vi.fn()
    registerAuthCallbacks({ onExpired: vi.fn(), onRefreshed: refreshedSpy })

    const refreshPostSpy = vi.spyOn(axios, 'post').mockResolvedValue({
      data: {
        code: 'OK',
        message: 'success',
        trace_id: 'tr-ref',
        data: buildMockTokenPair('fresh-access', 'fresh-refresh-2'),
      },
    })

    const adapter: AxiosAdapter = async (config: InternalAxiosRequestConfig) => {
      expect(config.headers['X-Trace-Id']).toBeTruthy()
      if (config.headers.Authorization === 'Bearer expired-access') {
        throw new AxiosError(
          'Unauthorized',
          'ERR_BAD_REQUEST',
          config,
          {},
          {
            status: 401,
            statusText: 'Unauthorized',
            headers: {},
            config,
            data: { code: 'UNAUTHORIZED', message: 'Token expired' },
          }
        )
      }
      return {
        status: 200,
        statusText: 'OK',
        headers: {},
        config,
        data: { code: 'OK', message: 'ok', data: { ok: true }, trace_id: 'tr-ok' },
      }
    }

    const originalAdapter = iamHttpClient.defaults.adapter
    iamHttpClient.defaults.adapter = adapter
    try {
      const results = await Promise.all([
        iamHttpClient.get('/api/v1/users'),
        iamHttpClient.get('/api/v1/orgs/tree'),
        iamHttpClient.get('/api/v1/audit/logs'),
      ])
      expect(results).toHaveLength(3)
      expect(refreshPostSpy).toHaveBeenCalledTimes(1)
      expect(refreshedSpy).toHaveBeenCalledTimes(1)
      expect(getStoredAccessToken()).toBe('fresh-access')
      expect(getStoredRefreshToken()).toBe('fresh-refresh-2')
    } finally {
      iamHttpClient.defaults.adapter = originalAdapter
    }
  })

  it('parses structured 403 forbidden and network errors clearly', () => {
    const err403 = new AxiosError(
      'Forbidden',
      'ERR_BAD_REQUEST',
      undefined,
      {},
      {
        status: 403,
        statusText: 'Forbidden',
        headers: {},
        config: {} as InternalAxiosRequestConfig,
        data: { code: 'FORBIDDEN', message: 'Cross-tenant access denied' },
      }
    )
    expect(parseApiError(err403)).toEqual({
      status: 403,
      code: 'FORBIDDEN',
      message: '[FORBIDDEN] Cross-tenant access denied',
    })

    const netErr = new AxiosError('Network Error', 'ERR_NETWORK')
    expect(extractErrorMessage(netErr)).toContain('服务暂不可达')
  })
})
