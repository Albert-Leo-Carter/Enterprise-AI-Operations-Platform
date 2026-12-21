<script setup lang="ts">
import MoneyText from './MoneyText.vue'
import StatusBadge from './StatusBadge.vue'
import { getStandardStatusMeta } from '@/utils/formatters'

defineProps<{
  left: Array<Record<string, string | null>>
  right: Array<Record<string, string | null>>
  third: Array<Record<string, string | null>>
  showThird?: boolean
}>()
</script>

<template>
  <div class="diff-grid">
    <div class="diff-col">
      <div class="col-head">
        <span class="col-title">左侧基准流水（LEFT）</span>
        <span class="badge badge-gray">{{ left.length }} 笔</span>
      </div>
      <div v-if="left.length === 0" class="empty-side">无匹配流水（基准侧单边缺失）</div>
      <div v-for="tx in left" :key="String(tx.id)" class="tx-box">
        <div class="tx-top">
          <strong class="mono">{{ tx.business_key }}</strong>
          <StatusBadge :meta="getStandardStatusMeta(tx.standard_status)" />
        </div>
        <div class="tx-amounts">
          <div>
            <span class="tx-label">原额</span>
            <MoneyText :amount="tx.gross_amount || '0.0000'" />
          </div>
          <div>
            <span class="tx-label">手续费</span>
            <MoneyText :amount="tx.fee_amount || '0.0000'" />
          </div>
          <div>
            <span class="tx-label">净额</span>
            <MoneyText :amount="tx.net_amount || tx.gross_amount || '0.0000'" />
          </div>
        </div>
        <div class="tx-meta">
          <span>类型: {{ tx.trans_type || '-' }}</span>
          <span>业务日: {{ tx.biz_date || '-' }}</span>
        </div>
      </div>
    </div>

    <div class="diff-col">
      <div class="col-head">
        <span class="col-title">右侧核对流水（RIGHT）</span>
        <span class="badge badge-gray">{{ right.length }} 笔</span>
      </div>
      <div v-if="right.length === 0" class="empty-side">无匹配流水（核对侧单边缺失）</div>
      <div v-for="tx in right" :key="String(tx.id)" class="tx-box">
        <div class="tx-top">
          <strong class="mono">{{ tx.business_key }}</strong>
          <StatusBadge :meta="getStandardStatusMeta(tx.standard_status)" />
        </div>
        <div class="tx-amounts">
          <div>
            <span class="tx-label">原额</span>
            <MoneyText :amount="tx.gross_amount || '0.0000'" />
          </div>
          <div>
            <span class="tx-label">手续费</span>
            <MoneyText :amount="tx.fee_amount || '0.0000'" />
          </div>
          <div>
            <span class="tx-label">净额</span>
            <MoneyText :amount="tx.net_amount || tx.gross_amount || '0.0000'" />
          </div>
        </div>
        <div class="tx-meta">
          <span>父单号: {{ tx.parent_business_key || '-' }}</span>
          <span>业务日: {{ tx.biz_date || '-' }}</span>
        </div>
      </div>
    </div>

    <div v-if="showThird || third.length > 0" class="diff-col">
      <div class="col-head">
        <span class="col-title">第三系统流水（ERP）</span>
        <span class="badge badge-gray">{{ third.length }} 笔</span>
      </div>
      <div v-if="third.length === 0" class="empty-side">无匹配流水（ERP 侧单边缺失）</div>
      <div v-for="tx in third" :key="String(tx.id)" class="tx-box">
        <div class="tx-top">
          <strong class="mono">{{ tx.business_key }}</strong>
          <StatusBadge :meta="getStandardStatusMeta(tx.standard_status)" />
        </div>
        <div class="tx-amounts">
          <div>
            <span class="tx-label">原额</span>
            <MoneyText :amount="tx.gross_amount || '0.0000'" />
          </div>
          <div>
            <span class="tx-label">净额</span>
            <MoneyText :amount="tx.net_amount || tx.gross_amount || '0.0000'" />
          </div>
        </div>
        <div class="tx-meta">
          <span>关联单号: {{ tx.parent_business_key || '-' }}</span>
          <span>业务日: {{ tx.biz_date || '-' }}</span>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.diff-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 12px;
}

.diff-col {
  border: 1px solid var(--border-color);
  border-radius: 9px;
  padding: 12px;
  background: #f8fafc;
}

.col-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}

.col-title {
  font-size: 12.5px;
  font-weight: 700;
  color: var(--text-secondary);
}

.tx-box {
  background: #ffffff;
  border: 1px solid var(--border-color);
  border-radius: 7px;
  padding: 10px;
  margin-bottom: 8px;
  font-size: 12px;
}

.tx-box:last-child {
  margin-bottom: 0;
}

.tx-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.tx-amounts {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed #e2e8f0;
}

.tx-label {
  color: var(--text-muted);
  margin-right: 4px;
}

.tx-meta {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  margin-top: 6px;
  color: var(--text-muted);
  font-size: 11.5px;
}

.empty-side {
  padding: 14px 10px;
  text-align: center;
  border-radius: 6px;
  background: #fef2f2;
  color: #b91c1c;
  font-size: 12px;
  border: 1px dashed #fecaca;
}
</style>
