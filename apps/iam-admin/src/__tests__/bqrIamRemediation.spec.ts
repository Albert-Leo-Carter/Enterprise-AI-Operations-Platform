import { describe, expect, it, vi, beforeEach } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import type { IAMUserProfile, TokenPairResponse, UserSummary } from '@/types/iam'
import {
  buildRoleBindingsPayload,
  diffRoleBindings,
  toEditableRoleBindings,
} from '@/utils/roleBindings'

const mockListUsersApi = vi.fn()
const mockListRolesApi = vi.fn()
const mockListSubsidiariesApi = vi.fn()
const mockListPersonnelChangesApi = vi.fn()
const mockGetOrgTreeApi = vi.fn()
const mockListTenantsApi = vi.fn()
const mockListLoginLogsApi = vi.fn()
const mockListAuditLogsApi = vi.fn()
const mockFetchJwksApi = vi.fn()
const mockListOwnSessionsApi = vi.fn()
const mockGetCurrentTenantApi = vi.fn()
const mockListApplicationsApi = vi.fn()

vi.mock('@/api/iam', () => ({
  listUsersApi: (...args: unknown[]) => mockListUsersApi(...args),
  listRolesApi: (...args: unknown[]) => mockListRolesApi(...args),
  listSubsidiariesApi: (...args: unknown[]) => mockListSubsidiariesApi(...args),
  listPersonnelChangesApi: (...args: unknown[]) => mockListPersonnelChangesApi(...args),
  getOrgTreeApi: (...args: unknown[]) => mockGetOrgTreeApi(...args),
  listTenantsApi: (...args: unknown[]) => mockListTenantsApi(...args),
  listLoginLogsApi: (...args: unknown[]) => mockListLoginLogsApi(...args),
  listAuditLogsApi: (...args: unknown[]) => mockListAuditLogsApi(...args),
  fetchJwksApi: (...args: unknown[]) => mockFetchJwksApi(...args),
  listOwnSessionsApi: (...args: unknown[]) => mockListOwnSessionsApi(...args),
  getCurrentTenantApi: (...args: unknown[]) => mockGetCurrentTenantApi(...args),
  listApplicationsApi: (...args: unknown[]) => mockListApplicationsApi(...args),
  submitPersonnelChangeApi: vi.fn(),
  reviewPersonnelChangeApi: vi.fn(),
  updateCurrentTenantApi: vi.fn(),
  rotateSigningKeyApi: vi.fn(),
  createApplicationApi: vi.fn(),
  changeOwnPasswordApi: vi.fn(),
  logoutAllApi: vi.fn(),
  revokeOwnSessionApi: vi.fn(),
  fetchMeApi: vi.fn(),
  loginApi: vi.fn(),
  logoutApi: vi.fn(),
  switchTenantApi: vi.fn(),
}))

vi.mock('vue-router', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useRoute: () => ({ path: '/dashboard', meta: {} }),
}))

vi.mock('element-plus', () => ({
  ElMessage: {
    success: vi.fn(),
    warning: vi.fn(),
    error: vi.fn(),
  },
  ElMessageBox: {
    confirm: vi.fn(),
    prompt: vi.fn(),
  },
}))

import { useAuthStore } from '@/stores/auth'
import SystemSettingsView from '@/views/SystemSettingsView.vue'
import PersonnelChangesView from '@/views/PersonnelChangesView.vue'
import DashboardView from '@/views/DashboardView.vue'
import AdminLayout from '@/layouts/AdminLayout.vue'

function makeProfile(overrides: Partial<IAMUserProfile> = {}): IAMUserProfile {
  return {
    user_id: 'u-admin',
    tenant_id: 't-platform',
    tenant_code: 'platform',
    tenant_name: 'EAOP 平台',
    tenant_type: 'PLATFORM',
    is_hq_supervisory_session: false,
    email: 'admin@eaop.test',
    display_name: '平台管理员',
    identity_type: 'HUMAN',
    must_change_password: false,
    orgs: [],
    roles: ['PLATFORM_SUPER_ADMIN'],
    permissions: [
      'iam:tenant:read',
      'iam:tenant:manage',
      'iam:platform:manage_apps',
      'iam:platform:manage_tenants',
      'iam:user:read',
      'iam:role:read',
      'iam:org:read',
      'iam:personnel_change:read',
      'iam:personnel_change:submit',
      'iam:login_log:read',
      'iam:audit_log:read',
    ],
    enabled_apps: ['eaop_iam'],
    available_tenants: [],
    ...overrides,
  }
}

