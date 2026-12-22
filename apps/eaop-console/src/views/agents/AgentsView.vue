<template>
  <div class="agents-page">
    <div class="eaop-page-header">
      <div>
        <h1 class="eaop-page-title">
          Agent 工作空间
          <ContractBadge kind="NOT_CONNECTED" text="M4 Agent Engine 待交付" />
        </h1>
        <p class="eaop-page-subtitle">
          统一承载单 Agent（ReAct）与多 Agent（Supervisor / Planner-Executor）生命周期管理、工具与知识库绑定、IAM 权限上下文与执行审计。
        </p>
      </div>
      <div class="header-actions">
        <el-button size="small" plain @click="router.push('/orchestration')">打开多 Agent 可视化监控</el-button>
        <el-button size="small" type="primary" disabled>新建 Agent（M4 开放）</el-button>
      </div>
    </div>

    <!-- Master-Detail Studio Layout (Distinct from Dashboard Grid) -->
    <div class="studio-layout">
      <GlassCard variant="ai" class="studio-left">
        <div class="studio-filter-bar">
          <el-input v-model="keyword" size="small" placeholder="按名称/编码筛选 Agent..." clearable />
          <el-radio-group v-model="modeFilter" size="small">
            <el-radio-button value="ALL">全部</el-radio-button>
            <el-radio-button value="SINGLE_REACT">单 Agent</el-radio-button>
            <el-radio-button value="MULTI">多 Agent</el-radio-button>
          </el-radio-group>
        </div>

        <el-empty
          description="M4 Agent Engine 后端尚未接入，当前租户暂无已注册 Agent（不展示伪造 Agent 列表）"
          :image-size="72"
        >
          <template #default>
            <div class="empty-contract-hint">
              已预留统一结构：<code>SINGLE_REACT</code> / <code>SUPERVISOR</code> / <code>PLANNER_EXECUTOR</code>
            </div>
          </template>
        </el-empty>
      </GlassCard>

      <GlassCard class="studio-right">
        <div class="inspector-head">
          <div>
            <h3 class="inspector-title">Agent 统一配置与运行时详情模型</h3>
            <span class="inspector-sub">选中 Agent 后展示完整定义、绑定工具、知识库、IAM 权限边界与历史执行日志</span>
          </div>
          <ContractBadge kind="CONTRACT_READY" />
        </div>

        <el-tabs v-model="inspectorTab">
          <el-tab-pane label="单/多 Agent 统一结构" name="overview">
            <el-descriptions :column="2" border size="small">
              <el-descriptions-item label="编排模式">
                <code>SINGLE_REACT</code> / <code>SUPERVISOR</code> / <code>PLANNER_EXECUTOR</code>
              </el-descriptions-item>
              <el-descriptions-item label="租户隔离机制">
                PG16 <code>FORCE RLS</code> + 不可变 <code>tenant_id</code> State 锁
              </el-descriptions-item>
              <el-descriptions-item label="检查点与恢复">
                PG16 <code>ai_agent_checkpoints</code> 持久化，支持故障续跑与 HITL 挂起
              </el-descriptions-item>
              <el-descriptions-item label="超时与取消">
                Redis DB 1 实时取消信号 + <code>max_steps</code> 防死循环护栏
              </el-descriptions-item>
              <el-descriptions-item label="工具授权（Tool Registry）">
                支持 Function Calling / MCP / 内部 REST，执行期强制二次校验用户 IAM 权限
              </el-descriptions-item>
              <el-descriptions-item label="知识库与记忆绑定">
                支持租户前置过滤 RAG 知识库与五层受控记忆（含 TTL 与 PII 脱敏）
              </el-descriptions-item>
            </el-descriptions>
          </el-tab-pane>

          <el-tab-pane label="工具配置 & 知识库绑定" name="bindings">
            <div class="binding-grid">
              <div class="binding-box">
                <h4>工具白名单（Tool Registry · M6）</h4>
                <p>所有绑定工具均须声明 <code>required_permission</code> 与 <code>risk_level</code>；高风险写操作自动强制插入 HITL 人工审批节点。</p>
              </div>
              <div class="binding-box">
                <h4>知识库挂载（Knowledge Base · M6）</h4>
                <p>检索阶段按 <code>VerifiedIdentity</code>（租户/组织/角色）前置过滤可见知识库，返回强引用溯源片段。</p>
              </div>
            </div>
          </el-tab-pane>

          <el-tab-pane label="任务记录与执行日志" name="runs">
            <el-table :data="[]" size="small" border empty-text="待 M4 Agent Engine 接入后展示真实运行历史、耗时、Token 与检查点回放">
              <el-table-column label="Run ID" width="140" />
              <el-table-column label="模式" width="130" />
              <el-table-column label="状态" width="120" />
              <el-table-column label="Token / 成本" width="130" />
              <el-table-column label="触发用户" width="140" />
              <el-table-column label="执行时间" min-width="160" />
            </el-table>
          </el-tab-pane>
        </el-tabs>
      </GlassCard>
    </div>

    <ApiContractTable
      title="Agent Engine & Orchestration 接口契约（M4 / M5）"
      description="所有 Agent 注册、启动、SSE 流式监控、检查点恢复与审批接口均严格继承 EAOP IAM 身份。"
      :contracts="contracts"
    />
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import GlassCard from '@/components/GlassCard.vue'
import ContractBadge from '@/components/ContractBadge.vue'
import ApiContractTable from '@/components/ApiContractTable.vue'
import { AGENT_ENGINE_CONTRACTS } from '@/api/contracts'

const router = useRouter()
const keyword = ref('')
const modeFilter = ref<'ALL' | 'SINGLE_REACT' | 'MULTI'>('ALL')
const inspectorTab = ref('overview')
const contracts = AGENT_ENGINE_CONTRACTS
</script>

<style scoped>
.agents-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.header-actions {
  display: flex;
  gap: 8px;
}

.studio-layout {
  display: grid;
  grid-template-columns: 340px minmax(0, 1fr);
  gap: 16px;
}

.studio-left {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.studio-filter-bar {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.empty-contract-hint {
  font-size: 11px;
  color: var(--eaop-text-muted);
  line-height: 1.6;
}

.inspector-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 10px;
  margin-bottom: 12px;
}

.inspector-title {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--eaop-text-primary);
}

.inspector-sub {
  font-size: 12px;
  color: var(--eaop-text-muted);
}

.binding-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.binding-box {
  background: rgba(3, 7, 18, 0.45);
  border: 1px solid var(--eaop-border-subtle);
  border-radius: 10px;
  padding: 14px;
}

.binding-box h4 {
  margin: 0 0 8px;
  font-size: 13px;
  color: var(--eaop-cyan);
}

.binding-box p {
  margin: 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--eaop-text-secondary);
}

@media (max-width: 1080px) {
  .studio-layout,
  .binding-grid {
    grid-template-columns: 1fr;
  }
}
</style>
