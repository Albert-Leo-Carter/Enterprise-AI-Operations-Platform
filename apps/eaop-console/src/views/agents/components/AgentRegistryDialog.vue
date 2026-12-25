<template>
  <div>
    <!-- Register Agent Dialog -->
    <el-dialog :model-value="agentDialogVisible" title="注册新 Agent" width="640px" destroy-on-close @update:model-value="emit('update:agentDialogVisible', $event)">
      <el-form :model="agentForm" label-width="120px">
        <div class="row-2">
          <el-form-item label="Agent 编码" required>
            <el-input v-model="agentForm.agent_code" placeholder="例如：reconcile_analyst" />
          </el-form-item>
          <el-form-item label="Agent 名称" required>
            <el-input v-model="agentForm.agent_name" placeholder="例如：业财异常分析 Agent" />
          </el-form-item>
        </div>
        <el-form-item label="业务简介">
          <el-input v-model="agentForm.description" placeholder="说明该 Agent 的业务职责与权限范围" />
        </el-form-item>
        <div class="row-2">
          <el-form-item label="模型路由策略">
            <el-select v-model="agentForm.routing_strategy" style="width: 100%">
              <el-option label="EXPLICIT · 指定模型" value="EXPLICIT" />
              <el-option label="LOWEST_COST · 最低成本" value="LOWEST_COST" />
              <el-option label="LOWEST_LATENCY · 最低延迟" value="LOWEST_LATENCY" />
              <el-option label="AVAILABILITY · 最高可用性" value="AVAILABILITY" />
              <el-option label="PRIORITY_FALLBACK · 主备切换" value="PRIORITY_FALLBACK" />
            </el-select>
          </el-form-item>
          <el-form-item label="目标模型名">
            <el-input v-model="agentForm.model_name" placeholder="例如：mock-gpt-4o（留空走策略）" />
          </el-form-item>
        </div>
        <el-form-item label="允许调用工具">
          <el-select v-model="agentForm.tool_permissions" multiple style="width: 100%" placeholder="选择该 Agent 可调用的已注册工具（执行时仍叠加用户 IAM 权限交集）">
            <el-option v-for="t in tools" :key="t.id" :label="`${t.tool_name} (${t.risk_level})`" :value="t.tool_name" />
          </el-select>
        </el-form-item>
        <el-form-item label="System Prompt">
          <el-input
            v-model="agentForm.system_prompt"
            type="textarea"
            :rows="3"
            placeholder="严禁写入任何 API Key、密码或 Bearer Token"
          />
        </el-form-item>
        <div class="row-3">
          <el-form-item label="最大步数" label-width="85px">
            <el-input-number v-model="agentForm.max_steps" :min="1" :max="50" style="width: 100%" />
          </el-form-item>
          <el-form-item label="超时(秒)" label-width="85px">
            <el-input-number v-model="agentForm.timeout_seconds" :min="5" :max="1800" style="width: 100%" />
          </el-form-item>
          <el-form-item label="初始状态" label-width="85px">
            <el-select v-model="agentForm.status" style="width: 100%">
              <el-option label="ACTIVE" value="ACTIVE" />
              <el-option label="DRAFT" value="DRAFT" />
            </el-select>
          </el-form-item>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="emit('update:agentDialogVisible', false)">取消</el-button>
        <el-button type="primary" :loading="savingAgent" @click="submitAgent">确认注册</el-button>
      </template>
    </el-dialog>

    <!-- Register Tool Dialog -->
    <el-dialog :model-value="toolDialogVisible" title="注册受控工具 (Tool Calling)" width="580px" destroy-on-close @update:model-value="emit('update:toolDialogVisible', $event)">
      <el-form :model="toolForm" label-width="120px">
        <div class="row-2">
          <el-form-item label="工具名称" required>
            <el-input v-model="toolForm.tool_name" placeholder="reconcile_summary_query / erp_writeback_action" />
          </el-form-item>
          <el-form-item label="协议类型" required>
            <el-select v-model="toolForm.tool_type" style="width: 100%">
              <el-option label="FUNCTION_CALLING (内置受控)" value="FUNCTION_CALLING" />
              <el-option label="INTERNAL_REST (内部 REST)" value="INTERNAL_REST" />
              <el-option label="MCP (Model Context Protocol)" value="MCP" />
            </el-select>
          </el-form-item>
        </div>
        <el-form-item label="工具描述">
          <el-input v-model="toolForm.description" placeholder="说明工具用途与数据边界" />
        </el-form-item>
        <div class="row-2">
          <el-form-item label="风险等级">
            <el-select v-model="toolForm.risk_level" style="width: 100%">
              <el-option label="LOW · 只读查询" value="LOW" />
              <el-option label="MEDIUM · 受限操作" value="MEDIUM" />
              <el-option label="HIGH · 高风险写操作（强制 HITL）" value="HIGH" />
            </el-select>
          </el-form-item>
          <el-form-item label="超时上限 (秒)">
            <el-input-number v-model="toolForm.timeout_seconds" :min="1" :max="120" style="width: 100%" />
          </el-form-item>
        </div>
        <el-form-item v-if="toolForm.tool_type !== 'FUNCTION_CALLING'" label="目标端点 URL">
          <el-input v-model="toolForm.endpoint" placeholder="https://api.example.com/tool (自动执行 SSRF 防护校验)" />
        </el-form-item>
        <el-form-item label="所需 IAM 权限">
          <el-input v-model="toolForm.permissionsText" placeholder="逗号分隔，如 ai:agent:run" />
        </el-form-item>
        <el-form-item label="需人工审批">
          <el-switch v-model="toolForm.requires_approval" :disabled="toolForm.risk_level === 'HIGH'" />
          <span class="hint-text">HIGH 风险工具强制开启 HITL + SoD 审批</span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="emit('update:toolDialogVisible', false)">取消</el-button>
        <el-button type="primary" :loading="savingTool" @click="submitTool">保存工具</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { createAgentApi, upsertAgentToolApi } from '@/api/agentEngine'
