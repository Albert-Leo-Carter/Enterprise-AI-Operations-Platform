import { describe, expect, it, vi, beforeEach } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import type { UserRoleBindingSummary, UserSummary } from '@/types/iam'
import {
  buildRoleBindingsPayload,
  diffRoleBindings,
  toEditableRoleBindings,
  validateEditableRoleBindings,
} from '@/utils/roleBindings'

const mockListUsersApi = vi.fn()
const mockGetOrgTreeApi = vi.fn()
const mockListRolesApi = vi.fn()
const mockReplaceUserRolesApi = vi.fn()

vi.mock('@/api/iam', () => ({
  listUsersApi: (...args: unknown[]) => mockListUsersApi(...args),
  getOrgTreeApi: (...args: unknown[]) => mockGetOrgTreeApi(...args),
  listRolesApi: (...args: unknown[]) => mockListRolesApi(...args),
  replaceUserRolesApi: (...args: unknown[]) => mockReplaceUserRolesApi(...args),
  createUserApi: vi.fn(),
  updateUserApi: vi.fn(),
  resetUserPasswordApi: vi.fn(),
  revokeUserSessionsApi: vi.fn(),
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

import UsersView from '@/views/UsersView.vue'
import { useAuthStore } from '@/stores/auth'

const SAMPLE_BINDINGS: UserRoleBindingSummary[] = [
  {
    role_id: 'role-fin-1',
    role_code: 'FINANCE_APPROVER',
    role_name: '财务审批人',
    app_code: 'reconcilex',
    org_unit_id: 'org-fin-east',
    data_scope: 'ORG_ONLY',
    expires_at: '2027-01-15T12:00:00Z',
  },
  {
    role_id: 'role-ops-1',
    role_code: 'OPS_VIEWER',
    role_name: '业务运营',
    app_code: 'reconcilex',
    org_unit_id: null,
    data_scope: 'ALL_TENANT',
    expires_at: null,
  },
]

const SAMPLE_USER: UserSummary = {
  id: 'user-001',
  email: 'scoped@sub-a.test',
  display_name: '华东财务主管',
  identity_type: 'HUMAN',
  user_status: 'ACTIVE',
  membership_status: 'ACTIVE',
  employee_no: 'EMP001',
  home_tenant_id: 'tenant-sub-a',
  orgs: [
    {
      org_unit_id: 'org-fin-east',
      org_code: 'FIN_EAST',
      org_name: '华东财务部',
      org_path: '/root/org-fin-east/',
      is_primary: true,
    },
  ],
  role_bindings: SAMPLE_BINDINGS,
  created_at: '2026-12-22T00:00:00Z',
}

describe('IAM-UI-01 roleBindings pure helpers', () => {
  it('preserves org_unit_id, data_scope, and expires_at for every binding without flattening', () => {
    const editable = toEditableRoleBindings(SAMPLE_BINDINGS)
    expect(editable).toHaveLength(2)

    // Add a 3rd binding without touching the existing two
    editable.push({
      _key: 'rb_new',
      role_code: 'RECON_OPERATOR',
      org_unit_id: 'org-fin-east',
      data_scope: 'ORG_AND_CHILDREN',
      expires_at: null,
    })

    expect(validateEditableRoleBindings(editable)).toBeNull()
    const payload = buildRoleBindingsPayload(editable)

    expect(payload).toEqual([
      {
        role_code: 'FINANCE_APPROVER',
        org_unit_id: 'org-fin-east',
        data_scope: 'ORG_ONLY',
        expires_at: '2027-01-15T12:00:00.000Z',
      },
      {
        role_code: 'OPS_VIEWER',
        org_unit_id: null,
        data_scope: 'ALL_TENANT',
        expires_at: null,
      },
      {
        role_code: 'RECON_OPERATOR',
        org_unit_id: 'org-fin-east',
        data_scope: 'ORG_AND_CHILDREN',
        expires_at: null,
      },
    ])
  })

  it('rejects duplicate (role_code, org_unit_id) bindings while allowing same role on distinct org units', () => {
    const distinctOrgs = [
      { _key: '1', role_code: 'FINANCE_APPROVER', org_unit_id: 'org-1', data_scope: 'ORG_ONLY' as const, expires_at: null },
      { _key: '2', role_code: 'FINANCE_APPROVER', org_unit_id: 'org-2', data_scope: 'ORG_ONLY' as const, expires_at: null },
    ]
    expect(validateEditableRoleBindings(distinctOrgs)).toBeNull()

    const duplicateSameOrg = [
      { _key: '1', role_code: 'FINANCE_APPROVER', org_unit_id: 'org-1', data_scope: 'ORG_ONLY' as const, expires_at: null },
      { _key: '2', role_code: 'FINANCE_APPROVER', org_unit_id: 'org-1', data_scope: 'ALL_TENANT' as const, expires_at: null },
    ]
    expect(validateEditableRoleBindings(duplicateSameOrg)).toContain('重复绑定')
  })

  it('computes accurate before/after diff and flags scope broadening / expiry removal escalations', () => {
    const edited = toEditableRoleBindings(SAMPLE_BINDINGS)
    // Broaden FINANCE_APPROVER from ORG_ONLY -> ALL_TENANT and clear expires_at
    edited[0].data_scope = 'ALL_TENANT'
    edited[0].expires_at = null

    const diff = diffRoleBindings(SAMPLE_BINDINGS, edited)
    expect(diff.hasChanges).toBe(true)
    expect(diff.unchangedCount).toBe(1)
    expect(diff.modified).toHaveLength(1)
    expect(diff.modified[0].isEscalation).toBe(true)
    expect(diff.escalationWarnings.length).toBeGreaterThanOrEqual(2)
  })
})

describe('IAM-UI-01 UsersView component metadata fidelity', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    setActivePinia(createPinia())
    const auth = useAuthStore()
    auth.profile = {
      user_id: 'admin-1',
      tenant_id: 'tenant-sub-a',
      tenant_code: 'sub_a',
      tenant_name: '华东电商子公司',
      tenant_type: 'SUBSIDIARY',
      is_hq_supervisory_session: false,
      email: 'admin@sub-a.test',
      display_name: '子公司管理员',
      identity_type: 'HUMAN',
      must_change_password: false,
      orgs: [],
      roles: ['TENANT_ADMIN'],
      permissions: ['iam:user:read', 'iam:user:manage', 'iam:org:read', 'iam:role:read'],
      enabled_apps: ['eaop_iam', 'reconcilex'],
      available_tenants: [],
    }
    mockListUsersApi.mockResolvedValue({ items: [SAMPLE_USER], total: 1, page: 1, page_size: 20 })
    mockGetOrgTreeApi.mockResolvedValue([
      {
        id: 'org-fin-east',
        org_code: 'FIN_EAST',
        name: '华东财务部',
        org_type: 'DEPARTMENT',
        org_path: '/root/org-fin-east/',
        depth: 1,
        sort_order: 0,
        status: 'ACTIVE',
        children: [],
      },
    ])
    mockListRolesApi.mockResolvedValue([
      {
        id: 'role-fin-1',
        code: 'FINANCE_APPROVER',
        name: '财务审批人',
        role_scope: 'APPLICATION',
        is_system: true,
        is_human_assignable: true,
        status: 'ACTIVE',
        permissions: ['reconcilex:approval:approve_l1'],
      },
      {
        id: 'role-ops-1',
        code: 'OPS_VIEWER',
        name: '业务运营',
        role_scope: 'APPLICATION',
        is_system: true,
        is_human_assignable: true,
        status: 'ACTIVE',
        permissions: ['reconcilex:exception:read'],
      },
      {
        id: 'role-rec-1',
        code: 'RECON_OPERATOR',
        name: '财务对账专员',
        role_scope: 'APPLICATION',
        is_system: true,
        is_human_assignable: true,
        status: 'ACTIVE',
        permissions: ['reconcilex:recon_job:run'],
      },
    ])
    mockReplaceUserRolesApi.mockResolvedValue(SAMPLE_USER)
  })

  it('submits full per-binding org_unit_id, data_scope, and expires_at when editing user roles in UsersView', async () => {
    const wrapper = mount(UsersView, {
      global: {
        stubs: {
          'el-button': { template: '<button @click="$emit(\'click\')"><slot /></button>' },
          'el-input': true,
          'el-select': true,
          'el-option': true,
          'el-table': true,
          'el-table-column': true,
          'el-tag': true,
          'el-tooltip': true,
          'el-pagination': true,
          'el-drawer': true,
          'el-descriptions': true,
          'el-descriptions-item': true,
          'el-dialog': { template: '<div><slot /><slot name="footer" /></div>' },
          'el-form': true,
          'el-form-item': true,
          'el-date-picker': true,
          'el-alert': true,
        },
      },
    })
    await flushPromises()

    const vm = wrapper.vm as unknown as {
      openRolesDialog: (u: UserSummary) => void
      addRoleBindingRow: () => void
      editableRoleBindings: Array<{
        role_code: string
        org_unit_id: string | null
        data_scope: string
        expires_at: string | null
      }>
      submitRoles: () => Promise<void>
    }

    // Open roles dialog for user with mixed ORG_ONLY+expires_at and ALL_TENANT bindings
    vm.openRolesDialog(SAMPLE_USER)
    expect(vm.editableRoleBindings).toHaveLength(2)
    expect(vm.editableRoleBindings[0]).toMatchObject({
      role_code: 'FINANCE_APPROVER',
      org_unit_id: 'org-fin-east',
      data_scope: 'ORG_ONLY',
    })
    expect(vm.editableRoleBindings[0].expires_at).toBeInstanceOf(Date)
    expect((vm.editableRoleBindings[0].expires_at as unknown as Date).toISOString()).toBe('2027-01-15T12:00:00.000Z')
    expect(vm.editableRoleBindings[1]).toMatchObject({
      role_code: 'OPS_VIEWER',
      org_unit_id: null,
      data_scope: 'ALL_TENANT',
      expires_at: null,
    })

    // Add a 3rd role binding while leaving the first two untouched
    vm.addRoleBindingRow()
    vm.editableRoleBindings[2].role_code = 'RECON_OPERATOR'
    vm.editableRoleBindings[2].data_scope = 'ORG_AND_CHILDREN'
    vm.editableRoleBindings[2].org_unit_id = 'org-fin-east'

    await vm.submitRoles()
    await flushPromises()

    expect(mockReplaceUserRolesApi).toHaveBeenCalledTimes(1)
    expect(mockReplaceUserRolesApi).toHaveBeenCalledWith('user-001', [
      {
        role_code: 'FINANCE_APPROVER',
        org_unit_id: 'org-fin-east',
        data_scope: 'ORG_ONLY',
        expires_at: '2027-01-15T12:00:00.000Z',
      },
      {
        role_code: 'OPS_VIEWER',
        org_unit_id: null,
        data_scope: 'ALL_TENANT',
        expires_at: null,
      },
      {
        role_code: 'RECON_OPERATOR',
        org_unit_id: 'org-fin-east',
        data_scope: 'ORG_AND_CHILDREN',
        expires_at: null,
      },
    ])
  })
})
