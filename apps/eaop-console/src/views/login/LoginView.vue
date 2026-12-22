<template>
  <div class="login-shell eaop-space-backdrop">
    <div class="login-container">
      <!-- Left Showcase Panel -->
      <div class="showcase-panel">
        <div class="brand-lockup">
          <div class="logo-orb">E</div>
          <div>
            <div class="logo-en">EAOP</div>
            <div class="logo-cn">集团企业智能运营中心</div>
          </div>
        </div>

        <h1 class="hero-headline">
          Enterprise AI Operations<br />
          <span class="hero-accent">Intelligence Center</span>
        </h1>
        <p class="hero-desc">
          三层企业级统一数字运营底座：集团统一门户（EAOP Console）· 集团共享技术平台（IAM / AI / Data / Workflow）· 集团独立业务应用矩阵。
        </p>

        <div class="pillar-list">
          <div class="pillar-item">
            <StatusPulse tone="live" label="RS256 + JWKS 统一身份认证" />
            <span>复用 EAOP IAM 三级租户架构、PG16 FORCE RLS 物理隔离与单次 Refresh 轮换</span>
          </div>
          <div class="pillar-item">
            <StatusPulse tone="ai" label="AI Control Plane 统一架构" />
            <span>覆盖统一大模型网关、Agent 工作空间、LangGraph 多 Agent 监控与企业 RAG 知识库</span>
          </div>
          <div class="pillar-item">
            <StatusPulse tone="info" label="独立业务应用接入" />
            <span>ReconcileX 跨系统智能对账已正式上线（AUTH_MODE=hybrid），多领域业务线按规划演进</span>
          </div>
        </div>

        <div class="jwks-telemetry">
          <StatusPulse :tone="jwksReady ? 'live' : 'warning'" :label="jwksReady ? `IAM JWKS 就绪 (${activeKid})` : '正在探测 EAOP IAM 网关…'" />
        </div>
      </div>

      <!-- Right Glassmorphic Login Form -->
      <GlassCard variant="highlight" class="login-card">
        <div class="form-head">
          <h2>集团统一身份登录</h2>
          <p>请使用 EAOP IAM 分配的租户编码与账号凭据认证接入</p>
        </div>

        <el-alert
          v-if="errorMsg"
          :title="errorMsg"
          type="error"
          show-icon
          :closable="false"
          style="margin-bottom: 16px"
        />

        <el-form
          ref="formRef"
          :model="form"
          :rules="rules"
          label-position="top"
          @submit.prevent="handleSubmit"
        >
          <el-form-item label="租户编码（Tenant Code）" prop="tenant_code">
            <el-input
              v-model.trim="form.tenant_code"
              placeholder="例如 group_hq 或子公司租户编码"
              prefix-icon="OfficeBuilding"
              size="large"
            />
          </el-form-item>

          <el-form-item label="邮箱或用户名（Identifier）" prop="identifier">
            <el-input
              v-model.trim="form.identifier"
              placeholder="输入企业邮箱或用户名"
              prefix-icon="User"
              size="large"
            />
          </el-form-item>

          <el-form-item label="登录密码（Password）" prop="password">
            <el-input
              v-model="form.password"
              type="password"
              show-password
              placeholder="输入登录密码"
              prefix-icon="Lock"
              size="large"
              @keyup.enter="handleSubmit"
            />
          </el-form-item>

          <el-button
            type="primary"
            size="large"
            class="submit-btn"
            :loading="submitting"
            @click="handleSubmit"
          >
            认证并进入 EAOP 运营中心
          </el-button>
        </el-form>

        <div class="login-foot">
          <span>所有登录行为均写入 PG16 Append-Only 审计日志并受防暴力枚举限流保护</span>
        </div>
      </GlassCard>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import type { FormInstance, FormRules } from 'element-plus'
import GlassCard from '@/components/GlassCard.vue'
import StatusPulse from '@/components/StatusPulse.vue'
import { extractErrorMessage } from '@/api/client'
import { fetchJwksApi } from '@/api/iam'
import { useAuthStore } from '@/stores/auth'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const formRef = ref<FormInstance>()
const submitting = ref(false)
const errorMsg = ref('')
const jwksReady = ref(false)
const activeKid = ref('')

