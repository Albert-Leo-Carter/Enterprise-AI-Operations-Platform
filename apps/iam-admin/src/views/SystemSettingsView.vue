<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">系统配置与个人安全</h2>
        <p class="page-subtitle">
          管理当前租户安全策略、查看 RS256 JWKS 公钥发现端点、接入应用列表，以及管理本人密码与在线会话设备。
        </p>
      </div>
      <el-button @click="loadAll" :loading="loading">刷新配置</el-button>
    </div>

    <div class="eaop-card">
      <el-tabs v-model="activeTab">
        <!-- Tab 1: Tenant Security Policy -->
        <el-tab-pane label="租户信息与安全策略" name="tenant">
          <el-alert
            v-if="auth.isSupervisory"
            title="集团监管视角为只读模式，不允许修改子公司租户安全策略。"
            type="warning"
            show-icon
            :closable="false"
            style="margin-bottom: 14px"
          />
          <template v-if="tenantInfo">
            <el-descriptions :column="2" border size="small" style="margin-bottom: 16px">
              <el-descriptions-item label="租户编码"><code>{{ tenantInfo.tenant_code }}</code></el-descriptions-item>
              <el-descriptions-item label="租户层级">
                <el-tag :type="TENANT_TYPE_LABELS[tenantInfo.tenant_type]?.tag || 'info'" size="small">
                  {{ TENANT_TYPE_LABELS[tenantInfo.tenant_type]?.label || tenantInfo.tenant_type }}
                </el-tag>
              </el-descriptions-item>
              <el-descriptions-item label="租户状态">
                <el-tag :type="tenantInfo.status === 'ACTIVE' ? 'success' : 'danger'" size="small">
                  {{ tenantInfo.status }}
                </el-tag>
              </el-descriptions-item>
              <el-descriptions-item label="已授权业务系统">
                <el-tag
                  v-for="app in tenantInfo.enabled_apps"
                  :key="app"
                  size="small"
                  type="info"
                  style="margin-right: 4px"
                >
                  {{ app }}
                </el-tag>
                <span v-if="tenantInfo.enabled_apps.length === 0">—</span>
              </el-descriptions-item>
              <el-descriptions-item label="租户 UUID" :span="2">
                <code>{{ tenantInfo.id }}</code>
              </el-descriptions-item>
            </el-descriptions>

            <el-form :model="tenantForm" label-width="150px" style="max-width: 640px">
              <el-form-item label="租户显示名称">
                <el-input v-model="tenantForm.name" :disabled="!canWriteTenant" />
              </el-form-item>
              <el-form-item label="安全策略 JSON">
                <el-input
                  v-model="tenantForm.policyJson"
                  type="textarea"
                  :rows="8"
                  :disabled="!canWriteTenant"
                  style="font-family: ui-monospace, monospace"
                />
              </el-form-item>
              <el-form-item v-if="canWriteTenant">
                <el-button type="primary" :loading="savingTenant" @click="handleSaveTenant">保存租户配置</el-button>
              </el-form-item>
            </el-form>
          </template>
          <el-empty v-else description="当前账号无权读取租户详情" />
        </el-tab-pane>

        <!-- Tab 2: RS256 JWKS & Signing Key Rotation -->
        <el-tab-pane label="RS256 公钥与 JWKS" name="jwks">
          <div class="section-bar">
            <div>
              <div style="font-weight: 600">实时 JWKS 公钥发现（<code>/.well-known/jwks.json</code>）</div>
              <div style="font-size: 12px; color: #6b7280; margin-top: 2px">
                所有接入业务系统（如 ReconcileX Hybrid 模式）通过此端点无密钥零信任验签 RS256 Access Token。
              </div>
            </div>
            <el-button
              v-if="auth.hasPermission('iam:platform:manage_apps') && !auth.isSupervisory"
              type="warning"
              :loading="rotatingKey"
              @click="handleRotateKey"
            >
              轮换 RS256 签名密钥
            </el-button>
          </div>

          <el-table :data="jwksKeys" border size="small" style="margin-bottom: 14px">
            <el-table-column prop="kid" label="Key ID (kid)" min-width="220">
              <template #default="{ row }"><code>{{ row.kid }}</code></template>
            </el-table-column>
            <el-table-column prop="alg" label="算法" width="110" />
            <el-table-column prop="kty" label="密钥类型" width="110" />
            <el-table-column prop="use" label="用途" width="100" />
            <el-table-column prop="e" label="指数 (e)" width="100" />
          </el-table>

          <pre class="code-block">{{ JSON.stringify({ keys: jwksKeys }, null, 2) }}</pre>
        </el-tab-pane>

        <!-- Tab 3: Registered EAOP Applications -->
        <el-tab-pane label="接入业务应用" name="apps">
          <div class="section-bar">
            <div style="font-weight: 600">已注册 EAOP 业务系统</div>
            <el-button
              v-if="auth.hasPermission('iam:platform:manage_apps') && !auth.isSupervisory"
              type="primary"
              size="small"
              @click="appDialogVisible = true"
            >
              注册新业务应用
            </el-button>
          </div>

          <el-table v-if="applications.length > 0" :data="applications" border stripe>
            <el-table-column prop="app_code" label="应用编码" width="160">
              <template #default="{ row }"><code>{{ row.app_code }}</code></template>
            </el-table-column>
            <el-table-column prop="name" label="应用名称" width="200" />
            <el-table-column prop="client_type" label="接入类型" width="140">
              <template #default="{ row }">
                <el-tag size="small" type="info">{{ row.client_type }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="status" label="状态" width="100">
              <template #default="{ row }">
                <el-tag :type="row.status === 'ACTIVE' ? 'success' : 'danger'" size="small">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="description" label="说明" min-width="200" show-overflow-tooltip>
              <template #default="{ row }">{{ row.description || '—' }}</template>
            </el-table-column>
            <el-table-column label="创建时间" width="170">
              <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
            </el-table-column>
          </el-table>
          <el-empty v-else description="仅平台管理员可查看全局应用注册表，当前租户授权应用见首标签页" />
        </el-tab-pane>

        <!-- Tab 4: Own Sessions & Password -->
        <el-tab-pane label="本人会话与密码安全" name="personal">
          <div class="personal-grid">
            <div class="personal-panel">
              <div class="section-bar">
                <div style="font-weight: 600">当前在线会话（共 {{ sessions.length }} 个）</div>
                <el-button type="danger" plain size="small" @click="handleLogoutAll">
                  注销全部设备（递增 token_version）
                </el-button>
              </div>
              <el-table :data="sessions" border size="small">
                <el-table-column label="会话 ID" width="145">
                  <template #default="{ row }">
                    <code>{{ formatShortId(row.session_id) }}</code>
                    <el-tag v-if="row.is_current" size="small" type="success" style="margin-left: 4px">当前</el-tag>
                  </template>
                </el-table-column>
                <el-table-column prop="client_ip" label="IP" width="130">
                  <template #default="{ row }">{{ row.client_ip || '—' }}</template>
                </el-table-column>
                <el-table-column label="创建时间" width="160">
                  <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
                </el-table-column>
                <el-table-column label="过期时间" width="160">
                  <template #default="{ row }">{{ formatDateTime(row.expires_at) }}</template>
                </el-table-column>
                <el-table-column label="操作" width="90">
                  <template #default="{ row }">
                    <el-button
                      link
                      type="danger"
                      size="small"
                      :disabled="row.is_current"
                      @click="handleRevokeSession(row.session_id)"
                    >
                      下线
                    </el-button>
                  </template>
                </el-table-column>
              </el-table>
            </div>

            <div class="personal-panel">
              <div style="font-weight: 600; margin-bottom: 12px">修改本人登录密码</div>
              <el-form ref="pwdFormRef" :model="pwdForm" :rules="pwdRules" label-width="110px">
                <el-form-item label="当前密码" prop="old_password">
                  <el-input v-model="pwdForm.old_password" type="password" show-password />
                </el-form-item>
                <el-form-item label="新密码" prop="new_password">
                  <el-input v-model="pwdForm.new_password" type="password" show-password placeholder="至少 10 位强密码" />
                </el-form-item>
                <el-form-item label="确认新密码" prop="confirm_password">
                  <el-input v-model="pwdForm.confirm_password" type="password" show-password />
                </el-form-item>
                <el-form-item>
                  <el-button type="primary" :loading="changingPwd" @click="handleChangePassword">更新密码</el-button>
                </el-form-item>
              </el-form>
            </div>
          </div>
        </el-tab-pane>
      </el-tabs>
    </div>

    <el-dialog v-model="appDialogVisible" title="注册 EAOP 业务应用" width="480px" destroy-on-close>
      <el-form :model="appForm" label-width="100px">
        <el-form-item label="应用编码">
          <el-input v-model="appForm.app_code" placeholder="小写字母与连字符，如 scm-ai" />
        </el-form-item>
        <el-form-item label="应用名称">
          <el-input v-model="appForm.name" placeholder="如 供应链智能平台" />
        </el-form-item>
        <el-form-item label="接入类型">
          <el-select v-model="appForm.client_type" style="width: 100%">
            <el-option label="集团自研应用 (FIRST_PARTY)" value="FIRST_PARTY" />
            <el-option label="外部集成应用 (EXTERNAL)" value="EXTERNAL" />
          </el-select>
        </el-form-item>
        <el-form-item label="应用说明">
          <el-input v-model="appForm.description" type="textarea" :rows="2" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="appDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="creatingApp" @click="handleCreateApp">确认注册</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox, type FormInstance, type FormRules } from 'element-plus'
import { extractErrorMessage } from '@/api/client'
import {
  changeOwnPasswordApi,
  createApplicationApi,
  fetchJwksApi,
  getCurrentTenantApi,
  listApplicationsApi,
  listOwnSessionsApi,
  logoutAllApi,
  revokeOwnSessionApi,
  rotateSigningKeyApi,
  updateCurrentTenantApi,
} from '@/api/iam'
import { useAuthStore } from '@/stores/auth'
import type { ApplicationSummary, SessionSummary, TenantSummary } from '@/types/iam'
import { formatDateTime, formatShortId, TENANT_TYPE_LABELS } from '@/utils/format'

const auth = useAuthStore()
const router = useRouter()
const activeTab = ref('tenant')
const loading = ref(false)

const tenantInfo = ref<TenantSummary | null>(null)
const tenantForm = reactive({ name: '', policyJson: '{}' })
const savingTenant = ref(false)
const canWriteTenant = computed(() => auth.hasPermission('iam:tenant:manage') && !auth.isSupervisory)

const jwksKeys = ref<Array<Record<string, unknown>>>([])
const rotatingKey = ref(false)

const applications = ref<ApplicationSummary[]>([])
const appDialogVisible = ref(false)
const creatingApp = ref(false)
const appForm = reactive<{ app_code: string; name: string; client_type: 'FIRST_PARTY' | 'EXTERNAL'; description: string }>({
  app_code: '',
  name: '',
  client_type: 'FIRST_PARTY',
  description: '',
})

const sessions = ref<SessionSummary[]>([])
const pwdFormRef = ref<FormInstance>()
const changingPwd = ref(false)
const pwdForm = reactive({ old_password: '', new_password: '', confirm_password: '' })
const pwdRules: FormRules = {
  old_password: [{ required: true, message: '请输入当前密码', trigger: 'blur' }],
  new_password: [
    { required: true, message: '请输入新密码', trigger: 'blur' },
    { min: 10, message: '新密码长度不得少于 10 位', trigger: 'blur' },
  ],
  confirm_password: [
    { required: true, message: '请再次输入新密码', trigger: 'blur' },
    {
      validator: (_rule, value, callback) => {
        if (value !== pwdForm.new_password) callback(new Error('两次输入的新密码不一致'))
        else callback()
      },
      trigger: 'blur',
    },
  ],
}

async function loadAll() {
  loading.value = true
  try {
    const tasks: Promise<void>[] = [
      fetchJwksApi()
        .then((res) => {
          jwksKeys.value = res.keys || []
        })
        .catch(() => {
          jwksKeys.value = []
        }),
      listOwnSessionsApi()
        .then((res) => {
          sessions.value = res
        })
        .catch(() => {
          sessions.value = []
        }),
    ]
    if (auth.hasPermission('iam:tenant:read')) {
      tasks.push(
        getCurrentTenantApi()
          .then((res) => {
            tenantInfo.value = res
            tenantForm.name = res.name
            tenantForm.policyJson = JSON.stringify(res.security_policy || {}, null, 2)
          })
          .catch(() => {
            tenantInfo.value = null
          })
      )
    }
    if (auth.hasPermission('iam:platform:manage_apps')) {
      tasks.push(
        listApplicationsApi()
          .then((res) => {
            applications.value = res
          })
          .catch(() => {
            applications.value = []
          })
      )
    }
    await Promise.allSettled(tasks)
  } finally {
    loading.value = false
  }
}

async function handleSaveTenant() {
  let parsedPolicy: Record<string, unknown>
  try {
    parsedPolicy = JSON.parse(tenantForm.policyJson)
  } catch {
    ElMessage.error('安全策略 JSON 格式非法，请检查语法')
    return
  }
  savingTenant.value = true
  try {
    tenantInfo.value = await updateCurrentTenantApi({
      name: tenantForm.name.trim(),
      security_policy: parsedPolicy,
    })
    ElMessage.success('租户安全配置已保存')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '更新租户配置失败'))
  } finally {
    savingTenant.value = false
  }
}

