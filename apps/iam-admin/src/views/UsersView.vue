<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">用户管理</h2>
        <p class="page-subtitle">
          管理当前租户（{{ auth.profile?.tenant_name }}）成员身份、组织归属、角色授权与强制下线（严禁暴露密码哈希与会话凭据）
        </p>
      </div>
      <div style="display: flex; gap: 8px">
        <el-button @click="loadUsers" icon="Refresh">刷新</el-button>
        <el-button
          v-if="auth.hasPermission('iam:user:manage')"
          type="primary"
          icon="Plus"
          @click="openCreateDialog"
        >
          新增租户成员
        </el-button>
      </div>
    </div>

    <div class="eaop-card">
      <div class="toolbar">
        <el-input
          v-model="keyword"
          placeholder="搜索姓名、邮箱或工号..."
          clearable
          style="width: 260px"
          @keyup.enter="handleSearch"
          @clear="handleSearch"
        />
        <el-select
          v-model="filterOrgId"
          clearable
          placeholder="按组织子树筛选"
          style="width: 220px"
          @change="handleSearch"
        >
          <el-option v-for="o in flatOrgs" :key="o.id" :label="`${'—'.repeat(o.depth)} ${o.name}`" :value="o.id" />
        </el-select>
        <el-button type="primary" plain @click="handleSearch">查询</el-button>
      </div>

      <el-table :data="users" v-loading="loading" stripe>
        <el-table-column prop="display_name" label="姓名" width="130" />
        <el-table-column prop="email" label="邮箱" min-width="200" />
        <el-table-column label="所属组织" min-width="160">
          <template #default="{ row }">
            <template v-if="row.orgs.length > 0">
              <el-tag v-for="o in row.orgs" :key="o.org_unit_id" size="small" :type="o.is_primary ? 'primary' : 'info'" style="margin: 2px">
                {{ o.org_name }}
              </el-tag>
            </template>
            <span v-else style="color: #94a3b8">未分配</span>
          </template>
        </el-table-column>
        <el-table-column label="已绑角色" min-width="220">
          <template #default="{ row }">
            <el-tooltip
              v-for="rb in row.role_bindings"
              :key="rb.role_id + (rb.org_unit_id || '*')"
              :content="`范围：${DATA_SCOPE_LABELS[rb.data_scope] || rb.data_scope}｜组织：${resolveOrgName(rb.org_unit_id)}｜到期：${rb.expires_at ? formatDateTime(rb.expires_at) : '长期有效'}`"
              placement="top"
            >
              <el-tag
                size="small"
                :type="rb.expires_at ? 'warning' : rb.data_scope === 'ALL_TENANT' ? 'primary' : 'success'"
                style="margin: 2px"
              >
                {{ rb.role_code }}
                <span v-if="rb.data_scope !== 'ALL_TENANT' || rb.org_unit_id">
                  · {{ DATA_SCOPE_LABELS[rb.data_scope] || rb.data_scope }}
                </span>
                <span v-if="rb.expires_at"> (临)</span>
              </el-tag>
            </el-tooltip>
          </template>
        </el-table-column>
        <el-table-column label="账号 / 成员状态" width="140">
          <template #default="{ row }">
            <el-tag size="small" :type="row.membership_status === 'ACTIVE' && row.user_status === 'ACTIVE' ? 'success' : 'danger'">
              {{ row.membership_status }} / {{ row.user_status }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="last_login_at" label="最近登录" width="165">
          <template #default="{ row }">{{ formatDateTime(row.last_login_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="270" fixed="right">
          <template #default="{ row }">
            <el-button size="small" link type="primary" @click="openDetail(row)">详情</el-button>
            <el-button
              v-if="auth.hasPermission('iam:user:manage')"
              size="small"
              link
              type="primary"
              @click="openRolesDialog(row)"
            >
              角色
            </el-button>
            <el-button
              v-if="auth.hasPermission('iam:user:manage')"
              size="small"
              link
              type="warning"
              @click="toggleMembershipStatus(row)"
            >
              {{ row.membership_status === 'ACTIVE' ? '停用' : '启用' }}
            </el-button>
            <el-button
              v-if="auth.hasPermission('iam:user:reset_password')"
              size="small"
              link
              type="danger"
              @click="openResetPwd(row)"
            >
              重置密码
            </el-button>
            <el-button
              v-if="auth.hasPermission('iam:user:revoke_session')"
              size="small"
              link
              type="danger"
              @click="handleRevokeSessions(row)"
            >
              强踢下线
            </el-button>
          </template>
        </el-table-column>
      </el-table>

      <div style="display: flex; justify-content: flex-end; margin-top: 14px">
        <el-pagination
          v-model:current-page="page"
          v-model:page-size="pageSize"
          :total="total"
          layout="total, prev, pager, next"
          @current-change="loadUsers"
        />
      </div>
    </div>

    <!-- 用户详情抽屉（只读展示，绝不暴露 password_hash 或 Refresh Token） -->
    <el-drawer v-model="detailDrawer" title="成员身份与权限详情" size="480px">
      <template v-if="detailUser">
        <el-descriptions :column="1" border size="small">
          <el-descriptions-item label="用户 UUID"><code>{{ detailUser.id }}</code></el-descriptions-item>
          <el-descriptions-item label="姓名">{{ detailUser.display_name }}</el-descriptions-item>
          <el-descriptions-item label="邮箱">{{ detailUser.email }}</el-descriptions-item>
          <el-descriptions-item label="工号">{{ detailUser.employee_no || '—' }}</el-descriptions-item>
          <el-descriptions-item label="成员状态">{{ detailUser.membership_status }}</el-descriptions-item>
          <el-descriptions-item label="最近登录">{{ formatDateTime(detailUser.last_login_at) }}</el-descriptions-item>
          <el-descriptions-item label="创建时间">{{ formatDateTime(detailUser.created_at) }}</el-descriptions-item>
        </el-descriptions>

        <h4 style="margin: 16px 0 8px">组织归属</h4>
        <el-table :data="detailUser.orgs" size="small" border>
          <el-table-column prop="org_name" label="组织名称" />
          <el-table-column prop="position_title" label="岗位" width="110">
            <template #default="{ row }">{{ row.position_title || '—' }}</template>
          </el-table-column>
          <el-table-column label="主属" width="75">
            <template #default="{ row }">{{ row.is_primary ? '主部门' : '兼职' }}</template>
          </el-table-column>
        </el-table>

        <h4 style="margin: 16px 0 8px">角色与数据域绑定</h4>
        <el-table :data="detailUser.role_bindings" size="small" border>
          <el-table-column prop="role_code" label="角色编码" min-width="120" />
          <el-table-column label="绑定组织" min-width="110">
            <template #default="{ row }">{{ resolveOrgName(row.org_unit_id) }}</template>
          </el-table-column>
          <el-table-column label="数据范围" width="115">
            <template #default="{ row }">{{ DATA_SCOPE_LABELS[row.data_scope] || row.data_scope }}</template>
          </el-table-column>
          <el-table-column label="到期时间" width="145">
            <template #default="{ row }">{{ row.expires_at ? formatDateTime(row.expires_at) : '长期有效' }}</template>
          </el-table-column>
        </el-table>
      </template>
    </el-drawer>

    <!-- 新增成员对话框 -->
    <el-dialog v-model="createDialog" title="新增本租户成员" width="520px">
      <el-form :model="createForm" label-width="96px">
        <el-form-item label="姓名" required>
          <el-input v-model.trim="createForm.display_name" />
        </el-form-item>
        <el-form-item label="邮箱" required>
          <el-input v-model.trim="createForm.email" placeholder="user@company.com" />
        </el-form-item>
        <el-form-item label="工号">
          <el-input v-model.trim="createForm.employee_no" placeholder="可选" />
        </el-form-item>
        <el-form-item label="初始密码" required>
          <el-input v-model="createForm.password" type="password" show-password placeholder="至少 8 位含大小写及数字" />
        </el-form-item>
        <el-form-item label="主属组织">
          <el-select v-model="createForm.org_unit_id" clearable style="width: 100%" placeholder="选择主部门">
            <el-option v-for="o in flatOrgs" :key="o.id" :label="`${'—'.repeat(o.depth)} ${o.name}`" :value="o.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="初始角色" required>
          <el-select v-model="createForm.role_codes" multiple style="width: 100%" placeholder="受后端 SoD 互斥策略校验">
            <el-option
              v-for="r in assignableRoles"
              :key="r.code"
              :label="`${r.name} (${r.code})`"
              :value="r.code"
            />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createDialog = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitCreate">确认创建</el-button>
      </template>
    </el-dialog>

    <!-- 角色分配对话框（IAM-UI-01：按绑定行独立维护 org_unit_id / data_scope / expires_at，严禁静默丢失与拉平权限） -->
    <el-dialog v-model="rolesDialog" title="调整成员角色绑定（受后端权限上限与静态 SoD 强校验）" width="820px">
      <div style="margin-bottom: 12px; display: flex; justify-content: space-between; align-items: center; gap: 8px">
        <div>
          目标成员：<strong>{{ rolesTarget?.display_name }}</strong>（{{ rolesTarget?.email }}）
        </div>
        <el-button size="small" type="primary" plain icon="Plus" @click="addRoleBindingRow">
          新增角色绑定行
        </el-button>
      </div>

      <el-table :data="editableRoleBindings" size="small" border style="width: 100%">
        <el-table-column label="角色" min-width="180">
          <template #default="{ row }">
            <el-select v-model="row.role_code" placeholder="选择角色" style="width: 100%">
              <el-option
                v-for="r in assignableRoles"
                :key="r.code"
                :label="`${r.name} (${r.code})`"
                :value="r.code"
              />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="数据范围" width="145">
          <template #default="{ row }">
            <el-select v-model="row.data_scope" style="width: 100%">
              <el-option v-for="(label, k) in DATA_SCOPE_LABELS" :key="k" :label="label" :value="k" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="限定组织（留空表示不限）" min-width="175">
          <template #default="{ row }">
            <el-select v-model="row.org_unit_id" clearable placeholder="全租户（不限组织）" style="width: 100%">
              <el-option v-for="o in flatOrgs" :key="o.id" :label="`${'—'.repeat(o.depth)} ${o.name}`" :value="o.id" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="临时到期时间（留空永久）" width="205">
          <template #default="{ row }">
            <el-date-picker
              v-model="row.expires_at"
              type="datetime"
              clearable
              placeholder="长期有效"
              format="YYYY-MM-DD HH:mm:ss"
              value-format="YYYY-MM-DDTHH:mm:ss[Z]"
              style="width: 100%"
            />
          </template>
        </el-table-column>
        <el-table-column label="操作" width="70" align="center">
          <template #default="{ $index }">
            <el-button
              size="small"
              link
              type="danger"
              :disabled="editableRoleBindings.length <= 1"
              @click="removeRoleBindingRow($index)"
            >
              移除
            </el-button>
          </template>
        </el-table-column>
      </el-table>

      <div v-if="rolesDiff.escalationWarnings.length > 0" style="margin-top: 12px">
        <el-alert
          type="warning"
          :closable="false"
          show-icon
          title="检测到权限范围扩大或临时期限延长（后端将独立复核操作者权限上限并完整写入审计日志）"
        >
          <ul style="margin: 4px 0 0; padding-left: 18px; font-size: 12px">
            <li v-for="w in rolesDiff.escalationWarnings" :key="w">{{ w }}</li>
          </ul>
        </el-alert>
      </div>

      <div v-if="rolesDiff.hasChanges" class="roles-diff-box">
        <div class="roles-diff-title">
          变更前后对比（保持未修改 {{ rolesDiff.unchangedCount }} 条，新增 {{ rolesDiff.added.length }}，修改
          {{ rolesDiff.modified.length }}，移除 {{ rolesDiff.removed.length }}）
        </div>
        <div v-for="item in rolesDiff.added" :key="'add-' + item.key" class="diff-line diff-add">
          + [{{ item.role_code }}] {{ item.changes.join('；') }}
        </div>
        <div v-for="item in rolesDiff.modified" :key="'mod-' + item.key" class="diff-line diff-mod">
          ~ [{{ item.role_code }}] {{ item.changes.join('；') }}
        </div>
        <div v-for="item in rolesDiff.removed" :key="'rem-' + item.key" class="diff-line diff-rem">
          - [{{ item.role_code }}] {{ item.changes.join('；') }}
        </div>
      </div>

      <template #footer>
        <el-button @click="rolesDialog = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitRoles">保存角色绑定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { extractErrorMessage } from '@/api/client'
import {
  createUserApi,
  getOrgTreeApi,
  listRolesApi,
  listUsersApi,
  replaceUserRolesApi,
  resetUserPasswordApi,
  revokeUserSessionsApi,
  updateUserApi,
} from '@/api/iam'
import type { OrgUnitNode, RoleSummary, UserSummary } from '@/types/iam'
import { DATA_SCOPE_LABELS, formatDateTime } from '@/utils/format'
import {
  buildRoleBindingsPayload,
  createEmptyRoleBinding,
  diffRoleBindings,
  toEditableRoleBindings,
  validateEditableRoleBindings,
  type EditableRoleBinding,
} from '@/utils/roleBindings'

const auth = useAuthStore()

const loading = ref(false)
const saving = ref(false)
const users = ref<UserSummary[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const keyword = ref('')
const filterOrgId = ref<string | undefined>(undefined)

const orgTree = ref<OrgUnitNode[]>([])
const roles = ref<RoleSummary[]>([])

const detailDrawer = ref(false)
const detailUser = ref<UserSummary | null>(null)

const createDialog = ref(false)
const createForm = reactive({
  display_name: '',
  email: '',
  employee_no: '',
  password: '',
  org_unit_id: '' as string,
  role_codes: [] as string[],
})

const rolesDialog = ref(false)
const rolesTarget = ref<UserSummary | null>(null)
const editableRoleBindings = ref<EditableRoleBinding[]>([])

function flatten(nodes: OrgUnitNode[]): OrgUnitNode[] {
  const out: OrgUnitNode[] = []
  for (const n of nodes) {
    out.push(n)
    if (n.children?.length) out.push(...flatten(n.children))
  }
  return out
}

const flatOrgs = computed(() => flatten(orgTree.value))
const orgNameMap = computed(() => {
  const m = new Map<string, string>()
  for (const o of flatOrgs.value) {
    m.set(o.id, o.name)
  }
  return m
})
function resolveOrgName(orgId?: string | null): string {
  if (!orgId) return '全租户'
  return orgNameMap.value.get(orgId) || orgId
}
const rolesDiff = computed(() =>
  diffRoleBindings(rolesTarget.value?.role_bindings || [], editableRoleBindings.value, resolveOrgName)
)
const assignableRoles = computed(() =>
  roles.value.filter((r) => r.status === 'ACTIVE' && r.is_human_assignable)
)

async function loadUsers() {
  loading.value = true
  try {
    const res = await listUsersApi({
      keyword: keyword.value || undefined,
      org_unit_id: filterOrgId.value || undefined,
      page: page.value,
      page_size: pageSize.value,
    })
    users.value = res.items
    total.value = res.total
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '加载用户列表失败'))
  } finally {
    loading.value = false
  }
}

