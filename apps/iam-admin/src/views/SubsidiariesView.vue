<template>
  <div v-loading="loading">
    <div class="page-header">
      <div>
        <h2 class="page-title">{{ auth.isPlatform ? '集团多租户与子公司管理' : '下属子公司管理与监管视角' }}</h2>
        <p class="page-subtitle">
          仅集团总部授权人员或平台超管可访问；集团总部可通过无感切换进入子公司只读监管视角，子公司间物理隔离零越权
        </p>
      </div>
      <div style="display: flex; gap: 8px">
        <el-button @click="loadData" icon="Refresh">刷新</el-button>
        <el-button
          v-if="auth.hasPermission('iam:platform:manage_tenants')"
          type="primary"
          icon="Plus"
          @click="createDialog = true"
        >
          新建集团/子公司租户
        </el-button>
      </div>
    </div>

    <!-- 集团总部视图：下属子公司实时列表 + 一键进入只读监管 -->
    <div v-if="!auth.isPlatform" class="eaop-card">
      <el-table :data="subsidiaries" stripe>
        <el-table-column prop="name" label="子公司名称" min-width="180" />
        <el-table-column prop="tenant_code" label="租户编码" min-width="170">
          <template #default="{ row }"><code>{{ row.tenant_code }}</code></template>
        </el-table-column>
        <el-table-column prop="status" label="状态" width="100">
          <template #default="{ row }">
            <el-tag size="small" :type="row.status === 'ACTIVE' ? 'success' : 'danger'">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="成员 / 活跃" width="120">
          <template #default="{ row }">
            <span class="tabular-num">{{ row.user_count }} / {{ row.active_user_count }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="org_count" label="组织数" width="90" />
        <el-table-column prop="pending_personnel_changes" label="待审批变更" width="110">
          <template #default="{ row }">
            <el-tag size="small" :type="row.pending_personnel_changes > 0 ? 'warning' : 'info'">
              {{ row.pending_personnel_changes }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="开通应用" min-width="160">
          <template #default="{ row }">
            <el-tag v-for="a in row.enabled_apps" :key="a" size="small" style="margin-right: 4px">{{ a }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="监管操作" width="160" fixed="right">
          <template #default="{ row }">
            <el-button
              size="small"
              type="primary"
              plain
              :disabled="row.status !== 'ACTIVE'"
              :loading="switchingCode === row.tenant_code"
              @click="enterSupervisoryView(row.tenant_code)"
            >
              进入只读监管
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!loading && subsidiaries.length === 0" description="当前集团总部下暂无关联子公司" />
    </div>

    <!-- 平台控制面视图：全部三级租户生命周期治理 -->
    <div v-else class="eaop-card">
      <el-table :data="platformTenants" stripe>
        <el-table-column prop="name" label="租户名称" min-width="180" />
        <el-table-column prop="tenant_code" label="租户编码" min-width="170">
          <template #default="{ row }"><code>{{ row.tenant_code }}</code></template>
        </el-table-column>
        <el-table-column prop="tenant_type" label="租户层级" width="120">
          <template #default="{ row }">
            <el-tag size="small" :type="TENANT_TYPE_LABELS[row.tenant_type]?.tag || 'info'">
              {{ TENANT_TYPE_LABELS[row.tenant_type]?.label || row.tenant_type }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="status" label="状态" width="110">
          <template #default="{ row }">
            <el-tag size="small" :type="row.status === 'ACTIVE' ? 'success' : 'warning'">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="已开通应用" min-width="170">
          <template #default="{ row }">
            <el-tag v-for="a in row.enabled_apps" :key="a" size="small" style="margin-right: 4px">{{ a }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="created_at" label="创建时间" width="170">
          <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="治理操作" width="140" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="!row.is_system_tenant"
              size="small"
              :type="row.status === 'ACTIVE' ? 'warning' : 'success'"
              plain
              @click="toggleTenantStatus(row)"
            >
              {{ row.status === 'ACTIVE' ? '冻结租户' : '恢复启用' }}
            </el-button>
            <span v-else style="font-size: 12px; color: #94a3b8">系统保留</span>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 新建租户对话框（仅 PLATFORM_SUPER_ADMIN） -->
    <el-dialog v-model="createDialog" title="新建集团总部 / 子公司租户" width="520px">
      <el-form :model="form" label-width="110px">
        <el-form-item label="租户类型">
          <el-radio-group v-model="form.tenant_type">
            <el-radio value="SUBSIDIARY">子公司（SUBSIDIARY）</el-radio>
            <el-radio value="GROUP_HQ">集团总部（GROUP_HQ）</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="form.tenant_type === 'SUBSIDIARY'" label="所属集团总部">
          <el-select v-model="form.parent_tenant_id" clearable placeholder="选择所属集团总部" style="width: 100%">
            <el-option
              v-for="hq in platformTenants.filter((t) => t.tenant_type === 'GROUP_HQ')"
              :key="hq.id"
              :label="`${hq.name} (${hq.tenant_code})`"
              :value="hq.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="租户编码" required>
          <el-input v-model.trim="form.tenant_code" placeholder="如 sub_east_cn" />
        </el-form-item>
        <el-form-item label="租户名称" required>
          <el-input v-model.trim="form.tenant_name" placeholder="如 华东电商子公司" />
        </el-form-item>
        <el-form-item label="初始管理员邮箱" required>
          <el-input v-model.trim="form.admin_email" placeholder="admin@sub-east.example.com" />
        </el-form-item>
        <el-form-item label="初始管理员姓名" required>
          <el-input v-model.trim="form.admin_name" placeholder="管理员姓名" />
        </el-form-item>
        <el-form-item label="初始密码" required>
          <el-input v-model="form.admin_password" type="password" show-password placeholder="至少 8 位含大小写及数字" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createDialog = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitCreateTenant">创建并初始化</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { extractErrorMessage } from '@/api/client'
import { createTenantApi, listSubsidiariesApi, listTenantsApi, updateTenantStatusApi } from '@/api/iam'
import type { SubsidiaryOverviewItem, TenantSummary } from '@/types/iam'
import { formatDateTime, TENANT_TYPE_LABELS } from '@/utils/format'

const router = useRouter()
const auth = useAuthStore()

const loading = ref(false)
const saving = ref(false)
const switchingCode = ref('')
const subsidiaries = ref<SubsidiaryOverviewItem[]>([])
const platformTenants = ref<TenantSummary[]>([])
const createDialog = ref(false)

const form = reactive({
  tenant_type: 'SUBSIDIARY' as 'GROUP_HQ' | 'SUBSIDIARY',
  parent_tenant_id: null as string | null,
  tenant_code: '',
  tenant_name: '',
  admin_email: '',
  admin_name: '',
  admin_password: '',
})

async function loadData() {
  if (!auth.isAuthenticated) return
  if (!auth.isPlatform && !auth.hasPermission('iam:group:switch_subsidiary')) {
    return
  }
  loading.value = true
  try {
    if (auth.isPlatform) {
      const res = await listTenantsApi({ page: 1, page_size: 100 })
      platformTenants.value = res.items
    } else {
      subsidiaries.value = await listSubsidiariesApi()
    }
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '加载子公司列表失败'))
  } finally {
    loading.value = false
  }
}

async function enterSupervisoryView(code: string) {
  switchingCode.value = code
  try {
    await auth.switchTenant(code)
    ElMessage.success(`已切换至子公司「${auth.profile?.tenant_name}」只读监管视图`)
    await router.replace('/dashboard')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '切换监管视角失败'))
  } finally {
    switchingCode.value = ''
  }
}

async function toggleTenantStatus(row: TenantSummary) {
  const nextStatus = row.status === 'ACTIVE' ? 'SUSPENDED' : 'ACTIVE'
  try {
    await ElMessageBox.confirm(`确认将租户「${row.name}」状态切换为 ${nextStatus}？`, '状态变更确认', {
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await updateTenantStatusApi(row.id, nextStatus)
    ElMessage.success('租户状态已更新')
    await loadData()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '更新状态失败'))
  }
}

async function submitCreateTenant() {
  if (!form.tenant_code || !form.tenant_name || !form.admin_email || !form.admin_password) {
    ElMessage.warning('请完整填写租户及初始管理员信息')
    return
  }
  saving.value = true
  try {
    await createTenantApi({
      tenant_code: form.tenant_code,
      tenant_name: form.tenant_name,
      tenant_type: form.tenant_type,
      parent_tenant_id: form.tenant_type === 'SUBSIDIARY' ? form.parent_tenant_id : null,
      admin_email: form.admin_email,
      admin_name: form.admin_name || '租户管理员',
      admin_password: form.admin_password,
      enabled_app_codes: ['eaop_iam', 'reconcilex'],
    })
    ElMessage.success('租户初始化完成（已自动创建根组织、标准角色模板与 SoD 策略）')
    createDialog.value = false
    await loadData()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '创建租户失败'))
  } finally {
    saving.value = false
  }
}

onMounted(loadData)
</script>
