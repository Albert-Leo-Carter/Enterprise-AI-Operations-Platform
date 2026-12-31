<template>
  <div class="tasks-page">
    <div class="eaop-page-header">
      <div>
        <h1 class="eaop-page-title">
          任务运行中心
          <StatusPulse
            :tone="taskflowOnline ? 'live' : 'danger'"
            :pulse="taskflowOnline"
            :label="taskflowOnline ? 'TaskFlow :8110 ONLINE' : 'TaskFlow :8110 OFFLINE'"
          />
          <StatusPulse
            :tone="datasyncOnline ? 'live' : 'danger'"
            :pulse="datasyncOnline"
            :label="datasyncOnline ? 'DataSync :8111 ONLINE' : 'DataSync :8111 OFFLINE'"
          />
        </h1>
        <p class="eaop-page-subtitle">
          统一接入 Go 1.23 TaskFlow 分布式调度引擎（`:8110`）与 Go 1.23 DataSync 流式数据同步引擎（`:8111`），支持幂等触发、死信重投、批次账本下钻与总部只读监管隔离。
        </p>
      </div>
      <div class="header-actions">
        <el-button size="small" plain :loading="loadingAll" @click="refreshAll">
          刷新全部
        </el-button>
        <el-button size="small" plain @click="router.push('/orchestration')">
          进入多 Agent 拓扑监控
        </el-button>
      </div>
    </div>

    <el-alert
      v-if="isReadonly"
      class="hq-supervisory-banner"
      type="warning"
      :closable="false"
      show-icon
      title="当前处于集团总部只读监管视角（GROUP_HQ_SUPERVISORY_VIEW）：仅允许巡检 TaskFlow 作业/运行/DLQ 与 DataSync 连接器/管道/同步账本，所有写操作按钮已强制禁用。"
    />

    <div class="kpi-grid">
      <GlassCard class="kpi-card">
        <span class="kpi-label">TaskFlow 调度作业</span>
        <strong class="kpi-value tabular-num">{{ taskflowOnline ? tfJobs.length : '—' }}</strong>
        <span class="kpi-sub">启用中：{{ taskflowOnline ? tfJobs.filter((j) => j.enabled).length : '—' }}</span>
      </GlassCard>
      <GlassCard class="kpi-card">
        <span class="kpi-label">TaskFlow 运行实例</span>
        <strong class="kpi-value tabular-num">{{ taskflowOnline ? tfRuns.length : '—' }}</strong>
        <span class="kpi-sub">
          待重投 DLQ：{{ taskflowOnline ? tfDlq.filter((d) => d.status === 'PENDING_REDRIVE').length : '—' }}
        </span>
      </GlassCard>
      <GlassCard class="kpi-card">
        <span class="kpi-label">DataSync 连接器 / 管道</span>
        <strong class="kpi-value tabular-num">
          {{ datasyncOnline ? `${dsConnectors.length} / ${dsPipelines.length}` : '—' }}
        </strong>
        <span class="kpi-sub">Go 1.23 流式背压连接器</span>
      </GlassCard>
      <GlassCard class="kpi-card">
        <span class="kpi-label">DataSync 同步运行</span>
        <strong class="kpi-value tabular-num">{{ datasyncOnline ? dsRuns.length : '—' }}</strong>
        <span class="kpi-sub">
          成功：{{ datasyncOnline ? dsRuns.filter((r) => r.status === 'SUCCEEDED').length : '—' }}
        </span>
      </GlassCard>
    </div>

    <GlassCard>
      <el-tabs v-model="activeEngine">
        <!-- ==================== Go TaskFlow (:8110) ==================== -->
        <el-tab-pane label="Go TaskFlow 调度与死信中心 (:8110)" name="taskflow">
          <el-alert
            v-if="!taskflowOnline"
            class="engine-offline-alert"
            type="info"
            :closable="false"
            show-icon
            title="Go TaskFlow 引擎暂未连接（/taskflow-api/health/ready 不可达）— 诚实空态展示，严禁伪造任务、运行实例或死信记录。"
          />

          <el-tabs v-model="taskflowSubTab" class="sub-tabs">
            <el-tab-pane :label="`调度作业 (${tfJobs.length})`" name="jobs">
              <div class="task-toolbar">
                <el-input
                  v-model="tfJobSearch"
                  size="small"
                  placeholder="按作业名称或 ID 检索…"
                  style="width: 260px"
                  clearable
                />
                <el-button size="small" plain :loading="tfLoading" @click="loadTaskFlow">刷新 TaskFlow</el-button>
              </div>

              <el-table
                :data="filteredTfJobs"
                border
                size="small"
                :empty-text="taskflowOnline ? '当前租户暂无已注册的 TaskFlow 调度作业' : 'Go TaskFlow 引擎暂未连接（严禁生成虚假作业）'"
              >
                <el-table-column prop="name" label="作业名称" min-width="170" />
                <el-table-column prop="schedule_type" label="调度类型" width="100" />
                <el-table-column label="Cron / 执行器" min-width="160">
                  <template #default="{ row }">
                    <span class="font-mono-code">{{ row.cron_expr || row.executor_type }}</span>
                  </template>
                </el-table-column>
                <el-table-column label="重试 / 并发" width="110">
                  <template #default="{ row }">
                    <span class="tabular-num">{{ row.max_retries }} 次 / {{ row.max_concurrency }}</span>
                  </template>
                </el-table-column>
                <el-table-column label="状态" width="90">
                  <template #default="{ row }">
                    <el-tag size="small" :type="row.enabled ? 'success' : 'info'" effect="plain">
                      {{ row.enabled ? '已启用' : '已停用' }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column label="下次计划执行" width="160">
                  <template #default="{ row }">
                    <span class="tabular-num">{{ row.next_run_at ? formatDateTime(row.next_run_at) : '-' }}</span>
                  </template>
                </el-table-column>
                <el-table-column label="操作" width="210" fixed="right">
                  <template #default="{ row }">
                    <div class="action-row">
                      <el-button
                        size="small"
                        type="primary"
                        plain
                        :disabled="isReadonly || !row.enabled || !taskflowOnline"
                        :loading="actionBusyId === `tf-trigger-${row.id}`"
                        @click="handleTriggerTaskFlowJob(row)"
                      >
                        幂等触发
                      </el-button>
                      <el-button
                        size="small"
                        plain
                        :disabled="isReadonly || !taskflowOnline"
                        :loading="actionBusyId === `tf-toggle-${row.id}`"
                        @click="handleToggleTaskFlowJob(row)"
                      >
                        {{ row.enabled ? '停用' : '启用' }}
                      </el-button>
                    </div>
                  </template>
                </el-table-column>
              </el-table>
            </el-tab-pane>

            <el-tab-pane :label="`运行实例 (${tfRuns.length})`" name="runs">
              <div class="task-toolbar">
                <el-radio-group v-model="tfRunStatusFilter" size="small">
                  <el-radio-button value="ALL">全部状态</el-radio-button>
                  <el-radio-button value="PENDING">待执行</el-radio-button>
                  <el-radio-button value="RUNNING">运行中</el-radio-button>
                  <el-radio-button value="SUCCEEDED">成功</el-radio-button>
                  <el-radio-button value="RETRY_WAIT">待重试</el-radio-button>
                  <el-radio-button value="FAILED">失败</el-radio-button>
                  <el-radio-button value="DEAD_LETTERED">已入死信</el-radio-button>
                </el-radio-group>
                <el-input
                  v-model="tfRunSearch"
                  size="small"
                  placeholder="按 Run ID / Job ID / Trace ID 检索…"
                  style="width: 260px"
                  clearable
                />
              </div>

              <el-table
                :data="filteredTfRuns"
                border
                size="small"
                :empty-text="taskflowOnline ? '当前筛选条件下暂无 TaskFlow 运行实例' : 'Go TaskFlow 引擎暂未连接（严禁生成虚假运行记录）'"
              >
                <el-table-column label="Run ID / Trace ID" min-width="200">
                  <template #default="{ row }">
                    <div class="id-stack font-mono-code">
                      <span>{{ shortId(row.id) }}</span>
                      <span class="sub-id">{{ row.trace_id || '-' }}</span>
                    </div>
                  </template>
                </el-table-column>
                <el-table-column prop="trigger_type" label="触发方式" width="110" />
                <el-table-column label="状态" width="120">
                  <template #default="{ row }">
                    <el-tag size="small" :type="taskFlowStatusTagType(row.status)" effect="plain">
                      {{ row.status }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column label="尝试 / Fencing" width="130">
                  <template #default="{ row }">
                    <span class="tabular-num">{{ row.attempt }} / {{ row.max_retries }} · #{{ row.fencing_token }}</span>
                  </template>
                </el-table-column>
                <el-table-column label="开始时间" width="160">
                  <template #default="{ row }">
                    <span class="tabular-num">{{ formatDateTime(row.started_at || row.scheduled_for) }}</span>
                  </template>
                </el-table-column>
                <el-table-column label="操作" width="185" fixed="right">
                  <template #default="{ row }">
                    <div class="action-row">
                      <el-button size="small" plain @click="openTaskFlowRunDrawer(row)">
                        详情抽屉
                      </el-button>
                      <el-button
                        size="small"
                        type="danger"
                        plain
                        :disabled="isReadonly || !isCancelableTaskFlowRun(row.status) || !taskflowOnline"
                        :loading="actionBusyId === `tf-cancel-${row.id}`"
                        @click="handleCancelTaskFlowRun(row)"
                      >
                        取消运行
                      </el-button>
                    </div>
                  </template>
                </el-table-column>
              </el-table>
            </el-tab-pane>

            <el-tab-pane :label="`死信队列 DLQ (${tfDlq.length})`" name="dlq">
              <div class="task-toolbar">
                <el-radio-group v-model="tfDlqStatusFilter" size="small">
                  <el-radio-button value="ALL">全部死信</el-radio-button>
                  <el-radio-button value="PENDING_REDRIVE">待重投</el-radio-button>
                  <el-radio-button value="REDRIVEN">已重投</el-radio-button>
                  <el-radio-button value="DISCARDED">已丢弃</el-radio-button>
                </el-radio-group>
                <el-button size="small" plain :loading="tfLoading" @click="loadTaskFlow">刷新死信</el-button>
              </div>

              <el-table
                :data="filteredTfDlq"
                border
                size="small"
                :empty-text="taskflowOnline ? '当前无死信队列记录' : 'Go TaskFlow 引擎暂未连接（严禁生成虚假死信记录）'"
              >
                <el-table-column label="DLQ ID / Run ID" width="190">
                  <template #default="{ row }">
                    <div class="id-stack font-mono-code">
                      <span>{{ shortId(row.id) }}</span>
                      <span class="sub-id">run: {{ shortId(row.run_id) }}</span>
                    </div>
                  </template>
                </el-table-column>
                <el-table-column prop="error_message" label="失败原因摘要" min-width="220" show-overflow-tooltip />
                <el-table-column prop="attempts" label="已重试" width="80" />
                <el-table-column label="状态" width="140">
                  <template #default="{ row }">
                    <el-tag
                      size="small"
                      :type="row.status === 'PENDING_REDRIVE' ? 'danger' : row.status === 'REDRIVEN' ? 'success' : 'info'"
                      effect="plain"
                    >
                      {{ row.status }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column label="入队时间" width="160">
                  <template #default="{ row }">
                    <span class="tabular-num">{{ formatDateTime(row.created_at) }}</span>
                  </template>
                </el-table-column>
                <el-table-column label="操作" width="130" fixed="right">
                  <template #default="{ row }">
                    <el-button
                      size="small"
                      type="warning"
                      plain
                      :disabled="isReadonly || row.status !== 'PENDING_REDRIVE' || !taskflowOnline"
                      :loading="actionBusyId === `tf-redrive-${row.id}`"
                      @click="handleRedriveDLQ(row)"
                    >
                      死信重投
                    </el-button>
                  </template>
                </el-table-column>
              </el-table>
            </el-tab-pane>
          </el-tabs>
        </el-tab-pane>

        <!-- ==================== Go DataSync (:8111) ==================== -->
        <el-tab-pane label="Go DataSync 流式同步中心 (:8111)" name="datasync">
          <el-alert
            v-if="!datasyncOnline"
            class="engine-offline-alert"
            type="info"
            :closable="false"
            show-icon
            title="Go DataSync 引擎暂未连接（/datasync-api/health/ready 不可达）— 诚实空态展示，严禁伪造连接器、管道或同步运行流水。"
          />

          <el-tabs v-model="datasyncSubTab" class="sub-tabs">
            <el-tab-pane :label="`连接器 Hub (${dsConnectors.length})`" name="connectors">
              <div class="task-toolbar">
                <el-input
                  v-model="dsSearch"
                  size="small"
                  placeholder="按连接器/管道名称或 ID 检索…"
                  style="width: 260px"
                  clearable
                />
                <el-button size="small" plain :loading="dsLoading" @click="loadDataSync">刷新 DataSync</el-button>
              </div>

              <el-table
                :data="filteredDsConnectors"
                border
                size="small"
                :empty-text="datasyncOnline ? '当前租户暂无已注册的 DataSync 连接器' : 'Go DataSync 引擎暂未连接（严禁生成虚假连接器）'"
              >
                <el-table-column prop="name" label="连接器名称" min-width="160" />
                <el-table-column prop="protocol" label="协议" width="130" />
                <el-table-column prop="endpoint" label="端点地址（脱敏）" min-width="220" show-overflow-tooltip />
                <el-table-column label="凭证 / 状态" width="140">
                  <template #default="{ row }">
                    <el-tag size="small" :type="row.enabled ? 'success' : 'info'" effect="plain">
                      {{ row.enabled ? '启用' : '停用' }} · {{ row.has_credentials ? '已加密' : '无凭证' }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column label="操作" width="130" fixed="right">
                  <template #default="{ row }">
                    <el-button
                      size="small"
                      plain
                      :disabled="isReadonly || !datasyncOnline"
                      :loading="actionBusyId === `ds-test-${row.id}`"
                      @click="handleTestConnector(row)"
                    >
                      测试连通
                    </el-button>
                  </template>
                </el-table-column>
              </el-table>
            </el-tab-pane>

            <el-tab-pane :label="`同步管道 (${dsPipelines.length})`" name="pipelines">
              <div class="task-toolbar">
                <span class="toolbar-hint">每次触发自动携带唯一 Idempotency-Key，支持断点游标续跑与 Redis 分布式锁防重</span>
                <el-button size="small" plain :loading="dsLoading" @click="loadDataSync">刷新管道</el-button>
              </div>

              <el-table
                :data="filteredDsPipelines"
                border
                size="small"
                :empty-text="datasyncOnline ? '当前租户暂无 DataSync 同步管道' : 'Go DataSync 引擎暂未连接（严禁生成虚假管道）'"
              >
                <el-table-column prop="name" label="管道名称" min-width="170" />
                <el-table-column label="并发 / 批次" width="130">
                  <template #default="{ row }">
                    <span class="tabular-num">{{ row.max_concurrency }} 并发 / {{ row.batch_size }} 条</span>
                  </template>
                </el-table-column>
                <el-table-column label="检查点字段 / 游标" min-width="180">
                  <template #default="{ row }">
                    <span class="font-mono-code">{{ row.checkpoint_field }} = {{ row.checkpoint_cursor || '起点' }}</span>
                  </template>
                </el-table-column>
                <el-table-column label="状态" width="90">
                  <template #default="{ row }">
                    <el-tag size="small" :type="row.enabled ? 'success' : 'info'" effect="plain">
                      {{ row.enabled ? '启用' : '停用' }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column label="操作" width="140" fixed="right">
                  <template #default="{ row }">
                    <el-button
                      size="small"
                      type="primary"
                      plain
                      :disabled="isReadonly || !row.enabled || !datasyncOnline"
                      :loading="actionBusyId === `ds-trigger-${row.id}`"
                      @click="handleTriggerDataSyncPipeline(row)"
                    >
                      幂等触发同步
                    </el-button>
                  </template>
                </el-table-column>
              </el-table>
            </el-tab-pane>

            <el-tab-pane :label="`同步运行流水 (${dsRuns.length})`" name="sync-runs">
              <div class="task-toolbar">
                <el-radio-group v-model="dsRunStatusFilter" size="small">
                  <el-radio-button value="ALL">全部状态</el-radio-button>
                  <el-radio-button value="RUNNING">运行中</el-radio-button>
                  <el-radio-button value="SUCCEEDED">成功</el-radio-button>
                  <el-radio-button value="FAILED">失败</el-radio-button>
                  <el-radio-button value="PAYLOAD_TOO_LARGE">负载超限</el-radio-button>
                  <el-radio-button value="TIMED_OUT">超时</el-radio-button>
                </el-radio-group>
                <el-input
                  v-model="dsRunSearch"
                  size="small"
                  placeholder="按 Run ID / Pipeline ID / Trace ID 检索…"
                  style="width: 260px"
                  clearable
                />
              </div>

              <el-table
                :data="filteredDsRuns"
                border
                size="small"
                :empty-text="datasyncOnline ? '当前筛选条件下暂无 DataSync 同步运行流水' : 'Go DataSync 引擎暂未连接（严禁生成虚假同步流水）'"
              >
                <el-table-column label="Run ID / Trace ID" min-width="200">
                  <template #default="{ row }">
                    <div class="id-stack font-mono-code">
                      <span>{{ shortId(row.id) }}</span>
                      <span class="sub-id">{{ row.trace_id || '-' }}</span>
                    </div>
                  </template>
                </el-table-column>
                <el-table-column label="状态" width="130">
                  <template #default="{ row }">
                    <el-tag size="small" :type="dataSyncStatusTagType(row.status)" effect="plain">
                      {{ row.status }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column label="记录数 / 批次数" width="140">
                  <template #default="{ row }">
                    <span class="tabular-num">{{ row.records_processed }} 条 / {{ row.batches_completed }} 批</span>
                  </template>
                </el-table-column>
                <el-table-column label="Decimal 校验和" min-width="150">
                  <template #default="{ row }">
                    <span class="font-mono-code">{{ row.decimal_checksum || '0' }}</span>
                  </template>
                </el-table-column>
                <el-table-column label="开始时间" width="160">
                  <template #default="{ row }">
                    <span class="tabular-num">{{ formatDateTime(row.started_at) }}</span>
                  </template>
                </el-table-column>
                <el-table-column label="操作" width="120" fixed="right">
                  <template #default="{ row }">
                    <el-button size="small" plain @click="openDataSyncRunDrawer(row)">
                      详情抽屉
                    </el-button>
                  </template>
                </el-table-column>
              </el-table>
            </el-tab-pane>
          </el-tabs>
        </el-tab-pane>
      </el-tabs>
    </GlassCard>

    <!-- ==================== TaskFlow Run Detail Drawer (Race-Guarded) ==================== -->
    <el-drawer
      v-model="tfDrawerVisible"
      title="TaskFlow 运行详情与审计日志"
      size="560px"
      destroy-on-close
      @closed="onTaskFlowDrawerClosed"
    >
      <div v-loading="tfDrawerLoading" class="drawer-body">
        <template v-if="tfRunDetail">
          <el-descriptions :column="2" border size="small">
            <el-descriptions-item label="Run ID" :span="2">
              <code class="font-mono-code">{{ tfRunDetail.run.id }}</code>
            </el-descriptions-item>
            <el-descriptions-item label="状态">
              <el-tag size="small" :type="taskFlowStatusTagType(tfRunDetail.run.status)">
                {{ tfRunDetail.run.status }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="Fencing Token">
              <span class="font-mono-code">#{{ tfRunDetail.run.fencing_token }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="重试进度">
              {{ tfRunDetail.run.attempt }} / {{ tfRunDetail.run.max_retries }}
            </el-descriptions-item>
            <el-descriptions-item label="Trace ID">
              <span class="font-mono-code">{{ tfRunDetail.run.trace_id || '-' }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="Idempotency-Key" :span="2">
              <span class="font-mono-code">{{ tfRunDetail.run.idempotency_key || '-' }}</span>
            </el-descriptions-item>
            <el-descriptions-item v-if="tfRunDetail.run.last_error" label="最近错误" :span="2">
              <span class="error-text">{{ tfRunDetail.run.last_error }}</span>
            </el-descriptions-item>
          </el-descriptions>

          <h4 class="drawer-section-title">Append-Only 执行审计日志 ({{ tfRunDetail.execution_logs.length }})</h4>
          <el-table
            :data="tfRunDetail.execution_logs"
            border
            size="small"
            empty-text="暂无执行审计日志"
          >
            <el-table-column prop="event_type" label="事件" width="140" />
            <el-table-column prop="attempt" label="次" width="55" />
            <el-table-column prop="message" label="日志内容" min-width="200" />
            <el-table-column label="时间" width="150">
              <template #default="{ row }">
                <span class="tabular-num">{{ formatDateTime(row.created_at) }}</span>
              </template>
            </el-table-column>
          </el-table>
        </template>
        <el-empty v-else-if="!tfDrawerLoading" description="未加载到运行详情" />
      </div>
    </el-drawer>

    <!-- ==================== DataSync Run Detail Drawer (Race-Guarded) ==================== -->
    <el-drawer
      v-model="dsDrawerVisible"
      title="DataSync 同步运行与批次账本详情"
      size="580px"
      destroy-on-close
      @closed="onDataSyncDrawerClosed"
    >
      <div v-loading="dsDrawerLoading" class="drawer-body">
        <template v-if="dsRunDetail">
          <el-descriptions :column="2" border size="small">
            <el-descriptions-item label="Run ID" :span="2">
              <code class="font-mono-code">{{ dsRunDetail.run.id }}</code>
            </el-descriptions-item>
            <el-descriptions-item label="状态">
              <el-tag size="small" :type="dataSyncStatusTagType(dsRunDetail.run.status)">
                {{ dsRunDetail.run.status }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="精确 Decimal 校验和">
              <span class="font-mono-code">{{ dsRunDetail.run.decimal_checksum || '0' }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="处理记录 / 字节">
              {{ dsRunDetail.run.records_processed }} 条 / {{ dsRunDetail.run.bytes_processed }} B
            </el-descriptions-item>
            <el-descriptions-item label="游标推进">
              <span class="font-mono-code">
                {{ dsRunDetail.run.start_cursor || '起点' }} → {{ dsRunDetail.run.end_cursor || '-' }}
              </span>
            </el-descriptions-item>
            <el-descriptions-item label="Idempotency-Key" :span="2">
              <span class="font-mono-code">{{ dsRunDetail.run.idempotency_key }}</span>
            </el-descriptions-item>
            <el-descriptions-item v-if="dsRunDetail.run.error_message" label="错误详情" :span="2">
              <span class="error-text">[{{ dsRunDetail.run.error_code }}] {{ dsRunDetail.run.error_message }}</span>
            </el-descriptions-item>
          </el-descriptions>

          <h4 class="drawer-section-title">Append-Only 批次提交账本 ({{ dsRunDetail.batches.length }})</h4>
          <el-table
            :data="dsRunDetail.batches"
            border
            size="small"
            empty-text="暂无批次账本记录"
          >
            <el-table-column prop="batch_seq" label="批次#" width="70" />
            <el-table-column prop="records_in_batch" label="记录数" width="80" />
            <el-table-column prop="checkpoint_cursor" label="检查点游标" min-width="130" />
            <el-table-column prop="decimal_sum" label="批次 Decimal 汇总" min-width="140" />
            <el-table-column prop="status" label="状态" width="100" />
          </el-table>
        </template>
        <el-empty v-else-if="!dsDrawerLoading" description="未加载到同步运行详情" />
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import GlassCard from '@/components/GlassCard.vue'
import StatusPulse from '@/components/StatusPulse.vue'
import { extractErrorMessage } from '@/api/client'
import {
  cancelTaskFlowRunApi,
  checkTaskFlowHealthApi,
  getTaskFlowRunDetailApi,
  listTaskFlowDLQApi,
  listTaskFlowJobsApi,
  listTaskFlowRunsApi,
  patchTaskFlowJobEnabledApi,
  redriveTaskFlowDLQApi,
  triggerTaskFlowRunApi,
} from '@/api/taskflow'
import {
  checkDataSyncHealthApi,
  getDataSyncRunDetailApi,
  listDataSyncConnectorsApi,
  listDataSyncPipelinesApi,
  listDataSyncRunsApi,
  testDataSyncConnectorApi,
  triggerDataSyncPipelineRunApi,
} from '@/api/datasync'
import { useAuthStore } from '@/stores/auth'
import type {
  TaskFlowDeadLetter,
  TaskFlowJob,
  TaskFlowRun,
  TaskFlowRunDetailResponse,
  TaskFlowRunStatus,
} from '@/types/taskflow'
import type {
  DataSyncConnector,
  DataSyncPipeline,
  DataSyncRun,
  DataSyncRunDetailResponse,
  DataSyncRunStatus,
} from '@/types/datasync'
import { formatDateTime } from '@/utils/format'

const router = useRouter()
const auth = useAuthStore()

const isReadonly = computed(() => auth.isSupervisory)

const activeEngine = ref<'taskflow' | 'datasync'>('taskflow')
const taskflowSubTab = ref<'jobs' | 'runs' | 'dlq'>('jobs')
const datasyncSubTab = ref<'connectors' | 'pipelines' | 'sync-runs'>('connectors')

const loadingAll = ref(false)
const tfLoading = ref(false)
const dsLoading = ref(false)
const actionBusyId = ref<string | null>(null)

// Go TaskFlow state
const taskflowOnline = ref(false)
const tfJobs = ref<TaskFlowJob[]>([])
const tfRuns = ref<TaskFlowRun[]>([])
const tfDlq = ref<TaskFlowDeadLetter[]>([])
const tfJobSearch = ref('')
const tfRunStatusFilter = ref('ALL')
const tfRunSearch = ref('')
const tfDlqStatusFilter = ref('ALL')

// Go DataSync state
const datasyncOnline = ref(false)
const dsConnectors = ref<DataSyncConnector[]>([])
const dsPipelines = ref<DataSyncPipeline[]>([])
const dsRuns = ref<DataSyncRun[]>([])
const dsSearch = ref('')
const dsRunStatusFilter = ref('ALL')
const dsRunSearch = ref('')

// Drawers with monotonic race-condition sequence guards
const tfDrawerVisible = ref(false)
const tfDrawerLoading = ref(false)
const tfRunDetail = ref<TaskFlowRunDetailResponse | null>(null)
let tfDrawerSeq = 0

const dsDrawerVisible = ref(false)
const dsDrawerLoading = ref(false)
const dsRunDetail = ref<DataSyncRunDetailResponse | null>(null)
let dsDrawerSeq = 0

const filteredTfJobs = computed(() => {
  const kw = tfJobSearch.value.trim().toLowerCase()
  if (!kw) return tfJobs.value
  return tfJobs.value.filter(
    (j) => j.name.toLowerCase().includes(kw) || j.id.toLowerCase().includes(kw)
  )
})

const filteredTfRuns = computed(() => {
  const kw = tfRunSearch.value.trim().toLowerCase()
  return tfRuns.value.filter((r) => {
    if (tfRunStatusFilter.value !== 'ALL' && r.status !== tfRunStatusFilter.value) return false
    if (!kw) return true
    return (
      r.id.toLowerCase().includes(kw) ||
      r.job_id.toLowerCase().includes(kw) ||
      (r.trace_id || '').toLowerCase().includes(kw)
    )
  })
})

const filteredTfDlq = computed(() => {
  if (tfDlqStatusFilter.value === 'ALL') return tfDlq.value
  return tfDlq.value.filter((d) => d.status === tfDlqStatusFilter.value)
})

const filteredDsConnectors = computed(() => {
  const kw = dsSearch.value.trim().toLowerCase()
  if (!kw) return dsConnectors.value
  return dsConnectors.value.filter(
    (c) =>
      c.name.toLowerCase().includes(kw) ||
      c.id.toLowerCase().includes(kw) ||
      c.protocol.toLowerCase().includes(kw)
  )
})

const filteredDsPipelines = computed(() => {
  const kw = dsSearch.value.trim().toLowerCase()
  if (!kw) return dsPipelines.value
  return dsPipelines.value.filter(
    (p) => p.name.toLowerCase().includes(kw) || p.id.toLowerCase().includes(kw)
  )
})

const filteredDsRuns = computed(() => {
  const kw = dsRunSearch.value.trim().toLowerCase()
  return dsRuns.value.filter((r) => {
    if (dsRunStatusFilter.value !== 'ALL' && r.status !== dsRunStatusFilter.value) return false
    if (!kw) return true
    return (
      r.id.toLowerCase().includes(kw) ||
      r.pipeline_id.toLowerCase().includes(kw) ||
      (r.trace_id || '').toLowerCase().includes(kw)
    )
  })
})

function shortId(id: string): string {
  return id.length > 14 ? `${id.slice(0, 8)}…${id.slice(-4)}` : id
}

function isCancelableTaskFlowRun(status: TaskFlowRunStatus): boolean {
  return status === 'PENDING' || status === 'RUNNING' || status === 'RETRY_WAIT'
}

function taskFlowStatusTagType(status: TaskFlowRunStatus): 'success' | 'warning' | 'danger' | 'info' | 'primary' {
  switch (status) {
    case 'SUCCEEDED':
      return 'success'
    case 'RUNNING':
      return 'primary'
    case 'PENDING':
    case 'RETRY_WAIT':
      return 'warning'
    case 'FAILED':
    case 'DEAD_LETTERED':
      return 'danger'
    default:
      return 'info'
  }
}

function dataSyncStatusTagType(status: DataSyncRunStatus): 'success' | 'warning' | 'danger' | 'info' | 'primary' {
  switch (status) {
    case 'SUCCEEDED':
      return 'success'
    case 'RUNNING':
      return 'primary'
    case 'PAYLOAD_TOO_LARGE':
    case 'TIMED_OUT':
      return 'warning'
    case 'FAILED':
      return 'danger'
    default:
      return 'info'
  }
}

async function loadTaskFlow(): Promise<void> {
  tfLoading.value = true
  try {
    await checkTaskFlowHealthApi()
    taskflowOnline.value = true
    const [jobs, runs, dlq] = await Promise.all([
      listTaskFlowJobsApi(50),
      listTaskFlowRunsApi({ limit: 50 }),
      listTaskFlowDLQApi({ limit: 50 }),
    ])
    tfJobs.value = jobs
    tfRuns.value = runs
    tfDlq.value = dlq
  } catch {
    taskflowOnline.value = false
    tfJobs.value = []
    tfRuns.value = []
    tfDlq.value = []
  } finally {
    tfLoading.value = false
  }
}

async function loadDataSync(): Promise<void> {
  dsLoading.value = true
  try {
    await checkDataSyncHealthApi()
    datasyncOnline.value = true
    const [connectors, pipelines, runs] = await Promise.all([
      listDataSyncConnectorsApi(),
      listDataSyncPipelinesApi(),
      listDataSyncRunsApi(),
    ])
    dsConnectors.value = connectors
    dsPipelines.value = pipelines
    dsRuns.value = runs
  } catch {
    datasyncOnline.value = false
    dsConnectors.value = []
    dsPipelines.value = []
    dsRuns.value = []
  } finally {
    dsLoading.value = false
  }
}

async function refreshAll(): Promise<void> {
  loadingAll.value = true
  try {
    await Promise.all([loadTaskFlow(), loadDataSync()])
  } finally {
    loadingAll.value = false
  }
}

async function handleTriggerTaskFlowJob(job: TaskFlowJob): Promise<void> {
  if (isReadonly.value) return
  actionBusyId.value = `tf-trigger-${job.id}`
  try {
    const res = await triggerTaskFlowRunApi({ job_id: job.id, trigger_type: 'MANUAL' })
    ElMessage.success(
      res.idempotency_replayed
        ? `命中幂等回放：Run ${shortId(res.run.id)}`
        : `已派发 TaskFlow 运行：${shortId(res.run.id)}`
    )
    await loadTaskFlow()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '触发 TaskFlow 运行失败'))
  } finally {
    actionBusyId.value = null
  }
}

async function handleToggleTaskFlowJob(job: TaskFlowJob): Promise<void> {
  if (isReadonly.value) return
  actionBusyId.value = `tf-toggle-${job.id}`
  try {
    await patchTaskFlowJobEnabledApi(job.id, !job.enabled)
    ElMessage.success(`作业「${job.name}」已${job.enabled ? '停用' : '启用'}`)
    await loadTaskFlow()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '切换作业状态失败'))
  } finally {
    actionBusyId.value = null
  }
}

async function handleCancelTaskFlowRun(run: TaskFlowRun): Promise<void> {
  if (isReadonly.value) return
  actionBusyId.value = `tf-cancel-${run.id}`
  try {
    await cancelTaskFlowRunApi(run.id)
    ElMessage.success(`已向运行 ${shortId(run.id)} 发送取消信号`)
    await loadTaskFlow()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '取消运行失败'))
  } finally {
    actionBusyId.value = null
  }
}

async function handleRedriveDLQ(dlq: TaskFlowDeadLetter): Promise<void> {
  if (isReadonly.value) return
  actionBusyId.value = `tf-redrive-${dlq.id}`
  try {
    const res = await redriveTaskFlowDLQApi(dlq.id, 'EAOP Console operator redrive')
    ElMessage.success(`死信重投成功，已生成新运行：${shortId(res.run.id)}`)
    await loadTaskFlow()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '死信重投失败'))
  } finally {
    actionBusyId.value = null
  }
}

async function openTaskFlowRunDrawer(run: TaskFlowRun): Promise<void> {
  const seq = ++tfDrawerSeq
  tfDrawerVisible.value = true
  tfDrawerLoading.value = true
  tfRunDetail.value = null
  try {
    const detail = await getTaskFlowRunDetailApi(run.id)
    if (seq !== tfDrawerSeq || !tfDrawerVisible.value) return
    tfRunDetail.value = detail
  } catch (err) {
    if (seq !== tfDrawerSeq) return
    ElMessage.error(extractErrorMessage(err, '加载 TaskFlow 运行详情失败'))
  } finally {
    if (seq === tfDrawerSeq) {
      tfDrawerLoading.value = false
    }
  }
}

function onTaskFlowDrawerClosed(): void {
  tfDrawerSeq++
  tfRunDetail.value = null
}

async function handleTestConnector(conn: DataSyncConnector): Promise<void> {
  if (isReadonly.value) return
  actionBusyId.value = `ds-test-${conn.id}`
  try {
    await testDataSyncConnectorApi(conn.id)
    ElMessage.success(`连接器「${conn.name}」连通性探活通过`)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '连接器连通性测试失败'))
  } finally {
    actionBusyId.value = null
  }
}

