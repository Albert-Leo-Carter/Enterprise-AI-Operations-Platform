<template>
  <div class="login-page">
    <div class="login-card">
      <div class="login-header">
        <div class="login-badge">EAOP</div>
        <div>
          <h1>集团统一身份认证与权限中心</h1>
          <p>Enterprise AI Operations Platform · Platform IAM Console</p>
        </div>
      </div>

      <el-alert
        v-if="errorMsg"
        :title="errorMsg"
        type="error"
        show-icon
        :closable="false"
        style="margin-bottom: 16px"
      />

      <el-form ref="formRef" :model="form" :rules="rules" label-position="top" @submit.prevent="handleSubmit">
        <el-form-item label="租户编码（Tenant Code）" prop="tenant_code">
          <el-input
            v-model.trim="form.tenant_code"
            placeholder="例如 group_hq / platform / 子公司编码"
            prefix-icon="OfficeBuilding"
            size="large"
          />
        </el-form-item>

        <el-form-item label="账号邮箱或用户名" prop="identifier">
          <el-input
            v-model.trim="form.identifier"
            placeholder="例如 hq_admin@eaop.internal"
            prefix-icon="User"
            size="large"
          />
        </el-form-item>

        <el-form-item label="登录密码" prop="password">
          <el-input
            v-model="form.password"
            type="password"
            show-password
            placeholder="请输入账号密码"
            prefix-icon="Lock"
            size="large"
            @keyup.enter="handleSubmit"
          />
        </el-form-item>

        <el-button
          type="primary"
          size="large"
          style="width: 100%; margin-top: 8px"
          :loading="submitting"
          @click="handleSubmit"
        >
          安全登录控制台
        </el-button>
      </el-form>

      <div class="login-footer">
        <span>RS256 非对称签发</span>
        <span>·</span>
        <span>Refresh Token 一次性轮换</span>
        <span>·</span>
        <span>PG16 FORCE RLS 三级租户隔离</span>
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
  tenant_code: 'group_hq',
  identifier: '',
  password: '',
})

const rules: FormRules = {
  tenant_code: [{ required: true, message: '请输入租户编码', trigger: 'blur' }],
  identifier: [{ required: true, message: '请输入邮箱或用户名', trigger: 'blur' }],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }],
}

async function handleSubmit() {
  if (!formRef.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  errorMsg.value = ''
  submitting.value = true
  try {
    await auth.login(form.tenant_code, form.identifier, form.password)
    const redirect = (route.query.redirect as string) || '/dashboard'
    router.replace(redirect)
  } catch (err) {
    errorMsg.value = extractErrorMessage(err, '租户编码或认证凭据无效')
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
  background: radial-gradient(circle at 20% 20%, #1e293b 0%, #0f172a 60%, #020617 100%);
  padding: 20px;
}

.login-card {
  width: 100%;
  max-width: 440px;
  background: #ffffff;
  border-radius: 12px;
  padding: 32px;
  box-shadow: 0 24px 48px rgba(0, 0, 0, 0.35);
}

.login-header {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-bottom: 24px;
}

.login-badge {
  width: 46px;
  height: 46px;
  border-radius: 10px;
  background: linear-gradient(135deg, #2563eb, #1e40af);
  color: #fff;
  font-weight: 700;
  font-size: 14px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.login-header h1 {
  margin: 0;
  font-size: 19px;
  color: #0f172a;
}

.login-header p {
  margin: 4px 0 0;
  font-size: 12px;
  color: #64748b;
}

.login-footer {
  margin-top: 22px;
  padding-top: 14px;
  border-top: 1px solid #f1f5f9;
  display: flex;
  justify-content: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 11px;
  color: #64748b;
}
</style>
