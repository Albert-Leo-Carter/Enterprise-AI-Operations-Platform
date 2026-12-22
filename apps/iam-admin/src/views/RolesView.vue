<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">角色与 SoD 策略管理</h2>
        <p class="page-subtitle">
          维护 RBAC 角色授权矩阵与静态职责分离（SoD）互斥防线；系统内置角色受保护不可删除，所有授权均在后端强校验
        </p>
      </div>
      <div style="display: flex; gap: 8px">
        <el-button @click="loadAll" icon="Refresh">刷新</el-button>
        <el-button
          v-if="activeTab === 'roles' && auth.hasPermission('iam:role:manage')"
          type="primary"
          icon="Plus"
          @click="openCreateRole"
        >
          新建自定义角色
        </el-button>
        <el-button
          v-if="activeTab === 'sod' && auth.hasPermission('iam:sod:manage')"
          type="primary"
          icon="Plus"
          @click="sodDialog = true"
        >
          新增 SoD 互斥规则
        </el-button>
      </div>
    </div>

    <div class="eaop-card">
      <el-tabs v-model="activeTab">
        <el-tab-pane label="RBAC 角色列表" name="roles">
          <el-table :data="roles" v-loading="loading" stripe>
            <el-table-column prop="code" label="角色编码" width="210">
              <template #default="{ row }"><code>{{ row.code }}</code></template>
            </el-table-column>
            <el-table-column prop="name" label="角色名称" width="180" />
            <el-table-column prop="role_scope" label="作用域" width="120">
              <template #default="{ row }">
                <el-tag size="small" type="info">{{ row.role_scope }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="权限数" width="90">
              <template #default="{ row }">
                <span class="tabular-num">{{ row.permissions.length }}</span>
              </template>
            </el-table-column>
            <el-table-column label="类型 / 可授人类" width="160">
              <template #default="{ row }">
                <el-tag size="small" :type="row.is_system ? 'primary' : 'success'" style="margin-right: 4px">
                  {{ row.is_system ? '系统内置' : '自定义' }}
                </el-tag>
                <el-tag v-if="!row.is_human_assignable" size="small" type="danger">禁授人类</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="description" label="职责说明" min-width="220" show-overflow-tooltip />
            <el-table-column label="操作" width="190" fixed="right">
              <template #default="{ row }">
                <el-button size="small" link type="primary" @click="openPermDrawer(row)">
                  {{ auth.hasPermission('iam:role:manage') && row.code !== 'SYSTEM_AI_AGENT' ? '配置权限' : '查看权限' }}
                </el-button>
                <el-button
                  v-if="auth.hasPermission('iam:role:manage') && !row.is_system"
                  size="small"
                  link
                  type="danger"
                  @click="handleDeleteRole(row)"
                >
                  删除
                </el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <el-tab-pane label="静态职责分离（SoD）策略" name="sod">
          <el-table :data="sodPolicies" v-loading="loading" stripe>
            <el-table-column prop="name" label="策略名称" min-width="220" />
            <el-table-column prop="rule_type" label="规则类型" width="210">
              <template #default="{ row }">
                <el-tag size="small" type="warning">{{ row.rule_type }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="left_code" label="互斥项 A" min-width="180">
              <template #default="{ row }"><code>{{ row.left_code }}</code></template>
            </el-table-column>
            <el-table-column prop="right_code" label="互斥项 B" min-width="180">
              <template #default="{ row }"><code>{{ row.right_code }}</code></template>
            </el-table-column>
            <el-table-column prop="enforcement" label="执行模式" width="100">
              <template #default="{ row }">
                <el-tag size="small" :type="row.enforcement === 'BLOCK' ? 'danger' : 'warning'">
                  {{ row.enforcement }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column v-if="auth.hasPermission('iam:sod:manage')" label="操作" width="90">
              <template #default="{ row }">
                <el-button size="small" link type="danger" @click="handleDeleteSod(row)">删除</el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>
      </el-tabs>
    </div>

    <!-- 新建角色对话框 -->
    <el-dialog v-model="roleDialog" title="新建自定义角色" width="540px">
      <el-form :model="roleForm" label-width="96px">
        <el-form-item label="角色编码" required>
          <el-input v-model.trim="roleForm.code" placeholder="大写字母+下划线，如 FIN_VIEWER" />
        </el-form-item>
        <el-form-item label="角色名称" required>
          <el-input v-model.trim="roleForm.name" placeholder="如 财务只读专员" />
        </el-form-item>
        <el-form-item label="职责描述">
          <el-input v-model="roleForm.description" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label="初始权限">
          <el-select v-model="roleForm.permission_codes" multiple filterable style="width: 100%" placeholder="选择授予权限（受最小权限校验）">
            <el-option v-for="p in permissions" :key="p.code" :label="`${p.code} — ${p.name}`" :value="p.code" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="roleDialog = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitCreateRole">创建角色</el-button>
      </template>
    </el-dialog>

    <!-- 角色权限授权抽屉 -->
    <el-drawer v-model="permDrawer" :title="`角色权限配置：${activeRole?.name || ''} (${activeRole?.code || ''})`" size="520px">
      <div v-if="activeRole">
        <el-alert
          v-if="activeRole.code === 'SYSTEM_AI_AGENT'"
          title="SYSTEM_AI_AGENT 属于 AI 只读取证安全护栏角色，权限不可更改"
          type="warning"
          show-icon
          :closable="false"
          style="margin-bottom: 12px"
        />
        <el-checkbox-group
          v-model="editingPerms"
          :disabled="!auth.hasPermission('iam:role:manage') || activeRole.code === 'SYSTEM_AI_AGENT'"
          style="display: flex; flex-direction: column; gap: 8px"
        >
          <el-checkbox v-for="p in permissions" :key="p.code" :value="p.code">
            <code>{{ p.code }}</code> — {{ p.name }}
            <el-tag v-if="p.is_sensitive" size="small" type="danger" style="margin-left: 4px">高敏</el-tag>
          </el-checkbox>
        </el-checkbox-group>
        <div
          v-if="auth.hasPermission('iam:role:manage') && activeRole.code !== 'SYSTEM_AI_AGENT'"
          style="margin-top: 20px; display: flex; justify-content: flex-end; gap: 8px"
        >
          <el-button @click="permDrawer = false">取消</el-button>
          <el-button type="primary" :loading="saving" @click="submitRolePermissions">保存权限变更</el-button>
        </div>
      </div>
    </el-drawer>

    <!-- 新增 SoD 规则对话框 -->
    <el-dialog v-model="sodDialog" title="新增静态 SoD 互斥规则" width="500px">
      <el-form :model="sodForm" label-width="96px">
        <el-form-item label="规则名称" required>
          <el-input v-model.trim="sodForm.name" placeholder="如 对账操作员不得兼任高级审批" />
        </el-form-item>
        <el-form-item label="规则类型">
          <el-select v-model="sodForm.rule_type" style="width: 100%">
            <el-option label="角色互斥 (MUTUALLY_EXCLUSIVE_ROLES)" value="MUTUALLY_EXCLUSIVE_ROLES" />
            <el-option label="权限互斥 (MUTUALLY_EXCLUSIVE_PERMS)" value="MUTUALLY_EXCLUSIVE_PERMS" />
          </el-select>
        </el-form-item>
        <el-form-item label="互斥项 A" required>
          <el-input v-model.trim="sodForm.left_code" placeholder="角色码或权限码" />
        </el-form-item>
        <el-form-item label="互斥项 B" required>
          <el-input v-model.trim="sodForm.right_code" placeholder="角色码或权限码" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="sodDialog = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitCreateSod">创建策略</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { extractErrorMessage } from '@/api/client'
import {
  createRoleApi,
  createSodPolicyApi,
  deleteRoleApi,
  deleteSodPolicyApi,
  listPermissionsApi,
  listRolesApi,
  listSodPoliciesApi,
  replaceRolePermissionsApi,
} from '@/api/iam'
import type { PermissionSummary, RoleSummary, SodPolicySummary } from '@/types/iam'

const auth = useAuthStore()

const activeTab = ref('roles')
const loading = ref(false)
const saving = ref(false)
const roles = ref<RoleSummary[]>([])
const permissions = ref<PermissionSummary[]>([])
const sodPolicies = ref<SodPolicySummary[]>([])

const roleDialog = ref(false)
const roleForm = reactive({
  code: '',
  name: '',
  description: '',
  permission_codes: [] as string[],
})

const permDrawer = ref(false)
const activeRole = ref<RoleSummary | null>(null)
const editingPerms = ref<string[]>([])

const sodDialog = ref(false)
const sodForm = reactive({
  name: '',
  rule_type: 'MUTUALLY_EXCLUSIVE_ROLES' as 'MUTUALLY_EXCLUSIVE_ROLES' | 'MUTUALLY_EXCLUSIVE_PERMS',
  left_code: '',
  right_code: '',
})

async function loadAll() {
  loading.value = true
  try {
    const [r, p, s] = await Promise.all([listRolesApi(), listPermissionsApi(), listSodPoliciesApi()])
    roles.value = r
    permissions.value = p
    sodPolicies.value = s
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '加载角色与权限数据失败'))
  } finally {
    loading.value = false
  }
}

function openCreateRole() {
  roleForm.code = ''
  roleForm.name = ''
  roleForm.description = ''
  roleForm.permission_codes = []
  roleDialog.value = true
}

async function submitCreateRole() {
  if (!roleForm.code || !roleForm.name) {
    ElMessage.warning('请填写角色编码和名称')
    return
  }
  saving.value = true
  try {
    await createRoleApi({
      code: roleForm.code.toUpperCase(),
      name: roleForm.name,
      description: roleForm.description || undefined,
      permission_codes: roleForm.permission_codes,
    })
    ElMessage.success('自定义角色创建成功')
    roleDialog.value = false
    await loadAll()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '创建角色失败'))
  } finally {
    saving.value = false
  }
}

