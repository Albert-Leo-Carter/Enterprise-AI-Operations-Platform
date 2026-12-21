<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import AppLayout from '@/components/AppLayout.vue'
import ModalDialog from '@/components/ModalDialog.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { listDataSourcesApi } from '@/api/dataCenter'
import { createRuleApi, listRulesApi, updateRuleApi } from '@/api/reconciliation'
import { useAuthStore } from '@/stores/auth'
import type { DataSource, ReconciliationRule } from '@/types/api'
import {
  extractApiError,
  formatDateTime,
  getReconScopeMeta,
} from '@/utils/formatters'

const auth = useAuthStore()
const canManage = computed(() => auth.hasPermission('rule:manage'))

const sources = ref<DataSource[]>([])
const rules = ref<ReconciliationRule[]>([])
const includeInactive = ref(true)
const filterScope = ref('')
const keyword = ref('')
const errorMsg = ref('')
const successMsg = ref('')

// Edit Modal
const editOpen = ref(false)
const editing = ref(false)
const editTarget = ref<ReconciliationRule | null>(null)
const editForm = reactive({
  name: '',
  amount_tolerance: '0.0100',
  enable_1_to_n: true,
  enable_n_to_1: true,
  enable_subset_match: false,
  cross_period_days: 1,
  carryover_window_days: 31,
  is_active: true,
})

// Create Modal
const createOpen = ref(false)
const saving = ref(false)
const showAdvancedKeys = ref(false)
const form = reactive({
  name: '',
  recon_scope: 'ORDER_PAYMENT' as 'ORDER_PAYMENT' | 'ORDER_ERP' | 'PAYMENT_ERP' | 'THREE_WAY',
  left_source_id: '',
  right_source_id: '',
  third_source_id: '',
  amount_field: 'gross_amount' as 'gross_amount' | 'net_amount',
  amount_tolerance: '0.0100',
  enable_1_to_n: true,
  enable_n_to_1: true,
  enable_subset_match: false,
  cross_period_days: 1,
  carryover_window_days: 31,
  s1_left_key: 'business_key',
  s1_right_key: 'business_key',
  s2_left_key: 'business_key',
  s2_right_key: 'parent_business_key',
  s3_left_key: 'parent_business_key',
  s3_right_key: 'business_key',
})

const sourceMap = computed(() => {
  const m: Record<string, DataSource> = {}
  for (const s of sources.value) m[s.id] = s
  return m
})

const filteredRules = computed(() => {
  const q = keyword.value.trim().toLowerCase()
  return rules.value.filter((r) => {
    if (!includeInactive.value && !r.is_active) return false
    if (filterScope.value && r.recon_scope !== filterScope.value) return false
    if (q && !r.name.toLowerCase().includes(q)) return false
    return true
  })
})

function sourceLabel(id?: string | null): string {
  if (!id) return '-'
  const ds = sourceMap.value[id]
  return ds ? `${ds.name} (${ds.code})` : id.slice(0, 8)
}

async function load() {
  errorMsg.value = ''
  try {
    const [ds, r] = await Promise.all([listDataSourcesApi(true), listRulesApi(true)])
    sources.value = ds
    rules.value = r
  } catch (err) {
    errorMsg.value = extractApiError(err, '加载对账规则失败')
  }
}

function openEditModal(r: ReconciliationRule) {
  errorMsg.value = ''
  editTarget.value = r
  editForm.name = r.name
  editForm.amount_tolerance = r.amount_tolerance
  editForm.enable_1_to_n = r.enable_1_to_n
  editForm.enable_n_to_1 = r.enable_n_to_1
  editForm.enable_subset_match = r.enable_subset_match
  editForm.cross_period_days = r.cross_period_days
  editForm.carryover_window_days = r.carryover_window_days ?? 31
  editForm.is_active = r.is_active
  editOpen.value = true
}

async function submitEdit() {
  if (!editTarget.value) return
  editing.value = true
  errorMsg.value = ''
  successMsg.value = ''
  try {
    await updateRuleApi(editTarget.value.id, {
      name: editForm.name.trim(),
      amount_tolerance: editForm.amount_tolerance.trim(),
      enable_1_to_n: editForm.enable_1_to_n,
      enable_n_to_1: editForm.enable_n_to_1,
      enable_subset_match: editForm.enable_subset_match,
      cross_period_days: Number(editForm.cross_period_days),
      carryover_window_days: Number(editForm.carryover_window_days),
      is_active: editForm.is_active,
    })
    editOpen.value = false
    successMsg.value = `规则「${editForm.name.trim()}」已更新并记录审计快照`
    await load()
  } catch (err) {
    errorMsg.value = extractApiError(err, '更新对账规则失败')
  } finally {
    editing.value = false
  }
}