async function loadAuxiliary() {
  if (auth.hasPermission('iam:org:read')) {
    orgTree.value = await getOrgTreeApi(false).catch(() => [])
  }
  if (auth.hasPermission('iam:role:read')) {
    roles.value = await listRolesApi().catch(() => [])
  }
}

function handleSearch() {
  page.value = 1
  loadUsers()
}

function openDetail(row: UserSummary) {
  detailUser.value = row
  detailDrawer.value = true
}

function openCreateDialog() {
  createForm.display_name = ''
  createForm.email = ''
  createForm.employee_no = ''
  createForm.password = ''
  createForm.org_unit_id = flatOrgs.value[0]?.id || ''
  createForm.role_codes = []
  createDialog.value = true
}

async function submitCreate() {
  if (!createForm.display_name || !createForm.email || !createForm.password || createForm.role_codes.length === 0) {
    ElMessage.warning('请填写姓名、邮箱、初始密码并选择至少一个角色')
    return
  }
  saving.value = true
  try {
    await createUserApi({
      display_name: createForm.display_name,
      email: createForm.email,
      employee_no: createForm.employee_no || null,
      password: createForm.password,
      orgs: createForm.org_unit_id ? [{ org_unit_id: createForm.org_unit_id, is_primary: true }] : [],
      role_bindings: createForm.role_codes.map((rc) => ({ role_code: rc, data_scope: 'ALL_TENANT' })),
    })
    ElMessage.success('成员创建成功并已记录审计日志')
    createDialog.value = false
    await loadUsers()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '创建成员失败'))
  } finally {
    saving.value = false
  }
}

