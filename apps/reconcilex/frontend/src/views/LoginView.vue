<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { getRuntimeModeApi } from '@/api/auth'
import { useAuthStore } from '@/stores/auth'
import { extractApiError } from '@/utils/formatters'

const auth = useAuthStore()
const router = useRouter()

const mode = ref<'login' | 'bootstrap'>('login')
const allowDevBootstrap = ref(false)
const loading = ref(false)
const errorMsg = ref('')

const loginForm = reactive({
  tenant_code: '',
  email: '',
  password: '',
})

const bootForm = reactive({
  tenant_code: '',
  tenant_name: '',
  admin_email: '',
  admin_name: '',
  admin_password: '',
})

onMounted(async () => {
  try {
    const rt = await getRuntimeModeApi()
    allowDevBootstrap.value = Boolean(rt.allow_dev_bootstrap)
  } catch {
    allowDevBootstrap.value = false
  }
})

async function submitLogin() {
  errorMsg.value = ''
  loading.value = true
  try {
    await auth.login(
      loginForm.tenant_code.trim(),
      loginForm.email.trim(),
      loginForm.password
    )
    router.push('/')
  } catch (err) {
    errorMsg.value = extractApiError(err, '租户编码、邮箱或密码错误，请核对后重试')
  } finally {
    loading.value = false
  }
}

