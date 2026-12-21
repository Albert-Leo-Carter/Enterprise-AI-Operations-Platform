<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import AppLayout from '@/components/AppLayout.vue'
import ModalDialog from '@/components/ModalDialog.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import {
  createUserApi,
  listUsersApi,
  updateApprovalPolicyApi,
  updateUserApi,
} from '@/api/users'
import { useAuthStore } from '@/stores/auth'
import type { TenantUserSummary } from '@/types/api'
import {
  extractApiError,
  formatDateTime,
  getRoleMeta,
} from '@/utils/formatters'

const auth = useAuthStore()

const activeTab = ref<'users' | 'policy'>('users')
const users = ref<TenantUserSummary[]>([])
const loading = ref(false)
const errorMsg = ref('')
const successMsg = ref('')

const ALL_ROLES = [
  { code: 'TENANT_ADMIN', desc: '管理租户成员权限、分级审批阈值、数据源与规则配置（不直接提交调账）' },
  { code: 'RECON_OPERATOR', desc: '导入账单、发起对账任务、触发 AI 归因并提交异常处置草案' },
  { code: 'FINANCE_APPROVER', desc: '执行 L1 初审审批及规则管理（受 SoD 约束，不可审批本人提单）' },
  { code: 'SENIOR_APPROVER', desc: '执行高危/大额 L2 财务终审（须与 L1 初审人为不同成员）' },
  { code: 'OPS_VIEWER', desc: '只读查看对账异常与处置意见评论' },
  { code: 'AUDITOR', desc: '只读访问全站账单、对账异常与不可篡改审计日志' },
]

// Create user modal
const createOpen = ref(false)
const creating = ref(false)
const createForm = reactive({
  email: '',
  full_name: '',
  password: '',
  role_codes: ['RECON_OPERATOR'] as string[],
})

// Edit user modal
const editOpen = ref(false)
const editing = ref(false)
const editTarget = ref<TenantUserSummary | null>(null)
const editForm = reactive({
  full_name: '',
  is_active: true,
  role_codes: [] as string[],
  password: '',
})

// Approval policy form
const policySaving = ref(false)
const policyForm = reactive({
  low_risk_threshold: '10000.0000',
  high_risk_threshold: '50000.0000',
})

const currentUserId = computed(() => auth.profile?.user_id || '')

async function load() {
  loading.value = true
  errorMsg.value = ''
  try {
    users.value = await listUsersApi()
    policyForm.low_risk_threshold =
      auth.profile?.approval_policy?.low_risk_threshold || '10000.0000'
    policyForm.high_risk_threshold =
      auth.profile?.approval_policy?.high_risk_threshold || '50000.0000'
  } catch (err) {
    errorMsg.value = extractApiError(err, '加载租户成员失败')
  } finally {
    loading.value = false
  }
}

function openCreateModal() {
  errorMsg.value = ''
  createForm.email = ''
  createForm.full_name = ''
  createForm.password = ''
  createForm.role_codes = ['RECON_OPERATOR']
  createOpen.value = true
}

function toggleRole(list: string[], code: string) {
  const idx = list.indexOf(code)
  if (idx >= 0) {
    if (list.length > 1) list.splice(idx, 1)
  } else {
    list.push(code)
  }
}

async function submitCreate() {
  creating.value = true
  errorMsg.value = ''
  successMsg.value = ''
  try {
    await createUserApi({
      email: createForm.email.trim(),
      full_name: createForm.full_name.trim(),
      password: createForm.password,
      role_codes: [...createForm.role_codes],
    })
    createOpen.value = false
    successMsg.value = `已创建成员「${createForm.full_name.trim()}」并授予对应 RBAC 角色`
    await load()
  } catch (err) {
    errorMsg.value = extractApiError(err, '创建成员失败')
  } finally {
    creating.value = false
  }
}

function openEditModal(u: TenantUserSummary) {
  errorMsg.value = ''
  editTarget.value = u
  editForm.full_name = u.full_name
  editForm.is_active = u.is_active
  editForm.role_codes = [...u.roles]
  editForm.password = ''
  editOpen.value = true
}

async function submitEdit() {
  if (!editTarget.value) return
  editing.value = true
  errorMsg.value = ''
  successMsg.value = ''
  try {
    const payload: {
      full_name?: string
      is_active?: boolean
      role_codes?: string[]
      password?: string
    } = {
      full_name: editForm.full_name.trim(),
      is_active: editForm.is_active,
      role_codes: [...editForm.role_codes],
    }
    if (editForm.password.trim()) {
      payload.password = editForm.password.trim()
    }
    await updateUserApi(editTarget.value.id, payload)
    editOpen.value = false
    successMsg.value = `成员「${editForm.full_name.trim()}」权限配置已更新`
    await load()
  } catch (err) {
    errorMsg.value = extractApiError(err, '更新成员失败')
  } finally {
    editing.value = false
  }
}