function openRolesDialog(row: UserSummary) {
  rolesTarget.value = row
  const mapped = toEditableRoleBindings(row.role_bindings)
  const primaryOrgId = row.orgs.find((o) => o.is_primary)?.org_unit_id ?? null
  editableRoleBindings.value = mapped.length > 0 ? mapped : [createEmptyRoleBinding(primaryOrgId)]
  rolesDialog.value = true
}

function addRoleBindingRow() {
  const primaryOrgId = rolesTarget.value?.orgs.find((o) => o.is_primary)?.org_unit_id ?? null
  editableRoleBindings.value.push(createEmptyRoleBinding(primaryOrgId))
}

function removeRoleBindingRow(index: number) {
  if (editableRoleBindings.value.length <= 1) return
  editableRoleBindings.value.splice(index, 1)
}

async function submitRoles() {
  if (!rolesTarget.value) return
  const validationError = validateEditableRoleBindings(editableRoleBindings.value)
  if (validationError) {
    ElMessage.warning(validationError)
    return
  }
  saving.value = true
  try {
    const payload = buildRoleBindingsPayload(editableRoleBindings.value)
    await replaceUserRolesApi(rolesTarget.value.id, payload)
    ElMessage.success('角色绑定已更新（完整保留组织范围与临时到期元数据，后端缓存已即时失效）')
    rolesDialog.value = false
    await loadUsers()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '更新角色失败（可能触发权限上限或 SoD 互斥拦截）'))
  } finally {
    saving.value = false
  }
}