async function toggleRuleActive(r: ReconciliationRule) {
  errorMsg.value = ''
  successMsg.value = ''
  try {
    await updateRuleApi(r.id, { is_active: !r.is_active })
    successMsg.value = r.is_active ? `已停用规则「${r.name}」` : `已重新启用规则「${r.name}」`
    await load()
  } catch (err) {
    errorMsg.value = extractApiError(err, '切换规则状态失败')
  }
}

function openCreateModal() {
  errorMsg.value = ''
  showAdvancedKeys.value = false
  const active = sources.value.filter((s) => s.is_active)
  form.name = ''
  form.recon_scope = 'ORDER_PAYMENT'
  form.left_source_id = active[0]?.id || ''
  form.right_source_id = active[1]?.id || active[0]?.id || ''
  form.third_source_id = active[2]?.id || ''
  form.amount_field = 'gross_amount'
  form.amount_tolerance = '0.0100'
  form.enable_1_to_n = true
  form.enable_n_to_1 = true
  form.enable_subset_match = false
  form.cross_period_days = 1
  form.carryover_window_days = 31
  form.s1_left_key = 'business_key'
  form.s1_right_key = 'business_key'
  form.s2_left_key = 'business_key'
  form.s2_right_key = 'parent_business_key'
  form.s3_left_key = 'parent_business_key'
  form.s3_right_key = 'business_key'
  createOpen.value = true
}

