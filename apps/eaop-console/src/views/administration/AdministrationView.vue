<template>
  <div class="admin-hub-page">
    <div class="eaop-page-header">
      <div>
        <h1 class="eaop-page-title">
          集团管理中心
          <ContractBadge kind="LIVE_IAM" text="复用 apps/iam-admin 专属治理台" />
        </h1>
        <p class="eaop-page-subtitle">
          集团门户仅提供统一平台治理导航与身份健康摘要；所有组织、用户、角色、人员审批与不可篡改审计操作均直接复用已验收的 <code>apps/iam-admin/</code>（端口 8091），严禁重复建设。
        </p>
      </div>
      <el-button type="primary" @click="openIamAdmin('')">打开完整 IAM 管理控制台</el-button>
    </div>

    <!-- Real IAM Runtime Telemetry -->
    <GlassCard variant="highlight">
      <div class="iam-summary-grid">
        <div class="summary-cell">
          <span class="sum-k">当前登录主体</span>
          <strong class="sum-v">{{ auth.profile?.display_name }}</strong>
          <span class="sum-sub font-mono-code">{{ auth.profile?.email }}</span>
        </div>
        <div class="summary-cell">
          <span class="sum-k">当前租户与层级</span>
          <strong class="sum-v">{{ auth.profile?.tenant_name }}</strong>
          <span class="sum-sub font-mono-code">{{ auth.profile?.tenant_code }} · {{ auth.profile?.tenant_type }}</span>
        </div>
        <div class="summary-cell">
          <span class="sum-k">RS256 JWKS 公钥状态</span>
          <strong class="sum-v font-mono-code">{{ activeKid || '加载中…' }}</strong>
          <span class="sum-sub">共 {{ jwksCount }} 把激活/宽限公钥</span>
        </div>
        <div class="summary-cell">
          <span class="sum-k">专属治理台地址</span>
          <strong class="sum-v font-mono-code">{{ iamAdminUrl }}</strong>
          <span class="sum-sub">独立容器 · 共享 PG16 FORCE RLS</span>
        </div>
      </div>
    </GlassCard>

    <!-- 6 Standardized Entry Cards into apps/iam-admin -->
    <div class="entry-grid">
      <GlassCard v-for="entry in governanceEntries" :key="entry.path" hoverable class="entry-card">
        <div class="entry-top">
          <div class="entry-icon-wrap">
            <el-icon><component :is="entry.icon" /></el-icon>
          </div>
          <el-tag size="small" :type="canAccess(entry.perm) ? 'success' : 'info'" effect="plain">
            {{ canAccess(entry.perm) ? '已授权' : '权限受限' }}
          </el-tag>
        </div>

        <h3 class="entry-title">{{ entry.title }}</h3>
        <p class="entry-desc">{{ entry.desc }}</p>

        <div class="entry-foot">
          <code class="entry-perm font-mono-code">{{ entry.perm }}</code>
          <el-button
            size="small"
            type="primary"
            plain
            :disabled="!canAccess(entry.perm)"
            @click="openIamAdmin(entry.path)"
          >
            前往治理 →
          </el-button>
        </div>
      </GlassCard>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import GlassCard from '@/components/GlassCard.vue'
import ContractBadge from '@/components/ContractBadge.vue'
import { EXTERNAL_PORTALS } from '@/api/contracts'
import { fetchJwksApi } from '@/api/iam'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const iamAdminUrl = EXTERNAL_PORTALS.iamAdminUrl
const activeKid = ref<string>('')
const jwksCount = ref<number>(0)

const governanceEntries = [
  {
    title: '组织架构管理入口',
    path: '/organizations',
    icon: 'Share',
    perm: 'iam:org:read',
    desc: '维护集团总部与子公司多级组织树、防环移动与部门成员绑定。',
  },
  {
    title: '用户与会话管理入口',
    path: '/users',
    icon: 'User',
    perm: 'iam:user:read',
    desc: '租户成员全生命周期管理、角色授权、重置密码与在线会话强踢。',
  },
  {
    title: '角色、权限与 SoD 入口',
    path: '/roles',
    icon: 'Key',
    perm: 'iam:role:read',
    desc: 'RBAC 角色矩阵、高敏感权限目录与静态职责分离（SoD）互斥规则配置。',
  },
  {
    title: '人员变更审批工作台入口',
    path: '/personnel-changes',
    icon: 'Stamp',
    perm: 'iam:personnel_change:read',
    desc: '集团↔子公司升职、降职/空降强制撤权与跨子公司平调审批（强制 SoD 禁自批）。',
  },
  {
    title: '登录安全审计入口',
    path: '/login-audit',
    icon: 'DocumentChecked',
    perm: 'iam:login_log:read',
    desc: '只读检索登录成功/失败、令牌轮换、重放全族熔断与总部跨子公司切换日志。',
  },
  {
    title: '安全与权限变更审计入口',
    path: '/security-audit',
    icon: 'Lock',
    perm: 'iam:audit_log:read',
    desc: '只读核查所有敏感操作与 before_state / after_state 不可篡改变更快照。',
  },
] as const

function canAccess(perm: string): boolean {
  return auth.hasPermission(perm)
}

function openIamAdmin(subPath: string): void {
  window.open(`${iamAdminUrl}${subPath}`, '_blank', 'noopener,noreferrer')
}

onMounted(async () => {
  try {
    const jwks = await fetchJwksApi()
    jwksCount.value = jwks.keys.length
    activeKid.value = jwks.keys[0]?.kid || '—'
  } catch {
    activeKid.value = 'JWKS 探活异常'
  }
})
</script>

<style scoped>
.admin-hub-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.iam-summary-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 16px;
}

.summary-cell {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.sum-k {
  font-size: 11px;
  color: var(--eaop-text-muted);
}

.sum-v {
  font-size: 14px;
  color: var(--eaop-text-primary);
}

.sum-sub {
  font-size: 11px;
  color: var(--eaop-text-secondary);
}

.entry-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(330px, 1fr));
  gap: 16px;
}

.entry-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.entry-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.entry-icon-wrap {
  width: 36px;
  height: 36px;
  border-radius: 10px;
  background: var(--eaop-primary-soft);
  color: var(--eaop-primary);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 18px;
}

.entry-title {
  margin: 0;
  font-size: 15px;
  color: var(--eaop-text-primary);
}

.entry-desc {
  margin: 0;
  font-size: 12px;
  color: var(--eaop-text-secondary);
  line-height: 1.6;
}

.entry-foot {
  margin-top: auto;
  padding-top: 10px;
  border-top: 1px solid var(--eaop-border-subtle);
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}

.entry-perm {
  font-size: 11px;
  color: var(--eaop-text-muted);
}
</style>