async function toggleUserActive(u: TenantUserSummary) {
  errorMsg.value = ''
  successMsg.value = ''
  try {
    await updateUserApi(u.id, { is_active: !u.is_active })
    successMsg.value = u.is_active ? `已停用成员 ${u.full_name}` : `已重新启用成员 ${u.full_name}`
    await load()
  } catch (err) {
    errorMsg.value = extractApiError(err, '切换账号状态失败')
  }
}

async function submitPolicy() {
  policySaving.value = true
  errorMsg.value = ''
  successMsg.value = ''
  try {
    const updated = await updateApprovalPolicyApi({
      low_risk_threshold: policyForm.low_risk_threshold.trim(),
      high_risk_threshold: policyForm.high_risk_threshold.trim(),
    })
    await auth.refreshProfile()
    policyForm.low_risk_threshold = updated.low_risk_threshold || policyForm.low_risk_threshold
    policyForm.high_risk_threshold = updated.high_risk_threshold || policyForm.high_risk_threshold
    successMsg.value = '租户分级审批风控阈值已更新，所有新提交的处置单将立即按新阈值路由审批。'
  } catch (err) {
    errorMsg.value = extractApiError(err, '保存审批阈值失败（须满足 0 < 低风险阈值 < 高风险阈值）')
  } finally {
    policySaving.value = false
  }
}

onMounted(load)
</script>