async function handleRotateKey() {
  try {
    await ElMessageBox.confirm(
      '轮换 RS256 签名密钥后，新签发的令牌将使用新 kid，旧密钥在宽限期内继续保留于 JWKS 端点供平滑验签。确认执行？',
      '确认密钥轮换',
      { type: 'warning' }
    )
  } catch {
    return
  }
  rotatingKey.value = true
  try {
    const res = await rotateSigningKeyApi(120)
    ElMessage.success(`密钥轮换成功，当前主密钥 kid: ${res.active_kid}`)
    const jwks = await fetchJwksApi()
    jwksKeys.value = jwks.keys || []
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '密钥轮换失败'))
  } finally {
    rotatingKey.value = false
  }
}

async function handleCreateApp() {
  if (!appForm.app_code.trim() || !appForm.name.trim()) {
    ElMessage.warning('请填写应用编码和应用名称')
    return
  }
  creatingApp.value = true
  try {
    await createApplicationApi({
      app_code: appForm.app_code.trim(),
      name: appForm.name.trim(),
      client_type: appForm.client_type,
      description: appForm.description.trim() || undefined,
    })
    ElMessage.success('应用已注册')
    appDialogVisible.value = false
    appForm.app_code = ''
    appForm.name = ''
    appForm.description = ''
    applications.value = await listApplicationsApi()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '注册应用失败'))
  } finally {
    creatingApp.value = false
  }
}