describe('IAM05: local datetime selection -> UTC ISO serialization without +8h offset drift', () => {
  it('converts local Date and local datetime strings to exact UTC ISO once on submit and echoes without diff', () => {
    // Local wall-clock time (in Asia/Shanghai UTC+8, 2027-01-15 20:00:00 local == 2027-01-15T12:00:00.000Z)
    const localPicked = new Date(2027, 0, 15, 20, 0, 0)
    const expectedUtcIso = localPicked.toISOString()

    // 1. Submitting a local Date object serializes via toISOString() (not appending literal Z to local wall clock)
    const payloadFromDate = buildRoleBindingsPayload([
      {
        _key: 'rb-1',
        role_code: 'FINANCE_APPROVER',
        org_unit_id: null,
        data_scope: 'ALL_TENANT',
        expires_at: localPicked,
      },
    ])
    expect(payloadFromDate[0].expires_at).toBe(expectedUtcIso)

    // 2. Submitting a local wall-clock string (no Z) also parses as local time and converts to exact UTC ISO
    const payloadFromLocalStr = buildRoleBindingsPayload([
      {
        _key: 'rb-2',
        role_code: 'FINANCE_APPROVER',
        org_unit_id: null,
        data_scope: 'ALL_TENANT',
        expires_at: '2027-01-15 20:00:00',
      },
    ])
    expect(payloadFromLocalStr[0].expires_at).toBe(expectedUtcIso)

    // 3. Verify non-UTC offset behavior explicitly: if running in non-UTC (e.g. UTC+8),
    //    local '2027-01-15 20:00:00' MUST NOT become '2027-01-15T20:00:00Z'
    if (localPicked.getTimezoneOffset() !== 0) {
      expect(payloadFromDate[0].expires_at).not.toBe('2027-01-15T20:00:00Z')
      expect(payloadFromLocalStr[0].expires_at).not.toBe('2027-01-15T20:00:00Z')
    }

    // 4. Roundtrip echo from backend UTC ISO -> editable Date -> payload UTC ISO -> zero diff
    const backendBindings = [
      {
        role_id: 'r-1',
        role_code: 'FINANCE_APPROVER',
        role_name: '财务审批',
        org_unit_id: null,
        data_scope: 'ALL_TENANT',
        expires_at: '2027-01-15T12:00:00Z',
      },
    ]
    const editable = toEditableRoleBindings(backendBindings)
    expect(editable[0].expires_at).toBeInstanceOf(Date)
    expect((editable[0].expires_at as Date).getTime()).toBe(Date.parse('2027-01-15T12:00:00Z'))

    const diff = diffRoleBindings(backendBindings, editable)
    expect(diff.hasChanges).toBe(false)
    expect(diff.unchangedCount).toBe(1)

    const resubmitted = buildRoleBindingsPayload(editable)
    expect(resubmitted[0].expires_at).toBe('2027-01-15T12:00:00.000Z')
  })
})

describe('IAM06: AuthStore switchableTenants reflects refreshed HQ switch authority', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('retains switchableTenants after refresh for dual member and converges when revoked', () => {
    const auth = useAuthStore()
    const dualProfile = makeProfile({
      tenant_id: 't-sub-a',
      tenant_code: 'sub_a',
      tenant_name: '华东子公司',
      tenant_type: 'SUBSIDIARY',
      hq_tenant_id: 't-hq',
      is_hq_supervisory_session: false,
      available_tenants: [
        {
          tenant_id: 't-hq',
          tenant_code: 'group_hq',
          tenant_name: '集团总部',
          tenant_type: 'GROUP_HQ',
          status: 'ACTIVE',
          can_switch: true,
        },
        {
          tenant_id: 't-sub-a',
          tenant_code: 'sub_a',
          tenant_name: '华东子公司',
          tenant_type: 'SUBSIDIARY',
          status: 'ACTIVE',
          can_switch: true,
        },
      ],
    })
    const pair: TokenPairResponse = {
      access_token: 'tok-1',
      refresh_token: 'ref-1',
      token_type: 'bearer',
      expires_in: 900,
      refresh_expires_in: 604800,
      session_id: 'sess-1',
      profile: dualProfile,
    }
    auth.applyTokenPair(pair)
    expect(auth.canSwitchTenant).toBe(true)
    expect(auth.switchableTenants.map((t) => t.tenant_code)).toEqual(['group_hq', 'sub_a'])

    // After HQ authority is revoked and token refreshed
    auth.applyTokenPair({
      ...pair,
      access_token: 'tok-2',
      refresh_token: 'ref-2',
      profile: {
        ...dualProfile,
        hq_tenant_id: null,
        available_tenants: [
          {
            tenant_id: 't-sub-a',
            tenant_code: 'sub_a',
            tenant_name: '华东子公司',
            tenant_type: 'SUBSIDIARY',
            status: 'ACTIVE',
            can_switch: false,
          },
        ],
      },
    })
    expect(auth.canSwitchTenant).toBe(false)
    expect(auth.switchableTenants).toEqual([])
  })
})

