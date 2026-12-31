import { fileURLToPath, URL } from 'node:url'
import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const iamTarget = env.VITE_IAM_PROXY_TARGET || 'http://127.0.0.1:8090'
  const keepPrefix = env.VITE_IAM_PROXY_KEEP_PREFIX === 'true'
  const aiTarget = env.VITE_AI_PROXY_TARGET || 'http://127.0.0.1:8095'
  const agentTarget = env.VITE_AGENT_PROXY_TARGET || 'http://127.0.0.1:8096'
  const orchTarget = env.VITE_ORCH_PROXY_TARGET || 'http://127.0.0.1:8097'
  const ragTarget = env.VITE_RAG_PROXY_TARGET || 'http://127.0.0.1:8098'
  const obsTarget = env.VITE_OBS_PROXY_TARGET || 'http://127.0.0.1:8099'
  const wfTarget = env.VITE_WF_PROXY_TARGET || 'http://127.0.0.1:8094'
  const dataTarget = env.VITE_DATA_PROXY_TARGET || 'http://127.0.0.1:8093'
  const taskflowTarget = env.VITE_TASKFLOW_PROXY_TARGET || 'http://127.0.0.1:8110'
  const datasyncTarget = env.VITE_DATASYNC_PROXY_TARGET || 'http://127.0.0.1:8111'
  const reconcilexHealthTarget = env.VITE_RECONCILEX_HEALTH_TARGET || 'http://127.0.0.1:8088'
  const supplychainxHealthTarget = env.VITE_SUPPLYCHAINX_HEALTH_TARGET || 'http://127.0.0.1:8101'
  const financexHealthTarget = env.VITE_FINANCEX_HEALTH_TARGET || 'http://127.0.0.1:8102'
  const industrialxHealthTarget = env.VITE_INDUSTRIALX_HEALTH_TARGET || 'http://127.0.0.1:8103'
  const assetxHealthTarget = env.VITE_ASSETX_HEALTH_TARGET || 'http://127.0.0.1:8104'
  const modelgateHealthTarget = env.VITE_MODELGATE_HEALTH_TARGET || 'http://127.0.0.1:8112'

  return {
    plugins: [vue()],
    resolve: {
      alias: {
        '@': fileURLToPath(new URL('./src', import.meta.url)),
      },
    },
    build: {
      rollupOptions: {
        output: {
          manualChunks: {
            'vendor-vue': ['vue', 'vue-router', 'pinia', '@vueuse/core'],
            'vendor-element': ['element-plus', '@element-plus/icons-vue'],
            'vendor-echarts': ['echarts'],
          },
        },
      },
    },
    server: {
      port: 8092,
      proxy: {
        '/iam-api': {
          target: iamTarget,
          changeOrigin: true,
          rewrite: keepPrefix ? (p) => p : (p) => p.replace(/^\/iam-api/, ''),
        },
        '/ai-api': {
          target: aiTarget,
          changeOrigin: true,
          rewrite: (p) => p.replace(/^\/ai-api/, ''),
        },
        '/agent-api': {
          target: agentTarget,
          changeOrigin: true,
          rewrite: (p) => p.replace(/^\/agent-api/, ''),
        },
        '/orch-api': {
          target: orchTarget,
          changeOrigin: true,
          rewrite: (p) => p.replace(/^\/orch-api/, ''),
        },
        '/rag-api': {
          target: ragTarget,
          changeOrigin: true,
          rewrite: (p) => p.replace(/^\/rag-api/, ''),
        },
        '/obs-api': {
          target: obsTarget,
          changeOrigin: true,
          rewrite: (p) => p.replace(/^\/obs-api/, ''),
        },
        '/wf-api': {
          target: wfTarget,
          changeOrigin: true,
          rewrite: (p) => p.replace(/^\/wf-api/, ''),
        },
        '/data-api': {
          target: dataTarget,
          changeOrigin: true,
          rewrite: (p) => p.replace(/^\/data-api/, ''),
        },
        '/taskflow-api': {
          target: taskflowTarget,
          changeOrigin: true,
          rewrite: (p) => p.replace(/^\/taskflow-api/, ''),
        },
        '/datasync-api': {
          target: datasyncTarget,
          changeOrigin: true,
          rewrite: (p) => p.replace(/^\/datasync-api/, ''),
        },
        '/portal-health/reconcilex': {
          target: reconcilexHealthTarget,
          changeOrigin: true,
          rewrite: () => '/health/ready',
        },
        '/portal-health/supplychainx': {
          target: supplychainxHealthTarget,
          changeOrigin: true,
          rewrite: () => '/health/ready',
        },
        '/portal-health/financex': {
          target: financexHealthTarget,
          changeOrigin: true,
          rewrite: () => '/health/ready',
        },
        '/portal-health/industrialx': {
          target: industrialxHealthTarget,
          changeOrigin: true,
          rewrite: () => '/health/ready',
        },
        '/portal-health/assetx': {
          target: assetxHealthTarget,
          changeOrigin: true,
          rewrite: () => '/health/ready',
        },
        '/portal-health/modelgate': {
          target: modelgateHealthTarget,
          changeOrigin: true,
          rewrite: () => '/health/ready',
        },
      },
    },
  }
})
