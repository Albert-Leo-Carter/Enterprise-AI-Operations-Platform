<template>
  <div class="tasks-page">
    <div class="eaop-page-header">
      <div>
        <h1 class="eaop-page-title">
          任务运行中心
          <ContractBadge kind="NOT_CONNECTED" text="M4–M6 异步任务流待接入" />
        </h1>
        <p class="eaop-page-subtitle">
          统一监控跨 Agent 异步执行任务、LangGraph 检查点队列与企业知识库文档解析任务，支持失败重试与 Redis 取消信号。
        </p>
      </div>
      <el-button size="small" plain @click="router.push('/orchestration')">进入多 Agent 拓扑监控</el-button>
    </div>

    <GlassCard>
      <div class="task-toolbar">
        <el-radio-group v-model="statusFilter" size="small">
          <el-radio-button value="ALL">全部状态</el-radio-button>
          <el-radio-button value="RUNNING">运行中</el-radio-button>
          <el-radio-button value="WAITING_APPROVAL">等待审批</el-radio-button>
          <el-radio-button value="COMPLETED">已完成</el-radio-button>
          <el-radio-button value="FAILED">失败 / 待重试</el-radio-button>
        </el-radio-group>
        <el-input v-model="searchId" size="small" placeholder="按 Task / Run ID 或 Trace ID 检索…" style="width: 260px" clearable />
      </div>

      <el-table :data="[]" border empty-text="当前尚未接入 M4 Agent Engine 与 M6 文档入库队列（严禁生成虚假任务记录）">
        <el-table-column label="任务 ID / Trace ID" width="190" />
        <el-table-column label="任务类型（Agent / KB 入库）" width="180" />
        <el-table-column label="运行状态" width="120" />
        <el-table-column label="发起人 / 租户" width="170" />
        <el-table-column label="耗时 / Token" width="140" />
        <el-table-column label="开始时间" width="160" />
        <el-table-column label="操作（详情 / 日志 / 重试）" min-width="180" />
      </el-table>
    </GlassCard>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import GlassCard from '@/components/GlassCard.vue'
import ContractBadge from '@/components/ContractBadge.vue'

const router = useRouter()
const statusFilter = ref('ALL')
const searchId = ref('')
</script>

<style scoped>
.tasks-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.task-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}
</style>
