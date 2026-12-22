<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">权限管理</h2>
        <p class="page-subtitle">
          EAOP 统一权限目录采用 <code>&lt;app_code&gt;:&lt;resource&gt;:&lt;action&gt;</code> 三段式命名契约，所有权限均由后端网关与领域服务强制校验。
        </p>
      </div>
      <el-button @click="loadData" :loading="loading">刷新目录</el-button>
    </div>

    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">权限总数</div>
        <div class="kpi-value tabular-num">{{ permissions.length }}</div>
        <div class="kpi-sub">覆盖 {{ appCodes.length }} 个接入应用</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">高敏感权限</div>
        <div class="kpi-value tabular-num" style="color: #dc2626">{{ sensitiveCount }}</div>
        <div class="kpi-sub">涉及授权、密码、跨租户与密钥操作</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">资源域数量</div>
        <div class="kpi-value tabular-num">{{ resourceGroups.length }}</div>
        <div class="kpi-sub">按应用与资源域分组展示</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">当前账号已持有权限</div>
        <div class="kpi-value tabular-num" style="color: #2563eb">{{ auth.profile?.permissions.length ?? 0 }}</div>
        <div class="kpi-sub">由后端实时下发至 RS256 令牌与会话</div>
      </div>
    </div>

    <div class="eaop-card">
      <div class="toolbar">
        <el-select v-model="selectedApp" placeholder="全部应用" clearable style="width: 180px">
          <el-option v-for="app in appCodes" :key="app" :label="app" :value="app" />
        </el-select>
        <el-input
          v-model="keyword"
          placeholder="搜索权限码、名称、资源域或描述"
          clearable
          style="width: 320px"
        />
        <el-checkbox v-model="onlySensitive">仅看高敏感权限</el-checkbox>
        <el-checkbox v-model="onlyMine">仅看我已持有的权限</el-checkbox>
      </div>

      <el-alert
        v-if="loadError"
        :title="loadError"
        type="error"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
      />

      <el-empty v-if="!loading && filteredGroups.length === 0" description="未匹配到权限条目" />

      <div v-else class="group-list" v-loading="loading">
        <div v-for="group in filteredGroups" :key="group.key" class="perm-group">
          <div class="perm-group-header">
            <div class="perm-group-title">
              <el-tag size="small" effect="dark" type="info">{{ group.appCode }}</el-tag>
              <span class="resource-name">{{ group.resource }}</span>
              <span class="resource-count">共 {{ group.items.length }} 项</span>
            </div>
          </div>

          <el-table :data="group.items" size="small" border>
            <el-table-column prop="code" label="权限码" min-width="240">
              <template #default="{ row }">
                <code class="perm-code">{{ row.code }}</code>
                <el-tag v-if="row.is_sensitive" size="small" type="danger" effect="plain" style="margin-left: 6px">
                  高敏
                </el-tag>
                <el-tag
                  v-if="auth.hasPermission(row.code)"
                  size="small"
                  type="success"
                  effect="light"
                  style="margin-left: 6px"
                >
                  已持有
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="name" label="权限名称" width="180" />
            <el-table-column prop="action" label="动作" width="140">
              <template #default="{ row }">
                <code>{{ row.action }}</code>
              </template>
            </el-table-column>
            <el-table-column label="已授权角色" min-width="200">
              <template #default="{ row }">
                <div class="role-tags" v-if="(rolesByPerm[row.code] || []).length > 0">
                  <el-tag v-for="r in rolesByPerm[row.code]" :key="r.id" size="small" type="info" effect="plain">
                    {{ r.name }} ({{ r.code }})
                  </el-tag>
                </div>
                <span v-else class="muted-text">当前租户暂无角色绑定</span>
              </template>
            </el-table-column>
            <el-table-column prop="description" label="说明" min-width="200" show-overflow-tooltip>
              <template #default="{ row }">{{ row.description || '—' }}</template>
            </el-table-column>
          </el-table>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { extractErrorMessage } from '@/api/client'
import { listPermissionsApi, listRolesApi } from '@/api/iam'
import { useAuthStore } from '@/stores/auth'
import type { PermissionSummary, RoleSummary } from '@/types/iam'

const auth = useAuthStore()
const loading = ref(false)
const loadError = ref('')
const permissions = ref<PermissionSummary[]>([])
const roles = ref<RoleSummary[]>([])

const selectedApp = ref('')
const keyword = ref('')
const onlySensitive = ref(false)
const onlyMine = ref(false)

const appCodes = computed(() => Array.from(new Set(permissions.value.map((p) => p.app_code))).sort())
const sensitiveCount = computed(() => permissions.value.filter((p) => p.is_sensitive).length)

const rolesByPerm = computed(() => {
  const map: Record<string, RoleSummary[]> = {}
  for (const role of roles.value) {
    for (const code of role.permissions) {
      if (!map[code]) map[code] = []
      map[code].push(role)
    }
  }
  return map
})

const resourceGroups = computed(() => {
  const map = new Map<string, { key: string; appCode: string; resource: string; items: PermissionSummary[] }>()
  for (const p of permissions.value) {
    const key = `${p.app_code}:${p.resource}`
    if (!map.has(key)) {
      map.set(key, { key, appCode: p.app_code, resource: p.resource, items: [] })
    }
    map.get(key)!.items.push(p)
  }
  return Array.from(map.values()).sort((a, b) => a.key.localeCompare(b.key))
})

const filteredGroups = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  return resourceGroups.value
    .filter((g) => !selectedApp.value || g.appCode === selectedApp.value)
    .map((g) => ({
      ...g,
      items: g.items.filter((p) => {
        if (onlySensitive.value && !p.is_sensitive) return false
        if (onlyMine.value && !auth.hasPermission(p.code)) return false
        if (!kw) return true
        return (
          p.code.toLowerCase().includes(kw) ||
          p.name.toLowerCase().includes(kw) ||
          p.resource.toLowerCase().includes(kw) ||
          (p.description || '').toLowerCase().includes(kw)
        )
      }),
    }))
    .filter((g) => g.items.length > 0)
})

async function loadData() {
  loading.value = true
  loadError.value = ''
  try {
    const [permList, roleList] = await Promise.all([listPermissionsApi(), listRolesApi()])
    permissions.value = permList
    roles.value = roleList
  } catch (err) {
    loadError.value = extractErrorMessage(err, '加载权限目录失败')
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  void loadData()
})
</script>

<style scoped>
.toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  margin-bottom: 16px;
}

.group-list {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.perm-group {
  border: 1px solid #e5e7eb;
  border-radius: 8px;
  overflow: hidden;
}

.perm-group-header {
  padding: 10px 14px;
  background: #f8fafc;
  border-bottom: 1px solid #e5e7eb;
}

.perm-group-title {
  display: flex;
  align-items: center;
  gap: 8px;
}

.resource-name {
  font-weight: 600;
  color: #0f172a;
}

.resource-count {
  font-size: 12px;
  color: #6b7280;
}

.perm-code {
  font-size: 12px;
  color: #1e3a8a;
  background: #eff6ff;
  padding: 2px 6px;
  border-radius: 4px;
}

.role-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.muted-text {
  font-size: 12px;
  color: #9ca3af;
}
</style>
