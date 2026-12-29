<template>
  <div class="tool-panel">
    <div class="panel-toolbar">
      <div class="toolbar-info">
        <span class="toolbar-count font-mono-code">已登记工具: {{ tools.length }}</span>
        <span class="toolbar-hint">支持 OpenAPI / MCP / REST / Function · 登记与调用期强制 SSRF 阻断与 Redis 原子限流</span>
      </div>
      <div class="toolbar-actions">
        <el-button size="small" plain :loading="loading" @click="loadTools">刷新目录</el-button>
        <el-button v-if="canReadAudits" size="small" plain @click="openAuditsDrawer">调用审计</el-button>
        <el-button
          size="small"
          type="primary"
          :disabled="!canManageTools || isReadonly"
          @click="openRegisterDialog"
        >
          登记新工具
        </el-button>
      </div>
    </div>

    <el-alert
      v-if="!canReadTools"
      title="当前账号缺少 ai:tool:read 权限，无法查看集团统一工具目录（后端强校验）。"
      type="warning"
      show-icon
      :closable="false"
    />

    <el-table
      v-else
      :data="tools"
      v-loading="loading"
      border
      empty-text="当前租户尚未登记任何外部或 MCP 工具（严禁展示虚构工具契约）"
    >
      <el-table-column label="工具名称 / 编码" min-width="200">
        <template #default="{ row }">
          <div class="tool-name-row">
            <strong>{{ row.name }}</strong>
            <code class="eaop-code-pill">{{ row.tool_code }}</code>
          </div>
          <div v-if="row.description" class="meta-sub">{{ row.description }}</div>
        </template>
      </el-table-column>
      <el-table-column label="协议 / 方法" width="130">
        <template #default="{ row }">
          <el-tag size="small" effect="plain">{{ row.protocol }}</el-tag>
          <span class="font-mono-code method-pill">{{ row.http_method }}</span>
        </template>
      </el-table-column>
      <el-table-column prop="endpoint_url" label="端点 URL" min-width="220" show-overflow-tooltip>
        <template #default="{ row }">
          <code class="font-mono-code url-text">{{ row.endpoint_url }}</code>
        </template>
      </el-table-column>
      <el-table-column label="风险 / 限流" width="140">
        <template #default="{ row }">
          <el-tag size="small" :type="riskTagType(row.risk_level)">{{ row.risk_level }}</el-tag>
          <div class="meta-sub font-mono-code tabular-num">{{ row.rate_limit_rpm }} RPM · {{ row.timeout_seconds }}s</div>
        </template>
      </el-table-column>
      <el-table-column label="状态" width="90">
        <template #default="{ row }">
          <el-tag size="small" :type="row.enabled ? 'success' : 'info'">{{ row.enabled ? '启用' : '停用' }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="240">
        <template #default="{ row }">
          <div class="row-actions">
            <el-button size="small" text type="primary" @click="openGrantsDrawer(row)">租户授权</el-button>
            <el-button
              size="small"
              text
              type="success"
              :disabled="!canInvokeTools || isReadonly || !row.enabled"
              @click="openInvokeDrawer(row)"
            >
              试调用
            </el-button>
            <el-button
              size="small"
              text
              :disabled="!canManageTools || isReadonly"
              @click="openEditDialog(row)"
            >
              编辑
            </el-button>
            <el-button
              size="small"
              text
              type="danger"
              :disabled="!canManageTools || isReadonly"
              @click="handleDeleteTool(row)"
            >
              删除
            </el-button>
          </div>
        </template>
      </el-table-column>
    </el-table>

    <!-- Register / Edit Tool Dialog -->
    <el-dialog
      v-model="toolDialogVisible"
      :title="editingTool ? `编辑工具 · ${editingTool.tool_code}` : '登记统一工具目录项'"
      width="620px"
      destroy-on-close
    >
      <el-form :model="toolForm" label-position="top">
        <div class="form-grid-2">
          <el-form-item label="工具编码 (tool_code)" required>
            <el-input v-model="toolForm.tool_code" :disabled="Boolean(editingTool)" placeholder="如 reconcilex.summary.read" />
          </el-form-item>
          <el-form-item label="工具名称" required>
            <el-input v-model="toolForm.name" placeholder="如 对账汇总查询工具" />
          </el-form-item>
        </div>
        <el-form-item label="描述说明">
          <el-input v-model="toolForm.description" type="textarea" :rows="2" placeholder="说明工具用途与调用前置条件" />
        </el-form-item>
        <div class="form-grid-3">
          <el-form-item label="协议">
            <el-select v-model="toolForm.protocol" :disabled="Boolean(editingTool)" style="width: 100%">
              <el-option label="REST" value="REST" />
              <el-option label="OPENAPI" value="OPENAPI" />
              <el-option label="MCP" value="MCP" />
              <el-option label="FUNCTION" value="FUNCTION" />
            </el-select>
          </el-form-item>
          <el-form-item label="HTTP 方法">
            <el-select v-model="toolForm.http_method" style="width: 100%">
              <el-option label="POST" value="POST" />
              <el-option label="GET" value="GET" />
              <el-option label="PUT" value="PUT" />
              <el-option label="PATCH" value="PATCH" />
            </el-select>
          </el-form-item>
          <el-form-item label="风险等级">
            <el-select v-model="toolForm.risk_level" style="width: 100%">
              <el-option label="LOW" value="LOW" />
              <el-option label="MEDIUM" value="MEDIUM" />
              <el-option label="HIGH" value="HIGH" />
            </el-select>
          </el-form-item>
        </div>
        <el-form-item label="端点 URL（SSRF 强制校验，禁止私网/环回/元数据地址）" required>
          <el-input v-model="toolForm.endpoint_url" placeholder="https://api.example.com/v1/tools/summary" />
        </el-form-item>
        <div class="form-grid-3">
          <el-form-item label="限流 (RPM)">
            <el-input-number v-model="toolForm.rate_limit_rpm" :min="1" :max="6000" style="width: 100%" />
          </el-form-item>
          <el-form-item label="超时 (秒)">
            <el-input-number v-model="toolForm.timeout_seconds" :min="1" :max="60" style="width: 100%" />
          </el-form-item>
          <el-form-item label="启用状态">
            <el-switch v-model="toolForm.enabled" />
          </el-form-item>
        </div>
        <div class="form-grid-2">
          <el-form-item label="所需 IAM 权限（逗号分隔）">
            <el-input v-model="toolForm.required_permissions_text" placeholder="reconcilex:exception:read" />
          </el-form-item>
          <el-form-item label="允许角色（逗号分隔）">
            <el-input v-model="toolForm.allowed_roles_text" placeholder="TENANT_ADMIN, OPS_ANALYST" />
          </el-form-item>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="toolDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="savingTool" @click="submitToolForm">
          {{ editingTool ? '保存修改' : '登记工具' }}
        </el-button>
      </template>
    </el-dialog>

    <!-- Tenant Tool Grants Drawer -->
    <el-drawer
      v-model="grantsDrawerVisible"
      :title="activeTool ? `租户授权管理 · ${activeTool.tool_code}` : '租户授权管理'"
      size="580px"
    >
      <div class="grant-section">
        <el-form
          v-if="canManageTools && !isReadonly"
          :model="grantForm"
          label-position="top"
          class="grant-form"
        >
          <div class="form-grid-3">
            <el-form-item label="授权对象类型" required>
              <el-select v-model="grantForm.grantee_type" style="width: 100%">
                <el-option label="ROLE (角色)" value="ROLE" />
                <el-option label="USER (用户)" value="USER" />
                <el-option label="ORG (组织)" value="ORG" />
                <el-option label="APP (应用)" value="APP" />
              </el-select>
            </el-form-item>
            <el-form-item label="对象标识 (grantee_id)" required>
              <el-input v-model="grantForm.grantee_id" placeholder="如 TENANT_ADMIN" />
            </el-form-item>
            <el-form-item label="RPM 覆写 (可选)">
              <el-input-number v-model="grantForm.max_rpm_override" :min="1" :max="6000" style="width: 100%" />
            </el-form-item>
          </div>
          <el-button
            size="small"
            type="primary"
            :loading="savingGrant"
            :disabled="!grantForm.grantee_id.trim()"
            @click="submitGrantForm"
          >
            新增授权记录
          </el-button>
        </el-form>

        <el-table :data="grants" v-loading="loadingGrants" border empty-text="该工具暂无细粒度租户授权记录">
          <el-table-column prop="grantee_type" label="类型" width="90">
            <template #default="{ row }">
              <el-tag size="small" effect="plain">{{ row.grantee_type }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="grantee_id" label="授权对象标识" min-width="160" />
          <el-table-column label="RPM 覆写" width="100">
            <template #default="{ row }">
              <span class="font-mono-code tabular-num">{{ row.max_rpm_override ?? '默认' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="授权时间" width="160">
            <template #default="{ row }">
              <span class="font-mono-code tabular-num">{{ formatDateTime(row.created_at) }}</span>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </el-drawer>

    <!-- Tool Invoke Drawer -->
    <el-drawer
      v-model="invokeDrawerVisible"
      :title="activeTool ? `受控工具试调用 · ${activeTool.tool_code}` : '工具试调用'"
      size="560px"
    >
      <el-form label-position="top">
        <el-form-item label="调用参数 JSON (arguments)">
          <el-input v-model="invokeArgsText" type="textarea" :rows="6" class="font-mono-code" />
        </el-form-item>
        <el-button type="primary" :loading="invoking" @click="submitInvoke">发起受控调用</el-button>
      </el-form>

      <div v-if="invokeResult" class="invoke-result">
        <div class="invoke-meta font-mono-code tabular-num">
          <el-tag size="small" :type="invokeResult.status === 'SUCCEEDED' ? 'success' : 'danger'">
            {{ invokeResult.status }}
          </el-tag>
          <span>HTTP {{ invokeResult.http_status ?? '—' }}</span>
          <span>{{ invokeResult.latency_ms }} ms</span>
        </div>
        <pre class="eaop-code-block">{{ JSON.stringify(invokeResult.result, null, 2) }}</pre>
      </div>
    </el-drawer>

    <!-- Tool Audits Drawer -->
    <el-drawer v-model="auditsDrawerVisible" title="工具调用合规审计（Append-Only 脱敏记录）" size="760px">
      <el-table :data="audits" v-loading="loadingAudits" border empty-text="暂无工具调用审计记录">
        <el-table-column prop="tool_code" label="工具编码" min-width="160" />
        <el-table-column prop="protocol" label="协议" width="90" />
        <el-table-column prop="status" label="状态" width="110">
          <template #default="{ row }">
            <el-tag size="small" :type="row.status === 'SUCCEEDED' ? 'success' : 'danger'">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="HTTP / 延迟" width="130">
          <template #default="{ row }">
            <span class="font-mono-code tabular-num">{{ row.http_status ?? '—' }} · {{ row.latency_ms }}ms</span>
          </template>
        </el-table-column>
        <el-table-column prop="error_message_redacted" label="错误摘要" min-width="160" show-overflow-tooltip />
        <el-table-column label="时间" width="165">
          <template #default="{ row }">
            <span class="font-mono-code tabular-num">{{ formatDateTime(row.created_at) }}</span>
          </template>
        </el-table-column>
      </el-table>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { extractErrorMessage } from '@/api/client'
import {
  createToolGrantApi,
  deleteToolApi,
  invokeToolApi,
  listToolAuditsApi,
  listToolGrantsApi,
  listToolsApi,
  registerToolApi,
  updateToolApi,
} from '@/api/ragMemory'
import type {
  ToolAuditRecord,
  ToolGranteeType,
  ToolGrantRecord,
  ToolInvokeResult,
  ToolProtocol,
  ToolRecord,
  ToolRiskLevel,
} from '@/types/ragMemory'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{
  canReadTools: boolean
  canManageTools: boolean
  canInvokeTools: boolean
  canReadAudits: boolean
  isReadonly: boolean
}>()

const tools = ref<ToolRecord[]>([])
const loading = ref(false)

const toolDialogVisible = ref(false)
const editingTool = ref<ToolRecord | null>(null)
const savingTool = ref(false)
const toolForm = reactive({
  tool_code: '',
  name: '',
  description: '',
  protocol: 'REST' as ToolProtocol,
  endpoint_url: '',
  http_method: 'POST',
  risk_level: 'LOW' as ToolRiskLevel,
  rate_limit_rpm: 60,
  timeout_seconds: 10,
  enabled: true,
  required_permissions_text: '',
  allowed_roles_text: '',
})

const activeTool = ref<ToolRecord | null>(null)
const grantsDrawerVisible = ref(false)
const grants = ref<ToolGrantRecord[]>([])
const loadingGrants = ref(false)
const savingGrant = ref(false)
const grantForm = reactive({
  grantee_type: 'ROLE' as ToolGranteeType,
  grantee_id: '',
  max_rpm_override: undefined as number | undefined,
})

const invokeDrawerVisible = ref(false)
const invokeArgsText = ref('{}')
const invoking = ref(false)
const invokeResult = ref<ToolInvokeResult | null>(null)

const auditsDrawerVisible = ref(false)
const audits = ref<ToolAuditRecord[]>([])
const loadingAudits = ref(false)

function riskTagType(risk: string): 'success' | 'warning' | 'danger' {
  if (risk === 'HIGH') return 'danger'
  if (risk === 'MEDIUM') return 'warning'
  return 'success'
}

function splitCsv(raw: string): string[] {
  return raw
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean)
}

async function loadTools(): Promise<void> {
  if (!props.canReadTools) return
  loading.value = true
  try {
    tools.value = await listToolsApi()
  } catch (err) {
    tools.value = []
    ElMessage.error(extractErrorMessage(err, '加载统一工具目录失败'))
  } finally {
    loading.value = false
  }
}

function openRegisterDialog(): void {
  editingTool.value = null
  Object.assign(toolForm, {
    tool_code: '',
    name: '',
    description: '',
    protocol: 'REST' as ToolProtocol,
    endpoint_url: '',
    http_method: 'POST',
    risk_level: 'LOW' as ToolRiskLevel,
    rate_limit_rpm: 60,
    timeout_seconds: 10,
    enabled: true,
    required_permissions_text: '',
    allowed_roles_text: '',
  })
  toolDialogVisible.value = true
}

function openEditDialog(row: ToolRecord): void {
  editingTool.value = row
  Object.assign(toolForm, {
    tool_code: row.tool_code,
    name: row.name,
    description: row.description,
    protocol: (row.protocol as ToolProtocol) || 'REST',
    endpoint_url: row.endpoint_url,
    http_method: row.http_method,
    risk_level: (row.risk_level as ToolRiskLevel) || 'LOW',
    rate_limit_rpm: row.rate_limit_rpm,
    timeout_seconds: row.timeout_seconds,
    enabled: row.enabled,
    required_permissions_text: (row.required_permissions || []).join(', '),
    allowed_roles_text: (row.allowed_roles || []).join(', '),
  })
  toolDialogVisible.value = true
}

async function submitToolForm(): Promise<void> {
  if (!toolForm.tool_code.trim() || !toolForm.name.trim() || !toolForm.endpoint_url.trim()) {
    ElMessage.warning('请填写工具编码、名称与端点 URL')
    return
  }
  savingTool.value = true
  try {
    if (editingTool.value) {
      await updateToolApi(editingTool.value.id, {
        name: toolForm.name.trim(),
        description: toolForm.description.trim(),
        endpoint_url: toolForm.endpoint_url.trim(),
        http_method: toolForm.http_method,
        risk_level: toolForm.risk_level,
        rate_limit_rpm: toolForm.rate_limit_rpm,
        timeout_seconds: toolForm.timeout_seconds,
        enabled: toolForm.enabled,
        required_permissions: splitCsv(toolForm.required_permissions_text),
        allowed_roles: splitCsv(toolForm.allowed_roles_text),
      })
      ElMessage.success('工具配置已更新')
    } else {
      await registerToolApi({
        tool_code: toolForm.tool_code.trim(),
        name: toolForm.name.trim(),
        description: toolForm.description.trim(),
        protocol: toolForm.protocol,
        endpoint_url: toolForm.endpoint_url.trim(),
        http_method: toolForm.http_method,
        risk_level: toolForm.risk_level,
        rate_limit_rpm: toolForm.rate_limit_rpm,
        timeout_seconds: toolForm.timeout_seconds,
        enabled: toolForm.enabled,
        required_permissions: splitCsv(toolForm.required_permissions_text),
        allowed_roles: splitCsv(toolForm.allowed_roles_text),
      })
      ElMessage.success('工具已登记至集团目录')
    }
    toolDialogVisible.value = false
    await loadTools()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '保存工具失败（请检查 URL 是否符合 SSRF 安全规范）'))
  } finally {
    savingTool.value = false
  }
}

async function handleDeleteTool(row: ToolRecord): Promise<void> {
  try {
    await ElMessageBox.confirm(`确认删除工具「${row.name}」及其全部租户授权记录？`, '删除工具', { type: 'warning' })
  } catch {
    return
  }
  try {
    await deleteToolApi(row.id)
    ElMessage.success('工具已删除')
    await loadTools()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '删除工具失败'))
  }
}

