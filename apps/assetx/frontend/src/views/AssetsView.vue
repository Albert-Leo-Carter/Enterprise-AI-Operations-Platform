<template>
  <div class="assetx-page">
    <div class="assetx-page-header">
      <div>
        <h1 class="assetx-page-title">固定与无形资产全生命周期台账</h1>
        <p class="assetx-page-subtitle">
          维护资产编号/原值/残值率/折旧年限、受控四态流转与不可逆报废锁定（DISPOSED 全链路阻断）
        </p>
      </div>
      <el-button
        type="primary"
        :disabled="!auth.canWrite('assetx:asset:manage')"
        data-testid="create-asset-btn"
        @click="openCreateDialog"
      >
        + 资产建账登记
      </el-button>
    </div>

    <!-- KPI Cards (Zero fake data, honest empty states) -->
    <div class="assetx-kpi-grid">
      <div class="assetx-kpi-card">
        <div class="assetx-kpi-label">台账资产总数</div>
        <div class="assetx-kpi-value" data-testid="kpi-asset-total">{{ assets.length }}</div>
        <div class="assetx-kpi-sub">
          <span>固定 {{ fixedCount }}</span>
          <span>无形 {{ intangibleCount }}</span>
        </div>
      </div>

      <div class="assetx-kpi-card">
        <div class="assetx-kpi-label">在用 / 闲置 / 维保</div>
        <div class="assetx-kpi-value">{{ inUseCount }} / {{ idleCount }} / {{ maintenanceCount }}</div>
        <div class="assetx-kpi-sub">
          <span>在役资产合计 {{ assets.length - disposedCount }}</span>
        </div>
      </div>

      <div class="assetx-kpi-card">
        <div class="assetx-kpi-label">已报废锁定 (DISPOSED)</div>
        <div class="assetx-kpi-value" data-testid="kpi-disposed-count">{{ disposedCount }}</div>
        <div class="assetx-kpi-sub">
          <span>不可逆终态（ASSETX_ASSET_DISPOSED）</span>
        </div>
      </div>

      <div class="assetx-kpi-card">
        <div class="assetx-kpi-label">分币种账面净值汇总 (Decimal)</div>
        <div v-if="Object.keys(nbvTotalsByCurrency).length === 0" class="assetx-kpi-value">—</div>
        <div v-else class="assetx-ccy-pills" data-testid="kpi-nbv-by-currency">
          <el-tag
            v-for="(amt, ccy) in nbvTotalsByCurrency"
            :key="ccy"
            type="success"
            effect="plain"
            class="assetx-mono"
          >
            {{ formatCurrencyAmount(ccy, amt) }}
          </el-tag>
        </div>
        <div class="assetx-kpi-sub">
          <span>严禁跨币种混合加总</span>
        </div>
      </div>
    </div>

    <!-- Filter & Asset Table -->
    <section class="assetx-card">
      <div class="assetx-toolbar">
        <el-select
          v-model="filters.status"
          clearable
          placeholder="状态筛选"
          style="width: 140px"
          @change="loadAssets"
        >
          <el-option label="在用 (IN_USE)" value="IN_USE" />
          <el-option label="闲置 (IDLE)" value="IDLE" />
          <el-option label="维保 (MAINTENANCE)" value="MAINTENANCE" />
          <el-option label="已报废 (DISPOSED)" value="DISPOSED" />
        </el-select>

        <el-select
          v-model="filters.asset_type"
          clearable
          placeholder="资产类型"
          style="width: 130px"
          @change="loadAssets"
        >
          <el-option label="固定资产 (FIXED)" value="FIXED" />
          <el-option label="无形资产 (INTANGIBLE)" value="INTANGIBLE" />
        </el-select>

        <el-input
          v-model="filters.department_code"
          clearable
          placeholder="部门编码 (如 OPS-01)"
          style="width: 160px"
          @keyup.enter="loadAssets"
          @clear="loadAssets"
        />

        <el-input
          v-model="filters.currency"
          clearable
          placeholder="币种 (如 CNY/USD)"
          style="width: 140px"
          @keyup.enter="loadAssets"
          @clear="loadAssets"
        />

        <el-button :loading="loading" @click="loadAssets">查询刷新</el-button>
      </div>

      <el-alert v-if="loadError" type="error" :title="loadError" show-icon :closable="false" style="margin-bottom: 12px" />

      <div class="assetx-table-scroll">
        <el-table :data="assets" v-loading="loading" stripe border empty-text="当前租户暂无资产台账记录，请先登记建账">
          <el-table-column label="资产编号 / 条码" min-width="155">
            <template #default="{ row }">
              <div class="assetx-mono" style="font-weight: 600">{{ row.asset_code }}</div>
              <div class="assetx-mono" style="font-size: 11px; color: #64748b">{{ row.barcode }}</div>
            </template>
          </el-table-column>

          <el-table-column label="资产名称 / 类型" min-width="180">
            <template #default="{ row }">
              <div style="font-weight: 500">{{ row.asset_name }}</div>
              <div style="margin-top: 2px; display: flex; gap: 4px; align-items: center">
                <el-tag size="small" :type="row.asset_type === 'FIXED' ? 'primary' : 'info'" effect="plain">
                  {{ row.asset_type === 'FIXED' ? '固定资产' : '无形资产' }}
                </el-tag>
                <span style="font-size: 11px; color: #64748b">{{ row.asset_category }}</span>
              </div>
            </template>
          </el-table-column>

          <el-table-column label="部门 / 保管人" min-width="135">
            <template #default="{ row }">
              <div class="assetx-mono">{{ row.department_code }}</div>
              <div style="font-size: 12px; color: #64748b">{{ row.custodian_name || '—' }}</div>
            </template>
          </el-table-column>

          <el-table-column label="原值 / 残值率" min-width="155" align="right">
            <template #default="{ row }">
              <div class="assetx-mono">{{ formatCurrencyAmount(row.currency, row.acquisition_cost) }}</div>
              <div style="font-size: 11px; color: #64748b">
                残值率 {{ formatPercent(row.salvage_rate) }} · {{ row.useful_life_months }}月
              </div>
            </template>
          </el-table-column>

          <el-table-column label="账面净值 (NBV)" min-width="150" align="right">
            <template #default="{ row }">
              <div class="assetx-mono" style="font-weight: 600">
                {{ formatCurrencyAmount(row.currency, row.net_book_value) }}
              </div>
              <div style="font-size: 11px; color: #64748b">
                {{ row.depreciation_method === 'DOUBLE_DECLINING' ? '双倍余额递减' : '直线法' }}
              </div>
            </template>
          </el-table-column>

          <el-table-column label="状态" width="118">
            <template #default="{ row }">
              <el-tag :type="statusTagType(row.status)" size="small" effect="dark">
                {{ statusLabel(row.status) }}
              </el-tag>
            </template>
          </el-table-column>

          <el-table-column label="操作" width="240" fixed="right">
            <template #default="{ row }">
              <div style="display: flex; gap: 6px; flex-wrap: wrap">
                <el-button size="small" link type="primary" @click="openAssetDetail(row)">详情</el-button>
                <el-button
                  size="small"
                  link
                  type="success"
                  :disabled="!auth.canWrite('assetx:asset:manage') || row.status === 'DISPOSED'"
                  :title="row.status === 'DISPOSED' ? 'ASSETX_ASSET_DISPOSED：已报废资产禁止领用' : ''"
                  @click="openAssignDialog(row)"
                >
                  领用
                </el-button>
                <el-button
                  size="small"
                  link
                  :type="row.status === 'DISPOSED' ? 'info' : 'warning'"
                  :disabled="!auth.canWrite('assetx:asset:manage') || row.status === 'DISPOSED'"
                  :data-testid="`transition-asset-${row.asset_code}`"
                  @click="openTransitionDialog(row)"
                >
                  {{ row.status === 'DISPOSED' ? '已报废锁定' : '状态流转' }}
                </el-button>
              </div>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <!-- Create Asset Dialog -->
    <el-dialog v-model="createDialogVisible" title="固定 / 无形资产建账登记" width="600px" destroy-on-close>
      <el-form :model="createForm" label-position="top">
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 12px">
          <el-form-item label="资产编号 (asset_code)" required>
            <el-input v-model="createForm.asset_code" placeholder="例如：AST-SRV-001" data-testid="asset-code-input" />
          </el-form-item>
          <el-form-item label="资产条码 (barcode)" required>
            <el-input v-model="createForm.barcode" placeholder="例如：BC-2026-0001" data-testid="asset-barcode-input" />
          </el-form-item>
        </div>

        <el-form-item label="资产名称" required>
          <el-input v-model="createForm.asset_name" placeholder="例如：AI 推理集群 GPU 服务器" data-testid="asset-name-input" />
        </el-form-item>

        <div style="display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 12px">
          <el-form-item label="资产类型">
            <el-select v-model="createForm.asset_type" style="width: 100%" data-testid="asset-type-select">
              <el-option label="固定资产 (FIXED)" value="FIXED" />
              <el-option label="无形资产 (INTANGIBLE)" value="INTANGIBLE" />
            </el-select>
          </el-form-item>
          <el-form-item label="资产类别">
            <el-input v-model="createForm.asset_category" placeholder="EQUIPMENT / SOFTWARE" />
          </el-form-item>
          <el-form-item label="初始状态">
            <el-select v-model="createForm.status" style="width: 100%">
              <el-option label="在用 (IN_USE)" value="IN_USE" />
              <el-option label="闲置 (IDLE)" value="IDLE" />
              <el-option label="维保 (MAINTENANCE)" value="MAINTENANCE" />
            </el-select>
          </el-form-item>
        </div>

        <div style="display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 12px">
          <el-form-item label="币种 (ISO)" required>
            <el-select v-model="createForm.currency" style="width: 100%" data-testid="asset-currency-select">
              <el-option label="CNY" value="CNY" />
              <el-option label="USD" value="USD" />
              <el-option label="EUR" value="EUR" />
              <el-option label="JPY" value="JPY" />
            </el-select>
          </el-form-item>
          <el-form-item label="采购原值 (Decimal)" required>
            <el-input v-model="createForm.acquisition_cost" placeholder="如 120000.00" data-testid="asset-cost-input" />
          </el-form-item>
          <el-form-item label="残值率 [0, 1)" required>
            <el-input v-model="createForm.salvage_rate" placeholder="如 0.05" data-testid="asset-salvage-input" />
          </el-form-item>
        </div>

        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 12px">
          <el-form-item label="折旧年限 (月)" required>
            <el-input-number v-model="createForm.useful_life_months" :min="1" :max="1200" style="width: 100%" />
          </el-form-item>
          <el-form-item label="折旧方法">
            <el-select v-model="createForm.depreciation_method" style="width: 100%" data-testid="asset-method-select">
              <el-option label="直线法 (STRAIGHT_LINE)" value="STRAIGHT_LINE" />
              <el-option label="双倍余额递减法 (DOUBLE_DECLINING)" value="DOUBLE_DECLINING" />
            </el-select>
          </el-form-item>
        </div>

        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 12px">
          <el-form-item label="归属部门" required>
            <el-input v-model="createForm.department_code" placeholder="如 OPS-01" />
          </el-form-item>
          <el-form-item label="存放地点">
            <el-input v-model="createForm.location" placeholder="如 机房 A-03" />
          </el-form-item>
        </div>

        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 12px">
          <el-form-item label="保管人姓名">
            <el-input v-model="createForm.custodian_name" placeholder="可选" />
          </el-form-item>
          <el-form-item label="保管人邮箱">
            <el-input v-model="createForm.custodian_email" placeholder="可选（AI 出站自动脱敏）" />
          </el-form-item>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="createDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" data-testid="submit-create-asset" @click="submitCreateAsset">
          确认建账
        </el-button>
      </template>
    </el-dialog>

    <!-- Status Transition Dialog (with Irreversible DISPOSED Lock Confirmation) -->
    <el-dialog v-model="transitionDialogVisible" title="资产状态受控流转" width="500px" destroy-on-close>
      <div v-if="transitionTarget">
        <p style="margin-top: 0; font-size: 13px; color: #334155">
          资产：<strong class="assetx-mono">{{ transitionTarget.asset_code }}</strong>（当前：{{ statusLabel(transitionTarget.status) }}）
        </p>

        <el-form label-position="top">
          <el-form-item label="目标状态">
            <el-select v-model="transitionForm.target_status" style="width: 100%" data-testid="transition-target-select">
              <el-option
                v-for="opt in allowedNextStatuses(transitionTarget.status)"
                :key="opt"
                :label="`${statusLabel(opt)} (${opt})`"
                :value="opt"
              />
            </el-select>
          </el-form-item>

          <el-alert
            v-if="transitionForm.target_status === 'DISPOSED'"
            type="error"
            show-icon
            :closable="false"
            style="margin-bottom: 14px"
            title="高风险不可逆操作：流转至 DISPOSED（已报废）后将永久锁定，后端与前端全链路阻断状态回退、领用、调拨、处置及折旧计提（409 ASSETX_ASSET_DISPOSED）！"
          />

          <el-form-item
            v-if="transitionForm.target_status === 'DISPOSED'"
            :label="`请输入资产编号 ${transitionTarget.asset_code} 以确认不可逆报废`"
            required
          >
            <el-input
              v-model="transitionForm.confirm_code"
              :placeholder="transitionTarget.asset_code"
              data-testid="dispose-confirm-code"
            />
          </el-form-item>

          <el-form-item label="流转/报废原因">
            <el-input v-model="transitionForm.reason" type="textarea" :rows="2" placeholder="填写状态变更或报废依据" />
          </el-form-item>
        </el-form>
      </div>
      <template #footer>
        <el-button @click="transitionDialogVisible = false">取消</el-button>
        <el-button
          :type="transitionForm.target_status === 'DISPOSED' ? 'danger' : 'primary'"
          :loading="submitting"
          data-testid="submit-transition-asset"
          @click="submitTransition"
        >
          {{ transitionForm.target_status === 'DISPOSED' ? '确认不可逆报废' : '确认流转' }}
        </el-button>
      </template>
    </el-dialog>

    <!-- Assign / Checkout Dialog -->
    <el-dialog v-model="assignDialogVisible" title="资产领用 / 保管人分配" width="460px" destroy-on-close>
      <div v-if="assignTarget">
        <p style="margin-top: 0; font-size: 13px; color: #334155">
          资产：<strong class="assetx-mono">{{ assignTarget.asset_code }}</strong>（{{ assignTarget.asset_name }}）
        </p>
        <el-form label-position="top">
          <el-form-item label="领用部门编码" required>
            <el-input v-model="assignForm.department_code" placeholder="如 RD-02" />
          </el-form-item>
          <el-form-item label="保管人姓名" required>
            <el-input v-model="assignForm.custodian_name" placeholder="如 李工" />
          </el-form-item>
          <el-form-item label="保管人邮箱">
            <el-input v-model="assignForm.custodian_email" placeholder="可选" />
          </el-form-item>
          <el-form-item label="领用用途">
            <el-input v-model="assignForm.purpose" placeholder="如 产线研发测试" />
          </el-form-item>
        </el-form>
      </div>
      <template #footer>
        <el-button @click="assignDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitAssign">确认领用</el-button>
      </template>
    </el-dialog>

    <!-- Detail Drawer (Race-Condition Guarded) -->
    <el-drawer
      v-model="detailDrawer.visible.value"
      title="资产全生命周期详情与领用历史"
      size="540px"
      @close="detailDrawer.close()"
    >
      <div v-loading="detailDrawer.loading.value">
        <el-alert
          v-if="detailDrawer.errorMessage.value"
          type="error"
          :title="detailDrawer.errorMessage.value"
          show-icon
          :closable="false"
        />
        <template v-else-if="detailDrawer.data.value">
          <el-alert
            v-if="detailDrawer.data.value.asset.status === 'DISPOSED'"
            type="error"
            show-icon
            :closable="false"
            style="margin-bottom: 14px"
            data-testid="disposed-lock-alert"
            title="ASSETX_ASSET_DISPOSED：该资产已处于不可逆报废终态，全链路写操作与折旧计提均已永久阻断。"
          />

          <el-descriptions :column="2" border size="small">
            <el-descriptions-item label="资产编号">
              <span class="assetx-mono">{{ detailDrawer.data.value.asset.asset_code }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="条码">
              <span class="assetx-mono">{{ detailDrawer.data.value.asset.barcode }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="资产名称" :span="2">
              {{ detailDrawer.data.value.asset.asset_name }}
            </el-descriptions-item>
            <el-descriptions-item label="资产类型">
              {{ detailDrawer.data.value.asset.asset_type }} / {{ detailDrawer.data.value.asset.asset_category }}
            </el-descriptions-item>
            <el-descriptions-item label="当前状态">
              <el-tag :type="statusTagType(detailDrawer.data.value.asset.status)" size="small">
                {{ statusLabel(detailDrawer.data.value.asset.status) }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="原值">
              <span class="assetx-mono">
                {{ formatCurrencyAmount(detailDrawer.data.value.asset.currency, detailDrawer.data.value.asset.acquisition_cost, 6) }}
              </span>
            </el-descriptions-item>
            <el-descriptions-item label="预计残值">
              <span class="assetx-mono">
                {{ formatCurrencyAmount(detailDrawer.data.value.asset.currency, detailDrawer.data.value.asset.salvage_value, 6) }}
                ({{ formatPercent(detailDrawer.data.value.asset.salvage_rate) }})
              </span>
            </el-descriptions-item>
            <el-descriptions-item label="累计折旧">
              <span class="assetx-mono">
                {{ formatCurrencyAmount(detailDrawer.data.value.asset.currency, detailDrawer.data.value.asset.accumulated_depreciation, 6) }}
              </span>
            </el-descriptions-item>
            <el-descriptions-item label="账面净值">
              <span class="assetx-mono" style="font-weight: 600">
                {{ formatCurrencyAmount(detailDrawer.data.value.asset.currency, detailDrawer.data.value.asset.net_book_value, 6) }}
              </span>
            </el-descriptions-item>
            <el-descriptions-item label="折旧方法">
              {{ detailDrawer.data.value.asset.depreciation_method }} ({{ detailDrawer.data.value.asset.useful_life_months }}月)
            </el-descriptions-item>
            <el-descriptions-item label="部门 / 位置">
              {{ detailDrawer.data.value.asset.department_code }} / {{ detailDrawer.data.value.asset.location || '—' }}
            </el-descriptions-item>
            <el-descriptions-item v-if="detailDrawer.data.value.asset.disposed_at" label="报废时间" :span="2">
              {{ formatDateTime(detailDrawer.data.value.asset.disposed_at) }} · {{ detailDrawer.data.value.asset.disposal_reason || '—' }}
            </el-descriptions-item>
          </el-descriptions>

          <h4 class="assetx-section-title" style="margin-top: 18px">领用与保管人历史</h4>
          <el-table
            :data="detailDrawer.data.value.assignments"
            size="small"
            border
            empty-text="暂无领用分配记录"
          >
            <el-table-column prop="department_code" label="部门" width="90" />
            <el-table-column prop="custodian_name" label="保管人" width="100" />
            <el-table-column prop="purpose" label="用途" min-width="120" />
            <el-table-column prop="status" label="状态" width="85" />
            <el-table-column label="领用时间" width="145">
              <template #default="{ row }">{{ formatDateTime(row.assigned_at) }}</template>
            </el-table-column>
          </el-table>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  assignAssetApi,
  createAssetApi,
  getAssetApi,
  listAssetAssignmentsApi,
  listAssetsApi,
  transitionAssetApi,
} from '@/api/assetx'
import { extractErrorMessage } from '@/api/client'
import { useDrawerGuard } from '@/composables/useDrawerGuard'
import { useAuthStore } from '@/stores/auth'
import type { AssetAssignment, AssetStatus, AssetType, DepreciationMethod, EnterpriseAsset } from '@/types/assetx'
import {
  formatCurrencyAmount,
  formatDateTime,
  formatPercent,
  isValidPositiveDecimalInput,
  isValidSalvageRate,
  sumAmountsByCurrency,
} from '@/utils/format'

const auth = useAuthStore()

const assets = ref<EnterpriseAsset[]>([])
const loading = ref(false)
const loadError = ref('')
const submitting = ref(false)

const filters = reactive({
  status: '',
  asset_type: '',
  department_code: '',
  currency: '',
})

const fixedCount = computed(() => assets.value.filter((a) => a.asset_type === 'FIXED').length)
const intangibleCount = computed(() => assets.value.filter((a) => a.asset_type === 'INTANGIBLE').length)
const inUseCount = computed(() => assets.value.filter((a) => a.status === 'IN_USE').length)
const idleCount = computed(() => assets.value.filter((a) => a.status === 'IDLE').length)
const maintenanceCount = computed(() => assets.value.filter((a) => a.status === 'MAINTENANCE').length)
const disposedCount = computed(() => assets.value.filter((a) => a.status === 'DISPOSED').length)

const nbvTotalsByCurrency = computed(() =>
  sumAmountsByCurrency(assets.value.map((a) => ({ currency: a.currency, amount: a.net_book_value })))
)

function statusLabel(s: AssetStatus | string): string {
  const map: Record<string, string> = {
    IN_USE: '在用',
    IDLE: '闲置',
    MAINTENANCE: '维保',
    DISPOSED: '已报废',
  }
  return map[s] || s
}

function statusTagType(s: AssetStatus | string): 'success' | 'info' | 'warning' | 'danger' {
  if (s === 'IN_USE') return 'success'
  if (s === 'MAINTENANCE') return 'warning'
  if (s === 'DISPOSED') return 'danger'
  return 'info'
}

function allowedNextStatuses(current: AssetStatus): AssetStatus[] {
  const map: Record<AssetStatus, AssetStatus[]> = {
    IN_USE: ['IDLE', 'MAINTENANCE', 'DISPOSED'],
    IDLE: ['IN_USE', 'MAINTENANCE', 'DISPOSED'],
    MAINTENANCE: ['IN_USE', 'IDLE', 'DISPOSED'],
    DISPOSED: [],
  }
  return map[current] || []
}

async function loadAssets(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    assets.value = await listAssetsApi({
      status: filters.status || undefined,
      asset_type: filters.asset_type || undefined,
      department_code: filters.department_code.trim() || undefined,
      currency: filters.currency.trim() || undefined,
    })
  } catch (err) {
    loadError.value = extractErrorMessage(err, '加载资产台账失败')
  } finally {
    loading.value = false
  }
}

// Create Asset
const createDialogVisible = ref(false)
const createForm = reactive({
  asset_code: '',
  barcode: '',
  asset_name: '',
  asset_type: 'FIXED' as AssetType,
  asset_category: 'EQUIPMENT',
  department_code: 'OPS-01',
  location: '',
  custodian_name: '',
  custodian_email: '',
  currency: 'CNY',
  acquisition_cost: '100000.00',
  salvage_rate: '0.05',
  useful_life_months: 60,
  depreciation_method: 'STRAIGHT_LINE' as DepreciationMethod,
  status: 'IN_USE' as 'IN_USE' | 'IDLE' | 'MAINTENANCE',
})

function openCreateDialog(): void {
  createForm.asset_code = ''
  createForm.barcode = ''
  createForm.asset_name = ''
  createForm.asset_type = 'FIXED'
  createForm.asset_category = 'EQUIPMENT'
  createForm.department_code = 'OPS-01'
  createForm.location = ''
  createForm.custodian_name = ''
  createForm.custodian_email = ''
  createForm.currency = 'CNY'
  createForm.acquisition_cost = '100000.00'
  createForm.salvage_rate = '0.05'
  createForm.useful_life_months = 60
  createForm.depreciation_method = 'STRAIGHT_LINE'
  createForm.status = 'IN_USE'
  createDialogVisible.value = true
}

async function submitCreateAsset(): Promise<void> {
  if (!createForm.asset_code.trim() || !createForm.barcode.trim() || !createForm.asset_name.trim()) {
    ElMessage.warning('请填写完整的资产编号、条码和资产名称')
    return
  }
  if (!isValidPositiveDecimalInput(createForm.acquisition_cost)) {
    ElMessage.warning('采购原值必须为大于 0 的合法数字（最多 6 位小数）')
    return
  }
  if (!isValidSalvageRate(createForm.salvage_rate)) {
    ElMessage.warning('残值率必须在 [0, 1) 范围内（例如 0.05 表示 5%）')
    return
  }

  submitting.value = true
  try {
    await createAssetApi({
      asset_code: createForm.asset_code.trim(),
      barcode: createForm.barcode.trim(),
      asset_name: createForm.asset_name.trim(),
      asset_type: createForm.asset_type,
      asset_category: createForm.asset_category.trim() || 'EQUIPMENT',
      department_code: createForm.department_code.trim() || 'OPS-01',
      location: createForm.location.trim(),
      custodian_name: createForm.custodian_name.trim(),
      custodian_email: createForm.custodian_email.trim(),
      currency: createForm.currency,
      acquisition_cost: createForm.acquisition_cost.trim(),
      salvage_rate: createForm.salvage_rate.trim(),
      useful_life_months: createForm.useful_life_months,
      depreciation_method: createForm.depreciation_method,
      status: createForm.status,
    })
    ElMessage.success('资产建账成功')
    createDialogVisible.value = false
    await loadAssets()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '资产建账失败'))
  } finally {
    submitting.value = false
  }
}