describe('IAM07: SystemSettingsView permission codes aligned with backend', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    setActivePinia(createPinia())
    mockFetchJwksApi.mockResolvedValue({ keys: [] })
    mockListOwnSessionsApi.mockResolvedValue([])
    mockGetCurrentTenantApi.mockResolvedValue({
      id: 't-platform',
      tenant_code: 'platform',
      name: 'EAOP 平台',
      tenant_type: 'PLATFORM',
      status: 'ACTIVE',
      is_system_tenant: true,
      security_policy: {},
      enabled_apps: ['eaop_iam'],
      created_at: '2026-12-22T00:00:00Z',
    })
    mockListApplicationsApi.mockResolvedValue([])
  })

  it('enables tenant save & key rotation for iam:tenant:manage + iam:platform:manage_apps and enforces supervisory read-only', async () => {
    const auth = useAuthStore()
    auth.profile = makeProfile({
      permissions: ['iam:tenant:read', 'iam:tenant:manage', 'iam:platform:manage_apps'],
      is_hq_supervisory_session: false,
    })

    const stubs = {
      'el-tabs': { template: '<div><slot /></div>' },
      'el-tab-pane': { template: '<div><slot /></div>' },
      'el-button': { template: '<button><slot /></button>' },
      'el-alert': true,
      'el-descriptions': true,
      'el-descriptions-item': true,
      'el-tag': true,
      'el-form': { template: '<form><slot /></form>' },
      'el-form-item': { template: '<div><slot /></div>' },
      'el-input': true,
      'el-empty': true,
      'el-table': true,
      'el-table-column': true,
      'el-dialog': true,
      'el-select': true,
      'el-option': true,
    }

    const wrapper = mount(SystemSettingsView, { global: { stubs } })
    await flushPromises()
    expect(wrapper.text()).toContain('保存租户配置')
    expect(wrapper.text()).toContain('轮换 RS256 签名密钥')

    // Supervisory read-only must still hide both actions
    auth.profile = makeProfile({
      permissions: ['iam:tenant:read', 'iam:tenant:manage', 'iam:platform:manage_apps'],
      is_hq_supervisory_session: true,
    })
    await flushPromises()
    expect(wrapper.text()).not.toContain('保存租户配置')
    expect(wrapper.text()).not.toContain('轮换 RS256 签名密钥')
  })
})

describe('IAM08: PersonnelChangesView remote user search & pagination for 101+ employees', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    setActivePinia(createPinia())
    const auth = useAuthStore()
    auth.profile = makeProfile({
      tenant_id: 't-sub-a',
      tenant_code: 'sub_a',
      tenant_name: '华东子公司',
      tenant_type: 'SUBSIDIARY',
    })
    mockListPersonnelChangesApi.mockResolvedValue([])
    mockListRolesApi.mockResolvedValue([])
    mockListSubsidiariesApi.mockResolvedValue([])
    mockListUsersApi.mockResolvedValue({ items: [], total: 0, active_total: 0, page: 1, page_size: 20 })
  })

  it('queries /api/v1/users remotely by keyword and supports loading next page for 101+ users', async () => {
    const user105: UserSummary = {
      id: 'u-105',
      email: 'emp105@sub-a.test',
      display_name: '员工105',
      identity_type: 'HUMAN',
      user_status: 'ACTIVE',
      membership_status: 'ACTIVE',
      orgs: [],
      role_bindings: [],
      created_at: '2026-12-22T00:00:00Z',
    }
    const wrapper = mount(PersonnelChangesView, {
      global: {
        stubs: {
          'el-button': true,
          'el-alert': true,
          'el-radio-group': true,
          'el-radio-button': true,
          'el-radio': true,
          'el-select': true,
          'el-option': true,
          'el-input': true,
          'el-table': true,
          'el-table-column': true,
          'el-tag': true,
          'el-tooltip': true,
          'el-dialog': true,
          'el-form': true,
          'el-form-item': true,
          'el-switch': true,
          'el-descriptions': true,
          'el-descriptions-item': true,
          'el-drawer': true,
        },
      },
    })
    await flushPromises()

    mockListUsersApi.mockResolvedValueOnce({
      items: [user105],
      total: 125,
      active_total: 120,
      page: 1,
      page_size: 20,
    })

    const vm = wrapper.vm as unknown as {
      handleUserSearch: (q: string) => Promise<void>
      loadMoreUsers: () => Promise<void>
      tenantUsers: UserSummary[]
      userSearchTotal: number
    }

    await vm.handleUserSearch('emp105')
    await flushPromises()
    expect(mockListUsersApi).toHaveBeenLastCalledWith({ keyword: 'emp105', page: 1, page_size: 20 })
    expect(vm.tenantUsers.map((u) => u.id)).toContain('u-105')
    expect(vm.userSearchTotal).toBe(125)

    // Load page 2
    const user106: UserSummary = { ...user105, id: 'u-106', email: 'emp106@sub-a.test', display_name: '员工106' }
    mockListUsersApi.mockResolvedValueOnce({
      items: [user106],
      total: 125,
      active_total: 120,
      page: 2,
      page_size: 20,
    })
    await vm.loadMoreUsers()
    await flushPromises()
    expect(mockListUsersApi).toHaveBeenLastCalledWith({ keyword: 'emp105', page: 2, page_size: 20 })
    expect(vm.tenantUsers.map((u) => u.id)).toEqual(['u-105', 'u-106'])
  })
})

