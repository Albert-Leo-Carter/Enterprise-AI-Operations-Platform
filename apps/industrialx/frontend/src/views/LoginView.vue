<template>
  <div class="login-page">
    <div class="login-card">
      <div class="login-brand">
        <div class="login-logo">INDX</div>
        <div>
          <h1 class="login-title">IndustrialX</h1>
          <p class="login-subtitle">EAOP 工业智能平台 · 集团 IAM 零信任登录</p>
        </div>
      </div>

      <el-alert
        v-if="errorMsg"
        type="error"
        :title="errorMsg"
        show-icon
        closable
        class="login-alert"
        @close="errorMsg = ''"
      />

      <el-form ref="formRef" :model="form" :rules="rules" label-position="top" @submit.prevent="handleSubmit">
        <el-form-item label="租户编码 (Tenant Code)" prop="tenant_code">
          <el-input
            v-model="form.tenant_code"
            placeholder="例如：SUB-PLANT-01 或 GROUP-HQ"
            autocomplete="organization"
            data-testid="login-tenant"
          />
        </el-form-item>

        <el-form-item label="账号 / 邮箱" prop="identifier">
          <el-input
            v-model="form.identifier"
            placeholder="请输入集团统一身份账号或邮箱"
            autocomplete="username"
            data-testid="login-identifier"
          />
        </el-form-item>

        <el-form-item label="密码" prop="password">
          <el-input
            v-model="form.password"
            type="password"
            show-password
            placeholder="请输入登录密码"
            autocomplete="current-password"
            data-testid="login-password"
          />
        </el-form-item>

        <el-button
          type="primary"
          native-type="submit"
          :loading="submitting"
          class="login-submit"
          data-testid="login-submit"
        >
          登录 IndustrialX
        </el-button>
      </el-form>

      <div class="login-footnote">
        RS256 JWKS 验签 · 单飞 401 Refresh · 总部监管只读与 SoD 隔离
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import type { FormInstance, FormRules } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { extractErrorMessage } from '@/api/client'

const router = useRouter()
const route = useRoute()
const auth = useAuthStore()

const formRef = ref<FormInstance>()
const submitting = ref(false)
const errorMsg = ref('')

const form = reactive({
  tenant_code: '',
  identifier: '',
  password: '',
})

const rules: FormRules = {
  tenant_code: [{ required: true, message: '请输入租户编码', trigger: 'blur' }],
  identifier: [{ required: true, message: '请输入账号或邮箱', trigger: 'blur' }],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }],
}

async function handleSubmit(): Promise<void> {
  if (!formRef.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  submitting.value = true
  errorMsg.value = ''
  try {
    await auth.login(form.tenant_code.trim(), form.identifier.trim(), form.password)
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : '/equipment'
    await router.replace(redirect.startsWith('/') ? redirect : '/equipment')
  } catch (err) {
    errorMsg.value = extractErrorMessage(err, '登录失败，请核对租户编码与账号密码')
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.login-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
  background: radial-gradient(circle at top left, #0c4a6e 0%, #0f172a 60%, #020617 100%);
}

.login-card {
  width: 100%;
  max-width: 420px;
  background: #ffffff;
  border-radius: 14px;
  padding: 28px;
  box-shadow: 0 24px 48px rgba(2, 6, 23, 0.45);
}

.login-brand {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 22px;
}

.login-logo {
  width: 46px;
  height: 44px;
  border-radius: 10px;
  background: linear-gradient(135deg, #0284c7, #0ea5e9);
  color: #fff;
  font-weight: 800;
  font-size: 14px;
  display: flex;
  align-items: center;
  justify-content: center;
}

.login-title {
  margin: 0;
  font-size: 20px;
  font-weight: 700;
  color: #0f172a;
}

.login-subtitle {
  margin: 2px 0 0;
  font-size: 12px;
  color: #64748b;
}

.login-alert {
  margin-bottom: 16px;
}

.login-submit {
  width: 100%;
  margin-top: 6px;
  height: 40px;
}

.login-footnote {
  margin-top: 18px;
  text-align: center;
  font-size: 12px;
  color: #94a3b8;
}
</style>
