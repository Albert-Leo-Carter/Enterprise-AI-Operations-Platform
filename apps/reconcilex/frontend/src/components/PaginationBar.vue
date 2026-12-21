<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(
  defineProps<{
    total: number
    page: number
    pageSize: number
    pageSizes?: number[]
  }>(),
  {
    pageSizes: () => [20, 50, 100],
  }
)

const emit = defineEmits<{
  (e: 'update:page', page: number): void
  (e: 'update:pageSize', size: number): void
}>()

const totalPages = computed(() => Math.max(1, Math.ceil(props.total / Math.max(1, props.pageSize))))

function go(next: number) {
  const clamped = Math.min(Math.max(1, next), totalPages.value)
  if (clamped !== props.page) {
    emit('update:page', clamped)
  }
}

function onSizeChange(e: Event) {
  const size = Number((e.target as HTMLSelectElement).value)
  emit('update:pageSize', size)
  emit('update:page', 1)
}
</script>

<template>
  <div class="pagination-bar">
    <div class="pagination-info">
      共 <strong>{{ total }}</strong> 条记录 · 第 <strong>{{ page }}</strong> / {{ totalPages }} 页
    </div>
    <div class="pagination-controls">
      <select class="select select-sm size-select" :value="pageSize" @change="onSizeChange">
        <option v-for="s in pageSizes" :key="s" :value="s">{{ s }} 条/页</option>
      </select>
      <button class="btn btn-outline btn-sm" :disabled="page <= 1" @click="go(1)">首页</button>
      <button class="btn btn-outline btn-sm" :disabled="page <= 1" @click="go(page - 1)">上一页</button>
      <button class="btn btn-outline btn-sm" :disabled="page >= totalPages" @click="go(page + 1)">下一页</button>
      <button class="btn btn-outline btn-sm" :disabled="page >= totalPages" @click="go(totalPages)">末页</button>
    </div>
  </div>
</template>

<style scoped>
.pagination-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 12px 18px;
  border-top: 1px solid var(--border-color);
  background: #fafbfd;
  font-size: 12.5px;
  color: var(--text-muted);
}

.pagination-info strong {
  color: var(--text-main);
}

.pagination-controls {
  display: flex;
  align-items: center;
  gap: 6px;
}

.size-select {
  width: auto;
  min-width: 92px;
}
</style>