function openPermDrawer(role: RoleSummary) {
  activeRole.value = role
  editingPerms.value = [...role.permissions]
  permDrawer.value = true
}

async function submitRolePermissions() {
  if (!activeRole.value) return
  saving.value = true
  try {
    await replaceRolePermissionsApi(activeRole.value.id, editingPerms.value)
    ElMessage.success('角色权限已更新，关联缓存已失效并写入审计日志')
    permDrawer.value = false
    await loadAll()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '更新角色权限失败'))
  } finally {
    saving.value = false
  }
}

async function handleDeleteRole(role: RoleSummary) {
  try {
    await ElMessageBox.confirm(`确认删除自定义角色「${role.name}」？`, '删除确认', { type: 'warning' })
  } catch {
    return
  }
  try {
    await deleteRoleApi(role.id)
    ElMessage.success('角色已删除')
    await loadAll()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '删除角色失败'))
  }
}

async function submitCreateSod() {
  if (!sodForm.name || !sodForm.left_code || !sodForm.right_code) {
    ElMessage.warning('请完整填写 SoD 规则信息')
    return
  }
  saving.value = true
  try {
    await createSodPolicyApi({
      ...sodForm,
      enforcement: 'BLOCK',
    })
    ElMessage.success('SoD 互斥规则创建成功')
    sodDialog.value = false
    await loadAll()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '创建 SoD 规则失败'))
  } finally {
    saving.value = false
  }
}

async function handleDeleteSod(pol: SodPolicySummary) {
  try {
    await ElMessageBox.confirm(`确认删除 SoD 规则「${pol.name}」？`, '删除确认', { type: 'warning' })
  } catch {
    return
  }
  try {
    await deleteSodPolicyApi(pol.id)
    ElMessage.success('已删除 SoD 规则')
    await loadAll()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '删除失败'))
  }
}

onMounted(loadAll)
</script>
