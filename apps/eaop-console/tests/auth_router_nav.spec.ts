import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useAuthStore } from '@/stores/auth'
import { CONSOLE_NAV_ITEMS, useConsoleNavigation } from '@/composables/useNavigation'
import { createConsoleRouter } from '@/router'
import * as iamApi from '@/api/iam'
import type { IAMUserProfile, TokenPairResponse } from '@/types/iam'

function makeProfile(overrides: Partial<IAMUserProfile> = {}): IAMUserProfile {
  return {
    user_id: 'u-100',
    tenant_id: 't-hq',
    tenant_code: 'group_hq',
    tenant_name: 'EAOP 集团总部',
    tenant_type: 'GROUP_HQ',
    is_hq_supervisory_session: false,
    email: 'hq@eaop.internal',
    display_name: 'Group HQ Admin',
    identity_type: 'HUMAN',
    must_change_password: false,
    orgs: [
      {
        org_unit_id: 'org-1',
        org_code: 'HQ',
        org_name: '集团总部办公室',
        org_path: '/HQ',
        is_primary: true,
      },
    ],
    roles: ['GROUP_ADMIN'],
    permissions: [
      'iam:org:read',
      'iam:user:read',
      'iam:role:read',
      'iam:group:switch_subsidiary',
      'reconcilex:datasource:read',
    ],
    enabled_apps: ['eaop_iam', 'reconcilex'],
    available_tenants: [
      {
        tenant_id: 't-hq',
        tenant_code: 'group_hq',
        tenant_name: 'EAOP 集团总部',
        tenant_type: 'GROUP_HQ',
        status: 'ACTIVE',
        can_switch: true,
      },
      {
        tenant_id: 't-sub',
        tenant_code: 'prod_v11',
        tenant_name: '业务子公司',
        tenant_type: 'SUBSIDIARY',
        status: 'ACTIVE',
        can_switch: true,
      },
    ],
    ...overrides,
  }
}

describe('IAM Auth Store, Dynamic 12-Module Menu & Route Permission Guards', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
    vi.restoreAllMocks()
  })

  it('defines all 12 mandatory primary navigation modules', () => {
    expect(CONSOLE_NAV_ITEMS).toHaveLength(12)
    expect(CONSOLE_NAV_ITEMS.map((i) => i.label)).toEqual([
      '集团运营总览',
      '业务系统中心',
      'AI 智能平台',
      'Agent 工作空间',
      '多 Agent 编排',
      '企业知识库',
      '数据资产中心',
      '工作流中心',
      '任务运行中心',
      '运营分析中心',
      '统一通知中心',
      '集团管理中心',
    ])
  })

  it('logs in via IAM, populates tenant/org context, and cleans session on logout', async () => {
    const mockPair: TokenPairResponse = {
      access_token: 'rs256-jwt-token',
      refresh_token: 'opaque-refresh',
      token_type: 'bearer',
      expires_in: 900,
      refresh_expires_in: 604800,
      session_id: 'sid-1',
      profile: makeProfile(),
    }
    vi.spyOn(iamApi, 'loginApi').mockResolvedValue(mockPair)
    const logoutSpy = vi.spyOn(iamApi, 'logoutApi').mockResolvedValue()

    const auth = useAuthStore()
    await auth.login('group_hq', 'hq@eaop.internal', 'TestPwd123!')

    expect(auth.isAuthenticated).toBe(true)
    expect(auth.isGroupHQ).toBe(true)
    expect(auth.canSwitchTenant).toBe(true)
    expect(auth.primaryOrgName).toBe('集团总部办公室')

    const { visibleNavItems } = useConsoleNavigation()
    expect(visibleNavItems.value).toHaveLength(12)

    await auth.logout()
    expect(logoutSpy).toHaveBeenCalledTimes(1)
    expect(auth.isAuthenticated).toBe(false)
    expect(auth.profile).toBeNull()
  })

  it('filters governance menu and blocks unauthorized /administration navigation', async () => {
    const auth = useAuthStore()
    auth.applyTokenPair({
      access_token: 'rs256-sub-viewer',
      refresh_token: 'ref-sub',
      token_type: 'bearer',
      expires_in: 900,
      refresh_expires_in: 604800,
      session_id: 'sid-sub',
      profile: makeProfile({
        tenant_id: 't-sub-only',
        tenant_code: 'sub_iso_test',
        tenant_type: 'SUBSIDIARY',
        roles: ['OPS_VIEWER'],
        permissions: ['reconcilex:exception:read'],
        available_tenants: [
          {
            tenant_id: 't-sub-only',
            tenant_code: 'sub_iso_test',
            tenant_name: '隔离子公司',
            tenant_type: 'SUBSIDIARY',
            status: 'ACTIVE',
            can_switch: false,
          },
        ],
      }),
    })

    expect(auth.canSwitchTenant).toBe(false)
    const { visibleNavItems } = useConsoleNavigation()
    expect(visibleNavItems.value.some((i) => i.path === '/administration')).toBe(false)

    const router = createConsoleRouter()
    await router.push('/administration')
    await router.isReady()
    expect(router.currentRoute.value.path).toBe('/dashboard')
  })

  it('redirects unauthenticated users to /login with redirect query', async () => {
    const router = createConsoleRouter()
    await router.push('/applications')
    await router.isReady()
    expect(router.currentRoute.value.path).toBe('/login')
    expect(router.currentRoute.value.query.redirect).toBe('/applications')
  })
})