// Transition Asset
const transitionDialogVisible = ref(false)
const transitionTarget = ref<EnterpriseAsset | null>(null)
const transitionForm = reactive({
  target_status: 'IDLE' as AssetStatus,
  reason: '',
  confirm_code: '',
})

function openTransitionDialog(row: EnterpriseAsset): void {
  if (row.status === 'DISPOSED') {
    ElMessage.warning('ASSETX_ASSET_DISPOSED：已报废资产不可逆锁定，禁止状态流转')
    return
  }
  transitionTarget.value = row
  const nextList = allowedNextStatuses(row.status)
  transitionForm.target_status = nextList[0] || 'IDLE'
  transitionForm.reason = ''
  transitionForm.confirm_code = ''
  transitionDialogVisible.value = true
}

async function submitTransition(): Promise<void> {
  if (!transitionTarget.value) return
  if (transitionForm.target_status === 'DISPOSED') {
    if (transitionForm.confirm_code.trim().toUpperCase() !== transitionTarget.value.asset_code.toUpperCase()) {
      ElMessage.warning(`请输入完整的资产编号 ${transitionTarget.value.asset_code} 以确认不可逆报废`)
      return
    }
    try {
      await ElMessageBox.confirm(
        `确认将资产 ${transitionTarget.value.asset_code} 永久报废（DISPOSED）？此操作不可撤销，报废后将永久锁定并阻断全部领用、调拨、处置与折旧计提。`,
        '不可逆报废二次确认',
        { type: 'error', confirmButtonText: '确认永久报废', cancelButtonText: '取消' }
      )
    } catch {
      return
    }
  }

  submitting.value = true
  try {
    await transitionAssetApi(transitionTarget.value.id, {
      target_status: transitionForm.target_status,
      reason: transitionForm.reason.trim(),
    })
    ElMessage.success(`资产 ${transitionTarget.value.asset_code} 状态已更新为 ${transitionForm.target_status}`)
    transitionDialogVisible.value = false
    await loadAssets()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '资产状态流转失败'))
  } finally {
    submitting.value = false
  }
}