<template>
  <AppLayout>
    <div class="page-header">
      <div>
        <h1 class="page-title">成员角色与风控策略</h1>
        <p class="page-desc">
          管理本租户企业成员 RBAC 角色授权与账号启停，并动态配置 L1/L2 金额分级审批风控阈值。
        </p>
      </div>
      <div class="page-actions">
        <div class="tab-bar">
          <button
            type="button"
            class="tab-btn"
            :class="{ active: activeTab === 'users' }"
            @click="activeTab = 'users'"
          >
            成员与角色管理 ({{ users.length }})
          </button>
          <button
            type="button"
            class="tab-btn"
            :class="{ active: activeTab === 'policy' }"
            @click="activeTab = 'policy'"
          >
            审批风控阈值策略
          </button>
        </div>
        <button v-if="activeTab === 'users'" class="btn btn-primary" @click="openCreateModal">
          + 新增租户成员
        </button>
      </div>
    </div>

    <div v-if="errorMsg" class="alert-error">{{ errorMsg }}</div>
    <div v-if="successMsg" class="alert-success">{{ successMsg }}</div>

    <!-- Users & Roles Tab -->
    <div v-if="activeTab === 'users'" class="stack-lg">
      <section class="card card-flush">
        <div class="table-wrap">
          <table class="table">
            <thead>
              <tr>
                <th>成员姓名与邮箱</th>
                <th>RBAC 授权角色</th>
                <th>账号状态</th>
                <th>创建时间</th>
                <th style="width: 195px">操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="u in users" :key="u.id">
                <td>
                  <div class="cell-primary">
                    {{ u.full_name }}
                    <span v-if="u.id === currentUserId" class="badge badge-blue" style="margin-left: 6px">当前账号</span>
                  </div>
                  <div class="cell-sub">{{ u.email }}</div>
                </td>
                <td>
                  <div class="role-pills">
                    <StatusBadge v-for="rc in u.roles" :key="rc" :meta="getRoleMeta(rc)" />
                  </div>
                </td>
                <td>
                  <StatusBadge
                    :label="u.is_active ? '正常启用' : '已停用'"
                    :tone="u.is_active ? 'green' : 'gray'"
                    dot
                  />
                </td>
                <td class="col-nowrap muted">{{ formatDateTime(u.created_at) }}</td>
                <td class="col-nowrap">
                  <div class="row-actions">
                    <button class="btn btn-outline btn-sm" @click="openEditModal(u)">编辑 / 重置密码</button>
                    <button
                      v-if="u.id !== currentUserId"
                      class="btn btn-sm"
                      :class="u.is_active ? 'btn-danger-outline' : 'btn-outline'"
                      @click="toggleUserActive(u)"
                    >
                      {{ u.is_active ? '停用' : '启用' }}
                    </button>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="card">
        <div class="card-header">
          <div>
            <h2 class="card-title">企业级 RBAC 权限矩阵与 AI 零写账边界</h2>
            <div class="card-subtitle">系统内置最小权限控制与职责分离（SoD），不允许向人工成员授予 SYSTEM_AI_AGENT 内部角色</div>
          </div>
        </div>
        <div class="role-matrix">
          <div v-for="r in ALL_ROLES" :key="r.code" class="role-doc-card">
            <StatusBadge :meta="getRoleMeta(r.code)" />
            <code style="margin-left: 6px">{{ r.code }}</code>
            <p class="role-doc-desc">{{ r.desc }}</p>
          </div>
          <div class="role-doc-card role-doc-ai">
            <StatusBadge :meta="getRoleMeta('SYSTEM_AI_AGENT')" />
            <code style="margin-left: 6px">SYSTEM_AI_AGENT</code>
            <p class="role-doc-desc">系统保留内部只读身份，仅执行证据链分析与建议生成，禁止任何调账或审批写入。</p>
          </div>
        </div>
      </section>
    </div>

    <!-- Approval Policy Tab -->
    <div v-else class="stack-lg">
      <div class="kpi-grid-3">
        <div class="tier-card tier-low">
          <div class="tier-badge">低风险层级 · Level 1</div>
          <div class="tier-range">差异额 ≤ ¥{{ Number(policyForm.low_risk_threshold || '0').toLocaleString() }}</div>
          <p class="tier-desc">路由至 L1 初审主管单人审批，无需强制上传附件，审批通过后可直接复核闭环。</p>
        </div>
        <div class="tier-card tier-mid">
          <div class="tier-badge">中风险层级 · Level 1 + 凭证</div>
          <div class="tier-range">
            ¥{{ Number(policyForm.low_risk_threshold || '0').toLocaleString() }} &lt; 差异额 ≤ ¥{{
              Number(policyForm.high_risk_threshold || '0').toLocaleString()
            }}
          </div>
          <p class="tier-desc">路由至 L1 初审主管，且强制要求提单人上传财务凭证或业务佐证附件方可送审。</p>
        </div>
        <div class="tier-card tier-high">
          <div class="tier-badge">高风险层级 · Level 1 + Level 2 双复核</div>
          <div class="tier-range">差异额 &gt; ¥{{ Number(policyForm.high_risk_threshold || '0').toLocaleString() }}</div>
          <p class="tier-desc">强制触发 L1 初审 + L2 财务终审双人异人复核，且必传凭证，批量单据按累计总额计入。</p>
        </div>
      </div>

      <section class="card" style="max-width: 720px">
        <div class="card-header">
          <div>
            <h2 class="card-title">调整本租户分级审批金额阈值</h2>
            <div class="card-subtitle">变更仅影响提交后的新处置单，已进入审批流的单据仍沿用快照锁定时的风险策略</div>
          </div>
        </div>

        <form @submit.prevent="submitPolicy">
          <div class="grid-2">
            <div class="form-group">
              <label class="field-label">低/中风险分界阈值（元，Decimal 字符串）*</label>
              <input v-model="policyForm.low_risk_threshold" class="input mono" placeholder="10000.0000" required />
              <div class="field-hint">超过该金额将强制要求上传佐证凭证。</div>
            </div>
            <div class="form-group">
              <label class="field-label">中/高风险双人复核阈值（元，Decimal 字符串）*</label>
              <input v-model="policyForm.high_risk_threshold" class="input mono" placeholder="50000.0000" required />
              <div class="field-hint">超过该金额将强制经过 L1 + L2 双人异人审批。</div>
            </div>
          </div>
          <button class="btn btn-primary" type="submit" :disabled="policySaving">
            {{ policySaving ? '正在保存策略...' : '保存风控阈值配置' }}
          </button>
        </form>
      </section>
    </div>

    <!-- Create User Modal -->
    <ModalDialog
      :open="createOpen"
      title="新增租户成员"
      subtitle="创建企业内部成员账号并配置最小必要 RBAC 角色"
      width="560px"
      @close="createOpen = false"
    >
      <form id="create-user-form" @submit.prevent="submitCreate">
        <div class="grid-2">
          <div class="form-group">
            <label class="field-label">成员姓名 *</label>
            <input v-model="createForm.full_name" class="input" placeholder="如：张明（财务复核）" required />
          </div>
          <div class="form-group">
            <label class="field-label">企业邮箱 *</label>
            <input v-model="createForm.email" class="input" type="email" placeholder="zhang@company.com" required />
          </div>
        </div>
        <div class="form-group">
          <label class="field-label">初始登录密码（至少 8 位）*</label>
          <input v-model="createForm.password" class="input" type="password" minlength="8" required />
        </div>
        <div class="form-group">
          <label class="field-label">分配角色（可多选，至少 1 项）*</label>
          <div class="role-selector">
            <label v-for="r in ALL_ROLES" :key="r.code" class="role-option">
              <input
                type="checkbox"
                :checked="createForm.role_codes.includes(r.code)"
                @change="toggleRole(createForm.role_codes, r.code)"
              />
              <div>
                <strong>{{ getRoleMeta(r.code).label }}</strong>
                <div class="muted" style="font-size: 11.5px">{{ r.desc }}</div>
              </div>
            </label>
          </div>
        </div>
      </form>
      <template #footer>
        <button class="btn btn-outline" type="button" @click="createOpen = false">取消</button>
        <button class="btn btn-primary" type="submit" form="create-user-form" :disabled="creating">
          {{ creating ? '创建中...' : '确认创建成员' }}
        </button>
      </template>
    </ModalDialog>

    <!-- Edit User Modal -->
    <ModalDialog
      :open="editOpen"
      title="编辑成员角色与账号设置"
      :subtitle="editTarget ? `成员邮箱：${editTarget.email}` : ''"
      width="560px"
      @close="editOpen = false"
    >
      <form id="edit-user-form" @submit.prevent="submitEdit">
        <div class="form-group">
          <label class="field-label">成员姓名 *</label>
          <input v-model="editForm.full_name" class="input" required />
        </div>
        <div class="form-group">
          <label class="field-label">角色授权（至少保留 1 项）*</label>
          <div class="role-selector">
            <label v-for="r in ALL_ROLES" :key="r.code" class="role-option">
              <input
                type="checkbox"
                :checked="editForm.role_codes.includes(r.code)"
                @change="toggleRole(editForm.role_codes, r.code)"
              />
              <div>
                <strong>{{ getRoleMeta(r.code).label }}</strong>
                <div class="muted" style="font-size: 11.5px">{{ r.desc }}</div>
              </div>
            </label>
          </div>
        </div>
        <div class="form-group">
          <label class="field-label">重置登录密码（留空则不修改）</label>
          <input v-model="editForm.password" class="input" type="password" minlength="8" placeholder="输入 8 位以上新密码" />
        </div>
        <div v-if="editTarget && editTarget.id !== currentUserId" class="form-group">
          <label class="check-inline">
            <input v-model="editForm.is_active" type="checkbox" />
            <span>账号处于正常启用状态</span>
          </label>
        </div>
      </form>
      <template #footer>
        <button class="btn btn-outline" type="button" @click="editOpen = false">取消</button>
        <button class="btn btn-primary" type="submit" form="edit-user-form" :disabled="editing">
          {{ editing ? '保存中...' : '保存变更' }}
        </button>
      </template>
    </ModalDialog>
  </AppLayout>
