<template>
  <div class="panel-wrap">
    <div class="toolbar">
      <div class="toolbar-info">
        <span class="toolbar-title">API Key 密钥保险库（{{ apiKeys.length }}）</span>
        <span class="toolbar-desc">MultiFernet 静态加密落盘 · 接口与界面仅显示脱敏尾号 · 全生命周期访问写入 Append-Only 审计</span>
      </div>
      <div class="toolbar-actions">
        <el-button size="small" @click="emit('refresh')">刷新</el-button>
        <el-button v-if="canManage" size="small" type="warning" plain :loading="rotatingMaster" @click="handleRotateMaster">
          主密钥轮换重加密
        </el-button>
        <el-button v-if="canManage" size="small" type="primary" :disabled="providers.length === 0" @click="openDialog">
          + 新增 / 轮换密钥
        </el-button>
      </div>
    </div>

    <el-table :data="apiKeys" border stripe empty-text="尚未录入供应商 API Key">
      <el-table-column prop="provider_code" label="所属供应商" width="150">
        <template #default="{ row }">
          <code class="eaop-code-pill">{{ row.provider_code || row.provider_id.slice(0, 8) }}</code>
        </template>
      </el-table-column>
      <el-table-column prop="key_name" label="密钥名称" width="150" />
      <el-table-column label="版本" width="80">
        <template #default="{ row }">v{{ row.key_version }}</template>
      </el-table-column>
      <el-table-column label="脱敏凭证（零明文）" width="170">
        <template #default="{ row }">
          <code class="eaop-code-pill">{{ row.key_masked }}</code>
        </template>
      </el-table-column>
      <el-table-column prop="encryption_key_id" label="主密钥版本" width="120" />
      <el-table-column label="状态" width="105">
        <template #default="{ row }">
          <el-tag
            size="small"
            :type="row.status === 'ACTIVE' ? 'success' : row.status === 'ROTATED' ? 'warning' : 'danger'"
          >
            {{ row.status }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="最近使用" min-width="155">
        <template #default="{ row }">{{ row.last_used_at ? formatDateTime(row.last_used_at) : '尚未使用' }}</template>
      </el-table-column>
      <el-table-column v-if="canManage" label="操作" width="100" fixed="right">
        <template #default="{ row }">
          <el-button
            v-if="row.status !== 'REVOKED'"
            size="small"
            link
            type="danger"
            @click="handleRevoke(row)"
          >
            吊销
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <div class="audit-block">
      <h4 class="audit-title">密钥访问审计记录（Append-Only 只读）</h4>
      <el-table :data="keyAudits" border size="small" max-height="240" empty-text="暂无密钥审计记录">
        <el-table-column prop="action" label="审计动作" width="180">
          <template #default="{ row }">
            <code class="eaop-code-pill">{{ row.action }}</code>
          </template>
        </el-table-column>
        <el-table-column prop="request_id" label="关联 Request ID" width="210">
          <template #default="{ row }">{{ row.request_id || '—' }}</template>
        </el-table-column>
        <el-table-column prop="detail" label="脱敏摘要" min-width="200" show-overflow-tooltip />
        <el-table-column label="时间" width="165">
          <template #default="{ row }">
            <span class="tabular-num">{{ formatDateTime(row.created_at) }}</span>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-dialog v-model="dialogVisible" title="新增 / 轮换供应商 API Key" width="520px" destroy-on-close>
      <el-form :model="form" label-width="110px">
        <el-form-item label="目标供应商" required>
          <el-select v-model="form.provider_id" style="width: 100%">
            <el-option v-for="p in providers" :key="p.id" :label="`${p.name} (${p.code})`" :value="p.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="密钥标签" required>
          <el-input v-model="form.key_name" placeholder="例如：q4-rotated-key" />
        </el-form-item>
        <el-form-item label="新 API Key" required>
          <el-input
            v-model="form.api_key"
            type="password"
            show-password
            placeholder="仅用于加密入库，历史 ACTIVE 密钥将自动标记 ROTATED"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="handleSubmit">加密写入</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { createOrRotateApiKeyApi, revokeApiKeyApi, rotateMasterEncryptionApi } from '@/api/aiGateway'
import { extractErrorMessage } from '@/api/client'
import type { GatewayApiKey, GatewayKeyAccessAudit, GatewayProvider } from '@/types/aiGateway'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{
  apiKeys: GatewayApiKey[]
  keyAudits: GatewayKeyAccessAudit[]
  providers: GatewayProvider[]
  canManage: boolean
}>()

const emit = defineEmits<{
  refresh: []
}>()

const dialogVisible = ref(false)
const submitting = ref(false)
const rotatingMaster = ref(false)

const form = reactive({
  provider_id: '',
  key_name: 'primary',
  api_key: '',
})

function openDialog(): void {
  form.provider_id = props.providers[0]?.id ?? ''
  form.key_name = 'rotated'
  form.api_key = ''
  dialogVisible.value = true
}

async function handleSubmit(): Promise<void> {
  if (!form.provider_id || !form.api_key.trim()) {
    ElMessage.warning('请选择供应商并输入 API Key')
    return
  }
  submitting.value = true
  try {
    await createOrRotateApiKeyApi({
      provider_id: form.provider_id,
      key_name: form.key_name.trim() || 'rotated',
      api_key: form.api_key.trim(),
    })
    ElMessage.success('密钥已 MultiFernet 加密入库，旧版本已自动轮换')
    dialogVisible.value = false
    form.api_key = ''
    emit('refresh')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '写入密钥失败'))
  } finally {
    submitting.value = false
  }
}

async function handleRotateMaster(): Promise<void> {
  rotatingMaster.value = true
  try {
    const res = await rotateMasterEncryptionApi()
    ElMessage.success(`已完成 ${res.reencrypted_keys} 条密文重加密（主密钥：${res.active_encryption_key_id}）`)
    emit('refresh')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '主密钥轮换失败'))
  } finally {
    rotatingMaster.value = false
  }
}

async function handleRevoke(row: GatewayApiKey): Promise<void> {
  try {
    await ElMessageBox.confirm(`确认吊销密钥 ${row.key_masked} (v${row.key_version})？吊销后不可恢复。`, '密钥吊销确认', {
      type: 'warning',
    })
    await revokeApiKeyApi(row.id)
    ElMessage.success('密钥已吊销并写入审计日志')
    emit('refresh')
  } catch (err) {
    if (err !== 'cancel') {
      ElMessage.error(extractErrorMessage(err, '吊销密钥失败'))
    }
  }
}
</script>

<style scoped>
.panel-wrap {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.toolbar-info {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.toolbar-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--eaop-text-primary);
}
.toolbar-desc {
  font-size: 12px;
  color: var(--eaop-text-muted);
}
.toolbar-actions {
  display: flex;
  gap: 8px;
}
.audit-block {
  margin-top: 4px;
}
.audit-title {
  margin: 0 0 8px;
  font-size: 13px;
  color: var(--eaop-text-secondary);
}
</style>