// Assign Asset
const assignDialogVisible = ref(false)
const assignTarget = ref<EnterpriseAsset | null>(null)
const assignForm = reactive({
  department_code: '',
  custodian_name: '',
  custodian_email: '',
  purpose: '',
})

function openAssignDialog(row: EnterpriseAsset): void {
  if (row.status === 'DISPOSED') {
    ElMessage.warning('ASSETX_ASSET_DISPOSED：已报废资产禁止领用')
    return
  }
  assignTarget.value = row
  assignForm.department_code = row.department_code
  assignForm.custodian_name = row.custodian_name
  assignForm.custodian_email = row.custodian_email
  assignForm.purpose = ''
  assignDialogVisible.value = true
}

async function submitAssign(): Promise<void> {
  if (!assignTarget.value) return
  if (!assignForm.department_code.trim() || !assignForm.custodian_name.trim()) {
    ElMessage.warning('请填写领用部门编码和保管人姓名')
    return
  }
  submitting.value = true
  try {
    await assignAssetApi(assignTarget.value.id, {
      department_code: assignForm.department_code.trim(),
      custodian_name: assignForm.custodian_name.trim(),
      custodian_email: assignForm.custodian_email.trim(),
      purpose: assignForm.purpose.trim(),
    })
    ElMessage.success('资产领用登记成功')
    assignDialogVisible.value = false
    await loadAssets()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '资产领用失败'))
  } finally {
    submitting.value = false
  }
}

// Detail Drawer
interface AssetDetailBundle {
  asset: EnterpriseAsset
  assignments: AssetAssignment[]
}
const detailDrawer = useDrawerGuard<AssetDetailBundle>()

function openAssetDetail(row: EnterpriseAsset): void {
  void detailDrawer.openWith(
    async (signal) => {
      const [asset, assignments] = await Promise.all([
        getAssetApi(row.id, signal),
        listAssetAssignmentsApi(row.id, signal),
      ])
      return { asset, assignments }
    },
    (err) => extractErrorMessage(err, '加载资产详情失败')
  )
}

onMounted(() => {
  void loadAssets()
})
</script>
