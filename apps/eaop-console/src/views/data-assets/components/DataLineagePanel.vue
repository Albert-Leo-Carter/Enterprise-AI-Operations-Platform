<template>
  <div class="data-panel">
    <div class="panel-toolbar">
      <div class="toolbar-left">
        <el-input
          v-model="queryNodeId"
          placeholder="输入血缘节点 UUID（或下方选择已登记节点）"
          clearable
          size="small"
          style="width: 320px"
        />
        <el-input-number v-model="maxDepth" :min="1" :max="32" size="small" style="width: 110px" />
        <el-button
          size="small"
          type="primary"
          plain
          :loading="loadingAnalysis && activeDirection === 'downstream'"
          @click="runAnalysis('downstream')"
        >
          下游影响面 (Impact)
        </el-button>
        <el-button
          size="small"
          type="info"
          plain
          :loading="loadingAnalysis && activeDirection === 'upstream'"
          @click="runAnalysis('upstream')"
        >
          上游溯源 (Provenance)
        </el-button>
      </div>
      <div class="toolbar-right">
        <el-button
          type="primary"
          size="small"
          :disabled="isReadonly || !canManage"
          @click="openNodeDialog"
        >
          登记血缘节点
        </el-button>
        <el-button
          type="warning"
          size="small"
          plain
          :disabled="isReadonly || !canManage"
          @click="openEdgeDialog"
        >
          登记血缘边
        </el-button>
      </div>
    </div>

    <el-alert
      v-if="cycleErrorBanner"
      class="lineage-cycle-alert"
      type="error"
      show-icon
      closable
      :title="cycleErrorBanner"
      description="EAOP 血缘图谱严格执行无环 DAG 校验（409 DATA_LINEAGE_CYCLE_DETECTED），禁止登记自环或传递环路。"
      @close="cycleErrorBanner = ''"
    />

    <!-- Session-Registered Nodes Catalog -->
    <div v-if="knownNodes.length > 0" class="known-nodes-box">
      <div class="sub-head">
        <strong>本会话已登记 / 已发现血缘节点（{{ knownNodes.length }}，点击快速选中分析）</strong>
      </div>
      <div class="node-chip-list">
        <button
          v-for="node in knownNodes"
          :key="node.id"
          type="button"
          class="node-chip"
          :class="{ active: queryNodeId === node.id }"
          @click="queryNodeId = node.id"
        >
          <span class="chip-type">{{ node.node_type }}</span>
          <span class="font-mono-code">{{ node.node_key }}</span>
        </button>
      </div>
    </div>

    <!-- Lineage Analysis Result -->
    <div v-loading="loadingAnalysis" class="analysis-shell">
      <template v-if="analysisResult">
        <div class="analysis-summary">
          <div>
            <el-tag size="small" :type="analysisResult.direction === 'downstream' ? 'warning' : 'primary'">
              {{ analysisResult.direction === 'downstream' ? '下游影响面分析 (Impact)' : '上游血缘溯源 (Provenance)' }}
            </el-tag>
            <code class="eaop-code-pill" style="margin-left: 8px">{{ analysisResult.root_node.node_key }}</code>
            <span class="muted-text" style="margin-left: 10px">
              最大跳数 {{ analysisResult.max_depth }} · 关联节点 {{ analysisResult.total_related_nodes }} 个 · 边 {{ analysisResult.edges.length }} 条
            </span>
          </div>
          <el-button size="small" link type="primary" @click="openNodeDetailDrawer(analysisResult.root_node)">
            根节点详情抽屉
          </el-button>
        </div>

        <!-- Layered Hop View -->
        <div v-if="hopGroups.length > 0" class="hop-layers">
          <div v-for="group in hopGroups" :key="group.hop" class="hop-col">
            <div class="hop-title">Hop {{ group.hop }}</div>
            <div v-for="item in group.nodes" :key="item.node_id" class="hop-node-card">
              <el-tag size="small" :type="item.node_type === 'FIELD' ? 'success' : 'primary'">
                {{ item.node_type }}
              </el-tag>
              <div class="hop-node-key font-mono-code">{{ item.node_key }}</div>
              <el-button
                size="small"
                link
                type="primary"
                @click="selectAndAnalyze(item.node_id, analysisResult.direction)"
              >
                以此节点继续追踪
              </el-button>
            </div>
          </div>
        </div>

        <el-table :data="pagedRelatedNodes" size="small" border style="margin-top: 10px">
          <el-table-column prop="hop_distance" label="跳数 (Hop)" width="100" />
          <el-table-column prop="node_type" label="节点类型" width="100" />
          <el-table-column prop="node_key" label="节点键 (node_key)" min-width="240">
            <template #default="{ row }">
              <code class="eaop-code-pill">{{ row.node_key }}</code>
            </template>
          </el-table-column>
          <el-table-column prop="asset_qualified_name" label="所属资产" min-width="190" show-overflow-tooltip />
          <el-table-column prop="field_name" label="字段名" width="120">
            <template #default="{ row }">{{ row.field_name || '—' }}</template>
          </el-table-column>
        </el-table>

        <div v-if="analysisResult.nodes.length > pageSize" class="pagination-row">
          <el-pagination
            v-model:current-page="nodesPage"
            :page-size="pageSize"
            :total="analysisResult.nodes.length"
            layout="total, prev, pager, next"
            small
          />
        </div>
      </template>
      <el-empty
        v-else
        description="登记表/字段级血缘节点与边，或输入已有节点 UUID 执行下游影响面 / 上游溯源分析"
        :image-size="60"
      />
    </div>

    <!-- Register Node Dialog -->
    <el-dialog v-model="nodeDialogVisible" title="登记血缘节点（TABLE / FIELD）" width="520px" destroy-on-close>
      <el-alert
        v-if="nodeError"
        :title="nodeError"
        type="error"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
      />
      <el-form label-width="115px" size="small">
        <el-form-item label="节点粒度" required>
          <el-radio-group v-model="nodeForm.node_type">
            <el-radio-button value="TABLE">TABLE (表级)</el-radio-button>
            <el-radio-button value="FIELD">FIELD (字段级)</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="资产全名" required>
          <el-input v-model="nodeForm.asset_qualified_name" placeholder="如 eaop_erp.public.orders" />
        </el-form-item>
        <el-form-item v-if="nodeForm.node_type === 'FIELD'" label="字段名" required>
          <el-input v-model="nodeForm.field_name" placeholder="如 net_amount" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="nodeDialogVisible = false">取消</el-button>
        <el-button type="primary" size="small" :loading="submittingNode" @click="submitNode">登记节点</el-button>
      </template>
    </el-dialog>

    <!-- Register Edge Dialog -->
    <el-dialog v-model="edgeDialogVisible" title="登记血缘边（严格防环校验）" width="560px" destroy-on-close>
      <el-alert
        v-if="edgeError"
        class="edge-error-alert"
        :title="edgeError"
        type="error"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
      />
      <el-form label-width="115px" size="small">
        <el-form-item label="上游节点 ID" required>
          <el-select
            v-if="knownNodes.length > 0"
            v-model="edgeForm.upstream_node_id"
            filterable
            allow-create
            placeholder="选择或粘贴上游节点 UUID"
            style="width: 100%"
          >
            <el-option v-for="n in knownNodes" :key="n.id" :label="`${n.node_key} (${n.id.slice(0, 8)})`" :value="n.id" />
          </el-select>
          <el-input v-else v-model="edgeForm.upstream_node_id" placeholder="上游节点 UUID" />
        </el-form-item>
        <el-form-item label="下游节点 ID" required>
          <el-select
            v-if="knownNodes.length > 0"
            v-model="edgeForm.downstream_node_id"
            filterable
            allow-create
            placeholder="选择或粘贴下游节点 UUID"
            style="width: 100%"
          >
            <el-option v-for="n in knownNodes" :key="n.id" :label="`${n.node_key} (${n.id.slice(0, 8)})`" :value="n.id" />
          </el-select>
          <el-input v-else v-model="edgeForm.downstream_node_id" placeholder="下游节点 UUID" />
        </el-form-item>
        <el-form-item label="转换类型">
          <el-select v-model="edgeForm.transformation_type" style="width: 100%">
            <el-option v-for="t in TRANSFORM_TYPES" :key="t" :label="t" :value="t" />
          </el-select>
        </el-form-item>
        <el-form-item label="转换表达式">
          <el-input v-model="edgeForm.transformation_expr" placeholder="如 SUM(orders.amount) GROUP BY tenant_id" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="edgeDialogVisible = false">取消</el-button>
        <el-button type="warning" size="small" :loading="submittingEdge" @click="submitEdge">登记血缘边</el-button>
      </template>
    </el-dialog>

    <!-- Node Detail Drawer -->
    <el-drawer v-model="nodeDrawerVisible" title="血缘节点元数据详情" size="480px">
      <template v-if="activeDrawerNode">
        <el-descriptions :column="1" size="small" border>
          <el-descriptions-item label="节点 ID">
            <span class="font-mono-code">{{ activeDrawerNode.id }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="Node Key">
            <code class="eaop-code-pill">{{ activeDrawerNode.node_key }}</code>
          </el-descriptions-item>
          <el-descriptions-item label="节点粒度">{{ activeDrawerNode.node_type }}</el-descriptions-item>
          <el-descriptions-item label="资产全名">{{ activeDrawerNode.asset_qualified_name }}</el-descriptions-item>
          <el-descriptions-item label="字段名">{{ activeDrawerNode.field_name || '—' }}</el-descriptions-item>
          <el-descriptions-item label="创建时间">{{ formatDateTime(activeDrawerNode.created_at) }}</el-descriptions-item>
        </el-descriptions>
      </template>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { extractErrorMessage, parseApiError } from '@/api/client'
import {
  queryLineageImpactApi,
  queryLineageProvenanceApi,
  registerLineageEdgeApi,
  registerLineageNodeApi,
} from '@/api/dataPlatform'
import type {
  LineageAnalysisResult,
  LineageNodeRecord,
  LineageNodeType,
  LineageTransformType,
  LineageTraversalNode,
} from '@/types/dataPlatform'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{
  isReadonly: boolean
  canManage: boolean
}>()

const emit = defineEmits<{
  (e: 'summary-updated', payload: { knownNodesCount: number; lastRelatedCount: number }): void
}>()

const TRANSFORM_TYPES: readonly LineageTransformType[] = [
  'DIRECT',
  'AGGREGATE',
  'JOIN',
  'FILTER',
  'MASKED',
  'DERIVED',
]
const pageSize = 10

const queryNodeId = ref('')
const maxDepth = ref(10)
const knownNodes = ref<LineageNodeRecord[]>([])
const loadingAnalysis = ref(false)
const activeDirection = ref<'downstream' | 'upstream'>('downstream')
const analysisResult = ref<LineageAnalysisResult | null>(null)
const nodesPage = ref(1)
const cycleErrorBanner = ref('')

let analysisRequestSeq = 0

function rememberNode(node: LineageNodeRecord): void {
  if (!knownNodes.value.some((n) => n.id === node.id)) {
    knownNodes.value = [node, ...knownNodes.value]
  }
  emit('summary-updated', {
    knownNodesCount: knownNodes.value.length,
    lastRelatedCount: analysisResult.value?.total_related_nodes ?? 0,
  })
}

const hopGroups = computed(() => {
  if (!analysisResult.value) return []
  const map = new Map<number, LineageTraversalNode[]>()
  for (const n of analysisResult.value.nodes) {
    const arr = map.get(n.hop_distance) ?? []
    arr.push(n)
    map.set(n.hop_distance, arr)
  }
  return Array.from(map.entries())
    .sort((a, b) => a[0] - b[0])
    .map(([hop, nodes]) => ({ hop, nodes }))
})

const pagedRelatedNodes = computed(() => {
  if (!analysisResult.value) return []
  const start = (nodesPage.value - 1) * pageSize
  return analysisResult.value.nodes.slice(start, start + pageSize)
})

async function runAnalysis(direction: 'downstream' | 'upstream'): Promise<void> {
  const targetId = queryNodeId.value.trim()
  if (!targetId) {
    ElMessage.warning('请先输入或选择要分析的血缘节点 UUID')
    return
  }
  const reqSeq = ++analysisRequestSeq
  activeDirection.value = direction
  loadingAnalysis.value = true
  try {
    const res =
      direction === 'downstream'
        ? await queryLineageImpactApi(targetId, maxDepth.value)
        : await queryLineageProvenanceApi(targetId, maxDepth.value)
    if (reqSeq !== analysisRequestSeq) return
    analysisResult.value = res
    nodesPage.value = 1
    rememberNode(res.root_node)
    emit('summary-updated', {
      knownNodesCount: knownNodes.value.length,
      lastRelatedCount: res.total_related_nodes,
    })
  } catch (err) {
    if (reqSeq !== analysisRequestSeq) return
    ElMessage.error(extractErrorMessage(err, '血缘分析查询失败'))
  } finally {
    if (reqSeq === analysisRequestSeq) {
      loadingAnalysis.value = false
    }
  }
}

function selectAndAnalyze(nodeId: string, direction: 'downstream' | 'upstream'): void {
  queryNodeId.value = nodeId
  void runAnalysis(direction)
}

// Register Node Dialog
const nodeDialogVisible = ref(false)
const submittingNode = ref(false)
const nodeError = ref('')
const nodeForm = reactive<{
  node_type: LineageNodeType
  asset_qualified_name: string
  field_name: string
}>({
  node_type: 'TABLE',
  asset_qualified_name: '',
  field_name: '',
})

function openNodeDialog(): void {
  if (props.isReadonly || !props.canManage) return
  nodeError.value = ''
  nodeForm.node_type = 'TABLE'
  nodeForm.asset_qualified_name = ''
  nodeForm.field_name = ''
  nodeDialogVisible.value = true
}

async function submitNode(): Promise<void> {
  if (props.isReadonly || !props.canManage) return
  nodeError.value = ''
  if (!nodeForm.asset_qualified_name.trim()) {
    nodeError.value = '请填写资产全名'
    return
  }
  if (nodeForm.node_type === 'FIELD' && !nodeForm.field_name.trim()) {
    nodeError.value = 'FIELD 节点必须填写字段名'
    return
  }
  submittingNode.value = true
  try {
    const created = await registerLineageNodeApi({
      node_type: nodeForm.node_type,
      asset_qualified_name: nodeForm.asset_qualified_name.trim(),
      field_name: nodeForm.node_type === 'FIELD' ? nodeForm.field_name.trim() : null,
    })
    rememberNode(created)
    queryNodeId.value = created.id
    ElMessage.success(`血缘节点登记成功：${created.node_key}`)
    nodeDialogVisible.value = false
  } catch (err) {
    nodeError.value = extractErrorMessage(err, '登记血缘节点失败')
  } finally {
    submittingNode.value = false
  }
}

// Register Edge Dialog (with 409 Cycle Error Handling)
const edgeDialogVisible = ref(false)
const submittingEdge = ref(false)
const edgeError = ref('')
const edgeForm = reactive<{
  upstream_node_id: string
  downstream_node_id: string
  transformation_type: LineageTransformType
  transformation_expr: string
}>({
  upstream_node_id: '',
  downstream_node_id: '',
  transformation_type: 'DIRECT',
  transformation_expr: '',
})

function openEdgeDialog(): void {
  if (props.isReadonly || !props.canManage) return
  edgeError.value = ''
  edgeForm.upstream_node_id = knownNodes.value[1]?.id || knownNodes.value[0]?.id || ''
  edgeForm.downstream_node_id = knownNodes.value[0]?.id || ''
  edgeForm.transformation_type = 'DIRECT'
  edgeForm.transformation_expr = ''
  edgeDialogVisible.value = true
}

async function submitEdge(): Promise<void> {
  if (props.isReadonly || !props.canManage) return
  edgeError.value = ''
  if (!edgeForm.upstream_node_id.trim() || !edgeForm.downstream_node_id.trim()) {
    edgeError.value = '请填写上游与下游节点 UUID'
    return
  }
  submittingEdge.value = true
  try {
    await registerLineageEdgeApi({
      upstream_node_id: edgeForm.upstream_node_id.trim(),
      downstream_node_id: edgeForm.downstream_node_id.trim(),
      transformation_type: edgeForm.transformation_type,
      transformation_expr: edgeForm.transformation_expr.trim(),
    })
    cycleErrorBanner.value = ''
    ElMessage.success('血缘边登记成功')
    edgeDialogVisible.value = false
    if (queryNodeId.value) {
      await runAnalysis(activeDirection.value)
    }
  } catch (err) {
    const parsed = parseApiError(err, '登记血缘边失败')
    if (parsed.status === 409 || parsed.code === 'DATA_LINEAGE_CYCLE_DETECTED') {
      const msg = `血缘防环拦截 (409)：${parsed.message}`
      edgeError.value = msg
      cycleErrorBanner.value = msg
    } else {
      edgeError.value = parsed.message
    }
  } finally {
    submittingEdge.value = false
  }
}

// Node Detail Drawer
const nodeDrawerVisible = ref(false)
const activeDrawerNode = ref<LineageNodeRecord | null>(null)

function openNodeDetailDrawer(node: LineageNodeRecord): void {
  activeDrawerNode.value = node
  nodeDrawerVisible.value = true
}
</script>

<style scoped>
.data-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.panel-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.toolbar-left,
.toolbar-right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.known-nodes-box {
  padding: 10px 12px;
  border-radius: 8px;
  background: rgba(15, 23, 42, 0.45);
  border: 1px solid var(--eaop-border-subtle);
}

.sub-head {
  font-size: 12px;
  margin-bottom: 8px;
  color: var(--eaop-text-secondary);
}

.node-chip-list {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.node-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 6px;
  background: rgba(30, 41, 59, 0.7);
  border: 1px solid var(--eaop-border-subtle);
  color: var(--eaop-text-primary);
  cursor: pointer;
  font-size: 12px;
}

.node-chip.active {
  border-color: #38bdf8;
  background: rgba(56, 189, 248, 0.16);
}

.chip-type {
  font-size: 10px;
  padding: 1px 5px;
  border-radius: 4px;
  background: rgba(56, 189, 248, 0.2);
  color: #7dd3fc;
}

.analysis-summary {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 10px;
}

.hop-layers {
  display: flex;
  gap: 12px;
  overflow-x: auto;
  padding-bottom: 6px;
}

.hop-col {
  min-width: 220px;
  padding: 10px;
  border-radius: 8px;
  background: rgba(15, 23, 42, 0.5);
  border: 1px solid var(--eaop-border-subtle);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.hop-title {
  font-size: 12px;
  font-weight: 700;
  color: #38bdf8;
}

.hop-node-card {
  padding: 8px;
  border-radius: 6px;
  background: rgba(2, 6, 23, 0.6);
  border: 1px solid rgba(148, 163, 184, 0.16);
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.hop-node-key {
  font-size: 12px;
  word-break: break-all;
}

.pagination-row {
  display: flex;
  justify-content: flex-end;
  margin-top: 6px;
}

.muted-text {
  font-size: 12px;
  color: var(--eaop-text-muted);
}
</style>