describe('UI01: DashboardView uses backend full-tenant active_total', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockListUsersApi.mockReset()
    setActivePinia(createPinia())
    const auth = useAuthStore()
    auth.profile = makeProfile()
    mockGetOrgTreeApi.mockResolvedValue([])
    mockListTenantsApi.mockResolvedValue({ items: [], total: 3, page: 1, page_size: 1 })
    mockListPersonnelChangesApi.mockResolvedValue([])
    mockListLoginLogsApi.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 1 })
    mockListAuditLogsApi.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 8 })
    mockListUsersApi.mockResolvedValue({
      items: [
        {
          id: 'u-1',
          email: 'u1@eaop.test',
          display_name: 'U1',
          identity_type: 'HUMAN',
          user_status: 'ACTIVE',
          membership_status: 'ACTIVE',
          orgs: [],
          role_bindings: [],
          created_at: '2026-12-22T00:00:00Z',
        },
      ],
      total: 150,
      active_total: 128,
      page: 1,
      page_size: 1,
    })
  })

  it('displays full-tenant active_total (128) instead of counting only first page items (1)', async () => {
    const wrapper = mount(DashboardView, {
      global: {
        stubs: {
          'el-button': true,
          'el-row': { template: '<div><slot /></div>' },
          'el-col': { template: '<div><slot /></div>' },
          'el-table': true,
          'el-table-column': true,
          'el-tag': true,
          'el-empty': true,
        },
      },
    })
    await flushPromises()
    expect(wrapper.text()).toContain('150')
    expect(wrapper.text()).toContain('其中活跃用户 128 人')
  })
})

describe('UI03: AdminLayout switches sidebar to drawer navigation on narrow viewport (390px)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    setActivePinia(createPinia())
    const auth = useAuthStore()
    auth.profile = makeProfile()
    mockListPersonnelChangesApi.mockResolvedValue([])
    mockListLoginLogsApi.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 5 })
  })

  it('enables mobile drawer mode at 390px width', async () => {
    Object.defineProperty(window, 'innerWidth', { writable: true, configurable: true, value: 390 })
    const wrapper = mount(AdminLayout, {
      global: {
        stubs: {
          'el-container': { template: '<div><slot /></div>' },
          'el-aside': { template: '<aside class="stub-aside"><slot /></aside>' },
          'el-header': { template: '<header><slot /></header>' },
          'el-main': { template: '<main><slot /></main>' },
          'el-menu': true,
          'el-menu-item': true,
          'el-icon': true,
          'el-tag': true,
          'el-select': true,
          'el-option': true,
          'el-divider': true,
          'el-badge': true,
          'el-button': { template: '<button @click="$emit(\'click\')"><slot /></button>' },
          'el-dropdown': true,
          'el-dropdown-menu': true,
          'el-dropdown-item': true,
          'el-avatar': true,
          'el-drawer': { template: '<div class="stub-drawer"><slot /></div>' },
          'el-dialog': true,
          'el-descriptions': true,
          'el-descriptions-item': true,
          'el-empty': true,
          'router-view': true,
          Bell: true,
          ArrowDown: true,
          Menu: true,
        },
      },
    })
    await flushPromises()

    const vm = wrapper.vm as unknown as {
      isMobile: boolean
      mobileNavOpen: boolean
    }
    expect(vm.isMobile).toBe(true)
    expect(wrapper.find('.stub-aside').exists()).toBe(false)
    vm.mobileNavOpen = true
    await flushPromises()
    expect(vm.mobileNavOpen).toBe(true)
  })
})