async function toggleMembershipStatus(row: UserSummary) {
  const nextStatus = row.membership_status === 'ACTIVE' ? 'SUSPENDED' : 'ACTIVE'
  try {
    await ElMessageBox.confirm(
      `确认将成员「${row.display_name}」的本租户状态设置为 ${nextStatus}？停用后将即时吊销其在线会话。`,
      '成员状态变更',
      { type: 'warning' }
    )
  } catch {
    return
  }
  try {
    await updateUserApi(row.id, { membership_status: nextStatus })
    ElMessage.success('成员状态已更新')
    await loadUsers()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '操作失败'))
  }
}

async function openResetPwd(row: UserSummary) {
  let value = ''
  try {
    const res = await ElMessageBox.prompt(
      `为归属本租户的成员「${row.display_name}」设置临时新密码（跨租户共享账号将被后端安全拒绝）：`,
      '管理员重置密码',
      { inputType: 'password', confirmButtonText: '确认重置', cancelButtonText: '取消' }
    )
    value = res.value
  } catch {
    return
  }
  if (!value) return
  try {
    await resetUserPasswordApi(row.id, value, true)
    ElMessage.success('密码已重置，旧会话与令牌已全部吊销')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '密码重置失败'))
  }
}

async function handleRevokeSessions(row: UserSummary) {
  try {
    await ElMessageBox.confirm(`确认强制踢出「${row.display_name}」的所有在线会话？`, '强制下线确认', {
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    const res = await revokeUserSessionsApi(row.id)
    ElMessage.success(`已强制吊销 ${res.revoked_sessions} 个活跃会话`)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '强踢下线失败'))
  }
}

onMounted(async () => {
  await Promise.all([loadAuxiliary(), loadUsers()])
})
</script>

<style scoped>
.toolbar {
  display: flex;
  gap: 10px;
  margin-bottom: 14px;
  flex-wrap: wrap;
}

.roles-diff-box {
  margin-top: 12px;
  padding: 10px 12px;
  border: 1px solid var(--eaop-border, #e2e8f0);
  border-radius: 6px;
  background: #f8fafc;
  font-size: 12px;
}

.roles-diff-title {
  font-weight: 600;
  color: #0f172a;
  margin-bottom: 6px;
}

.diff-line {
  line-height: 1.5;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}

.diff-add {
  color: #15803d;
}

.diff-mod {
  color: #b45309;
}

.diff-rem {
  color: #b91c1c;
}
</style>