async function openGrantsDrawer(row: ToolRecord): Promise<void> {
  activeTool.value = row
  grants.value = []
  grantForm.grantee_id = ''
  grantForm.max_rpm_override = undefined
  grantsDrawerVisible.value = true
  loadingGrants.value = true
  try {
    grants.value = await listToolGrantsApi(row.id)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '加载工具授权列表失败'))
  } finally {
    loadingGrants.value = false
  }
}

async function submitGrantForm(): Promise<void> {
  if (!activeTool.value || !grantForm.grantee_id.trim()) return
  savingGrant.value = true
  try {
    await createToolGrantApi(activeTool.value.id, {
      grantee_type: grantForm.grantee_type,
      grantee_id: grantForm.grantee_id.trim(),
      max_rpm_override: grantForm.max_rpm_override ?? null,
      enabled: true,
    })
    ElMessage.success('租户工具授权已生效')
    grantForm.grantee_id = ''
    grantForm.max_rpm_override = undefined
    grants.value = await listToolGrantsApi(activeTool.value.id)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '创建工具授权失败'))
  } finally {
    savingGrant.value = false
  }
}

function openInvokeDrawer(row: ToolRecord): void {
  activeTool.value = row
  invokeArgsText.value = '{}'
  invokeResult.value = null
  invokeDrawerVisible.value = true
}