async function handleTriggerDataSyncPipeline(pipe: DataSyncPipeline): Promise<void> {
  if (isReadonly.value) return
  actionBusyId.value = `ds-trigger-${pipe.id}`
  try {
    const run = await triggerDataSyncPipelineRunApi(pipe.id)
    ElMessage.success(`DataSync 管道「${pipe.name}」同步完成：${run.records_processed} 条记录`)
    await loadDataSync()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '触发 DataSync 同步失败'))
  } finally {
    actionBusyId.value = null
  }
}

async function openDataSyncRunDrawer(run: DataSyncRun): Promise<void> {
  const seq = ++dsDrawerSeq
  dsDrawerVisible.value = true
  dsDrawerLoading.value = true
  dsRunDetail.value = null
  try {
    const detail = await getDataSyncRunDetailApi(run.id)
    if (seq !== dsDrawerSeq || !dsDrawerVisible.value) return
    dsRunDetail.value = detail
  } catch (err) {
    if (seq !== dsDrawerSeq) return
    ElMessage.error(extractErrorMessage(err, '加载 DataSync 同步详情失败'))
  } finally {
    if (seq === dsDrawerSeq) {
      dsDrawerLoading.value = false
    }
  }
}

function onDataSyncDrawerClosed(): void {
  dsDrawerSeq++
  dsRunDetail.value = null
}

onMounted(() => {
  void refreshAll()
})
</script>

<style scoped>
.tasks-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.header-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

.kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}

.kpi-card {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 14px 16px;
}

.kpi-label {
  font-size: 12px;
  color: var(--eaop-text-secondary);
}

.kpi-value {
  font-size: 22px;
  font-weight: 700;
  color: var(--eaop-text-primary);
}

.kpi-sub {
  font-size: 11px;
  color: var(--eaop-text-muted);
}

.engine-offline-alert {
  margin-bottom: 14px;
}

.sub-tabs {
  margin-top: 4px;
}

.task-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}

.toolbar-hint {
  font-size: 12px;
  color: var(--eaop-text-secondary);
}

.action-row {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: nowrap;
}

.id-stack {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 12px;
}

.sub-id {
  font-size: 11px;
  color: var(--eaop-text-muted);
}

.drawer-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.drawer-section-title {
  margin: 4px 0 0;
  font-size: 13px;
  font-weight: 600;
  color: var(--eaop-text-primary);
}

.error-text {
  color: #f87171;
  font-size: 12px;
  word-break: break-word;
}

@media (max-width: 960px) {
  .kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 600px) {
  .kpi-grid {
    grid-template-columns: 1fr;
  }
}
</style>
