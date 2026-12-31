<template>
  <div class="assetx-page">
    <div class="assetx-page-header">
      <div>
        <h1 class="assetx-page-title">盘点与 AI 利用率 / 残值研判</h1>
        <p class="assetx-page-subtitle">
          实物盘点盘盈/盘亏差异核销闭环、AI 出站 PII 脱敏摘要与 DETERMINISTIC_FALLBACK 确定性降级来源标注
        </p>
      </div>
    </div>

    <section class="assetx-card">
      <el-tabs v-model="activeTab">
        <!-- ================= TAB 1: PHYSICAL INVENTORIES ================= -->
        <el-tab-pane label="实物盘点与差异核销 (Inventories)" name="inventories">
          <div class="assetx-kpi-grid" style="margin-bottom: 14px">
            <div class="assetx-kpi-card">
              <div class="assetx-kpi-label">盘点记录总数</div>
              <div class="assetx-kpi-value">{{ inventories.length }}</div>
            </div>
            <div class="assetx-kpi-card">
              <div class="assetx-kpi-label">盘盈 / 盘亏 / 损坏</div>
              <div class="assetx-kpi-value">{{ surplusCount }} / {{ shortageCount }} / {{ damagedCount }}</div>
            </div>
            <div class="assetx-kpi-card">
              <div class="assetx-kpi-label">待核销差异数</div>
              <div class="assetx-kpi-value" data-testid="kpi-unreconciled-count">{{ unreconciledCount }}</div>
            </div>
          </div>

          <div class="assetx-toolbar">
            <el-input
              v-model="invFilters.fiscal_period"
              clearable
              placeholder="盘点账期 (YYYY-MM)"
              style="width: 160px"
              @keyup.enter="loadInventories"
              @clear="loadInventories"
            />
            <el-select
              v-model="invFilters.discrepancy_type"
              clearable
              placeholder="差异类型"
              style="width: 150px"
              @change="loadInventories"
            >
              <el-option label="账实相符 (MATCHED)" value="MATCHED" />
              <el-option label="盘盈 (SURPLUS)" value="SURPLUS" />
              <el-option label="盘亏 (SHORTAGE)" value="SHORTAGE" />
              <el-option label="损坏 (DAMAGED)" value="DAMAGED" />
            </el-select>
            <el-button :loading="loadingInv" @click="loadInventories">刷新</el-button>
            <el-button
              type="primary"
              :disabled="!auth.canWrite('assetx:inventory:manage')"
              data-testid="create-inventory-btn"
              @click="openCreateInventoryDialog"
            >
              + 登记实物盘点
            </el-button>
          </div>

          <el-alert v-if="invError" type="error" :title="invError" show-icon :closable="false" style="margin-bottom: 12px" />

          <div class="assetx-table-scroll">
            <el-table :data="inventories" v-loading="loadingInv" stripe border empty-text="暂无实物盘点记录">
              <el-table-column label="盘点单号 / 账期" min-width="145">
                <template #default="{ row }">
                  <div class="assetx-mono" style="font-weight: 600">{{ row.count_number }}</div>
                  <div style="font-size: 11px; color: #64748b">{{ row.fiscal_period }} · {{ row.location }}</div>
                </template>
              </el-table-column>
              <el-table-column label="资产编号 / 条码" min-width="140">
                <template #default="{ row }">
                  <div class="assetx-mono">{{ row.asset_code || '—' }}</div>
                  <div class="assetx-mono" style="font-size: 11px; color: #64748b">{{ row.barcode || '—' }}</div>
                </template>
              </el-table-column>
              <el-table-column label="账面 -> 实盘状态" min-width="150">
                <template #default="{ row }">
                  <span class="assetx-mono">{{ row.expected_status }} → {{ row.observed_status }}</span>
                </template>
              </el-table-column>
              <el-table-column label="差异类型" width="115">
                <template #default="{ row }">
                  <el-tag :type="discrepancyTagType(row.discrepancy_type)" size="small" effect="dark">
                    {{ discrepancyLabel(row.discrepancy_type) }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column label="涉及账面净值" min-width="135" align="right">
                <template #default="{ row }">
                  <span class="assetx-mono">{{ formatCurrencyAmount(row.currency, row.book_value) }}</span>
                </template>
              </el-table-column>
              <el-table-column label="核销状态" width="105">
                <template #default="{ row }">
                  <el-tag :type="row.reconciled ? 'success' : 'warning'" size="small" effect="plain">
                    {{ row.reconciled ? '已核销' : '待核销' }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column label="操作" width="110" fixed="right">
                <template #default="{ row }">
                  <el-button
                    size="small"
                    link
                    type="primary"
                    :disabled="!auth.canWrite('assetx:inventory:manage') || row.reconciled"
                    :data-testid="`reconcile-inv-${row.count_number}`"
                    @click="handleReconcileInventory(row)"
                  >
                    {{ row.reconciled ? '已闭环' : '核销差异' }}
                  </el-button>
                </template>
              </el-table-column>
            </el-table>
          </div>
        </el-tab-pane>

        <!-- ================= TAB 2: AI UTILIZATION & RESIDUAL VALUE INSIGHTS ================= -->
        <el-tab-pane label="AI 利用率与残值研判 (AI Insights)" name="ai">
          <div class="assetx-toolbar">
            <el-select
              v-model="aiFilters.target_type"
              clearable
              placeholder="研判对象类型"
              style="width: 150px"
              @change="loadInsights"
            >
              <el-option label="单资产 (ASSET)" value="ASSET" />
              <el-option label="资产组合 (PORTFOLIO)" value="PORTFOLIO" />
            </el-select>
            <el-select
              v-model="aiFilters.utilization_rating"
              clearable
              placeholder="利用率评级"
              style="width: 165px"
              @change="loadInsights"
            >
              <el-option label="最优 (OPTIMAL)" value="OPTIMAL" />
              <el-option label="偏低 (UNDERUTILIZED)" value="UNDERUTILIZED" />
              <el-option label="闲置风险 (IDLE_RISK)" value="IDLE_RISK" />
              <el-option label="临近报废 (END_OF_LIFE)" value="END_OF_LIFE" />
            </el-select>
            <el-button :loading="loadingAi" @click="loadInsights">刷新</el-button>
            <el-button
              type="primary"
              :disabled="!auth.canWrite('assetx:ai:analyze')"
              data-testid="create-ai-insight-btn"
              @click="openCreateAiDialog"
            >
              + 发起 AI 资产研判
            </el-button>
          </div>

          <el-alert v-if="aiError" type="error" :title="aiError" show-icon :closable="false" style="margin-bottom: 12px" />

          <div class="assetx-table-scroll">
            <el-table :data="insights" v-loading="loadingAi" stripe border empty-text="暂无 AI 资产利用率与残值研判记录">
              <el-table-column label="研判对象 / 维度" min-width="175">
                <template #default="{ row }">
                  <div class="assetx-mono" style="font-weight: 600">{{ row.target_type }}: {{ row.target_id.slice(0, 18) }}</div>
                  <div style="font-size: 11px; color: #64748b">{{ row.insight_type }}</div>
                </template>
              </el-table-column>
              <el-table-column label="利用率评级" width="135">
                <template #default="{ row }">
                  <el-tag :type="ratingTagType(row.utilization_rating)" size="small" effect="dark">
                    {{ row.utilization_rating }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column label="预估残值 / 置信度" min-width="165" align="right">
                <template #default="{ row }">
                  <div class="assetx-mono" style="font-weight: 600">
                    {{ formatCurrencyAmount(row.currency, row.estimated_residual_value) }}
                  </div>
                  <div style="font-size: 11px; color: #64748b">置信度 {{ row.confidence_score }}%</div>
                </template>
              </el-table-column>
              <el-table-column label="研判来源模式" width="195">
                <template #default="{ row }">
                  <el-tag
                    :type="row.source_mode === 'DETERMINISTIC_FALLBACK' ? 'warning' : 'success'"
                    size="small"
                    effect="plain"
                    data-testid="ai-source-mode-tag"
                  >
                    {{ row.source_mode === 'DETERMINISTIC_FALLBACK' ? 'DETERMINISTIC_FALLBACK' : 'MODEL_GATEWAY' }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column label="生成时间" width="155">
                <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
              </el-table-column>
              <el-table-column label="操作" width="135" fixed="right">
                <template #default="{ row }">
                  <el-button
                    size="small"
                    link
                    type="primary"
                    data-testid="open-ai-insight-drawer"
                    @click="openInsightDrawer(row)"
                  >
                    报告与脱敏摘要
                  </el-button>
                </template>
              </el-table-column>
            </el-table>
          </div>
        </el-tab-pane>
      </el-tabs>
    </section>

    <!-- Create Inventory Count Dialog -->
    <el-dialog v-model="createInvVisible" title="登记实物盘点与差异记录" width="540px" destroy-on-close>
      <el-form :model="invForm" label-position="top">
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 12px">
          <el-form-item label="盘点单号 (count_number)" required>
            <el-input v-model="invForm.count_number" placeholder="例如：INV-2026-001" data-testid="inv-number-input" />
          </el-form-item>
          <el-form-item label="盘点账期 (YYYY-MM)" required>
            <el-input v-model="invForm.fiscal_period" placeholder="2026-12" data-testid="inv-period-input" />
          </el-form-item>
        </div>

        <el-form-item label="关联台账资产（可选；盘盈资产可留空手填）">
          <el-select v-model="invForm.asset_id" clearable filterable style="width: 100%" placeholder="选择关联资产">
            <el-option
              v-for="a in assets"
              :key="a.id"
              :label="`${a.asset_code} · ${a.asset_name} (${a.status})`"
              :value="a.id"
            />
          </el-select>
        </el-form-item>

        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 12px">
          <el-form-item label="盘点地点" required>
            <el-input v-model="invForm.location" placeholder="例如：一号仓库 A 区" data-testid="inv-location-input" />
          </el-form-item>
          <el-form-item label="差异类型">
            <el-select v-model="invForm.discrepancy_type" style="width: 100%" data-testid="inv-type-select">
              <el-option label="账实相符 (MATCHED)" value="MATCHED" />
              <el-option label="盘盈 (SURPLUS)" value="SURPLUS" />
              <el-option label="盘亏 (SHORTAGE)" value="SHORTAGE" />
              <el-option label="损坏 (DAMAGED)" value="DAMAGED" />
            </el-select>
          </el-form-item>
        </div>

        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 12px">
          <el-form-item label="实盘观察状态">
            <el-select v-model="invForm.observed_status" style="width: 100%">
              <el-option label="IN_USE" value="IN_USE" />
              <el-option label="IDLE" value="IDLE" />
              <el-option label="MAINTENANCE" value="MAINTENANCE" />
              <el-option label="MISSING" value="MISSING" />
            </el-select>
          </el-form-item>
          <el-form-item label="未关联资产时的估值 (CNY)">
            <el-input v-model="invForm.book_value" placeholder="0.00" :disabled="Boolean(invForm.asset_id)" />
          </el-form-item>
        </div>

        <el-form-item label="盘点备注">
          <el-input v-model="invForm.notes" type="textarea" :rows="2" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createInvVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" data-testid="submit-create-inventory" @click="submitCreateInventory">
          提交盘点记录
        </el-button>
      </template>
    </el-dialog>

    <!-- Create AI Insight Dialog -->
    <el-dialog v-model="createAiVisible" title="发起 AI 资产利用率与残值研判" width="520px" destroy-on-close>
      <el-form :model="aiForm" label-position="top">
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 12px">
          <el-form-item label="研判对象类型">
            <el-select v-model="aiForm.target_type" style="width: 100%">
              <el-option label="单资产 (ASSET)" value="ASSET" />
              <el-option label="资产组合 (PORTFOLIO)" value="PORTFOLIO" />
            </el-select>
          </el-form-item>
          <el-form-item label="研判场景">
            <el-select v-model="aiForm.insight_type" style="width: 100%">
              <el-option label="利用率与残值评估" value="UTILIZATION_AND_RESIDUAL" />
              <el-option label="闲置资产优化" value="IDLE_OPTIMIZATION" />
              <el-option label="资本开支替换规划" value="REPLACEMENT_PLANNING" />
            </el-select>
          </el-form-item>
        </div>

        <el-form-item v-if="aiForm.target_type === 'ASSET'" label="选择资产" required>
          <el-select v-model="aiForm.target_id" filterable style="width: 100%" placeholder="选择目标资产" data-testid="ai-asset-select">
            <el-option
              v-for="a in assets"
              :key="a.id"
              :label="`${a.asset_code} · ${a.asset_name} (${a.status})`"
              :value="a.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item v-else label="资产组合标识 (target_id)" required>
          <el-input v-model="aiForm.target_id" placeholder="例如：PORTFOLIO-OPS-2026" />
        </el-form-item>

        <el-form-item label="研判上下文备注（后端强制经 eaop_platform_core.redaction PII 脱敏后出站）">
          <el-input
            v-model="aiForm.context_notes"
            type="textarea"
            :rows="2"
            placeholder="例如：保管人反馈近期利用率偏低（邮箱/手机号出站前自动脱敏）"
            data-testid="ai-context-input"
          />
        </el-form-item>

        <el-form-item>
          <el-checkbox v-model="aiForm.use_model_gateway">
            优先尝试 M3 Model Gateway（不可用时自动降级 DETERMINISTIC_FALLBACK）
          </el-checkbox>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createAiVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" data-testid="submit-create-ai-insight" @click="submitCreateAiInsight">
          执行 AI 研判
        </el-button>
      </template>
    </el-dialog>

    <!-- AI Insight Detail Drawer (Race-Condition Guarded) -->
    <el-drawer
      v-model="insightDrawer.visible.value"
      title="AI 资产研判报告与出站脱敏摘要"
      size="560px"
      @close="insightDrawer.close()"
    >
      <div v-loading="insightDrawer.loading.value">
        <template v-if="insightDrawer.data.value">
          <el-alert
            v-if="insightDrawer.data.value.source_mode === 'DETERMINISTIC_FALLBACK'"
            type="warning"
            show-icon
            :closable="false"
            style="margin-bottom: 14px"
            data-testid="ai-fallback-banner"
            :title="`降级来源标注（DETERMINISTIC_FALLBACK）：当前报告由确定性资产研判引擎（${insightDrawer.data.value.model_used}）生成，非大模型推理输出。`"
          />
          <el-alert
            v-else
            type="success"
            show-icon
            :closable="false"
            style="margin-bottom: 14px"
            :title="`M3 Model Gateway 研判来源：模型 ${insightDrawer.data.value.model_used}`"
          />

          <el-descriptions :column="2" border size="small" style="margin-bottom: 14px">
            <el-descriptions-item label="利用率评级">
              <el-tag :type="ratingTagType(insightDrawer.data.value.utilization_rating)" size="small" effect="dark">
                {{ insightDrawer.data.value.utilization_rating }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="预估残值">
              <span class="assetx-mono" style="font-weight: 600">
                {{ formatCurrencyAmount(insightDrawer.data.value.currency, insightDrawer.data.value.estimated_residual_value, 6) }}
              </span>
            </el-descriptions-item>
            <el-descriptions-item label="置信度">
              {{ insightDrawer.data.value.confidence_score }}%
            </el-descriptions-item>
            <el-descriptions-item label="来源模式">
              <span class="assetx-mono">{{ insightDrawer.data.value.source_mode }}</span>
            </el-descriptions-item>
          </el-descriptions>

          <h4 class="assetx-section-title">研判结论摘要</h4>
          <div class="assetx-sha-box" style="margin-bottom: 14px">
            {{ insightDrawer.data.value.insight_summary }}
          </div>

          <h4 class="assetx-section-title">处置与优化建议</h4>
          <ul v-if="insightDrawer.data.value.recommendations.length > 0" style="margin: 0 0 14px; padding-left: 18px; font-size: 13px; color: #334155">
            <li v-for="(rec, idx) in insightDrawer.data.value.recommendations" :key="idx" style="margin-bottom: 4px">
              {{ rec }}
            </li>
          </ul>

          <h4 class="assetx-section-title">AI 出站脱敏摘要（redacted_prompt_summary）</h4>
          <div class="assetx-sha-box" data-testid="ai-redacted-prompt-summary">
            {{ insightDrawer.data.value.redacted_prompt_summary || '—' }}
          </div>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import {
  createAIInsightApi,
  createInventoryApi,
  listAIInsightsApi,
  listAssetsApi,
  listInventoriesApi,
  reconcileInventoryApi,
} from '@/api/assetx'
import { extractErrorMessage } from '@/api/client'
import { useDrawerGuard } from '@/composables/useDrawerGuard'
import { useAuthStore } from '@/stores/auth'
import type {
  AIInsight,
  AIInsightTargetType,
  AIInsightType,
  DiscrepancyType,
  EnterpriseAsset,
  InventoryCount,
} from '@/types/assetx'
import { currentFiscalPeriod, formatCurrencyAmount, formatDateTime, isValidFiscalPeriod } from '@/utils/format'

const auth = useAuthStore()

const activeTab = ref<'inventories' | 'ai'>('inventories')
const assets = ref<EnterpriseAsset[]>([])
const inventories = ref<InventoryCount[]>([])
const insights = ref<AIInsight[]>([])
const loadingInv = ref(false)
const loadingAi = ref(false)
const invError = ref('')
const aiError = ref('')
const submitting = ref(false)

const invFilters = reactive({
  fiscal_period: '',
  discrepancy_type: '',
})

const aiFilters = reactive({
  target_type: '',
  utilization_rating: '',
})

const surplusCount = computed(() => inventories.value.filter((i) => i.discrepancy_type === 'SURPLUS').length)
const shortageCount = computed(() => inventories.value.filter((i) => i.discrepancy_type === 'SHORTAGE').length)
const damagedCount = computed(() => inventories.value.filter((i) => i.discrepancy_type === 'DAMAGED').length)
const unreconciledCount = computed(() => inventories.value.filter((i) => !i.reconciled).length)

function discrepancyLabel(t: DiscrepancyType | string): string {
  const map: Record<string, string> = {
    MATCHED: '账实相符',
    SURPLUS: '盘盈',
    SHORTAGE: '盘亏',
    DAMAGED: '损坏',
  }
  return map[t] || t
}

function discrepancyTagType(t: DiscrepancyType | string): 'success' | 'warning' | 'danger' | 'info' {
  if (t === 'MATCHED') return 'success'
  if (t === 'SURPLUS') return 'warning'
  if (t === 'SHORTAGE' || t === 'DAMAGED') return 'danger'
  return 'info'
}

function ratingTagType(r: string): 'success' | 'warning' | 'danger' | 'info' {
  if (r === 'OPTIMAL') return 'success'
  if (r === 'UNDERUTILIZED') return 'warning'
  if (r === 'IDLE_RISK' || r === 'END_OF_LIFE') return 'danger'
  return 'info'
}

async function loadAssets(): Promise<void> {
  try {
    assets.value = await listAssetsApi({ limit: 500 })
  } catch {
    // Non-blocking
  }
}

async function loadInventories(): Promise<void> {
  loadingInv.value = true
  invError.value = ''
  try {
    inventories.value = await listInventoriesApi({
      fiscal_period: invFilters.fiscal_period.trim() || undefined,
      discrepancy_type: invFilters.discrepancy_type || undefined,
    })
  } catch (err) {
    invError.value = extractErrorMessage(err, '加载盘点记录失败')
  } finally {
    loadingInv.value = false
  }
}

async function loadInsights(): Promise<void> {
  loadingAi.value = true
  aiError.value = ''
  try {
    insights.value = await listAIInsightsApi({
      target_type: aiFilters.target_type || undefined,
      utilization_rating: aiFilters.utilization_rating || undefined,
    })
  } catch (err) {
    aiError.value = extractErrorMessage(err, '加载 AI 研判记录失败')
  } finally {
    loadingAi.value = false
  }
}

// Create Inventory
const createInvVisible = ref(false)
const invForm = reactive({
  count_number: '',
  fiscal_period: currentFiscalPeriod(),
  location: '',
  asset_id: '' as string,
  observed_status: 'IN_USE',
  discrepancy_type: 'SHORTAGE' as DiscrepancyType,
  book_value: '0.00',
  notes: '',
})

function openCreateInventoryDialog(): void {
  invForm.count_number = ''
  invForm.fiscal_period = currentFiscalPeriod()
  invForm.location = ''
  invForm.asset_id = assets.value[0]?.id || ''
  invForm.observed_status = 'IN_USE'
  invForm.discrepancy_type = 'SHORTAGE'
  invForm.book_value = '0.00'
  invForm.notes = ''
  createInvVisible.value = true
}

async function submitCreateInventory(): Promise<void> {
  if (!invForm.count_number.trim() || !invForm.location.trim()) {
    ElMessage.warning('请填写盘点单号与盘点地点')
    return
  }
  if (!isValidFiscalPeriod(invForm.fiscal_period)) {
    ElMessage.warning('盘点账期格式必须为 YYYY-MM')
    return
  }
  submitting.value = true
  try {
    await createInventoryApi({
      count_number: invForm.count_number.trim(),
      fiscal_period: invForm.fiscal_period.trim(),
      location: invForm.location.trim(),
      asset_id: invForm.asset_id || null,
      observed_status: invForm.observed_status,
      discrepancy_type: invForm.discrepancy_type,
      book_value: invForm.book_value.trim() || '0.00',
      currency: 'CNY',
      notes: invForm.notes.trim(),
    })
    ElMessage.success('实物盘点记录已登记')
    createInvVisible.value = false
    await loadInventories()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '登记盘点记录失败'))
  } finally {
    submitting.value = false
  }
}

async function handleReconcileInventory(row: InventoryCount): Promise<void> {
  submitting.value = true
  try {
    await reconcileInventoryApi(row.id)
    ElMessage.success(`盘点差异单 ${row.count_number} 已核销闭环`)
    await loadInventories()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '差异核销失败'))
  } finally {
    submitting.value = false
  }
}

// Create AI Insight
const createAiVisible = ref(false)
const aiForm = reactive({
  target_type: 'ASSET' as AIInsightTargetType,
  target_id: '',
  insight_type: 'UTILIZATION_AND_RESIDUAL' as AIInsightType,
  context_notes: '',
  use_model_gateway: true,
})

function openCreateAiDialog(): void {
  aiForm.target_type = 'ASSET'
  aiForm.target_id = assets.value[0]?.id || ''
  aiForm.insight_type = 'UTILIZATION_AND_RESIDUAL'
  aiForm.context_notes = ''
  aiForm.use_model_gateway = true
  createAiVisible.value = true
}

async function submitCreateAiInsight(): Promise<void> {
  if (!aiForm.target_id.trim()) {
    ElMessage.warning('请选择或填写研判目标标识')
    return
  }
  submitting.value = true
  try {
    const created = await createAIInsightApi({
      target_type: aiForm.target_type,
      target_id: aiForm.target_id.trim(),
      insight_type: aiForm.insight_type,
      context_notes: aiForm.context_notes.trim(),
      use_model_gateway: aiForm.use_model_gateway,
    })
    ElMessage.success(`AI 研判完成（来源：${created.source_mode}，评级：${created.utilization_rating}）`)
    createAiVisible.value = false
    await loadInsights()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, 'AI 资产研判失败'))
  } finally {
    submitting.value = false
  }
}

const insightDrawer = useDrawerGuard<AIInsight>()

function openInsightDrawer(row: AIInsight): void {
  void insightDrawer.openWith(
    async () => {
      const fresh = await listAIInsightsApi({ target_type: row.target_type, limit: 100 })
      return fresh.find((item) => item.id === row.id) || row
    },
    (err) => extractErrorMessage(err, '加载研判报告失败')
  )
}

onMounted(() => {
  void Promise.all([loadAssets(), loadInventories(), loadInsights()])
})
</script>