async function submitInvoke(): Promise<void> {
  if (!activeTool.value) return
  let parsedArgs: Record<string, unknown> = {}
  try {
    parsedArgs = JSON.parse(invokeArgsText.value || '{}') as Record<string, unknown>
  } catch {
    ElMessage.warning('调用参数必须是合法 JSON 对象')
    return
  }
  invoking.value = true
  try {
    invokeResult.value = await invokeToolApi(activeTool.value.id, { arguments: parsedArgs })
    ElMessage.success('受控工具调用完成')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '工具调用失败或被权限/SSRF/限流策略拦截'))
  } finally {
    invoking.value = false
  }
}

async function openAuditsDrawer(): Promise<void> {
  auditsDrawerVisible.value = true
  loadingAudits.value = true
  try {
    audits.value = await listToolAuditsApi(50)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '加载工具调用审计失败'))
  } finally {
    loadingAudits.value = false
  }
}

onMounted(() => {
  void loadTools()
})
</script>

<style scoped>
.tool-panel {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.panel-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.toolbar-info {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  font-size: 13px;
}

.toolbar-count {
  color: var(--eaop-cyan);
  font-weight: 600;
}

.toolbar-hint {
  font-size: 12px;
  color: var(--eaop-text-muted);
}

.toolbar-actions,
.row-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: nowrap;
}

.tool-name-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.method-pill {
  margin-left: 6px;
  font-size: 11px;
  color: var(--eaop-text-secondary);
}

.url-text {
  font-size: 12px;
  color: var(--eaop-primary);
}

.meta-sub {
  font-size: 11px;
  color: var(--eaop-text-muted);
  margin-top: 2px;
}

.form-grid-2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

.form-grid-3 {
  display: grid;
  grid-template-columns: 1fr 1fr 1fr;
  gap: 12px;
}

.grant-section {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.grant-form {
  padding: 12px;
  border-radius: 8px;
  border: 1px solid var(--eaop-border-subtle);
  background: rgba(3, 7, 18, 0.45);
}

.invoke-result {
  margin-top: 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.invoke-meta {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 12px;
  color: var(--eaop-text-secondary);
}
</style>