import { extractErrorMessage } from '@/api/client'
import type { AgentToolRecord } from '@/types/agentEngine'

defineProps<{
  agentDialogVisible: boolean
  toolDialogVisible: boolean
  tools: AgentToolRecord[]
}>()

const emit = defineEmits<{
  'update:agentDialogVisible': [val: boolean]
  'update:toolDialogVisible': [val: boolean]
  saved: []
}>()

const savingAgent = ref(false)
const savingTool = ref(false)

const agentForm = reactive({
  agent_code: '',
  agent_name: '',
  description: '',
  routing_strategy: 'EXPLICIT',
  model_name: 'mock-gpt-4o',
  tool_permissions: [] as string[],
  system_prompt: 'You are an EAOP enterprise operations assistant operating strictly inside the authenticated tenant boundary.',
  max_steps: 10,
  timeout_seconds: 120,
  status: 'ACTIVE' as 'DRAFT' | 'ACTIVE',
})

const toolForm = reactive({
  tool_name: 'reconcile_summary_query',
  tool_type: 'FUNCTION_CALLING' as 'FUNCTION_CALLING' | 'INTERNAL_REST' | 'MCP',
  description: '只读查询当前租户对账摘要（受 IAM 权限交集与 PG16 RLS 保护）',
  risk_level: 'LOW' as 'LOW' | 'MEDIUM' | 'HIGH',
  requires_approval: false,
  timeout_seconds: 15,
  permissionsText: 'ai:agent:run',
  endpoint: '',
})

async function submitAgent(): Promise<void> {
  if (!agentForm.agent_code.trim() || !agentForm.agent_name.trim()) {
    ElMessage.warning('请填写 Agent 编码与名称')
    return
  }
  savingAgent.value = true
  try {
    await createAgentApi({
      agent_code: agentForm.agent_code.trim(),
      agent_name: agentForm.agent_name.trim(),
      description: agentForm.description.trim(),
      agent_type: 'SINGLE_REACT',
      system_prompt: agentForm.system_prompt,
      system_prompt_version: 'v1.0',
      model_policy: {
        routing_strategy: agentForm.routing_strategy,
        model_name: agentForm.model_name.trim() || null,
        policy_code: null,
        temperature: 0.2,
        max_tokens: 1024,
      },
      tool_permissions: agentForm.tool_permissions,
      configuration: {
        max_steps: agentForm.max_steps,
        timeout_seconds: agentForm.timeout_seconds,
        max_context_messages: 20,
        max_token_budget: 16000,
        memory_enabled: true,
        require_approval_for_high_risk: true,
      },
      status: agentForm.status,
    })
    ElMessage.success('Agent 注册成功（已生成 v1 版本快照）')
    agentForm.agent_code = ''
    agentForm.agent_name = ''
    emit('update:agentDialogVisible', false)
    emit('saved')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '注册 Agent 失败'))
  } finally {
    savingAgent.value = false
  }
}

async function submitTool(): Promise<void> {
  if (!toolForm.tool_name.trim()) {
    ElMessage.warning('请填写工具名称')
    return
  }
  savingTool.value = true
  try {
    const perms = toolForm.permissionsText
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean)
    await upsertAgentToolApi({
      tool_name: toolForm.tool_name.trim(),
      tool_type: toolForm.tool_type,
      description: toolForm.description.trim(),
      input_schema: { type: 'object', properties: {} },
      permissions: perms,
      risk_level: toolForm.risk_level,
      requires_approval: toolForm.risk_level === 'HIGH' ? true : toolForm.requires_approval,
      timeout_seconds: toolForm.timeout_seconds,
      execution_config:
        toolForm.tool_type === 'FUNCTION_CALLING'
          ? { handler: toolForm.tool_name.trim() }
          : { endpoint: toolForm.endpoint.trim() },
      enabled: true,
    })
    ElMessage.success('受控工具已保存')
    emit('update:toolDialogVisible', false)
    emit('saved')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '保存工具失败'))
  } finally {
    savingTool.value = false
  }
}
</script>

<style scoped>
.row-2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}
.row-3 {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
}
.hint-text {
  margin-left: 10px;
  font-size: 11px;
  color: var(--eaop-text-muted);
}
</style>
