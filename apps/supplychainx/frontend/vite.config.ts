import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath, URL } from 'node:url'

const scxTarget = process.env.VITE_DEV_SCX_TARGET || 'http://127.0.0.1:8101'
const iamTarget = process.env.VITE_DEV_IAM_TARGET || 'http://127.0.0.1:8090'

export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    host: '127.0.0.1',
    port: 8102,
    proxy: {
      '/scx-api': {
        target: scxTarget,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/scx-api/, ''),
      },
      '/iam-api': {
        target: iamTarget,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/iam-api/, ''),
      },
    },
  },
})