async function handleRevokeSession(sid: string) {
  try {
    await revokeOwnSessionApi(sid)
    ElMessage.success('目标会话已强制下线')
    sessions.value = await listOwnSessionsApi()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '下线会话失败'))
  }
}

async function handleLogoutAll() {
  try {
    await ElMessageBox.confirm(
      '将吊销您在所有设备上的会话并递增 token_version，当前页面也将退出登录。确认继续？',
      '全端安全下线',
      { type: 'warning' }
    )
  } catch {
    return
  }
  try {
    await logoutAllApi()
    auth.clearSession()
    ElMessage.success('已吊销全部设备会话')
    await router.push('/login')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '全端下线失败'))
  }
}

async function handleChangePassword() {
  if (!pwdFormRef.value) return
  const valid = await pwdFormRef.value.validate().catch(() => false)
  if (!valid) return
  changingPwd.value = true
  try {
    await changeOwnPasswordApi(pwdForm.old_password, pwdForm.new_password)
    ElMessage.success('密码修改成功，建议重新登录以刷新安全凭证')
    pwdForm.old_password = ''
    pwdForm.new_password = ''
    pwdForm.confirm_password = ''
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '修改密码失败'))
  } finally {
    changingPwd.value = false
  }
}

onMounted(() => {
  void loadAll()
})
</script>

<style scoped>
.section-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 12px;
  gap: 12px;
}

.personal-grid {
  display: grid;
  grid-template-columns: 1.4fr 1fr;
  gap: 20px;
}

.personal-panel {
  border: 1px solid #e5e7eb;
  border-radius: 8px;
  padding: 16px;
}

@media (max-width: 1100px) {
  .personal-grid {
    grid-template-columns: 1fr;
  }
}
</style>