const form = reactive({
  tenant_code: '',
  identifier: '',
  password: '',
})

const rules: FormRules = {
  tenant_code: [{ required: true, message: '请输入租户编码', trigger: 'blur' }],
  identifier: [{ required: true, message: '请输入企业邮箱或用户名', trigger: 'blur' }],
  password: [{ required: true, message: '请输入登录密码', trigger: 'blur' }],
}

async function handleSubmit(): Promise<void> {
  if (!formRef.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  submitting.value = true
  errorMsg.value = ''
  try {
    await auth.login(form.tenant_code, form.identifier, form.password)
    const redirect = typeof route.query.redirect === 'string' && route.query.redirect.startsWith('/')
      ? route.query.redirect
      : '/dashboard'
    await router.replace(redirect)
  } catch (err) {
    errorMsg.value = extractErrorMessage(err, '登录认证失败，请核对租户编码与凭据')
  } finally {
    submitting.value = false
  }
}

onMounted(async () => {
  try {
    const jwks = await fetchJwksApi()
    if (jwks.keys.length > 0) {
      jwksReady.value = true
      activeKid.value = jwks.keys[0].kid
    }
  } catch {
    jwksReady.value = false
  }
})
</script>

<style scoped>
.login-shell {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 28px;
}

.login-container {
  width: 100%;
  max-width: 1040px;
  display: grid;
  grid-template-columns: 1.15fr 0.95fr;
  gap: 36px;
  align-items: center;
}

.brand-lockup {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 24px;
}

.logo-orb {
  width: 44px;
  height: 44px;
  border-radius: 12px;
  background: linear-gradient(135deg, #2563eb 0%, #06b6d4 55%, #8b5cf6 100%);
  color: #ffffff;
  font-weight: 800;
  font-size: 20px;
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 8px 24px rgba(37, 99, 235, 0.4);
}

.logo-en {
  font-size: 16px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--eaop-text-primary);
}

.logo-cn {
  font-size: 12px;
  color: var(--eaop-primary);
}

.hero-headline {
  margin: 0 0 14px;
  font-size: 34px;
  font-weight: 700;
  line-height: 1.2;
  letter-spacing: -0.02em;
  color: var(--eaop-text-primary);
}

.hero-accent {
  background: linear-gradient(90deg, #38bdf8, #22d3ee, #a78bfa);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}

.hero-desc {
  margin: 0 0 24px;
  font-size: 14px;
  line-height: 1.7;
  color: var(--eaop-text-secondary);
}

.pillar-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin-bottom: 22px;
}

.pillar-item {
  padding: 12px 14px;
  border-radius: 10px;
  background: rgba(11, 21, 44, 0.65);
  border: 1px solid var(--eaop-border-subtle);
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.pillar-item > span:last-child {
  font-size: 12px;
  color: var(--eaop-text-secondary);
  line-height: 1.5;
}

.jwks-telemetry {
  font-family: var(--eaop-font-mono);
}

.login-card {
  padding: 28px;
}

.form-head {
  margin-bottom: 22px;
}

.form-head h2 {
  margin: 0 0 6px;
  font-size: 20px;
  color: var(--eaop-text-primary);
}

.form-head p {
  margin: 0;
  font-size: 13px;
  color: var(--eaop-text-secondary);
}

.submit-btn {
  width: 100%;
  margin-top: 6px;
  height: 44px;
  font-weight: 600;
  background: linear-gradient(90deg, #2563eb, #0ea5e9);
  border: none;
}

.login-foot {
  margin-top: 18px;
  padding-top: 14px;
  border-top: 1px solid var(--eaop-border-subtle);
  font-size: 11px;
  color: var(--eaop-text-muted);
  text-align: center;
}

@media (max-width: 880px) {
  .login-container {
    grid-template-columns: 1fr;
  }
}
</style>
