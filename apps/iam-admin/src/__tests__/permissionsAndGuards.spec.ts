import { describe, expect, it, vi, beforeEach } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import type { IAMUserProfile, PersonnelChangeSummary } from '@/types/iam'

const mockListPersonnelChangesApi = vi.fn()
const mockListUsersApi = vi.fn()
const mockListRolesApi = vi.fn()
const mockListSubsidiariesApi = vi.fn()

vi.mock('@/api/iam', () => ({
  listPersonnelChangesApi: (...args: unknown[]) => mockListPersonnelChangesApi(...args),
  listUsersApi: (...args: unknown[]) => mockListUsersApi(...args),
  listRolesApi: (...args: unknown[]) => mockListRolesApi(...args),
  listSubsidiariesApi: (...args: unknown[]) => mockListSubsidiariesApi(...args),
  submitPersonnelChangeApi: vi.fn(),
  reviewPersonnelChangeApi: vi.fn(),
  fetchMeApi: vi.fn(),
  loginApi: vi.fn(),
  logoutApi: vi.fn(),
  switchTenantApi: vi.fn(),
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
import PersonnelChangesView from '@/views/PersonnelChangesView.vue'

function makeProfile(overrides: Partial<IAMUserProfile> = {}): IAMUserProfile {
  return {
    user_id: 'u-hq-approver',
    tenant_id: 't-hq',
    tenant_code: 'group_hq',
    tenant_name: 'EAOP 集团总部',
    tenant_type: 'GROUP_HQ',
    is_hq_supervisory_session: false,
    email: 'hr-approver@hq.test',
    display_name: '集团审批官',
    identity_type: 'HUMAN',
    must_change_password: false,
    orgs: [
      {
        org_unit_id: 'org-hq-hr',
        org_code: 'HQ_HR',
        org_name: '集团人力部',
        org_path: '/root/org-hq-hr/',
        is_primary: true,
      },
    ],
    roles: ['GROUP_HR_APPROVER'],
    permissions: [
      'iam:user:read',
      'iam:org:read',
      'iam:role:read',
      'iam:personnel_change:read',
      'iam:personnel_change:approve',
      'iam:group:switch_subsidiary',
    ],
    enabled_apps: ['eaop_iam'],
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
        tenant_id: 't-sub-a',
        tenant_code: 'sub_a',
        tenant_name: '华东子公司',
        tenant_type: 'SUBSIDIARY',
        status: 'ACTIVE',
        can_switch: true,
      },
    ],
    ...overrides,
  }
}

describe('W2-05 AuthStore permission & supervisory flags', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('exposes HQ supervisory read-only session state and tenant switchability', () => {
    const auth = useAuthStore()
    auth.profile = makeProfile({
      tenant_id: 't-sub-a',
      tenant_code: 'sub_a',
      tenant_name: '华东子公司',
      tenant_type: 'SUBSIDIARY',
      is_hq_supervisory_session: true,
      orgs: [],
      permissions: ['iam:user:read', 'iam:org:read', 'iam:audit_log:read'],
    })

    expect(auth.isSupervisory).toBe(true)
    expect(auth.isGroupHQ).toBe(false)
    expect(auth.canSwitchTenant).toBe(true)
    expect(auth.primaryOrgName).toBe('集团总部监管视角')
    expect(auth.hasPermission('iam:user:read')).toBe(true)
    expect(auth.hasPermission('iam:user:manage')).toBe(false)
    expect(auth.hasAnyPermission(['iam:user:manage', 'iam:role:manage'])).toBe(false)
  })
})

describe('W2-05 PersonnelChangesView SoD & IAM-02 role safeguards', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    setActivePinia(createPinia())
    const auth = useAuthStore()
    auth.profile = makeProfile()
    const sampleRows: PersonnelChangeSummary[] = [
      {
        id: 'req-self-requester',
        hq_tenant_id: 't-hq',
        change_type: 'ROLE_CHANGE_REQUEST',
        status: 'PENDING',
        target_user_id: 'u-other',
        target_user_email: 'other@sub-a.test',
        target_user_name: '其他员工',
        source_tenant_id: 't-sub-a',
        source_tenant_code: 'sub_a',
        target_tenant_id: 't-sub-a',
        target_tenant_code: 'sub_a',
        target_role_codes: ['FINANCE_APPROVER'],
        revoke_source_membership: false,
        reason: '业务岗位轮换申请测试',
        requested_by: 'u-hq-approver',
        requester_name: '集团审批官',
        requested_from_tenant_id: 't-sub-a',
        created_at: '2026-12-22T00:00:00Z',
      },
      {
        id: 'req-self-target',
        hq_tenant_id: 't-hq',
        change_type: 'PROMOTE_TO_HQ',
        status: 'PENDING',
        target_user_id: 'u-hq-approver',
        target_user_email: 'hr-approver@hq.test',
        target_user_name: '集团审批官',
        source_tenant_id: 't-sub-a',
        source_tenant_code: 'sub_a',
        target_tenant_id: 't-hq',
        target_tenant_code: 'group_hq',
        target_role_codes: ['GROUP_AUDITOR'],
        revoke_source_membership: true,
        reason: '跨公司升职调动测试',
        requested_by: 'u-other-hr',
        requester_name: '子公司 HR',
        requested_from_tenant_id: 't-sub-a',
        created_at: '2026-12-22T01:00:00Z',
      },
    ]
    mockListPersonnelChangesApi.mockResolvedValue(sampleRows)
    mockListUsersApi.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 100 })
    mockListRolesApi.mockResolvedValue([
      {
        id: 'r-admin',
        code: 'GROUP_ADMIN',
        name: '集团管理员',
        role_scope: 'TENANT',
        is_system: true,
        is_human_assignable: true,
        status: 'ACTIVE',
        permissions: ['iam:user:manage'],
      },
      {
        id: 'r-tadmin',
        code: 'TENANT_ADMIN',
        name: '子公司租户管理员',
        role_scope: 'TENANT',
        is_system: true,
        is_human_assignable: true,
        status: 'ACTIVE',
        permissions: ['iam:user:manage'],
      },
      {
        id: 'r-fin',
        code: 'FINANCE_APPROVER',
        name: '财务复核审批员',
        role_scope: 'APPLICATION',
        is_system: true,
        is_human_assignable: true,
        status: 'ACTIVE',
        permissions: ['reconcilex:approval:approve_l1'],
      },
    ])
    mockListSubsidiariesApi.mockResolvedValue([])
  })

  it('blocks self-requester & self-target approval and strips restricted admin roles from suggestions', async () => {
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

    const vm = wrapper.vm as unknown as {
      isSelfRequested: (row: PersonnelChangeSummary) => boolean
      isSelfTarget: (row: PersonnelChangeSummary) => boolean
      roleCodeOptions: Array<{ code: string; name: string }>
      requests: PersonnelChangeSummary[]
    }

    expect(vm.isSelfRequested(vm.requests[0])).toBe(true)
    expect(vm.isSelfTarget(vm.requests[0])).toBe(false)
    expect(vm.isSelfRequested(vm.requests[1])).toBe(false)
    expect(vm.isSelfTarget(vm.requests[1])).toBe(true)

    const suggestedCodes = vm.roleCodeOptions.map((o) => o.code)
    expect(suggestedCodes).not.toContain('PLATFORM_SUPER_ADMIN')
    expect(suggestedCodes).not.toContain('GROUP_ADMIN')
    expect(suggestedCodes).not.toContain('TENANT_ADMIN')
    expect(suggestedCodes).toContain('FINANCE_APPROVER')
  })
})