async function submitBootstrap() {
  errorMsg.value = ''
  loading.value = true
  try {
    await auth.bootstrapTenant({
      tenant_code: bootForm.tenant_code.trim(),
      tenant_name: bootForm.tenant_name.trim(),
      admin_email: bootForm.admin_email.trim(),
      admin_name: bootForm.admin_name.trim(),
      admin_password: bootForm.admin_password,
    })
    router.push('/')
  } catch (err) {
    errorMsg.value = extractApiError(err, '租户初始化失败')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="login-shell">
    <section class="hero-panel">
      <div class="hero-inner">
        <div class="hero-brand">
          <div class="hero-logo">
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4">
              <path d="M4 7h11M4 12h16M4 17h9" stroke-linecap="round" />
              <circle cx="18" cy="17" r="3" />
            </svg>
          </div>
          <div>
            <div class="hero-name">ReconcileX</div>
            <div class="hero-tag">Enterprise Financial Reconciliation Platform</div>
          </div>
        </div>

        <h1 class="hero-title">跨系统业财精准对账与智能风控闭环平台</h1>
        <p class="hero-desc">
          面向电商订单、第三方支付与 ERP 业财系统的企业级自动核对中枢，全链路保障账实一致、资金精确与合规可审计。
        </p>

        <div class="feature-list">
          <div class="feature-item">
            <div class="feature-dot" />
            <div>
              <div class="feature-title">确定性精算引擎 · Decimal 银行家舍入</div>
              <div class="feature-sub">支持 1:1、1:N 拆单、N:1 合并及三方联合对账，杜绝浮点误差与 AI 算账。</div>
            </div>
          </div>
          <div class="feature-item">
            <div class="feature-dot" />
            <div>
              <div class="feature-title">跨期滚存挂账 · T+N 自动平账冲销</div>
              <div class="feature-sub">在途资金自动入池跟踪，后续批次到达自动冲销并触发超期未达预警。</div>
            </div>
          </div>
          <div class="feature-item">
            <div class="feature-dot" />
            <div>
              <div class="feature-title">AI 只读取证归因 · 分级审批与 SoD 隔离</div>
              <div class="feature-sub">LangGraph 只读证据链生成处置草案，按金额风险自动路由 L1/L2 双人复核。</div>
            </div>
          </div>
          <div class="feature-item">
            <div class="feature-dot" />
            <div>
              <div class="feature-title">PostgreSQL 行级多租户隔离 · 不可篡改审计</div>
              <div class="feature-sub">数据库强制 FORCE RLS 与只追加审计触发器，全链路操作可追溯。</div>
            </div>
          </div>
        </div>
      </div>

      <div class="hero-footer">ReconcileX Enterprise · 确定性财务引擎与零信任多租户架构</div>
    </section>

    <section class="form-panel">
      <div class="login-card">
        <div class="card-head">
          <h2>{{ mode === 'login' ? '登录企业工作台' : '开发环境租户初始化' }}</h2>
          <p>
            {{
              mode === 'login'
                ? '请输入所属租户编码与企业成员凭证进行身份验证'
                : '仅限开发与联调环境快速初始化演示租户与管理员'
            }}
          </p>
        </div>

        <div v-if="allowDevBootstrap" class="tab-bar" style="width: 100%; margin-bottom: 18px">
          <button
            type="button"
            class="tab-btn"
            style="flex: 1; justify-content: center"
            :class="{ active: mode === 'login' }"
            @click="mode = 'login'; errorMsg = ''"
          >
            企业成员登录
          </button>
          <button
            type="button"
            class="tab-btn"
            style="flex: 1; justify-content: center"
            :class="{ active: mode === 'bootstrap' }"
            @click="mode = 'bootstrap'; errorMsg = ''"
          >
            初始化新租户 (Dev)
          </button>
        </div>

        <div v-if="errorMsg" class="alert-error">{{ errorMsg }}</div>

        <form v-if="mode === 'login'" @submit.prevent="submitLogin">
          <div class="form-group">
            <label class="field-label">租户编码（Tenant Code）</label>
            <input
              v-model="loginForm.tenant_code"
              class="input"
              placeholder="例如：acme_corp"
              autocomplete="organization"
              required
            />
          </div>

          <div class="form-group">
            <label class="field-label">企业邮箱</label>
            <input
              v-model="loginForm.email"
              class="input"
              type="email"
              placeholder="name@company.com"
              autocomplete="username"
              required
            />
          </div>

          <div class="form-group">
            <label class="field-label">登录密码</label>
            <input
              v-model="loginForm.password"
              class="input"
              type="password"
              placeholder="请输入登录密码"
              autocomplete="current-password"
              required
            />
          </div>

          <button class="btn btn-primary btn-lg submit-btn" type="submit" :disabled="loading">
            {{ loading ? '正在验证身份...' : '安全登录工作台' }}
          </button>

          <div v-if="!allowDevBootstrap" class="prod-notice">
            生产环境已关闭自助注册与匿名初始化；新租户接入请由平台运维通过管理员 CLI 完成初始化。
          </div>
        </form>

        <form v-else @submit.prevent="submitBootstrap">
          <div class="grid-2">
            <div class="form-group">
              <label class="field-label">租户编码</label>
              <input v-model="bootForm.tenant_code" class="input" placeholder="如：demo_corp" required />
            </div>
            <div class="form-group">
              <label class="field-label">企业名称</label>
              <input v-model="bootForm.tenant_name" class="input" placeholder="如：星云电商集团" required />
            </div>
          </div>
          <div class="form-group">
            <label class="field-label">管理员姓名</label>
            <input v-model="bootForm.admin_name" class="input" placeholder="如：财务负责人" required />
          </div>
          <div class="form-group">
            <label class="field-label">管理员邮箱</label>
            <input v-model="bootForm.admin_email" class="input" type="email" placeholder="admin@company.com" required />
          </div>
          <div class="form-group">
            <label class="field-label">初始密码（至少 8 位）</label>
            <input v-model="bootForm.admin_password" class="input" type="password" minlength="8" required />
          </div>
          <button class="btn btn-primary btn-lg submit-btn" type="submit" :disabled="loading">
            {{ loading ? '正在初始化租户...' : '创建租户并进入工作台' }}
          </button>
        </form>
      </div>
    </section>
  </div>
</template>

<style scoped>
.login-shell {
  min-height: 100vh;
  display: grid;
  grid-template-columns: minmax(420px, 1.15fr) minmax(420px, 1fr);
  background: #f4f6f9;
}

.hero-panel {
  background: radial-gradient(circle at top left, #1e3a8a 0%, #0f172a 58%, #090e1a 100%);
  color: #f8fafc;
  padding: 44px 52px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
}

.hero-inner {
  max-width: 540px;
}

.hero-brand {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-bottom: 42px;
}

.hero-logo {
  width: 44px;
  height: 44px;
  border-radius: 11px;
  background: linear-gradient(135deg, #3b82f6, #0ea5e9);
  display: grid;
  place-items: center;
  color: #ffffff;
  box-shadow: 0 8px 20px rgba(37, 99, 235, 0.4);
}

.hero-name {
  font-size: 20px;
  font-weight: 800;
  letter-spacing: -0.02em;
}

.hero-tag {
  font-size: 12px;
  color: #93c5fd;
  margin-top: 2px;
}

.hero-title {
  margin: 0;
  font-size: 30px;
  line-height: 1.3;
  font-weight: 700;
  letter-spacing: -0.02em;
}

.hero-desc {
  margin: 14px 0 34px;
  font-size: 14.5px;
  line-height: 1.65;
  color: #cbd5e1;
}

.feature-list {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.feature-item {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  background: rgba(255, 255, 255, 0.045);
  border: 1px solid rgba(148, 163, 184, 0.14);
  border-radius: 10px;
  padding: 13px 15px;
}

.feature-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #38bdf8;
  margin-top: 6px;
  flex-shrink: 0;
  box-shadow: 0 0 0 4px rgba(56, 189, 248, 0.18);
}

.feature-title {
  font-size: 13.5px;
  font-weight: 600;
  color: #f8fafc;
}

.feature-sub {
  font-size: 12.5px;
  color: #94a3b8;
  margin-top: 3px;
  line-height: 1.5;
}

.hero-footer {
  font-size: 12px;
  color: #64748b;
  margin-top: 36px;
}

.form-panel {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 36px 28px;
}

.login-card {
  width: 100%;
  max-width: 430px;
  background: #ffffff;
  border: 1px solid var(--border-color);
  border-radius: 14px;
  padding: 34px 32px;
  box-shadow: var(--shadow-md);
}

.card-head {
  margin-bottom: 22px;
}

.card-head h2 {
  margin: 0;
  font-size: 22px;
  font-weight: 700;
  color: var(--text-main);
}

.card-head p {
  margin: 6px 0 0;
  font-size: 13px;
  color: var(--text-muted);
}

.submit-btn {
  width: 100%;
  margin-top: 6px;
}

.prod-notice {
  margin-top: 18px;
  padding: 10px 12px;
  background: #f8fafc;
  border: 1px solid var(--border-color);
  border-radius: 8px;
  font-size: 12px;
  color: var(--text-muted);
  line-height: 1.55;
}

@media (max-width: 920px) {
  .login-shell {
    grid-template-columns: 1fr;
  }
  .hero-panel {
    display: none;
  }
}
</style>
