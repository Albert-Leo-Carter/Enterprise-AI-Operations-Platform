<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">人员变更审批工作台</h2>
        <p class="page-subtitle">
          统一治理集团与子公司之间的人员升职调入总部、集团降职/空降至子公司、跨子公司平调及高敏角色变更，强制执行职责分离（SoD）与后端原子事务。
        </p>
      </div>
      <div class="header-actions">
        <el-button @click="loadAll" :loading="loading">刷新列表</el-button>
        <el-button
          v-if="auth.hasPermission('iam:personnel_change:submit') && !auth.isSupervisory"
          type="primary"
          @click="openSubmitDialog"
        >
          发起人员变更申请
        </el-button>
      </div>
    </div>

    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">变更申请总数</div>
        <div class="kpi-value tabular-num">{{ requests.length }}</div>
        <div class="kpi-sub">当前视角可见范围内的真实记录</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">待集团审批（PENDING）</div>
        <div class="kpi-value tabular-num" style="color: #d97706">{{ pendingCount }}</div>
        <div class="kpi-sub">遵循 SoD 原则，申请人不得自批</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">已审批并生效（APPROVED）</div>
        <div class="kpi-value tabular-num" style="color: #16a34a">{{ approvedCount }}</div>
        <div class="kpi-sub">已通过后端事务同步权限并递增 token_version</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">已驳回（REJECTED）</div>
        <div class="kpi-value tabular-num" style="color: #6b7280">{{ rejectedCount }}</div>
        <div class="kpi-sub">全流程保留不可篡改审计追溯</div>
      </div>
    </div>

    <el-alert
      v-if="auth.isSupervisory"
      title="当前处于集团总部只读监管视角：可查阅子公司人员变更记录，但无法代子公司提交变更申请。"
      type="warning"
      show-icon
      :closable="false"
      style="margin-bottom: 14px"
    />

    <div class="eaop-card">
      <div class="toolbar">
        <el-radio-group v-model="statusFilter" @change="loadRequests">
          <el-radio-button value="">全部</el-radio-button>
          <el-radio-button value="PENDING">待审批 ({{ pendingCount }})</el-radio-button>
          <el-radio-button value="APPROVED">已通过</el-radio-button>
          <el-radio-button value="REJECTED">已驳回</el-radio-button>
        </el-radio-group>

        <el-select v-model="typeFilter" placeholder="全部变更类型" clearable style="width: 230px">
          <el-option
            v-for="(meta, key) in CHANGE_TYPE_LABELS"
            :key="key"
            :label="meta.label"
            :value="key"
          />
        </el-select>

        <el-input
          v-model="searchKeyword"
          placeholder="搜索目标员工姓名/邮箱/租户/原因"
          clearable
          style="width: 260px"
        />
      </div>

      <el-alert
        v-if="loadError"
        :title="loadError"
        type="error"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
      />

      <el-table :data="filteredRequests" v-loading="loading" border stripe>
        <el-table-column label="变更类型" width="190">
          <template #default="{ row }">
            <el-tag :type="CHANGE_TYPE_LABELS[row.change_type]?.tag || 'info'" size="small">
              {{ CHANGE_TYPE_LABELS[row.change_type]?.label || row.change_type }}
            </el-tag>
          </template>
        </el-table-column>

        <el-table-column label="目标人员" min-width="190">
          <template #default="{ row }">
            <div class="cell-main">{{ row.target_user_name }}</div>
            <div class="cell-sub">{{ row.target_user_email }}</div>
          </template>
        </el-table-column>

        <el-table-column label="组织流转（源 → 目标）" min-width="210">
          <template #default="{ row }">
            <div class="flow-line">
              <el-tag size="small" effect="plain" type="info">{{ row.source_tenant_code }}</el-tag>
              <span class="flow-arrow">→</span>
              <el-tag size="small" effect="plain" type="primary">{{ row.target_tenant_code }}</el-tag>
            </div>
            <div class="cell-sub" v-if="row.revoke_source_membership">
              撤出源租户身份与权限
            </div>
          </template>
        </el-table-column>

        <el-table-column label="目标角色" min-width="170">
          <template #default="{ row }">
            <div class="tag-wrap">
              <el-tag v-for="rc in row.target_role_codes" :key="rc" size="small" type="info">
                {{ rc }}
              </el-tag>
            </div>
          </template>
        </el-table-column>

        <el-table-column label="申请人" width="150">
          <template #default="{ row }">
            <div class="cell-main">{{ row.requester_name }}</div>
            <el-tag
              v-if="isSelfRequested(row)"
              size="small"
              type="warning"
              effect="plain"
              style="margin-top: 2px"
            >
              本人提交（SoD 禁自批）
            </el-tag>
          </template>
        </el-table-column>

        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <el-tag :type="statusTag(row.status)" size="small">{{ statusLabel(row.status) }}</el-tag>
          </template>
        </el-table-column>

        <el-table-column label="提交时间" width="165">
          <template #default="{ row }">
            <span class="tabular-num">{{ formatDateTime(row.created_at) }}</span>
          </template>
        </el-table-column>

        <el-table-column label="操作" width="175" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openDetail(row)">详情</el-button>
            <el-tooltip
              v-if="row.status === 'PENDING' && auth.hasPermission('iam:personnel_change:approve')"
              :content="
                isSelfRequested(row)
                  ? 'SoD 职责分离限制：申请人不能审批自己提交的变更单（后端亦返回 409 拦截）'
                  : isSelfTarget(row)
                    ? 'SoD 职责分离限制：审批人不能审批针对本人账号的变更单（后端亦返回 409 拦截）'
                    : '执行集团审批决策'
              "
              placement="top"
            >
              <span>
                <el-button
                  link
                  type="success"
                  size="small"
                  :disabled="isSelfRequested(row) || isSelfTarget(row)"
                  @click="openReviewDialog(row)"
                >
                  审批处理
                </el-button>
              </span>
            </el-tooltip>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- Submit Personnel Change Request Dialog -->
    <el-dialog v-model="submitDialogVisible" title="发起集团/子公司人员变更申请" width="600px" destroy-on-close>
      <el-form ref="submitFormRef" :model="submitForm" :rules="submitRules" label-width="130px">
        <el-form-item label="变更类型" prop="change_type">
          <el-select v-model="submitForm.change_type" style="width: 100%" @change="handleChangeTypeSwitch">
            <el-option
              v-for="(meta, key) in CHANGE_TYPE_LABELS"
              :key="key"
              :label="meta.label"
              :value="key"
            />
          </el-select>
        </el-form-item>

        <el-alert
          v-if="submitForm.change_type === 'DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY'"
          title="集团降职/空降至子公司强制安全策略：审批通过后，后端原子事务将强制撤销该员工的集团总部成员身份、集团角色与总部跨子公司切换权，仅保留目标子公司权限，并递增 token_version 立即吊销旧令牌。"
          type="error"
          show-icon
          :closable="false"
          style="margin-bottom: 14px"
        />

        <el-alert
          v-if="submitForm.change_type === 'ROLE_CHANGE_REQUEST'"
          title="同租户角色变更未指定目标组织时，后端将完整保留该员工原有的主部门、兼任部门与岗位信息，仅更新业务角色。"
          type="info"
          show-icon
          :closable="false"
          style="margin-bottom: 14px"
        />

        <el-form-item label="目标人员" prop="target_user_id">
          <el-select
            v-model="submitForm.target_user_id"
            filterable
            remote
            reserve-keyword
            :remote-method="handleUserSearch"
            :loading="searchingUsers"
            placeholder="输入姓名、邮箱或工号远程检索员工（支持超过 100 人分页）"
            style="width: 100%"
            @change="handleSelectTargetUser"
          >
            <el-option
              v-for="u in selectableUsers"
              :key="u.id"
              :label="`${u.display_name} (${u.email})`"
              :value="u.id"
            />
            <template v-if="hasMoreUsers" #footer>
              <div style="text-align: center; padding: 4px 0">
                <el-button link type="primary" size="small" :loading="searchingUsers" @click="loadMoreUsers">
                  加载更多员工（已加载 {{ tenantUsers.length }} / {{ userSearchTotal }}）
                </el-button>
              </div>
            </template>
          </el-select>
        </el-form-item>

        <el-form-item
          v-if="submitForm.change_type !== 'ROLE_CHANGE_REQUEST'"
          label="目标租户编码"
          prop="target_tenant_code"
        >
          <el-select
            v-if="targetTenantOptions.length > 0"
            v-model="submitForm.target_tenant_code"
            filterable
            allow-create
            default-first-option
            placeholder="选择或输入目标租户编码"
            style="width: 100%"
          >
            <el-option
              v-for="t in targetTenantOptions"
              :key="t.code"
              :label="`${t.name} (${t.code})`"
              :value="t.code"
            />
          </el-select>
          <el-input
            v-else
            v-model="submitForm.target_tenant_code"
            placeholder="例如 group_hq 或目标子公司租户编码"
          />
        </el-form-item>

        <el-form-item label="目标角色编码" prop="target_role_codes">
          <el-select
            v-model="submitForm.target_role_codes"
            multiple
            filterable
            allow-create
            default-first-option
            placeholder="选择现有角色或直接输入目标租户角色编码"
            style="width: 100%"
          >
            <el-option v-for="r in roleCodeOptions" :key="r.code" :label="`${r.name} (${r.code})`" :value="r.code" />
          </el-select>
        </el-form-item>

        <el-form-item label="撤出源租户权限">
          <el-switch
            v-model="submitForm.revoke_source_membership"
            :disabled="
              submitForm.change_type === 'DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY' ||
              submitForm.change_type === 'ROLE_CHANGE_REQUEST'
            "
          />
          <span class="form-hint">
            {{
              submitForm.change_type === 'DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY'
                ? '降职/空降场景强制开启，不可关闭'
                : submitForm.change_type === 'ROLE_CHANGE_REQUEST'
                  ? '同租户角色变更不撤出成员身份'
                  : '跨租户调动时推荐开启，防止权限残留'
            }}
          </span>
        </el-form-item>

        <el-form-item label="申请原因" prop="reason">
          <el-input
            v-model="submitForm.reason"
            type="textarea"
            :rows="3"
            placeholder="请清晰说明调动、升职、降职或权限调整的业务依据（不少于 5 个字符）"
          />
        </el-form-item>
      </el-form>

      <template #footer>
        <el-button @click="submitDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="handleSubmit">提交申请</el-button>
      </template>
    </el-dialog>

    <!-- Review (Approve / Reject) Dialog -->
    <el-dialog v-model="reviewDialogVisible" title="人员变更审批决策" width="560px" destroy-on-close>
      <template v-if="reviewTarget">
        <el-descriptions :column="2" border size="small" style="margin-bottom: 14px">
          <el-descriptions-item label="变更类型" :span="2">
            <el-tag :type="CHANGE_TYPE_LABELS[reviewTarget.change_type]?.tag || 'info'" size="small">
              {{ CHANGE_TYPE_LABELS[reviewTarget.change_type]?.label || reviewTarget.change_type }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="目标人员">
            {{ reviewTarget.target_user_name }} ({{ reviewTarget.target_user_email }})
          </el-descriptions-item>
          <el-descriptions-item label="申请人">{{ reviewTarget.requester_name }}</el-descriptions-item>
          <el-descriptions-item label="源租户">{{ reviewTarget.source_tenant_code }}</el-descriptions-item>
          <el-descriptions-item label="目标租户">{{ reviewTarget.target_tenant_code }}</el-descriptions-item>
          <el-descriptions-item label="目标角色" :span="2">
            <el-tag v-for="rc in reviewTarget.target_role_codes" :key="rc" size="small" style="margin-right: 4px">
              {{ rc }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="撤出源身份">
            {{ reviewTarget.revoke_source_membership ? '是（强制撤销源权限）' : '否' }}
          </el-descriptions-item>
          <el-descriptions-item label="提交时间">{{ formatDateTime(reviewTarget.created_at) }}</el-descriptions-item>
          <el-descriptions-item label="申请原因" :span="2">{{ reviewTarget.reason }}</el-descriptions-item>
        </el-descriptions>

        <el-alert
          v-if="reviewTarget.change_type === 'DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY'"
          title="批准后将由后端领域服务原子撤销该人员的全部集团总部权限与跨子公司切换权，立即递增 token_version 并吊销旧会话。"
          type="warning"
          show-icon
          :closable="false"
          style="margin-bottom: 14px"
        />

        <el-form :model="reviewForm" label-width="110px">
          <el-form-item label="审批结论">
            <el-radio-group v-model="reviewForm.decision">
              <el-radio value="APPROVE">批准并立即原子执行</el-radio>
              <el-radio value="REJECT">驳回申请</el-radio>
            </el-radio-group>
          </el-form-item>
          <el-form-item label="审批意见">
            <el-input
              v-model="reviewForm.comment"
              type="textarea"
              :rows="3"
              placeholder="填写审批备注，该意见将写入不可篡改审计日志"
            />
          </el-form-item>
        </el-form>
      </template>

      <template #footer>
        <el-button @click="reviewDialogVisible = false">取消</el-button>
        <el-button
          :type="reviewForm.decision === 'APPROVE' ? 'primary' : 'danger'"
          :loading="reviewing"
          @click="handleReview"
        >
          {{ reviewForm.decision === 'APPROVE' ? '确认批准并执行' : '确认驳回' }}
        </el-button>
      </template>
    </el-dialog>

    <!-- Detail Drawer -->
    <el-drawer v-model="detailVisible" title="人员变更申请详情与审计追踪" size="540px">
      <template v-if="detailRow">
        <el-descriptions :column="1" border size="small">
          <el-descriptions-item label="申请单号"><code>{{ detailRow.id }}</code></el-descriptions-item>
          <el-descriptions-item label="变更类型">
            <el-tag :type="CHANGE_TYPE_LABELS[detailRow.change_type]?.tag || 'info'" size="small">
              {{ CHANGE_TYPE_LABELS[detailRow.change_type]?.label || detailRow.change_type }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="当前状态">
            <el-tag :type="statusTag(detailRow.status)" size="small">{{ statusLabel(detailRow.status) }}</el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="目标员工">
            {{ detailRow.target_user_name }} / {{ detailRow.target_user_email }}
          </el-descriptions-item>
          <el-descriptions-item label="目标员工 UUID">
            <code>{{ detailRow.target_user_id }}</code>
          </el-descriptions-item>
          <el-descriptions-item label="原租户 → 目标租户">
            {{ detailRow.source_tenant_code }} → {{ detailRow.target_tenant_code }}
          </el-descriptions-item>
          <el-descriptions-item label="目标角色">
            <el-tag v-for="rc in detailRow.target_role_codes" :key="rc" size="small" style="margin-right: 4px">
              {{ rc }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="撤出源身份">
            {{ detailRow.revoke_source_membership ? '是' : '否' }}
          </el-descriptions-item>
          <el-descriptions-item label="申请原因">{{ detailRow.reason }}</el-descriptions-item>
          <el-descriptions-item label="申请人">
            {{ detailRow.requester_name }} (<code>{{ formatShortId(detailRow.requested_by) }}</code>)
          </el-descriptions-item>
          <el-descriptions-item label="提交时间">{{ formatDateTime(detailRow.created_at) }}</el-descriptions-item>
          <el-descriptions-item label="审批人">
            {{ detailRow.reviewer_name || '—' }}
          </el-descriptions-item>
          <el-descriptions-item label="审批意见">{{ detailRow.review_comment || '—' }}</el-descriptions-item>
          <el-descriptions-item label="审批时间">{{ formatDateTime(detailRow.reviewed_at) }}</el-descriptions-item>
          <el-descriptions-item label="执行完成时间">{{ formatDateTime(detailRow.executed_at) }}</el-descriptions-item>
        </el-descriptions>

        <div v-if="detailRow.execution_summary" style="margin-top: 16px">
          <div style="font-weight: 600; margin-bottom: 8px; font-size: 13px">后端事务执行回执（Execution Summary）</div>
          <pre class="code-block">{{ JSON.stringify(detailRow.execution_summary, null, 2) }}</pre>
        </div>
      </template>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'
import { extractErrorMessage } from '@/api/client'
import {
  listPersonnelChangesApi,
  listRolesApi,
  listSubsidiariesApi,
  listUsersApi,
  reviewPersonnelChangeApi,
  submitPersonnelChangeApi,
} from '@/api/iam'
import { useAuthStore } from '@/stores/auth'
import type {
  PersonnelChangeSummary,
  PersonnelChangeType,
  RoleSummary,
  SubsidiaryOverviewItem,
  UserSummary,
} from '@/types/iam'
import { CHANGE_TYPE_LABELS, formatDateTime, formatShortId } from '@/utils/format'

const auth = useAuthStore()
const loading = ref(false)
const loadError = ref('')
const requests = ref<PersonnelChangeSummary[]>([])
const tenantUsers = ref<UserSummary[]>([])
const selectedUserCache = ref<UserSummary | null>(null)
const searchingUsers = ref(false)
const userSearchKeyword = ref('')
const userSearchPage = ref(1)
const userSearchTotal = ref(0)
const USER_SEARCH_PAGE_SIZE = 20
let userSearchSeq = 0
const roles = ref<RoleSummary[]>([])
const subsidiaries = ref<SubsidiaryOverviewItem[]>([])

const hasMoreUsers = computed(() => tenantUsers.value.length < userSearchTotal.value)
const selectableUsers = computed(() => {
  if (!selectedUserCache.value) return tenantUsers.value
  const exists = tenantUsers.value.some((u) => u.id === selectedUserCache.value?.id)
  return exists ? tenantUsers.value : [selectedUserCache.value, ...tenantUsers.value]
})

function handleSelectTargetUser(userId: string) {
  const found = selectableUsers.value.find((u) => u.id === userId)
  selectedUserCache.value = found || null
}

async function fetchRemoteUsers(keyword: string, page: number, append: boolean) {
  if (!auth.hasPermission('iam:user:read')) return
  const seq = ++userSearchSeq
  searchingUsers.value = true
  try {
    const trimmed = keyword.trim()
    const res = await listUsersApi({
      keyword: trimmed || undefined,
      page,
      page_size: USER_SEARCH_PAGE_SIZE,
    })
    if (seq !== userSearchSeq) return
    userSearchKeyword.value = trimmed
    userSearchPage.value = res.page
    userSearchTotal.value = res.total
    if (append) {
      const seen = new Set(tenantUsers.value.map((u) => u.id))
      tenantUsers.value = [...tenantUsers.value, ...res.items.filter((u) => !seen.has(u.id))]
    } else {
      tenantUsers.value = res.items
    }
  } finally {
    if (seq === userSearchSeq) {
      searchingUsers.value = false
    }
  }
}

async function handleUserSearch(query: string) {
  await fetchRemoteUsers(query || '', 1, false)
}

async function loadMoreUsers() {
  if (searchingUsers.value || !hasMoreUsers.value) return
  await fetchRemoteUsers(userSearchKeyword.value, userSearchPage.value + 1, true)
}

const statusFilter = ref('')
const typeFilter = ref('')
const searchKeyword = ref('')

const pendingCount = computed(() => requests.value.filter((r) => r.status === 'PENDING').length)
const approvedCount = computed(() => requests.value.filter((r) => r.status === 'APPROVED').length)
const rejectedCount = computed(() => requests.value.filter((r) => r.status === 'REJECTED').length)

const filteredRequests = computed(() => {
  const kw = searchKeyword.value.trim().toLowerCase()
  return requests.value.filter((r) => {
    if (typeFilter.value && r.change_type !== typeFilter.value) return false
    if (!kw) return true
    return (
      r.target_user_name.toLowerCase().includes(kw) ||
      r.target_user_email.toLowerCase().includes(kw) ||
      r.source_tenant_code.toLowerCase().includes(kw) ||
      r.target_tenant_code.toLowerCase().includes(kw) ||
      r.reason.toLowerCase().includes(kw)
    )
  })
})

const targetTenantOptions = computed(() => {
  const opts: Array<{ code: string; name: string }> = []
  if (submitForm.change_type === 'PROMOTE_TO_HQ') {
    opts.push({ code: 'group_hq', name: '集团总部' })
  }
  for (const s of subsidiaries.value) {
    opts.push({ code: s.tenant_code, name: s.name })
  }
  return opts
})

const roleCodeOptions = computed(() => {
  const seen = new Set<string>()
  const list: Array<{ code: string; name: string }> = []
  for (const r of roles.value) {
    seen.add(r.code)
    list.push({ code: r.code, name: r.name })
  }
  const commonDefaults = [
    { code: 'GROUP_HR_APPROVER', name: '集团人事审批官' },
    { code: 'GROUP_AUDITOR', name: '集团内控审计官' },
    { code: 'SUBSIDIARY_HR_LIAISON', name: '子公司人事对接专员' },
    { code: 'FINANCE_APPROVER', name: '财务复核审批员' },
    { code: 'RECON_OPERATOR', name: '对账经办专员' },
  ]
  const restrictedAdminCodes = new Set(['PLATFORM_SUPER_ADMIN', 'GROUP_ADMIN', 'TENANT_ADMIN'])
  for (const d of commonDefaults) {
    if (!seen.has(d.code)) list.push(d)
  }
  return list.filter((item) => !restrictedAdminCodes.has(item.code))
})

function isSelfRequested(row: PersonnelChangeSummary): boolean {
  return Boolean(auth.profile?.user_id && row.requested_by === auth.profile.user_id)
}

function isSelfTarget(row: PersonnelChangeSummary): boolean {
  return Boolean(auth.profile?.user_id && row.target_user_id === auth.profile.user_id)
}

function statusTag(status: string): 'warning' | 'success' | 'danger' | 'info' {
  if (status === 'PENDING') return 'warning'
  if (status === 'APPROVED') return 'success'
  if (status === 'REJECTED') return 'danger'
  return 'info'
}

function statusLabel(status: string): string {
  const map: Record<string, string> = {
    PENDING: '待审批',
    APPROVED: '已通过',
    REJECTED: '已驳回',
    CANCELLED: '已撤销',
  }
  return map[status] || status
}

// Submit dialog
const submitDialogVisible = ref(false)
const submitting = ref(false)
const submitFormRef = ref<FormInstance>()
const submitForm = reactive<{
  change_type: PersonnelChangeType
  target_user_id: string
  target_tenant_code: string
  target_role_codes: string[]
  revoke_source_membership: boolean
  reason: string
}>({
  change_type: 'PROMOTE_TO_HQ',
  target_user_id: '',
  target_tenant_code: 'group_hq',
  target_role_codes: [],
  revoke_source_membership: true,
  reason: '',
})

const submitRules: FormRules = {
  change_type: [{ required: true, message: '请选择变更类型', trigger: 'change' }],
  target_user_id: [{ required: true, message: '请选择目标员工', trigger: 'change' }],
  target_role_codes: [{ required: true, type: 'array', min: 1, message: '请至少选择一个目标角色', trigger: 'change' }],
  reason: [
    { required: true, message: '请填写申请原因', trigger: 'blur' },
    { min: 5, message: '申请原因不少于 5 个字符', trigger: 'blur' },
  ],
}

function handleChangeTypeSwitch(val: PersonnelChangeType) {
  if (val === 'PROMOTE_TO_HQ') {
    submitForm.target_tenant_code = 'group_hq'
    submitForm.revoke_source_membership = true
  } else if (val === 'DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY') {
    submitForm.target_tenant_code = subsidiaries.value[0]?.tenant_code || ''
    submitForm.revoke_source_membership = true
  } else if (val === 'TRANSFER_BETWEEN_SUBSIDIARIES') {
    submitForm.target_tenant_code = ''
    submitForm.revoke_source_membership = true
  } else {
    submitForm.target_tenant_code = auth.profile?.tenant_code || ''
    submitForm.revoke_source_membership = false
  }
}

function openSubmitDialog() {
  submitForm.change_type = auth.isGroupHQ ? 'DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY' : 'PROMOTE_TO_HQ'
  submitForm.target_user_id = ''
  selectedUserCache.value = null
  submitForm.target_role_codes = []
  submitForm.reason = ''
  handleChangeTypeSwitch(submitForm.change_type)
  submitDialogVisible.value = true
  void fetchRemoteUsers('', 1, false)
}

async function handleSubmit() {
  if (!submitFormRef.value) return
  const valid = await submitFormRef.value.validate().catch(() => false)
  if (!valid) return

  submitting.value = true
  try {
    await submitPersonnelChangeApi({
      target_user_id: submitForm.target_user_id,
      change_type: submitForm.change_type,
      target_tenant_code:
        submitForm.change_type === 'ROLE_CHANGE_REQUEST' ? null : submitForm.target_tenant_code.trim() || null,
      target_role_codes: submitForm.target_role_codes,
      revoke_source_membership: submitForm.revoke_source_membership,
      reason: submitForm.reason.trim(),
    })
    ElMessage.success('人员变更申请已提交并写入审计日志')
    submitDialogVisible.value = false
    await loadRequests()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '提交人员变更申请失败'))
  } finally {
    submitting.value = false
  }
}

// Review dialog
const reviewDialogVisible = ref(false)
const reviewing = ref(false)
const reviewTarget = ref<PersonnelChangeSummary | null>(null)
const reviewForm = reactive<{ decision: 'APPROVE' | 'REJECT'; comment: string }>({
  decision: 'APPROVE',
  comment: '',
})

function openReviewDialog(row: PersonnelChangeSummary) {
  reviewTarget.value = row
  reviewForm.decision = 'APPROVE'
  reviewForm.comment = ''
  reviewDialogVisible.value = true
}

async function handleReview() {
  if (!reviewTarget.value) return
  reviewing.value = true
  try {
    await reviewPersonnelChangeApi(reviewTarget.value.id, {
      decision: reviewForm.decision,
      comment: reviewForm.comment.trim() || undefined,
    })
    ElMessage.success(reviewForm.decision === 'APPROVE' ? '已批准并通过后端原子事务生效' : '已驳回该变更申请')
    reviewDialogVisible.value = false
    await loadRequests()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '审批执行失败'))
  } finally {
    reviewing.value = false
  }
}

