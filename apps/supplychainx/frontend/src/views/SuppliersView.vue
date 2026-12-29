<template>
  <div class="scx-page">
    <div class="scx-page-header">
      <div>
        <h2 class="scx-page-title">供应商主数据治理</h2>
        <p class="scx-page-subtitle">档案维护、资质评分与风险分级、状态机防线（停用/拉黑实时阻断采购下单与审批）</p>
      </div>
      <el-button
        type="primary"
        :disabled="!auth.canWrite('scx:supplier:manage')"
        data-testid="create-supplier-btn"
        @click="openCreateDialog"
      >
        新增供应商
      </el-button>
    </div>

    <div class="scx-kpi-grid">
      <div class="scx-kpi-card">
        <div class="scx-kpi-label">供应商总数</div>
        <div class="scx-kpi-value">{{ suppliers.length }}</div>
      </div>
      <div class="scx-kpi-card">
        <div class="scx-kpi-label">合作中 (ACTIVE)</div>
        <div class="scx-kpi-value">{{ activeCount }}</div>
      </div>
      <div class="scx-kpi-card">
        <div class="scx-kpi-label">高/极高风险</div>
        <div class="scx-kpi-value">{{ highRiskCount }}</div>
      </div>
      <div class="scx-kpi-card">
        <div class="scx-kpi-label">已拉黑 / 停用</div>
        <div class="scx-kpi-value">{{ blockedCount }}</div>
      </div>
    </div>

    <div class="scx-card">
      <div class="scx-toolbar">
        <el-select v-model="filters.status" placeholder="按状态筛选" clearable style="width: 160px" @change="loadSuppliers">
          <el-option label="待审核 (PENDING_REVIEW)" value="PENDING_REVIEW" />
          <el-option label="合作中 (ACTIVE)" value="ACTIVE" />
          <el-option label="已暂停 (SUSPENDED)" value="SUSPENDED" />
          <el-option label="已拉黑 (BLACKLISTED)" value="BLACKLISTED" />
          <el-option label="已停用 (DEACTIVATED)" value="DEACTIVATED" />
        </el-select>

        <el-select v-model="filters.risk_tier" placeholder="按风险分级筛选" clearable style="width: 150px" @change="loadSuppliers">
          <el-option label="LOW" value="LOW" />
          <el-option label="MEDIUM" value="MEDIUM" />
          <el-option label="HIGH" value="HIGH" />
          <el-option label="CRITICAL" value="CRITICAL" />
        </el-select>

        <el-button :loading="loading" @click="loadSuppliers">刷新</el-button>
      </div>

      <el-alert v-if="loadError" type="error" :title="loadError" show-icon :closable="false" style="margin-bottom: 12px" />

      <div class="scx-table-scroll">
        <el-table v-if="suppliers.length > 0 || loading" v-loading="loading" :data="suppliers" stripe border>
          <el-table-column prop="supplier_code" label="供应商编码" min-width="130">
            <template #default="{ row }">
              <span class="scx-mono">{{ row.supplier_code }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="name" label="供应商名称" min-width="160" />
          <el-table-column prop="category" label="分类" width="120" />
          <el-table-column prop="status" label="状态" width="140">
            <template #default="{ row }">
              <el-tag :type="statusTagType(row.status)" size="small">{{ row.status }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="qualification_score" label="资质评分" width="100" align="right">
            <template #default="{ row }">
              <span class="scx-mono">{{ formatDecimal(row.qualification_score, 2, 2) }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="risk_tier" label="风险分级" width="110">
            <template #default="{ row }">
              <el-tag :type="riskTagType(row.risk_tier)" size="small" effect="plain">{{ row.risk_tier }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="default_currency" label="默认币种" width="90" />
          <el-table-column prop="country_code" label="国家/地区" width="95" />
          <el-table-column label="操作" width="230" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="openDetailDrawer(row)">详情</el-button>
              <el-button
                link
                type="primary"
                size="small"
                :disabled="!auth.canWrite('scx:supplier:manage')"
                @click="openQualDialog(row)"
              >
                资质评分
              </el-button>
              <el-button
                link
                type="warning"
                size="small"
                :disabled="!auth.canWrite('scx:supplier:manage') || allowedTargets(row.status).length === 0"
                @click="openStatusDialog(row)"
              >
                状态变更
              </el-button>
            </template>
          </el-table-column>
        </el-table>
        <el-empty v-else description="暂无供应商主数据" />
      </div>
    </div>

    <!-- Detail Drawer with Race-Condition Guard -->
    <el-drawer v-model="drawer.visible.value" title="供应商主数据详情" size="min(520px, 94vw)" @close="drawer.close()">
      <div v-loading="drawer.loading.value">
        <el-alert v-if="drawer.errorMessage.value" type="error" :title="drawer.errorMessage.value" show-icon :closable="false" />
        <template v-else-if="drawer.data.value">
          <el-alert
            v-if="drawer.data.value.status !== 'ACTIVE'"
            type="warning"
            show-icon
            :closable="false"
            style="margin-bottom: 14px"
            :title="`采购阻断提示：当前状态为 ${drawer.data.value.status}，系统将在新建、提交及审批通过采购订单时实时拦截（409 SCX_SUPPLIER_BLOCKED）。`"
          />
          <el-descriptions :column="1" border size="small">
            <el-descriptions-item label="供应商 ID">
              <span class="scx-mono">{{ drawer.data.value.id }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="供应商编码">{{ drawer.data.value.supplier_code }}</el-descriptions-item>
            <el-descriptions-item label="名称">{{ drawer.data.value.name }}</el-descriptions-item>
            <el-descriptions-item label="状态">
              <el-tag :type="statusTagType(drawer.data.value.status)" size="small">{{ drawer.data.value.status }}</el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="资质评分 / 风险分级">
              <span class="scx-mono">{{ drawer.data.value.qualification_score }}</span>
              <el-tag :type="riskTagType(drawer.data.value.risk_tier)" size="small" style="margin-left: 8px">
                {{ drawer.data.value.risk_tier }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="默认币种 / 国家">
              {{ drawer.data.value.default_currency }} / {{ drawer.data.value.country_code }}
            </el-descriptions-item>
            <el-descriptions-item label="联系人">{{ drawer.data.value.contact_name || '—' }}</el-descriptions-item>
            <el-descriptions-item label="联系邮箱">{{ drawer.data.value.contact_email || '—' }}</el-descriptions-item>
            <el-descriptions-item label="联系电话">{{ drawer.data.value.contact_phone || '—' }}</el-descriptions-item>
            <el-descriptions-item v-if="drawer.data.value.blacklist_reason" label="拉黑原因">
              {{ drawer.data.value.blacklist_reason }}
            </el-descriptions-item>
            <el-descriptions-item v-if="drawer.data.value.blacklisted_at" label="拉黑时间">
              {{ formatDateTime(drawer.data.value.blacklisted_at) }}
            </el-descriptions-item>
            <el-descriptions-item v-if="drawer.data.value.deactivated_at" label="停用时间">
              {{ formatDateTime(drawer.data.value.deactivated_at) }}
            </el-descriptions-item>
            <el-descriptions-item label="创建时间">{{ formatDateTime(drawer.data.value.created_at) }}</el-descriptions-item>
          </el-descriptions>
        </template>
      </div>
    </el-drawer>

    <!-- Create Supplier Dialog -->
    <el-dialog v-model="createVisible" title="新增供应商档案" width="min(560px, 94vw)">
      <el-form :model="createForm" label-position="top">
        <el-row :gutter="12">
          <el-col :xs="24" :sm="12">
            <el-form-item label="供应商编码" required>
              <el-input v-model="createForm.supplier_code" placeholder="如 SUP-CN-001" data-testid="sup-code-input" />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="12">
            <el-form-item label="供应商名称" required>
              <el-input v-model="createForm.name" placeholder="请输入企业全称" data-testid="sup-name-input" />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="12">
            <el-form-item label="品类">
              <el-input v-model="createForm.category" placeholder="如 SEMICONDUCTOR" />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="12">
            <el-form-item label="初始状态">
              <el-select v-model="createForm.status" style="width: 100%">
                <el-option label="ACTIVE" value="ACTIVE" />
                <el-option label="PENDING_REVIEW" value="PENDING_REVIEW" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="8">
            <el-form-item label="资质评分 (0-100)">
              <el-input v-model="createForm.qualification_score" placeholder="85.00" />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="8">
            <el-form-item label="风险分级">
              <el-select v-model="createForm.risk_tier" style="width: 100%">
                <el-option label="LOW" value="LOW" />
                <el-option label="MEDIUM" value="MEDIUM" />
                <el-option label="HIGH" value="HIGH" />
                <el-option label="CRITICAL" value="CRITICAL" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="8">
            <el-form-item label="默认币种">
              <el-select v-model="createForm.default_currency" style="width: 100%">
                <el-option label="CNY" value="CNY" />
                <el-option label="USD" value="USD" />
                <el-option label="EUR" value="EUR" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="12">
            <el-form-item label="国家/地区代码">
              <el-input v-model="createForm.country_code" placeholder="CN" />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="12">
            <el-form-item label="联系人">
              <el-input v-model="createForm.contact_name" />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="12">
            <el-form-item label="联系邮箱">
              <el-input v-model="createForm.contact_email" />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="12">
            <el-form-item label="联系电话">
              <el-input v-model="createForm.contact_phone" />
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" data-testid="sup-create-confirm" @click="submitCreate">
          确认创建
        </el-button>
      </template>
    </el-dialog>

    <!-- Update Qualification Dialog -->
    <el-dialog v-model="qualVisible" title="更新供应商资质评分" width="min(440px, 94vw)">
      <el-form :model="qualForm" label-position="top">
        <el-form-item label="资质评分 (0.00 - 100.00)" required>
          <el-input v-model="qualForm.qualification_score" />
        </el-form-item>
        <el-form-item label="风险分级（留空则按评分自动映射）">
          <el-select v-model="qualForm.risk_tier" clearable style="width: 100%">
            <el-option label="LOW" value="LOW" />
            <el-option label="MEDIUM" value="MEDIUM" />
            <el-option label="HIGH" value="HIGH" />
            <el-option label="CRITICAL" value="CRITICAL" />
          </el-select>
        </el-form-item>
        <el-form-item label="评估说明">
          <el-input v-model="qualForm.reason" type="textarea" :rows="2" placeholder="例如：季度交付准时率提升" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="qualVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitQualification">保存评分</el-button>
      </template>
    </el-dialog>

    <!-- Status Transition Dialog -->
    <el-dialog v-model="statusVisible" title="供应商状态变更" width="min(460px, 94vw)">
      <el-alert
        v-if="statusForm.target_status === 'BLACKLISTED' || statusForm.target_status === 'DEACTIVATED'"
        type="error"
        show-icon
        :closable="false"
        style="margin-bottom: 14px"
        title="不可逆风控警告：拉黑 (BLACKLISTED) 或停用 (DEACTIVATED) 后不可直接回退至 ACTIVE，并将实时阻断所有采购单新建、提交与审批通过！"
      />
      <el-form :model="statusForm" label-position="top">
        <el-form-item label="目标状态" required>
          <el-select v-model="statusForm.target_status" style="width: 100%">
            <el-option
              v-for="st in currentAllowedTargets"
              :key="st"
              :label="st"
              :value="st"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="变更原因（必填，至少 2 字符）" required>
          <el-input v-model="statusForm.reason" type="textarea" :rows="3" placeholder="请输入合规审计原因" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="statusVisible = false">取消</el-button>
        <el-button type="danger" :loading="submitting" @click="submitStatusTransition">执行状态变更</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { useDrawerGuard } from '@/composables/useDrawerGuard'
import {
  createSupplierApi,
  getSupplierApi,
  listSuppliersApi,
  transitionSupplierStatusApi,
  updateSupplierQualificationApi,
} from '@/api/scx'
import { extractErrorMessage } from '@/api/client'
import type { RiskTier, SupplierItem, SupplierStatus } from '@/types/scx'
import { ALLOWED_SUPPLIER_TRANSITIONS, formatDateTime, formatDecimal } from '@/utils/format'

const auth = useAuthStore()
const drawer = useDrawerGuard<SupplierItem>()

const suppliers = ref<SupplierItem[]>([])
const loading = ref(false)
const submitting = ref(false)
const loadError = ref('')

const filters = reactive({
  status: '',
  risk_tier: '',
})

const activeCount = computed(() => suppliers.value.filter((s) => s.status === 'ACTIVE').length)
const highRiskCount = computed(() =>
  suppliers.value.filter((s) => s.risk_tier === 'HIGH' || s.risk_tier === 'CRITICAL').length
)
const blockedCount = computed(() =>
  suppliers.value.filter((s) => s.status === 'BLACKLISTED' || s.status === 'DEACTIVATED').length
)

function statusTagType(status: SupplierStatus | string): 'success' | 'warning' | 'danger' | 'info' {
  if (status === 'ACTIVE') return 'success'
  if (status === 'PENDING_REVIEW' || status === 'SUSPENDED') return 'warning'
  if (status === 'BLACKLISTED') return 'danger'
  return 'info'
}

function riskTagType(tier: RiskTier | string): 'success' | 'warning' | 'danger' | 'info' {
  if (tier === 'LOW') return 'success'
  if (tier === 'MEDIUM') return 'warning'
  if (tier === 'HIGH' || tier === 'CRITICAL') return 'danger'
  return 'info'
}

function allowedTargets(status: SupplierStatus): SupplierStatus[] {
  return ALLOWED_SUPPLIER_TRANSITIONS[status] || []
}

async function loadSuppliers(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    suppliers.value = await listSuppliersApi({
      status: filters.status || undefined,
      risk_tier: filters.risk_tier || undefined,
    })
  } catch (err) {
    loadError.value = extractErrorMessage(err, '加载供应商列表失败')
  } finally {
    loading.value = false
  }
}

function openDetailDrawer(row: SupplierItem): void {
  void drawer.openWith(
    (signal) => getSupplierApi(row.id, signal),
    (err) => extractErrorMessage(err, '加载供应商详情失败')
  )
}

// Create dialog
const createVisible = ref(false)
const createForm = reactive({
  supplier_code: '',
  name: '',
  category: 'GENERAL',
  status: 'ACTIVE' as 'ACTIVE' | 'PENDING_REVIEW',
  qualification_score: '85.00',
  risk_tier: 'LOW' as RiskTier,
  country_code: 'CN',
  default_currency: 'CNY',
  contact_name: '',
  contact_email: '',
  contact_phone: '',
  bank_account: '',
})

function openCreateDialog(): void {
  createForm.supplier_code = ''
  createForm.name = ''
  createForm.category = 'GENERAL'
  createForm.status = 'ACTIVE'
  createForm.qualification_score = '85.00'
  createForm.risk_tier = 'LOW'
  createForm.country_code = 'CN'
  createForm.default_currency = 'CNY'
  createForm.contact_name = ''
  createForm.contact_email = ''
  createForm.contact_phone = ''
  createForm.bank_account = ''
  createVisible.value = true
}

async function submitCreate(): Promise<void> {
  if (!createForm.supplier_code.trim() || !createForm.name.trim()) {
    ElMessage.warning('请填写供应商编码与名称')
    return
  }
  submitting.value = true
  try {
    await createSupplierApi({ ...createForm })
    ElMessage.success('供应商档案创建成功')
    createVisible.value = false
    await loadSuppliers()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '创建供应商失败'))
  } finally {
    submitting.value = false
  }
}

// Qualification dialog
const qualVisible = ref(false)
const activeSupplierId = ref('')
const qualForm = reactive({
  qualification_score: '80.00',
  risk_tier: '' as RiskTier | '',
  reason: '',
})

function openQualDialog(row: SupplierItem): void {
  activeSupplierId.value = row.id
  qualForm.qualification_score = row.qualification_score
  qualForm.risk_tier = row.risk_tier
  qualForm.reason = ''
  qualVisible.value = true
}

async function submitQualification(): Promise<void> {
  submitting.value = true
  try {
    await updateSupplierQualificationApi(activeSupplierId.value, {
      qualification_score: qualForm.qualification_score,
      risk_tier: qualForm.risk_tier || undefined,
      reason: qualForm.reason,
    })
    ElMessage.success('资质评分更新成功')
    qualVisible.value = false
    await loadSuppliers()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '更新资质评分失败'))
  } finally {
    submitting.value = false
  }
}

// Status transition dialog with mandatory double confirmation for destructive states
const statusVisible = ref(false)
const statusTargetSupplier = ref<SupplierItem | null>(null)
const currentAllowedTargets = computed(() =>
  statusTargetSupplier.value ? allowedTargets(statusTargetSupplier.value.status) : []
)
const statusForm = reactive({
  target_status: '' as SupplierStatus | '',
  reason: '',
})

function openStatusDialog(row: SupplierItem): void {
  statusTargetSupplier.value = row
  const targets = allowedTargets(row.status)
  statusForm.target_status = targets[0] || ''
  statusForm.reason = ''
  statusVisible.value = true
}

async function submitStatusTransition(): Promise<void> {
  if (!statusTargetSupplier.value || !statusForm.target_status) return
  if (statusForm.reason.trim().length < 2) {
    ElMessage.warning('请填写至少 2 个字符的变更原因')
    return
  }

  const target = statusForm.target_status
  if (target === 'SUSPENDED' || target === 'BLACKLISTED' || target === 'DEACTIVATED') {
    try {
      await ElMessageBox.confirm(
        `确认将供应商 [${statusTargetSupplier.value.supplier_code}] 变更状态为 ${target}？` +
          (target === 'BLACKLISTED' || target === 'DEACTIVATED'
            ? ' 该操作不可直接回退至 ACTIVE，并将实时阻断所有采购订单新建、提交与审批通过。'
            : ' 暂停期间将阻断采购订单流转。'),
        '高危风控操作二次确认',
        {
          confirmButtonText: '确认执行',
          cancelButtonText: '取消',
          type: 'warning',
        }
      )
    } catch {
      return
    }
  }

  submitting.value = true
  try {
    await transitionSupplierStatusApi(statusTargetSupplier.value.id, {
      target_status: target,
      reason: statusForm.reason.trim(),
    })
    ElMessage.success(`供应商状态已变更为 ${target}`)
    statusVisible.value = false
    await loadSuppliers()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '供应商状态变更失败'))
  } finally {
    submitting.value = false
  }
}

onMounted(() => {
  void loadSuppliers()
})
</script>
