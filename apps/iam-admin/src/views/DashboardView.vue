<template>
  <div v-loading="loading">
    <div class="page-header">
      <div>
        <h2 class="page-title">集团运营总览</h2>
        <p class="page-subtitle">
          所有指标均来自 EAOP IAM 实时后端接口（严禁虚构统计数据；无权限项按最小权限原则显示受限提示）
        </p>
      </div>
      <el-button @click="loadAll" :loading="loading" icon="Refresh">刷新实时数据</el-button>
    </div>

    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">当前租户组织节点</div>
        <div class="kpi-value tabular-num">{{ orgCount !== null ? orgCount : '—' }}</div>
        <div class="kpi-sub">{{ orgCount !== null ? '有效组织架构节点总数' : '需 iam:org:read 权限' }}</div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label">{{ auth.isPlatform ? '集团总租户数' : '下属子公司数量' }}</div>
        <div class="kpi-value tabular-num">{{ subsidiaryCount !== null ? subsidiaryCount : '—' }}</div>
        <div class="kpi-sub">
          {{
            subsidiaryCount !== null
              ? auth.isPlatform
                ? '平台纳管全部租户'
                : '当前集团总部管辖子公司'
              : '仅集团总部或平台角色可见'
          }}
        </div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label">当前租户用户总数</div>
        <div class="kpi-value tabular-num">{{ userTotal !== null ? userTotal : '—' }}</div>
        <div class="kpi-sub">
          {{ activeUserCount !== null ? `其中活跃用户 ${activeUserCount} 人` : '需 iam:user:read 权限' }}
        </div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label">待审批人员变更</div>
        <div class="kpi-value tabular-num" :style="{ color: pendingChangeCount ? '#d97706' : '#0f172a' }">
          {{ pendingChangeCount !== null ? pendingChangeCount : '—' }}
        </div>
        <div class="kpi-sub">
          {{ pendingChangeCount !== null ? '升职 / 降职空降 / 跨子公司调动' : '需 iam:personnel_change:read 权限' }}
        </div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label">登录失败 / 异常统计</div>
        <div class="kpi-value tabular-num" :style="{ color: failedLoginCount ? '#dc2626' : '#0f172a' }">
          {{ failedLoginCount !== null ? failedLoginCount : '—' }}
        </div>
        <div class="kpi-sub">
          {{
            reuseAlertCount !== null
              ? `含令牌重放熔断告警 ${reuseAlertCount} 次`
              : '需 iam:login_log:read 权限'
          }}
        </div>
      </div>
    </div>

    <el-row :gutter="16">
      <el-col :xs="24" :lg="14">
        <div class="eaop-card">
          <div class="section-head">
            <h3>最近安全审计事件</h3>
            <el-button
              v-if="auth.hasPermission('iam:audit_log:read')"
              link
              type="primary"
              @click="router.push('/security-audit')"
            >
              查看全部 →
            </el-button>
          </div>
          <el-table v-if="recentAudits.length > 0" :data="recentAudits" size="small" stripe>
            <el-table-column prop="action" label="操作事件" min-width="190">
              <template #default="{ row }">
                <el-tag size="small" :type="row.action === 'PERMISSION_DENIED' ? 'danger' : 'info'">
                  {{ row.action }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="resource_type" label="资源类型" width="130" />
            <el-table-column prop="client_ip" label="来源 IP" width="120">
              <template #default="{ row }">{{ row.client_ip || '—' }}</template>
            </el-table-column>
            <el-table-column prop="created_at" label="发生时间" width="165">
              <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
            </el-table-column>
          </el-table>
          <el-empty
            v-else
            :description="auth.hasPermission('iam:audit_log:read') ? '当前租户暂无安全审计事件' : '当前角色无安全审计查看权限'"
            :image-size="68"
          />
        </div>
      </el-col>

      <el-col :xs="24" :lg="10">
        <div class="eaop-card">
          <div class="section-head">
            <h3>待审批人员变更</h3>
            <el-button
              v-if="auth.hasPermission('iam:personnel_change:read')"
              link
              type="primary"
              @click="router.push('/personnel-changes')"
            >
              进入审批台 →
            </el-button>
          </div>
          <el-table v-if="pendingChanges.length > 0" :data="pendingChanges" size="small" stripe>
            <el-table-column prop="target_user_name" label="人员" width="110" />
            <el-table-column prop="change_type" label="变更类型" min-width="150">
              <template #default="{ row }">
                <el-tag size="small" :type="CHANGE_TYPE_LABELS[row.change_type]?.tag || 'info'">
                  {{ CHANGE_TYPE_LABELS[row.change_type]?.label || row.change_type }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="方向" min-width="130">
              <template #default="{ row }">
                {{ row.source_tenant_code }} → {{ row.target_tenant_code }}
              </template>
            </el-table-column>
          </el-table>
          <el-empty
            v-else
            :description="auth.hasPermission('iam:personnel_change:read') ? '暂无待处理人员变更单' : '当前角色无人员变更查看权限'"
            :image-size="68"
          />
        </div>
      </el-col>
    </el-row>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import {
  getOrgTreeApi,
  listAuditLogsApi,
  listLoginLogsApi,
  listPersonnelChangesApi,
  listSubsidiariesApi,
  listTenantsApi,
  listUsersApi,
} from '@/api/iam'
import type { AuditLogSummary, OrgUnitNode, PersonnelChangeSummary } from '@/types/iam'
import { CHANGE_TYPE_LABELS, formatDateTime } from '@/utils/format'

const router = useRouter()
const auth = useAuthStore()

const loading = ref(false)
const orgCount = ref<number | null>(null)
const subsidiaryCount = ref<number | null>(null)
const userTotal = ref<number | null>(null)
const activeUserCount = ref<number | null>(null)
const pendingChangeCount = ref<number | null>(null)
const failedLoginCount = ref<number | null>(null)
const reuseAlertCount = ref<number | null>(null)
const recentAudits = ref<AuditLogSummary[]>([])
const pendingChanges = ref<PersonnelChangeSummary[]>([])

function countNodes(nodes: OrgUnitNode[]): number {
  return nodes.reduce((acc, n) => acc + 1 + countNodes(n.children || []), 0)
}

async function loadAll() {
  loading.value = true
  try {
    const tasks: Promise<void>[] = []

    if (auth.hasPermission('iam:org:read')) {
      tasks.push(
        getOrgTreeApi(false).then((tree) => {
          orgCount.value = countNodes(tree)
        })
      )
    } else {
      orgCount.value = null
    }

    if (auth.hasPermission('iam:platform:manage_tenants')) {
      tasks.push(
        listTenantsApi({ page: 1, page_size: 1 }).then((res) => {
          subsidiaryCount.value = res.total
        })
      )
    } else if (auth.hasPermission('iam:group:switch_subsidiary')) {
      tasks.push(
        listSubsidiariesApi().then((subs) => {
          subsidiaryCount.value = subs.length
        })
      )
    } else {
      subsidiaryCount.value = null
    }

    if (auth.hasPermission('iam:user:read')) {
      tasks.push(
        listUsersApi({ page: 1, page_size: 1 }).then((res) => {
          userTotal.value = res.total
          activeUserCount.value =
            typeof res.active_total === 'number'
              ? res.active_total
              : res.items.filter((u) => u.membership_status === 'ACTIVE' && u.user_status === 'ACTIVE').length
        })
      )
    } else {
      userTotal.value = null
      activeUserCount.value = null
    }

    if (auth.hasPermission('iam:personnel_change:read')) {
      tasks.push(
        listPersonnelChangesApi('PENDING').then((list) => {
          pendingChanges.value = list.slice(0, 6)
          pendingChangeCount.value = list.length
        })
      )
    } else {
      pendingChanges.value = []
      pendingChangeCount.value = null
    }

    if (auth.hasPermission('iam:login_log:read')) {
      tasks.push(
        Promise.all([
          listLoginLogsApi({ event_type: 'LOGIN_FAILED', page: 1, page_size: 1 }),
          listLoginLogsApi({ event_type: 'TOKEN_REUSE_ALERT', page: 1, page_size: 1 }),
        ]).then(([failed, reuse]) => {
          failedLoginCount.value = failed.total
          reuseAlertCount.value = reuse.total
        })
      )
    } else {
      failedLoginCount.value = null
      reuseAlertCount.value = null
    }

    if (auth.hasPermission('iam:audit_log:read')) {
      tasks.push(
        listAuditLogsApi({ page: 1, page_size: 8 }).then((res) => {
          recentAudits.value = res.items
        })
      )
    } else {
      recentAudits.value = []
    }

    await Promise.allSettled(tasks)
  } finally {
    loading.value = false
  }
}

onMounted(loadAll)
</script>

<style scoped>
.section-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 12px;
}

.section-head h3 {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
}
</style>