// Detail drawer
const detailVisible = ref(false)
const detailRow = ref<PersonnelChangeSummary | null>(null)

function openDetail(row: PersonnelChangeSummary) {
  detailRow.value = row
  detailVisible.value = true
}

async function loadRequests() {
  loading.value = true
  loadError.value = ''
  try {
    requests.value = await listPersonnelChangesApi(statusFilter.value || undefined)
  } catch (err) {
    loadError.value = extractErrorMessage(err, '加载人员变更审批列表失败')
  } finally {
    loading.value = false
  }
}

async function loadAll() {
  await loadRequests()
  const tasks: Promise<unknown>[] = []
  if (auth.hasPermission('iam:user:read')) {
    tasks.push(fetchRemoteUsers('', 1, false))
  }
  if (auth.hasPermission('iam:role:read')) {
    tasks.push(
      listRolesApi().then((res) => {
        roles.value = res
      })
    )
  }
  if (auth.hasAnyPermission(['iam:group:switch_subsidiary', 'iam:platform:manage_tenants'])) {
    tasks.push(
      listSubsidiariesApi()
        .then((res) => {
          subsidiaries.value = res
        })
        .catch(() => {
          subsidiaries.value = []
        })
    )
  }
  await Promise.allSettled(tasks)
}

onMounted(() => {
  void loadAll()
})
</script>

<style scoped>
.header-actions {
  display: flex;
  gap: 8px;
}

.toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  margin-bottom: 14px;
}

.cell-main {
  font-weight: 500;
  color: #0f172a;
}

.cell-sub {
  font-size: 12px;
  color: #6b7280;
}

.flow-line {
  display: flex;
  align-items: center;
  gap: 6px;
}

.flow-arrow {
  color: #6b7280;
  font-weight: 600;
}

.tag-wrap {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.form-hint {
  margin-left: 10px;
  font-size: 12px;
  color: #6b7280;
}
</style>