async function submitCreate() {
  saving.value = true
  errorMsg.value = ''
  successMsg.value = ''
  try {
    const match_key_config: Record<string, string> = showAdvancedKeys.value
      ? {
          s1_left_key: form.s1_left_key,
          s1_right_key: form.s1_right_key,
          s2_left_key: form.s2_left_key,
          s2_right_key: form.s2_right_key,
          s3_left_key: form.s3_left_key,
          s3_right_key: form.s3_right_key,
        }
      : {}
    await createRuleApi({
      name: form.name.trim(),
      recon_scope: form.recon_scope,
      left_source_id: form.left_source_id,
      right_source_id: form.right_source_id,
      third_source_id: form.recon_scope === 'THREE_WAY' && form.third_source_id ? form.third_source_id : null,
      amount_field: form.amount_field,
      amount_tolerance: form.amount_tolerance.trim(),
      enable_1_to_n: form.enable_1_to_n,
      enable_n_to_1: form.enable_n_to_1,
      enable_subset_match: form.enable_subset_match,
      cross_period_days: Number(form.cross_period_days),
      carryover_window_days: Number(form.carryover_window_days),
      match_key_config,
    })
    createOpen.value = false
    successMsg.value = '对账规则已保存并生效'
    await load()
  } catch (err) {
    errorMsg.value = extractApiError(err, '创建对账规则失败')
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>

<template>
  <AppLayout>
    <div class="page-header">
      <div>
        <h1 class="page-title">对账规则配置</h1>
        <p class="page-desc">定义两方或三方确定性核对策略、Decimal 容差阈值、拆合单算法与跨期挂账滚存窗口。</p>
      </div>
      <div class="page-actions">
        <button class="btn btn-outline" @click="load">刷新规则</button>
        <button v-if="canManage" class="btn btn-primary" @click="openCreateModal">+ 新建对账规则</button>
      </div>
    </div>

    <div v-if="errorMsg" class="alert-error">{{ errorMsg }}</div>
    <div v-if="successMsg" class="alert-success">{{ successMsg }}</div>

    <section class="card card-flush">
      <div class="toolbar">
        <div class="toolbar-group">
          <select v-model="filterScope" class="select select-sm" style="width: 180px">
            <option value="">全部对账范围</option>
            <option value="ORDER_PAYMENT">订单 vs 支付</option>
            <option value="ORDER_ERP">订单 vs ERP</option>
            <option value="PAYMENT_ERP">支付 vs ERP</option>
            <option value="THREE_WAY">三方联合核对</option>
          </select>
          <input
            v-model="keyword"
            class="input input-sm"
            style="width: 240px"
            placeholder="搜索规则名称..."
          />
          <label class="check-item">
            <input v-model="includeInactive" type="checkbox" />
            <span>显示已停用规则</span>
          </label>
        </div>
        <span class="muted" style="font-size: 12.5px">共 {{ filteredRules.length }} 条规则</span>
      </div>

      <div class="table-wrap">
        <table class="table">
          <thead>
            <tr>
              <th>规则名称</th>
              <th>对账范围</th>
              <th>参与核对系统</th>
              <th>金额口径与容差</th>
              <th>匹配引擎策略</th>
              <th>跨期与挂账窗口</th>
              <th>状态</th>
              <th v-if="canManage" style="width: 145px">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="r in filteredRules" :key="r.id">
              <td>
                <div class="cell-primary">{{ r.name }}</div>
                <div class="cell-sub">v{{ r.version }} · {{ formatDateTime(r.created_at).slice(0, 16) }}</div>
              </td>
              <td><StatusBadge :meta="getReconScopeMeta(r.recon_scope)" /></td>
              <td>
                <div class="pair-text">
                  <span>{{ sourceLabel(r.left_source_id) }}</span>
                  <span class="muted">↔</span>
                  <span>{{ sourceLabel(r.right_source_id) }}</span>
                  <template v-if="r.third_source_id">
                    <span class="muted">↔</span>
                    <span>{{ sourceLabel(r.third_source_id) }}</span>
                  </template>
                </div>
              </td>
              <td class="col-nowrap">
                <div><strong>{{ r.amount_field === 'gross_amount' ? '交易原额' : '扣除手续费净额' }}</strong></div>
                <div class="cell-sub mono">容差 ±¥{{ r.amount_tolerance }}</div>
              </td>
              <td>
                <div class="strategy-pills">
                  <span class="badge badge-gray">1:1 精确</span>
                  <span v-if="r.enable_1_to_n" class="badge badge-green">1:N 拆单</span>
                  <span v-if="r.enable_n_to_1" class="badge badge-blue">N:1 合并</span>
                  <span v-if="r.enable_subset_match" class="badge badge-purple">子集和</span>
                  <span v-if="r.match_key_config && Object.keys(r.match_key_config).length > 0" class="badge badge-amber">
                    自定义匹配键
                  </span>
                </div>
              </td>
              <td class="col-nowrap">
                <div>跨期容忍 <strong>T±{{ r.cross_period_days }} 天</strong></div>
                <div class="cell-sub">挂账滚存有效 {{ r.carryover_window_days ?? 31 }} 天</div>
              </td>
              <td class="col-nowrap">
                <StatusBadge
                  :label="r.is_active ? '生效中' : '已停用'"
                  :tone="r.is_active ? 'green' : 'gray'"
                  dot
                />
              </td>
              <td v-if="canManage" class="col-nowrap">
                <div class="row-actions">
                  <button class="btn btn-outline btn-sm" @click="openEditModal(r)">编辑</button>
                  <button
                    class="btn btn-sm"
                    :class="r.is_active ? 'btn-danger-outline' : 'btn-outline'"
                    @click="toggleRuleActive(r)"
                  >
                    {{ r.is_active ? '停用' : '启用' }}
                  </button>
                </div>
              </td>
            </tr>
            <tr v-if="filteredRules.length === 0">
              <td :colspan="canManage ? 8 : 7" class="empty-state">
                <div class="empty-state-title">尚未配置对账规则</div>
                <div class="empty-state-desc">点击右上角「新建对账规则」配置业务核对关系与容差口径。</div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- Create Rule Modal -->
    <ModalDialog
      :open="createOpen"
      title="新建确定性对账规则"
      subtitle="所有金额比较均在引擎层使用 Decimal 银行家舍入（ROUND_HALF_EVEN）精确执行"
      width="700px"
      @close="createOpen = false"
    >
      <form id="create-rule-form" @submit.prevent="submitCreate">
        <div class="grid-2">
          <div class="form-group">
            <label class="field-label">规则名称 *</label>
            <input v-model="form.name" class="input" placeholder="如：商城订单 vs 支付宝日清规则" required />
          </div>
          <div class="form-group">
            <label class="field-label">对账范围 *</label>
            <select v-model="form.recon_scope" class="select">
              <option value="ORDER_PAYMENT">订单 vs 支付（两方核对）</option>
              <option value="ORDER_ERP">订单 vs ERP（两方核对）</option>
              <option value="PAYMENT_ERP">支付 vs ERP（两方核对）</option>
              <option value="THREE_WAY">订单 + 支付 + ERP（三方联合核对）</option>
            </select>
          </div>
        </div>

        <div class="grid-2">
          <div class="form-group">
            <label class="field-label">左侧基准数据源（LEFT）*</label>
            <select v-model="form.left_source_id" class="select" required>
              <option value="" disabled>请选择</option>
              <option v-for="s in sources.filter((i) => i.is_active)" :key="s.id" :value="s.id">
                {{ s.name }} ({{ s.code }})
              </option>
            </select>
          </div>
          <div class="form-group">
            <label class="field-label">右侧核对数据源（RIGHT）*</label>
            <select v-model="form.right_source_id" class="select" required>
              <option value="" disabled>请选择</option>
              <option v-for="s in sources.filter((i) => i.is_active)" :key="s.id" :value="s.id">
                {{ s.name }} ({{ s.code }})
              </option>
            </select>
          </div>
        </div>

        <div v-if="form.recon_scope === 'THREE_WAY'" class="form-group">
          <label class="field-label">第三核对数据源（ERP / THIRD）*</label>
          <select v-model="form.third_source_id" class="select" required>
            <option value="" disabled>请选择 ERP 数据源</option>
            <option v-for="s in sources.filter((i) => i.is_active)" :key="s.id" :value="s.id">
              {{ s.name }} ({{ s.code }})
            </option>
          </select>
        </div>

        <div class="grid-2">
          <div class="form-group">
            <label class="field-label">金额比较口径</label>
            <select v-model="form.amount_field" class="select">
              <option value="gross_amount">交易原额（gross_amount）</option>
              <option value="net_amount">扣除手续费净额（net_amount）</option>
            </select>
          </div>
          <div class="form-group">
            <label class="field-label">金额容差阈值（精确小数字符串）</label>
            <input v-model="form.amount_tolerance" class="input mono" placeholder="0.0100" required />
            <div class="field-hint">差额绝对值 ≤ 该值时判定为容差平账；0.0000 表示分厘不差。</div>
          </div>
        </div>

        <div class="grid-2">
          <div class="form-group">
            <label class="field-label">单任务跨期容忍天数（T±N）</label>
            <input v-model.number="form.cross_period_days" class="input" type="number" min="0" max="30" />
          </div>
          <div class="form-group">
            <label class="field-label">跨期挂账滚存有效天数（Carryover）</label>
            <input v-model.number="form.carryover_window_days" class="input" type="number" min="1" max="180" />
            <div class="field-hint">超过该天数未自动冲销的挂账将自动标记为超期预警。</div>
          </div>
        </div>

        <div class="strategy-box">
          <div class="field-label" style="margin-bottom: 8px">复杂匹配算法开关（1:1 精确匹配默认开启）</div>
          <div class="checkbox-row">
            <label class="check-item">
              <input v-model="form.enable_1_to_n" type="checkbox" />
              <span>1:N 拆单匹配（一笔主单对应多笔支付/退款）</span>
            </label>
            <label class="check-item">
              <input v-model="form.enable_n_to_1" type="checkbox" />
              <span>N:1 合并匹配（多笔订单合并一次支付）</span>
            </label>
            <label class="check-item">
              <input v-model="form.enable_subset_match" type="checkbox" />
              <span>受限子集和回溯匹配（适用于无明确关联键的合并打款）</span>
            </label>
          </div>
        </div>

        <div class="advanced-keys-box">
          <div class="advanced-head">
            <span class="field-label" style="margin: 0">高级匹配键配置（match_key_config，可选）</span>
            <button type="button" class="btn btn-ghost btn-sm" @click="showAdvancedKeys = !showAdvancedKeys">
              {{ showAdvancedKeys ? '收起' : '自定义关联字段' }}
            </button>
          </div>
          <div v-if="showAdvancedKeys" class="grid-2" style="margin-top: 10px">
            <div class="form-group">
              <label class="field-label">1:1 左侧匹配键（s1_left_key）</label>
              <select v-model="form.s1_left_key" class="select select-sm">
                <option value="business_key">business_key（主业务单号）</option>
                <option value="parent_business_key">parent_business_key（上级单号）</option>
                <option value="external_ref_key">external_ref_key（第三方流水号）</option>
              </select>
            </div>
            <div class="form-group">
              <label class="field-label">1:1 右侧匹配键（s1_right_key）</label>
              <select v-model="form.s1_right_key" class="select select-sm">
                <option value="business_key">business_key（主业务单号）</option>
                <option value="parent_business_key">parent_business_key（上级单号）</option>
                <option value="external_ref_key">external_ref_key（第三方流水号）</option>
              </select>
            </div>
            <div class="form-group">
              <label class="field-label">1:N 左侧键（s2_left_key）</label>
              <select v-model="form.s2_left_key" class="select select-sm">
                <option value="business_key">business_key</option>
                <option value="parent_business_key">parent_business_key</option>
                <option value="external_ref_key">external_ref_key</option>
              </select>
            </div>
            <div class="form-group">
              <label class="field-label">1:N 右侧聚合键（s2_right_key）</label>
              <select v-model="form.s2_right_key" class="select select-sm">
                <option value="parent_business_key">parent_business_key</option>
                <option value="business_key">business_key</option>
                <option value="external_ref_key">external_ref_key</option>
              </select>
            </div>
            <div class="form-group">
              <label class="field-label">N:1 左侧聚合键（s3_left_key）</label>
              <select v-model="form.s3_left_key" class="select select-sm">
                <option value="parent_business_key">parent_business_key</option>
                <option value="business_key">business_key</option>
                <option value="external_ref_key">external_ref_key</option>
              </select>
            </div>
            <div class="form-group">
              <label class="field-label">N:1 右侧键（s3_right_key）</label>
              <select v-model="form.s3_right_key" class="select select-sm">
                <option value="business_key">business_key</option>
                <option value="parent_business_key">parent_business_key</option>
                <option value="external_ref_key">external_ref_key</option>
              </select>
            </div>
          </div>
        </div>
      </form>
      <template #footer>
        <button class="btn btn-outline" type="button" @click="createOpen = false">取消</button>
        <button class="btn btn-primary" type="submit" form="create-rule-form" :disabled="saving">
          {{ saving ? '保存中...' : '确认创建规则' }}
        </button>
      </template>
    </ModalDialog>

    <!-- Edit Rule Modal -->
    <ModalDialog
      :open="editOpen"
      title="编辑对账规则参数"
      :subtitle="editTarget ? `规则版本 v${editTarget.version} · 修改匹配参数将自动递增版本号，不影响历史任务快照` : ''"
      width="620px"
      @close="editOpen = false"
    >
      <form id="edit-rule-form" @submit.prevent="submitEdit">
        <div class="grid-2">
          <div class="form-group">
            <label class="field-label">规则名称 *</label>
            <input v-model="editForm.name" class="input" required />
          </div>
          <div class="form-group">
            <label class="field-label">金额容差阈值（Decimal）*</label>
            <input v-model="editForm.amount_tolerance" class="input mono" required />
          </div>
        </div>
        <div class="grid-2">
          <div class="form-group">
            <label class="field-label">跨期容忍天数（T±N）</label>
            <input v-model.number="editForm.cross_period_days" class="input" type="number" min="0" max="31" />
          </div>
          <div class="form-group">
            <label class="field-label">跨期挂账滚存有效天数</label>
            <input v-model.number="editForm.carryover_window_days" class="input" type="number" min="0" max="365" />
          </div>
        </div>
        <div class="strategy-box" style="margin-bottom: 12px">
          <div class="checkbox-row">
            <label class="check-item">
              <input v-model="editForm.enable_1_to_n" type="checkbox" />
              <span>启用 1:N 拆单匹配</span>
            </label>
            <label class="check-item">
              <input v-model="editForm.enable_n_to_1" type="checkbox" />
              <span>启用 N:1 合并匹配</span>
            </label>
            <label class="check-item">
              <input v-model="editForm.enable_subset_match" type="checkbox" />
              <span>启用受限子集和回溯匹配</span>
            </label>
          </div>
        </div>
        <label class="check-item">
          <input v-model="editForm.is_active" type="checkbox" />
          <span>保持该规则生效启用</span>
        </label>
      </form>
      <template #footer>
        <button class="btn btn-outline" type="button" @click="editOpen = false">取消</button>
        <button class="btn btn-primary" type="submit" form="edit-rule-form" :disabled="editing">
          {{ editing ? '保存中...' : '保存变更' }}
        </button>
      </template>
    </ModalDialog>
  </AppLayout>
</template>

<style scoped>
.pair-text {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 12.5px;
}

.strategy-pills {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
}

.strategy-box {
  padding: 12px 14px;
  border: 1px solid var(--border-color);
  border-radius: 8px;
  background: #f8fafc;
}

.advanced-keys-box {
  margin-top: 12px;
  padding: 10px 14px;
  border: 1px dashed var(--border-color);
  border-radius: 8px;
  background: #fcfdff;
}

.advanced-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.checkbox-row {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.check-item {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: var(--text-secondary);
  cursor: pointer;
}
</style>
