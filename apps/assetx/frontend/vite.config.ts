import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath, URL } from 'node:url'

const assetxTarget = process.env.VITE_DEV_ASSETX_TARGET || 'http://127.0.0.1:8104'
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
    port: Number(process.env.VITE_DEV_PORT || 8105),
    proxy: {
      '/assetx-api': {
        target: assetxTarget,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/assetx-api/, ''),
      },
      '/iam-api': {
        target: iamTarget,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/iam-api/, ''),
      },
    },
  },
})