</template>

<style scoped>
.role-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.role-matrix {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 12px;
}

.role-doc-card {
  padding: 12px 14px;
  border-radius: 8px;
  border: 1px solid var(--border-color);
  background: #fafbfd;
}

.role-doc-ai {
  background: #eff6ff;
  border-color: #bfdbfe;
}

.role-doc-desc {
  margin: 8px 0 0;
  font-size: 12px;
  color: var(--text-muted);
  line-height: 1.5;
}

.tier-card {
  padding: 16px 18px;
  border-radius: 10px;
  border: 1px solid var(--border-color);
  background: #ffffff;
}

.tier-low {
  border-top: 3px solid #10b981;
}

.tier-mid {
  border-top: 3px solid #f59e0b;
}

.tier-high {
  border-top: 3px solid #ef4444;
}

.tier-badge {
  font-size: 12px;
  font-weight: 700;
  color: var(--text-muted);
}

.tier-range {
  font-size: 17px;
  font-weight: 700;
  color: var(--text-main);
  margin-top: 6px;
}

.tier-desc {
  margin: 8px 0 0;
  font-size: 12.5px;
  color: var(--text-muted);
  line-height: 1.55;
}

.role-selector {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.role-option {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 9px 11px;
  border: 1px solid var(--border-color);
  border-radius: 8px;
  cursor: pointer;
  background: #fafbfd;
}

.check-inline {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  cursor: pointer;
}
</style>
